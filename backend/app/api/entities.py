"""V1.7 世界实体 CRUD 路由：境界体系、地点树、势力与关键物品。"""

from __future__ import annotations

import uuid
from collections.abc import Iterable

from fastapi import APIRouter, Query, status

from app.api.deps import ServicesDep
from app.core.context_builder import ContextIsolationError
from app.core.state_manager import StateError, StateWrites
from app.schemas.character import Character
from app.schemas.common import FACTION_ID_RE, ITEM_ID_RE, LOCATION_ID_RE
from app.schemas.entities import (
    CreateFactionRequest,
    CreateItemRequest,
    CreateLocationRequest,
    DeleteFactionResponse,
    DeleteItemResponse,
    DeleteLocationResponse,
    Faction,
    FactionPatch,
    Item,
    ItemPatch,
    Location,
    LocationPatch,
    PowerSystem,
)
from app.schemas.events import MemoryRef, WorldEvent
from app.schemas.knowledge import Fact
from app.schemas.scene import Scene
from app.services.errors import (
    InvalidOperationError,
    OperationConflictError,
    ResourceNotFoundError,
)
from app.services.runtime import Services

router = APIRouter(prefix="/api", tags=["entities"])


def _gen_id(prefix: str, existing: set[str]) -> str:
    for _ in range(32):
        candidate = f"{prefix}_{uuid.uuid4().hex[:8]}"
        if candidate not in existing:
            return candidate
    raise RuntimeError(f"无法生成唯一 {prefix} ID")


def _validate_public_texts(services: Services, texts: Iterable[str]) -> None:
    world = services.repo.get_world()
    scenes = services.repo.list_scenes()
    allowed = services.context.public_rumor_allowlist(
        scenes,
        [rumor.content for rumor in world.macro_state.public_rumors],
    )
    public_facts = services.knowledge.public_fact_phrases()
    forbidden_thoughts = services.repo.all_other_private_thoughts()
    for text in texts:
        cleaned = text.strip()
        if not cleaned:
            continue
        try:
            services.context.assert_no_world_secret(
                cleaned,
                scenes,
                allowed_phrases=allowed,
                allowed_truth_phrases=public_facts,
                forbidden_private_thoughts=forbidden_thoughts,
            )
            services.knowledge.assert_observer_text_safe(
                cleaned,
                None,
                allowed_phrases=[*allowed, *public_facts],
                include_all_non_public=True,
                location="实体公开字段",
            )
        except ContextIsolationError as exc:
            raise InvalidOperationError(
                f"实体公开字段包含未公开秘密或他人内心：{exc}"
            ) from exc


def _cleanup_facts_for_entity(
    services: Services,
    entity_id: str,
    *,
    replacement_id: str | None = None,
    is_faction: bool = False,
) -> tuple[list[Fact], list[str]]:
    modified_facts: list[Fact] = []
    deleted_fact_ids: list[str] = []
    candidates = {
        fact.id: fact for fact in services.repo.facts_for_subjects([entity_id])
    }
    if is_faction:
        for fid in services.repo.facts_by_faction.get(entity_id, ()):
            try:
                candidates[fid] = services.repo.get_fact(fid)
            except FileNotFoundError:
                continue

    for fact in candidates.values():
        next_subjects: list[str] = []
        for sid in fact.subject_ids:
            if sid == entity_id:
                if replacement_id and replacement_id not in next_subjects:
                    next_subjects.append(replacement_id)
            elif sid not in next_subjects:
                next_subjects.append(sid)
        if not next_subjects:
            deleted_fact_ids.append(fact.id)
            continue
        next_factions = (
            [fid for fid in fact.known_by_factions if fid != entity_id]
            if is_faction
            else list(fact.known_by_factions)
        )
        if (
            next_subjects != fact.subject_ids
            or next_factions != fact.known_by_factions
        ):
            modified_facts.append(
                fact.model_copy(
                    update={
                        "subject_ids": next_subjects,
                        "known_by_factions": next_factions,
                    }
                )
            )
    return modified_facts, deleted_fact_ids


