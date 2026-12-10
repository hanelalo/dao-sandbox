"""微观舞台：创建场景、单步推演（SSE 流式增量）、天道干预、撤回/重骰与动态改局。"""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

from pydantic import ValidationError

from app.core.context_builder import ContextBuilder, ContextIsolationError
from app.core.llm_gateway import LLMGateway
from app.core.secret_text import contains_secret
from app.core.state_manager import StateManager, StateWrites
from app.core.usage_tracker import OperationHandle, UsageTracker
from app.schemas.agent_io import (
    CharacterActionOutput,
    PickActorOutput,
    RefereeOutput,
)
from app.schemas.api import (
    CreateSceneRequest,
    ExpiredClockNotice,
    NextTurnPayload,
    ResolveRuleProposalResponse,
    ScenePatch,
    UndoTurnPayload,
)
from app.schemas.character import Character
from app.schemas.entities import Item
from app.schemas.events import MAX_PINNED_MEMORIES, MemoryRef, WorldEvent
from app.schemas.knowledge import Acquaintance, Fact
from app.schemas.narrative import VolumeLibrary
from app.schemas.rules import FateDiceRoll
from app.schemas.scene import (
    MAX_TURN_SNAPSHOTS,
    Scene,
    SceneEvent,
    TurnSnapshot,
)
from app.schemas.world import World
from app.services.errors import (
    InvalidOperationError,
    OperationConflictError,
    ResourceNotFoundError,
    SecretLeakError,
)
from app.services.guards import (
    apply_referee_state_diff,
    ensure_alive,
    ensure_scene_active,
    load_character_or_404,
    load_scene_or_404,
    select_actor,
    validate_scene_setup,
    validate_triggered_opportunity,
    validate_visible_to,
)
from app.services.history_service import HistoryService
from app.services.knowledge_service import KnowledgeService, split_fact_clauses
from app.services.lore_service import LoreService
from app.services.memory_service import MemoryService, estimate_tokens
from app.services.rules_service import RulesService, RulesValidationResult
from app.services.scene_locks import SceneLocks

if TYPE_CHECKING:
    from app.core.world_repository import WorldRepository

logger = logging.getLogger(__name__)

MAX_ACTIVE_PARTICIPANTS = 8
DeltaCallback = Callable[[str, str], Awaitable[None] | None]


@dataclass(frozen=True)
class StageEvent:
    """一条待推送给前端的 SSE 事件。"""

    name: str
    data: dict[str, Any]


