"""V2.0 M24 AI 设定批量导入服务：分块抽取、去重合并、引用解析与单事务落盘。"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import TYPE_CHECKING

from app.config import Settings, get_settings
from app.core.context_builder import ContextBuilder
from app.core.llm_gateway import LLMGateway
from app.core.secret_text import normalize_secret_text
from app.core.state_manager import StateError, StateManager, StateWrites
from app.core.usage_tracker import OperationHandle, UsageTracker
from app.schemas.character import (
    Bottleneck,
    Character,
    CharacterStatus,
    CognitiveCard,
    EvolvingProfile,
    ImmutableCore,
    Progression,
    Relationship,
)
from app.schemas.entities import (
    Faction,
    FactionMember,
    FactionStrength,
    Item,
    Location,
)
from app.schemas.knowledge import Fact, Persona
from app.schemas.lore_import import (
    ImportCharacterItem,
    ImportCharacterRelItem,
    ImportChunkExtraction,
    ImportCommitRequest,
    ImportCommitResponse,
    ImportDraft,
    ImportExtractRequest,
    ImportExtractResponse,
    ImportFactionItem,
    ImportFactionMemberItem,
    ImportFactItem,
    ImportItemItem,
    ImportLocationItem,
)
from app.services.errors import InvalidOperationError
from app.services.history_service import HistoryService
from app.services.knowledge_service import KnowledgeService, split_fact_clauses
from app.services.scene_locks import SceneLocks

if TYPE_CHECKING:
    from app.core.world_repository import WorldRepository


def split_lore_chunks(raw_text: str, chunk_size: int = 4000) -> list[str]:
    """按段落或句读边界切分长设定文本，尽量保持每块不超过 chunk_size。"""
    text = raw_text.strip()
    if not text:
        return []
    if len(text) <= chunk_size:
        return [text]

    paragraphs = [p.strip() for p in text.split("\n") if p.strip()]
    chunks: list[str] = []
    buf = ""
    for para in paragraphs:
        if len(para) > chunk_size:
            if buf:
                chunks.append(buf)
                buf = ""
            start = 0
            while start < len(para):
                end = min(len(para), start + chunk_size)
                if end < len(para):
                    for sep in ("。", "；", "！", "？", ".", ";"):
                        cut = para.rfind(sep, start, end)
                        if cut > start + chunk_size // 2:
                            end = cut + 1
                            break
                part = para[start:end].strip()
                if part:
                    chunks.append(part)
                start = end
            continue
        candidate = f"{buf}\n{para}" if buf else para
        if len(candidate) <= chunk_size:
            buf = candidate
        else:
            if buf:
                chunks.append(buf)
            buf = para
    if buf:
        chunks.append(buf)
    return chunks


class ImportService:
    """长设定文本分块抽取、去重解析与单事务原子入库。"""

    def __init__(
        self,
        *,
        state: StateManager,
        locks: SceneLocks,
        context: ContextBuilder,
        gateway: LLMGateway,
        repo: WorldRepository | None = None,
        knowledge: KnowledgeService | None = None,
        usage: UsageTracker | None = None,
        history: HistoryService | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._state = state
        self._locks = locks
        self._context = context
        self._gateway = gateway
        self._repo = repo
        self._knowledge = knowledge or KnowledgeService(
            state=state, repo=repo, context=context
        )
        self._usage = usage
        self._history = history
        self._settings = settings or get_settings()

    # ------------------------------------------------------------------ 抽取与解析
    async def extract(
        self, request: ImportExtractRequest
    ) -> ImportExtractResponse:
        chunk_size = request.chunk_size or self._settings.import_chunk_chars
        chunks = split_lore_chunks(request.raw_text, chunk_size)
        if not chunks:
            raise InvalidOperationError("设定文本不能为空")
        if request.start_chunk_index >= len(chunks):
            raise InvalidOperationError(
                f"start_chunk_index={request.start_chunk_index} "
                f"超出总分块数 {len(chunks)}"
            )

        budget_limit = min(
            request.max_calls or self._settings.import_max_calls,
            self._settings.import_max_calls,
        )
        world = (
            self._repo.get_world()
            if self._repo is not None
            else self._state.load_world()
        )
        power_system = (
            self._repo.get_power_system()
            if self._repo is not None
            else self._state.load_power_system()
        )
        realm_names = (
            [r.name for r in power_system.realms]
            if power_system is not None
            else []
        )

        draft = (
            request.existing_draft.model_copy(deep=True)
            if request.existing_draft is not None
            else ImportDraft()
        )
        existing_names = self._collect_known_names(draft)

        handle: OperationHandle | None = None
        if self._usage is not None:
            handle = self._usage.start_operation("import_extract")

        calls_used = 0
        idx = request.start_chunk_index
        try:
            while idx < len(chunks) and calls_used < budget_limit:
                prompt = self._context.render(
                    "assist_import.j2",
                    chunk_index=idx,
                    total_chunks=len(chunks),
                    world_title=world.meta.title,
                    tone=world.meta.tone,
                    realm_names=realm_names,
                    existing_names=existing_names[:120],
                    chunk_text=chunks[idx],
                )
                extraction = await self._gateway.complete_structured(
                    [{"role": "user", "content": prompt}],
                    ImportChunkExtraction,
                    tier="fast",
                    temperature=0.3,
                    operation="import_extract",
                )
                calls_used += 1
                self._merge_extraction(draft, extraction)
                existing_names = self._collect_known_names(draft)
                idx += 1

            self._resolve_draft_references(draft)
            usage = (
                self._usage.summary_for(handle)
                if self._usage is not None and handle is not None
                else None
            )
        finally:
            if self._usage is not None and handle is not None:
                await self._usage.finish_operation(handle)

        return ImportExtractResponse(
            draft=draft,
            total_chunks=len(chunks),
            processed_chunks=idx,
            next_chunk_index=idx,
            completed=(idx >= len(chunks)),
            calls_used=calls_used,
            budget_limit=budget_limit,
            usage=usage,
        )

    # ------------------------------------------------------------------ 单事务落盘
    async def commit(
        self, request: ImportCommitRequest
    ) -> ImportCommitResponse:
        async with self._locks.write_lock():
            if self._history is not None:
                self._history.ensure_repo()

            world = (
                self._repo.get_world()
                if self._repo is not None
                else self._state.load_world()
            )
            existing_chars = {
                c.id: c.model_copy(deep=True)
                for c in (
                    self._repo.list_characters()
                    if self._repo is not None
                    else self._state.list_characters()
                )
            }
            existing_locs = {
                loc.id: loc.model_copy(deep=True)
                for loc in (
                    self._repo.list_locations()
                    if self._repo is not None
                    else self._state.list_locations()
                )
            }
            existing_facs = {
                f.id: f.model_copy(deep=True)
                for f in (
                    self._repo.list_factions()
                    if self._repo is not None
                    else self._state.list_factions()
                )
            }
            existing_items = {
                it.id: it.model_copy(deep=True)
                for it in (
                    self._repo.list_items()
                    if self._repo is not None
                    else self._state.list_items()
                )
            }
            power_system = (
                self._repo.get_power_system()
                if self._repo is not None
                else self._state.load_power_system()
            )
            realm_map = (
                {r.id: r for r in power_system.realms}
                if power_system is not None
                else {}
            )

            draft = request.draft.model_copy(deep=True)
            self._resolve_draft_references(draft)

            # 1. 解析哪些草稿 ID 实际会落盘，或映射到已有实体
            id_remap: dict[str, str] = {}
            reused_count = 0

            selected_locs: list[ImportLocationItem] = []
            for loc_item in draft.locations:
                if not loc_item.selected:
                    continue
                if loc_item.action == "reuse_existing" and loc_item.existing_id:
                    id_remap[loc_item.draft_id] = loc_item.existing_id
                    reused_count += 1
                    continue
                if loc_item.draft_id in existing_locs:
                    id_remap[loc_item.draft_id] = loc_item.draft_id
                    reused_count += 1
                    continue
                selected_locs.append(loc_item)

            selected_facs: list[ImportFactionItem] = []
            for fac_item in draft.factions:
                if not fac_item.selected:
                    continue
                if fac_item.action == "reuse_existing" and fac_item.existing_id:
                    id_remap[fac_item.draft_id] = fac_item.existing_id
                    reused_count += 1
                    continue
                if fac_item.draft_id in existing_facs:
                    id_remap[fac_item.draft_id] = fac_item.draft_id
                    reused_count += 1
                    continue
                selected_facs.append(fac_item)

            selected_chars: list[ImportCharacterItem] = []
            for char_item in draft.characters:
                if not char_item.selected:
                    continue
                if (
                    char_item.action == "reuse_existing"
                    and char_item.existing_id
                ):
                    id_remap[char_item.draft_id] = char_item.existing_id
                    reused_count += 1
                    continue
                if char_item.draft_id in existing_chars:
                    id_remap[char_item.draft_id] = char_item.draft_id
                    reused_count += 1
                    continue
                selected_chars.append(char_item)

            selected_items: list[ImportItemItem] = []
            for item_draft in draft.items:
                if not item_draft.selected:
                    continue
                if (
                    item_draft.action == "reuse_existing"
                    and item_draft.existing_id
                ):
                    id_remap[item_draft.draft_id] = item_draft.existing_id
                    reused_count += 1
                    continue
                if item_draft.draft_id in existing_items:
                    id_remap[item_draft.draft_id] = item_draft.draft_id
                    reused_count += 1
                    continue
                selected_items.append(item_draft)

            def map_id(raw_id: str | None) -> str | None:
                if raw_id is None:
                    return None
                return id_remap.get(raw_id, raw_id)

            new_loc_ids = {item.draft_id for item in selected_locs}
            new_fac_ids = {item.draft_id for item in selected_facs}
            new_char_ids = {item.draft_id for item in selected_chars}
            new_item_ids = {item.draft_id for item in selected_items}

            all_loc_ids = set(existing_locs) | new_loc_ids
            all_fac_ids = set(existing_facs) | new_fac_ids
            all_char_ids = set(existing_chars) | new_char_ids
            all_item_ids = set(existing_items) | new_item_ids

            # 2. 构造 Secret Facts（提前构造以便对公开字段做隔离安检）
            new_facts: list[Fact] = []
            all_known_subjects = (
                all_char_ids | all_loc_ids | all_fac_ids | all_item_ids
            )
            fallback_subject = (
                next(iter(sorted(all_known_subjects)), None)
            )
            for fact_item in draft.facts:
                if not fact_item.selected:
                    continue
                resolved_subjects = [
                    sid
                    for raw in fact_item.subject_ids
                    if (sid := map_id(raw)) in all_known_subjects
                ]
                if not resolved_subjects:
                    if fallback_subject is None:
                        continue
                    resolved_subjects = [fallback_subject]
                resolved_knowers = [
                    cid
                    for raw in fact_item.known_by
                    if (cid := map_id(raw)) in all_char_ids
                ]
                new_facts.append(
                    Fact(
                        id=f"fact_{uuid.uuid4().hex[:8]}",
                        content=fact_item.content,
                        subject_ids=list(dict.fromkeys(resolved_subjects)),
                        secrecy="secret",
                        known_by=list(dict.fromkeys(resolved_knowers)),
                        keywords=list(dict.fromkeys(fact_item.keywords)),
                        critical=fact_item.critical,
                    )
                )

            extra_secrets: list[str] = []
            for fact in new_facts:
                extra_secrets.extend(split_fact_clauses(fact.content))
                extra_secrets.extend(fact.keywords)

            # 3. 构造实体对象
            new_locations: list[Location] = []
            for loc_item in selected_locs:
                parent_id = map_id(loc_item.parent_id)
                if parent_id not in all_loc_ids or parent_id == loc_item.draft_id:
                    parent_id = None
                controlled_by = map_id(loc_item.controlled_by)
                if controlled_by not in all_fac_ids:
                    controlled_by = None
                adjacent = {
                    adj_id: days
                    for raw_adj, days in loc_item.adjacent.items()
                    if (adj_id := map_id(raw_adj)) in all_loc_ids
                    and adj_id != loc_item.draft_id
                    and days >= 1
                }
                self._assert_public_safe(
                    f"{loc_item.name} {loc_item.description}",
                    world=world,
                    extra_secrets=extra_secrets,
                    location=f"导入地点「{loc_item.name}」",
                )
                new_locations.append(
                    Location(
                        id=loc_item.draft_id,
                        name=loc_item.name,
                        kind=loc_item.kind,
                        parent_id=parent_id,
                        description=loc_item.description,
                        controlled_by=controlled_by,
                        adjacent=adjacent,
                        danger_level=loc_item.danger_level,
                        tags=list(loc_item.tags),
                    )
                )

            char_factions_map: dict[str, list[str]] = {
                cid: list(c.faction_ids) for cid, c in existing_chars.items()
            }
            for cid in new_char_ids:
                char_factions_map[cid] = []

            new_factions: list[Faction] = []
            for fac_item in selected_facs:
                hq_id = map_id(fac_item.hq_location_id)
                if hq_id not in all_loc_ids:
                    hq_id = None
                top_realm_id = (
                    fac_item.top_realm_id
                    if fac_item.top_realm_id in realm_map
                    else None
                )
                members: list[FactionMember] = []
                seen_members: set[str] = set()
                for m in fac_item.members:
                    cid = map_id(m.character_id)
                    if cid in all_char_ids and cid not in seen_members:
                        seen_members.add(cid)
                        members.append(
                            FactionMember(
                                character_id=cid,
                                rank=m.rank,
                                public=m.public,
                            )
                        )
                        if fac_item.draft_id not in char_factions_map[cid]:
                            char_factions_map[cid].append(fac_item.draft_id)
                relations = {
                    tid: rel
                    for raw_tid, rel in fac_item.relations.items()
                    if (tid := map_id(raw_tid)) in all_fac_ids
                    and tid != fac_item.draft_id
                }
                self._assert_public_safe(
                    f"{fac_item.name} {fac_item.description}",
                    world=world,
                    extra_secrets=extra_secrets,
                    location=f"导入势力「{fac_item.name}」",
                )
                new_factions.append(
                    Faction(
                        id=fac_item.draft_id,
                        name=fac_item.name,
                        description=fac_item.description,
                        hq_location_id=hq_id,
                        members=members,
                        strength=FactionStrength(
                            top_realm_id=top_realm_id,
                            size_level=fac_item.size_level,
                            summary=fac_item.strength_summary,
                        ),
                        relations=relations,
                        tags=list(fac_item.tags),
                    )
                )

            char_items_map: dict[str, list[str]] = {
                cid: list(c.item_ids) for cid, c in existing_chars.items()
            }
            for cid in new_char_ids:
                char_items_map[cid] = []

            new_items: list[Item] = []
            for item_draft in selected_items:
                holder_id = map_id(item_draft.holder_character_id)
                if holder_id not in all_char_ids:
                    holder_id = None
                loc_id = (
                    None
                    if holder_id is not None
                    else (
                        mapped
                        if (mapped := map_id(item_draft.location_id))
                        in all_loc_ids
                        else None
                    )
                )
                if holder_id is not None:
                    char_items_map[holder_id].append(item_draft.draft_id)
                self._assert_public_safe(
                    f"{item_draft.name} {item_draft.public_description}",
                    world=world,
                    extra_secrets=extra_secrets,
                    location=f"导入物品「{item_draft.name}」",
                )
                new_items.append(
                    Item(
                        id=item_draft.draft_id,
                        name=item_draft.name,
                        kind=item_draft.kind,
                        grade=item_draft.grade,
                        unique=item_draft.unique,
                        holder_character_id=holder_id,
                        location_id=loc_id,
                        public_description=item_draft.public_description,
                        effects=list(item_draft.effects),
                    )
                )

            new_characters: list[Character] = []
            loc_name_lookup = {
                **{lid: loc.name for lid, loc in existing_locs.items()},
                **{loc.id: loc.name for loc in new_locations},
            }
            for char_item in selected_chars:
                loc_id = map_id(char_item.location_id)
                if loc_id not in all_loc_ids:
                    loc_id = None
                loc_name = (
                    loc_name_lookup[loc_id]
                    if loc_id is not None
                    else char_item.location_name
                )
                realm_id = (
                    char_item.realm_id
                    if char_item.realm_id in realm_map
                    else None
                )
                stage_index = char_item.stage_index
                tier_label = char_item.realm_name or "初入局"
                if realm_id is not None and power_system is not None:
                    realm = realm_map[realm_id]
                    if realm.stages:
                        if stage_index is None or stage_index >= len(
                            realm.stages
                        ):
                            stage_index = 0
                    else:
                        stage_index = None
                    tier_label = power_system.format_realm_label(
                        realm_id, stage_index
                    )
                else:
                    stage_index = None

                rels: dict[str, Relationship] = {}
                for rel in char_item.relationships:
                    tid = map_id(rel.target_id)
                    if tid in all_char_ids and tid != char_item.draft_id:
                        rels[tid] = Relationship(
                            trust=rel.trust,
                            impression=rel.impression,
                        )
                self._assert_public_safe(
                    f"{char_item.name} {char_item.origin} "
                    f"{char_item.identity} {char_item.temperament}",
                    world=world,
                    extra_secrets=extra_secrets,
                    location=f"导入角色「{char_item.name}」",
                )
                new_characters.append(
                    Character(
                        id=char_item.draft_id,
                        tier_level=char_item.tier_level,
                        location=loc_name,
                        location_id=loc_id,
                        faction_ids=list(
                            dict.fromkeys(char_factions_map[char_item.draft_id])
                        ),
                        item_ids=list(
                            dict.fromkeys(char_items_map[char_item.draft_id])
                        ),
                        status=CharacterStatus(hp="健康", alive=True, debuffs=[]),
                        immutable_core=ImmutableCore(
                            name=char_item.name,
                            origin=char_item.origin,
                            core_obsession=char_item.core_obsession,
                        ),
                        evolving_profile=EvolvingProfile(
                            identity=char_item.identity,
                            temperament=char_item.temperament,
                            abilities=list(char_item.abilities),
                            traits=list(char_item.traits),
                        ),
                        progression=Progression(
                            tier=tier_label,
                            realm_id=realm_id,
                            stage_index=stage_index,
                            exp_progress=0,
                            bottleneck=Bottleneck(
                                locked=False,
                                requirement="经历关键契机或试炼",
                            ),
                        ),
                        cognitive_card=CognitiveCard(
                            subjective_worldview=char_item.subjective_worldview,
                            current_goal=char_item.current_goal,
                        ),
                        relationships=rels,
                        personas=[
                            Persona(
                                id=f"psn_{char_item.draft_id}",
                                display_name=char_item.name,
                                is_true_identity=True,
                            )
                        ],
                    )
                )

            # 若已有角色被新势力/新物品引用，同步刷新其 faction_ids / item_ids 缓存
            touched_existing_chars: list[Character] = []
            for cid, existing_char in existing_chars.items():
                next_fids = list(dict.fromkeys(char_factions_map[cid]))
                next_iids = list(dict.fromkeys(char_items_map[cid]))
                if (
                    next_fids != existing_char.faction_ids
                    or next_iids != existing_char.item_ids
                ):
                    touched_existing_chars.append(
                        existing_char.model_copy(
                            update={
                                "faction_ids": next_fids,
                                "item_ids": next_iids,
                            }
                        )
                    )

            try:
                self._state.commit(
                    StateWrites(
                        locations=new_locations,
                        factions=new_factions,
                        items=new_items,
                        characters=[*new_characters, *touched_existing_chars],
                        facts=new_facts,
                    )
                )
            except StateError as exc:
                raise InvalidOperationError(f"导入校验失败：{exc}") from exc

            commit_sha: str | None = None
            if self._history is not None:
                info = self._history.commit(
                    "bulk_import",
                    summary=(
                        f"+{len(new_locations)}loc/{len(new_factions)}fac/"
                        f"{len(new_items)}item/{len(new_characters)}char/"
                        f"{len(new_facts)}fact"
                    ),
                    day=world.clock.current_day,
                )
                commit_sha = info.sha if info is not None else None

            return ImportCommitResponse(
                created_locations=len(new_locations),
                created_factions=len(new_factions),
                created_items=len(new_items),
                created_characters=len(new_characters),
                created_facts=len(new_facts),
                reused_count=reused_count,
                commit_sha=commit_sha,
            )

    # ------------------------------------------------------------------ 内部辅助
    def _collect_known_names(self, draft: ImportDraft) -> list[str]:
        names: list[str] = []
        if self._repo is not None:
            names.extend(c.immutable_core.name for c in self._repo.list_characters())
            names.extend(loc.name for loc in self._repo.list_locations())
            names.extend(fac.name for fac in self._repo.list_factions())
            names.extend(item.name for item in self._repo.list_items())
        names.extend(c.name for c in draft.characters)
        names.extend(loc.name for loc in draft.locations)
        names.extend(fac.name for fac in draft.factions)
        names.extend(item.name for item in draft.items)
        return list(dict.fromkeys(names))

    def _existing_entity_by_name(
        self, prefix: str, name: str
    ) -> str | None:
        if self._repo is None:
            return None
        norm = normalize_secret_text(name)
        if not norm:
            return None
        for eid in self._repo.name_to_entity_ids.get(norm, ()):
            if eid.startswith(prefix):
                return eid
        return None

    def _merge_extraction(
        self, draft: ImportDraft, extraction: ImportChunkExtraction
    ) -> None:
        loc_by_norm = {
            normalize_secret_text(item.name): item for item in draft.locations
        }
        fac_by_norm = {
            normalize_secret_text(item.name): item for item in draft.factions
        }
        item_by_norm = {
            normalize_secret_text(item.name): item for item in draft.items
        }
        char_by_norm = {
            normalize_secret_text(item.name): item for item in draft.characters
        }
        fact_by_norm = {
            normalize_secret_text(item.content): item for item in draft.facts
        }

        for raw_loc in extraction.locations:
            key = normalize_secret_text(raw_loc.name)
            if not key:
                continue
            existing = loc_by_norm.get(key)
            if existing is not None:
                existing.tags = list(dict.fromkeys([*existing.tags, *raw_loc.tags]))
                if len(raw_loc.description) > len(existing.description):
                    existing.description = raw_loc.description
                continue
            existing_id = self._existing_entity_by_name("loc_", raw_loc.name)
            item = ImportLocationItem(
                draft_id=existing_id or f"loc_{uuid.uuid4().hex[:8]}",
                action="reuse_existing" if existing_id else "create",
                existing_id=existing_id,
                name=raw_loc.name,
                kind=raw_loc.kind,
                parent_name=raw_loc.parent_name,
                controlled_by_name=raw_loc.controlled_by_name,
                danger_level=raw_loc.danger_level,
                description=raw_loc.description,
                tags=list(raw_loc.tags),
            )
            draft.locations.append(item)
            loc_by_norm[key] = item

        for raw_fac in extraction.factions:
            key = normalize_secret_text(raw_fac.name)
            if not key:
                continue
            existing_fac = fac_by_norm.get(key)
            if existing_fac is not None:
                existing_fac.tags = list(
                    dict.fromkeys([*existing_fac.tags, *raw_fac.tags])
                )
                seen_m = {
                    normalize_secret_text(m.character_name)
                    for m in existing_fac.members
                }
                for m in raw_fac.members:
                    if normalize_secret_text(m.character_name) not in seen_m:
                        existing_fac.members.append(
                            ImportFactionMemberItem(
                                character_name=m.character_name,
                                rank=m.rank,
                                public=m.public,
                            )
                        )
                        seen_m.add(normalize_secret_text(m.character_name))
                continue
            existing_id = self._existing_entity_by_name("fac_", raw_fac.name)
            fac_item = ImportFactionItem(
                draft_id=existing_id or f"fac_{uuid.uuid4().hex[:8]}",
                action="reuse_existing" if existing_id else "create",
                existing_id=existing_id,
                name=raw_fac.name,
                description=raw_fac.description,
                hq_location_name=raw_fac.hq_location_name,
                size_level=raw_fac.size_level,
                strength_summary=raw_fac.strength_summary,
                members=[
                    ImportFactionMemberItem(
                        character_name=m.character_name,
                        rank=m.rank,
                        public=m.public,
                    )
                    for m in raw_fac.members
                ],
                tags=list(raw_fac.tags),
            )
            draft.factions.append(fac_item)
            fac_by_norm[key] = fac_item

        for raw_item in extraction.items:
            key = normalize_secret_text(raw_item.name)
            if not key:
                continue
            existing_it = item_by_norm.get(key)
            if existing_it is not None:
                existing_it.effects = list(
                    dict.fromkeys([*existing_it.effects, *raw_item.effects])
                )
                continue
            existing_id = self._existing_entity_by_name("item_", raw_item.name)
            item_obj = ImportItemItem(
                draft_id=existing_id or f"item_{uuid.uuid4().hex[:8]}",
                action="reuse_existing" if existing_id else "create",
                existing_id=existing_id,
                name=raw_item.name,
                kind=raw_item.kind,
                grade=raw_item.grade,
                unique=raw_item.unique,
                holder_name=raw_item.holder_name,
                location_name=raw_item.location_name,
                public_description=raw_item.public_description,
                effects=list(raw_item.effects),
            )
            draft.items.append(item_obj)
            item_by_norm[key] = item_obj

        for raw_char in extraction.characters:
            key = normalize_secret_text(raw_char.name)
            if not key:
                continue
            existing_char = char_by_norm.get(key)
            if existing_char is not None:
                existing_char.abilities = list(
                    dict.fromkeys([*existing_char.abilities, *raw_char.abilities])
                )
                existing_char.traits = list(
                    dict.fromkeys([*existing_char.traits, *raw_char.traits])
                )
                seen_rel = {
                    normalize_secret_text(r.target_name)
                    for r in existing_char.relationships
                }
                for rel in raw_char.relationships:
                    if normalize_secret_text(rel.target_name) not in seen_rel:
                        existing_char.relationships.append(
                            ImportCharacterRelItem(
                                target_name=rel.target_name,
                                trust=rel.trust,
                                impression=rel.impression,
                            )
                        )
                        seen_rel.add(normalize_secret_text(rel.target_name))
                continue
            existing_id = self._existing_entity_by_name("char_", raw_char.name)
            char_item = ImportCharacterItem(
                draft_id=existing_id or f"char_{uuid.uuid4().hex[:8]}",
                action="reuse_existing" if existing_id else "create",
                existing_id=existing_id,
                name=raw_char.name,
                tier_level=raw_char.tier_level,
                location_name=raw_char.location_name,
                origin=raw_char.origin,
                core_obsession=raw_char.core_obsession,
                identity=raw_char.identity,
                temperament=raw_char.temperament,
                abilities=list(raw_char.abilities),
                traits=list(raw_char.traits),
                realm_name=raw_char.realm_name,
                stage_index=raw_char.stage_index,
                subjective_worldview=raw_char.subjective_worldview,
                current_goal=raw_char.current_goal,
                relationships=[
                    ImportCharacterRelItem(
                        target_name=r.target_name,
                        trust=r.trust,
                        impression=r.impression,
                    )
                    for r in raw_char.relationships
                ],
            )
            draft.characters.append(char_item)
            char_by_norm[key] = char_item

        for raw_fact in extraction.secret_facts:
            key = normalize_secret_text(raw_fact.content)
            if not key or key in fact_by_norm:
                continue
            fact_obj = ImportFactItem(
                draft_id=f"fact_{uuid.uuid4().hex[:8]}",
                content=raw_fact.content,
                subject_names=list(raw_fact.subject_names),
                known_by_names=list(raw_fact.known_by_names),
                keywords=list(raw_fact.keywords),
                critical=raw_fact.critical,
            )
            draft.facts.append(fact_obj)
            fact_by_norm[key] = fact_obj

    def _resolve_draft_references(self, draft: ImportDraft) -> None:
        loc_map: dict[str, str] = {}
        fac_map: dict[str, str] = {}
        char_map: dict[str, str] = {}
        item_map: dict[str, str] = {}

        if self._repo is not None:
            for loc in self._repo.list_locations():
                loc_map[normalize_secret_text(loc.name)] = loc.id
            for fac in self._repo.list_factions():
                fac_map[normalize_secret_text(fac.name)] = fac.id
            for char in self._repo.list_characters():
                char_map[normalize_secret_text(char.immutable_core.name)] = (
                    char.id
                )
            for item in self._repo.list_items():
                item_map[normalize_secret_text(item.name)] = item.id

        for loc_item in draft.locations:
            loc_map[normalize_secret_text(loc_item.name)] = (
                loc_item.existing_id
                if loc_item.action == "reuse_existing" and loc_item.existing_id
                else loc_item.draft_id
            )
        for fac_item in draft.factions:
            fac_map[normalize_secret_text(fac_item.name)] = (
                fac_item.existing_id
                if fac_item.action == "reuse_existing" and fac_item.existing_id
                else fac_item.draft_id
            )
        for char_item in draft.characters:
            char_map[normalize_secret_text(char_item.name)] = (
                char_item.existing_id
                if char_item.action == "reuse_existing"
                and char_item.existing_id
                else char_item.draft_id
            )
        for item_obj in draft.items:
            item_map[normalize_secret_text(item_obj.name)] = (
                item_obj.existing_id
                if item_obj.action == "reuse_existing" and item_obj.existing_id
                else item_obj.draft_id
            )

        power_system = (
            self._repo.get_power_system()
            if self._repo is not None
            else self._state.load_power_system()
        )
        realm_by_name = (
            {normalize_secret_text(r.name): r.id for r in power_system.realms}
            if power_system is not None
            else {}
        )

        warnings: list[str] = []

        for loc_item in draft.locations:
            if loc_item.parent_id is None and loc_item.parent_name:
                pid = loc_map.get(normalize_secret_text(loc_item.parent_name))
                if pid:
                    loc_item.parent_id = pid
                else:
                    warnings.append(
                        f"地点「{loc_item.name}」未匹配到父地点：{loc_item.parent_name}"
                    )
            if loc_item.controlled_by is None and loc_item.controlled_by_name:
                fid = fac_map.get(
                    normalize_secret_text(loc_item.controlled_by_name)
                )
                if fid:
                    loc_item.controlled_by = fid

        for fac_item in draft.factions:
            if fac_item.hq_location_id is None and fac_item.hq_location_name:
                lid = loc_map.get(
                    normalize_secret_text(fac_item.hq_location_name)
                )
                if lid:
                    fac_item.hq_location_id = lid
            for m in fac_item.members:
                if m.character_id is None:
                    cid = char_map.get(normalize_secret_text(m.character_name))
                    if cid:
                        m.character_id = cid
                    else:
                        warnings.append(
                            f"势力「{fac_item.name}」成员未匹配到角色：{m.character_name}"
                        )

        for item_obj in draft.items:
            if item_obj.holder_character_id is None and item_obj.holder_name:
                cid = char_map.get(normalize_secret_text(item_obj.holder_name))
                if cid:
                    item_obj.holder_character_id = cid
            if (
                item_obj.holder_character_id is None
                and item_obj.location_id is None
                and item_obj.location_name
            ):
                lid = loc_map.get(normalize_secret_text(item_obj.location_name))
                if lid:
                    item_obj.location_id = lid

        for char_item in draft.characters:
            if char_item.location_id is None and char_item.location_name:
                lid = loc_map.get(normalize_secret_text(char_item.location_name))
                if lid:
                    char_item.location_id = lid
            if char_item.realm_id is None and char_item.realm_name:
                rid = realm_by_name.get(
                    normalize_secret_text(char_item.realm_name)
                )
                if rid:
                    char_item.realm_id = rid
            for rel in char_item.relationships:
                if rel.target_id is None:
                    tid = char_map.get(normalize_secret_text(rel.target_name))
                    if tid:
                        rel.target_id = tid

        all_name_lookup = {**char_map, **fac_map, **loc_map, **item_map}
        for fact_obj in draft.facts:
            resolved_subs = list(fact_obj.subject_ids)
            for sname in fact_obj.subject_names:
                sid = all_name_lookup.get(normalize_secret_text(sname))
                if sid and sid not in resolved_subs:
                    resolved_subs.append(sid)
            fact_obj.subject_ids = resolved_subs

            resolved_knowers = list(fact_obj.known_by)
            for kname in fact_obj.known_by_names:
                cid = char_map.get(normalize_secret_text(kname))
                if cid and cid not in resolved_knowers:
                    resolved_knowers.append(cid)
            fact_obj.known_by = resolved_knowers

        draft.warnings = list(dict.fromkeys(warnings))

    def _assert_public_safe(
        self,
        text: str,
        *,
        world: object,
        extra_secrets: Sequence[str],
        location: str,
    ) -> None:
        from app.schemas.world import World

        assert isinstance(world, World)
        scenes = (
            self._repo.list_scenes()
            if self._repo is not None
            else self._state.list_scenes()
        )
        scene_secrets = [
            phrase
            for sc in scenes
            for phrase in self._context.scene_secret_phrases(sc)
        ]
        self._context.assert_text_safe(
            text,
            world,
            extra_secret_phrases=[*scene_secrets, *extra_secrets],
            location=location,
        )