def _commit_or_422(services: Services, writes: StateWrites) -> None:
    try:
        services.state.commit(writes)
    except StateError as exc:
        raise InvalidOperationError(str(exc)) from exc


# ---------------------------------------------------------------------------
# 境界体系 PowerSystem
# ---------------------------------------------------------------------------


@router.get("/power_system", response_model=PowerSystem | None)
async def get_power_system(services: ServicesDep) -> PowerSystem | None:
    return services.repo.get_power_system()


@router.put("/power_system", response_model=PowerSystem)
async def put_power_system(
    power_system: PowerSystem,
    services: ServicesDep,
) -> PowerSystem:
    async with services.locks.write_lock():
        texts: list[str] = [power_system.name, power_system.cross_realm_rule]
        for realm in power_system.realms:
            texts.append(realm.name)
            if realm.breakthrough_rule:
                texts.append(realm.breakthrough_rule)
            texts.extend(stage.name for stage in realm.stages)
        _validate_public_texts(services, texts)

        realm_ids = {realm.id for realm in power_system.realms}
        modified_chars: list[Character] = []
        for char in services.repo.list_characters():
            rid = char.progression.realm_id
            if rid is None:
                continue
            if rid not in realm_ids:
                raise InvalidOperationError(
                    f"角色 {char.immutable_core.name}（{char.id}）仍引用境界 {rid}，"
                    "请先调整角色境界后再移除该阶"
                )
            label = power_system.format_realm_label(
                rid, char.progression.stage_index
            )
            if label != char.progression.tier:
                updated_prog = char.progression.model_copy(
                    update={"tier": label}
                )
                modified_chars.append(
                    char.model_copy(update={"progression": updated_prog})
                )

        for fac in services.repo.list_factions():
            top_id = fac.strength.top_realm_id
            if top_id is not None and top_id not in realm_ids:
                raise InvalidOperationError(
                    f"势力 {fac.name}（{fac.id}）仍引用境界 {top_id}"
                )

        world = services.repo.get_world()
        services.history.ensure_repo()
        _commit_or_422(
            services,
            StateWrites(
                power_system=power_system,
                characters=modified_chars,
            ),
        )
        services.history.commit(
            "update_power_system",
            summary=power_system.name,
            day=world.clock.current_day,
        )
        return power_system


# ---------------------------------------------------------------------------
# 地点树 Locations
# ---------------------------------------------------------------------------


@router.get("/locations", response_model=list[Location])
async def list_locations(
    services: ServicesDep,
    parent_id: str | None = None,
    q: str | None = None,
) -> list[Location]:
    items = (
        services.repo.child_locations(parent_id)
        if parent_id is not None
        else services.repo.list_locations()
    )
    if q and q.strip():
        needle = q.strip().lower()
        items = [
            loc
            for loc in items
            if needle in loc.name.lower()
            or needle in loc.description.lower()
            or any(needle in tag.lower() for tag in loc.tags)
        ]
    return items


@router.post(
    "/locations",
    response_model=Location,
    status_code=status.HTTP_201_CREATED,
)
async def create_location(
    request: CreateLocationRequest,
    services: ServicesDep,
) -> Location:
    async with services.locks.write_lock():
        existing = {loc.id for loc in services.repo.list_locations()}
        loc_id = request.id or _gen_id("loc", existing)
        if loc_id in existing:
            raise OperationConflictError(f"地点 ID 已存在：{loc_id}")
        location = Location(
            id=loc_id,
            name=request.name,
            kind=request.kind,
            parent_id=request.parent_id,
            description=request.description,
            controlled_by=request.controlled_by,
            adjacent=request.adjacent,
            danger_level=request.danger_level,
            tags=request.tags,
        )
        _validate_public_texts(
            services, [location.name, location.description, *location.tags]
        )
        world = services.repo.get_world()
        services.history.ensure_repo()
        _commit_or_422(services, StateWrites(locations=[location]))
        services.history.commit(
            "create_location",
            summary=location.name,
            day=world.clock.current_day,
        )
        return location


