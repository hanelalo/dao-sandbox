"""角色全生命周期路由：新建、X 光微调与物理删除。"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, status

from app.api.deps import ServicesDep
from app.core.state_manager import StateWrites
from app.schemas.api import (
    CharacterPatch,
    CreateCharacterRequest,
    DeleteCharacterResponse,
)
from app.schemas.character import Character
from app.services.errors import InvalidOperationError, OperationConflictError
from app.services.guards import (
    load_character_or_404,
    validate_character_visible_fields,
)

router = APIRouter(prefix="/api", tags=["characters"])


def _generate_character_id(existing_ids: set[str]) -> str:
    for _ in range(32):
        candidate = f"char_{uuid.uuid4().hex[:8]}"
        if candidate not in existing_ids:
            return candidate
    raise RuntimeError("无法生成唯一角色 ID")


@router.post(
    "/characters",
    response_model=Character,
    status_code=status.HTTP_201_CREATED,
)
async def create_character(
    request: CreateCharacterRequest,
    services: ServicesDep,
) -> Character:
    async with services.locks.write_lock():
        existing_characters = services.state.list_characters()
        existing_ids = {char.id for char in existing_characters}

        if request.id is not None:
            if request.id in existing_ids:
                raise OperationConflictError(f"角色 ID 已存在：{request.id}")
            character_id = request.id
        else:
            character_id = _generate_character_id(existing_ids)

        unknown_targets = sorted(
            target_id
            for target_id in request.relationships
            if target_id not in existing_ids
        )
        if unknown_targets:
            raise InvalidOperationError(
                f"relationships 引用了不存在的角色：{unknown_targets}"
            )

        character = request.to_character(character_id)
        world = services.state.load_world()
        validate_character_visible_fields(
            services.context,
            services.state,
            world,
            character,
        )
        services.history.ensure_repo()
        try:
            services.state.create_character(character)
        except FileExistsError as exc:
            raise OperationConflictError(
                f"角色 ID 已存在：{character_id}"
            ) from exc
        services.history.commit(
            "create_character",
            summary=character.immutable_core.name,
            day=world.clock.current_day,
        )
        return character


@router.patch("/characters/{character_id}", response_model=Character)
async def patch_character(
    character_id: str,
    patch: CharacterPatch,
    services: ServicesDep,
) -> Character:
    async with services.locks.write_lock():
        current = load_character_or_404(services.state, character_id)
        updated = patch.apply(current)
        validate_character_visible_fields(
            services.context,
            services.state,
            services.state.load_world(),
            updated,
        )
        allow_immutable_change = (
            patch.immutable_core is not None
            and patch.immutable_core != current.immutable_core
        )
        services.state.save_character(
            updated,
            allow_immutable_core_change=allow_immutable_change,
        )
        return updated


@router.delete(
    "/characters/{character_id}",
    response_model=DeleteCharacterResponse,
)
async def delete_character(
    character_id: str,
    services: ServicesDep,
) -> DeleteCharacterResponse:
    """物理删除角色并事务性清理其他角色指向该角色的关系（ADR-V16-01）。"""
    async with services.locks.write_lock():
        target = load_character_or_404(services.state, character_id)
        scenes = services.state.list_scenes()
        active_with_target = [
            scene.scene_id
            for scene in scenes
            if scene.status == "ACTIVE" and character_id in scene.participants
        ]
        if active_with_target:
            raise OperationConflictError(
                f"角色 {target.immutable_core.name} 正在进行中的场景 "
                f"{active_with_target[0]} 中，请先喊卡结算后再删除"
            )

        world = services.state.load_world()
        all_characters = services.state.list_characters()
        modified_others: list[Character] = []
        remaining: list[Character] = []
        for other in all_characters:
            if other.id == character_id:
                continue
            if character_id in other.relationships:
                cleaned = other.model_copy(deep=True)
                cleaned.relationships.pop(character_id, None)
                modified_others.append(cleaned)
                remaining.append(cleaned)
            else:
                remaining.append(other)

        services.history.ensure_repo()
        services.state.commit(
            StateWrites(
                characters=modified_others,
                delete_character_ids=[character_id],
            )
        )
        services.history.commit(
            "delete_character",
            summary=target.immutable_core.name,
            day=world.clock.current_day,
        )
        return DeleteCharacterResponse(
            deleted=True,
            character_id=character_id,
            updated_characters=remaining,
        )
