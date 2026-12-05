"""Lorebook 路由。"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import ServicesDep
from app.schemas.lore import (
    Lorebook,
    LoreEntry,
    LoreEntryDraft,
    LorePreviewRequest,
    LorePreviewResult,
)
from app.services.errors import InvalidOperationError
from app.services.guards import load_character_or_404, load_scene_or_404

router = APIRouter(prefix="/api/lorebook", tags=["lorebook"])


@router.get("", response_model=Lorebook)
async def get_lorebook(services: ServicesDep) -> Lorebook:
    return services.state.load_lorebook()


@router.put("", response_model=Lorebook)
async def replace_lorebook(
    lorebook: Lorebook,
    services: ServicesDep,
) -> Lorebook:
    async with services.locks.write_lock():
        return services.lore.replace_book(lorebook)


@router.post("/entries", response_model=LoreEntry)
async def create_entry(
    draft: LoreEntryDraft,
    services: ServicesDep,
) -> LoreEntry:
    async with services.locks.write_lock():
        return services.lore.create_entry(draft)


@router.put("/entries/{entry_id}", response_model=LoreEntry)
async def update_entry(
    entry_id: str,
    draft: LoreEntryDraft,
    services: ServicesDep,
) -> LoreEntry:
    async with services.locks.write_lock():
        return services.lore.update_entry(entry_id, draft)


@router.delete("/entries/{entry_id}")
async def delete_entry(
    entry_id: str,
    services: ServicesDep,
) -> dict[str, bool]:
    async with services.locks.write_lock():
        services.lore.delete_entry(entry_id)
    return {"deleted": True}


@router.post("/preview", response_model=LorePreviewResult)
async def preview(
    request: LorePreviewRequest,
    services: ServicesDep,
) -> LorePreviewResult:
    world = services.state.load_world()
    allow_referee_only = request.allow_referee_only
    if request.character_id is not None:
        character = load_character_or_404(
            services.state,
            request.character_id,
        )
        if request.scene_id is not None:
            scene = load_scene_or_404(services.state, request.scene_id)
            if character.id not in scene.participants:
                raise InvalidOperationError(
                    f"角色 {character.id} 不在场景 {scene.scene_id} 的参与者中"
                )
            corpus = services.lore.corpus_for_character(
                world,
                character,
                scene,
            )
            allow_referee_only = False
        else:
            corpus = services.lore.corpus_for_daily(world, character)
            allow_referee_only = False
    elif request.scene_id is not None:
        scene = load_scene_or_404(services.state, request.scene_id)
        characters = {
            character_id: load_character_or_404(
                services.state,
                character_id,
            )
            for character_id in scene.participants
        }
        corpus = services.lore.corpus_for_referee(world, scene, characters)
        allow_referee_only = True
    elif request.corpus is not None:
        corpus = request.corpus
    else:
        raise InvalidOperationError(
            "preview 需要 corpus / scene_id / character_id 之一"
        )
    return services.lore.preview(
        corpus,
        allow_referee_only=allow_referee_only,
    )