@router.get("/locations/{location_id}", response_model=Location)
async def get_location(location_id: str, services: ServicesDep) -> Location:
    if not LOCATION_ID_RE.fullmatch(location_id):
        raise InvalidOperationError(f"非法地点 ID：{location_id}")
    try:
        return services.repo.get_location(location_id)
    except FileNotFoundError as exc:
        raise ResourceNotFoundError(f"地点不存在：{location_id}") from exc


@router.patch("/locations/{location_id}", response_model=Location)
async def patch_location(
    location_id: str,
    patch: LocationPatch,
    services: ServicesDep,
) -> Location:
    if not LOCATION_ID_RE.fullmatch(location_id):
        raise InvalidOperationError(f"非法地点 ID：{location_id}")
    async with services.locks.write_lock():
        try:
            current = services.repo.get_location(location_id)
        except FileNotFoundError as exc:
            raise ResourceNotFoundError(f"地点不存在：{location_id}") from exc

        data = current.model_dump(mode="python")
        for field_name in patch.model_fields_set:
            data[field_name] = getattr(patch, field_name)
        updated = Location.model_validate(data)
        _validate_public_texts(
            services, [updated.name, updated.description, *updated.tags]
        )

        modified_chars: list[Character] = []
        if updated.name != current.name:
            for char in services.repo.characters_at_location(location_id):
                if char.location != updated.name:
                    modified_chars.append(
                        char.model_copy(update={"location": updated.name})
                    )

        world = services.repo.get_world()
        services.history.ensure_repo()
        _commit_or_422(
            services,
            StateWrites(
                locations=[updated],
                characters=modified_chars,
            ),
        )
        services.history.commit(
            "update_location",
            summary=updated.name,
            day=world.clock.current_day,
        )
        return updated


