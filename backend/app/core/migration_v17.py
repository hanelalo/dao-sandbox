"""V1.6 → V1.7 存档无损迁移（单事务完成并完整备份）。"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from app.config import APP_VERSION, SCHEMA_VERSION
from app.schemas.entities import (
    Faction,
    FactionStrength,
    Location,
    PowerSystem,
    Realm,
)
from app.schemas.events import (
    MAX_EVENTS_PER_CHUNK,
    EventChunk,
    MemoryRef,
    WorldEvent,
)
from app.schemas.knowledge import Acquaintance, Fact
from app.schemas.manifest import DataManifest

if TYPE_CHECKING:
    from app.core.state_manager import StateManager


def _slug_id(prefix: str, index: int, existing: set[str]) -> str:
    candidate = f"{prefix}_{index:03d}"
    while candidate in existing:
        index += 1
        candidate = f"{prefix}_{index:03d}"
    existing.add(candidate)
    return candidate


def _json_bytes(payload: Any) -> bytes:
    return (
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    ).encode("utf-8")


def migrate_1_6_to_1_7(
    state: StateManager,
    existing_manifest: DataManifest,
) -> DataManifest:
    """将 V1.5 / V1.6 存档无损升级到 V1.7 实体底座。

    迁移步骤（在备份后通过单次 `replace_story_tree` 事务落盘）：
    1. 完整备份当前故事树至 `backups/migrate_<old>_to_1.7.0/`；
    2. 收集角色 `progression.tier` 去重生成 `power_system.json` 草案，
       并在 `manifest.migration_notes` 提示作者确认境界顺序；
    3. 收集角色与场景的 `location` 字符串去重生成 `locations/loc_*.json`；
    4. 将 `world.macro_state.factions` 转换为 `factions/fac_*.json`；
    5. 保留 `character.inventory` 不动（ADR-V17-02），补全 `tier_level`；
    6. [M18] 补齐角色默认真身面具与基于既有关系网的 `acquaintances`，
       并将场景 `hidden_truth` / `secret_keywords` 同步为 `facts/` 条目；
    7. 更新 `manifest.json` 至 `1.7.0`。
    """
    state.backup_story_tree(
        f"migrate_{existing_manifest.schema_version}_to_{SCHEMA_VERSION}"
    )

    world = state.load_world()
    characters = state.list_characters()
    scenes = state.list_scenes()

    targets: dict[str, bytes] = {}
    notes = list(existing_manifest.migration_notes)

    # 1. 境界体系草案
    power_system = state.load_power_system()
    tier_to_realm_id: dict[str, str] = {}
    if power_system is None:
        seen_tiers: list[str] = []
        for char in characters:
            tier_name = char.progression.tier.strip()
            if tier_name and tier_name not in seen_tiers:
                seen_tiers.append(tier_name)
        if not seen_tiers:
            seen_tiers = ["初入局"]

        used_realm_ids: set[str] = set()
        realms: list[Realm] = []
        for order, tier_name in enumerate(seen_tiers):
            realm_id = _slug_id("realm", order + 1, used_realm_ids)
            tier_to_realm_id[tier_name] = realm_id
            realms.append(
                Realm(
                    id=realm_id,
                    name=tier_name,
                    order=order,
                    stages=[],
                )
            )
        power_system = PowerSystem(
            name=f"{world.meta.title}境界体系",
            realms=realms,
            cross_realm_rule="高阶压制低阶，越阶而战须借助秘法、异宝或绝境破限。",
        )
        targets["power_system.json"] = _json_bytes(
            power_system.model_dump(mode="json")
        )
        realm_note = (
            "已从现有角色境界自动生成 power_system.json 草案，"
            "请在世界设定中确认境界强弱顺序。"
        )
        if realm_note not in notes:
            notes.append(realm_note)
    else:
        for realm in power_system.realms:
            tier_to_realm_id[realm.name] = realm.id

    # 2. 地点实体化
    existing_locations = {loc.id: loc for loc in state.list_locations()}
    loc_name_to_id: dict[str, str] = {
        loc.name: loc.id for loc in existing_locations.values()
    }
    used_loc_ids = set(existing_locations.keys())
    loc_counter = len(used_loc_ids) + 1

    def ensure_location(raw_name: str) -> str:
        nonlocal loc_counter
        name = raw_name.strip()
        if name in loc_name_to_id:
            return loc_name_to_id[name]
        loc_id = _slug_id("loc", loc_counter, used_loc_ids)
        loc_counter += 1
        loc = Location(
            id=loc_id,
            name=name,
            kind="site",
            parent_id=None,
            description=f"由既有存档迁移生成的地点：{name}。",
        )
        existing_locations[loc_id] = loc
        loc_name_to_id[name] = loc_id
        targets[f"locations/{loc_id}.json"] = _json_bytes(
            loc.model_dump(mode="json")
        )
        return loc_id

    char_true_persona_ids = {
        char.id: char.true_persona().id for char in characters
    }
    migrated_chunks = state.list_event_chunks()
    existing_events = {
        evt.id: evt for chunk in migrated_chunks for evt in chunk.events
    }
    legacy_events: list[WorldEvent] = []

    for char in characters:
        loc_id = (
            char.location_id
            if char.location_id and char.location_id in existing_locations
            else ensure_location(char.location)
        )
        char_realm_id: str | None = (
            char.progression.realm_id
            or tier_to_realm_id.get(char.progression.tier.strip())
        )
        updated_prog = char.progression.model_copy(
            update={"realm_id": char_realm_id}
        )
        next_acqs = dict(char.acquaintances)
        for other_id in char.relationships:
            if other_id not in next_acqs and other_id in char_true_persona_ids:
                next_acqs[other_id] = Acquaintance(
                    persona_id=char_true_persona_ids[other_id],
                    knows_true_identity=True,
                )
        next_memories = list(char.memories)
        if not next_memories and char.private_memory:
            tags = [loc_id] if loc_id else []
            for idx, mem_text in enumerate(char.private_memory, start=1):
                evt_id = f"evt_mig_{char.id}_{idx:03d}"
                if evt_id not in existing_events:
                    evt = WorldEvent(
                        id=evt_id,
                        day=max(1, world.clock.current_day),
                        kind="legacy_memory",
                        summary=mem_text,
                        location_id=loc_id,
                        participant_ids=[char.id],
                        entity_tags=tags,
                        importance=3,
                        visible_to=[char.id],
                    )
                    existing_events[evt_id] = evt
                    legacy_events.append(evt)
                next_memories.append(
                    MemoryRef(
                        event_id=evt_id,
                        note=mem_text,
                        importance=3,
                        pinned=False,
                    )
                )
        updated_char = char.model_copy(
            update={
                "location_id": loc_id,
                "progression": updated_prog,
                "acquaintances": next_acqs,
                "memories": next_memories,
            }
        )
        targets[f"characters/{updated_char.id}.json"] = _json_bytes(
            updated_char.model_dump(mode="json")
        )

    if legacy_events:
        chunks_by_index = {
            chunk.chunk_index: chunk.model_copy(deep=True)
            for chunk in migrated_chunks
        }
        cur_index = max(chunks_by_index) if chunks_by_index else 1
        cur_chunk = chunks_by_index.get(cur_index) or EventChunk(
            chunk_index=cur_index,
            events=[],
        )
        touched_chunks: dict[int, EventChunk] = {}
        for evt in legacy_events:
            if len(cur_chunk.events) >= MAX_EVENTS_PER_CHUNK:
                touched_chunks[cur_chunk.chunk_index] = cur_chunk
                cur_index += 1
                cur_chunk = EventChunk(chunk_index=cur_index, events=[])
            cur_chunk.events.append(evt)
        touched_chunks[cur_chunk.chunk_index] = cur_chunk
        for chunk_index, chunk in touched_chunks.items():
            targets[f"events/chunk_{chunk_index:06d}.json"] = _json_bytes(
                chunk.model_dump(mode="json")
            )

    migrated_scenes = []
    for sc in scenes:
        sc_loc_id = (
            sc.location_id
            if sc.location_id and sc.location_id in existing_locations
            else ensure_location(sc.location)
        )
        if sc_loc_id != sc.location_id:
            updated_scene = sc.model_copy(update={"location_id": sc_loc_id})
            targets[f"scenes/{updated_scene.scene_id}.json"] = _json_bytes(
                updated_scene.model_dump(mode="json")
            )
            migrated_scenes.append(updated_scene)
        else:
            migrated_scenes.append(sc)

    # 2.5 事实账本迁移：将各场景 hidden_truth / secret_keywords 同步为场景作用域 Fact
    existing_facts = {fact.id: fact for fact in state.list_facts()}
    for sc in migrated_scenes:
        truth_text = (sc.hidden_truth or "").strip()
        if not truth_text and not sc.secret_keywords:
            continue
        fact_id = f"fact_{sc.scene_id}_truth"
        subject_ids: list[str] = []
        if sc.location_id is not None:
            subject_ids.append(sc.location_id)
        for pid in sc.participants:
            if pid not in subject_ids:
                subject_ids.append(pid)
        if not subject_ids:
            subject_ids.append(sc.scene_id)
        prev_fact = existing_facts.get(fact_id)
        fact = Fact(
            id=fact_id,
            content=truth_text or "、".join(sc.secret_keywords),
            subject_ids=subject_ids,
            secrecy=prev_fact.secrecy if prev_fact is not None else "secret",
            known_by=list(prev_fact.known_by) if prev_fact is not None else [],
            known_by_factions=(
                list(prev_fact.known_by_factions)
                if prev_fact is not None
                else []
            ),
            scope_scene_id=sc.scene_id,
            keywords=list(sc.secret_keywords),
            critical=prev_fact.critical if prev_fact is not None else False,
            origin_event_ids=(
                list(prev_fact.origin_event_ids)
                if prev_fact is not None
                else []
            ),
            revealed_event_ids=(
                list(prev_fact.revealed_event_ids)
                if prev_fact is not None
                else []
            ),
            identity_target_character_id=(
                prev_fact.identity_target_character_id
                if prev_fact is not None
                else None
            ),
        )
        targets[f"facts/{fact_id}.json"] = _json_bytes(
            fact.model_dump(mode="json")
        )

    # 3. 势力实体化
    existing_factions = {fac.id: fac for fac in state.list_factions()}
    fac_names = {fac.name for fac in existing_factions.values()}
    used_fac_ids = set(existing_factions.keys())
    fac_counter = len(used_fac_ids) + 1
    top_realm_id = power_system.realms[-1].id if power_system.realms else None

    for raw_name, desc in world.macro_state.factions.items():
        name = re.sub(r"\s+", " ", raw_name).strip()
        if not name or name in fac_names:
            continue
        fac_id = _slug_id("fac", fac_counter, used_fac_ids)
        fac_counter += 1
        fac = Faction(
            id=fac_id,
            name=name,
            description=desc,
            strength=FactionStrength(top_realm_id=top_realm_id, size_level=3),
        )
        existing_factions[fac_id] = fac
        fac_names.add(name)
        targets[f"factions/{fac_id}.json"] = _json_bytes(
            fac.model_dump(mode="json")
        )

    migrated = existing_manifest.model_copy(
        update={
            "schema_version": SCHEMA_VERSION,
            "app_version": APP_VERSION,
            "updated_at": datetime.now(UTC),
            "revision": existing_manifest.revision + 1,
            "migration_notes": notes,
        }
    )
    targets["manifest.json"] = _json_bytes(migrated.model_dump(mode="json"))

    state.replace_story_tree(
        targets,
        delete_missing=False,
        reason=f"migrate_{existing_manifest.schema_version}_to_{SCHEMA_VERSION}",
    )
    return migrated