class StageService:
    def __init__(
        self,
        *,
        state: StateManager,
        context: ContextBuilder,
        gateway: LLMGateway,
        locks: SceneLocks,
        usage: UsageTracker | None = None,
        history: HistoryService | None = None,
        lore: LoreService | None = None,
        repo: WorldRepository | None = None,
        knowledge: KnowledgeService | None = None,
        memory: MemoryService | None = None,
        rules: RulesService | None = None,
    ) -> None:
        self._state = state
        self._context = context
        self._gateway = gateway
        self._locks = locks
        self._usage = usage
        self._history = history
        self._repo = repo
        self._knowledge = knowledge or KnowledgeService(
            state=state, repo=repo, context=context
        )
        self._lore = lore or LoreService(
            state=state,
            context=context,
            repo=repo,
            knowledge=self._knowledge,
        )
        self._memory = memory or MemoryService(
            state=state,
            repo=repo,
            knowledge=self._knowledge,
            context=context,
            gateway=gateway,
        )
        self._rules = rules or RulesService(state=state, repo=repo)

    def _list_scenes(self) -> list[Scene]:
        if self._repo is not None:
            return self._repo.list_scenes()
        return self._state.list_scenes()

    def _load_scene_fast(self, scene_id: str) -> Scene:
        if self._repo is not None:
            try:
                return self._repo.get_scene(scene_id)
            except FileNotFoundError:
                pass
        return load_scene_or_404(self._state, scene_id)

    def _load_world_fast(self) -> World:
        if self._repo is not None:
            return self._repo.get_world()
        return self._state.load_world()

    # ------------------------------------------------------------------ 创建
    def create_scene(self, request: CreateSceneRequest) -> Scene:
        if len(request.participants) != len(set(request.participants)):
            raise OperationConflictError("participants 中存在重复角色")
        if len(request.participants) > MAX_ACTIVE_PARTICIPANTS:
            raise InvalidOperationError(
                f"单场最多支持 {MAX_ACTIVE_PARTICIPANTS} 名参与者"
            )

        participants_map: dict[str, Character] = {}
        for character_id in request.participants:
            character = load_character_or_404(self._state, character_id)
            ensure_alive(character, label="场景参与者")
            participants_map[character_id] = character

        for cid, option in request.participant_options.items():
            if (
                option.persona_id is not None
                and participants_map[cid].persona_by_id(option.persona_id)
                is None
            ):
                raise InvalidOperationError(
                    f"角色 {cid} 不存在面具 {option.persona_id}"
                )

        existing_scenes = self._list_scenes()
        open_scenes = (
            self._repo.open_scenes()
            if self._repo is not None
            else [
                existing
                for existing in existing_scenes
                if existing.status in {"ACTIVE", "SUSPENDED"}
            ]
        )
        for open_scene in open_scenes:
            overlap = [
                cid
                for cid in request.participants
                if cid in open_scene.participants
            ]
            if overlap:
                cid = overlap[0]
                name = participants_map[cid].immutable_core.name
                raise OperationConflictError(
                    f"角色 {name}（{cid}）已在未结算场景 "
                    f"{open_scene.scene_id}（{open_scene.status}）中，"
                    "同一角色不能同时参与多个舞台"
                )

        scene_id = request.scene_id or f"scene_{uuid.uuid4().hex[:8]}"
        if self._state.scene_path(scene_id).exists():
            raise OperationConflictError(f"场景已存在：{scene_id}")
        world = self._state.load_world()
        scene = request.to_scene(
            scene_id, start_day=world.clock.current_day
        )
        validate_scene_setup(
            self._context,
            self._state,
            world,
            scene,
            repo=self._repo,
            knowledge=self._knowledge,
        )
        # 新场景的隐藏真相 / 机缘可能让之前合法的公开词条变成泄露源；
        # 落盘前用“现有场景 + 新场景”重新跑一遍词条安检。
        lorebook = self._state.load_lorebook()
        self._lore.validate_entries(
            world,
            [*existing_scenes, scene],
            lorebook.entries,
            [rumor.content for rumor in world.macro_state.public_rumors],
            knowledge=self._knowledge,
        )
        # 首次操作前确保数据仓库已存在，避免新建场景被算进 initial 基线。
        if self._history is not None:
            self._history.ensure_repo()
        truth_fact, delete_fact_ids = self._knowledge.sync_scene_truth_fact(
            scene
        )
        updated_acqs = self._knowledge.sync_scene_acquaintances(
            scene,
            participants_map,
        )
        updated_volumes = self._attach_scene_to_arc(
            scene.scene_id, scene.arc_id
        )
        self._state.commit(
            StateWrites(
                scene=scene,
                characters=updated_acqs,
                facts=[truth_fact] if truth_fact is not None else (),
                delete_fact_ids=delete_fact_ids,
                volumes=updated_volumes,
            )
        )
        if self._history is not None:
            self._history.commit(
                "create_scene",
                summary=scene.location,
                scene_id=scene.scene_id,
                day=world.clock.current_day,
            )
        return scene

    # ------------------------------------------------------------------ 挂起 / 恢复
    async def suspend_scene(self, scene_id: str) -> Scene:
        """将进行中场景挂起（冻结参与者与倒计时），允许世界快进或聚焦其他舞台。"""
        async with self._locks.scene_lock(scene_id), self._locks.world_lock():
            scene = load_scene_or_404(self._state, scene_id)
            if scene.status == "SUSPENDED":
                raise OperationConflictError(
                    f"场景 {scene_id} 已处于挂起状态"
                )
            if scene.status != "ACTIVE":
                raise OperationConflictError(
                    f"场景 {scene_id} 已结算，只有进行中的场景可以挂起"
                )
            updated = scene.model_copy(update={"status": "SUSPENDED"})
            if self._history is not None:
                self._history.ensure_repo()
            world = self._load_world_fast()
            self._state.commit(StateWrites(scene=updated))
            if self._history is not None:
                self._history.commit(
                    "suspend_scene",
                    summary=updated.location,
                    scene_id=updated.scene_id,
                    day=world.clock.current_day,
                )
            return updated

    async def resume_scene(self, scene_id: str) -> Scene:
        """将已挂起场景恢复为进行中。"""
        async with self._locks.scene_lock(scene_id), self._locks.world_lock():
            scene = load_scene_or_404(self._state, scene_id)
            if scene.status == "ACTIVE":
                raise OperationConflictError(
                    f"场景 {scene_id} 已在进行中，无需恢复"
                )
            if scene.status != "SUSPENDED":
                raise OperationConflictError(
                    f"场景 {scene_id} 已结算，只有已挂起的场景可以恢复"
                )
            other_open = [
                item
                for item in self._list_scenes()
                if item.scene_id != scene_id
                and item.status in {"ACTIVE", "SUSPENDED"}
            ]
            for other in other_open:
                overlap = set(scene.participants) & set(other.participants)
                if overlap:
                    raise OperationConflictError(
                        f"角色 {sorted(overlap)[0]} 已在未结算场景 "
                        f"{other.scene_id} 中，无法恢复当前场景"
                    )
            updated = scene.model_copy(update={"status": "ACTIVE"})
            if self._history is not None:
                self._history.ensure_repo()
            world = self._load_world_fast()
            self._state.commit(StateWrites(scene=updated))
            if self._history is not None:
                self._history.commit(
                    "resume_scene",
                    summary=updated.location,
                    scene_id=updated.scene_id,
                    day=world.clock.current_day,
                )
            return updated

    # ------------------------------------------------------------------ 动态改局
    async def patch_scene(self, scene_id: str, patch: ScenePatch) -> Scene:
        """在 ACTIVE 场景进行中动态改局（进退场、布景、倒计时、机缘）。"""
        async with self._locks.scene_lock(scene_id), self._locks.world_lock():
            return await self._patch_scene_locked(scene_id, patch)

    async def _patch_scene_locked(
        self, scene_id: str, patch: ScenePatch
    ) -> Scene:
        scene = load_scene_or_404(self._state, scene_id)
        ensure_scene_active(scene)
        world = self._state.load_world()
        updated = scene.model_copy(deep=True)

        prev_active = list(updated.active_participants())
        next_participants = list(updated.participants)
        next_exited = list(updated.exited_participants)

        other_open_scenes = [
            item
            for item in self._list_scenes()
            if item.scene_id != scene_id
            and item.status in {"ACTIVE", "SUSPENDED"}
        ]
        for character_id in patch.add_participants:
            character = load_character_or_404(self._state, character_id)
            ensure_alive(character, label="进场角色")
            for other in other_open_scenes:
                if character_id in other.participants:
                    raise OperationConflictError(
                        f"角色 {character.immutable_core.name}（{character_id}）"
                        f"已在未结算场景 {other.scene_id}（{other.status}）中，"
                        "不能同时加入多个舞台"
                    )
            if character_id not in next_participants:
                next_participants.append(character_id)
            if character_id in next_exited:
                next_exited.remove(character_id)

        for character_id in patch.remove_participants:
            if character_id not in prev_active:
                raise InvalidOperationError(
                    f"角色 {character_id} 当前不在舞台上，无法退场"
                )
            if character_id not in next_exited:
                next_exited.append(character_id)

        next_active = [
            cid for cid in next_participants if cid not in next_exited
        ]
        if len(next_active) > MAX_ACTIVE_PARTICIPANTS:
            raise InvalidOperationError(
                f"单场同时在场角色最多 {MAX_ACTIVE_PARTICIPANTS} 人"
            )
        alive_active = [
            cid
            for cid in next_active
            if load_character_or_404(self._state, cid).status.alive
        ]
        if not alive_active:
            raise InvalidOperationError(
                "改局后当前在场必须至少保留 1 名存活角色"
            )

        # ADR-V16-02 物理隔离不变量：
        # 只要在场名单发生变化（无论是新角色进场还是旧角色退场），先把
        # 历史中 visible_to=None 的事件固化为变更前的在场名单 prev_active：
        # - 退场角色保留离场前可见历史（含自己行动），后续新事件看不到；
        # - 新进场/重返角色绝不会瞬间看到进场前错过的历史。
        if next_active != prev_active:
            frozen_events: list[SceneEvent] = []
            for event in updated.events:
                if event.visible_to is None:
                    frozen_events.append(
                        event.model_copy(
                            update={"visible_to": list(prev_active)}
                        )
                    )
                else:
                    frozen_events.append(event)
            updated.events = frozen_events
            updated.participants = next_participants
            updated.exited_participants = next_exited

        if patch.clear_arc_id:
            updated.arc_id = None
        elif patch.arc_id is not None:
            updated.arc_id = patch.arc_id
        if patch.location is not None:
            updated.location = patch.location
        if patch.clear_override_rules:
            updated.override_rules = None
        elif patch.override_rules is not None:
            updated.override_rules = patch.override_rules
        if patch.clear_hidden_truth:
            updated.hidden_truth = None
        elif patch.hidden_truth is not None:
            updated.hidden_truth = patch.hidden_truth
        if patch.secret_keywords is not None:
            updated.secret_keywords = list(patch.secret_keywords)
        if patch.local_state is not None:
            updated.local_state = copy.deepcopy(patch.local_state)
        if patch.ticking_clocks is not None:
            normalized_clocks = []
            for clock in patch.ticking_clocks:
                item = clock.model_copy(deep=True)
                if item.remaining_hours > 0 and item.expired_triggered:
                    item.expired_triggered = False
                normalized_clocks.append(item)
            updated.ticking_clocks = normalized_clocks
        if patch.hidden_opportunities is not None:
            triggered_ids = {
                event.triggered_opportunity_id
                for event in updated.events
                if event.triggered_opportunity_id is not None
            }
            old_by_id = {
                item.id: item for item in updated.hidden_opportunities
            }
            new_by_id = {
                item.id: item for item in patch.hidden_opportunities
            }
            missing_triggered = sorted(triggered_ids - set(new_by_id))
            if missing_triggered:
                raise InvalidOperationError(
                    f"不允许删除或修改已被触发的隐藏机缘：{missing_triggered}"
                )
            for opp_id in sorted(triggered_ids):
                if old_by_id.get(opp_id) != new_by_id.get(opp_id):
                    raise InvalidOperationError(
                        f"不允许改写已被触发的隐藏机缘：{opp_id}"
                    )
            updated.hidden_opportunities = [
                item.model_copy(deep=True)
                for item in patch.hidden_opportunities
            ]
        if patch.participant_options is not None:
            updated.participant_options = copy.deepcopy(
                patch.participant_options
            )

        try:
            updated = Scene.model_validate(
                updated.model_dump(mode="python")
            )
        except ValidationError as exc:
            raise InvalidOperationError(f"场景校验失败：{exc}") from exc

        participants_map = self._load_participants(updated)
        for cid, option in updated.participant_options.items():
            if (
                option.persona_id is not None
                and participants_map[cid].persona_by_id(option.persona_id)
                is None
            ):
                raise InvalidOperationError(
                    f"角色 {cid} 不存在面具 {option.persona_id}"
                )

        validate_scene_setup(
            self._context,
            self._state,
            world,
            updated,
            exclude_scene_id=scene.scene_id,
            repo=self._repo,
            knowledge=self._knowledge,
        )
        other_scenes = [
            item
            for item in self._list_scenes()
            if item.scene_id != scene.scene_id
        ]
        lorebook = self._state.load_lorebook()
        self._lore.validate_entries(
            world,
            [*other_scenes, updated],
            lorebook.entries,
            [rumor.content for rumor in world.macro_state.public_rumors],
            knowledge=self._knowledge,
        )

        truth_fact, delete_fact_ids = (
            self._knowledge.sync_scene_truth_fact(updated)
        )
        updated_acqs = self._knowledge.sync_scene_acquaintances(
            updated,
            participants_map,
        )
        updated_volumes = self._sync_scene_arc_membership(
            updated.scene_id,
            old_arc_id=scene.arc_id,
            new_arc_id=updated.arc_id,
        )
        if self._history is not None:
            self._history.ensure_repo()
        self._state.commit(
            StateWrites(
                scene=updated,
                characters=updated_acqs,
                facts=[truth_fact] if truth_fact is not None else (),
                delete_fact_ids=delete_fact_ids,
                volumes=updated_volumes,
            )
        )
        self._memory.invalidate_scene_cache(updated.scene_id)
        if self._history is not None:
            self._history.commit(
                "patch_scene",
                summary=updated.location,
                scene_id=updated.scene_id,
                day=world.clock.current_day,
            )
        return updated

    # ------------------------------------------------------------------ 干预
    async def inject(
        self,
        scene_id: str,
        event_text: str,
        visible_to: Sequence[str] | None = None,
        reveal_phrases: Sequence[str] = (),
        reveal_fact_ids: Sequence[str] = (),
        *,
        use_fate_dice: bool = False,
        fate_dice_seed: int | None = None,
    ) -> SceneEvent:
        async with self._locks.scene_lock(scene_id), self._locks.world_lock():
            return await self._inject_locked(
                scene_id,
                event_text,
                visible_to,
                reveal_phrases,
                reveal_fact_ids,
                use_fate_dice=use_fate_dice,
                fate_dice_seed=fate_dice_seed,
            )

    async def _inject_locked(
        self,
        scene_id: str,
        event_text: str,
        visible_to: Sequence[str] | None = None,
        reveal_phrases: Sequence[str] = (),
        reveal_fact_ids: Sequence[str] = (),
        *,
        use_fate_dice: bool = False,
        fate_dice_seed: int | None = None,
    ) -> SceneEvent:
        scene = load_scene_or_404(self._state, scene_id)
        ensure_scene_active(scene)
        if self._history is not None:
            self._history.ensure_repo()
        validate_visible_to(scene, visible_to, active_only=True)
        world = self._state.load_world()
        reveals = self._normalize_reveals(reveal_phrases, event_text)

        explicit_facts: dict[str, Fact] = {}
        for fact_id in reveal_fact_ids:
            try:
                loaded = (
                    self._repo.get_fact(fact_id)
                    if self._repo is not None
                    else self._state.load_fact(fact_id)
                )
            except FileNotFoundError as exc:
                raise ResourceNotFoundError(f"事实不存在：{fact_id}") from exc
            explicit_facts[loaded.id] = loaded

        extra_allowed_fact_phrases: list[str] = [
            *self._knowledge.public_fact_phrases()
        ]
        for fact in explicit_facts.values():
            extra_allowed_fact_phrases.extend(split_fact_clauses(fact.content))
            extra_allowed_fact_phrases.extend(fact.keywords)
            if fact.identity_target_character_id is not None:
                target = self._load_character_safe(
                    fact.identity_target_character_id
                )
                if target is not None:
                    extra_allowed_fact_phrases.append(
                        target.true_persona().display_name
                    )

        if self._repo is not None:
            forbidden_thoughts = self._repo.all_other_private_thoughts()
        else:
            forbidden_thoughts = list(
                dict.fromkeys(
                    thought
                    for other_scene in self._state.list_scenes()
                    for thought in self._context.other_private_thoughts(
                        other_scene
                    )
                )
            )
        self._validate_inject_event(
            scene,
            world,
            event_text,
            reveals,
            forbidden_thoughts,
            extra_allowed=extra_allowed_fact_phrases,
        )

        turn = self._next_turn(scene)
        active = scene.active_participants()
        event_visible_to: list[str] | None
        if visible_to is not None:
            event_visible_to = list(visible_to)
        elif scene.exited_participants:
            event_visible_to = list(active)
        else:
            event_visible_to = None

        fate_dice = (
            self._rules.roll_divine_fate_dice(seed=fate_dice_seed)
            if use_fate_dice
            else None
        )
        event = SceneEvent(
            turn=turn,
            type="DIVINE_INJECT",
            referee_result=event_text,
            visible_to=event_visible_to,
            revealed_phrases=reveals,
            fate_dice=fate_dice,
        )
        recipients = list(active) if visible_to is None else list(visible_to)
        updated_characters: dict[str, Character] = {}
        before_characters: dict[str, Character] = {}

        def ensure_char(cid: str) -> Character:
            if cid not in updated_characters:
                loaded = load_character_or_404(self._state, cid)
                before_characters[cid] = loaded.model_copy(deep=True)
                updated_characters[cid] = loaded
            return updated_characters[cid]

        if reveals:
            for character_id in recipients:
                character = ensure_char(character_id)
                for phrase in reveals:
                    if phrase not in character.revealed_phrases:
                        character.revealed_phrases.append(phrase)

        # 同步更新关联事实账本的 known_by 与 secrecy，并做轮前快照
        candidate_facts: dict[str, Fact] = dict(explicit_facts)
        if reveals:
            scene_facts = (
                self._repo.facts_for_scene(scene.scene_id)
                if self._repo is not None
                else [
                    item
                    for item in self._state.list_facts()
                    if item.scope_scene_id == scene.scene_id
                ]
            )
            for scene_fact in scene_facts:
                if any(
                    phrase in scene_fact.content
                    or phrase in scene_fact.keywords
                    for phrase in reveals
                ):
                    candidate_facts[scene_fact.id] = scene_fact

        previous_facts: list[Fact] = []
        updated_facts: list[Fact] = []
        for fact in candidate_facts.values():
            before_fact = fact.model_copy(deep=True)
            next_fact = fact.model_copy(deep=True)
            fact_changed = False
            for cid in recipients:
                if cid not in next_fact.known_by:
                    next_fact.known_by.append(cid)
                    fact_changed = True
            if next_fact.secrecy == "secret" and (
                recipients or fact.id in explicit_facts
            ):
                next_fact.secrecy = "restricted"
                fact_changed = True
            if fact_changed:
                previous_facts.append(before_fact)
                updated_facts.append(next_fact)
                if next_fact.identity_target_character_id is not None:
                    target_id = next_fact.identity_target_character_id
                    target_char = self._load_character_safe(target_id)
                    if target_char is not None:
                        true_psn = target_char.true_persona()
                        for cid in recipients:
                            if cid == target_id:
                                continue
                            ch = ensure_char(cid)
                            cur_acq = ch.acquaintances.get(target_id)
                            if cur_acq is None or not cur_acq.knows_true_identity:
                                ch.acquaintances[target_id] = Acquaintance(
                                    persona_id=(
                                        cur_acq.persona_id
                                        if cur_acq is not None
                                        else true_psn.id
                                    ),
                                    knows_true_identity=True,
                                )

        modified_before = [
            before_characters[cid]
            for cid, ch in updated_characters.items()
            if ch != before_characters[cid]
        ]
        modified_chars = [
            ch
            for cid, ch in updated_characters.items()
            if ch != before_characters[cid]
        ]
        snapshot = TurnSnapshot(
            turn=turn,
            event_type="DIVINE_INJECT",
            previous_characters=modified_before,
            previous_local_state=copy.deepcopy(scene.local_state),
            previous_ticking_clocks=[
                clock.model_copy(deep=True) for clock in scene.ticking_clocks
            ],
            added_rumor_ids=[],
            previous_facts=previous_facts,
            previous_proposal_count=len(scene.pending_rule_proposals),
            extra_event_count=0,
        )
        scene.turn_snapshots = [*scene.turn_snapshots, snapshot][
            -MAX_TURN_SNAPSHOTS:
        ]
        scene.events = [*scene.events, event]
        divine_visible = (
            list(event.visible_to)
            if event.visible_to is not None
            else list(scene.active_participants())
        )
        divine_tags: list[str] = [scene.scene_id, *divine_visible]
        if scene.location_id is not None:
            divine_tags.append(scene.location_id)
        divine_event = WorldEvent(
            id=self._memory.new_event_id("evt_div"),
            day=world.clock.current_day,
            kind="divine",
            summary=event.referee_result or event_text.strip(),
            location_id=scene.location_id,
            participant_ids=divine_visible,
            entity_tags=divine_tags,
            importance=4,
            visible_to=event.visible_to,
            fact_ids=list(explicit_facts),
            source_scene_id=scene.scene_id,
        )
        event_chunks = self._memory.prepare_append_events([divine_event])
        # 天道揭示、事实更新、轮前快照与场景事件必须一起生效。
        self._state.commit(
            StateWrites(
                characters=modified_chars,
                facts=updated_facts,
                event_chunks=event_chunks,
                scene=scene,
            )
        )
        if self._history is not None:
            self._history.commit(
                "inject",
                summary=event_text.strip().splitlines()[0][:60],
                scene_id=scene.scene_id,
                day=world.clock.current_day,
            )
        return event

    # ------------------------------------------------------------------ 撤回
    async def undo_turn(self, scene_id: str) -> UndoTurnPayload:
        """撤销最后一轮（支持 CHARACTER_TURN 与 DIVINE_INJECT），精确还原状态。"""
        async with self._locks.scene_lock(scene_id), self._locks.world_lock():
            scene = load_scene_or_404(self._state, scene_id)
            ensure_scene_active(scene)
            snapshot, pop_count = self._resolve_latest_snapshot(scene)

            world = self._state.load_world()
            removed_events = scene.events[-pop_count:]
            main_event = removed_events[0]
            extra_events = removed_events[1:]

            updated_scene, updated_world, restored_map, restored_facts = (
                self._restore_from_snapshot(
                    scene, world, snapshot, pop_count
                )
            )

            if self._history is not None:
                self._history.ensure_repo()
            self._state.commit(
                StateWrites(
                    world=(
                        updated_world if snapshot.added_rumor_ids else None
                    ),
                    characters=list(restored_map.values()),
                    facts=restored_facts,
                    scene=updated_scene,
                    allow_immutable_core_change=True,
                )
            )
            if self._history is not None:
                self._history.commit(
                    "undo_turn",
                    summary=f"turn {snapshot.turn}",
                    scene_id=updated_scene.scene_id,
                    day=updated_world.clock.current_day,
                )

            all_participants = self._load_participants(updated_scene)
            return UndoTurnPayload(
                undone_event=main_event,
                undone_extra_events=extra_events,
                scene=updated_scene,
                world=updated_world,
                characters=[
                    all_participants[cid]
                    for cid in updated_scene.participants
                ],
            )

    # ------------------------------------------------------------------ 推演
    async def next_turn(
        self,
        scene_id: str,
        forced_actor_id: str | None = None,
        *,
        use_fate_dice: bool = False,
        fate_dice_seed: int | None = None,
    ) -> AsyncIterator[StageEvent]:
        """推进一轮，依次产出 actor_picked -> char_delta* -> char_acted
        -> referee_delta* -> turn_done。
        """
        async with self._locks.scene_lock(scene_id):
            scene = self._load_scene_fast(scene_id)
            ensure_scene_active(scene)
            world = self._load_world_fast()
            characters = self._load_participants(scene)

            async for stage_event in self._execute_turn_locked(
                world=world,
                scene=scene,
                characters=characters,
                forced_actor_id=forced_actor_id,
                director_note=None,
                operation_name="next_turn",
                git_commit_op=None,
                allow_immutable_core_change=False,
                use_fate_dice=use_fate_dice,
                fate_dice_seed=fate_dice_seed,
            ):
                yield stage_event

    # ------------------------------------------------------------------ 重骰
    async def regenerate_turn(
        self,
        scene_id: str,
        *,
        forced_actor_id: str | None = None,
        director_note: str | None = None,
        use_fate_dice: bool | None = None,
        fate_dice_seed: int | None = None,
    ) -> AsyncIterator[StageEvent]:
        """重骰最后一轮角色演出（ADR-V16-07：内存还原推演，全通过再原子覆写）。"""
        async with self._locks.scene_lock(scene_id):
            scene = load_scene_or_404(self._state, scene_id)
            ensure_scene_active(scene)
            snapshot, pop_count = self._resolve_latest_snapshot(scene)
            main_event = scene.events[-pop_count]
            if main_event.type != "CHARACTER_TURN":
                raise InvalidOperationError(
                    "仅支持重骰最后一轮角色演出（CHARACTER_TURN）；"
                    "天道注入事件请使用撤回功能"
                )
            resolved_use_dice = (
                use_fate_dice
                if use_fate_dice is not None
                else (main_event.fate_dice is not None)
            )

            world = self._state.load_world()
            base_scene, base_world, restored_map, _restored_facts = (
                self._restore_from_snapshot(scene, world, snapshot, pop_count)
            )
            disk_characters = self._load_participants(base_scene)
            base_characters = {
                cid: restored_map.get(cid, disk_characters[cid]).model_copy(
                    deep=True
                )
                for cid in base_scene.participants
            }

            async for stage_event in self._execute_turn_locked(
                world=base_world,
                scene=base_scene,
                characters=base_characters,
                forced_actor_id=forced_actor_id,
                director_note=director_note,
                operation_name="regenerate_turn",
                git_commit_op="regenerate_turn",
                allow_immutable_core_change=True,
                use_fate_dice=resolved_use_dice,
                fate_dice_seed=fate_dice_seed,
                is_regenerate=True,
                removed_rumor_ids=tuple(snapshot.added_rumor_ids),
            ):
                yield stage_event

    # ------------------------------------------------------------------ 提案审批
    async def resolve_rule_proposal(
        self,
        scene_id: str,
        proposal_id: str,
        decision: Literal["approve", "reject"],
    ) -> ResolveRuleProposalResponse:
        async with self._locks.scene_lock(scene_id), self._locks.world_lock():
            return await self._resolve_rule_proposal_locked(
                scene_id, proposal_id, decision
            )

    async def _resolve_rule_proposal_locked(
        self,
        scene_id: str,
        proposal_id: str,
        decision: Literal["approve", "reject"],
    ) -> ResolveRuleProposalResponse:
        scene = load_scene_or_404(self._state, scene_id)
        world = self._load_world_fast()
        updated_scene = scene.model_copy(deep=True)
        target_idx = next(
            (
                idx
                for idx, item in enumerate(
                    updated_scene.pending_rule_proposals
                )
                if item.id == proposal_id
            ),
            None,
        )
        if target_idx is None:
            raise ResourceNotFoundError(f"提案不存在：{proposal_id}")
        proposal = updated_scene.pending_rule_proposals[target_idx]
        if proposal.status != "pending":
            raise InvalidOperationError("该提案已处理，无法重复操作")

        if decision == "reject":
            next_prop = proposal.model_copy(update={"status": "rejected"})
            updated_scene.pending_rule_proposals[target_idx] = next_prop
            self._state.commit(StateWrites(scene=updated_scene))
            return ResolveRuleProposalResponse(
                proposal=next_prop,
                scene=updated_scene,
            )

        modified_chars: list[Character] = []
        modified_items: list[Item] = []
        new_events: list[WorldEvent] = []

        if proposal.kind == "death":
            if proposal.character_id is None:
                raise InvalidOperationError("死亡提案缺少 character_id")
            char = load_character_or_404(
                self._state, proposal.character_id
            ).model_copy(deep=True)
            char.status.alive = False
            char.status.hp = "已死亡"
            modified_chars.append(char)
            tags: list[str] = [char.id, *char.faction_ids]
            if char.location_id is not None:
                tags.append(char.location_id)
            new_events.append(
                WorldEvent(
                    id=self._memory.new_event_id("evt_die"),
                    day=world.clock.current_day,
                    kind="death",
                    summary=(
                        f"{char.immutable_core.name}身死道消"
                        + (
                            f"（{proposal.reason}）"
                            if proposal.reason
                            else ""
                        )
                    ),
                    location_id=char.location_id,
                    participant_ids=[char.id],
                    entity_tags=tags,
                    importance=5,
                    visible_to=None,
                    source_scene_id=scene.scene_id,
                )
            )

        elif proposal.kind == "item_transfer":
            if proposal.item_id is None:
                raise InvalidOperationError("易主提案缺少 item_id")
            try:
                item = (
                    self._repo.get_item(proposal.item_id)
                    if self._repo is not None
                    else self._state.load_item(proposal.item_id)
                )
            except FileNotFoundError as exc:
                raise ResourceNotFoundError(
                    f"物品不存在：{proposal.item_id}"
                ) from exc
            if item.holder_character_id != proposal.from_character_id:
                raise InvalidOperationError(
                    f"物品「{item.name}」当前持有状态已变化，提案已失效"
                )
            updated_item = item.model_copy(
                update={
                    "holder_character_id": proposal.to_character_id,
                    "location_id": proposal.to_location_id,
                }
            )
            touched_chars: dict[str, Character] = {}
            participants: list[str] = []
            if proposal.from_character_id is not None:
                old_char = load_character_or_404(
                    self._state, proposal.from_character_id
                ).model_copy(deep=True)
                old_char.item_ids = [
                    iid
                    for iid in old_char.item_ids
                    if iid != updated_item.id
                ]
                touched_chars[old_char.id] = old_char
                participants.append(old_char.id)
            if proposal.to_character_id is not None:
                new_char = touched_chars.get(
                    proposal.to_character_id
                ) or load_character_or_404(
                    self._state, proposal.to_character_id
                ).model_copy(deep=True)
                if updated_item.id not in new_char.item_ids:
                    new_char.item_ids.append(updated_item.id)
                touched_chars[new_char.id] = new_char
                if new_char.id not in participants:
                    participants.append(new_char.id)

            note = proposal.summary
            evt = WorldEvent(
                id=self._memory.new_event_id("evt_itm"),
                day=world.clock.current_day,
                kind="item_transfer",
                summary=note,
                location_id=updated_item.location_id or scene.location_id,
                participant_ids=participants,
                entity_tags=[updated_item.id, *participants],
                importance=4,
                visible_to=None,
                source_scene_id=scene.scene_id,
            )
            new_events.append(evt)
            updated_item = updated_item.model_copy(
                update={
                    "provenance_event_ids": [
                        *updated_item.provenance_event_ids,
                        evt.id,
                    ]
                }
            )
            for char in touched_chars.values():
                char.memories.append(
                    MemoryRef(
                        event_id=evt.id,
                        note=note,
                        importance=4,
                        pinned=False,
                    )
                )
            modified_chars.extend(touched_chars.values())
            modified_items.append(updated_item)

        elif proposal.kind == "breakthrough":
            if (
                proposal.character_id is None
                or proposal.target_realm_id is None
            ):
                raise InvalidOperationError("破境提案缺少角色或目标境界")
            ps = (
                self._repo.get_power_system()
                if self._repo is not None
                else self._state.load_power_system()
            )
            if (
                ps is None
                or ps.realm_by_id(proposal.target_realm_id) is None
            ):
                raise InvalidOperationError("目标境界不存在，提案已失效")
            char = load_character_or_404(
                self._state, proposal.character_id
            ).model_copy(deep=True)
            label = ps.format_realm_label(
                proposal.target_realm_id, proposal.target_stage_index
            )
            char.progression = char.progression.model_copy(
                update={
                    "realm_id": proposal.target_realm_id,
                    "stage_index": proposal.target_stage_index,
                    "tier": label,
                    "exp_progress": 0,
                    "bottleneck": char.progression.bottleneck.model_copy(
                        update={"locked": False}
                    ),
                }
            )
            tags_brk: list[str] = [char.id, *char.faction_ids]
            if char.location_id is not None:
                tags_brk.append(char.location_id)
            evt = WorldEvent(
                id=self._memory.new_event_id("evt_brk"),
                day=world.clock.current_day,
                kind="breakthrough",
                summary=f"{char.immutable_core.name}跨阶突破至「{label}」",
                location_id=char.location_id,
                participant_ids=[char.id],
                entity_tags=tags_brk,
                importance=5,
                visible_to=None,
                source_scene_id=scene.scene_id,
            )
            new_events.append(evt)
            pinned_cnt = sum(1 for m in char.memories if m.pinned)
            char.memories.append(
                MemoryRef(
                    event_id=evt.id,
                    note=evt.summary,
                    importance=5,
                    pinned=(pinned_cnt < MAX_PINNED_MEMORIES),
                )
            )
            modified_chars.append(char)

        next_prop = proposal.model_copy(update={"status": "approved"})
        updated_scene.pending_rule_proposals[target_idx] = next_prop
        event_chunks = self._memory.prepare_append_events(new_events)
        self._state.commit(
            StateWrites(
                scene=updated_scene,
                characters=modified_chars,
                items=modified_items,
                event_chunks=event_chunks,
            )
        )
        return ResolveRuleProposalResponse(
            proposal=next_prop,
            scene=updated_scene,
            characters=modified_chars,
            items=modified_items,
        )

    # ------------------------------------------------------------------ 内部核心
    async def _execute_turn_locked(
        self,
        *,
        world: World,
        scene: Scene,
        characters: Mapping[str, Character],
        forced_actor_id: str | None,
        director_note: str | None,
        operation_name: str,
        git_commit_op: str | None,
        allow_immutable_core_change: bool,
        use_fate_dice: bool = False,
        fate_dice_seed: int | None = None,
        is_regenerate: bool = False,
        removed_rumor_ids: Sequence[str] = (),
    ) -> AsyncIterator[StageEvent]:
        cleaned_note = director_note.strip() if director_note else None
        if cleaned_note:
            self._validate_director_note(world, scene, cleaned_note)

        handle: OperationHandle | None = None
        if self._usage is not None:
            handle = self._usage.start_operation(
                operation_name,
                scene_id=scene.scene_id,
            )
        try:
            turn = self._next_turn(scene)

            actor = await self._pick_actor(
                world,
                scene,
                characters,
                forced_actor_id,
            )
            actor_persona = self._knowledge.active_persona(actor, scene)
            actor_display_name = actor_persona.display_name
            known_names = self._knowledge.names_for(actor, scene)
            yield StageEvent(
                "actor_picked",
                {
                    "scene_id": scene.scene_id,
                    "turn": turn,
                    "actor_id": actor.id,
                    "actor_name": actor_display_name,
                },
            )

            action: CharacterActionOutput | None = None
            if self._supports_streaming():
                queue: asyncio.Queue[StageEvent | None] = asyncio.Queue()

                async def on_char_delta(field: str, piece: str) -> None:
                    queue.put_nowait(
                        StageEvent(
                            "char_delta",
                            {
                                "scene_id": scene.scene_id,
                                "turn": turn,
                                "actor_id": actor.id,
                                "field": field,
                                "delta": piece,
                            },
                        )
                    )

                async def run_act() -> CharacterActionOutput:
                    try:
                        return await self._act(
                            world,
                            actor,
                            scene,
                            known_names,
                            director_note=cleaned_note,
                            on_delta=on_char_delta,
                        )
                    finally:
                        queue.put_nowait(None)

                act_task = asyncio.create_task(run_act())
                try:
                    while True:
                        item = await queue.get()
                        if item is None:
                            break
                        yield item
                    action = await act_task
                finally:
                    if not act_task.done():
                        act_task.cancel()
            else:
                action = await self._act(
                    world,
                    actor,
                    scene,
                    known_names,
                    director_note=cleaned_note,
                )

            assert action is not None
            self._validate_actor_output(world, scene, actor, action)
            yield StageEvent(
                "char_acted",
                {
                    "scene_id": scene.scene_id,
                    "turn": turn,
                    "actor_id": actor.id,
                    "actor_name": actor_display_name,
                    "thought": action.thought,
                    "action_intent": action.action_intent,
                    "speech": action.speech,
                },
            )

            fate_dice: FateDiceRoll | None = (
                self._rules.roll_fate_dice(
                    actor,
                    scene,
                    characters,
                    seed=fate_dice_seed,
                )
                if use_fate_dice
                else None
            )
            power_brief = self._rules.power_brief(scene, characters)
            fate_constraint = fate_dice.summary if fate_dice else None

            referee: RefereeOutput | None = None
            if self._supports_streaming():
                ref_queue: asyncio.Queue[StageEvent | None] = asyncio.Queue()

                async def on_ref_delta(_field: str, piece: str) -> None:
                    ref_queue.put_nowait(
                        StageEvent(
                            "referee_delta",
                            {
                                "scene_id": scene.scene_id,
                                "turn": turn,
                                "delta": piece,
                            },
                        )
                    )

                async def run_resolve() -> RefereeOutput:
                    try:
                        return await self._resolve(
                            world,
                            actor,
                            action,
                            scene,
                            characters,
                            power_brief=power_brief,
                            fate_dice_constraint=fate_constraint,
                            on_delta=on_ref_delta,
                        )
                    finally:
                        ref_queue.put_nowait(None)

                resolve_task = asyncio.create_task(run_resolve())
                try:
                    while True:
                        item = await ref_queue.get()
                        if item is None:
                            break
                        yield item
                    referee = await resolve_task
                finally:
                    if not resolve_task.done():
                        resolve_task.cancel()
            else:
                referee = await self._resolve(
                    world,
                    actor,
                    action,
                    scene,
                    characters,
                    power_brief=power_brief,
                    fate_dice_constraint=fate_constraint,
                )

            assert referee is not None
            max_rule_retries = 2
            rule_warnings: list[str] = []
            validation = RulesValidationResult(sanitized_diff=referee.state_diff)
            raw_diff_for_commit = referee.state_diff
            for attempt in range(max_rule_retries + 1):
                referee = self._normalize_repeat_opportunity(scene, referee)
                validate_triggered_opportunity(
                    scene, referee.triggered_opportunity_id
                )
                self._validate_referee_output(
                    scene,
                    world,
                    action,
                    referee,
                    actor=actor,
                )
                raw_diff_for_commit = referee.state_diff
                validation = self._rules.validate_state_diff(
                    raw_diff_for_commit,
                    scene,
                    characters,
                    turn=turn,
                )
                if not validation.errors:
                    break
                if attempt < max_rule_retries:
                    feedback = (
                        "上一轮输出的 state_diff 违反了硬规则，"
                        "请修正后重新输出合法结果：\n"
                        + "\n".join(f"- {err}" for err in validation.errors)
                    )
                    referee = await self._resolve(
                        world,
                        actor,
                        action,
                        scene,
                        characters,
                        power_brief=power_brief,
                        fate_dice_constraint=fate_constraint,
                        rule_error_feedback=feedback,
                    )
                else:
                    rule_warnings = [
                        f"规则冲突已拦截：{err}" for err in validation.errors
                    ]
                    referee = referee.model_copy(
                        update={"state_diff": validation.sanitized_diff}
                    )

            # 提交阶段短暂获取 world_lock（严格遵守 scene_lock -> world_lock），
            # 吸收在途期间并发场景提交的最新状态并重新校验跨场景冲突。
            async with self._locks.world_lock():
                latest_world = self._load_world_fast()
                effective_world = latest_world.model_copy(deep=True)
                rumor_removed = False
                if removed_rumor_ids:
                    remove_set = set(removed_rumor_ids)
                    filtered_rumors = [
                        r
                        for r in effective_world.macro_state.public_rumors
                        if r.id not in remove_set
                    ]
                    rumor_removed = len(filtered_rumors) != len(
                        effective_world.macro_state.public_rumors
                    )
                    effective_world.macro_state.public_rumors = filtered_rumors

                if is_regenerate:
                    # 保留轮前快照角色状态，但同步外部并发事务已更新的实体系引用。
                    fresh_chars = self._load_participants(scene)
                    commit_characters: dict[str, Character] = {}
                    for cid, base_ch in characters.items():
                        fresh_ch = fresh_chars.get(cid)
                        if fresh_ch is not None:
                            commit_characters[cid] = base_ch.model_copy(
                                update={
                                    "item_ids": list(fresh_ch.item_ids),
                                    "faction_ids": list(fresh_ch.faction_ids),
                                    "status": (
                                        fresh_ch.status.model_copy(deep=True)
                                        if not fresh_ch.status.alive
                                        else base_ch.status.model_copy(deep=True)
                                    ),
                                }
                            )
                        else:
                            commit_characters[cid] = base_ch.model_copy(
                                deep=True
                            )
                else:
                    commit_characters = self._load_participants(scene)

                commit_validation = self._rules.validate_state_diff(
                    raw_diff_for_commit,
                    scene,
                    commit_characters,
                    turn=turn,
                )
                if commit_validation.errors:
                    for err in commit_validation.errors:
                        msg = f"规则冲突已拦截：{err}"
                        if msg not in rule_warnings:
                            rule_warnings.append(msg)
                validation = commit_validation

                (
                    updated_world,
                    updated_characters,
                    updated_scene,
                ) = apply_referee_state_diff(
                    effective_world,
                    commit_characters,
                    scene,
                    validation.sanitized_diff,
                )
                for cid, target_loc in validation.direct_location_moves:
                    if cid in updated_characters:
                        updated_characters[cid].location_id = target_loc.id
                        updated_characters[cid].location = target_loc.name

                stage_events_to_log: list[WorldEvent] = []
                for cid, next_idx, next_tier in validation.direct_stage_changes:
                    if cid in updated_characters:
                        ch = updated_characters[cid]
                        ch.progression = ch.progression.model_copy(
                            update={
                                "stage_index": next_idx,
                                "tier": next_tier,
                            }
                        )
                        stage_events_to_log.append(
                            WorldEvent(
                                id=self._memory.new_event_id("evt_brk"),
                                day=effective_world.clock.current_day,
                                kind="breakthrough",
                                summary=(
                                    f"{ch.immutable_core.name}在场景中晋升至「{next_tier}」"
                                ),
                                location_id=ch.location_id or scene.location_id,
                                participant_ids=[ch.id],
                                entity_tags=[ch.id, scene.scene_id],
                                importance=4,
                                visible_to=None,
                                source_scene_id=scene.scene_id,
                            )
                        )

                before_rumor_ids = {
                    rumor.id
                    for rumor in effective_world.macro_state.public_rumors
                }
                added_rumor_ids = [
                    rumor.id
                    for rumor in updated_world.macro_state.public_rumors
                    if rumor.id not in before_rumor_ids
                ]
                world_changed = rumor_removed or bool(added_rumor_ids)

                active_ids = updated_scene.active_participants()
                is_hidden_actor = updated_scene.is_hidden_presence(actor.id)
                if is_hidden_actor:
                    aware = updated_scene.hidden_aware_ids(actor.id)
                    event_visible_to: list[str] | None = [
                        cid
                        for cid in active_ids
                        if cid == actor.id or cid in aware
                    ]
                elif updated_scene.exited_participants:
                    event_visible_to = list(active_ids)
                else:
                    event_visible_to = None
                clock_visible_to: list[str] | None = (
                    list(active_ids)
                    if updated_scene.exited_participants
                    else None
                )
                event = SceneEvent(
                    turn=turn,
                    type="CHARACTER_TURN",
                    actor_id=actor.id,
                    actor_name=actor_display_name,
                    private_thought=action.thought,
                    action_intent=action.action_intent,
                    speech=action.speech,
                    referee_result=referee.referee_result,
                    visible_to=event_visible_to,
                    state_diff=validation.sanitized_diff,
                    triggered_opportunity_id=referee.triggered_opportunity_id,
                    fate_dice=fate_dice,
                    rule_warnings=rule_warnings,
                )
                if referee.triggered_opportunity_id is not None:
                    opportunity = updated_scene.opportunity(
                        referee.triggered_opportunity_id
                    )
                    if opportunity is not None:
                        # 本场广播的机缘名只进入当前在场角色的持久知识表，
                        # 已退场角色未亲历该轮，不得自动获得授权。
                        for character_id in active_ids:
                            character = updated_characters[character_id]
                            if (
                                opportunity.name
                                not in character.revealed_phrases
                            ):
                                character.revealed_phrases.append(
                                    opportunity.name
                                )

                # V1.6 副本倒计时逐轮流逝与归零自动触发危机钩子。
                referee_clock_ids = set(
                    validation.sanitized_diff.ticking_clocks.keys()
                )
                triggered_clocks: list[ExpiredClockNotice] = []
                extra_events: list[SceneEvent] = []
                next_extra_turn = turn + 1
                for clock in updated_scene.ticking_clocks:
                    if (
                        clock.id not in referee_clock_ids
                        and clock.remaining_hours > 0
                        and clock.hours_per_turn > 0
                    ):
                        clock.remaining_hours = max(
                            0, clock.remaining_hours - clock.hours_per_turn
                        )
                    if (
                        clock.remaining_hours == 0
                        and not clock.expired_triggered
                    ):
                        clock.expired_triggered = True
                        triggered_clocks.append(
                            ExpiredClockNotice(
                                clock_id=clock.id,
                                name=clock.name,
                                expiry_hook=clock.expiry_hook,
                            )
                        )
                        if clock.expiry_hook:
                            extra_events.append(
                                SceneEvent(
                                    turn=next_extra_turn,
                                    type="DIVINE_INJECT",
                                    referee_result=(
                                        f"【倒计时归零 · {clock.name}】"
                                        f"{clock.expiry_hook}"
                                    ),
                                    visible_to=clock_visible_to,
                                )
                            )
                            next_extra_turn += 1

                modified_before = [
                    commit_characters[character_id].model_copy(deep=True)
                    for character_id in scene.participants
                    if updated_characters[character_id]
                    != commit_characters[character_id]
                ]
                snapshot = TurnSnapshot(
                    turn=turn,
                    event_type="CHARACTER_TURN",
                    previous_characters=modified_before,
                    previous_local_state=copy.deepcopy(scene.local_state),
                    previous_ticking_clocks=[
                        clock.model_copy(deep=True)
                        for clock in scene.ticking_clocks
                    ],
                    added_rumor_ids=added_rumor_ids,
                    previous_proposal_count=len(scene.pending_rule_proposals),
                    extra_event_count=len(extra_events),
                )
                updated_scene.turn_snapshots = [
                    *updated_scene.turn_snapshots,
                    snapshot,
                ][-MAX_TURN_SNAPSHOTS:]
                updated_scene.events = [
                    *updated_scene.events,
                    event,
                    *extra_events,
                ]
                if validation.proposals:
                    updated_scene.pending_rule_proposals = [
                        *updated_scene.pending_rule_proposals,
                        *validation.proposals,
                    ]

                if git_commit_op is not None and self._history is not None:
                    self._history.ensure_repo()

                turn_event_chunks = self._memory.prepare_append_events(
                    stage_events_to_log
                )
                # 角色、世界与场景作为单个事务落盘；崩溃会回滚到本轮之前。
                self._state.commit(
                    StateWrites(
                        world=updated_world if world_changed else None,
                        characters=list(updated_characters.values()),
                        scene=updated_scene,
                        event_chunks=turn_event_chunks,
                        allow_immutable_core_change=allow_immutable_core_change,
                    )
                )
                if git_commit_op is not None and self._history is not None:
                    self._history.commit(
                        git_commit_op,
                        summary=f"turn {turn}",
                        scene_id=updated_scene.scene_id,
                        day=updated_world.clock.current_day,
                    )

                payload = NextTurnPayload(
                    event=event,
                    scene=updated_scene,
                    characters=[
                        updated_characters[character_id]
                        for character_id in updated_scene.participants
                    ],
                    triggered_clocks=triggered_clocks,
                    rule_warnings=rule_warnings,
                    rule_proposals=validation.proposals,
                    usage=(
                        self._usage.summary_for(handle)
                        if self._usage is not None and handle is not None
                        else None
                    ),
                )
        finally:
            if self._usage is not None and handle is not None:
                await self._usage.finish_operation(handle)
        yield StageEvent("turn_done", payload.model_dump(mode="json"))

    # ------------------------------------------------------------------ 内部工具
    def _supports_streaming(self) -> bool:
        return callable(getattr(self._gateway, "stream_structured", None))

    def _load_participants(self, scene: Scene) -> dict[str, Character]:
        if self._repo is not None:
            result: dict[str, Character] = {}
            for character_id in scene.participants:
                try:
                    result[character_id] = self._repo.get_character(character_id)
                except FileNotFoundError:
                    result[character_id] = load_character_or_404(
                        self._state, character_id
                    )
            return result
        return {
            character_id: load_character_or_404(self._state, character_id)
            for character_id in scene.participants
        }

    @staticmethod
    def _resolve_latest_snapshot(scene: Scene) -> tuple[TurnSnapshot, int]:
        if not scene.events:
            raise OperationConflictError("当前场景尚无已落盘事件，无法撤回或重骰")
        if not scene.turn_snapshots:
            raise OperationConflictError(
                "缺少最近一轮的轮前快照（可能为旧存档或超出撤回上限），无法撤回或重骰"
            )
        snapshot = scene.turn_snapshots[-1]
        pop_count = 1 + snapshot.extra_event_count
        if len(scene.events) < pop_count:
            raise OperationConflictError("场景事件与轮前快照不匹配，无法安全回滚")
        main_event = scene.events[-pop_count]
        if (
            main_event.turn != snapshot.turn
            or main_event.type != snapshot.event_type
        ):
            raise OperationConflictError(
                "最近一轮缺少匹配的轮前快照，无法安全撤回或重骰"
            )
        return snapshot, pop_count

    @staticmethod
    def _restore_from_snapshot(
        scene: Scene,
        world: World,
        snapshot: TurnSnapshot,
        pop_count: int,
    ) -> tuple[Scene, World, dict[str, Character], list[Fact]]:
        updated_scene = scene.model_copy(deep=True)
        updated_scene.events = updated_scene.events[:-pop_count]
        updated_scene.turn_snapshots = updated_scene.turn_snapshots[:-1]
        updated_scene.pending_rule_proposals = list(
            updated_scene.pending_rule_proposals[
                : snapshot.previous_proposal_count
            ]
        )
        updated_scene.local_state = copy.deepcopy(snapshot.previous_local_state)
        updated_scene.ticking_clocks = [
            clock.model_copy(deep=True)
            for clock in snapshot.previous_ticking_clocks
        ]

        updated_world = world.model_copy(deep=True)
        if snapshot.added_rumor_ids:
            remove_ids = set(snapshot.added_rumor_ids)
            updated_world.macro_state.public_rumors = [
                rumor
                for rumor in updated_world.macro_state.public_rumors
                if rumor.id not in remove_ids
            ]

        restored_map = {
            character.id: character.model_copy(deep=True)
            for character in snapshot.previous_characters
        }
        restored_facts = [
            fact.model_copy(deep=True) for fact in snapshot.previous_facts
        ]
        return updated_scene, updated_world, restored_map, restored_facts

    def _validate_director_note(
        self,
        world: World,
        scene: Scene,
        director_note: str,
    ) -> None:
        if self._repo is not None:
            extra_secrets = self._repo.all_scene_secret_phrases(
                exclude_scene_id=scene.scene_id
            )
            forbidden_thoughts = list(
                dict.fromkeys(
                    [
                        *self._context.other_private_thoughts(scene),
                        *self._repo.all_other_private_thoughts(),
                    ]
                )
            )
        else:
            other_scenes = [
                item
                for item in self._state.list_scenes()
                if item.scene_id != scene.scene_id
            ]
            extra_secrets = [
                phrase
                for item in other_scenes
                for phrase in self._context.scene_secret_phrases(item)
            ]
            forbidden_thoughts = list(
                dict.fromkeys(
                    [
                        *self._context.other_private_thoughts(scene),
                        *(
                            thought
                            for item in other_scenes
                            for thought in self._context.other_private_thoughts(
                                item
                            )
                        ),
                    ]
                )
            )
        allowed = [
            *self._context.revealed_opportunity_phrases(
                scene,
                broadcast_only=True,
                include_details=True,
                active_only=True,
            ),
            *self._context.revealed_event_phrases(
                scene,
                broadcast_only=True,
                active_only=True,
            ),
            *self._knowledge.public_fact_phrases(),
        ]
        try:
            self._context.assert_text_safe(
                director_note,
                world,
                scene,
                allowed_phrases=allowed,
                forbidden_private_thoughts=forbidden_thoughts,
                extra_secret_phrases=extra_secrets,
                location="导演微调指令",
            )
            self._knowledge.assert_observer_text_safe(
                director_note,
                None,
                scene=scene,
                active_audience_only=True,
                allowed_phrases=allowed,
                forbidden_private_thoughts=forbidden_thoughts,
                location="导演微调指令",
            )
        except ContextIsolationError as exc:
            raise InvalidOperationError(
                "导演微调指令包含未公开的秘密、未识破真名或他人内心，"
                "请改写为角色可见的叙事引导"
            ) from exc

    async def _pick_actor(
        self,
        world: World,
        scene: Scene,
        characters: Mapping[str, Character],
        forced_actor_id: str | None,
    ) -> Character:
        if forced_actor_id is not None:
            return select_actor(
                scene,
                characters,
                character_id=forced_actor_id,
                label="天道指定角色",
                active_only=True,
            )

        visible_alive = self._knowledge.pick_actor_participants(
            scene, characters
        )
        if not visible_alive:
            any_alive_hidden = any(
                characters[cid].status.alive
                for cid in scene.active_participants()
            )
            if any_alive_hidden:
                raise OperationConflictError(
                    "当前舞台仅剩隐匿存在角色，请由天道显式指定行动者"
                )
            raise OperationConflictError("当前舞台没有在场的存活角色，无法继续推演")

        pick_names = {
            char.id: self._knowledge.active_persona(char, scene).display_name
            for char in visible_alive
        }
        prompt = self._context.render(
            "pick_actor.j2",
            participants=self._context.pick_actor_participants(
                visible_alive,
                names=pick_names,
            ),
            visible_history=self._context.format_pick_history(scene),
            forced_actor_id=None,
        )
        public_facts = self._knowledge.public_fact_phrases()
        pick_allowed = [
            *self._context.revealed_opportunity_phrases(
                scene,
                broadcast_only=True,
                include_details=True,
                active_only=True,
            ),
            *self._context.revealed_event_phrases(
                scene,
                broadcast_only=True,
                active_only=True,
            ),
            *public_facts,
        ]
        self._context.assert_agent_output_safe(
            prompt,
            world,
            scene,
            allowed_phrases=pick_allowed,
            forbidden_private_thoughts=self._context.other_private_thoughts(
                scene
            ),
            location="选角 Prompt",
        )
        self._knowledge.assert_observer_text_safe(
            prompt,
            None,
            scene=scene,
            allowed_phrases=pick_allowed,
            forbidden_private_thoughts=self._context.other_private_thoughts(
                scene
            ),
            location="选角 Prompt",
        )
        result = await self._gateway.complete_structured(
            [{"role": "user", "content": prompt}],
            PickActorOutput,
            tier="fast",
            temperature=0.2,
            operation="pick_actor",
            scene_id=scene.scene_id,
        )
        if scene.is_hidden_presence(result.actor_id):
            raise InvalidOperationError(
                f"自动选角不得选中隐匿存在角色：{result.actor_id}"
            )
        return select_actor(
            scene,
            characters,
            character_id=result.actor_id,
            label="自动选角结果",
            active_only=True,
        )

    async def _act(
        self,
        world: World,
        actor: Character,
        scene: Scene,
        known_names: Mapping[str, str],
        *,
        director_note: str | None = None,
        on_delta: DeltaCallback | None = None,
    ) -> CharacterActionOutput:
        lore_entries = self._lore.select_for_character(world, actor, scene)
        all_scenes_arg = (
            self._list_scenes()
            if lore_entries
            else [scene]
        )
        spec = self._knowledge.security_spec_for(actor, scene=scene)
        public_facts = self._knowledge.public_fact_phrases()
        visible_pids = scene.visible_active_participants_for(actor.id)
        total_budget = self._memory._settings.character_context_budget
        raw_history = self._context.format_visible_history(actor, scene)
        raw_recall = self._memory.recall(
            actor,
            scene,
            current_day=world.clock.current_day,
            recall_budget=None,
        )
        # 快速路径：记忆与本场历史明显在总预算安全范围内时跳过二次探测，保持低延迟
        if (
            estimate_tokens(raw_recall.text)
            + estimate_tokens(raw_history)
            + 2000
            <= total_budget
        ):
            messages = self._context.build_character_messages(
                world,
                actor,
                scene,
                known_names=known_names,
                lore_entries=lore_entries,
                all_scenes=all_scenes_arg,
                director_note=director_note,
                observer_allowed_phrases=spec.allowed_phrases,
                observer_forbidden_phrases=spec.forbidden_phrases,
                observer_forbidden_true_names=spec.forbidden_true_names,
                observer_private_thoughts=spec.forbidden_private_thoughts,
                visible_participant_ids=visible_pids,
                public_fact_phrases=public_facts,
                memory_block_override=raw_recall.text,
                history_text_override=raw_history,
            )
        else:
            # 估算系统 + 动态固定部分，按比例分配并顺延剩余额度给记忆与本场历史
            probe_messages = self._context.build_character_messages(
                world,
                actor,
                scene,
                known_names=known_names,
                lore_entries=lore_entries,
                all_scenes=all_scenes_arg,
                director_note=director_note,
                observer_allowed_phrases=spec.allowed_phrases,
                observer_forbidden_phrases=spec.forbidden_phrases,
                observer_forbidden_true_names=spec.forbidden_true_names,
                observer_private_thoughts=spec.forbidden_private_thoughts,
                visible_participant_ids=visible_pids,
                public_fact_phrases=public_facts,
                memory_block_override="",
                history_text_override="",
            )
            fixed_sys = estimate_tokens(probe_messages[0]["content"])
            fixed_intro_tail = estimate_tokens(
                probe_messages[1]["content"]
            ) + estimate_tokens(probe_messages[3]["content"])
            recall_budget, history_budget = self._memory.allocate_budgets(
                total_budget,
                sys_tokens=fixed_sys,
                dynamic_tokens=fixed_intro_tail
                + estimate_tokens("本场已发生：\n"),
                recall_tokens=estimate_tokens(raw_recall.text),
                history_tokens=estimate_tokens(raw_history),
            )
            recalled = (
                raw_recall
                if estimate_tokens(raw_recall.text) <= recall_budget
                else self._memory.recall(
                    actor,
                    scene,
                    current_day=world.clock.current_day,
                    recall_budget=recall_budget,
                )
            )
            history_text = await self._memory.prepare_scene_history(
                world,
                actor,
                scene,
                history_budget=history_budget,
            )
            messages = self._context.build_character_messages(
                world,
                actor,
                scene,
                known_names=known_names,
                lore_entries=lore_entries,
                all_scenes=all_scenes_arg,
                director_note=director_note,
                observer_allowed_phrases=spec.allowed_phrases,
                observer_forbidden_phrases=spec.forbidden_phrases,
                observer_forbidden_true_names=spec.forbidden_true_names,
                observer_private_thoughts=spec.forbidden_private_thoughts,
                visible_participant_ids=visible_pids,
                public_fact_phrases=public_facts,
                memory_block_override=recalled.text,
                history_text_override=history_text,
            )
        plain_messages: list[dict[str, str]] = [
            {"role": message["role"], "content": message["content"]}
            for message in messages
        ]
        if on_delta is not None and self._supports_streaming():
            return await self._gateway.stream_structured(
                plain_messages,
                CharacterActionOutput,
                tier="strong",
                temperature=0.8,
                operation="char_act",
                scene_id=scene.scene_id,
                character_id=actor.id,
                stream_fields=("thought", "action_intent", "speech"),
                on_field_delta=on_delta,
            )
        return await self._gateway.complete_structured(
            plain_messages,
            CharacterActionOutput,
            tier="strong",
            temperature=0.8,
            operation="char_act",
            scene_id=scene.scene_id,
            character_id=actor.id,
        )

    async def _resolve(
        self,
        world: World,
        actor: Character,
        action: CharacterActionOutput,
        scene: Scene,
        characters: Mapping[str, Character],
        *,
        power_brief: str = "",
        fate_dice_constraint: str | None = None,
        rule_error_feedback: str | None = None,
        on_delta: DeltaCallback | None = None,
    ) -> RefereeOutput:
        lore_entries = self._lore.select_for_referee(world, scene, characters)
        actor_persona = self._knowledge.active_persona(actor, scene)
        disguise_notes: list[str] = []
        if not actor_persona.is_true_identity:
            disguise_notes.append(
                f"该角色真名为【{actor.immutable_core.name}】，本场当前以化名【{actor_persona.display_name}】示人；"
                f"对外叙事请称呼【{actor_persona.display_name}】，切勿向未识破真身者透底。"
            )
        if scene.is_hidden_presence(actor.id):
            aware = sorted(scene.hidden_aware_ids(actor.id))
            disguise_notes.append(
                f"该角色本场处于隐匿存在（hidden_presence），仅 {aware} 知晓其存在，"
                "禁止生成公开传闻暴露其行踪。"
            )
        other_participants = [
            self._knowledge.active_persona(characters[cid], scene).display_name
            for cid in scene.active_participants()
            if cid != actor.id
        ]
        prompt = self._context.render(
            "referee_resolve.j2",
            lore_entries=lore_entries,
            world_rules=world.world_rules,
            hidden_truth=scene.hidden_truth or "本场无额外隐藏真相。",
            local_state=scene.local_state,
            ticking_clocks=[
                clock.model_dump(mode="json")
                for clock in scene.ticking_clocks
            ],
            hidden_opportunities=[
                opportunity.model_dump(mode="json")
                for opportunity in scene.hidden_opportunities
            ],
            triggered_opportunity_ids=[
                event.triggered_opportunity_id
                for event in scene.events
                if event.triggered_opportunity_id is not None
            ],
            override_rules=scene.override_rules or "无",
            character_states={
                character_id: {
                    "status": characters[character_id].status.model_dump(
                        mode="json"
                    ),
                    "inventory": list(characters[character_id].inventory),
                }
                for character_id in scene.active_participants()
            },
            power_brief=power_brief,
            visible_history=self._context.format_referee_history(scene),
            actor_name=actor_persona.display_name,
            actor_id=actor.id,
            actor_disguise_note=" ".join(disguise_notes),
            fate_dice_constraint=fate_dice_constraint,
            action_intent=action.action_intent,
            scene_mode=scene.mode,
            other_participants=other_participants,
        )
        if rule_error_feedback:
            prompt = f"{prompt}\n\n{rule_error_feedback}"
        if on_delta is not None and self._supports_streaming():
            return await self._gateway.stream_structured(
                [{"role": "user", "content": prompt}],
                RefereeOutput,
                tier="strong",
                temperature=0.2,
                operation="referee",
                scene_id=scene.scene_id,
                character_id=actor.id,
                stream_fields=("referee_result",),
                on_field_delta=on_delta,
            )
        return await self._gateway.complete_structured(
            [{"role": "user", "content": prompt}],
            RefereeOutput,
            tier="strong",
            temperature=0.2,
            operation="referee",
            scene_id=scene.scene_id,
            character_id=actor.id,
        )

    def _validate_actor_output(
        self,
        world: World,
        scene: Scene,
        actor: Character,
        action: CharacterActionOutput,
    ) -> None:
        spec = self._knowledge.security_spec_for(actor, scene=scene)
        public_facts = self._knowledge.public_fact_phrases()
        allowed = [
            *self._context.revealed_opportunity_phrases(
                scene,
                character_id=actor.id,
                include_details=True,
            ),
            *self._context.revealed_event_phrases(
                scene,
                character_id=actor.id,
            ),
            *actor.revealed_phrases,
            *spec.allowed_phrases,
            *public_facts,
        ]
        known = self._context.character_known_phrases(actor)
        forbidden = list(
            dict.fromkeys(
                [
                    *self._context.other_private_thoughts(
                        scene,
                        exclude_character_id=actor.id,
                    ),
                    *spec.forbidden_private_thoughts,
                ]
            )
        )
        for label, text in (
            ("thought", action.thought),
            ("action_intent", action.action_intent),
            ("speech", action.speech),
        ):
            self._context.assert_agent_output_safe(
                text,
                world,
                scene,
                allowed_phrases=allowed,
                forbidden_private_thoughts=forbidden,
                known_phrases=known,
                location=f"{actor.immutable_core.name} 的 {label}",
            )
            self._knowledge.assert_observer_text_safe(
                text,
                actor,
                scene=scene,
                allowed_phrases=allowed,
                forbidden_private_thoughts=forbidden,
                location=f"{actor.immutable_core.name} 的 {label}",
            )

    def _validate_referee_output(
        self,
        scene: Scene,
        world: World,
        action: CharacterActionOutput,
        referee: RefereeOutput,
        *,
        actor: Character | None = None,
    ) -> None:
        # 已经被当前在场广播触发的机缘，其名称/细节已经是公开线索；裁判可以
        # 在后续叙事中继续引用，但不能因此再次写入 triggered_opportunity_id。
        public_facts = self._knowledge.public_fact_phrases()
        allowed: list[str] = [
            *self._context.revealed_event_phrases(
                scene,
                broadcast_only=True,
                active_only=True,
            ),
            *self._context.revealed_opportunity_phrases(
                scene,
                broadcast_only=True,
                include_details=True,
                active_only=True,
            ),
            *public_facts,
        ]
        if referee.triggered_opportunity_id is not None:
            opportunity = scene.opportunity(referee.triggered_opportunity_id)
            if opportunity is not None:
                allowed.extend(
                    [
                        opportunity.name,
                        opportunity.trigger_condition,
                        opportunity.reward,
                    ]
                )
        forbidden = list(self._context.other_private_thoughts(scene))
        forbidden.append(action.thought)

        # referee_result 会对当前在场角色广播；私密事件正文绝不能被裁判转述出来。
        private_event_texts = self._context.private_event_texts(
            scene,
            active_only=True,
        )
        for private_text in private_event_texts:
            if private_text in referee.referee_result:
                raise ContextIsolationError(
                    "裁判 referee_result 即将泄露私密事件"
                )

        texts: list[tuple[str, str]] = [
            ("referee_result", referee.referee_result)
        ]
        for character_id, change in referee.state_diff.character_updates.items():
            if change.hp is not None:
                texts.append((f"{character_id}.hp", change.hp))
            if change.debuffs is not None:
                texts.extend(
                    (f"{character_id}.debuffs[{index}]", debuff)
                    for index, debuff in enumerate(change.debuffs)
                )
            texts.extend(
                (f"{character_id}.inventory_add[{index}]", item)
                for index, item in enumerate(change.inventory_add)
            )
            texts.extend(
                (f"{character_id}.inventory_remove[{index}]", item)
                for index, item in enumerate(change.inventory_remove)
            )
        for key, value in referee.state_diff.scene_local_state.items():
            texts.append((f"scene_local_state.key[{key}]", key))
            text = (
                value
                if isinstance(value, str)
                else json.dumps(value, ensure_ascii=False, default=str)
            )
            texts.append((f"scene_local_state.value[{key}]", text))

        is_hidden_turn = (
            actor is not None and scene.is_hidden_presence(actor.id)
        )
        for label, text in texts:
            self._context.assert_text_safe(
                text,
                world,
                scene,
                allowed_phrases=allowed,
                forbidden_private_thoughts=forbidden,
                location=f"裁判 {label}",
            )
            # 对可见广播文本执行观察者安检（防止在广播文本里泄露化名真名、非公开 Fact）
            self._knowledge.assert_observer_text_safe(
                text,
                actor if is_hidden_turn else None,
                scene=scene,
                active_audience_only=not is_hidden_turn,
                allowed_phrases=allowed,
                forbidden_private_thoughts=forbidden,
                location=f"裁判 {label}",
            )

        all_private_event_texts = self._context.private_event_texts(
            scene,
            active_only=False,
        )
        for index, rumor in enumerate(referee.state_diff.new_public_rumors):
            self._context.assert_text_safe(
                rumor,
                world,
                scene,
                allowed_phrases=allowed,
                forbidden_private_thoughts=forbidden,
                location=f"裁判 new_public_rumors[{index}]",
            )
            self._knowledge.assert_observer_text_safe(
                rumor,
                None,
                scene=scene,
                allowed_phrases=allowed,
                forbidden_private_thoughts=forbidden,
                location=f"裁判 new_public_rumors[{index}]",
            )
            for private_text in all_private_event_texts:
                if private_text in rumor or (
                    len(rumor) >= 6 and rumor in private_text
                ):
                    raise ContextIsolationError(
                        f"裁判 new_public_rumors[{index}] 即将泄露私密事件"
                    )

    @staticmethod
    def _normalize_repeat_opportunity(
        scene: Scene,
        referee: RefereeOutput,
    ) -> RefereeOutput:
        opportunity_id = referee.triggered_opportunity_id
        if opportunity_id is None:
            return referee
        repeated = any(
            event.triggered_opportunity_id == opportunity_id
            for event in scene.events
        )
        if not repeated:
            return referee
        logger.warning(
            "裁判重复触发已触发的机缘 %s（场景 %s），本轮按普通行动处理",
            opportunity_id,
            scene.scene_id,
        )
        return referee.model_copy(
            update={"triggered_opportunity_id": None}
        )

    @staticmethod
    def _normalize_reveals(
        reveal_phrases: Sequence[str],
        event_text: str,
    ) -> list[str]:
        reveals: list[str] = []
        for phrase in reveal_phrases:
            cleaned = phrase.strip()
            if not cleaned:
                continue
            if cleaned not in event_text:
                raise InvalidOperationError(
                    f"reveal_phrases 必须出现在天道事件正文中：{cleaned}"
                )
            if cleaned not in reveals:
                reveals.append(cleaned)
        return reveals

    def _load_character_safe(self, character_id: str) -> Character | None:
        if self._repo is not None:
            try:
                return self._repo.get_character(character_id)
            except FileNotFoundError:
                return None
        try:
            return self._state.load_character(character_id)
        except FileNotFoundError:
            return None

    def _validate_inject_event(
        self,
        scene: Scene,
        world: World,
        event_text: str,
        reveals: Sequence[str],
        forbidden_private_thoughts: Sequence[str],
        *,
        extra_allowed: Sequence[str] = (),
    ) -> None:
        # ADR-V16-06 绝对红线：先检他人内心；命中内心绝不返回 candidates，
        # 也不允许通过 reveal_phrases 放行。
        for thought in forbidden_private_thoughts:
            if contains_secret(event_text, thought):
                raise InvalidOperationError(
                    "天道事件包含他人内心独白；角色内心不允许作为公开事件或"
                    "揭示短语，请改写为客观公开表述"
                )

        allowed = [
            *reveals,
            *extra_allowed,
            *self._context.revealed_opportunity_phrases(
                scene,
                broadcast_only=True,
                include_details=True,
                active_only=True,
            ),
            *self._context.revealed_event_phrases(
                scene,
                broadcast_only=True,
                active_only=True,
            ),
        ]
        try:
            self._context.assert_text_safe(
                event_text,
                world,
                scene,
                allowed_phrases=allowed,
                forbidden_private_thoughts=forbidden_private_thoughts,
                location="天道事件",
            )
            self._knowledge.assert_observer_text_safe(
                event_text,
                None,
                scene=scene,
                allowed_phrases=allowed,
                forbidden_private_thoughts=forbidden_private_thoughts,
                location="天道事件",
            )
        except ContextIsolationError as exc:
            candidates = self._context.find_unallowed_secret_candidates(
                event_text,
                world,
                scene,
                allowed_phrases=allowed,
            )
            if candidates:
                raise SecretLeakError(
                    "天道事件包含未声明的秘密短语，请确认是否公开后重发",
                    candidates=candidates,
                ) from exc
            raise InvalidOperationError(
                "天道事件包含未声明的秘密或他人内心；如为合法揭示，"
                "请在 reveal_phrases 中显式声明（他人内心请改写为公开表述）"
            ) from exc

    @staticmethod
    def _next_turn(scene: Scene) -> int:
        if not scene.events:
            return 1
        return max(event.turn for event in scene.events) + 1

    def _load_volumes(self) -> VolumeLibrary:
        if self._repo is not None:
            return self._repo.get_volumes()
        return self._state.load_volumes()

    def _attach_scene_to_arc(
        self, scene_id: str, arc_id: str | None
    ) -> VolumeLibrary | None:
        if arc_id is None:
            return None
        return self._sync_scene_arc_membership(
            scene_id, old_arc_id=None, new_arc_id=arc_id
        )

    def _sync_scene_arc_membership(
        self,
        scene_id: str,
        *,
        old_arc_id: str | None,
        new_arc_id: str | None,
    ) -> VolumeLibrary | None:
        if old_arc_id is None and new_arc_id is None:
            return None
        lib = self._load_volumes()
        volumes = [vol.model_copy(deep=True) for vol in lib.volumes]
        found_new = new_arc_id is None
        changed = False
        for vol in volumes:
            for arc in vol.arcs:
                if (
                    arc.id == old_arc_id
                    and old_arc_id != new_arc_id
                    and scene_id in arc.scene_ids
                ):
                    arc.scene_ids = [
                        sid for sid in arc.scene_ids if sid != scene_id
                    ]
                    changed = True
                if arc.id == new_arc_id:
                    found_new = True
                    if scene_id not in arc.scene_ids:
                        arc.scene_ids = [*arc.scene_ids, scene_id]
                        changed = True
                    if arc.status == "planned":
                        arc.status = "active"
                        changed = True
        if not found_new:
            raise InvalidOperationError(f"所属弧线不存在：{new_arc_id}")
        return VolumeLibrary(volumes=volumes) if changed else None