@router.delete(
    "/locations/{location_id}",
    response_model=DeleteLocationResponse,
)
async def delete_location(
    location_id: str,
    services: ServicesDep,
    migrate_to: str | None = Query(default=None),
) -> DeleteLocationResponse:
    if not LOCATION_ID_RE.fullmatch(location_id):
        raise InvalidOperationError(f"非法地点 ID：{location_id}")
    async with services.locks.write_lock():
        try:
            target = services.repo.get_location(location_id)
        except FileNotFoundError as exc:
            raise ResourceNotFoundError(f"地点不存在：{location_id}") from exc

        child_locs = services.repo.child_locations(location_id)
        chars_here = services.repo.characters_at_location(location_id)
        items_here = services.repo.items_at_location(location_id)
        hq_factions = [
            fac
            for fac in services.repo.list_factions()
            if fac.hq_location_id == location_id
        ]
        scenes_here = [
            sc
            for sc in services.repo.list_scenes()
            if sc.location_id == location_id
        ]
        has_refs = bool(
            child_locs or chars_here or items_here or hq_factions or scenes_here
        )

        dest: Location | None = None
        if migrate_to is not None:
            if not LOCATION_ID_RE.fullmatch(migrate_to):
                raise InvalidOperationError(f"非法迁移目标地点 ID：{migrate_to}")
            if migrate_to == location_id:
                raise InvalidOperationError("迁移目标不能是被删除的地点本身")
            try:
                dest = services.repo.get_location(migrate_to)
            except FileNotFoundError as exc:
                raise ResourceNotFoundError(
                    f"迁移目标地点不存在：{migrate_to}"
                ) from exc
            ancestors = [
                loc.id for loc in services.repo.ancestor_locations(migrate_to)
            ]
            if location_id in ancestors:
                raise InvalidOperationError(
                    "不能把地点迁移到其自身子地点，避免地点树成环"
                )
        elif has_refs:
            raise OperationConflictError(
                f"地点「{target.name}」仍被子地点/角色/物品/势力/场景引用，"
                "请提供 migrate_to 参数指定迁移目标"
            )

        modified_locs: list[Location] = []
        for child in child_locs:
            assert dest is not None
            next_adj = {
                k: v for k, v in child.adjacent.items() if k != location_id
            }
            modified_locs.append(
                child.model_copy(
                    update={"parent_id": dest.id, "adjacent": next_adj}
                )
            )
        migrated_ids = {loc.id for loc in modified_locs}
        for other_loc in services.repo.list_locations():
            if other_loc.id == location_id or other_loc.id in migrated_ids:
                continue
            if location_id in other_loc.adjacent:
                next_adj = {
                    k: v
                    for k, v in other_loc.adjacent.items()
                    if k != location_id
                }
                modified_locs.append(
                    other_loc.model_copy(update={"adjacent": next_adj})
                )

        modified_chars_map: dict[str, Character] = {}
        if chars_here:
            assert dest is not None
            for char in chars_here:
                updated_char = char.model_copy(
                    update={"location_id": dest.id, "location": dest.name}
                )
                if (
                    updated_char.agenda is not None
                    and updated_char.agenda.location_intent_id == location_id
                ):
                    updated_char = updated_char.model_copy(
                        update={
                            "agenda": updated_char.agenda.model_copy(
                                update={"location_intent_id": dest.id}
                            )
                        }
                    )
                modified_chars_map[char.id] = updated_char

        # 同步清理或迁移其他角色与势力议程中的 location_intent_id，保持引用完整性。
        for char in services.repo.list_characters():
            if (
                char.id not in modified_chars_map
                and char.agenda is not None
                and char.agenda.location_intent_id == location_id
            ):
                modified_chars_map[char.id] = char.model_copy(
                    update={
                        "agenda": char.agenda.model_copy(
                            update={
                                "location_intent_id": dest.id if dest else None
                            }
                        )
                    }
                )
        modified_chars = list(modified_chars_map.values())

        modified_items: list[Item] = []
        if items_here:
            assert dest is not None
            for item in items_here:
                modified_items.append(
                    item.model_copy(update={"location_id": dest.id})
                )

        modified_factions_map: dict[str, Faction] = {}
        if hq_factions:
            assert dest is not None
            for fac in hq_factions:
                updated_fac = fac.model_copy(update={"hq_location_id": dest.id})
                if (
                    updated_fac.agenda is not None
                    and updated_fac.agenda.location_intent_id == location_id
                ):
                    updated_fac = updated_fac.model_copy(
                        update={
                            "agenda": updated_fac.agenda.model_copy(
                                update={"location_intent_id": dest.id}
                            )
                        }
                    )
                modified_factions_map[fac.id] = updated_fac
        for fac in services.repo.list_factions():
            if (
                fac.id not in modified_factions_map
                and fac.agenda is not None
                and fac.agenda.location_intent_id == location_id
            ):
                modified_factions_map[fac.id] = fac.model_copy(
                    update={
                        "agenda": fac.agenda.model_copy(
                            update={
                                "location_intent_id": dest.id if dest else None
                            }
                        )
                    }
                )
        modified_factions = list(modified_factions_map.values())

        modified_scenes: list[Scene] = []
        if scenes_here:
            assert dest is not None
            for sc in scenes_here:
                modified_scenes.append(
                    sc.model_copy(
                        update={"location_id": dest.id, "location": dest.name}
                    )
                )

        modified_facts, deleted_fact_ids = _cleanup_facts_for_entity(
            services,
            location_id,
            replacement_id=dest.id if dest else None,
        )
        world = services.repo.get_world()
        services.history.ensure_repo()
        _commit_or_422(
            services,
            StateWrites(
                locations=modified_locs,
                delete_location_ids=[location_id],
                characters=modified_chars,
                items=modified_items,
                factions=modified_factions,
                scenes=modified_scenes,
                facts=modified_facts,
                delete_fact_ids=deleted_fact_ids,
            ),
        )
        services.history.commit(
            "delete_location",
            summary=target.name,
            day=world.clock.current_day,
        )
        return DeleteLocationResponse(
            deleted=True,
            location_id=location_id,
            migrated_to=dest.id if dest else None,
        )


# ---------------------------------------------------------------------------
# 势力 Factions
# ---------------------------------------------------------------------------


