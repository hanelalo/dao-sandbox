"""V1.7 内存世界仓储：多维实体索引、事务增量更新与派生缓存。

设计目标：
1. 启动时一次性加载世界宪法、境界体系、地点、势力、物品、角色与场景并建索引；
2. 推演热路径只从内存仓储读取（禁止每轮全量 list_characters / list_scenes 扫盘）；
3. 事务提交成功后由 StateManager 驱动增量更新；回滚或失败绝不污染仓储；
4. 所有读接口返回深拷贝，避免调用方就地修改内部状态；
5. `.cache/index.json` 以 `manifest.revision` 校验有效性，损坏或失效时静默重建。
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
from collections.abc import Iterable, Mapping
from contextlib import suppress
from pathlib import Path
from typing import TYPE_CHECKING, Any

from app.core.secret_text import normalize_secret_text
from app.schemas.character import Character, CharacterTier
from app.schemas.entities import (
    CharacterPageResponse,
    Faction,
    Item,
    Location,
    PowerSystem,
)
from app.schemas.events import EventChunk, SummaryNode, WorldEvent
from app.schemas.knowledge import Fact
from app.schemas.narrative import (
    Commitment,
    CommitmentStatus,
    Thread,
    ThreadStatus,
    Volume,
    VolumeLibrary,
)
from app.schemas.proposals import Proposal, ProposalKind, ProposalStatus
from app.schemas.scene import Scene
from app.schemas.world import World

if TYPE_CHECKING:
    from app.core.state_manager import StateManager, StateWrites

logger = logging.getLogger(__name__)

_CACHE_VERSION = 6


def _clause_split(text: str | None) -> tuple[str, ...]:
    if not text:
        return ()
    import re

    separators = re.compile(r"[。；;：:\n，,、]+")
    prefix = re.compile(r"^\s*\d+[.、]\s*")
    result: list[str] = []
    for raw_part in separators.split(text):
        cleaned = prefix.sub("", raw_part).strip()
        if len(cleaned) >= 2 and cleaned not in result:
            result.append(cleaned)
    return tuple(result)


class WorldRepository:
    """线程安全的世界实体内存索引仓储。"""

    def __init__(self, state: StateManager) -> None:
        self._state = state
        self._lock = threading.RLock()
        self._loaded = False

        self._revision: int = 0
        self._world: World | None = None
        self._power_system: PowerSystem | None = None
        self._characters: dict[str, Character] = {}
        self._scenes: dict[str, Scene] = {}
        self._locations: dict[str, Location] = {}
        self._factions: dict[str, Faction] = {}
        self._items: dict[str, Item] = {}
        self._facts: dict[str, Fact] = {}
        self._event_chunks: dict[int, EventChunk] = {}
        self._events: dict[str, WorldEvent] = {}
        self._event_order: list[str] = []
        self._summaries: dict[str, SummaryNode] = {}
        self._proposals: dict[str, Proposal] = {}
        self._volumes: VolumeLibrary = VolumeLibrary()
        self._commitments: dict[str, Commitment] = {}
        self._threads: dict[str, Thread] = {}

        # 多维派生索引
        self.characters_by_location: dict[str, set[str]] = {}
        self.characters_by_faction: dict[str, set[str]] = {}
        self.characters_by_tier: dict[str, set[str]] = {}
        self.items_by_holder: dict[str, set[str]] = {}
        self.items_by_location: dict[str, set[str]] = {}
        self.location_children: dict[str | None, set[str]] = {}
        self.location_ancestors: dict[str, tuple[str, ...]] = {}
        self.faction_by_member: dict[str, set[str]] = {}
        self.entities_by_tag: dict[str, set[str]] = {}
        self.name_to_entity_ids: dict[str, set[str]] = {}
        self.active_scene_ids: set[str] = set()
        self.suspended_scene_ids: set[str] = set()
        self.scenes_by_participant: dict[str, set[str]] = {}
        self.open_scene_by_participant: dict[str, str] = {}
        self.facts_by_subject: dict[str, set[str]] = {}
        self.facts_by_scene: dict[str, set[str]] = {}
        self.critical_fact_ids: set[str] = set()
        self.public_fact_ids: set[str] = set()
        self.facts_by_knower: dict[str, set[str]] = {}
        self.facts_by_faction: dict[str, set[str]] = {}
        self.disguised_character_ids: set[str] = set()
        self.events_by_participant: dict[str, set[str]] = {}
        self.events_by_entity: dict[str, set[str]] = {}
        self.events_by_location: dict[str, set[str]] = {}
        self.events_by_day: dict[int, set[str]] = {}
        self.summaries_by_character: dict[str, set[str]] = {}
        self.summaries_by_arc: dict[str, set[str]] = {}
        self.summaries_by_volume: dict[str, set[str]] = {}
        self.proposals_by_status: dict[str, set[str]] = {}
        self.arc_to_volume: dict[str, str] = {}
        self.scenes_by_arc: dict[str, set[str]] = {}
        self.commitments_by_status: dict[str, set[str]] = {}
        self.threads_by_status: dict[str, set[str]] = {}
        self.threads_by_arc: dict[str, set[str]] = {}

        # 场景秘密与内心缓存：避免每次推演重扫 1000 个场景。
        self._scene_secret_phrases: dict[str, tuple[str, ...]] = {}
        self._scene_hidden_names: dict[str, tuple[str, ...]] = {}
        self._scene_hidden_truth_phrases: dict[str, tuple[str, ...]] = {}
        self._scene_thoughts_by_char: dict[str, dict[str, tuple[str, ...]]] = {}
        self._scene_all_thoughts: dict[str, tuple[str, ...]] = {}

        self.reload()

    # ------------------------------------------------------------------ 加载与缓存
    @property
    def cache_path(self) -> Path:
        return self._state.cache_dir / "index.json"

    def reload(self) -> None:
        with self._lock:
            self._loaded = False
            self._world = (
                self._state.load_world()
                if self._state.world_path.is_file()
                else None
            )
            self._power_system = self._state.load_power_system()
            self._characters = {
                char.id: char for char in self._state.list_characters()
            }
            self._scenes = {
                scene.scene_id: scene for scene in self._state.list_scenes()
            }
            self._locations = {
                loc.id: loc for loc in self._state.list_locations()
            }
            self._factions = {
                fac.id: fac for fac in self._state.list_factions()
            }
            self._items = {item.id: item for item in self._state.list_items()}
            self._facts = {fact.id: fact for fact in self._state.list_facts()}
            self._event_chunks = {
                chunk.chunk_index: chunk
                for chunk in self._state.list_event_chunks()
            }
            self._rebuild_event_map()
            self._summaries = {
                node.id: node for node in self._state.list_summaries()
            }
            self._proposals = {
                prop.id: prop for prop in self._state.list_proposals()
            }
            self._volumes = self._state.load_volumes()
            self._commitments = {
                cmt.id: cmt for cmt in self._state.list_commitments()
            }
            self._threads = {thr.id: thr for thr in self._state.list_threads()}
            self._revision = self._read_revision()

            self._rebuild_scene_secret_cache()
            if not self._try_load_cached_indexes(self._revision):
                self._rebuild_all_indexes()
                self._write_cache_best_effort()
            self._loaded = True

    def _read_revision(self) -> int:
        if not self._state.manifest_path.is_file():
            return 1
        try:
            raw = json.loads(
                self._state.manifest_path.read_text(encoding="utf-8")
            )
            rev = raw.get("revision", 1)
            return int(rev) if isinstance(rev, int) and rev >= 1 else 1
        except (OSError, ValueError, TypeError):
            return 1

    def _try_load_cached_indexes(self, expected_revision: int) -> bool:
        if not self.cache_path.is_file():
            return False
        try:
            payload = json.loads(self.cache_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        if not isinstance(payload, dict):
            return False
        if (
            payload.get("version") != _CACHE_VERSION
            or payload.get("revision") != expected_revision
        ):
            return False
        try:
            self.characters_by_location = _decode_set_map(
                payload["characters_by_location"]
            )
            self.characters_by_faction = _decode_set_map(
                payload["characters_by_faction"]
            )
            self.characters_by_tier = _decode_set_map(
                payload["characters_by_tier"]
            )
            self.items_by_holder = _decode_set_map(payload["items_by_holder"])
            self.items_by_location = _decode_set_map(
                payload["items_by_location"]
            )
            raw_children = payload["location_children"]
            if not isinstance(raw_children, dict):
                return False
            self.location_children = {
                (None if key == "__ROOT__" else str(key)): set(values)
                for key, values in raw_children.items()
            }
            raw_ancestors = payload["location_ancestors"]
            if not isinstance(raw_ancestors, dict):
                return False
            self.location_ancestors = {
                str(key): tuple(str(item) for item in values)
                for key, values in raw_ancestors.items()
            }
            self.faction_by_member = _decode_set_map(
                payload["faction_by_member"]
            )
            self.entities_by_tag = _decode_set_map(payload["entities_by_tag"])
            self.name_to_entity_ids = _decode_set_map(
                payload["name_to_entity_ids"]
            )
            self.active_scene_ids = set(payload["active_scene_ids"])
            self.suspended_scene_ids = set(payload["suspended_scene_ids"])
            self.scenes_by_participant = _decode_set_map(
                payload["scenes_by_participant"]
            )
            raw_open_by_participant = payload["open_scene_by_participant"]
            if not isinstance(raw_open_by_participant, dict):
                return False
            self.open_scene_by_participant = {
                str(key): str(val)
                for key, val in raw_open_by_participant.items()
            }
            self.facts_by_subject = _decode_set_map(payload["facts_by_subject"])
            self.facts_by_scene = _decode_set_map(payload["facts_by_scene"])
            self.critical_fact_ids = set(payload["critical_fact_ids"])
            self.public_fact_ids = set(payload["public_fact_ids"])
            self.facts_by_knower = _decode_set_map(payload["facts_by_knower"])
            self.facts_by_faction = _decode_set_map(payload["facts_by_faction"])
            self.disguised_character_ids = set(
                payload["disguised_character_ids"]
            )
            self.events_by_participant = _decode_set_map(
                payload["events_by_participant"]
            )
            self.events_by_entity = _decode_set_map(
                payload["events_by_entity"]
            )
            self.events_by_location = _decode_set_map(
                payload["events_by_location"]
            )
            raw_by_day = payload["events_by_day"]
            if not isinstance(raw_by_day, dict):
                return False
            self.events_by_day = {
                int(key): {str(item) for item in values}
                for key, values in raw_by_day.items()
            }
            self.summaries_by_character = _decode_set_map(
                payload["summaries_by_character"]
            )
            self.summaries_by_arc = _decode_set_map(payload["summaries_by_arc"])
            self.summaries_by_volume = _decode_set_map(
                payload["summaries_by_volume"]
            )
            self.proposals_by_status = _decode_set_map(
                payload["proposals_by_status"]
            )
            raw_arc_vol = payload["arc_to_volume"]
            if not isinstance(raw_arc_vol, dict):
                return False
            self.arc_to_volume = {
                str(k): str(v) for k, v in raw_arc_vol.items()
            }
            self.scenes_by_arc = _decode_set_map(payload["scenes_by_arc"])
            self.commitments_by_status = _decode_set_map(
                payload["commitments_by_status"]
            )
            self.threads_by_status = _decode_set_map(
                payload["threads_by_status"]
            )
            self.threads_by_arc = _decode_set_map(payload["threads_by_arc"])
        except (KeyError, TypeError, ValueError):
            return False
        return True

    def _write_cache_best_effort(self) -> None:
        if not self._state.data_dir.is_dir():
            return
        payload = {
            "version": _CACHE_VERSION,
            "revision": self._revision,
            "characters_by_location": _encode_set_map(
                self.characters_by_location
            ),
            "characters_by_faction": _encode_set_map(
                self.characters_by_faction
            ),
            "characters_by_tier": _encode_set_map(self.characters_by_tier),
            "items_by_holder": _encode_set_map(self.items_by_holder),
            "items_by_location": _encode_set_map(self.items_by_location),
            "location_children": {
                ("__ROOT__" if key is None else key): sorted(values)
                for key, values in self.location_children.items()
            },
            "location_ancestors": {
                key: list(values)
                for key, values in self.location_ancestors.items()
            },
            "faction_by_member": _encode_set_map(self.faction_by_member),
            "entities_by_tag": _encode_set_map(self.entities_by_tag),
            "name_to_entity_ids": _encode_set_map(self.name_to_entity_ids),
            "active_scene_ids": sorted(self.active_scene_ids),
            "suspended_scene_ids": sorted(self.suspended_scene_ids),
            "scenes_by_participant": _encode_set_map(self.scenes_by_participant),
            "open_scene_by_participant": dict(
                sorted(self.open_scene_by_participant.items())
            ),
            "facts_by_subject": _encode_set_map(self.facts_by_subject),
            "facts_by_scene": _encode_set_map(self.facts_by_scene),
            "critical_fact_ids": sorted(self.critical_fact_ids),
            "public_fact_ids": sorted(self.public_fact_ids),
            "facts_by_knower": _encode_set_map(self.facts_by_knower),
            "facts_by_faction": _encode_set_map(self.facts_by_faction),
            "disguised_character_ids": sorted(self.disguised_character_ids),
            "events_by_participant": _encode_set_map(
                self.events_by_participant
            ),
            "events_by_entity": _encode_set_map(self.events_by_entity),
            "events_by_location": _encode_set_map(self.events_by_location),
            "events_by_day": {
                str(key): sorted(values)
                for key, values in self.events_by_day.items()
            },
            "summaries_by_character": _encode_set_map(
                self.summaries_by_character
            ),
            "summaries_by_arc": _encode_set_map(self.summaries_by_arc),
            "summaries_by_volume": _encode_set_map(self.summaries_by_volume),
            "proposals_by_status": _encode_set_map(
                self.proposals_by_status
            ),
            "arc_to_volume": dict(sorted(self.arc_to_volume.items())),
            "scenes_by_arc": _encode_set_map(self.scenes_by_arc),
            "commitments_by_status": _encode_set_map(
                self.commitments_by_status
            ),
            "threads_by_status": _encode_set_map(self.threads_by_status),
            "threads_by_arc": _encode_set_map(self.threads_by_arc),
        }
        try:
            self._state.cache_dir.mkdir(parents=True, exist_ok=True)
            descriptor, tmp_name = tempfile.mkstemp(
                dir=self._state.cache_dir,
                prefix=".index.",
                suffix=".tmp",
            )
            tmp_path = Path(tmp_name)
            try:
                with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                    json.dump(payload, handle, ensure_ascii=False)
                    handle.flush()
                os.replace(tmp_path, self.cache_path)
            finally:
                tmp_path.unlink(missing_ok=True)
        except OSError:
            logger.debug("写入 .cache/index.json 失败（非致命）", exc_info=True)

    def _rebuild_all_indexes(self) -> None:
        self.characters_by_location = {}
        self.characters_by_faction = {}
        self.characters_by_tier = {}
        self.items_by_holder = {}
        self.items_by_location = {}
        self.location_children = {}
        self.location_ancestors = {}
        self.faction_by_member = {}
        self.entities_by_tag = {}
        self.name_to_entity_ids = {}
        self.active_scene_ids = set()
        self.suspended_scene_ids = set()
        self.scenes_by_participant = {}
        self.open_scene_by_participant = {}
        self.disguised_character_ids = set()
        self._rebuild_fact_indexes()
        self._rebuild_event_and_summary_indexes()
        self._rebuild_proposal_indexes()
        self._rebuild_narrative_indexes()

        for loc in self._locations.values():
            self.location_children.setdefault(loc.parent_id, set()).add(loc.id)
            for tag in loc.tags:
                self.entities_by_tag.setdefault(tag, set()).add(loc.id)
            self._register_name(loc.name, loc.id)

        for loc_id in self._locations:
            self.location_ancestors[loc_id] = self._compute_ancestors(loc_id)

        for fac in self._factions.values():
            for member in fac.members:
                self.characters_by_faction.setdefault(fac.id, set()).add(
                    member.character_id
                )
                self.faction_by_member.setdefault(
                    member.character_id, set()
                ).add(fac.id)
            for tag in fac.tags:
                self.entities_by_tag.setdefault(tag, set()).add(fac.id)
            self._register_name(fac.name, fac.id)

        for item in self._items.values():
            if item.holder_character_id is not None:
                self.items_by_holder.setdefault(
                    item.holder_character_id, set()
                ).add(item.id)
            if item.location_id is not None:
                self.items_by_location.setdefault(item.location_id, set()).add(
                    item.id
                )
            self._register_name(item.name, item.id)

        for char in self._characters.values():
            self.characters_by_tier.setdefault(char.tier_level, set()).add(
                char.id
            )
            if char.location_id is not None:
                self.characters_by_location.setdefault(
                    char.location_id, set()
                ).add(char.id)
            if len(char.personas) > 1:
                self.disguised_character_ids.add(char.id)
            self._register_name(char.immutable_core.name, char.id)

        for scene in self._scenes.values():
            if scene.status == "ACTIVE":
                self.active_scene_ids.add(scene.scene_id)
            elif scene.status == "SUSPENDED":
                self.suspended_scene_ids.add(scene.scene_id)
            if scene.arc_id is not None:
                self.scenes_by_arc.setdefault(scene.arc_id, set()).add(
                    scene.scene_id
                )
            for pid in scene.participants:
                self.scenes_by_participant.setdefault(pid, set()).add(
                    scene.scene_id
                )
                if scene.status in {"ACTIVE", "SUSPENDED"}:
                    self.open_scene_by_participant[pid] = scene.scene_id

    def _rebuild_fact_indexes(self) -> None:
        self.facts_by_subject = {}
        self.facts_by_scene = {}
        self.critical_fact_ids = set()
        self.public_fact_ids = set()
        self.facts_by_knower = {}
        self.facts_by_faction = {}
        for fact in self._facts.values():
            for sid in fact.subject_ids:
                self.facts_by_subject.setdefault(sid, set()).add(fact.id)
            if fact.scope_scene_id is not None:
                self.facts_by_scene.setdefault(fact.scope_scene_id, set()).add(
                    fact.id
                )
            if fact.critical:
                self.critical_fact_ids.add(fact.id)
            if fact.secrecy == "public":
                self.public_fact_ids.add(fact.id)
            for cid in fact.known_by:
                self.facts_by_knower.setdefault(cid, set()).add(fact.id)
            for fid in fact.known_by_factions:
                self.facts_by_faction.setdefault(fid, set()).add(fact.id)

    def _rebuild_event_map(self) -> None:
        self._events = {}
        self._event_order = []
        for idx in sorted(self._event_chunks):
            chunk = self._event_chunks[idx]
            for event in chunk.events:
                self._events[event.id] = event
                self._event_order.append(event.id)

    def _rebuild_event_and_summary_indexes(self) -> None:
        self.events_by_participant = {}
        self.events_by_entity = {}
        self.events_by_location = {}
        self.events_by_day = {}
        self.summaries_by_character = {}
        self.summaries_by_arc = {}
        self.summaries_by_volume = {}
        for event_id in self._event_order:
            event = self._events[event_id]
            for pid in event.participant_ids:
                self.events_by_participant.setdefault(pid, set()).add(
                    event.id
                )
            for tag in event.entity_tags:
                self.events_by_entity.setdefault(tag, set()).add(event.id)
            if event.location_id is not None:
                self.events_by_location.setdefault(
                    event.location_id, set()
                ).add(event.id)
                self.events_by_entity.setdefault(
                    event.location_id, set()
                ).add(event.id)
            for pid in event.participant_ids:
                self.events_by_entity.setdefault(pid, set()).add(event.id)
            for fid in event.fact_ids:
                self.events_by_entity.setdefault(fid, set()).add(event.id)
            if event.source_scene_id is not None:
                self.events_by_entity.setdefault(
                    event.source_scene_id, set()
                ).add(event.id)
            self.events_by_day.setdefault(event.day, set()).add(event.id)
        for node in self._summaries.values():
            if node.owner_character_id is not None:
                self.summaries_by_character.setdefault(
                    node.owner_character_id, set()
                ).add(node.id)
            if node.arc_id is not None:
                self.summaries_by_arc.setdefault(node.arc_id, set()).add(
                    node.id
                )
            if node.volume_id is not None:
                self.summaries_by_volume.setdefault(node.volume_id, set()).add(
                    node.id
                )

    def _rebuild_proposal_indexes(self) -> None:
        self.proposals_by_status = {}
        for proposal in self._proposals.values():
            self.proposals_by_status.setdefault(proposal.status, set()).add(
                proposal.id
            )

    def _rebuild_narrative_indexes(self) -> None:
        self.arc_to_volume = {}
        self.scenes_by_arc = {}
        self.commitments_by_status = {}
        self.threads_by_status = {}
        self.threads_by_arc = {}
        for vol in self._volumes.volumes:
            for arc in vol.arcs:
                self.arc_to_volume[arc.id] = vol.id
        for sc in self._scenes.values():
            if sc.arc_id is not None:
                self.scenes_by_arc.setdefault(sc.arc_id, set()).add(
                    sc.scene_id
                )
        for cmt in self._commitments.values():
            self.commitments_by_status.setdefault(cmt.status, set()).add(
                cmt.id
            )
        for thr in self._threads.values():
            self.threads_by_status.setdefault(thr.status, set()).add(thr.id)
            if thr.arc_id is not None:
                self.threads_by_arc.setdefault(thr.arc_id, set()).add(thr.id)

    def _register_name(self, name: str, entity_id: str) -> None:
        normalized = normalize_secret_text(name)
        if normalized:
            self.name_to_entity_ids.setdefault(normalized, set()).add(entity_id)

    def _compute_ancestors(self, loc_id: str) -> tuple[str, ...]:
        ancestors: list[str] = []
        seen: set[str] = {loc_id}
        cursor = self._locations.get(loc_id)
        while cursor is not None and cursor.parent_id is not None:
            parent_id = cursor.parent_id
            if parent_id in seen:
                break
            seen.add(parent_id)
            ancestors.append(parent_id)
            cursor = self._locations.get(parent_id)
        return tuple(ancestors)

    def _rebuild_scene_secret_cache(self) -> None:
        self._scene_secret_phrases.clear()
        self._scene_hidden_names.clear()
        self._scene_hidden_truth_phrases.clear()
        self._scene_thoughts_by_char.clear()
        self._scene_all_thoughts.clear()
        for scene in self._scenes.values():
            self._index_scene_secrets(scene)

    def _index_scene_secrets(self, scene: Scene) -> None:
        truth_phrases = _clause_split(scene.hidden_truth)
        self._scene_hidden_truth_phrases[scene.scene_id] = truth_phrases

        hidden_names: list[str] = []
        secret_phrases: list[str] = list(truth_phrases)
        for keyword in scene.secret_keywords:
            cleaned = keyword.strip()
            if cleaned and cleaned not in secret_phrases:
                secret_phrases.append(cleaned)
        for opp in scene.hidden_opportunities:
            name = opp.name.strip()
            if name and name not in hidden_names:
                hidden_names.append(name)
            for part in (opp.name, opp.trigger_condition, opp.reward):
                cleaned = part.strip()
                if cleaned and cleaned not in secret_phrases:
                    secret_phrases.append(cleaned)
        self._scene_hidden_names[scene.scene_id] = tuple(hidden_names)
        self._scene_secret_phrases[scene.scene_id] = tuple(secret_phrases)

        by_char: dict[str, list[str]] = {}
        all_thoughts: list[str] = []
        for event in scene.events:
            if not event.private_thought or not event.actor_id:
                continue
            thought = event.private_thought.strip()
            if not thought:
                continue
            bucket = by_char.setdefault(event.actor_id, [])
            if thought not in bucket:
                bucket.append(thought)
            if thought not in all_thoughts:
                all_thoughts.append(thought)
        self._scene_thoughts_by_char[scene.scene_id] = {
            cid: tuple(items) for cid, items in by_char.items()
        }
        self._scene_all_thoughts[scene.scene_id] = tuple(all_thoughts)

    # ------------------------------------------------------------------ 事务同步
    def apply_writes(self, writes: StateWrites) -> None:
        with self._lock:
            if writes.world is not None:
                self._world = writes.world.model_copy(deep=True)
            if writes.power_system is not None:
                self._power_system = writes.power_system.model_copy(deep=True)

            entities_touched = False
            for loc in writes.locations:
                self._locations[loc.id] = loc.model_copy(deep=True)
                entities_touched = True
            for loc_id in writes.delete_location_ids:
                self._locations.pop(loc_id, None)
                entities_touched = True

            for fac in writes.factions:
                self._factions[fac.id] = fac.model_copy(deep=True)
                entities_touched = True
            for fac_id in writes.delete_faction_ids:
                self._factions.pop(fac_id, None)
                entities_touched = True

            for item in writes.items:
                self._items[item.id] = item.model_copy(deep=True)
                entities_touched = True
            for item_id in writes.delete_item_ids:
                self._items.pop(item_id, None)
                entities_touched = True

            facts_touched = bool(writes.facts or writes.delete_fact_ids)
            for fact in writes.facts:
                self._facts[fact.id] = fact.model_copy(deep=True)
            for fact_id in writes.delete_fact_ids:
                self._facts.pop(fact_id, None)

            events_touched = bool(writes.event_chunks)
            for chunk in writes.event_chunks:
                self._event_chunks[chunk.chunk_index] = chunk.model_copy(
                    deep=True
                )
            if events_touched:
                self._rebuild_event_map()

            summaries_touched = bool(
                writes.summaries or writes.delete_summary_ids
            )
            for summary in writes.summaries:
                self._summaries[summary.id] = summary.model_copy(deep=True)
            for summary_id in writes.delete_summary_ids:
                self._summaries.pop(summary_id, None)

            proposals_touched = bool(
                writes.proposals or writes.delete_proposal_ids
            )
            for proposal in writes.proposals:
                self._proposals[proposal.id] = proposal.model_copy(deep=True)
            for proposal_id in writes.delete_proposal_ids:
                self._proposals.pop(proposal_id, None)

            narrative_touched = bool(
                writes.volumes is not None
                or writes.commitments
                or writes.delete_commitment_ids
                or writes.threads
                or writes.delete_thread_ids
            )
            if writes.volumes is not None:
                self._volumes = writes.volumes.model_copy(deep=True)
            for cmt in writes.commitments:
                self._commitments[cmt.id] = cmt.model_copy(deep=True)
            for cmt_id in writes.delete_commitment_ids:
                self._commitments.pop(cmt_id, None)
            for thr in writes.threads:
                self._threads[thr.id] = thr.model_copy(deep=True)
            for thr_id in writes.delete_thread_ids:
                self._threads.pop(thr_id, None)

            char_touched = bool(writes.characters or writes.delete_character_ids)
            for char in writes.characters:
                self._characters[char.id] = char.model_copy(deep=True)
            for char_id in writes.delete_character_ids:
                self._characters.pop(char_id, None)

            scene_updates = [
                *(writes.scenes),
                *([writes.scene] if writes.scene is not None else []),
            ]
            for raw_scene in scene_updates:
                copied = raw_scene.model_copy(deep=True)
                old_scene = self._scenes.get(copied.scene_id)
                if old_scene is not None:
                    if old_scene.arc_id is not None:
                        arc_bucket = self.scenes_by_arc.get(old_scene.arc_id)
                        if arc_bucket is not None:
                            arc_bucket.discard(copied.scene_id)
                    for pid in old_scene.participants:
                        bucket = self.scenes_by_participant.get(pid)
                        if bucket is not None:
                            bucket.discard(copied.scene_id)
                        if self.open_scene_by_participant.get(pid) == copied.scene_id:
                            self.open_scene_by_participant.pop(pid, None)
                self._scenes[copied.scene_id] = copied
                self._index_scene_secrets(copied)
                if copied.arc_id is not None:
                    self.scenes_by_arc.setdefault(copied.arc_id, set()).add(
                        copied.scene_id
                    )
                for pid in copied.participants:
                    self.scenes_by_participant.setdefault(pid, set()).add(
                        copied.scene_id
                    )
                    if copied.status in {"ACTIVE", "SUSPENDED"}:
                        self.open_scene_by_participant[pid] = copied.scene_id
                if copied.status == "ACTIVE":
                    self.active_scene_ids.add(copied.scene_id)
                    self.suspended_scene_ids.discard(copied.scene_id)
                elif copied.status == "SUSPENDED":
                    self.suspended_scene_ids.add(copied.scene_id)
                    self.active_scene_ids.discard(copied.scene_id)
                else:
                    self.active_scene_ids.discard(copied.scene_id)
                    self.suspended_scene_ids.discard(copied.scene_id)

            if entities_touched or char_touched:
                self._rebuild_all_indexes()
            else:
                if facts_touched:
                    self._rebuild_fact_indexes()
                if events_touched or summaries_touched:
                    self._rebuild_event_and_summary_indexes()
                if proposals_touched:
                    self._rebuild_proposal_indexes()
                if narrative_touched:
                    self._rebuild_narrative_indexes()
            self._revision = self._read_revision()
            self._write_cache_best_effort()

    def update_world(self, world: World) -> None:
        with self._lock:
            self._world = world.model_copy(deep=True)
            self._revision = self._read_revision()
            self._write_cache_best_effort()

    def update_power_system(self, power_system: PowerSystem) -> None:
        with self._lock:
            self._power_system = power_system.model_copy(deep=True)
            self._revision = self._read_revision()
            self._write_cache_best_effort()

    def update_character(self, character: Character) -> None:
        with self._lock:
            self._characters[character.id] = character.model_copy(deep=True)
            self._rebuild_all_indexes()
            self._revision = self._read_revision()
            self._write_cache_best_effort()

    def update_scene(self, scene: Scene) -> None:
        with self._lock:
            copied = scene.model_copy(deep=True)
            old_scene = self._scenes.get(copied.scene_id)
            if old_scene is not None:
                for pid in old_scene.participants:
                    bucket = self.scenes_by_participant.get(pid)
                    if bucket is not None:
                        bucket.discard(copied.scene_id)
                    if self.open_scene_by_participant.get(pid) == copied.scene_id:
                        self.open_scene_by_participant.pop(pid, None)
            self._scenes[copied.scene_id] = copied
            self._index_scene_secrets(copied)
            for pid in copied.participants:
                self.scenes_by_participant.setdefault(pid, set()).add(
                    copied.scene_id
                )
                if copied.status in {"ACTIVE", "SUSPENDED"}:
                    self.open_scene_by_participant[pid] = copied.scene_id
            if copied.status == "ACTIVE":
                self.active_scene_ids.add(copied.scene_id)
                self.suspended_scene_ids.discard(copied.scene_id)
            elif copied.status == "SUSPENDED":
                self.suspended_scene_ids.add(copied.scene_id)
                self.active_scene_ids.discard(copied.scene_id)
            else:
                self.active_scene_ids.discard(copied.scene_id)
                self.suspended_scene_ids.discard(copied.scene_id)
            self._revision = self._read_revision()
            self._write_cache_best_effort()

    # ------------------------------------------------------------------ 读取 API
    def snapshot_entities(
        self,
    ) -> tuple[
        PowerSystem | None,
        dict[str, Location],
        dict[str, Faction],
        dict[str, Item],
        dict[str, Fact],
        dict[str, Character],
        dict[str, Scene],
    ]:
        """供 StateManager.commit() 做引用完整性校验的浅拷贝视图（避免扫盘）。"""
        with self._lock:
            return (
                self._power_system,
                dict(self._locations),
                dict(self._factions),
                dict(self._items),
                dict(self._facts),
                dict(self._characters),
                dict(self._scenes),
            )

    def snapshot_events_and_summaries(
        self,
    ) -> tuple[dict[int, EventChunk], dict[str, SummaryNode]]:
        with self._lock:
            return dict(self._event_chunks), dict(self._summaries)

    def snapshot_narrative(
        self,
    ) -> tuple[VolumeLibrary, dict[str, Commitment], dict[str, Thread]]:
        with self._lock:
            return (
                self._volumes.model_copy(deep=True),
                dict(self._commitments),
                dict(self._threads),
            )

    def get_world(self) -> World:
        with self._lock:
            if self._world is None:
                self._world = self._state.load_world()
            return self._world.model_copy(deep=True)

    def get_power_system(self) -> PowerSystem | None:
        with self._lock:
            return (
                self._power_system.model_copy(deep=True)
                if self._power_system is not None
                else None
            )

    def get_character(self, character_id: str) -> Character:
        with self._lock:
            char = self._characters.get(character_id)
            if char is None:
                raise FileNotFoundError(f"角色不存在：{character_id}")
            return char.model_copy(deep=True)

    def get_scene(self, scene_id: str) -> Scene:
        with self._lock:
            scene = self._scenes.get(scene_id)
            if scene is None:
                raise FileNotFoundError(f"场景不存在：{scene_id}")
            return scene.model_copy(deep=True)

    def get_location(self, location_id: str) -> Location:
        with self._lock:
            loc = self._locations.get(location_id)
            if loc is None:
                raise FileNotFoundError(f"地点不存在：{location_id}")
            return loc.model_copy(deep=True)

    def get_faction(self, faction_id: str) -> Faction:
        with self._lock:
            fac = self._factions.get(faction_id)
            if fac is None:
                raise FileNotFoundError(f"势力不存在：{faction_id}")
            return fac.model_copy(deep=True)

    def get_item(self, item_id: str) -> Item:
        with self._lock:
            item = self._items.get(item_id)
            if item is None:
                raise FileNotFoundError(f"物品不存在：{item_id}")
            return item.model_copy(deep=True)

    def list_characters(self) -> list[Character]:
        with self._lock:
            return [
                self._characters[cid].model_copy(deep=True)
                for cid in sorted(self._characters)
            ]

    def get_characters_map(self, character_ids: Iterable[str]) -> dict[str, Character]:
        with self._lock:
            return {
                cid: self._characters[cid].model_copy(deep=True)
                for cid in character_ids
                if cid in self._characters
            }

    def character_names(self) -> dict[str, str]:
        with self._lock:
            return {
                cid: char.immutable_core.name
                for cid, char in self._characters.items()
            }

    def list_scenes(self) -> list[Scene]:
        with self._lock:
            return [
                self._scenes[sid].model_copy(deep=True)
                for sid in sorted(self._scenes)
            ]

    def active_scenes(self) -> list[Scene]:
        with self._lock:
            return [
                self._scenes[sid].model_copy(deep=True)
                for sid in sorted(self.active_scene_ids)
                if sid in self._scenes
            ]

    def suspended_scenes(self) -> list[Scene]:
        with self._lock:
            return [
                self._scenes[sid].model_copy(deep=True)
                for sid in sorted(self.suspended_scene_ids)
                if sid in self._scenes
            ]

    def open_scenes(self) -> list[Scene]:
        with self._lock:
            open_ids = sorted(self.active_scene_ids | self.suspended_scene_ids)
            return [
                self._scenes[sid].model_copy(deep=True)
                for sid in open_ids
                if sid in self._scenes
            ]

    def open_scene_for_character(self, character_id: str) -> Scene | None:
        with self._lock:
            sid = self.open_scene_by_participant.get(character_id)
            if sid is None:
                return None
            scene = self._scenes.get(sid)
            if scene is None or scene.status not in {"ACTIVE", "SUSPENDED"}:
                return None
            return scene.model_copy(deep=True)

    def list_locations(self) -> list[Location]:
        with self._lock:
            return [
                self._locations[lid].model_copy(deep=True)
                for lid in sorted(self._locations)
            ]

    def list_factions(self) -> list[Faction]:
        with self._lock:
            return [
                self._factions[fid].model_copy(deep=True)
                for fid in sorted(self._factions)
            ]

    def list_items(self) -> list[Item]:
        with self._lock:
            return [
                self._items[iid].model_copy(deep=True)
                for iid in sorted(self._items)
            ]

    def get_fact(self, fact_id: str) -> Fact:
        with self._lock:
            fact = self._facts.get(fact_id)
            if fact is None:
                raise FileNotFoundError(f"事实不存在：{fact_id}")
            return fact.model_copy(deep=True)

    def list_facts(self) -> list[Fact]:
        with self._lock:
            return [
                self._facts[fid].model_copy(deep=True)
                for fid in sorted(self._facts)
            ]

    def facts_for_scene(self, scene_id: str) -> list[Fact]:
        with self._lock:
            ids = sorted(self.facts_by_scene.get(scene_id, ()))
            return [
                self._facts[fid].model_copy(deep=True)
                for fid in ids
                if fid in self._facts
            ]

    def facts_for_subjects(self, subject_ids: Iterable[str]) -> list[Fact]:
        with self._lock:
            matched: set[str] = set()
            for sid in subject_ids:
                matched.update(self.facts_by_subject.get(sid, ()))
            return [
                self._facts[fid].model_copy(deep=True)
                for fid in sorted(matched)
                if fid in self._facts
            ]

    def critical_facts(self) -> list[Fact]:
        with self._lock:
            return [
                self._facts[fid].model_copy(deep=True)
                for fid in sorted(self.critical_fact_ids)
                if fid in self._facts
            ]

    def public_facts(self) -> list[Fact]:
        with self._lock:
            return [
                self._facts[fid].model_copy(deep=True)
                for fid in sorted(self.public_fact_ids)
                if fid in self._facts
            ]

    def scenes_of_participant(self, character_id: str) -> list[Scene]:
        with self._lock:
            ids = sorted(self.scenes_by_participant.get(character_id, ()))
            return [
                self._scenes[sid].model_copy(deep=True)
                for sid in ids
                if sid in self._scenes
            ]

    def list_disguised_characters(self) -> list[Character]:
        with self._lock:
            return [
                self._characters[cid].model_copy(deep=True)
                for cid in sorted(self.disguised_character_ids)
                if cid in self._characters
            ]

    def list_event_chunks(self) -> list[EventChunk]:
        with self._lock:
            return [
                self._event_chunks[idx].model_copy(deep=True)
                for idx in sorted(self._event_chunks)
            ]

    def latest_event_chunk(self) -> EventChunk | None:
        with self._lock:
            if not self._event_chunks:
                return None
            max_idx = max(self._event_chunks)
            return self._event_chunks[max_idx].model_copy(deep=True)

    def get_event(self, event_id: str) -> WorldEvent:
        with self._lock:
            event = self._events.get(event_id)
            if event is None:
                raise FileNotFoundError(f"事件不存在：{event_id}")
            return event.model_copy(deep=True)

    def list_events(
        self,
        *,
        participant_id: str | None = None,
        entity_id: str | None = None,
        location_id: str | None = None,
        kind: str | None = None,
        day_from: int | None = None,
        day_to: int | None = None,
    ) -> list[WorldEvent]:
        with self._lock:
            candidate_ids: set[str] | None = None
            for subset in (
                (
                    self.events_by_participant.get(participant_id, set())
                    if participant_id
                    else None
                ),
                self.events_by_entity.get(entity_id, set())
                if entity_id
                else None,
                (
                    self.events_by_location.get(location_id, set())
                    if location_id
                    else None
                ),
            ):
                if subset is None:
                    continue
                candidate_ids = (
                    set(subset)
                    if candidate_ids is None
                    else candidate_ids & subset
                )

            result: list[WorldEvent] = []
            for event_id in self._event_order:
                if candidate_ids is not None and event_id not in candidate_ids:
                    continue
                event = self._events[event_id]
                if kind is not None and event.kind != kind:
                    continue
                if day_from is not None and event.day < day_from:
                    continue
                if day_to is not None and event.day > day_to:
                    continue
                result.append(event.model_copy(deep=True))
            return result

    def events_for_entities(
        self, entity_ids: Iterable[str], *, copy: bool = True
    ) -> list[WorldEvent]:
        with self._lock:
            matched: set[str] = set()
            for eid in entity_ids:
                matched.update(self.events_by_entity.get(eid, ()))
            if not matched:
                return []
            if copy:
                return [
                    self._events[eid].model_copy(deep=True)
                    for eid in self._event_order
                    if eid in matched and eid in self._events
                ]
            return [
                self._events[eid]
                for eid in self._event_order
                if eid in matched and eid in self._events
            ]

    def events_for_participant(self, character_id: str) -> list[WorldEvent]:
        with self._lock:
            matched = self.events_by_participant.get(character_id, ())
            return [
                self._events[eid].model_copy(deep=True)
                for eid in self._event_order
                if eid in matched and eid in self._events
            ]

    def list_summaries(
        self, character_id: str | None = None
    ) -> list[SummaryNode]:
        with self._lock:
            if character_id is not None:
                ids = sorted(self.summaries_by_character.get(character_id, ()))
                return [
                    self._summaries[sid].model_copy(deep=True)
                    for sid in ids
                    if sid in self._summaries
                ]
            return [
                self._summaries[sid].model_copy(deep=True)
                for sid in sorted(self._summaries)
            ]

    def get_proposal(self, proposal_id: str) -> Proposal:
        with self._lock:
            proposal = self._proposals.get(proposal_id)
            if proposal is None:
                raise FileNotFoundError(f"提案不存在：{proposal_id}")
            return proposal.model_copy(deep=True)

    def list_proposals(
        self,
        *,
        status: ProposalStatus | None = None,
        kind: ProposalKind | None = None,
        source_scene_id: str | None = None,
    ) -> list[Proposal]:
        with self._lock:
            if status is not None:
                ids = self.proposals_by_status.get(status, set())
                candidates = [
                    self._proposals[pid]
                    for pid in ids
                    if pid in self._proposals
                ]
            else:
                candidates = list(self._proposals.values())
            result: list[Proposal] = []
            for item in candidates:
                if kind is not None and item.kind != kind:
                    continue
                if (
                    source_scene_id is not None
                    and item.source_scene_id != source_scene_id
                ):
                    continue
                result.append(item.model_copy(deep=True))
            result.sort(
                key=lambda item: (
                    0 if item.status == "pending" else 1,
                    -item.created_day,
                    item.id,
                )
            )
            return result

    def get_volumes(self) -> VolumeLibrary:
        with self._lock:
            return self._volumes.model_copy(deep=True)

    def list_volumes(self) -> list[Volume]:
        with self._lock:
            return [vol.model_copy(deep=True) for vol in self._volumes.volumes]

    def volume_for_arc(self, arc_id: str) -> str | None:
        with self._lock:
            return self.arc_to_volume.get(arc_id)

    def list_summaries_for_arc(self, arc_id: str) -> list[SummaryNode]:
        with self._lock:
            ids = sorted(self.summaries_by_arc.get(arc_id, ()))
            return [
                self._summaries[sid].model_copy(deep=True)
                for sid in ids
                if sid in self._summaries
            ]

    def list_summaries_for_volume(self, volume_id: str) -> list[SummaryNode]:
        with self._lock:
            ids = sorted(self.summaries_by_volume.get(volume_id, ()))
            return [
                self._summaries[sid].model_copy(deep=True)
                for sid in ids
                if sid in self._summaries
            ]

    def get_commitment(self, commitment_id: str) -> Commitment:
        with self._lock:
            cmt = self._commitments.get(commitment_id)
            if cmt is None:
                raise FileNotFoundError(f"世界级约定不存在：{commitment_id}")
            return cmt.model_copy(deep=True)

    def list_commitments(
        self,
        *,
        status: CommitmentStatus | None = None,
    ) -> list[Commitment]:
        with self._lock:
            if status is not None:
                ids = self.commitments_by_status.get(status, set())
                items = [
                    self._commitments[cid]
                    for cid in ids
                    if cid in self._commitments
                ]
            else:
                items = list(self._commitments.values())
            result = [item.model_copy(deep=True) for item in items]
            result.sort(key=lambda item: (item.deadline_day, item.id))
            return result

    def get_thread(self, thread_id: str) -> Thread:
        with self._lock:
            thr = self._threads.get(thread_id)
            if thr is None:
                raise FileNotFoundError(f"伏笔不存在：{thread_id}")
            return thr.model_copy(deep=True)

    def list_threads(
        self,
        *,
        status: ThreadStatus | None = None,
        arc_id: str | None = None,
    ) -> list[Thread]:
        with self._lock:
            if status is not None:
                ids = self.threads_by_status.get(status, set())
                items = [
                    self._threads[tid]
                    for tid in ids
                    if tid in self._threads
                ]
            elif arc_id is not None:
                ids = self.threads_by_arc.get(arc_id, set())
                items = [
                    self._threads[tid]
                    for tid in ids
                    if tid in self._threads
                ]
            else:
                items = list(self._threads.values())
            result: list[Thread] = []
            for item in items:
                if arc_id is not None and item.arc_id != arc_id:
                    continue
                if status is not None and item.status != status:
                    continue
                result.append(item.model_copy(deep=True))
            result.sort(key=lambda item: item.id)
            return result

    def character_last_active_day(self, character_id: str) -> int:
        with self._lock:
            event_ids = self.events_by_participant.get(character_id, ())
            best = 0
            for eid in event_ids:
                evt = self._events.get(eid)
                if evt is not None and evt.day > best:
                    best = evt.day
            return best

    def character_scene_appearances(self, character_id: str) -> int:
        with self._lock:
            return len(self.scenes_by_participant.get(character_id, ()))

    # ------------------------------------------------------------------ 索引查询
    def characters_at_location(self, location_id: str) -> list[Character]:
        with self._lock:
            ids = sorted(self.characters_by_location.get(location_id, ()))
            return [self._characters[cid].model_copy(deep=True) for cid in ids]

    def characters_in_faction(self, faction_id: str) -> list[Character]:
        with self._lock:
            ids = sorted(self.characters_by_faction.get(faction_id, ()))
            return [self._characters[cid].model_copy(deep=True) for cid in ids]

    def characters_with_tier(self, tier_level: CharacterTier) -> list[Character]:
        with self._lock:
            ids = sorted(self.characters_by_tier.get(tier_level, ()))
            return [self._characters[cid].model_copy(deep=True) for cid in ids]

    def items_held_by(self, character_id: str) -> list[Item]:
        with self._lock:
            ids = sorted(self.items_by_holder.get(character_id, ()))
            return [self._items[iid].model_copy(deep=True) for iid in ids]

    def items_at_location(self, location_id: str) -> list[Item]:
        with self._lock:
            ids = sorted(self.items_by_location.get(location_id, ()))
            return [self._items[iid].model_copy(deep=True) for iid in ids]

    def child_locations(self, parent_id: str | None) -> list[Location]:
        with self._lock:
            ids = sorted(self.location_children.get(parent_id, ()))
            return [self._locations[lid].model_copy(deep=True) for lid in ids]

    def ancestor_locations(self, location_id: str) -> list[Location]:
        with self._lock:
            ids = self.location_ancestors.get(location_id, ())
            return [
                self._locations[lid].model_copy(deep=True)
                for lid in ids
                if lid in self._locations
            ]

    def factions_of_character(self, character_id: str) -> list[Faction]:
        with self._lock:
            ids = sorted(self.faction_by_member.get(character_id, ()))
            return [self._factions[fid].model_copy(deep=True) for fid in ids]

    def entities_with_tag(self, tag: str) -> set[str]:
        with self._lock:
            return set(self.entities_by_tag.get(tag, ()))

    def find_entities_by_name(self, name: str) -> set[str]:
        normalized = normalize_secret_text(name)
        with self._lock:
            return set(self.name_to_entity_ids.get(normalized, ()))

    def paginate_characters(
        self,
        *,
        tier: CharacterTier | None = None,
        location_id: str | None = None,
        faction_id: str | None = None,
        q: str | None = None,
        cursor: str | None = None,
        limit: int = 50,
    ) -> CharacterPageResponse:
        with self._lock:
            candidate_ids: set[str] | None = None
            for subset in (
                self.characters_by_tier.get(tier, set()) if tier else None,
                (
                    self.characters_by_location.get(location_id, set())
                    if location_id
                    else None
                ),
                (
                    self.characters_by_faction.get(faction_id, set())
                    if faction_id
                    else None
                ),
            ):
                if subset is None:
                    continue
                candidate_ids = (
                    set(subset)
                    if candidate_ids is None
                    else candidate_ids & subset
                )

            ordered = sorted(
                candidate_ids
                if candidate_ids is not None
                else self._characters.keys()
            )
            query = (q or "").strip().lower()
            filtered: list[Character] = []
            for cid in ordered:
                char = self._characters[cid]
                if query:
                    haystack = " ".join(
                        [
                            char.id,
                            char.immutable_core.name,
                            char.evolving_profile.identity,
                            char.progression.tier,
                            char.location,
                        ]
                    ).lower()
                    if query not in haystack:
                        continue
                filtered.append(char)

            total = len(filtered)
            start = 0
            if cursor is not None and cursor.strip():
                # cursor 为上一页最后一条的 character_id
                for idx, char in enumerate(filtered):
                    if char.id > cursor:
                        start = idx
                        break
                else:
                    start = total

            page = filtered[start : start + limit]
            next_cursor = (
                page[-1].id if (start + len(page)) < total and page else None
            )
            return CharacterPageResponse(
                items=[char.model_copy(deep=True) for char in page],
                total=total,
                next_cursor=next_cursor,
            )

    # ------------------------------------------------------------------ 快速安检索引
    def all_scene_hidden_names(self) -> list[str]:
        with self._lock:
            seen: set[str] = set()
            result: list[str] = []
            for names in self._scene_hidden_names.values():
                for name in names:
                    if name not in seen:
                        seen.add(name)
                        result.append(name)
            return result

    def all_scene_hidden_truth_phrases(self) -> list[str]:
        with self._lock:
            seen: set[str] = set()
            result: list[str] = []
            for phrases in self._scene_hidden_truth_phrases.values():
                for phrase in phrases:
                    if phrase not in seen:
                        seen.add(phrase)
                        result.append(phrase)
            return result

    def all_scene_secret_phrases(
        self,
        *,
        exclude_scene_id: str | None = None,
    ) -> list[str]:
        with self._lock:
            seen: set[str] = set()
            result: list[str] = []
            for scene_id, phrases in self._scene_secret_phrases.items():
                if scene_id == exclude_scene_id:
                    continue
                for phrase in phrases:
                    if phrase not in seen:
                        seen.add(phrase)
                        result.append(phrase)
            return result

    def all_other_private_thoughts(
        self,
        *,
        exclude_character_id: str | None = None,
    ) -> list[str]:
        with self._lock:
            seen: set[str] = set()
            result: list[str] = []
            if exclude_character_id is None:
                for thoughts in self._scene_all_thoughts.values():
                    for thought in thoughts:
                        if thought not in seen:
                            seen.add(thought)
                            result.append(thought)
                return result
            for by_char in self._scene_thoughts_by_char.values():
                for actor_id, thoughts in by_char.items():
                    if actor_id == exclude_character_id:
                        continue
                    for thought in thoughts:
                        if thought not in seen:
                            seen.add(thought)
                            result.append(thought)
            return result


def _encode_set_map(source: Mapping[str, set[str]]) -> dict[str, list[str]]:
    return {key: sorted(values) for key, values in source.items()}


def _decode_set_map(raw: Any) -> dict[str, set[str]]:
    if not isinstance(raw, dict):
        raise ValueError("index map must be a dict")
    return {
        str(key): {str(item) for item in values}
        for key, values in raw.items()
    }


def _unlink_silent(path: Path) -> None:
    with suppress(OSError):
        path.unlink()
