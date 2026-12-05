"""角色 X 光面板路由：天道手动微调与蜕变审批。"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import ServicesDep
from app.schemas.api import CharacterPatch
from app.schemas.character import Character
from app.services.guards import (
    load_character_or_404,
    validate_character_visible_fields,
)

router = APIRouter(prefix="/api", tags=["characters"])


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
