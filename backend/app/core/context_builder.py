"""上下文装配器：角色可见信息的物理隔离与 Prompt Caching 友好排序。"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from jinja2 import ChoiceLoader, Environment, FileSystemLoader, StrictUndefined

from app.core.secret_text import (
    contains_secret,
    normalize_secret_text,
)
from app.schemas.agent_io import PickActorParticipant
from app.schemas.character import Character
from app.schemas.common import ChatMessage
from app.schemas.lore import LoreEntry
from app.schemas.scene import Scene, SceneEvent
from app.schemas.world import RumorItem, World

PROMPTS_DIR = Path(__file__).resolve().parents[1] / "prompts"
MEMORY_WINDOW = 15

_SECRET_CLAUSE_SEPARATORS = re.compile(r"[。；;：:\n，,、]+")
_SECRET_CLAUSE_PREFIX = re.compile(r"^\s*\d+[.、]\s*")

logger = logging.getLogger(__name__)


class ContextIsolationError(RuntimeError):
    """上下文即将泄露 hidden_truth、隐藏机缘或他人内心时中止请求。"""


class ContextBuilder:
    """把世界/角色/场景装配为角色 Agent 的 Messages。

    Agent 过滤契约：
    - 角色演戏 / 复盘 / 蜕变：`format_visible_history(character, scene)`
      （包含自己的内心，不含他人内心）。
    - 物理裁判：`format_referee_history(scene)`（裁判全知，含所有客观事件，
      绝不含任何 private_thought）。
    - 自动选角：`format_pick_history(scene)`（只含对全场广播的客观事件，
      排除无人可见与仅部分角色可见的事件）。
    """

    def __init__(
        self,
        prompts_dir: Path | None = None,
        override_dir: Path | None = None,
    ) -> None:
        self.prompts_dir = (prompts_dir or PROMPTS_DIR).resolve()
        self.override_dir = (
            override_dir.expanduser().resolve() if override_dir else None
        )
        self._env = self._build_env()

    def _build_env(self) -> Environment:
        loaders: list[FileSystemLoader] = []
        if self.override_dir is not None:
            loaders.append(FileSystemLoader(str(self.override_dir)))
        loaders.append(FileSystemLoader(str(self.prompts_dir)))
        env = Environment(
            loader=ChoiceLoader(loaders),
            autoescape=False,
            undefined=StrictUndefined,
        )
        env.filters["json_pretty"] = self._json_pretty
        return env

    def reload_prompts(self) -> None:
        """Prompt 覆盖保存后重建 Environment，清除模板缓存。"""
        self._env = self._build_env()

    def render(self, template_name: str, **context: Any) -> str:
        return self._env.get_template(template_name).render(**context).strip()

    def build_character_messages(
        self,
        world: World,
        character: Character,
        scene: Scene,
        *,
        known_names: Mapping[str, str] | None = None,
        lore_entries: Iterable[LoreEntry] = (),
        all_scenes: Iterable[Scene] | None = None,
        director_note: str | None = None,
        observer_allowed_phrases: Iterable[str] = (),
        observer_forbidden_phrases: Iterable[str] = (),
        observer_forbidden_true_names: Iterable[str] = (),
        observer_private_thoughts: Iterable[str] = (),
        visible_participant_ids: Iterable[str] | None = None,
        public_fact_phrases: Iterable[str] = (),
        memory_block_override: str | None = None,
        history_text_override: str | None = None,
        world_rules_summary: str | None = None,
    ) -> list[ChatMessage]:
        """按“静态 → 场景级 → 逐轮递增 → 每轮动态”的顺序拼装。

        隔离规则：
        1. 绝不注入 `scene.hidden_truth` 或 `scene.hidden_opportunities`；
        2. 绝不注入他人 `private_thought`；
        3. `visible_to=None` 为全场广播，`[]` 为无人可见，
           `[char_id, ...]` 为显式子集；
        4. `character.inventory` 属于场内会变化的动态状态，放在末尾
           动态 User 消息中，避免破坏前缀缓存。

        `all_scenes` 应包含**全部场景**：Lorebook 是跨场景的全局词条，
        只传当前场景会漏掉其他场景的秘密。生产调用方必须传入
        `StateManager.list_scenes()`；`None` 仅保留给不涉及 Lorebook 的
        测试/旧调用，不应在生产路径使用。
        """
        if character.id not in scene.participants:
            raise ValueError(
                f"角色 {character.id} 不在场景 {scene.scene_id} 的参与者中"
            )

        names = self._resolve_names(character, scene, known_names)
        if memory_block_override is not None:
            memory_block = memory_block_override or "（暂无）"
        else:
            recent_memory = character.private_memory[-MEMORY_WINDOW:]
            memory_block = "\n".join(recent_memory) if recent_memory else "（暂无）"
        scene_intro = self._format_scene_intro(
            world,
            scene,
            names,
            visible_participant_ids=visible_participant_ids,
        )
        history_text = (
            history_text_override
            if history_text_override is not None
            else self.format_visible_history(character, scene)
        )
        obs_allowed = self._dedupe(
            [*observer_allowed_phrases, *public_fact_phrases]
        )
        obs_forbidden = self._dedupe(list(observer_forbidden_phrases))
        obs_true_names = self._dedupe(list(observer_forbidden_true_names))
        obs_thoughts = self._dedupe(list(observer_private_thoughts))
        # 纵深防御：即使词条来自导入/旧存档而绕过了写入安检，也绝不把
        # 任一场景的隐藏真相、秘密关键词或隐藏机缘细节注入角色动态尾部。
        lore_list = list(lore_entries)
        if lore_list:
            scene_pool = self._scene_pool(scene, all_scenes)
            safe_lore_entries = self.filter_character_lore_entries(
                world,
                character,
                scene_pool,
                lore_list,
                forbidden_private_thoughts=[
                    *obs_thoughts,
                    *(
                        thought
                        for item in scene_pool
                        for thought in self.other_private_thoughts(
                            item,
                            exclude_character_id=character.id,
                        )
                    ),
                ],
                extra_allowed_phrases=obs_allowed,
            )
        else:
            safe_lore_entries = []

        rules_summary = (
            world_rules_summary
            if world_rules_summary is not None
            else (world.character_rules_summary or "")
        )
        system_prompt = self.render(
            "character_system.j2",
            tone=world.meta.tone,
            world_rules_summary=rules_summary,
            core=character.immutable_core,
            profile=character.evolving_profile,
            scene_mode=scene.mode,
        )
        dynamic_tail = self.render(
            "character_tail.j2",
            cognitive=character.cognitive_card,
            rels=character.relationships,
            prog=character.progression,
            status=character.status,
            inventory=character.inventory,
            local_state_text=self._format_local_state(scene.local_state),
            ticking_clocks=scene.ticking_clocks,
            known_names=names,
            lore_entries=safe_lore_entries,
            director_note=director_note,
        )

        messages: list[ChatMessage] = [
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": f"过往记忆：\n{memory_block}\n\n{scene_intro}",
            },
            {"role": "user", "content": f"本场已发生：\n{history_text}"},
            {"role": "user", "content": dynamic_tail},
        ]
        self._assert_static_no_leak(
            world,
            character,
            scene,
            system_prompt,
            scene_intro,
            extra_allowed_phrases=obs_allowed,
            public_fact_phrases=public_fact_phrases,
        )
        self._assert_no_leak(
            world,
            character,
            scene,
            messages,
            observer_allowed_phrases=obs_allowed,
            observer_forbidden_phrases=obs_forbidden,
            observer_forbidden_true_names=obs_true_names,
            observer_private_thoughts=obs_thoughts,
        )
        return messages

    def format_visible_history(self, character: Character, scene: Scene) -> str:
        """角色视角历史：只输出其有权知道的事件，他人内心一律剔除。"""
        if character.id not in scene.participants:
            raise ValueError(
                f"角色 {character.id} 不在场景 {scene.scene_id} 的参与者中"
            )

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
                lines.append(f"【{actor_name}】{event.speech}（{event.referee_result}）")

        return "\n".join(lines) if lines else "本场尚无公开事件。"

    def format_referee_history(self, scene: Scene) -> str:
        """裁判视角：所有客观事件（含无人可见/私密子集），绝不含任何内心。"""
        return self._format_objective_history(scene, broadcast_only=False)

    def format_pick_history(self, scene: Scene) -> str:
        """选角视角：只含对当前在场可见全员广播的客观事件，排除隐匿者与秘密事件。"""
        audience = set(scene.public_active_participants())
        lines: list[str] = []
        for event in scene.events:
            if event.actor_id is not None and scene.is_hidden_presence(
                event.actor_id
            ):
                continue
            if not self._is_broadcast(event, audience):
                continue
            if event.type == "DIVINE_INJECT":
                lines.append(f"【天道事件】{event.referee_result}")
            else:
                actor_name = event.actor_name or event.actor_id or "未知角色"
                lines.append(
                    f"【{actor_name}】{event.speech}（{event.referee_result}）"
                )
        return "\n".join(lines) if lines else "本场尚无公开事件。"

    def format_public_history(self, scene: Scene) -> str:
        """公开历史：只含对全场广播的客观事件，供公开传闻生成使用。"""
        return self._format_objective_history(
            scene,
            broadcast_only=True,
            active_only=False,
        )

    def find_unallowed_secret_candidates(
        self,
        text: str,
        world: World,
        scene: Scene,
        *,
        allowed_phrases: Iterable[str] = (),
        extra_secret_phrases: Iterable[str] = (),
    ) -> list[str]:
        """提取文本中命中的未授权秘密候选短语（严格排除他人内心）。

        返回的短语直接截取自 `text` 原文，确保用户勾选加入 `reveal_phrases`
        后必然满足 `phrase in event_text` 且按正文出现顺序去重。
        若较短候选被同一文本中更长的已命中候选包含，仅保留更长候选，
        避免用户勾选短词后仍因长子句命中而被拒。
        """
        phrases = self._dedupe(
            [*self._hard_secret_phrases(scene), *extra_secret_phrases]
        )
        allowed = [
            *allowed_phrases,
            *self.public_revealed_phrases(
                world,
                scene,
                extra_phrases=extra_secret_phrases,
            ),
        ]
        normalized_allowed = {
            normalized
            for normalized in (
                normalize_secret_text(item)
                for item in self._dedupe(list(allowed))
            )
            if normalized
        }

        norm_chars: list[str] = []
        orig_indices: list[int] = []
        for idx, ch in enumerate(text):
            norm = normalize_secret_text(ch)
            for nc in norm:
                norm_chars.append(nc)
                orig_indices.append(idx)
        normalized_text = "".join(norm_chars)

        matches: list[tuple[int, int, str]] = []
        for phrase in phrases:
            needle = normalize_secret_text(phrase)
            if not needle or needle in normalized_allowed:
                continue
            pos = normalized_text.find(needle)
            if pos == -1:
                continue
            if any(
                needle in item and item in normalized_text
                for item in normalized_allowed
            ):
                continue
            start_orig = orig_indices[pos]
            end_orig = orig_indices[pos + len(needle) - 1] + 1
            exact_slice = text[start_orig:end_orig].strip()
            if not exact_slice:
                continue
            matches.append((start_orig, end_orig, exact_slice))

        # 若某个候选被更长的命中候选在原文中完整包含，剔除冗余短候选。
        maximal: list[tuple[int, str]] = []
        seen_norm: set[str] = set()
        for start, _end, candidate in matches:
            cand_norm = normalize_secret_text(candidate)
            if not cand_norm or cand_norm in seen_norm:
                continue
            covered = any(
                cand_norm != normalize_secret_text(other)
                and cand_norm in normalize_secret_text(other)
                for _s, _e, other in matches
            )
            if covered:
                continue
            seen_norm.add(cand_norm)
            maximal.append((start, candidate))

        maximal.sort(key=lambda item: item[0])
        return [candidate for _pos, candidate in maximal]

    def assert_text_safe(
        self,
        text: str,
        world: World,
        scene: Scene | None = None,
        *,
        allowed_phrases: Iterable[str] = (),
        forbidden_private_thoughts: Iterable[str] = (),
        extra_secret_phrases: Iterable[str] = (),
        location: str = "模型输出",
    ) -> None:
        """输出侧安检：任何角色/公开文本都不得复述本场真相或他人内心。

        `scene` 为 None 时只检查 `extra_secret_phrases`（跨场景路径由调用方
        传入各场景 hidden_truth / 隐藏机缘提炼出的禁词）。传入 scene 时，
        会同时检查 `scene.hidden_truth` 与隐藏机缘的静态秘密。`allowed_phrases`
        用于放行本场已触发机缘的名称等「已经公开的线索」。
        """
        phrases = (
            self._hard_secret_phrases(scene)
            if scene is not None
            else []
        )
        phrases = self._dedupe([*phrases, *extra_secret_phrases])
        allowed = [
            *allowed_phrases,
            *self.public_revealed_phrases(
                world,
                scene,
                extra_phrases=extra_secret_phrases,
            ),
        ]
        self._raise_if_contains_unless_allowed(
            text,
            phrases,
            allowed,
            location,
        )
        for thought in forbidden_private_thoughts:
            if contains_secret(text, thought):
                raise ContextIsolationError(
                    f"{location}即将泄露他人的 private_thought"
                )

    def assert_agent_output_safe(
        self,
        text: str,
        world: World,
        scene: Scene | None = None,
        *,
        allowed_phrases: Iterable[str] = (),
        forbidden_private_thoughts: Iterable[str] = (),
        known_phrases: Iterable[str] = (),
        extra_secret_phrases: Iterable[str] = (),
        location: str = "角色输出",
    ) -> None:
        """角色侧输出/上下文安检：不把 trigger_condition/reward 当禁词。

        trigger/reward 是裁判侧规则，角色自然说出相同动作不应判为泄漏；
        机缘名称与 `scene.hidden_truth` 仍然严格拦截。
        `known_phrases` 只放行角色自身已声明的字段（不含 private_memory），
        避免作者写在认知卡/瓶颈/关系印象里的内容被误判；记忆中的秘密必须
        通过 `Character.revealed_phrases`、本场揭示或公开机缘名授权。
        """
        # 本场 hidden truth 始终严格；角色自身字段不能为其开脱。
        strict_phrases = (
            self._scene_hidden_phrases(scene) if scene is not None else []
        )
        opportunity_phrases: list[str] = []
        if scene is not None:
            opportunity_phrases.extend(
                opportunity.name for opportunity in scene.hidden_opportunities
            )
        opportunity_phrases.extend(extra_secret_phrases)
        known = self._dedupe(list(known_phrases))
        # 角色自身字段/记忆中已有的机缘名视为已知，不再作为输出禁词。
        opportunity_phrases = [
            phrase
            for phrase in self._dedupe(opportunity_phrases)
            if not any(phrase in item for item in known)
        ]
        public = self.public_revealed_phrases(
            world,
            scene,
            extra_phrases=extra_secret_phrases,
        )
        self._raise_if_contains_unless_allowed(
            text,
            strict_phrases,
            [*allowed_phrases, *public],
            location,
        )
        self._raise_if_contains_unless_allowed(
            text,
            opportunity_phrases,
            [*allowed_phrases, *known, *public],
            location,
        )
        for thought in forbidden_private_thoughts:
            if contains_secret(text, thought):
                raise ContextIsolationError(
                    f"{location}即将泄露他人的 private_thought"
                )

    @staticmethod
    def active_public_rumors(world: World) -> list[RumorItem]:
        """返回当前天数下仍在保质期内的公开传闻。"""
        current_day = world.clock.current_day
        return [
            rumor
            for rumor in world.macro_state.public_rumors
            if rumor.expires_day >= current_day
        ]

    @classmethod
    def public_revealed_phrases(
        cls,
        world: World,
        scene: Scene | None = None,
        *,
        extra_phrases: Iterable[str] = (),
    ) -> list[str]:
        """返回已出现在世界公开传闻中的**机缘名**（跨场景公开 allowlist）。

        公开传闻只放行机缘名称；`scene.hidden_truth` 必须通过
        `inject.reveal_phrases` 显式揭示，不能被 PATCH 传闻隐式放行。
        `extra_phrases` 用于 scene=None 的路径（如日常简报）补入其他场景
        的隐藏机缘名，再判断它们是否已成为公开传闻。
        """
        phrases: list[str] = []
        if scene is not None:
            phrases.extend(
                opportunity.name for opportunity in scene.hidden_opportunities
            )
        phrases.extend(extra_phrases)
        public_text = "\n".join(
            rumor.content for rumor in cls.active_public_rumors(world)
        )
        return [
            phrase
            for phrase in cls._dedupe(phrases)
            if phrase and phrase in public_text
        ]

    @classmethod
    def public_rumor_allowlist(
        cls,
        scenes: Iterable[Scene],
        prior_public_rumors: Iterable[str] = (),
    ) -> list[str]:
        """天下公告板中允许出现的机缘名 / 已广播揭示短语。

        只承认三类来源，避免“候选传闻自己授权自己”：
        1. 旧公开传闻中已经出现过的机缘名（跨场景公开）；
        2. 任一场景中已对全场广播触发的机缘名；
        3. 任一场景中已对全场广播的 `inject.reveal_phrases`。
        """
        prior_text = "\n".join(prior_public_rumors)
        allowed: list[str] = []
        for scene in scenes:
            candidates = [
                *cls.revealed_opportunity_names(scene, broadcast_only=True),
                *cls.revealed_event_phrases(scene, broadcast_only=True),
                *[
                    opportunity.name
                    for opportunity in scene.hidden_opportunities
                    if opportunity.name in prior_text
                ],
            ]
            for phrase in candidates:
                cleaned = phrase.strip()
                if cleaned and cleaned not in allowed:
                    allowed.append(cleaned)
        return allowed

    def assert_no_world_secret(
        self,
        text: str,
        scenes: Iterable[Scene] = (),
        *,
        allowed_phrases: Iterable[str] = (),
        allowed_truth_phrases: Iterable[str] = (),
        forbidden_private_thoughts: Iterable[str] = (),
        location: str = "世界公开传闻",
    ) -> None:
        """天下公告板不得包含任何场景的未公开 hidden_truth 或未公开机缘名。

        `allowed_phrases` 仅用于机缘名称 / 揭示短语；`hidden_truth` 只能通过
        `allowed_truth_phrases`（公开化 Fact）放行。
        """
        scene_list = list(scenes)
        hidden = self._dedupe(
            [
                phrase
                for scene in scene_list
                for phrase in self._scene_hidden_phrases(scene)
            ]
        )
        self._raise_if_contains_unless_allowed(
            text,
            hidden,
            allowed_truth_phrases,
            location,
        )

        names = self._dedupe(
            [
                opportunity.name
                for scene in scene_list
                for opportunity in scene.hidden_opportunities
            ]
        )
        self._raise_if_contains_unless_allowed(
            text,
            names,
            allowed_phrases,
            location,
        )
        for thought in forbidden_private_thoughts:
            if contains_secret(text, thought):
                raise ContextIsolationError(
                    f"{location}即将泄露他人的 private_thought"
                )

    def assert_no_hidden_opportunity_details(
        self,
        text: str,
        scenes: Iterable[Scene] = (),
        *,
        allowed_phrases: Iterable[str] = (),
        location: str = "公开文本",
    ) -> None:
        """公开文本不得复述隐藏机缘的触发条件或奖励。

        机缘名称由 `assert_no_world_secret` 单独处理；这里只拦截
        `trigger_condition` / `reward`，避免把短名称误当细节。
        `allowed_phrases` 传入已广播触发/已显式揭示的细节。
        """
        phrases = self._dedupe(
            [
                phrase
                for scene in scenes
                for phrase in self.scene_opportunity_detail_phrases(scene)
            ]
        )
        self._raise_if_contains_unless_allowed(
            text,
            phrases,
            allowed_phrases,
            location,
        )

    @classmethod
    def scene_opportunity_detail_phrases(cls, scene: Scene) -> list[str]:
        """隐藏机缘的触发条件与奖励（仅长度 >= 3，降低短词误伤）。"""
        phrases: list[str] = []
        for opportunity in scene.hidden_opportunities:
            for value in (
                opportunity.trigger_condition,
                opportunity.reward,
            ):
                cleaned = value.strip()
                if len(cleaned) >= 3:
                    phrases.append(cleaned)
        return cls._dedupe(phrases)

    def assert_scene_setup_safe(
        self,
        world: World,
        scene: Scene,
        *,
        forbidden_private_thoughts: Iterable[str] = (),
        extra_secret_phrases: Iterable[str] = (),
        allowed_truth_phrases: Iterable[str] = (),
    ) -> None:
        """建场时检查角色可见的场景字段，避免第 1 轮才 500。"""
        forbidden = list(forbidden_private_thoughts)
        extra = list(extra_secret_phrases)
        allowed = list(allowed_truth_phrases)
        fields: list[tuple[str, str]] = [
            ("地点", scene.location),
            ("初始冲突", scene.initial_conflict),
            ("临时规则", scene.override_rules or ""),
        ]
        for key, value in scene.local_state.items():
            text = (
                value
                if isinstance(value, str)
                else json.dumps(value, ensure_ascii=False, default=str)
            )
            fields.append((f"局部环境键[{key}]", key))
            fields.append((f"局部环境[{key}]", text))
        for clock in scene.ticking_clocks:
            fields.append((f"倒计时名称[{clock.id}]", clock.name))
            if clock.expiry_hook:
                fields.append((f"倒计时危机钩子[{clock.id}]", clock.expiry_hook))

        for field_name, value in fields:
            if not value:
                continue
            try:
                self.assert_text_safe(
                    value,
                    world,
                    scene,
                    allowed_phrases=allowed,
                    forbidden_private_thoughts=forbidden,
                    extra_secret_phrases=extra,
                    location=f"场景{field_name}",
                )
            except ContextIsolationError as exc:
                raise ContextIsolationError(
                    f"场景{field_name}包含未公开的秘密或他人内心；"
                    "请改用角色可见的物象描述，或先通过 inject 合法揭示。"
                ) from exc

    def assert_world_visible_fields_safe(
        self,
        world: World,
        *,
        hidden_names: Iterable[str] = (),
        hidden_truth_phrases: Iterable[str] = (),
        allowed_public_names: Iterable[str] = (),
        allowed_truth_phrases: Iterable[str] = (),
        forbidden_private_thoughts: Iterable[str] = (),
    ) -> None:
        """检查会进入角色上下文的 world 字段。"""
        hidden = list(hidden_names)
        truth = list(hidden_truth_phrases)
        allowed = list(allowed_public_names)
        allowed_truth = list(allowed_truth_phrases)
        forbidden = list(forbidden_private_thoughts)
        fields = [
            ("世界基调", world.meta.tone),
            ("时间描述", world.clock.time_desc),
            *(
                [("世界常识摘要", world.character_rules_summary)]
                if world.character_rules_summary
                else []
            ),
            *[
                (f"公开传闻[{index}]", rumor.content)
                for index, rumor in enumerate(world.macro_state.public_rumors)
            ],
        ]
        for label, text in fields:
            self._raise_if_contains_unless_allowed(
                text,
                truth,
                allowed_truth,
                label,
            )
            self._raise_if_contains_unless_allowed(text, hidden, allowed, label)
            for thought in forbidden:
                if contains_secret(text, thought):
                    raise ContextIsolationError(
                        f"{label}即将泄露他人的 private_thought"
                    )

    def assert_character_visible_fields_safe(
        self,
        world: World,
        character: Character,
        *,
        hidden_names: Iterable[str] = (),
        hidden_truth_phrases: Iterable[str] = (),
        extra_allowed_phrases: Iterable[str] = (),
        forbidden_private_thoughts: Iterable[str] = (),
    ) -> None:
        """检查会进入角色自身上下文的字段，避免 X 光保存后下一轮才爆。"""
        known = self.character_known_phrases(character)
        hidden = list(hidden_names)
        truth = list(hidden_truth_phrases)
        extra_allowed = list(extra_allowed_phrases)
        forbidden = list(forbidden_private_thoughts)
        fields: list[tuple[str, str]] = [
            ("姓名", character.immutable_core.name),
            ("出身", character.immutable_core.origin),
            ("执念", character.immutable_core.core_obsession),
            ("身份", character.evolving_profile.identity),
            ("气场", character.evolving_profile.temperament),
            *[
                (f"能力[{index}]", value)
                for index, value in enumerate(
                    character.evolving_profile.abilities
                )
            ],
            *[
                (f"特质[{index}]", value)
                for index, value in enumerate(character.evolving_profile.traits)
            ],
            ("境界", character.progression.tier),
            ("破境条件", character.progression.bottleneck.requirement),
            ("主观世界观", character.cognitive_card.subjective_worldview),
            ("当前目标", character.cognitive_card.current_goal),
            ("所在地", character.location),
            ("生命状态", character.status.hp),
            *[
                (f"负面状态[{index}]", value)
                for index, value in enumerate(character.status.debuffs)
            ],
            *[
                (f"随身物品[{index}]", value)
                for index, value in enumerate(character.inventory)
            ],
            *[
                (f"关系印象[{other_id}]", relation.impression)
                for other_id, relation in character.relationships.items()
            ],
            *[
                (f"私有记忆[{index}]", value)
                for index, value in enumerate(character.private_memory)
            ],
            *[
                (f"记忆指针[{index}]", mem.note)
                for index, mem in enumerate(character.memories)
            ],
            *[
                (f"核心承诺[{index}]", item)
                for index, item in enumerate(character.core_commitments)
            ],
            *(
                [("印章文字", character.visual.seal_text)]
                if character.visual and character.visual.seal_text
                else []
            ),
        ]
        for label, text in fields:
            location = f"{character.immutable_core.name} 的{label}"
            self._raise_if_contains_unless_allowed(
                text,
                truth,
                [*character.revealed_phrases, *extra_allowed],
                location,
            )
            self.assert_agent_output_safe(
                text,
                world,
                None,
                allowed_phrases=[*character.revealed_phrases, *extra_allowed],
                known_phrases=known,
                extra_secret_phrases=hidden,
                forbidden_private_thoughts=forbidden,
                location=location,
            )

    @staticmethod
    def revealed_event_phrases(
        scene: Scene,
        *,
        character_id: str | None = None,
        broadcast_only: bool = False,
        active_only: bool = False,
    ) -> list[str]:
        """返回天道 inject 显式声明的合法揭示短语。"""
        audience = set(
            scene.active_participants() if active_only else scene.participants
        )
        phrases: list[str] = []
        for event in scene.events:
            if not event.revealed_phrases:
                continue
            if broadcast_only and not ContextBuilder._is_broadcast(
                event, audience
            ):
                continue
            if (
                character_id is not None
                and event.visible_to is not None
                and character_id not in event.visible_to
            ):
                continue
            for value in event.revealed_phrases:
                cleaned = value.strip()
                if cleaned and cleaned not in phrases:
                    phrases.append(cleaned)
        return phrases

    @staticmethod
    def character_known_phrases(character: Character) -> list[str]:
        """角色自身已声明的字段（不含 private_memory），用于避免误伤已知内容。

        记忆中的秘密不构成授权知识：必须通过 Character.revealed_phrases、
        本场广播揭示或世界公开机缘名放行，避免把污染记忆当成已知知识。
        """
        values = [
            character.immutable_core.name,
            character.immutable_core.origin,
            character.immutable_core.core_obsession,
            character.evolving_profile.identity,
            character.evolving_profile.temperament,
            *character.evolving_profile.abilities,
            *character.evolving_profile.traits,
            character.progression.tier,
            character.progression.bottleneck.requirement,
            character.cognitive_card.subjective_worldview,
            character.cognitive_card.current_goal,
            *(rel.impression for rel in character.relationships.values()),
            character.location,
            character.status.hp,
            *character.status.debuffs,
            *character.inventory,
            *character.core_commitments,
            *character.revealed_phrases,
        ]
        return ContextBuilder._dedupe(values)

    @staticmethod
    def revealed_opportunity_phrases(
        scene: Scene,
        *,
        character_id: str | None = None,
        broadcast_only: bool = False,
        include_details: bool = False,
        active_only: bool = False,
    ) -> list[str]:
        """返回本场已触发机缘的 allowlist 短语。

        `include_details=False` 只放行机缘名称（用于公开传闻/静态层）；
        `include_details=True` 额外放行触发条件与奖励，用于角色已经
        亲眼见过裁判结果的复盘、蜕变与成文路径。
        """
        audience = set(
            scene.active_participants() if active_only else scene.participants
        )
        phrases: list[str] = []
        for event in scene.events:
            opportunity_id = event.triggered_opportunity_id
            if opportunity_id is None:
                continue
            if broadcast_only and not ContextBuilder._is_broadcast(
                event, audience
            ):
                continue
            if (
                character_id is not None
                and event.visible_to is not None
                and character_id not in event.visible_to
            ):
                continue
            opportunity = scene.opportunity(opportunity_id)
            if opportunity is None:
                continue
            values = [opportunity.name]
            if include_details:
                values.extend(
                    [opportunity.trigger_condition, opportunity.reward]
                )
            for value in values:
                cleaned = value.strip()
                if cleaned and cleaned not in phrases:
                    phrases.append(cleaned)
        return phrases

    @staticmethod
    def revealed_opportunity_names(
        scene: Scene,
        *,
        character_id: str | None = None,
        broadcast_only: bool = False,
    ) -> list[str]:
        """仅返回已触发机缘名称（公开传闻与静态层 allowlist）。"""
        return ContextBuilder.revealed_opportunity_phrases(
            scene,
            character_id=character_id,
            broadcast_only=broadcast_only,
            include_details=False,
        )

    @staticmethod
    def other_private_thoughts(
        scene: Scene,
        *,
        exclude_character_id: str | None = None,
    ) -> list[str]:
        """返回场景中除指定角色外的所有 private_thought。"""
        return [
            event.private_thought
            for event in scene.events
            if event.private_thought
            and (
                exclude_character_id is None
                or event.actor_id != exclude_character_id
            )
        ]

    @staticmethod
    def private_event_texts(
        scene: Scene,
        *,
        active_only: bool = False,
    ) -> list[str]:
        """返回所有非广播事件的正文片段，供裁判广播与公开传闻输出侧兜底。"""
        audience = set(
            scene.active_participants() if active_only else scene.participants
        )
        texts: list[str] = []
        for event in scene.events:
            if ContextBuilder._is_broadcast(event, audience):
                continue
            for value in (
                event.referee_result,
                event.speech,
                event.private_thought,
            ):
                if not value:
                    continue
                cleaned = value.strip()
                if cleaned and cleaned not in texts:
                    texts.append(cleaned)
        return texts

    @staticmethod
    def pick_actor_participants(
        characters: Iterable[Character],
        *,
        names: Mapping[str, str] | None = None,
    ) -> list[PickActorParticipant]:
        """构造选角最小投影，防止完整角色档案或未识破真名进入 FAST_MODEL。"""
        return [
            PickActorParticipant(
                id=character.id,
                name=(
                    names.get(character.id)
                    or character.immutable_core.name
                )
                if names is not None
                else character.immutable_core.name,
            )
            for character in characters
        ]

    # ------------------------------------------------------------------ 内部
    @staticmethod
    def _resolve_names(
        character: Character,
        scene: Scene,
        known_names: Mapping[str, str] | None,
    ) -> dict[str, str]:
        """解析展示名。

        约定：`immutable_core.name` 是角色的公开真名，服务层传入的
        `known_names` 优先于此。若未来出现「真名本身即秘密、角色只知道化名」
        的设定，需要改为只在本角色已知范围内注入，不能直接覆盖化名。
        """
        names: dict[str, str] = {}
        for event in scene.events:
            # 只用当前角色可见事件里的称呼，防止私有事件中的化名或隐匿者名称泄漏。
            if event.visible_to is not None and character.id not in event.visible_to:
                continue
            if (
                event.actor_id is not None
                and event.actor_id != character.id
                and scene.is_hidden_presence(event.actor_id)
                and character.id not in scene.hidden_aware_ids(event.actor_id)
            ):
                continue
            if event.actor_id and event.actor_name:
                names[event.actor_id] = event.actor_name.strip()
        if known_names:
            for character_id, name in known_names.items():
                cleaned = name.strip()
                if cleaned:
                    names[character_id] = cleaned
        names.setdefault(character.id, character.immutable_core.name)
        return names

    @staticmethod
    def _format_objective_history(
        scene: Scene,
        *,
        broadcast_only: bool,
        active_only: bool = False,
    ) -> str:
        lines: list[str] = []
        audience = set(
            scene.active_participants() if active_only else scene.participants
        )
        for event in scene.events:
            if broadcast_only and not ContextBuilder._is_broadcast(
                event, audience
            ):
                continue
            if event.type == "DIVINE_INJECT":
                lines.append(f"【天道事件】{event.referee_result}")
            else:
                actor_name = event.actor_name or event.actor_id or "未知角色"
                lines.append(f"【{actor_name}】{event.speech}（{event.referee_result}）")
        return "\n".join(lines) if lines else "本场尚无公开事件。"

    @staticmethod
    def _is_broadcast(event: SceneEvent, audience: set[str]) -> bool:
        if event.visible_to is None:
            return True
        return audience.issubset(set(event.visible_to))

    @staticmethod
    def _format_scene_intro(
        world: World,
        scene: Scene,
        names: Mapping[str, str],
        *,
        visible_participant_ids: Iterable[str] | None = None,
    ) -> str:
        rumors = (
            "\n".join(
                f"- {rumor.content}"
                for rumor in ContextBuilder.active_public_rumors(world)
            )
            or "- 暂无"
        )
        participant_pool = (
            list(visible_participant_ids)
            if visible_participant_ids is not None
            else scene.active_participants()
        )
        participants = "、".join(
            f"{names[character_id]}（{character_id}）"
            if character_id in names
            else character_id
            for character_id in participant_pool
        )
        return (
            f"当前地点：{scene.location}\n"
            f"初始局势：{scene.initial_conflict}\n"
            f"特殊规则：{scene.override_rules or '无'}\n"
            f"当前时间：{world.clock.time_desc}\n"
            f"在场角色：{participants}\n"
            f"公开传闻：\n{rumors}"
        )

    @classmethod
    def _assert_static_no_leak(
        cls,
        world: World,
        character: Character,
        scene: Scene,
        system_prompt: str,
        scene_intro: str,
        *,
        extra_allowed_phrases: Iterable[str] = (),
        public_fact_phrases: Iterable[str] = (),
    ) -> None:
        """系统人设与场景设定是角色可见的静态层，不应含任何秘密。

        隐藏机缘的名称/触发条件/奖励按“仅裁判可见”处理，因此 scene_intro
        与 System 一样使用完整 hard secret 集合；作者应使用可见的物象描述，
        而不是直接写出隐藏机缘名。
        """
        hard_secrets = cls._hard_secret_phrases(scene)
        # 已通过广播事件触发的机缘名、天道显式揭示、世界公开传闻与公开化 Fact
        # 都视为公开线索，避免合法揭示被静态层误杀（含跨场景复用）。
        allowed = [
            *cls.revealed_opportunity_phrases(
                scene,
                broadcast_only=True,
                include_details=True,
            ),
            *cls.revealed_event_phrases(scene, broadcast_only=True),
            *cls.public_revealed_phrases(world, scene),
            *public_fact_phrases,
        ]
        # 系统人设是角色自身声明：不把 trigger_condition/reward 当禁词，
        # 避免短规则误伤；机缘名与 hidden_truth 仍拦截。
        # 该角色被显式揭示过的短语只对 System 放行，不污染共享的 scene_intro。
        cls._raise_if_contains_unless_allowed(
            system_prompt,
            cls._actor_secret_phrases(scene),
            [*allowed, *character.revealed_phrases, *extra_allowed_phrases],
            "系统人设",
        )
        cls._raise_if_contains_unless_allowed(
            scene_intro,
            hard_secrets,
            [*allowed, *extra_allowed_phrases],
            "场景设定",
        )

    @classmethod
    def _assert_no_leak(
        cls,
        world: World,
        character: Character,
        scene: Scene,
        messages: list[ChatMessage],
        *,
        observer_allowed_phrases: Iterable[str] = (),
        observer_forbidden_phrases: Iterable[str] = (),
        observer_forbidden_true_names: Iterable[str] = (),
        observer_private_thoughts: Iterable[str] = (),
    ) -> None:
        """兜底安检：隐藏真相、未公开机缘、未知 Fact 与他人内心绝不入模型。"""
        joined = "\n".join(message["content"] for message in messages)
        obs_allowed = list(observer_allowed_phrases)

        # 1) 本场隐藏真相：角色自身字段也不能例外，但公开传闻与
        #    天道显式揭示（inject.reveal_phrases）或已授权 Fact 可放行。
        strict_allowed = [
            *cls.revealed_event_phrases(scene, character_id=character.id),
            *character.revealed_phrases,
            *cls.public_revealed_phrases(world, scene),
            *obs_allowed,
        ]
        cls._raise_if_contains_unless_allowed(
            joined,
            cls._scene_hidden_phrases(scene),
            strict_allowed,
            "角色上下文（hidden_truth）",
        )

        # 2) 未公开的隐藏机缘名：已广播触发、已显式揭示、已公开、或角色
        #    自身字段/revealed_phrases 中已有的名称可以放行。private_memory
        #    不构成授权知识。trigger/reward 属于裁判侧规则，不作为角色
        #    上下文的禁词（避免短条件误伤）。
        opportunity_phrases = [
            opportunity.name for opportunity in scene.hidden_opportunities
        ]
        opportunity_allowed = [
            *cls.revealed_opportunity_phrases(
                scene,
                character_id=character.id,
                include_details=True,
            ),
            *cls.revealed_event_phrases(scene, character_id=character.id),
            *cls.public_revealed_phrases(world, scene),
            *cls.character_known_phrases(character),
            *obs_allowed,
        ]
        cls._raise_if_contains_unless_allowed(
            joined,
            opportunity_phrases,
            opportunity_allowed,
            "角色上下文（隐藏机缘）",
        )

        # 3) M18 观察者未知 Fact 与未识破真名（/ 隐匿角色存在）
        if observer_forbidden_phrases:
            cls._raise_if_contains_unless_allowed(
                joined,
                list(observer_forbidden_phrases),
                [*strict_allowed, *opportunity_allowed],
                "角色上下文（未知事实）",
            )
        if observer_forbidden_true_names:
            cls._raise_if_contains_unless_allowed(
                joined,
                list(observer_forbidden_true_names),
                [*strict_allowed, *opportunity_allowed],
                "角色上下文（未识破真名）",
            )

        for event in scene.events:
            thought = event.private_thought or ""
            if (
                event.actor_id != character.id
                and contains_secret(joined, thought)
            ):
                raise ContextIsolationError(
                    f"角色上下文即将泄露 {event.actor_id} 的 private_thought"
                )
        for thought in observer_private_thoughts:
            if contains_secret(joined, thought):
                raise ContextIsolationError(
                    "角色上下文即将泄露他人的 private_thought"
                )
        # 注意：该 guard 是兜底而非知识管理。若 M2 让角色合法获知某段隐藏
        # 真相，应通过独立 allowlist 放行，而不是放宽这里的子串检查。

    @staticmethod
    def _scene_pool(
        scene: Scene | None,
        all_scenes: Iterable[Scene] | None,
    ) -> list[Scene]:
        by_id: dict[str, Scene] = {}
        if all_scenes is not None:
            for item in all_scenes:
                by_id[item.scene_id] = item
        if scene is not None:
            by_id.setdefault(scene.scene_id, scene)
        return list(by_id.values())

    @classmethod
    def filter_character_lore_entries(
        cls,
        world: World,
        character: Character | None,
        scenes: Iterable[Scene],
        entries: Iterable[LoreEntry],
        *,
        forbidden_private_thoughts: Iterable[str] = (),
        extra_allowed_phrases: Iterable[str] = (),
    ) -> list[LoreEntry]:
        """过滤会向角色/公开文本泄露任一场景硬秘密的公共词条。

        写入时 `LoreService` 已拒绝此类词条；导入/恢复的旧存档可能绕过
        写入安检，因此在注入前再做一次纵深防御。这里不抛错，只丢弃危险
        词条并记 warning，避免一条脏数据让整轮推演 500。

        `scenes` 必须是**所有**相关场景；调用方不得只传当前场景，否则
        跨场景的 hidden_truth / 机缘细节仍可能被注入。
        """
        scene_list = list(scenes)
        strict = cls._dedupe(
            [
                phrase
                for item in scene_list
                for phrase in cls._scene_hidden_phrases(item)
            ]
        )
        opportunity_phrases = cls._dedupe(
            [
                *[
                    opportunity.name
                    for item in scene_list
                    for opportunity in item.hidden_opportunities
                ],
                *[
                    phrase
                    for item in scene_list
                    for phrase in cls.scene_opportunity_detail_phrases(item)
                ],
            ]
        )
        strict_allowed: list[str] = [*extra_allowed_phrases]
        opportunity_allowed: list[str] = [*extra_allowed_phrases]
        if character is not None:
            strict_allowed.extend(character.revealed_phrases)
            opportunity_allowed.extend(
                cls.character_known_phrases(character)
            )
        for item in scene_list:
            if character is not None:
                strict_allowed.extend(
                    cls.revealed_event_phrases(
                        item,
                        character_id=character.id,
                    )
                )
                opportunity_allowed.extend(
                    cls.revealed_opportunity_phrases(
                        item,
                        character_id=character.id,
                        include_details=True,
                    )
                )
                opportunity_allowed.extend(
                    cls.revealed_event_phrases(
                        item,
                        character_id=character.id,
                    )
                )
            else:
                strict_allowed.extend(
                    cls.revealed_event_phrases(
                        item,
                        broadcast_only=True,
                    )
                )
                opportunity_allowed.extend(
                    cls.revealed_opportunity_phrases(
                        item,
                        broadcast_only=True,
                        include_details=True,
                    )
                )
                opportunity_allowed.extend(
                    cls.revealed_event_phrases(
                        item,
                        broadcast_only=True,
                    )
                )
            strict_allowed.extend(
                cls.public_revealed_phrases(world, item)
            )
            opportunity_allowed.extend(
                cls.public_revealed_phrases(world, item)
            )
        safe: list[LoreEntry] = []
        for entry in entries:
            if entry.visibility != "public":
                continue
            texts = [
                "\n".join([entry.title, *entry.keywords, entry.content]),
                "".join([entry.title, *entry.keywords, entry.content]),
            ]
            offender: str | None = None
            for text in texts:
                offender = cls._first_unallowed_phrase(
                    text,
                    strict,
                    strict_allowed,
                ) or cls._first_unallowed_phrase(
                    text,
                    opportunity_phrases,
                    opportunity_allowed,
                )
                if offender is not None:
                    break
            if offender is None:
                for thought in forbidden_private_thoughts:
                    if any(contains_secret(text, thought) for text in texts):
                        offender = thought
                        break
            if offender is not None:
                logger.warning(
                    "已过滤会泄露秘密的 Lorebook 词条 %s：命中 %s",
                    entry.id,
                    offender[:16],
                )
                continue
            safe.append(entry)
        return safe

    @classmethod
    def _hidden_truth_phrases(cls, hidden_truth: str) -> list[str]:
        """把一段本场隐藏真相拆成整段与足够长的子句禁词。"""
        truth = hidden_truth.strip()
        if not truth:
            return []
        phrases = [truth]
        for clause in _SECRET_CLAUSE_SEPARATORS.split(truth):
            cleaned = _SECRET_CLAUSE_PREFIX.sub("", clause).strip()
            if len(cleaned) >= 6:
                phrases.append(cleaned)
        return cls._dedupe(phrases)

    @classmethod
    def _scene_hidden_phrases(cls, scene: Scene) -> list[str]:
        """当前场景 hidden_truth 的整段/子句，以及作者维护的秘密关键词。"""
        phrases = (
            cls._hidden_truth_phrases(scene.hidden_truth)
            if scene.hidden_truth is not None
            else []
        )
        phrases.extend(scene.secret_keywords)
        return cls._dedupe(phrases)

    @classmethod
    def scene_hidden_truth_phrases(cls, scene: Scene) -> list[str]:
        """公开跨场景使用的 hidden_truth 整段与子句禁词。"""
        return cls._scene_hidden_phrases(scene)

    @classmethod
    def scene_secret_phrases(cls, scene: Scene) -> list[str]:
        """跨场景路径（日常 / 世界编辑）使用的禁词集合。

        包含 hidden_truth 子句与隐藏机缘名称；`local_state` 是角色可见的
        场上布景，因此不作为禁词，但建场时会检查其中不得含秘密。
        """
        return cls._dedupe(
            [
                *cls._scene_hidden_phrases(scene),
                *[
                    opportunity.name
                    for opportunity in scene.hidden_opportunities
                ],
            ]
        )

    @classmethod
    def _actor_secret_phrases(cls, scene: Scene) -> list[str]:
        """角色侧禁词：本场 hidden truth + 未公开机缘名。"""
        phrases = list(cls._scene_hidden_phrases(scene))
        phrases.extend(
            opportunity.name for opportunity in scene.hidden_opportunities
        )
        return cls._dedupe(phrases)

    @classmethod
    def _hard_secret_phrases(cls, scene: Scene) -> list[str]:
        """hidden truth + 隐藏机缘；用于静态层与输出侧兜底。

        `scene.local_state` 不作为禁止词：它是场上可见的环境与物件；
        但 `hidden_truth` 绝不能出现在任何角色可见文本中。
        """
        phrases = cls._scene_hidden_phrases(scene)
        for opportunity in scene.hidden_opportunities:
            for value in (
                opportunity.name,
                opportunity.trigger_condition,
                opportunity.reward,
            ):
                cleaned = value.strip()
                if len(cleaned) >= 3:
                    phrases.append(cleaned)
        return cls._dedupe(phrases)

    @staticmethod
    def _dedupe(phrases: list[str]) -> list[str]:
        seen: set[str] = set()
        result: list[str] = []
        for phrase in phrases:
            cleaned = phrase.strip()
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                result.append(cleaned)
        return result

    @staticmethod
    def _raise_if_contains(
        text: str,
        phrases: list[str],
        location: str,
    ) -> None:
        normalized_text = normalize_secret_text(text)
        for phrase in phrases:
            needle = normalize_secret_text(phrase)
            if needle and needle in normalized_text:
                raise ContextIsolationError(
                    f"{location}即将泄露秘密片段：{phrase[:16]}…"
                )

    @classmethod
    def _first_unallowed_phrase(
        cls,
        text: str,
        phrases: Iterable[str],
        allowed_phrases: Iterable[str],
    ) -> str | None:
        normalized_text = normalize_secret_text(text)
        normalized_allowed = {
            normalized
            for normalized in (
                normalize_secret_text(item)
                for item in cls._dedupe(list(allowed_phrases))
            )
            if normalized
        }
        for phrase in phrases:
            needle = normalize_secret_text(phrase)
            if not needle:
                continue
            if needle in normalized_allowed:
                continue
            if needle not in normalized_text:
                continue
            # 只有当一个更长的 allowed 短语确实出现在文本中时，才允许
            # 其中的子串（例如已公开传闻里的关键词、已触发机缘的奖励）。
            if any(
                needle in item and item in normalized_text
                for item in normalized_allowed
            ):
                continue
            return phrase
        return None

    @classmethod
    def _raise_if_contains_unless_allowed(
        cls,
        text: str,
        phrases: list[str],
        allowed_phrases: Iterable[str],
        location: str,
    ) -> None:
        offender = cls._first_unallowed_phrase(
            text,
            phrases,
            allowed_phrases,
        )
        if offender is not None:
            raise ContextIsolationError(
                f"{location}即将泄露秘密片段：{offender[:16]}…"
            )

    @staticmethod
    def _format_state_value(value: Any) -> str:
        if isinstance(value, str):
            return value
        return json.dumps(value, ensure_ascii=False, default=str)

    @classmethod
    def _format_local_state(cls, local_state: Mapping[str, Any]) -> str:
        return (
            "\n".join(
                f"- {key}：{cls._format_state_value(value)}"
                for key, value in local_state.items()
            )
            or "- 暂无"
        )

    @staticmethod
    def _json_pretty(value: Any) -> str:
        return json.dumps(value, ensure_ascii=False, indent=2, default=str)