def _sync_character_factions(
    services: Services,
    faction_id: str,
    old_member_ids: set[str],
    new_member_ids: set[str],
) -> list[Character]:
    updated: list[Character] = []
    for cid in sorted(new_member_ids - old_member_ids):
        try:
            char = services.repo.get_character(cid)
        except FileNotFoundError as exc:
            raise InvalidOperationError(f"势力成员不存在：{cid}") from exc
        if faction_id not in char.faction_ids:
            updated.append(
                char.model_copy(
                    update={"faction_ids": [*char.faction_ids, faction_id]}
                )
            )
    for cid in sorted(old_member_ids - new_member_ids):
        try:
            char = services.repo.get_character(cid)
        except FileNotFoundError:
            continue
        if faction_id in char.faction_ids:
            updated.append(
                char.model_copy(
                    update={
                        "faction_ids": [
                            fid for fid in char.faction_ids if fid != faction_id
                        ]
                    }
                )
            )
    return updated


@router.get("/factions", response_model=list[Faction])
async def list_factions(
    services: ServicesDep,
    q: str | None = None,
) -> list[Faction]:
    items = services.repo.list_factions()
    if q and q.strip():
        needle = q.strip().lower()
        items = [
            fac
            for fac in items
            if needle in fac.name.lower()
            or needle in fac.description.lower()
            or any(needle in tag.lower() for tag in fac.tags)
        ]
    return items


@router.post(
    "/factions",
    response_model=Faction,
    status_code=status.HTTP_201_CREATED,
)
async def create_faction(
    request: CreateFactionRequest,
    services: ServicesDep,
) -> Faction:
    async with services.locks.write_lock():
        existing = {fac.id for fac in services.repo.list_factions()}
        fac_id = request.id or _gen_id("fac", existing)
        if fac_id in existing:
            raise OperationConflictError(f"势力 ID 已存在：{fac_id}")
        faction = Faction(
            id=fac_id,
            name=request.name,
            description=request.description,
            hq_location_id=request.hq_location_id,
            members=request.members,
            strength=request.strength,
            relations=request.relations,
            agenda=request.agenda,
            tags=request.tags,
        )
        _validate_public_texts(
            services, [faction.name, faction.description, *faction.tags]
        )

        member_ids = {m.character_id for m in faction.members}
        modified_chars = _sync_character_factions(
            services, fac_id, set(), member_ids
        )
        world = services.repo.get_world()
        next_factions_dict = dict(world.macro_state.factions)
        next_factions_dict[faction.name] = faction.description
        updated_world = world.model_copy(
            update={
                "macro_state": world.macro_state.model_copy(
                    update={"factions": next_factions_dict}
                )
            }
        )

        services.history.ensure_repo()
        _commit_or_422(
            services,
            StateWrites(
                world=updated_world,
                factions=[faction],
                characters=modified_chars,
            ),
        )
        services.history.commit(
            "create_faction",
            summary=faction.name,
            day=world.clock.current_day,
        )
        return faction


@router.get("/factions/{faction_id}", response_model=Faction)
async def get_faction(faction_id: str, services: ServicesDep) -> Faction:
    if not FACTION_ID_RE.fullmatch(faction_id):
        raise InvalidOperationError(f"非法势力 ID：{faction_id}")
    try:
        return services.repo.get_faction(faction_id)
    except FileNotFoundError as exc:
        raise ResourceNotFoundError(f"势力不存在：{faction_id}") from exc


