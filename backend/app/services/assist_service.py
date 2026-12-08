"""AI 辅助创世服务：无副作用起草世界、原创角色与副本/场景企划。"""

from __future__ import annotations

import logging
from types import SimpleNamespace

from app.core.context_builder import ContextBuilder, ContextIsolationError
from app.core.llm_gateway import LLMGateway
from app.core.state_manager import StateManager
from app.core.usage_tracker import OperationHandle, UsageTracker
from app.schemas.api import (
    AssistCharacterRequest,
    AssistCharacterResponse,
    AssistSceneRequest,
    AssistSceneResponse,
    AssistWorldRequest,
    AssistWorldResponse,
    CreateCharacterRequest,
    CreateSceneRequest,
)
from app.schemas.world import World
from app.services.errors import InvalidOperationError
from app.services.guards import (
    ensure_alive,
    load_character_or_404,
    validate_character_visible_fields,
)

logger = logging.getLogger(__name__)


class AssistService:
    """所有辅助生成均为只读无副作用调用，返回草稿供作者修改后再落盘。"""

    def __init__(
        self,
        *,
        state: StateManager,
        context: ContextBuilder,
        gateway: LLMGateway,
        usage: UsageTracker | None = None,
    ) -> None:
        self._state = state
        self._context = context
        self._gateway = gateway
        self._usage = usage

    # ------------------------------------------------------------------ 世界
    async def draft_world(
        self,
        request: AssistWorldRequest,
    ) -> AssistWorldResponse:
        handle: OperationHandle | None = None
        if self._usage is not None:
            handle = self._usage.start_operation("assist_world")
        try:
            prompt = self._context.render(
                "assist_world.j2",
                premise=request.premise,
                genre=request.genre,
                tone_hint=request.tone_hint,
                faction_count=request.faction_count,
            )
            world = await self._gateway.complete_structured(
                [{"role": "user", "content": prompt}],
                World,
                tier="strong",
                temperature=0.8,
                operation="assist_world",
            )
            return AssistWorldResponse(
                world=world,
                usage=(
                    self._usage.summary_for(handle)
                    if self._usage is not None and handle is not None
                    else None
                ),
            )
        finally:
            if self._usage is not None and handle is not None:
                await self._usage.finish_operation(handle)

    # ------------------------------------------------------------------ 角色
    async def draft_character(
        self,
        request: AssistCharacterRequest,
    ) -> AssistCharacterResponse:
        handle: OperationHandle | None = None
        if self._usage is not None:
            handle = self._usage.start_operation("assist_character")
        try:
            with self._state.consistent_read():
                world = self._state.load_world()
                existing_characters = self._state.list_characters()
                scenes = self._state.list_scenes()

            existing_ids = {char.id for char in existing_characters}
            public_rumors = [
                rumor.content
                for rumor in self._context.active_public_rumors(world)
            ]
            # 仅向角色起草模型暴露现存角色的公开投影，绝不传入任何秘密或内心。
            public_roster = [
                SimpleNamespace(
                    id=char.id,
                    name=char.immutable_core.name,
                    identity=char.evolving_profile.identity,
                    tier=char.progression.tier,
                    location=char.location,
                )
                for char in existing_characters
            ]
            prompt = self._context.render(
                "assist_character.j2",
                world_title=world.meta.title,
                tone=world.meta.tone,
                theme=world.meta.theme,
                world_rules=world.world_rules,
                factions=world.macro_state.factions,
                public_rumors=public_rumors,
                existing_characters=public_roster,
                concept=request.concept,
                role_hint=request.role_hint,
                include_relationships=request.include_relationships,
            )

            # 纵深防御：起草角色的 Prompt 绝不能混入既有场景秘密或他人内心。
            extra_secrets = [
                phrase
                for scene in scenes
                for phrase in self._context.scene_secret_phrases(scene)
            ]
            forbidden_thoughts = [
                thought
                for scene in scenes
                for thought in self._context.other_private_thoughts(scene)
            ]
            allowed_public = self._context.public_rumor_allowlist(
                scenes,
                public_rumors,
            )
            self._context.assert_text_safe(
                prompt,
                world,
                allowed_phrases=allowed_public,
                forbidden_private_thoughts=forbidden_thoughts,
                extra_secret_phrases=extra_secrets,
                location="AI 角色起草 Prompt",
            )

            messages: list[dict[str, str]] = [{"role": "user", "content": prompt}]
            draft: CreateCharacterRequest | None = None
            last_isolation_error: InvalidOperationError | None = None

            for attempt in range(2):
                candidate = await self._gateway.complete_structured(
                    messages,
                    CreateCharacterRequest,
                    tier="strong",
                    temperature=0.8,
                    operation="assist_character",
                )
                normalized = self._normalize_character_draft(
                    candidate,
                    existing_ids=existing_ids,
                    include_relationships=request.include_relationships,
                )
                temp_id = normalized.id or "char_draft_check"
                temp_char = normalized.to_character(temp_id)
                try:
                    validate_character_visible_fields(
                        self._context,
                        self._state,
                        world,
                        temp_char,
                    )
                    draft = normalized
                    break
                except InvalidOperationError as exc:
                    last_isolation_error = exc
                    if attempt == 1:
                        break
                    logger.warning("AI 角色草稿触发隔离安检，准备重试：%s", exc)
                    messages.append(
                        {
                            "role": "user",
                            "content": (
                                f"上一份角色草稿未通过信息隔离安检：{exc}。"
                                "请改写相关表述，确保不包含任何未公开的秘密词或他人内心。"
                            ),
                        }
                    )

            if draft is None:
                raise (
                    last_isolation_error
                    or InvalidOperationError("AI 角色草稿未通过信息隔离安检")
                )

            return AssistCharacterResponse(
                character=draft,
                usage=(
                    self._usage.summary_for(handle)
                    if self._usage is not None and handle is not None
                    else None
                ),
            )
        finally:
            if self._usage is not None and handle is not None:
                await self._usage.finish_operation(handle)

    # ------------------------------------------------------------------ 场景
    async def draft_scene(
        self,
        request: AssistSceneRequest,
    ) -> AssistSceneResponse:
        handle: OperationHandle | None = None
        if self._usage is not None:
            handle = self._usage.start_operation("assist_scene")
        try:
            with self._state.consistent_read():
                world = self._state.load_world()
                existing_scenes = self._state.list_scenes()
                selected = []
                for character_id in request.participant_ids:
                    character = load_character_or_404(self._state, character_id)
                    ensure_alive(character, label="企划参与者")
                    selected.append(character)

            selected_views = [
                SimpleNamespace(
                    id=char.id,
                    name=char.immutable_core.name,
                    identity=char.evolving_profile.identity,
                    tier=char.progression.tier,
                    goal=char.cognitive_card.current_goal,
                    obsession=char.immutable_core.core_obsession,
                )
                for char in selected
            ]
            prompt = self._context.render(
                "assist_scene.j2",
                world_title=world.meta.title,
                tone=world.meta.tone,
                theme=world.meta.theme,
                world_rules=world.world_rules,
                selected_characters=selected_views,
                participant_ids=list(request.participant_ids),
                mode=request.mode,
                concept=request.concept,
            )

            existing_secrets = [
                phrase
                for scene in existing_scenes
                for phrase in self._context.scene_secret_phrases(scene)
            ]
            forbidden_thoughts = [
                thought
                for scene in existing_scenes
                for thought in self._context.other_private_thoughts(scene)
            ]

            messages: list[dict[str, str]] = [{"role": "user", "content": prompt}]
            draft: CreateSceneRequest | None = None
            last_error: ContextIsolationError | None = None

            for attempt in range(2):
                candidate = await self._gateway.complete_structured(
                    messages,
                    CreateSceneRequest,
                    tier="strong",
                    temperature=0.8,
                    operation="assist_scene",
                )
                normalized = self._normalize_scene_draft(candidate, request)
                temp_scene = normalized.to_scene("scene_draft_check")
                try:
                    self._context.assert_scene_setup_safe(
                        world,
                        temp_scene,
                        forbidden_private_thoughts=forbidden_thoughts,
                        extra_secret_phrases=existing_secrets,
                    )
                    draft = normalized
                    break
                except ContextIsolationError as exc:
                    last_error = exc
                    if attempt == 1:
                        break
                    logger.warning("AI 场景草稿触发公开字段隔离安检，准备重试：%s", exc)
                    messages.append(
                        {
                            "role": "user",
                            "content": (
                                f"上一份场景草稿未通过公私分离安检：{exc}。"
                                "请修改 location / initial_conflict / override_rules / "
                                "local_state / ticking_clocks，"
                                "或改写 secret_keywords / hidden_opportunities[].name，"
                                "确保公开字段绝不提前泄露隐藏真相、秘密关键词或机缘名。"
                            ),
                        }
                    )

            if draft is None:
                raise InvalidOperationError(
                    f"AI 场景草稿未通过信息隔离安检：{last_error}"
                )

            return AssistSceneResponse(
                scene=draft,
                usage=(
                    self._usage.summary_for(handle)
                    if self._usage is not None and handle is not None
                    else None
                ),
            )
        finally:
            if self._usage is not None and handle is not None:
                await self._usage.finish_operation(handle)

    # ------------------------------------------------------------------ 内部
    @staticmethod
    def _normalize_character_draft(
        candidate: CreateCharacterRequest,
        *,
        existing_ids: set[str],
        include_relationships: bool,
    ) -> CreateCharacterRequest:
        draft_id = candidate.id
        if draft_id is not None and draft_id in existing_ids:
            draft_id = None
        if include_relationships:
            relationships = {
                target_id: rel
                for target_id, rel in candidate.relationships.items()
                if target_id in existing_ids and target_id != draft_id
            }
        else:
            relationships = {}
        return candidate.model_copy(
            update={
                "id": draft_id,
                "status": candidate.status.model_copy(update={"alive": True}),
                "relationships": relationships,
                # AI 角色草稿绝不允许自我授予秘密短语白名单。
                "revealed_phrases": [],
            }
        )

    @staticmethod
    def _normalize_scene_draft(
        candidate: CreateSceneRequest,
        request: AssistSceneRequest,
    ) -> CreateSceneRequest:
        updates: dict[str, object] = {
            "scene_id": None,
            "mode": request.mode,
            "participants": list(request.participant_ids),
        }
        if request.mode == "NORMAL":
            updates.update(
                {
                    "override_rules": None,
                    "hidden_truth": None,
                    "secret_keywords": [],
                    "ticking_clocks": [],
                    "hidden_opportunities": [],
                }
            )
        return candidate.model_copy(update=updates)
