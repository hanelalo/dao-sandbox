"""微观舞台：创建场景、单步推演（SSE 事件流）与天道干预。"""

from __future__ import annotations

import json
import logging
import uuid
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from app.core.context_builder import ContextBuilder, ContextIsolationError
from app.core.llm_gateway import LLMGateway
from app.core.state_manager import StateManager, StateWrites
from app.core.usage_tracker import OperationHandle, UsageTracker
from app.schemas.agent_io import (
    CharacterActionOutput,
    PickActorOutput,
    RefereeOutput,
)
from app.schemas.api import CreateSceneRequest, NextTurnPayload
from app.schemas.character import Character
from app.schemas.scene import Scene, SceneEvent
from app.schemas.world import World
from app.services.errors import InvalidOperationError, OperationConflictError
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
            validate_visible_to(scene, visible_to)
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

            event = SceneEvent(
                turn=self._next_turn(scene),
                type="DIVINE_INJECT",
                referee_result=event_text,
                visible_to=list(visible_to) if visible_to is not None else None,
                revealed_phrases=reveals,
            )
            updated_characters: dict[str, Character] = {}
            if reveals:
                recipients = (
                    list(scene.participants)
                    if visible_to is None
                    else list(visible_to)
                )
                for character_id in recipients:
                    character = load_character_or_404(
                        self._state,
                        character_id,
                    )
                    for phrase in reveals:
                        if phrase not in character.revealed_phrases:
                            character.revealed_phrases.append(phrase)
                    updated_characters[character.id] = character
            scene.events = [*scene.events, event]
            # 天道揭示与场景事件必须一起生效，避免只写入一半。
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

    # ------------------------------------------------------------------ 推演
    async def next_turn(
        self,
        scene_id: str,
        forced_actor_id: str | None = None,
    ) -> AsyncIterator[StageEvent]:
        """推进一轮，依次产出 actor_picked -> char_acted -> turn_done。"""
        async with self._locks.write_lock():
            scene = load_scene_or_404(self._state, scene_id)
            ensure_scene_active(scene)

            handle: OperationHandle | None = None
            if self._usage is not None:
                handle = self._usage.start_operation(
                    "next_turn",
                    scene_id=scene_id,
                )
            try:
                world = self._state.load_world()
                characters = self._load_participants(scene)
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

                action = await self._act(world, actor, scene, known_names)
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

                referee = await self._resolve(
                    world,
                    actor,
                    action,
                    scene,
                    characters,
                )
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

                event = SceneEvent(
                    turn=turn,
                    type="CHARACTER_TURN",
                    actor_id=actor.id,
                    actor_name=actor.immutable_core.name,
                    private_thought=action.thought,
                    action_intent=action.action_intent,
                    speech=action.speech,
                    referee_result=referee.referee_result,
                    visible_to=None,
                    state_diff=referee.state_diff,
                    triggered_opportunity_id=referee.triggered_opportunity_id,
                )
                if referee.triggered_opportunity_id is not None:
                    opportunity = updated_scene.opportunity(
                        referee.triggered_opportunity_id
                    )
                    if opportunity is not None:
                        # 本场广播的机缘名会进入所有在场角色的持久知识表，
                        # 供后续场景的隔离安检放行；trigger/reward 属于裁判规则。
                        for character in updated_characters.values():
                            if (
                                opportunity.name
                                not in character.revealed_phrases
                            ):
                                character.revealed_phrases.append(
                                    opportunity.name
                                )

                updated_scene.events = [*updated_scene.events, event]

                # 角色、世界与场景作为单个事务落盘；崩溃会回滚到本轮之前。
                self._state.commit(
                    StateWrites(
                        world=updated_world,
                        characters=list(updated_characters.values()),
                        scene=updated_scene,
                    )
                )

                payload = NextTurnPayload(
                    event=event,
                    scene=updated_scene,
                    characters=[
                        updated_characters[character_id]
                        for character_id in updated_scene.participants
                    ],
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

    # ------------------------------------------------------------------ 内部
    def _load_participants(self, scene: Scene) -> dict[str, Character]:
        return {
            character_id: load_character_or_404(self._state, character_id)
            for character_id in scene.participants
        }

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
            )

        alive = [
            character
            for character in characters.values()
            if character.status.alive
        ]
        if not alive:
            raise OperationConflictError("场景中没有存活角色，无法继续推演")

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
                ),
                *self._context.revealed_event_phrases(
                    scene,
                    broadcast_only=True,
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
        )

    async def _act(
        self,
        world: World,
        actor: Character,
        scene: Scene,
        known_names: Mapping[str, str],
    ) -> CharacterActionOutput:
        lore_entries = self._lore.select_for_character(world, actor, scene)
        messages = self._context.build_character_messages(
            world,
            actor,
            scene,
            known_names=known_names,
            lore_entries=lore_entries,
            all_scenes=self._state.list_scenes(),
        )
        plain_messages: list[dict[str, str]] = [
            {"role": message["role"], "content": message["content"]}
            for message in messages
        ]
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
                for character_id in scene.participants
            },
            visible_history=self._context.format_referee_history(scene),
            actor_name=actor.immutable_core.name,
            actor_id=actor.id,
            action_intent=action.action_intent,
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
        # 已经被本场广播触发的机缘，其名称/细节已经是公开线索；裁判可以
        # 在后续叙事中继续引用，但不能因此再次写入 triggered_opportunity_id。
        # 放行 trigger_condition / reward 是为了让降级轮叙事保持连续；
        # 规则文案可能略显“裁判腔”，这是接受的权衡。
        allowed: list[str] = [
            *self._context.revealed_event_phrases(
                scene,
                broadcast_only=True,
            ),
            *self._context.revealed_opportunity_phrases(
                scene,
                broadcast_only=True,
                include_details=True,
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

        # referee_result 会对全场广播；私密事件正文绝不能被裁判转述出来。
        private_event_texts = self._context.private_event_texts(scene)
        for private_text in private_event_texts:
            if private_text in referee.referee_result:
                raise ContextIsolationError(
                    "裁判 referee_result 即将泄露私密事件"
                )

        texts: list[tuple[str, str]] = [("referee_result", referee.referee_result)]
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

        for index, rumor in enumerate(referee.state_diff.new_public_rumors):
            self._context.assert_text_safe(
                rumor,
                world,
                scene,
                allowed_phrases=allowed,
                forbidden_private_thoughts=forbidden,
                location=f"裁判 new_public_rumors[{index}]",
            )
            for private_text in private_event_texts:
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
        allowed = [
            *reveals,
            *self._context.revealed_opportunity_phrases(
                scene,
                broadcast_only=True,
                include_details=True,
            ),
            *self._context.revealed_event_phrases(
                scene,
                broadcast_only=True,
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
            raise InvalidOperationError(
                "天道事件包含未声明的秘密或他人内心；如为合法揭示，"
                "请在 reveal_phrases 中显式声明（他人内心请改写为公开表述）"
            ) from exc

    @staticmethod
    def _next_turn(scene: Scene) -> int:
        if not scene.events:
            return 1
        return max(event.turn for event in scene.events) + 1
