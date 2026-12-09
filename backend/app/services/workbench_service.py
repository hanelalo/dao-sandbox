"""V2.0 M24 大世界工作台聚合服务：统一搜索、双向引用、三类图谱与收件箱。"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

from app.core.secret_text import normalize_secret_text
from app.core.state_manager import StateManager
from app.schemas.character import CharacterTier
from app.schemas.workbench import (
    EntityReferenceItem,
    EntityReferencesResponse,
    FactionGraphEdge,
    FactionGraphNode,
    FactionGraphResponse,
    InboxHookItem,
    InboxResponse,
    LocationMapNode,
    LocationMapResponse,
    RelationGraphEdge,
    RelationGraphNode,
    RelationGraphResponse,
    SearchEntityKind,
    SearchHit,
    WorkbenchSearchResponse,
)
from app.services.errors import ResourceNotFoundError

if TYPE_CHECKING:
    from app.core.world_repository import WorldRepository


class WorkbenchService:
    """基于 WorldRepository 提供大世界工作台所需的全部只读索引与图谱查询。"""

    def __init__(
        self,
        *,
        state: StateManager,
        repo: WorldRepository | None = None,
    ) -> None:
        self._state = state
        self._repo = repo

    def search(
        self,
        *,
        q: str = "",
        kinds: Sequence[SearchEntityKind] | None = None,
        limit: int = 50,
    ) -> WorkbenchSearchResponse:
        query = q.strip()
        norm_q = normalize_secret_text(query)
        target_kinds = set(
            kinds
            or ("character", "location", "faction", "item", "fact", "event")
        )
        hits: list[SearchHit] = []

        def matches(*texts: str) -> bool:
            if not query:
                return True
            lower_q = query.lower()
            for raw in texts:
                if not raw:
                    continue
                if lower_q in raw.lower():
                    return True
                if norm_q and norm_q in normalize_secret_text(raw):
                    return True
            return False

        if "character" in target_kinds:
            chars = (
                self._repo.list_characters()
                if self._repo is not None
                else self._state.list_characters()
            )
            for char in chars:
                if not matches(
                    char.immutable_core.name,
                    char.evolving_profile.identity,
                    char.location,
                    char.progression.tier,
                    *(p.display_name for p in char.personas),
                ):
                    continue
                hits.append(
                    SearchHit(
                        kind="character",
                        id=char.id,
                        title=char.immutable_core.name,
                        subtitle=(
                            f"{char.tier_level} · {char.progression.tier} · "
                            f"{char.location}"
                        ),
                        tags=[char.tier_level],
                        extra={
                            "alive": char.status.alive,
                            "location_id": char.location_id,
                        },
                    )
                )

        if "location" in target_kinds:
            locs = (
                self._repo.list_locations()
                if self._repo is not None
                else self._state.list_locations()
            )
            for loc in locs:
                if not matches(loc.name, loc.description, *loc.tags):
                    continue
                hits.append(
                    SearchHit(
                        kind="location",
                        id=loc.id,
                        title=loc.name,
                        subtitle=f"{loc.kind} · 危险度 {loc.danger_level}",
                        tags=list(loc.tags),
                    )
                )

        if "faction" in target_kinds:
            facs = (
                self._repo.list_factions()
                if self._repo is not None
                else self._state.list_factions()
            )
            for fac in facs:
                if not matches(fac.name, fac.description, *fac.tags):
                    continue
                hits.append(
                    SearchHit(
                        kind="faction",
                        id=fac.id,
                        title=fac.name,
                        subtitle=(
                            f"规模 {fac.strength.size_level} · "
                            f"成员 {len(fac.members)}"
                        ),
                        tags=list(fac.tags),
                    )
                )

        if "item" in target_kinds:
            items = (
                self._repo.list_items()
                if self._repo is not None
                else self._state.list_items()
            )
            for item in items:
                if not matches(
                    item.name,
                    item.public_description,
                    item.grade or "",
                    *item.effects,
                ):
                    continue
                hits.append(
                    SearchHit(
                        kind="item",
                        id=item.id,
                        title=item.name,
                        subtitle=(
                            f"{item.kind} · "
                            f"{'唯一' if item.unique else '常规'}"
                        ),
                        tags=[item.kind],
                    )
                )

        if "fact" in target_kinds:
            facts = (
                self._repo.list_facts()
                if self._repo is not None
                else self._state.list_facts()
            )
            for fact in facts:
                if not matches(fact.content, *fact.keywords):
                    continue
                hits.append(
                    SearchHit(
                        kind="fact",
                        id=fact.id,
                        title=fact.content[:48],
                        subtitle=(
                            f"{fact.secrecy} · "
                            f"{'critical' if fact.critical else 'normal'}"
                        ),
                        tags=[fact.secrecy],
                    )
                )

        if "event" in target_kinds:
            events = (
                self._repo.list_events()
                if self._repo is not None
                else self._state.list_events()
            )
            for evt in reversed(events):
                if not matches(evt.summary, evt.kind):
                    continue
                hits.append(
                    SearchHit(
                        kind="event",
                        id=evt.id,
                        title=f"第{evt.day}天 · {evt.summary[:44]}",
                        subtitle=f"{evt.kind} · 重要度 {evt.importance}",
                        tags=[evt.kind],
                    )
                )
                if len(hits) >= limit * 2:
                    break

        total = len(hits)
        return WorkbenchSearchResponse(
            query=query,
            total=total,
            hits=hits[:limit],
        )

    def entity_references(
        self, kind: SearchEntityKind, entity_id: str
    ) -> EntityReferencesResponse:
        refs: list[EntityReferenceItem] = []
        title = entity_id
        summary = ""

        chars = {
            c.id: c
            for c in (
                self._repo.list_characters()
                if self._repo is not None
                else self._state.list_characters()
            )
        }
        locs = {
            loc.id: loc
            for loc in (
                self._repo.list_locations()
                if self._repo is not None
                else self._state.list_locations()
            )
        }
        facs = {
            f.id: f
            for f in (
                self._repo.list_factions()
                if self._repo is not None
                else self._state.list_factions()
            )
        }
        items = {
            it.id: it
            for it in (
                self._repo.list_items()
                if self._repo is not None
                else self._state.list_items()
            )
        }
        facts = {
            fa.id: fa
            for fa in (
                self._repo.list_facts()
                if self._repo is not None
                else self._state.list_facts()
            )
        }
        scenes = (
            self._repo.list_scenes()
            if self._repo is not None
            else self._state.list_scenes()
        )
        events = (
            self._repo.events_for_entities([entity_id])
            if self._repo is not None
            else [
                e
                for e in self._state.list_events()
                if entity_id in e.entity_tags
                or entity_id in e.participant_ids
                or e.location_id == entity_id
                or entity_id in e.fact_ids
            ]
        )

        if kind == "character":
            char = chars.get(entity_id)
            if char is None:
                raise ResourceNotFoundError(f"角色不存在：{entity_id}")
            title = char.immutable_core.name
            summary = f"{char.evolving_profile.identity} · {char.progression.tier}"
            if char.location_id and char.location_id in locs:
                refs.append(
                    EntityReferenceItem(
                        kind="location",
                        id=char.location_id,
                        title=locs[char.location_id].name,
                        relation="当前所在地",
                    )
                )
            for item_id in char.item_ids:
                if item_id in items:
                    refs.append(
                        EntityReferenceItem(
                            kind="item",
                            id=item_id,
                            title=items[item_id].name,
                            relation="持有物品",
                        )
                    )
            for fac in facs.values():
                for member in fac.members:
                    if member.character_id == entity_id:
                        refs.append(
                            EntityReferenceItem(
                                kind="faction",
                                id=fac.id,
                                title=fac.name,
                                relation=f"所属势力（{member.rank}）",
                            )
                        )
            for fact in facts.values():
                if entity_id in fact.subject_ids:
                    refs.append(
                        EntityReferenceItem(
                            kind="fact",
                            id=fact.id,
                            title=fact.content[:40],
                            relation="涉及秘密/事实",
                        )
                    )
                elif entity_id in fact.known_by:
                    refs.append(
                        EntityReferenceItem(
                            kind="fact",
                            id=fact.id,
                            title=fact.content[:40],
                            relation="知晓该事实",
                        )
                    )
        elif kind == "location":
            loc = locs.get(entity_id)
            if loc is None:
                raise ResourceNotFoundError(f"地点不存在：{entity_id}")
            title = loc.name
            summary = loc.description
            if loc.controlled_by and loc.controlled_by in facs:
                refs.append(
                    EntityReferenceItem(
                        kind="faction",
                        id=loc.controlled_by,
                        title=facs[loc.controlled_by].name,
                        relation="控制势力",
                    )
                )
            for child in locs.values():
                if child.parent_id == entity_id:
                    refs.append(
                        EntityReferenceItem(
                            kind="location",
                            id=child.id,
                            title=child.name,
                            relation="下辖地点",
                        )
                    )
            for char in chars.values():
                if char.location_id == entity_id:
                    refs.append(
                        EntityReferenceItem(
                            kind="character",
                            id=char.id,
                            title=char.immutable_core.name,
                            relation="驻留角色",
                        )
                    )
            for item in items.values():
                if item.location_id == entity_id:
                    refs.append(
                        EntityReferenceItem(
                            kind="item",
                            id=item.id,
                            title=item.name,
                            relation="存放于此",
                        )
                    )
        elif kind == "faction":
            target_fac = facs.get(entity_id)
            if target_fac is None:
                raise ResourceNotFoundError(f"势力不存在：{entity_id}")
            title = target_fac.name
            summary = target_fac.description
            if target_fac.hq_location_id and target_fac.hq_location_id in locs:
                refs.append(
                    EntityReferenceItem(
                        kind="location",
                        id=target_fac.hq_location_id,
                        title=locs[target_fac.hq_location_id].name,
                        relation="势力总部",
                    )
                )
            for member in target_fac.members:
                if member.character_id in chars:
                    refs.append(
                        EntityReferenceItem(
                            kind="character",
                            id=member.character_id,
                            title=chars[member.character_id].immutable_core.name,
                            relation=f"成员 · {member.rank}",
                        )
                    )
            for other_id, rel in target_fac.relations.items():
                if other_id in facs:
                    refs.append(
                        EntityReferenceItem(
                            kind="faction",
                            id=other_id,
                            title=facs[other_id].name,
                            relation=f"外交：{rel}",
                        )
                    )
        elif kind == "item":
            target_item = items.get(entity_id)
            if target_item is None:
                raise ResourceNotFoundError(f"物品不存在：{entity_id}")
            title = target_item.name
            summary = target_item.public_description
            if (
                target_item.holder_character_id
                and target_item.holder_character_id in chars
            ):
                refs.append(
                    EntityReferenceItem(
                        kind="character",
                        id=target_item.holder_character_id,
                        title=chars[
                            target_item.holder_character_id
                        ].immutable_core.name,
                        relation="当前持有者",
                    )
                )
            if target_item.location_id and target_item.location_id in locs:
                refs.append(
                    EntityReferenceItem(
                        kind="location",
                        id=target_item.location_id,
                        title=locs[target_item.location_id].name,
                        relation="当前所在地",
                    )
                )
            for fact in facts.values():
                if entity_id in fact.subject_ids:
                    refs.append(
                        EntityReferenceItem(
                            kind="fact",
                            id=fact.id,
                            title=fact.content[:40],
                            relation="关联秘密",
                        )
                    )
        elif kind == "fact":
            target_fact = facts.get(entity_id)
            if target_fact is None:
                raise ResourceNotFoundError(f"事实不存在：{entity_id}")
            title = target_fact.content
            summary = (
                f"{target_fact.secrecy} · 知晓人数 {len(target_fact.known_by)}"
            )
            for sid in target_fact.subject_ids:
                if sid in chars:
                    refs.append(
                        EntityReferenceItem(
                            kind="character",
                            id=sid,
                            title=chars[sid].immutable_core.name,
                            relation="事实主体",
                        )
                    )
                elif sid in facs:
                    refs.append(
                        EntityReferenceItem(
                            kind="faction",
                            id=sid,
                            title=facs[sid].name,
                            relation="事实主体",
                        )
                    )
                elif sid in items:
                    refs.append(
                        EntityReferenceItem(
                            kind="item",
                            id=sid,
                            title=items[sid].name,
                            relation="事实主体",
                        )
                    )
                elif sid in locs:
                    refs.append(
                        EntityReferenceItem(
                            kind="location",
                            id=sid,
                            title=locs[sid].name,
                            relation="事实主体",
                        )
                    )
            for cid in target_fact.known_by:
                if cid in chars:
                    refs.append(
                        EntityReferenceItem(
                            kind="character",
                            id=cid,
                            title=chars[cid].immutable_core.name,
                            relation="知晓角色",
                        )
                    )
        else:
            if self._repo is not None:
                try:
                    target_evt = self._repo.get_event(entity_id)
                except FileNotFoundError as exc:
                    raise ResourceNotFoundError(
                        f"事件不存在：{entity_id}"
                    ) from exc
            else:
                found_evt = next(
                    (e for e in self._state.list_events() if e.id == entity_id),
                    None,
                )
                if found_evt is None:
                    raise ResourceNotFoundError(f"事件不存在：{entity_id}")
                target_evt = found_evt
            title = target_evt.summary
            summary = f"第 {target_evt.day} 天 · {target_evt.kind}"
            for pid in target_evt.participant_ids:
                if pid in chars:
                    refs.append(
                        EntityReferenceItem(
                            kind="character",
                            id=pid,
                            title=chars[pid].immutable_core.name,
                            relation="参与角色",
                        )
                    )

        for sc in scenes:
            if (
                entity_id in sc.participants
                or sc.location_id == entity_id
                or sc.scene_id == entity_id
            ):
                refs.append(
                    EntityReferenceItem(
                        kind="scene",
                        id=sc.scene_id,
                        title=f"{sc.location}（{sc.status}）",
                        relation="关联场景",
                    )
                )
        for evt in events[-10:]:
            if kind == "event" and evt.id == entity_id:
                continue
            refs.append(
                EntityReferenceItem(
                    kind="event",
                    id=evt.id,
                    title=f"第{evt.day}天 · {evt.summary[:36]}",
                    relation="关联历史事件",
                )
            )
        return EntityReferencesResponse(
            kind=kind,
            id=entity_id,
            title=title,
            summary=summary,
            references=refs,
        )

    def relation_graph(
        self,
        *,
        faction_id: str | None = None,
        location_id: str | None = None,
        arc_id: str | None = None,
        tier: CharacterTier | None = None,
        q: str | None = None,
        limit: int = 80,
    ) -> RelationGraphResponse:
        chars = (
            self._repo.list_characters()
            if self._repo is not None
            else self._state.list_characters()
        )
        power_system = (
            self._repo.get_power_system()
            if self._repo is not None
            else self._state.load_power_system()
        )

        arc_participants: set[str] | None = None
        if arc_id is not None:
            arc_participants = set()
            scenes = (
                self._repo.list_scenes()
                if self._repo is not None
                else self._state.list_scenes()
            )
            for sc in scenes:
                if sc.arc_id == arc_id:
                    arc_participants.update(sc.participants)

        location_scope: set[str] | None = None
        if location_id is not None:
            location_scope = {location_id}
            if self._repo is not None:
                queue = [location_id]
                while queue:
                    cur = queue.pop(0)
                    for child in self._repo.child_locations(cur):
                        if child.id not in location_scope:
                            location_scope.add(child.id)
                            queue.append(child.id)

        query = (q or "").strip().lower()
        tier_rank = {"protagonist": 0, "major": 1, "minor": 2, "extra": 3}

        matched = []
        for char in chars:
            if faction_id is not None and faction_id not in char.faction_ids:
                continue
            if location_scope is not None and (
                char.location_id is None
                or char.location_id not in location_scope
            ):
                continue
            if arc_participants is not None and char.id not in arc_participants:
                continue
            if tier is not None and char.tier_level != tier:
                continue
            if query and query not in char.immutable_core.name.lower():
                continue
            matched.append(char)

        matched.sort(
            key=lambda c: (
                tier_rank.get(c.tier_level, 9),
                -len(c.relationships),
                c.id,
            )
        )
        total = len(matched)
        truncated = total > limit
        selected = matched[:limit]
        selected_ids = {c.id for c in selected}

        nodes: list[RelationGraphNode] = []
        edges: list[RelationGraphEdge] = []
        for char in selected:
            realm_label = (
                power_system.format_realm_label(
                    char.progression.realm_id, char.progression.stage_index
                )
                if power_system is not None
                and char.progression.realm_id is not None
                else char.progression.tier
            )
            nodes.append(
                RelationGraphNode(
                    id=char.id,
                    name=char.immutable_core.name,
                    tier_level=char.tier_level,
                    realm_label=realm_label,
                    location_id=char.location_id,
                    location_name=char.location,
                    faction_ids=list(char.faction_ids),
                    alive=char.status.alive,
                    accent_color=(
                        char.visual.accent_color if char.visual else None
                    ),
                    seal_text=char.visual.seal_text if char.visual else None,
                    avatar_file=(
                        char.visual.avatar_file if char.visual else None
                    ),
                )
            )
            for target_id, rel in char.relationships.items():
                if target_id not in selected_ids:
                    continue
                acq = char.acquaintances.get(target_id)
                edges.append(
                    RelationGraphEdge(
                        source=char.id,
                        target=target_id,
                        trust=rel.trust,
                        impression=rel.impression,
                        knows_true_identity=(
                            acq.knows_true_identity if acq is not None else True
                        ),
                    )
                )

        return RelationGraphResponse(
            nodes=nodes,
            edges=edges,
            total_matching_characters=total,
            truncated=truncated,
        )

    def faction_graph(self) -> FactionGraphResponse:
        factions = (
            self._repo.list_factions()
            if self._repo is not None
            else self._state.list_factions()
        )
        locations = {
            loc.id: loc.name
            for loc in (
                self._repo.list_locations()
                if self._repo is not None
                else self._state.list_locations()
            )
        }
        power_system = (
            self._repo.get_power_system()
            if self._repo is not None
            else self._state.load_power_system()
        )
        realm_names = (
            {r.id: r.name for r in power_system.realms}
            if power_system is not None
            else {}
        )
        fac_ids = {fac.id for fac in factions}

        nodes: list[FactionGraphNode] = []
        edges: list[FactionGraphEdge] = []
        for fac in factions:
            top_realm = (
                realm_names.get(fac.strength.top_realm_id)
                if fac.strength.top_realm_id
                else None
            )
            nodes.append(
                FactionGraphNode(
                    id=fac.id,
                    name=fac.name,
                    description=fac.description,
                    size_level=fac.strength.size_level,
                    top_realm_name=top_realm,
                    member_count=len(fac.members),
                    hq_location_id=fac.hq_location_id,
                    hq_location_name=(
                        locations.get(fac.hq_location_id)
                        if fac.hq_location_id
                        else None
                    ),
                )
            )
            for target_id, relation in fac.relations.items():
                if target_id in fac_ids:
                    edges.append(
                        FactionGraphEdge(
                            source=fac.id,
                            target=target_id,
                            relation=relation,
                        )
                    )
        return FactionGraphResponse(nodes=nodes, edges=edges)

    def location_map(self) -> LocationMapResponse:
        locations = (
            self._repo.list_locations()
            if self._repo is not None
            else self._state.list_locations()
        )
        factions = {
            fac.id: fac.name
            for fac in (
                self._repo.list_factions()
                if self._repo is not None
                else self._state.list_factions()
            )
        }
        chars = (
            self._repo.list_characters()
            if self._repo is not None
            else self._state.list_characters()
        )
        items = (
            self._repo.list_items()
            if self._repo is not None
            else self._state.list_items()
        )

        chars_by_loc: dict[str, list[tuple[str, str]]] = {}
        for char in chars:
            if char.location_id:
                chars_by_loc.setdefault(char.location_id, []).append(
                    (char.id, char.immutable_core.name)
                )
        items_by_loc: dict[str, int] = {}
        for item in items:
            if item.location_id:
                items_by_loc[item.location_id] = (
                    items_by_loc.get(item.location_id, 0) + 1
                )

        nodes = [
            LocationMapNode(
                id=loc.id,
                name=loc.name,
                kind=loc.kind,
                parent_id=loc.parent_id,
                description=loc.description,
                danger_level=loc.danger_level,
                controlled_by=loc.controlled_by,
                controlled_by_name=(
                    factions.get(loc.controlled_by)
                    if loc.controlled_by
                    else None
                ),
                adjacent=dict(loc.adjacent),
                character_ids=[cid for cid, _ in chars_by_loc.get(loc.id, ())],
                character_names=[
                    cname for _, cname in chars_by_loc.get(loc.id, ())
                ],
                item_count=items_by_loc.get(loc.id, 0),
                tags=list(loc.tags),
            )
            for loc in locations
        ]
        return LocationMapResponse(locations=nodes)

    def inbox(self) -> InboxResponse:
        pending_proposals = (
            self._repo.list_proposals(status="pending")
            if self._repo is not None
            else [
                p
                for p in self._state.list_proposals()
                if p.status == "pending"
            ]
        )
        timeline = self._state.load_timeline()
        hooks: list[InboxHookItem] = []
        for entry in reversed(timeline.entries):
            for hook in entry.conflict_hooks:
                hooks.append(
                    InboxHookItem(
                        entry_id=entry.id,
                        entry_day=entry.end_day,
                        hook=hook,
                    )
                )
        hooks.sort(key=lambda item: (-item.hook.priority, -item.entry_day))
        return InboxResponse(
            pending_proposals=pending_proposals,
            hooks=hooks,
        )
