"""角色全生命周期路由：新建、X 光微调与物理删除。"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, File, Query, UploadFile, status
from fastapi.responses import Response

from app.api.deps import ServicesDep
from app.core.avatar_utils import AVATAR_MAX_BYTES, detect_avatar_format
from app.core.context_builder import ContextIsolationError
from app.core.state_manager import StateError, StateWrites
from app.schemas.api import (
    CharacterPatch,
    CreateCharacterRequest,
    DeleteCharacterResponse,
)
from app.schemas.character import Character, CharacterTier
from app.schemas.entities import CharacterPageResponse, Faction, Item
from app.schemas.events import (
    MAX_PINNED_MEMORIES,
    CharacterMemoriesResponse,
    CharacterMemoryView,
    CommitmentsPutRequest,
    MemoryRef,
    MemoryRefPatch,
    WorldEvent,
)
from app.schemas.knowledge import CharacterKnowledgeResponse, Fact
from app.services.errors import (
    InvalidOperationError,
    OperationConflictError,
    ResourceNotFoundError,
)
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


def _sync_character_entity_displays(
    services: ServicesDep,
    character: Character,
) -> Character:
    updates: dict[str, object] = {}
    if character.location_id is not None:
        try:
            loc = services.repo.get_location(character.location_id)
            if char_loc := loc.name:
                updates["location"] = char_loc
        except FileNotFoundError as exc:
            raise InvalidOperationError(
                f"location_id 不存在：{character.location_id}"
            ) from exc
    if character.progression.realm_id is not None:
        ps = services.repo.get_power_system()
        if ps is not None:
            realm = ps.realm_by_id(character.progression.realm_id)
            if realm is None:
                raise InvalidOperationError(
                    f"realm_id 不存在：{character.progression.realm_id}"
                )
            label = ps.format_realm_label(
                realm.id, character.progression.stage_index
            )
            updates["progression"] = character.progression.model_copy(
                update={"tier": label}
            )
    return character.model_copy(update=updates) if updates else character


@router.get("/characters", response_model=CharacterPageResponse)
async def list_characters_paginated(
    services: ServicesDep,
    tier: CharacterTier | None = None,
    location_id: str | None = None,
    faction_id: str | None = None,
    q: str | None = None,
    cursor: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
) -> CharacterPageResponse:
    """分页查询角色列表（支持按分级、地点、势力、关键词过滤）。"""
    return services.repo.paginate_characters(
        tier=tier,
        location_id=location_id,
        faction_id=faction_id,
        q=q,
        cursor=cursor,
        limit=limit,
    )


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
        existing_characters = services.repo.list_characters()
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

        character = _sync_character_entity_displays(
            services, request.to_character(character_id)
        )
        world = services.repo.get_world()
        validate_character_visible_fields(
            services.context,
            services.state,
            world,
            character,
            repo=services.repo,
            knowledge=services.knowledge,
        )
        services.history.ensure_repo()
        try:
            services.state.commit(StateWrites(characters=[character]))
        except FileExistsError as exc:
            raise OperationConflictError(
                f"角色 ID 已存在：{character_id}"
            ) from exc
        except StateError as exc:
            raise InvalidOperationError(str(exc)) from exc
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
    open_scene = services.repo.open_scene_for_character(character_id)
    scene_ids = [open_scene.scene_id] if open_scene is not None else []
    async with services.locks.scene_locks(scene_ids), services.locks.world_lock():
        return _patch_character_locked(character_id, patch, services)


def _patch_character_locked(
    character_id: str,
    patch: CharacterPatch,
    services: ServicesDep,
) -> Character:
    current = load_character_or_404(services.state, character_id)
    updated = _sync_character_entity_displays(services, patch.apply(current))
    world = services.repo.get_world()
    validate_character_visible_fields(
        services.context,
        services.state,
        world,
        updated,
        repo=services.repo,
        knowledge=services.knowledge,
    )
    allow_immutable_change = (
        patch.immutable_core is not None
        and patch.immutable_core != current.immutable_core
    )
    new_events: list[WorldEvent] = []
    tags: list[str] = [updated.id, *updated.faction_ids]
    if updated.location_id is not None:
        tags.append(updated.location_id)
    prog_changed = (
        updated.progression.realm_id != current.progression.realm_id
        or updated.progression.tier != current.progression.tier
        or updated.progression.stage_index != current.progression.stage_index
    )
    if prog_changed:
        is_cross_realm = (
            updated.progression.realm_id != current.progression.realm_id
            or updated.progression.tier != current.progression.tier
        )
        imp = 5 if is_cross_realm else 4
        summary_text = (
            f"{updated.immutable_core.name}突破至"
            f"「{updated.progression.tier}」"
        )
        evt = WorldEvent(
            id=services.memory.new_event_id("evt_brk"),
            day=world.clock.current_day,
            kind="breakthrough",
            summary=summary_text,
            location_id=updated.location_id,
            participant_ids=[updated.id],
            entity_tags=tags,
            importance=imp,
            visible_to=None,
        )
        new_events.append(evt)
        pinned_count = sum(1 for m in updated.memories if m.pinned)
        updated.memories.append(
            MemoryRef(
                event_id=evt.id,
                note=summary_text,
                importance=imp,
                pinned=(imp >= 5 and pinned_count < MAX_PINNED_MEMORIES),
            )
        )
    if current.status.alive and not updated.status.alive:
        new_events.append(
            WorldEvent(
                id=services.memory.new_event_id("evt_die"),
                day=world.clock.current_day,
                kind="death",
                summary=f"{updated.immutable_core.name}身死道消",
                location_id=updated.location_id,
                participant_ids=[updated.id],
                entity_tags=tags,
                importance=5,
                visible_to=None,
            )
        )
    event_chunks = services.memory.prepare_append_events(new_events)
    try:
        services.state.commit(
            StateWrites(
                characters=[updated],
                event_chunks=event_chunks,
                allow_immutable_core_change=allow_immutable_change,
            )
        )
    except StateError as exc:
        raise InvalidOperationError(str(exc)) from exc
    return updated


@router.delete(
    "/characters/{character_id}",
    response_model=DeleteCharacterResponse,
)
async def delete_character(
    character_id: str,
    services: ServicesDep,
) -> DeleteCharacterResponse:
    """物理删除角色并事务性清理关系、势力成员与物品归属（ADR-V16-01）。"""
    async with services.locks.write_lock():
        target = load_character_or_404(services.state, character_id)
        scenes = services.repo.list_scenes()
        active_with_target = [
            scene.scene_id
            for scene in scenes
            if scene.status in {"ACTIVE", "SUSPENDED"}
            and character_id in scene.participants
        ]
        if active_with_target:
            raise OperationConflictError(
                f"角色 {target.immutable_core.name} 在未结算场景 "
                f"{active_with_target[0]} 中，请先喊卡结算后再删除"
            )

        world = services.repo.get_world()
        all_characters = services.repo.list_characters()
        modified_others: list[Character] = []
        remaining: list[Character] = []
        for other in all_characters:
            if other.id == character_id:
                continue
            needs_clean = (
                character_id in other.relationships
                or character_id in other.acquaintances
            )
            if needs_clean:
                cleaned = other.model_copy(deep=True)
                cleaned.relationships.pop(character_id, None)
                cleaned.acquaintances.pop(character_id, None)
                modified_others.append(cleaned)
                remaining.append(cleaned)
            else:
                remaining.append(other)

        modified_factions: list[Faction] = []
        for fac in services.repo.factions_of_character(character_id):
            modified_factions.append(
                fac.model_copy(
                    update={
                        "members": [
                            m
                            for m in fac.members
                            if m.character_id != character_id
                        ]
                    }
                )
            )

        modified_items: list[Item] = []
        for item in services.repo.items_held_by(character_id):
            modified_items.append(
                item.model_copy(
                    update={
                        "holder_character_id": None,
                        "location_id": target.location_id,
                    }
                )
            )

        modified_facts: list[Fact] = []
        deleted_fact_ids: list[str] = []
        for fact in services.repo.list_facts():
            if (
                character_id not in fact.subject_ids
                and character_id not in fact.known_by
                and fact.identity_target_character_id != character_id
            ):
                continue
            next_subjects = [
                sid for sid in fact.subject_ids if sid != character_id
            ]
            if not next_subjects:
                deleted_fact_ids.append(fact.id)
                continue
            modified_facts.append(
                fact.model_copy(
                    update={
                        "subject_ids": next_subjects,
                        "known_by": [
                            cid for cid in fact.known_by if cid != character_id
                        ],
                        "identity_target_character_id": (
                            None
                            if fact.identity_target_character_id == character_id
                            else fact.identity_target_character_id
                        ),
                    }
                )
            )

        delete_summary_ids = [
            node.id for node in services.repo.list_summaries(character_id)
        ]
        services.history.ensure_repo()
        avatar_relatives = services.state.list_character_avatar_relatives(
            character_id
        )
        try:
            services.state.commit(
                StateWrites(
                    characters=modified_others,
                    delete_character_ids=[character_id],
                    factions=modified_factions,
                    items=modified_items,
                    facts=modified_facts,
                    delete_fact_ids=deleted_fact_ids,
                    delete_summary_ids=delete_summary_ids,
                    delete_relative_paths=avatar_relatives,
                )
            )
        except StateError as exc:
            raise InvalidOperationError(str(exc)) from exc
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


@router.post("/characters/{character_id}/avatar", response_model=Character)
async def upload_character_avatar(
    character_id: str,
    services: ServicesDep,
    file: Annotated[UploadFile, File(...)],
) -> Character:
    """上传角色本地头像（PNG/JPEG/WebP 魔数校验，<= 512 KB，禁止 SVG）。"""
    payload = await file.read(AVATAR_MAX_BYTES + 1)
    if len(payload) > AVATAR_MAX_BYTES:
        raise InvalidOperationError("头像文件不能超过 512 KB")
    try:
        detect_avatar_format(payload)
    except ValueError as exc:
        raise InvalidOperationError(str(exc)) from exc

    async with services.locks.write_lock():
        character = load_character_or_404(services.state, character_id)
        world = services.state.load_world()
        updated = services.state.save_character_avatar(character, payload)
        services.history.ensure_repo()
        services.history.commit(
            "update_avatar",
            summary=updated.immutable_core.name,
            day=world.clock.current_day,
        )
        return updated


@router.get("/characters/{character_id}/avatar")
async def get_character_avatar(
    character_id: str,
    services: ServicesDep,
) -> Response:
    """读取角色本地头像图片流。"""
    load_character_or_404(services.state, character_id)
    loaded = services.state.load_character_avatar(character_id)
    if loaded is None:
        raise ResourceNotFoundError(f"角色 {character_id} 尚未设置本地头像")
    payload, media_type = loaded
    return Response(
        content=payload,
        media_type=media_type,
        headers={"Cache-Control": "no-cache"},
    )


@router.delete("/characters/{character_id}/avatar", response_model=Character)
async def delete_character_avatar(
    character_id: str,
    services: ServicesDep,
) -> Character:
    """清除角色本地头像文件并置空 visual.avatar_file。"""
    async with services.locks.write_lock():
        character = load_character_or_404(services.state, character_id)
        world = services.state.load_world()
        updated = services.state.delete_character_avatar(character)
        services.history.ensure_repo()
        services.history.commit(
            "update_avatar",
            summary=updated.immutable_core.name,
            day=world.clock.current_day,
        )
        return updated


@router.get(
    "/characters/{character_id}/knowledge",
    response_model=CharacterKnowledgeResponse,
)
async def get_character_knowledge(
    character_id: str,
    services: ServicesDep,
) -> CharacterKnowledgeResponse:
    """查看角色视角的已知事实与相识身份面具。"""
    try:
        return services.knowledge.build_character_knowledge(character_id)
    except FileNotFoundError as exc:
        raise ResourceNotFoundError(f"角色不存在：{character_id}") from exc


def _build_memories_response(
    services: ServicesDep,
    character: Character,
) -> CharacterMemoriesResponse:
    summaries = services.repo.list_summaries(character.id)
    covered_by: dict[str, str] = {}
    for node in summaries:
        for eid in node.covered_event_ids:
            covered_by[eid] = node.id
    views: list[CharacterMemoryView] = []
    for ref in reversed(character.memories):
        try:
            evt = services.repo.get_event(ref.event_id)
        except FileNotFoundError:
            evt = None
        views.append(
            CharacterMemoryView(
                event_id=ref.event_id,
                note=ref.note,
                importance=ref.importance,
                pinned=ref.pinned,
                day=evt.day if evt is not None else None,
                kind=evt.kind if evt is not None else None,
                summary=evt.summary if evt is not None else None,
                covered_by_summary_id=covered_by.get(ref.event_id),
            )
        )
    pinned_count = sum(1 for item in character.memories if item.pinned)
    return CharacterMemoriesResponse(
        character_id=character.id,
        core_commitments=list(character.core_commitments),
        memories=views,
        summaries=summaries,
        pinned_count=pinned_count,
    )


@router.get(
    "/characters/{character_id}/memories",
    response_model=CharacterMemoriesResponse,
)
async def get_character_memories(
    character_id: str,
    services: ServicesDep,
) -> CharacterMemoriesResponse:
    """查看角色记忆指针列表、钉住数量、阶段摘要与核心承诺。"""
    character = load_character_or_404(services.state, character_id)
    return _build_memories_response(services, character)


@router.patch(
    "/characters/{character_id}/memories/{event_id}",
    response_model=CharacterMemoriesResponse,
)
async def patch_character_memory(
    character_id: str,
    event_id: str,
    patch: MemoryRefPatch,
    services: ServicesDep,
) -> CharacterMemoriesResponse:
    """手动修改记忆主观解读、重要度或钉住状态（单角色钉住上限 12 条）。"""
    async with services.locks.write_lock():
        character = load_character_or_404(services.state, character_id)
        updated = character.model_copy(deep=True)
        target_index = next(
            (
                idx
                for idx, mem in enumerate(updated.memories)
                if mem.event_id == event_id
            ),
            None,
        )
        if target_index is None:
            raise ResourceNotFoundError(
                f"角色 {character_id} 不存在记忆指针：{event_id}"
            )
        target = updated.memories[target_index]
        next_note = patch.note if patch.note is not None else target.note
        next_imp = (
            patch.importance
            if patch.importance is not None
            else target.importance
        )
        next_pinned = patch.pinned if patch.pinned is not None else target.pinned
        if next_pinned and not target.pinned:
            current_pinned = sum(1 for item in updated.memories if item.pinned)
            if current_pinned >= MAX_PINNED_MEMORIES:
                raise InvalidOperationError(
                    f"单个角色最多钉住 {MAX_PINNED_MEMORIES} 条记忆，"
                    "请先取消部分钉住项"
                )
        updated.memories[target_index] = MemoryRef(
            event_id=target.event_id,
            note=next_note,
            importance=next_imp,
            pinned=next_pinned,
        )
        world = services.repo.get_world()
        validate_character_visible_fields(
            services.context,
            services.state,
            world,
            updated,
            repo=services.repo,
            knowledge=services.knowledge,
        )
        services.state.commit(StateWrites(characters=[updated]))
        return _build_memories_response(services, updated)


@router.put("/characters/{character_id}/commitments", response_model=Character)
async def put_character_commitments(
    character_id: str,
    request: CommitmentsPutRequest,
    services: ServicesDep,
) -> Character:
    """更新角色核心承诺（最多 5 条，永远进入上下文）。"""
    async with services.locks.write_lock():
        character = load_character_or_404(services.state, character_id)
        updated = character.model_copy(
            update={"core_commitments": list(request.core_commitments)}
        )
        world = services.repo.get_world()
        validate_character_visible_fields(
            services.context,
            services.state,
            world,
            updated,
            repo=services.repo,
            knowledge=services.knowledge,
        )
        services.state.commit(StateWrites(characters=[updated]))
        return updated


@router.post(
    "/characters/{character_id}/memories/summarize",
    response_model=CharacterMemoriesResponse,
)
async def summarize_character_memories(
    character_id: str,
    services: ServicesDep,
) -> CharacterMemoriesResponse:
    """手动将角色未覆盖的旧记忆压缩为一条阶段摘要（经过观察者安检）。"""
    async with services.locks.write_lock():
        character = load_character_or_404(services.state, character_id)
        world = services.repo.get_world()
        try:
            result = await services.memory.maybe_summarize_character(
                world,
                character,
                force=True,
            )
        except ContextIsolationError as exc:
            raise InvalidOperationError(str(exc)) from exc
        if result is not None:
            node, summary_event = result
            chunks = services.memory.prepare_append_events([summary_event])
            services.state.commit(
                StateWrites(
                    event_chunks=chunks,
                    summaries=[node],
                )
            )
        return _build_memories_response(services, character)