@router.patch("/factions/{faction_id}", response_model=Faction)
async def patch_faction(
    faction_id: str,
    patch: FactionPatch,
    services: ServicesDep,
) -> Faction:
    if not FACTION_ID_RE.fullmatch(faction_id):
        raise InvalidOperationError(f"非法势力 ID：{faction_id}")
    async with services.locks.write_lock():
        try:
            current = services.repo.get_faction(faction_id)
        except FileNotFoundError as exc:
            raise ResourceNotFoundError(f"势力不存在：{faction_id}") from exc

        data = current.model_dump(mode="python")
        for field_name in patch.model_fields_set:
            if field_name == "clear_agenda":
                continue
            value = getattr(patch, field_name)
            if hasattr(value, "model_dump"):
                data[field_name] = value.model_dump(mode="python")
            elif isinstance(value, list) and value and hasattr(value[0], "model_dump"):
                data[field_name] = [item.model_dump(mode="python") for item in value]
            else:
                data[field_name] = value
        if patch.clear_agenda:
            data["agenda"] = None
        updated = Faction.model_validate(data)
        _validate_public_texts(
            services, [updated.name, updated.description, *updated.tags]
        )

        old_members = {m.character_id for m in current.members}
        new_members = {m.character_id for m in updated.members}
        modified_chars = _sync_character_factions(
            services, faction_id, old_members, new_members
        )

        world = services.repo.get_world()
        next_factions_dict = dict(world.macro_state.factions)
        if updated.name != current.name:
            next_factions_dict.pop(current.name, None)
        next_factions_dict[updated.name] = updated.description
        updated_world = world.model_copy(
            update={
                "macro_state": world.macro_state.model_copy(
                    update={"factions": next_factions_dict}
                )
            }
        )

        fac_events: list[WorldEvent] = []
        if old_members != new_members or current.relations != updated.relations:
            involved = sorted(old_members | new_members)
            tags = [faction_id, *involved, *list(updated.relations.keys())]
            fac_events.append(
                WorldEvent(
                    id=services.memory.new_event_id("evt_fac"),
                    day=world.clock.current_day,
                    kind="faction_change",
                    summary=f"势力【{updated.name}】成员或外交格局发生变动",
                    location_id=updated.hq_location_id,
                    participant_ids=involved,
                    entity_tags=tags,
                    importance=3,
                    visible_to=None,
                )
            )
        event_chunks = services.memory.prepare_append_events(fac_events)
        services.history.ensure_repo()
        _commit_or_422(
            services,
            StateWrites(
                world=updated_world,
                factions=[updated],
                characters=modified_chars,
                event_chunks=event_chunks,
            ),
        )
        services.history.commit(
            "update_faction",
            summary=updated.name,
            day=world.clock.current_day,
        )
        return updated


@router.delete("/factions/{faction_id}", response_model=DeleteFactionResponse)
async def delete_faction(
    faction_id: str,
    services: ServicesDep,
) -> DeleteFactionResponse:
    if not FACTION_ID_RE.fullmatch(faction_id):
        raise InvalidOperationError(f"非法势力 ID：{faction_id}")
    async with services.locks.write_lock():
        try:
            target = services.repo.get_faction(faction_id)
        except FileNotFoundError as exc:
            raise ResourceNotFoundError(f"势力不存在：{faction_id}") from exc

        member_ids = {m.character_id for m in target.members}
        modified_chars = _sync_character_factions(
            services, faction_id, member_ids, set()
        )
        modified_locs = [
            loc.model_copy(update={"controlled_by": None})
            for loc in services.repo.list_locations()
            if loc.controlled_by == faction_id
        ]
        modified_factions = []
        for other in services.repo.list_factions():
            if other.id == faction_id or faction_id not in other.relations:
                continue
            next_rel = {
                k: v for k, v in other.relations.items() if k != faction_id
            }
            modified_factions.append(
                other.model_copy(update={"relations": next_rel})
            )

        world = services.repo.get_world()
        next_factions_dict = dict(world.macro_state.factions)
        next_factions_dict.pop(target.name, None)
        updated_world = world.model_copy(
            update={
                "macro_state": world.macro_state.model_copy(
                    update={"factions": next_factions_dict}
                )
            }
        )

        modified_facts, deleted_fact_ids = _cleanup_facts_for_entity(
            services,
            faction_id,
            is_faction=True,
        )
        services.history.ensure_repo()
        _commit_or_422(
            services,
            StateWrites(
                world=updated_world,
                factions=modified_factions,
                delete_faction_ids=[faction_id],
                locations=modified_locs,
                characters=modified_chars,
                facts=modified_facts,
                delete_fact_ids=deleted_fact_ids,
            ),
        )
        services.history.commit(
            "delete_faction",
            summary=target.name,
            day=world.clock.current_day,
        )
        return DeleteFactionResponse(deleted=True, faction_id=faction_id)


