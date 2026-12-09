"""V1.7 M19 全局事件库、四路记忆召回、分层摘要与上下文预算器。"""

from __future__ import annotations

import logging
import math
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.config import Settings, get_settings
from app.core.context_builder import (
    MEMORY_WINDOW,
    ContextBuilder,
    ContextIsolationError,
)
from app.core.llm_gateway import LLMGateway
from app.core.state_manager import StateManager
from app.schemas.agent_io import (
    HistoryFoldOutput,
    StageSummaryOutput,
    WorldRulesSummaryOutput,
)
from app.schemas.character import Character
from app.schemas.events import (
    MAX_EVENTS_PER_CHUNK,
    MAX_PINNED_MEMORIES,
    EventChunk,
    MemoryRef,
    SummaryNode,
    WorldEvent,
)
from app.schemas.scene import Scene
from app.schemas.world import World
from app.services.knowledge_service import KnowledgeService, ObserverSecuritySpec

if TYPE_CHECKING:
    from app.core.world_repository import WorldRepository

logger = logging.getLogger(__name__)


def estimate_tokens(text: str) -> int:
    """确定性轻量 token 估算：中文/非 ASCII 约 1 token/字，ASCII 约 3 字符/token。"""
    if not text:
        return 0
    ascii_chars = sum(1 for ch in text if ord(ch) < 128)
    non_ascii = len(text) - ascii_chars
    return non_ascii + (math.ceil(ascii_chars / 3) if ascii_chars else 0)


@dataclass(frozen=True)
class RecallResult:
    text: str
    recalled_event_ids: tuple[str, ...]
    cache_hit: bool = False


