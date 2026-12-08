"""微观舞台：创建场景、单步推演（SSE 流式增量）、天道干预、撤回/重骰与动态改局。"""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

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
    ScenePatch,
    UndoTurnPayload,
)
from app.schemas.character import Character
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
from app.services.lore_service import LoreService
from app.services.scene_locks import SceneLocks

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
    ) -> None:
        self._state = state
        self._context = context
        self._gateway = gateway
        self._locks = locks
        self._usage = usage
        self._history = history
        self._lore = lore or LoreService(state=state, context=context)

    # ------------------------------------------------------------------ 创建
    def create_scene(self, request: CreateSceneRequest) -> Scene:
        if len(request.participants) != len(set(request.participants)):
            raise OperationConflictError("participants 中存在重复角色")
        if len(request.participants) > MAX_ACTIVE_PARTICIPANTS:
            raise InvalidOperationError(
                f"单场最多支持 {MAX_ACTIVE_PARTICIPANTS} 名参与者"
            )

        for character_id in request.participants:
            character = load_character_or_404(self._state, character_id)
            ensure_alive(character, label="场景参与者")

        existing_scenes = self._state.list_scenes()
        active_scenes = [
            existing
            for existing in existing_scenes
            if existing.status == "ACTIVE"
        ]
        if active_scenes:
            raise OperationConflictError(
                f"已有进行中的场景 {active_scenes[0].scene_id}，"
                "请先喊卡结算后再开启新场景"
            )

        scene_id = request.scene_id or f"scene_{uuid.uuid4().hex[:8]}"
        scene = request.to_scene(scene_id)
        world = self._state.load_world()
        validate_scene_setup(self._context, self._state, world, scene)
        # 新场景的隐藏真相 / 机缘可能让之前合法的公开词条变成泄露源；
        # 落盘前用“现有场景 + 新场景”重新跑一遍词条安检。
        lorebook = self._state.load_lorebook()
        self._lore.validate_entries(
            world,
            [*existing_scenes, scene],
            lorebook.entries,
            [rumor.content for rumor in world.macro_state.public_rumors],
        )
        # 首次操作前确保数据仓库已存在，避免新建场景被算进 initial 基线。
        if self._history is not None:
            self._history.ensure_repo()
        try:
            self._state.create_scene(scene)
        except FileExistsError as exc:
            raise OperationConflictError(f"场景已存在：{scene_id}") from exc
        if self._history is not None:
            self._history.commit(
                "create_scene",
                summary=scene.location,
                scene_id=scene.scene_id,
                day=world.clock.current_day,
            )
        return scene

    # ------------------------------------------------------------------ 动态改局
    async def patch_scene(self, scene_id: str, patch: ScenePatch) -> Scene:
        """在 ACTIVE 场景进行中动态改局（进退场、布景、倒计时、机缘）。"""
        async with self._locks.write_lock():
            scene = load_scene_or_404(self._state, scene_id)
            ensure_scene_active(scene)
            world = self._state.load_world()
            updated = scene.model_copy(deep=True)

            prev_active = list(updated.active_participants())
            next_participants = list(updated.participants)
            next_exited = list(updated.exited_participants)

            for character_id in patch.add_participants:
                character = load_character_or_404(self._state, character_id)
                ensure_alive(character, label="进场角色")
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

            try:
                updated = Scene.model_validate(
                    updated.model_dump(mode="python")
                )
            except ValidationError as exc:
                raise InvalidOperationError(f"场景校验失败：{exc}") from exc

            validate_scene_setup(
                self._context,
                self._state,
                world,
                updated,
                exclude_scene_id=scene.scene_id,
            )
            other_scenes = [
                item
                for item in self._state.list_scenes()
                if item.scene_id != scene.scene_id
            ]
            lorebook = self._state.load_lorebook()
            self._lore.validate_entries(
                world,
                [*other_scenes, updated],
                lorebook.entries,
                [rumor.content for rumor in world.macro_state.public_rumors],
            )

            if self._history is not None:
                self._history.ensure_repo()
            self._state.commit(StateWrites(scene=updated))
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
    ) -> SceneEvent:
        async with self._locks.write_lock():
            scene = load_scene_or_404(self._state, scene_id)
            ensure_scene_active(scene)
            if self._history is not None:
                self._history.ensure_repo()
            validate_visible_to(scene, visible_to, active_only=True)
            world = self._state.load_world()
            reveals = self._normalize_reveals(reveal_phrases, event_text)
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

            event = SceneEvent(
                turn=turn,
                type="DIVINE_INJECT",
                referee_result=event_text,
                visible_to=event_visible_to,
                revealed_phrases=reveals,
            )
            updated_characters: dict[str, Character] = {}
            before_characters: list[Character] = []
            if reveals:
                recipients = (
                    list(active) if visible_to is None else list(visible_to)
                )
                for character_id in recipients:
                    character = load_character_or_404(
                        self._state,
                        character_id,
                    )
                    before_copy = character.model_copy(deep=True)
                    changed = False
                    for phrase in reveals:
                        if phrase not in character.revealed_phrases:
                            character.revealed_phrases.append(phrase)
                            changed = True
                    if changed:
                        before_characters.append(before_copy)
                        updated_characters[character.id] = character

            snapshot = TurnSnapshot(
                turn=turn,
                event_type="DIVINE_INJECT",
                previous_characters=before_characters,
                previous_local_state=copy.deepcopy(scene.local_state),
                previous_ticking_clocks=[
                    clock.model_copy(deep=True)
                    for clock in scene.ticking_clocks
                ],
                added_rumor_ids=[],
                extra_event_count=0,
            )
            scene.turn_snapshots = [*scene.turn_snapshots, snapshot][
                -MAX_TURN_SNAPSHOTS:
            ]
            scene.events = [*scene.events, event]
            # 天道揭示、轮前快照与场景事件必须一起生效，避免只写入一半。
            self._state.commit(
                StateWrites(
                    characters=list(updated_characters.values()),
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
        async with self._locks.write_lock():
            scene = load_scene_or_404(self._state, scene_id)
            ensure_scene_active(scene)
            snapshot, pop_count = self._resolve_latest_snapshot(scene)

            world = self._state.load_world()
            removed_events = scene.events[-pop_count:]
            main_event = removed_events[0]
            extra_events = removed_events[1:]

            updated_scene, updated_world, restored_map = (
                self._restore_from_snapshot(scene, world, snapshot, pop_count)
            )

            if self._history is not None:
                self._history.ensure_repo()
            self._state.commit(
                StateWrites(
                    world=(
                        updated_world if snapshot.added_rumor_ids else None
                    ),
                    characters=list(restored_map.values()),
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
    ) -> AsyncIterator[StageEvent]:
        """推进一轮，依次产出 actor_picked -> char_delta* -> char_acted
        -> referee_delta* -> turn_done。
        """
        async with self._locks.write_lock():
            scene = load_scene_or_404(self._state, scene_id)
            ensure_scene_active(scene)
            world = self._state.load_world()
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
            ):
                yield stage_event

    # ------------------------------------------------------------------ 重骰
    async def regenerate_turn(
        self,
        scene_id: str,
        *,
        forced_actor_id: str | None = None,
        director_note: str | None = None,
    ) -> AsyncIterator[StageEvent]:
        """重骰最后一轮角色演出（ADR-V16-07：内存还原推演，全通过再原子覆写）。"""
        async with self._locks.write_lock():
            scene = load_scene_or_404(self._state, scene_id)
            ensure_scene_active(scene)
            snapshot, pop_count = self._resolve_latest_snapshot(scene)
            main_event = scene.events[-pop_count]
            if main_event.type != "CHARACTER_TURN":
                raise InvalidOperationError(
                    "仅支持重骰最后一轮角色演出（CHARACTER_TURN）；"
                    "天道注入事件请使用撤回功能"
                )

            world = self._state.load_world()
            base_scene, base_world, restored_map = (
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
            ):
                yield stage_event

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
            known_names = {
                character.id: character.immutable_core.name
                for character in self._state.list_characters()
            }
            turn = self._next_turn(scene)

            actor = await self._pick_actor(
                world,
                scene,
                characters,
                forced_actor_id,
            )
            yield StageEvent(
                "actor_picked",
                {
                    "scene_id": scene.scene_id,
                    "turn": turn,
                    "actor_id": actor.id,
                    "actor_name": actor.immutable_core.name,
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
                    "actor_name": actor.immutable_core.name,
                    "thought": action.thought,
                    "action_intent": action.action_intent,
                    "speech": action.speech,
                },
            )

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
                )

            assert referee is not None
            # 真实模型偶尔会反复“触发”同一机缘。重复触发不改变已发生的
            # 事实，将其降级为普通叙事，避免一轮可玩的戏因模型措辞而
            # 整轮失败；未知 ID 仍由 validate_triggered_opportunity 拒绝。
            referee = self._normalize_repeat_opportunity(scene, referee)
            validate_triggered_opportunity(
                scene, referee.triggered_opportunity_id
            )
            self._validate_referee_output(scene, world, action, referee)
            (
                updated_world,
                updated_characters,
                updated_scene,
            ) = apply_referee_state_diff(
                world,
                characters,
                scene,
                referee.state_diff,
            )

            before_rumor_ids = {
                rumor.id for rumor in world.macro_state.public_rumors
            }
            added_rumor_ids = [
                rumor.id
                for rumor in updated_world.macro_state.public_rumors
                if rumor.id not in before_rumor_ids
            ]

            active_ids = updated_scene.active_participants()
            event_visible_to: list[str] | None = (
                list(active_ids) if updated_scene.exited_participants else None
            )
            event = SceneEvent(
                turn=turn,
                type="CHARACTER_TURN",
                actor_id=actor.id,
                actor_name=actor.immutable_core.name,
                private_thought=action.thought,
                action_intent=action.action_intent,
                speech=action.speech,
                referee_result=referee.referee_result,
                visible_to=event_visible_to,
                state_diff=referee.state_diff,
                triggered_opportunity_id=referee.triggered_opportunity_id,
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
                        if opportunity.name not in character.revealed_phrases:
                            character.revealed_phrases.append(opportunity.name)

            # V1.6 副本倒计时逐轮流逝与归零自动触发危机钩子。
            referee_clock_ids = set(referee.state_diff.ticking_clocks.keys())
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
                if clock.remaining_hours == 0 and not clock.expired_triggered:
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
                                visible_to=event_visible_to,
                            )
                        )
                        next_extra_turn += 1

            modified_before = [
                characters[character_id].model_copy(deep=True)
                for character_id in scene.participants
                if updated_characters[character_id] != characters[character_id]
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

            if git_commit_op is not None and self._history is not None:
                self._history.ensure_repo()

            # 角色、世界与场景作为单个事务落盘；崩溃会回滚到本轮之前。
            self._state.commit(
                StateWrites(
                    world=updated_world,
                    characters=list(updated_characters.values()),
                    scene=updated_scene,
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
    ) -> tuple[Scene, World, dict[str, Character]]:
        updated_scene = scene.model_copy(deep=True)
        updated_scene.events = updated_scene.events[:-pop_count]
        updated_scene.turn_snapshots = updated_scene.turn_snapshots[:-1]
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
        return updated_scene, updated_world, restored_map

    def _validate_director_note(
        self,
        world: World,
        scene: Scene,
        director_note: str,
    ) -> None:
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
        except ContextIsolationError as exc:
            raise InvalidOperationError(
                "导演微调指令包含未公开的秘密或他人内心，请改写为角色可见的叙事引导"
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

        alive = [
            characters[character_id]
            for character_id in scene.active_participants()
            if characters[character_id].status.alive
        ]
        if not alive:
            raise OperationConflictError("当前舞台没有在场的存活角色，无法继续推演")

        prompt = self._context.render(
            "pick_actor.j2",
            participants=self._context.pick_actor_participants(alive),
            visible_history=self._context.format_pick_history(scene),
            forced_actor_id=None,
        )
        self._context.assert_agent_output_safe(
            prompt,
            world,
            scene,
            allowed_phrases=[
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
            ],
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
        messages = self._context.build_character_messages(
            world,
            actor,
            scene,
            known_names=known_names,
            lore_entries=lore_entries,
            all_scenes=self._state.list_scenes(),
            director_note=director_note,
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
        on_delta: DeltaCallback | None = None,
    ) -> RefereeOutput:
        lore_entries = self._lore.select_for_referee(world, scene, characters)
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
            visible_history=self._context.format_referee_history(scene),
            actor_name=actor.immutable_core.name,
            actor_id=actor.id,
            action_intent=action.action_intent,
        )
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
        ]
        known = self._context.character_known_phrases(actor)
        forbidden = self._context.other_private_thoughts(
            scene,
            exclude_character_id=actor.id,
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

    def _validate_referee_output(
        self,
        scene: Scene,
        world: World,
        action: CharacterActionOutput,
        referee: RefereeOutput,
    ) -> None:
        # 已经被当前在场广播触发的机缘，其名称/细节已经是公开线索；裁判可以
        # 在后续叙事中继续引用，但不能因此再次写入 triggered_opportunity_id。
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

        for label, text in texts:
            self._context.assert_text_safe(
                text,
                world,
                scene,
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

    def _validate_inject_event(
        self,
        scene: Scene,
        world: World,
        event_text: str,
        reveals: Sequence[str],
        forbidden_private_thoughts: Sequence[str],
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