# ---------------------------------------------------------------------------
# 关键物品 Items
# ---------------------------------------------------------------------------


def _sync_character_items(
    services: Services,
    item_id: str,
    old_holder: str | None,
    new_holder: str | None,
) -> list[Character]:
    if old_holder == new_holder:
        return []
    modified: list[Character] = []
    if old_holder is not None:
        try:
            old_char = services.repo.get_character(old_holder)
            if item_id in old_char.item_ids:
                modified.append(
                    old_char.model_copy(
                        update={
                            "item_ids": [
                                iid for iid in old_char.item_ids if iid != item_id
                            ]
                        }
                    )
                )
        except FileNotFoundError:
            pass
    if new_holder is not None:
        try:
            new_char = services.repo.get_character(new_holder)
        except FileNotFoundError as exc:
            raise InvalidOperationError(f"物品持有者不存在：{new_holder}") from exc
        if item_id not in new_char.item_ids:
            modified.append(
                new_char.model_copy(
                    update={"item_ids": [*new_char.item_ids, item_id]}
                )
            )
    return modified


@router.get("/items", response_model=list[Item])
async def list_items(
    services: ServicesDep,
    holder_id: str | None = None,
    location_id: str | None = None,
    kind: str | None = None,
    q: str | None = None,
) -> list[Item]:
    if holder_id is not None:
        items = services.repo.items_held_by(holder_id)
    elif location_id is not None:
        items = services.repo.items_at_location(location_id)
    else:
        items = services.repo.list_items()
    if kind is not None:
        items = [item for item in items if item.kind == kind]
    if q and q.strip():
        needle = q.strip().lower()
        items = [
            item
            for item in items
            if needle in item.name.lower()
            or needle in item.public_description.lower()
            or any(needle in eff.lower() for eff in item.effects)
        ]
    return items


@router.post(
    "/items",
    response_model=Item,
    status_code=status.HTTP_201_CREATED,
)
async def create_item(
    request: CreateItemRequest,
    services: ServicesDep,
) -> Item:
    async with services.locks.write_lock():
        existing = {item.id for item in services.repo.list_items()}
        item_id = request.id or _gen_id("item", existing)
        if item_id in existing:
            raise OperationConflictError(f"物品 ID 已存在：{item_id}")
        item = Item(
            id=item_id,
            name=request.name,
            kind=request.kind,
            grade=request.grade,
            unique=request.unique,
            holder_character_id=request.holder_character_id,
            location_id=request.location_id,
            public_description=request.public_description,
            effects=request.effects,
            provenance_event_ids=request.provenance_event_ids,
        )
        _validate_public_texts(
            services,
            [
                item.name,
                item.public_description,
                item.grade or "",
                *item.effects,
            ],
        )
        modified_chars = _sync_character_items(
            services, item_id, None, item.holder_character_id
        )
        world = services.repo.get_world()
        services.history.ensure_repo()
        _commit_or_422(
            services,
            StateWrites(items=[item], characters=modified_chars),
        )
        services.history.commit(
            "create_item",
            summary=item.name,
            day=world.clock.current_day,
        )
        return item


@router.get("/items/{item_id}", response_model=Item)
async def get_item(item_id: str, services: ServicesDep) -> Item:
    if not ITEM_ID_RE.fullmatch(item_id):
        raise InvalidOperationError(f"非法物品 ID：{item_id}")
    try:
        return services.repo.get_item(item_id)
    except FileNotFoundError as exc:
        raise ResourceNotFoundError(f"物品不存在：{item_id}") from exc