class MemoryService:
    """统一管理全局事件分块、四路记忆召回、分层摘要与上下文预算分配。"""

    def __init__(
        self,
        *,
        state: StateManager,
        repo: WorldRepository | None = None,
        knowledge: KnowledgeService | None = None,
        context: ContextBuilder | None = None,
        gateway: LLMGateway | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._state = state
        self._repo = repo
        self._context = context or ContextBuilder()
        self._knowledge = knowledge or KnowledgeService(
            state=state, repo=repo, context=self._context
        )
        self._gateway = gateway
        self._settings = settings or get_settings()
        # 场内前缀缓存：仅在场景结构（参与者/地点/改局）或角色长期记忆变化时失效
        self._recall_cache: dict[tuple[object, ...], RecallResult] = {}
        # 本场前情折叠缓存
        self._fold_cache: dict[tuple[object, ...], str] = {}

    def invalidate_scene_cache(self, scene_id: str) -> None:
        for cache in (self._recall_cache, self._fold_cache):
            stale = [key for key in cache if key and key[0] == scene_id]
            for key in stale:
                cache.pop(key, None)

    @staticmethod
    def new_event_id(prefix: str = "evt") -> str:
        clean = prefix if prefix.startswith("evt") else f"evt_{prefix}"
        return f"{clean}_{uuid.uuid4().hex[:10]}"

    # -------------------------------------------------------------- 事件分块写入准备
    def prepare_append_events(
        self,
        new_events: Sequence[WorldEvent],
        existing_chunks: Sequence[EventChunk] | None = None,
    ) -> list[EventChunk]:
        """按 200 条上限追加新事件，只返回本次改动或新建的分块，供单事务提交。"""
        if not new_events:
            return []

        if existing_chunks is not None:
            chunks = [chunk.model_copy(deep=True) for chunk in existing_chunks]
        elif self._repo is not None:
            latest = self._repo.latest_event_chunk()
            chunks = [latest] if latest is not None else []
        else:
            chunks = self._state.list_event_chunks()

        if existing_chunks is None and self._repo is not None:
            existing_ids: set[str] = set()
            def has_event(eid: str) -> bool:
                try:
                    self._repo.get_event(eid)  # type: ignore[union-attr]
                    return True
                except FileNotFoundError:
                    return False
        else:
            existing_ids = {
                event.id for chunk in chunks for event in chunk.events
            }
            def has_event(eid: str) -> bool:
                return eid in existing_ids

        chunks.sort(key=lambda item: item.chunk_index)
        if chunks:
            cur_index = chunks[-1].chunk_index
            cur_chunk = chunks[-1].model_copy(deep=True)
        else:
            cur_index = 1
            cur_chunk = EventChunk(chunk_index=1, events=[])

        touched: dict[int, EventChunk] = {}
        for event in new_events:
            if has_event(event.id):
                continue
            existing_ids.add(event.id)
            if len(cur_chunk.events) >= MAX_EVENTS_PER_CHUNK:
                if cur_chunk.chunk_index in touched:
                    touched[cur_chunk.chunk_index] = cur_chunk
                cur_index += 1
                cur_chunk = EventChunk(chunk_index=cur_index, events=[])
            cur_chunk.events.append(event)
            touched[cur_chunk.chunk_index] = cur_chunk

        return [touched[idx] for idx in sorted(touched)]

    # -------------------------------------------------------------- 上下文预算分配
    @staticmethod
    def allocate_budgets(
        total_budget: int,
        *,
        sys_tokens: int,
        dynamic_tokens: int,
        recall_tokens: int | None = None,
        history_tokens: int | None = None,
    ) -> tuple[int, int]:
        """按 15% 系统 / 30% 记忆 / 40% 历史 / 15% 动态分配预算并顺延余量。"""
        total = max(200, total_budget)
        base_sys = int(total * 0.15)
        base_recall = int(total * 0.30)
        base_history = int(total * 0.40)
        base_dyn = max(0, total - base_sys - base_recall - base_history)

        remaining_after_fixed = max(0, total - sys_tokens - dynamic_tokens)
        if remaining_after_fixed == 0:
            return 0, 0

        # 未使用到的系统 + 动态额度优先让给本场历史，再让给记忆召回
        spare_fixed = max(0, base_sys - sys_tokens) + max(
            0, base_dyn - dynamic_tokens
        )
        # 若系统或动态超支，先按比例压缩其余额度以守住总预算上限
        over_fixed = max(0, (sys_tokens + dynamic_tokens) - (base_sys + base_dyn))
        recall_cap = base_recall
        history_cap = base_history + spare_fixed
        if over_fixed > 0:
            shrink_hist = min(history_cap, over_fixed // 2)
            shrink_rec = min(recall_cap, over_fixed - shrink_hist)
            history_cap = max(0, history_cap - shrink_hist)
            recall_cap = max(0, recall_cap - shrink_rec)
            if recall_cap + history_cap > remaining_after_fixed:
                history_cap = int(remaining_after_fixed * 0.57)
                recall_cap = remaining_after_fixed - history_cap

        if history_tokens is not None and recall_tokens is not None:
            if history_tokens < history_cap:
                spare_hist = history_cap - history_tokens
                history_cap = history_tokens
                recall_cap += spare_hist
            elif recall_tokens < recall_cap:
                spare_rec = recall_cap - recall_tokens
                recall_cap = recall_tokens
                history_cap += spare_rec

        if recall_cap + history_cap > remaining_after_fixed:
            overflow = (recall_cap + history_cap) - remaining_after_fixed
            cut_rec = min(recall_cap, overflow)
            recall_cap -= cut_rec
            overflow -= cut_rec
            history_cap = max(0, history_cap - overflow)

        return max(0, recall_cap), max(0, history_cap)

    # -------------------------------------------------------------- 四路记忆召回
    def _all_events_map(self) -> dict[str, WorldEvent]:
        if self._repo is not None:
            return {evt.id: evt for evt in self._repo.list_events()}
        return {evt.id: evt for evt in self._state.list_events()}

    def _get_event_safe(self, event_id: str) -> WorldEvent | None:
        if self._repo is not None:
            try:
                return self._repo.get_event(event_id)
            except FileNotFoundError:
                return None
        for evt in self._state.list_events():
            if evt.id == event_id:
                return evt
        return None

    def _character_summaries(
        self, character_id: str, scene: Scene | None = None
    ) -> list[SummaryNode]:
        if self._repo is not None:
            result = list(self._repo.list_summaries(character_id))
            if scene is not None and scene.arc_id is not None:
                result.extend(self._repo.list_summaries_for_arc(scene.arc_id))
                vol_id = self._repo.volume_for_arc(scene.arc_id)
                if vol_id is not None:
                    result.extend(self._repo.list_summaries_for_volume(vol_id))
            return result
        all_nodes = self._state.list_summaries()
        arc_id = scene.arc_id if scene is not None else None
        vol_id = None
        if arc_id is not None:
            for vol in self._state.load_volumes().volumes:
                if any(a.id == arc_id for a in vol.arcs):
                    vol_id = vol.id
                    break
        return [
            node
            for node in all_nodes
            if node.owner_character_id == character_id
            or (arc_id is not None and node.arc_id == arc_id)
            or (vol_id is not None and node.volume_id == vol_id)
        ]

    @staticmethod
    def _event_visible_to(event: WorldEvent, character_id: str) -> bool:
        return event.visible_to is None or character_id in event.visible_to

    def _is_entry_observer_safe(
        self,
        text: str,
        character: Character,
        scene: Scene | None,
        allowed_phrases: Sequence[str],
        *,
        precomputed_spec: ObserverSecuritySpec | None = None,
    ) -> bool:
        try:
            self._knowledge.assert_observer_text_safe(
                text,
                character,
                scene=scene,
                allowed_phrases=allowed_phrases,
                precomputed_spec=precomputed_spec,
                location="记忆召回条目",
            )
            return True
        except ContextIsolationError:
            return False

    def recall(
        self,
        character: Character,
        scene: Scene,
        *,
        current_day: int,
        recall_budget: int | None = None,
    ) -> RecallResult:
        """四路记忆召回：
        ① 钉住记忆（<=12）+ 核心承诺（<=5）
        ④ 分层摘要（角色/弧线/卷各最新 1~2 条）
        ② 实体触发召回（relevant 实体 -> 倒排索引 -> top 10）
        ③ 近期记忆（未被摘要覆盖的最近 6 条）
        """
        summaries = self._character_summaries(character.id, scene)
        opt_sig = tuple(
            (cid, opt.persona_id, opt.hidden_presence)
            for cid, opt in sorted(scene.participant_options.items())
        )
        cache_key = (
            scene.scene_id,
            scene.arc_id,
            tuple(scene.participants),
            tuple(scene.exited_participants),
            scene.location,
            scene.location_id,
            scene.initial_conflict,
            opt_sig,
            character.id,
            len(character.memories),
            tuple(
                (m.event_id, m.pinned, m.importance)
                for m in character.memories
            ),
            tuple(character.core_commitments),
            tuple(s.id for s in summaries),
            current_day,
            recall_budget,
        )
        cached = self._recall_cache.get(cache_key)
        if cached is not None:
            return RecallResult(
                text=cached.text,
                recalled_event_ids=cached.recalled_event_ids,
                cache_hit=True,
            )

        spec = self._knowledge.security_spec_for(character, scene=scene)
        allowed = [
            *self._context.revealed_opportunity_phrases(
                scene, character_id=character.id, include_details=True
            ),
            *self._context.revealed_event_phrases(
                scene, character_id=character.id
            ),
            *character.revealed_phrases,
            *spec.allowed_phrases,
            *self._knowledge.public_fact_phrases(),
        ]

        mem_by_event: dict[str, MemoryRef] = {
            m.event_id: m for m in character.memories
        }
        covered_ids: set[str] = set()
        for node in summaries:
            covered_ids.update(node.covered_event_ids)

        # 若既无事件库记忆/承诺/摘要，也无相关事件，回落兼容 V1.6 private_memory 窗口
        relevant = self._knowledge.relevant_entity_ids(character, scene=scene)
        visible_entity_events: list[WorldEvent] | None = None
        if (
            not character.memories
            and not character.core_commitments
            and not summaries
        ):
            entity_events = (
                self._repo.events_for_entities(relevant, copy=False)
                if self._repo is not None
                else [
                    evt
                    for evt in self._state.list_events()
                    if set(evt.entity_tags) & relevant
                    or set(evt.participant_ids) & relevant
                    or (evt.location_id is not None and evt.location_id in relevant)
                    or evt.source_scene_id in relevant
                ]
            )
            visible_entity_events = [
                evt
                for evt in entity_events
                if self._event_visible_to(evt, character.id)
            ]
            if not visible_entity_events:
                legacy = character.private_memory[-MEMORY_WINDOW:]
                legacy_text = "\n".join(legacy) if legacy else "（暂无）"
                result = RecallResult(text=legacy_text, recalled_event_ids=())
                self._recall_cache[cache_key] = result
                return result

        used_event_ids: set[str] = set()
        used_summary_ids: set[str] = set()

        # ① 钉住记忆 + 核心承诺
        commitments = [
            item
            for item in character.core_commitments
            if self._is_entry_observer_safe(
                item, character, scene, allowed, precomputed_spec=spec
            )
        ]
        pinned_lines: list[tuple[str, str]] = []
        for mem in character.memories:
            if not mem.pinned:
                continue
            if len(pinned_lines) >= MAX_PINNED_MEMORIES:
                break
            evt = self._get_event_safe(mem.event_id)
            day_prefix = f"[第{evt.day}天] " if evt is not None else ""
            entry = f"{day_prefix}{mem.note}"
            if self._is_entry_observer_safe(
                entry, character, scene, allowed, precomputed_spec=spec
            ):
                pinned_lines.append((mem.event_id, entry))
                used_event_ids.add(mem.event_id)

        # ④ 分层摘要（character / arc / volume 各最新 2 条）
        summary_lines: list[tuple[str, str]] = []
        for scope in ("volume", "arc", "character"):
            scoped = [node for node in summaries if node.scope == scope]
            scoped.sort(key=lambda item: (item.day_end, item.day_start))
            for node in scoped[-2:]:
                if node.id in used_summary_ids:
                    continue
                if node.event_id is not None:
                    used_event_ids.add(node.event_id)
                label = {
                    "character": "阶段摘要",
                    "arc": "弧线摘要",
                    "volume": "卷摘要",
                }[scope]
                entry = (
                    f"[{label} 第{node.day_start}~{node.day_end}天] "
                    f"{node.content}"
                )
                if self._is_entry_observer_safe(
                    entry, character, scene, allowed, precomputed_spec=spec
                ):
                    summary_lines.append((node.id, entry))
                    used_summary_ids.add(node.id)

        # ② 实体触发召回（top 10）：以非自身的相关实体命中为主（地点/物品/势力/对手），
        # 避免“仅因主角自己出场”把近期无关事件全部塞进 ② 而挤掉 ③ 近期记忆或远期核心往事
        non_self_relevant = relevant - {character.id}
        if self._repo is not None:
            trigger_events = self._repo.events_for_entities(
                non_self_relevant, copy=False
            )
        else:
            fallback_events = (
                visible_entity_events
                if visible_entity_events is not None
                else [
                    evt
                    for evt in self._state.list_events()
                    if self._event_visible_to(evt, character.id)
                ]
            )
            trigger_events = [
                evt
                for evt in fallback_events
                if any(
                    x in non_self_relevant
                    for x in (
                        *evt.entity_tags,
                        *evt.participant_ids,
                        evt.location_id,
                        evt.source_scene_id,
                    )
                    if x is not None
                )
            ]
        scored_candidates: list[tuple[int, float, int, WorldEvent, str]] = []
        for evt in trigger_events:
            if not self._event_visible_to(evt, character.id):
                continue
            if evt.id in used_event_ids:
                continue
            if evt.kind == "summary" and evt.id not in mem_by_event:
                continue
            overlap_ids = {
                x
                for x in (
                    *evt.entity_tags,
                    *evt.participant_ids,
                    evt.location_id,
                    evt.source_scene_id,
                )
                if x is not None and x in non_self_relevant
            }
            overlap = len(overlap_ids)
            if overlap == 0:
                continue
            ref = mem_by_event.get(evt.id)
            eff_importance = ref.importance if ref is not None else evt.importance
            age_days = max(0, current_day - evt.day)
            decay = 1.0 / (1.0 + age_days / 30.0)
            score = (
                eff_importance * (1.0 + 0.5 * overlap) * decay
                + (1.5 if ref is not None else 0.0)
            )
            body = ref.note if ref is not None else evt.summary
            entry = f"[第{evt.day}天·{evt.kind}] {body}"
            scored_candidates.append(
                (1 if ref is not None else 0, score, evt.day, evt, entry)
            )
        scored_candidates.sort(
            key=lambda item: (item[0], item[1], item[2]), reverse=True
        )
        entity_lines: list[tuple[str, str]] = []
        for _, _, _, evt, entry in scored_candidates:
            if evt.id in used_event_ids:
                continue
            if not self._is_entry_observer_safe(
                entry, character, scene, allowed, precomputed_spec=spec
            ):
                continue
            entity_lines.append((evt.id, entry))
            used_event_ids.add(evt.id)
            if len(entity_lines) >= 10:
                break

        # ③ 近期记忆（未被摘要覆盖的最近 6 条）
        recent_lines: list[tuple[str, str]] = []
        for mem in reversed(character.memories):
            if mem.event_id in used_event_ids or mem.event_id in covered_ids:
                continue
            evt = self._get_event_safe(mem.event_id)
            day_prefix = f"[第{evt.day}天] " if evt is not None else ""
            entry = f"{day_prefix}{mem.note}"
            if not self._is_entry_observer_safe(
                entry, character, scene, allowed, precomputed_spec=spec
            ):
                continue
            recent_lines.append((mem.event_id, entry))
            used_event_ids.add(mem.event_id)
            if len(recent_lines) >= 6:
                break

        def render_sections(
            c_items: list[str],
            p_items: list[tuple[str, str]],
            s_items: list[tuple[str, str]],
            e_items: list[tuple[str, str]],
            r_items: list[tuple[str, str]],
        ) -> str:
            blocks: list[str] = []
            if c_items or p_items:
                sec1 = ["【核心承诺与铭记】"]
                sec1.extend(f"- [承诺] {item}" for item in c_items)
                sec1.extend(f"- [铭记] {line}" for _, line in p_items)
                blocks.append("\n".join(sec1))
            if s_items:
                sec4 = ["【阶段脉络摘要】"]
                sec4.extend(f"- {line}" for _, line in s_items)
                blocks.append("\n".join(sec4))
            if e_items:
                sec2 = ["【相关往事召回】"]
                sec2.extend(f"- {line}" for _, line in e_items)
                blocks.append("\n".join(sec2))
            if r_items:
                sec3 = ["【近期记忆】"]
                sec3.extend(f"- {line}" for _, line in r_items)
                blocks.append("\n".join(sec3))
            return "\n\n".join(blocks) if blocks else "（暂无）"

        # 预算裁剪：按 ③ → ② → ④ → ① 逆序裁剪直到 <= recall_budget
        cur_commitments = list(commitments)
        cur_pinned = list(pinned_lines)
        cur_summaries = list(summary_lines)
        cur_entities = list(entity_lines)
        cur_recent = list(recent_lines)
        text = render_sections(
            cur_commitments, cur_pinned, cur_summaries, cur_entities, cur_recent
        )
        if recall_budget is not None and estimate_tokens(text) > recall_budget:
            while estimate_tokens(text) > recall_budget and cur_recent:
                cur_recent.pop()
                text = render_sections(
                    cur_commitments,
                    cur_pinned,
                    cur_summaries,
                    cur_entities,
                    cur_recent,
                )
            while estimate_tokens(text) > recall_budget and cur_entities:
                cur_entities.pop()
                text = render_sections(
                    cur_commitments,
                    cur_pinned,
                    cur_summaries,
                    cur_entities,
                    cur_recent,
                )
            while estimate_tokens(text) > recall_budget and cur_summaries:
                cur_summaries.pop(0)
                text = render_sections(
                    cur_commitments,
                    cur_pinned,
                    cur_summaries,
                    cur_entities,
                    cur_recent,
                )
            while estimate_tokens(text) > recall_budget and cur_pinned:
                cur_pinned.pop()
                text = render_sections(
                    cur_commitments,
                    cur_pinned,
                    cur_summaries,
                    cur_entities,
                    cur_recent,
                )
            if estimate_tokens(text) > recall_budget and cur_commitments:
                while (
                    estimate_tokens(text) > recall_budget and cur_commitments
                ):
                    cur_commitments.pop()
                    text = render_sections(
                        cur_commitments,
                        cur_pinned,
                        cur_summaries,
                        cur_entities,
                        cur_recent,
                    )

        recalled_ids = tuple(
            dict.fromkeys(
                [
                    *(eid for eid, _ in cur_pinned),
                    *(eid for eid, _ in cur_entities),
                    *(eid for eid, _ in cur_recent),
                ]
            )
        )
        result = RecallResult(text=text, recalled_event_ids=recalled_ids)
        self._recall_cache[cache_key] = result
        return result

    # -------------------------------------------------------------- 场内长历史折叠
    def _visible_event_lines(
        self, character: Character, scene: Scene
    ) -> list[str]:
        lines: list[str] = []
        for event in scene.events:
            if event.visible_to is not None and character.id not in event.visible_to:
                continue
            if (
                event.actor_id is not None
                and event.actor_id != character.id
                and scene.is_hidden_presence(event.actor_id)
                and character.id not in scene.hidden_aware_ids(event.actor_id)
            ):
                continue
            if event.type == "DIVINE_INJECT":
                lines.append(f"【天道事件】{event.referee_result}")
            elif event.actor_id == character.id:
                lines.append(
                    f"【你的内心】{event.private_thought}\n"
                    f"【你的言行】{event.speech}（{event.referee_result}）"
                )
            else:
                actor_name = event.actor_name or event.actor_id or "未知角色"
                lines.append(
                    f"【{actor_name}】{event.speech}（{event.referee_result}）"
                )
        return lines

    async def prepare_scene_history(
        self,
        world: World,
        character: Character,
        scene: Scene,
        *,
        history_budget: int | None = None,
    ) -> str:
        """历史未超预算时零 LLM 原样输出；超预算时用快模型折叠早期轮次并安检。"""
        full_text = self._context.format_visible_history(character, scene)
        if (
            history_budget is None
            or estimate_tokens(full_text) <= max(0, history_budget)
        ):
            return full_text
        effective_budget = max(80, history_budget)

        lines = self._visible_event_lines(character, scene)
        if len(lines) <= 2:
            return full_text

        # 按预算动态决定尾部原文保留条数（至少 2 条，默认至多 6 条）
        keep_recent = min(6, len(lines) - 1)
        while keep_recent > 2:
            tail_tokens = estimate_tokens("\n".join(lines[-keep_recent:]))
            if tail_tokens <= int(effective_budget * 0.65):
                break
            keep_recent -= 1

        older = lines[:-keep_recent]
        recent = lines[-keep_recent:]
        fold_key = (scene.scene_id, character.id, len(older), older[-1])
        folded = self._fold_cache.get(fold_key)
        if folded is None and self._gateway is not None:
            older_text = "\n".join(older)
            prompt = (
                "请在不泄露任何未参与或他人私密信息的前提下，"
                "把以下本场早期已发生事件压缩为简明前情提要（控制在 150 字以内）：\n\n"
                f"{older_text}\n\n"
                '只输出合法 JSON：{"folded_summary": "本场前情摘要"}'
            )
            output = await self._gateway.complete_structured(
                [{"role": "user", "content": prompt}],
                HistoryFoldOutput,
                tier="fast",
                temperature=0.2,
                operation="fold_history",
                scene_id=scene.scene_id,
                character_id=character.id,
            )
            folded = output.folded_summary.strip()
            self._validate_character_safe_text(
                folded,
                world,
                character,
                scene=scene,
                location=f"{character.immutable_core.name} 的本场前情折叠",
            )
            self._fold_cache[fold_key] = folded

        if not folded:
            folded = "；".join(
                line.replace("\n", " ")[:40] for line in older[:3]
            )

        combined = (
            f"【本场前情摘要】\n{folded}\n\n【最近轮次】\n"
            + "\n".join(recent)
        )
        while (
            estimate_tokens(combined) > effective_budget and len(recent) > 1
        ):
            recent = recent[1:]
            combined = (
                f"【本场前情摘要】\n{folded}\n\n【最近轮次】\n"
                + "\n".join(recent)
            )
        if estimate_tokens(combined) > effective_budget:
            max_fold_chars = max(40, effective_budget // 2)
            trimmed_fold = folded[:max_fold_chars]
            combined = (
                f"【本场前情摘要】\n{trimmed_fold}\n\n【最近轮次】\n"
                + "\n".join(recent)
            )
        return combined

    # -------------------------------------------------------------- 阶段分层摘要
    async def maybe_summarize_character(
        self,
        world: World,
        character: Character,
        *,
        scene: Scene | None = None,
        threshold: int = 30,
        batch_size: int = 20,
        force: bool = False,
    ) -> tuple[SummaryNode, WorldEvent] | None:
        """未被摘要覆盖记忆 > 30 条时，由快模型压缩最旧 20 条为角色阶段摘要。"""
        if self._gateway is None:
            return None
        existing_summaries = self._character_summaries(character.id)
        covered_ids = {
            eid for node in existing_summaries for eid in node.covered_event_ids
        }
        uncovered = [
            mem for mem in character.memories if mem.event_id not in covered_ids
        ]
        if not force and len(uncovered) <= threshold:
            return None
        if not uncovered:
            return None

        batch = uncovered[:batch_size]
        lines: list[str] = []
        days: list[int] = []
        for mem in batch:
            evt = self._get_event_safe(mem.event_id)
            day = evt.day if evt is not None else world.clock.current_day
            days.append(day)
            lines.append(f"- [第{day}天·重要度{mem.importance}] {mem.note}")

        prompt = (
            f"请站在角色【{character.immutable_core.name}】的主观视角，"
            f"把以下 {len(batch)} 条过往经历压缩为一段连贯的阶段记忆摘要（150 字以内，"
            "不得提及你未曾获知的秘密或他人内心）：\n\n"
            + "\n".join(lines)
            + '\n\n只输出合法 JSON：{"summary": "角色主观阶段摘要"}'
        )
        output = await self._gateway.complete_structured(
            [{"role": "user", "content": prompt}],
            StageSummaryOutput,
            tier="fast",
            temperature=0.3,
            operation="memory_summarize",
            scene_id=scene.scene_id if scene is not None else None,
            character_id=character.id,
        )
        summary_text = output.summary.strip()
        self._validate_character_safe_text(
            summary_text,
            world,
            character,
            scene=scene,
            location=f"{character.immutable_core.name} 的阶段记忆摘要",
        )

        day_start = min(days) if days else world.clock.current_day
        day_end = max(days) if days else world.clock.current_day
        summary_id = f"sum_{uuid.uuid4().hex[:8]}"
        summary_event = WorldEvent(
            id=self.new_event_id("evt_sum"),
            day=day_end,
            kind="summary",
            summary=summary_text,
            location_id=character.location_id,
            participant_ids=[character.id],
            entity_tags=[character.id]
            + ([character.location_id] if character.location_id else []),
            importance=4,
            visible_to=[character.id],
        )
        node = SummaryNode(
            id=summary_id,
            scope="character",
            owner_character_id=character.id,
            day_start=day_start,
            day_end=day_end,
            covered_event_ids=[mem.event_id for mem in batch],
            content=summary_text,
            event_id=summary_event.id,
        )
        return node, summary_event

    # -------------------------------------------------------------- 世界常识摘要草案
    async def draft_world_rules_summary(
        self, world: World
    ) -> WorldRulesSummaryOutput:
        if self._gateway is None:
            raise RuntimeError("MemoryService 缺少 gateway，无法提炼世界常识摘要")
        prompt = (
            "请把以下世界硬规则提炼为所有普通角色理应知道的“世界常识摘要”（120 字以内，"
            "只保留修炼/生存常识，严禁写入具体场景秘密、幕后真相或人物隐私）：\n\n"
            f"世界名：{world.meta.title}\n"
            f"世界规则：\n{world.world_rules}\n\n"
            '只输出合法 JSON：{"character_rules_summary": "角色可知的世界常识摘要"}'
        )
        output = await self._gateway.complete_structured(
            [{"role": "user", "content": prompt}],
            WorldRulesSummaryOutput,
            tier="fast",
            temperature=0.2,
            operation="world_rules_summary",
        )
        scenes = (
            self._repo.list_scenes()
            if self._repo is not None
            else self._state.list_scenes()
        )
        forbidden_thoughts = (
            self._repo.all_other_private_thoughts()
            if self._repo is not None
            else [
                thought
                for sc in scenes
                for thought in self._context.other_private_thoughts(sc)
            ]
        )
        allowed = self._context.public_rumor_allowlist(
            scenes,
            [rumor.content for rumor in world.macro_state.public_rumors],
        )
        public_facts = self._knowledge.public_fact_phrases()
        self._context.assert_no_world_secret(
            output.character_rules_summary,
            scenes,
            allowed_phrases=allowed,
            allowed_truth_phrases=public_facts,
            forbidden_private_thoughts=forbidden_thoughts,
        )
        self._knowledge.assert_observer_text_safe(
            output.character_rules_summary,
            None,
            allowed_phrases=[*allowed, *public_facts],
            forbidden_private_thoughts=forbidden_thoughts,
            include_all_non_public=True,
            location="世界常识摘要",
        )
        return output

    # -------------------------------------------------------------- 内部安检
    def _validate_character_safe_text(
        self,
        text: str,
        world: World,
        character: Character,
        *,
        scene: Scene | None,
        location: str,
    ) -> None:
        spec = self._knowledge.security_spec_for(character, scene=scene)
        public_facts = self._knowledge.public_fact_phrases()
        allowed = [
            *(
                self._context.revealed_opportunity_phrases(
                    scene, character_id=character.id, include_details=True
                )
                if scene is not None
                else ()
            ),
            *(
                self._context.revealed_event_phrases(
                    scene, character_id=character.id
                )
                if scene is not None
                else ()
            ),
            *character.revealed_phrases,
            *spec.allowed_phrases,
            *public_facts,
        ]
        known = self._context.character_known_phrases(character)
        forbidden = list(
            dict.fromkeys(
                [
                    *(
                        self._context.other_private_thoughts(
                            scene, exclude_character_id=character.id
                        )
                        if scene is not None
                        else ()
                    ),
                    *spec.forbidden_private_thoughts,
                ]
            )
        )
        extra_secrets = (
            ()
            if scene is not None
            else (
                self._repo.all_scene_secret_phrases()
                if self._repo is not None
                else [
                    phrase
                    for sc in self._state.list_scenes()
                    for phrase in self._context.scene_secret_phrases(sc)
                ]
            )
        )
        self._context.assert_agent_output_safe(
            text,
            world,
            scene,
            allowed_phrases=allowed,
            forbidden_private_thoughts=forbidden,
            known_phrases=known,
            extra_secret_phrases=extra_secrets,
            location=location,
        )
        self._knowledge.assert_observer_text_safe(
            text,
            character,
            scene=scene,
            allowed_phrases=allowed,
            forbidden_private_thoughts=forbidden,
            location=location,
        )