@router.patch("/items/{item_id}", response_model=Item)
async def patch_item(
    item_id: str,
    patch: ItemPatch,
    services: ServicesDep,
) -> Item:
    if not ITEM_ID_RE.fullmatch(item_id):
        raise InvalidOperationError(f"非法物品 ID：{item_id}")
    async with services.locks.write_lock():
        try:
            current = services.repo.get_item(item_id)
        except FileNotFoundError as exc:
            raise ResourceNotFoundError(f"物品不存在：{item_id}") from exc

        data = current.model_dump(mode="python")
        for field_name in patch.model_fields_set:
            if field_name == "confirm_transfer":
                continue
            data[field_name] = getattr(patch, field_name)
        updated = Item.model_validate(data)

        if (
            updated.holder_character_id != current.holder_character_id
            and not patch.confirm_transfer
        ):
            raise InvalidOperationError(
                "手动变更物品持有者需要二次确认（confirm_transfer=true）"
            )

        _validate_public_texts(
            services,
            [
                updated.name,
                updated.public_description,
                updated.grade or "",
                *updated.effects,
            ],
        )
        modified_chars = _sync_character_items(
            services,
            item_id,
            current.holder_character_id,
            updated.holder_character_id,
        )
        world = services.repo.get_world()
        transfer_events: list[WorldEvent] = []
        if updated.holder_character_id != current.holder_character_id:
            participants = [
                pid
                for pid in (
                    current.holder_character_id,
                    updated.holder_character_id,
                )
                if pid is not None
            ]
            old_name = (
                services.repo.get_character(
                    current.holder_character_id
                ).immutable_core.name
                if current.holder_character_id
                else "无主"
            )
            new_name = (
                services.repo.get_character(
                    updated.holder_character_id
                ).immutable_core.name
                if updated.holder_character_id
                else "无主"
            )
            note = (
                f"关键物品「{updated.name}」自{old_name}易主给{new_name}"
            )
            transfer_evt = WorldEvent(
                id=services.memory.new_event_id("evt_itm"),
                day=world.clock.current_day,
                kind="item_transfer",
                summary=note,
                location_id=updated.location_id,
                participant_ids=participants,
                entity_tags=[item_id, *participants],
                importance=4,
                visible_to=None,
            )
            transfer_events.append(transfer_evt)
            updated = updated.model_copy(
                update={
                    "provenance_event_ids": [
                        *updated.provenance_event_ids,
                        transfer_evt.id,
                    ]
                }
            )
            for idx, char in enumerate(modified_chars):
                modified_chars[idx] = char.model_copy(
                    update={
                        "memories": [
                            *char.memories,
                            MemoryRef(
                                event_id=transfer_evt.id,
                                note=note,
                                importance=4,
                                pinned=False,
                            ),
                        ]
                    }
                )
        event_chunks = services.memory.prepare_append_events(transfer_events)
        services.history.ensure_repo()
        _commit_or_422(
            services,
            StateWrites(
                items=[updated],
                characters=modified_chars,
                event_chunks=event_chunks,
            ),
        )
        services.history.commit(
            "update_item",
            summary=updated.name,
            day=world.clock.current_day,
        )
        return updated


@router.delete("/items/{item_id}", response_model=DeleteItemResponse)
async def delete_item(item_id: str, services: ServicesDep) -> DeleteItemResponse:
    if not ITEM_ID_RE.fullmatch(item_id):
        raise InvalidOperationError(f"非法物品 ID：{item_id}")
    async with services.locks.write_lock():
        try:
            target = services.repo.get_item(item_id)
        except FileNotFoundError as exc:
            raise ResourceNotFoundError(f"物品不存在：{item_id}") from exc

        modified_chars = _sync_character_items(
            services, item_id, target.holder_character_id, None
        )
        modified_facts, deleted_fact_ids = _cleanup_facts_for_entity(
            services,
            item_id,
        )
        world = services.repo.get_world()
        services.history.ensure_repo()
        _commit_or_422(
            services,
            StateWrites(
                delete_item_ids=[item_id],
                characters=modified_chars,
                facts=modified_facts,
                delete_fact_ids=deleted_fact_ids,
            ),
        )
        services.history.commit(
            "delete_item",
            summary=target.name,
            day=world.clock.current_day,
        )
        return DeleteItemResponse(deleted=True, item_id=item_id)
