"""V2.0 M21 分级世界模拟服务：LOD 预算规划、5 阶段快进流水线与 L4 群演。"""

from __future__ import annotations

import heapq
import math
import uuid
from collections.abc import Iterable, Mapping, Sequence
from typing import TYPE_CHECKING, Any

from app.config import Settings, get_settings
from app.core.context_builder import ContextBuilder, ContextIsolationError
from app.core.llm_gateway import LLMGateway
from app.core.secret_text import contains_secret
from app.core.state_manager import StateError, StateManager, StateWrites
from app.core.usage_tracker import OperationHandle, UsageTracker
from app.schemas.agenda import Agenda
from app.schemas.character import (
    Bottleneck,
    Character,
    CharacterStatus,
    CognitiveCard,
    EvolvingProfile,
    ImmutableCore,
    Progression,
)
from app.schemas.entities import Faction, FactionMember, Item, Location
from app.schemas.events import MemoryRef, WorldEvent
from app.schemas.knowledge import Fact
from app.schemas.narrative import Commitment
from app.schemas.proposals import Proposal
from app.schemas.sim import (
    CharacterSimBatchOutput,
    CharacterSimItemOutput,
    FactionSimBatchOutput,
    PromoteCharacterRequest,
    SimProposalDraft,
    SpawnExtraRequest,
    SpawnExtraResponse,
    TimeskipPreviewRequest,
    TimeskipPreviewResponse,
    WorldSimTimeskipPayload,
    WorldSimTimeskipRequest,
)
from app.schemas.timeline import (
    ConflictHook,
    DailyBrief,
    FactionSimUpdate,
    SimStats,
    TimelineEntry,
)
from app.schemas.world import DEFAULT_RUMOR_TTL_DAYS, RumorItem, World
from app.services.daily_service import _advance_time_desc, _grow_experience
from app.services.errors import (
    InvalidOperationError,
    OperationConflictError,
    ResourceNotFoundError,
)
from app.services.guards import (
    load_character_or_404,
    validate_character_visible_fields,
)
from app.services.history_service import HistoryService
from app.services.knowledge_service import KnowledgeService, split_fact_clauses
from app.services.lore_service import LoreService
from app.services.memory_service import MemoryService
from app.services.proposal_service import ProposalService
from app.services.scene_locks import SceneLocks

if TYPE_CHECKING:
    from app.core.world_repository import WorldRepository

_LIGHT_INJURY_HPS = frozenset({"轻伤", "微伤", "擦伤", "疲惫"})
_LIGHT_INJURY_DEBUFFS = frozenset(
    {"轻伤", "微伤", "擦伤", "疲惫", "皮外伤", "灵力略亏"}
)
_EXTRA_SURNAMES = ("陈", "沈", "顾", "韩", "陆", "萧", "周", "叶", "温", "唐")
_EXTRA_ROLES = (
    "行脚商",
    "茶肆伙计",
    "宗门杂役",
    "巡城卫",
    "药铺学徒",
    "散修哨探",
    "渡口船夫",
    "酒楼掌柜",
)
_PROMOTE_ORDER = {"extra": 0, "minor": 1, "major": 2, "protagonist": 3}


class WorldSimService:
    """V2.0 活世界模拟引擎：在宏观快进时驱动镜头外势力与角色演进。"""

    def __init__(
        self,
        *,
        state: StateManager,
        context: ContextBuilder,
        gateway: LLMGateway,
        locks: SceneLocks,
        usage: UsageTracker | None = None,
        history: HistoryService | None = None,
        lore: LoreService | None = None,
        repo: WorldRepository | None = None,
        knowledge: KnowledgeService | None = None,
        memory: MemoryService | None = None,
        proposals: ProposalService | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._state = state
        self._context = context
        self._gateway = gateway
        self._locks = locks
        self._usage = usage
        self._history = history
        self._repo = repo
        self._settings = settings or get_settings()
        self._knowledge = knowledge or KnowledgeService(
            state=state, repo=repo, context=context
        )
        self._lore = lore or LoreService(
            state=state,
            context=context,
            repo=repo,
            knowledge=self._knowledge,
        )
        self._memory = memory or MemoryService(
            state=state,
            repo=repo,
            knowledge=self._knowledge,
            context=context,
            gateway=gateway,
            settings=self._settings,
        )
        self._proposals = proposals or ProposalService(
            state=state,
            locks=locks,
            context=context,
            repo=repo,
            knowledge=self._knowledge,
            memory=self._memory,
            history=history,
        )

    # ------------------------------------------------------------------ 预算预估
    def preview_timeskip(
        self,
        request: TimeskipPreviewRequest,
    ) -> TimeskipPreviewResponse:
        characters = self._list_characters()
        factions = self._list_factions()
        scenes = self._list_scenes()
        plan = self._plan_lod(
            characters=characters,
            factions=factions,
            scenes=scenes,
            include_ids=request.include_character_ids,
            exclude_ids=request.exclude_character_ids,
            max_calls=request.max_calls,
        )
        return TimeskipPreviewResponse(
            days=request.days,
            blocked_reason=plan["blocked_reason"],
            active_scene_ids=plan["active_scene_ids"],
            suspended_scene_ids=plan["suspended_scene_ids"],
            l0_character_ids=plan["l0_ids"],
            l1_character_ids=plan["l1_ids"],
            l1_batches=plan["l1_batches"],
            l2_faction_ids=plan["l2_ids"],
            l2_batches=plan["l2_batches"],
            l3_character_ids=plan["l3_ids"],
            degraded_character_ids=plan["degraded_ids"],
            estimated_calls=plan["estimated_calls"],
            max_calls=plan["max_calls"],
            within_budget=plan["within_budget"],
        )

    # ------------------------------------------------------------------ 主流水线
    async def timeskip(
        self,
        request: WorldSimTimeskipRequest,
    ) -> WorldSimTimeskipPayload:
        async with self._locks.write_lock():
            if self._history is not None:
                self._history.ensure_repo()

            scenes = self._list_scenes()
            active_scenes = [sc for sc in scenes if sc.status == "ACTIVE"]
            if active_scenes:
                raise OperationConflictError(
                    f"存在进行中的场景 {active_scenes[0].scene_id}，"
                    "世界模拟快进前必须先结算或挂起全部进行中场景"
                )

            handle: OperationHandle | None = None
            if self._usage is not None:
                handle = self._usage.start_operation("timeskip_sim")

            try:
                world = self._load_world()
                characters = self._list_characters()
                factions = self._list_factions()
                locations = {loc.id: loc for loc in self._list_locations()}
                items = {item.id: item for item in self._list_items()}
                facts = self._list_facts()
                power_system = (
                    self._repo.get_power_system()
                    if self._repo is not None
                    else self._state.load_power_system()
                )
                existing_pending_fact_ids: set[str] = {
                    fact_id
                    for prop in self._proposals.list_proposals(
                        status="pending", kind="publicize_fact"
                    )
                    if isinstance((fact_id := prop.payload.get("fact_id")), str)
                }

                plan = self._plan_lod(
                    characters=characters,
                    factions=factions,
                    scenes=scenes,
                    include_ids=request.include_character_ids,
                    exclude_ids=request.exclude_character_ids,
                    max_calls=request.max_calls,
                )

                start_day = world.clock.current_day
                end_day = start_day + request.days
                end_time_desc = _advance_time_desc(
                    world.clock.time_desc, end_day
                )

                updated_world = world.model_copy(deep=True)
                updated_world.clock.current_day = end_day
                updated_world.clock.time_desc = end_time_desc
                updated_world.macro_state.public_rumors = [
                    rumor
                    for rumor in updated_world.macro_state.public_rumors
                    if rumor.expires_day >= end_day
                ]

                char_map: dict[str, Character] = {
                    c.id: c.model_copy(deep=True) for c in characters
                }
                fac_map: dict[str, Faction] = {
                    f.id: f.model_copy(deep=True) for f in factions
                }

                new_events: list[WorldEvent] = []
                new_proposals: list[Proposal] = []
                filtered_warnings: list[str] = []
                filtered_output_count = 0
                actual_calls = 0

                # ---------------- 阶段 1：确定性阶段（零 LLM）----------------
                l0_set = set(plan["l0_ids"])
                exp_gained_map: dict[str, int] = {}
                moved_character_ids: set[str] = set()
                for char in char_map.values():
                    if not char.status.alive or char.id in l0_set:
                        continue
                    exp_gained_map[char.id] = _grow_experience(
                        char, request.days
                    )
                    self._recover_light_injuries(char, request.days)
                    move_evt = self._advance_character_travel(
                        char,
                        request.days,
                        end_day=end_day,
                        locations=locations,
                    )
                    if move_evt is not None:
                        moved_character_ids.add(char.id)
                        new_events.append(move_evt)

                # ---------------- 阶段 2：势力意志（L2）----------------
                active_rumors = [
                    r.content for r in updated_world.macro_state.public_rumors
                ]
                hidden_names = (
                    self._repo.all_scene_secret_phrases()
                    if self._repo is not None
                    else [
                        phrase
                        for sc in scenes
                        for phrase in self._context.scene_secret_phrases(sc)
                    ]
                )
                minor_notes_map: dict[str, str] = {}
                faction_updates: list[FactionSimUpdate] = []

                for fac_batch in plan["l2_batches"]:
                    if self._cost_budget_reached(handle):
                        filtered_warnings.append(
                            "达到 TIMESKIP_MAX_COST_USD 上限，跳过剩余势力批次"
                        )
                        break
                    batch_output = await self._run_faction_batch(
                        world=updated_world,
                        faction_ids=fac_batch,
                        fac_map=fac_map,
                        char_map=char_map,
                        locations=locations,
                        power_system=power_system,
                        days=request.days,
                        start_day=start_day,
                        end_day=end_day,
                        end_time_desc=end_time_desc,
                        active_rumors=active_rumors,
                    )
                    actual_calls += 1
                    for item in batch_output.results:
                        if item.faction_id not in fac_batch:
                            continue
                        fac = fac_map[item.faction_id]
                        faction_updates.append(
                            FactionSimUpdate(
                                faction_id=fac.id,
                                faction_name=fac.name,
                                summary=item.summary,
                            )
                        )
                        if item.updated_agenda is not None:
                            fac.agenda = self._sanitize_agenda(
                                item.updated_agenda, locations
                            )
                        fac_evt = WorldEvent(
                            id=self._memory.new_event_id("evt_sim"),
                            day=end_day,
                            kind="sim_step",
                            summary=f"【{fac.name}】{item.summary}",
                            location_id=fac.hq_location_id,
                            participant_ids=[],
                            entity_tags=[fac.id],
                            importance=2,
                            visible_to=None,
                        )
                        new_events.append(fac_evt)
                        for minor_id, note in item.minor_character_notes.items():
                            if (
                                minor_id in char_map
                                and char_map[minor_id].status.alive
                                and minor_id not in minor_notes_map
                            ):
                                minor_notes_map[minor_id] = note

                        for rel_draft in item.relation_proposals:
                            if (
                                rel_draft.target_faction_id in fac_map
                                and rel_draft.target_faction_id != fac.id
                            ):
                                target_name = fac_map[
                                    rel_draft.target_faction_id
                                ].name
                                new_proposals.append(
                                    Proposal(
                                        id=self._proposals.new_proposal_id(),
                                        kind="faction_relation",
                                        title=(
                                            f"{fac.name} 与 {target_name} 关系变动"
                                        ),
                                        summary=(
                                            f"建议将「{fac.name}」与「{target_name}」"
                                            f"的外交关系设为 {rel_draft.new_relation}"
                                        ),
                                        reason=rel_draft.reason,
                                        payload={
                                            "faction_id": fac.id,
                                            "target_faction_id": (
                                                rel_draft.target_faction_id
                                            ),
                                            "new_relation": rel_draft.new_relation,
                                            "symmetric": rel_draft.symmetric,
                                        },
                                        source="world_sim",
                                        source_event_id=fac_evt.id,
                                        created_day=end_day,
                                    )
                                )
                        for mem_draft in item.membership_proposals:
                            if mem_draft.character_id in char_map:
                                cname = char_map[
                                    mem_draft.character_id
                                ].immutable_core.name
                                new_proposals.append(
                                    Proposal(
                                        id=self._proposals.new_proposal_id(),
                                        kind="faction_membership",
                                        title=f"{fac.name} 成员变动：{cname}",
                                        summary=(
                                            f"{cname} 拟 {mem_draft.action} "
                                            f"「{fac.name}」（{mem_draft.rank}）"
                                        ),
                                        reason=mem_draft.reason,
                                        payload={
                                            "faction_id": fac.id,
                                            "character_id": mem_draft.character_id,
                                            "action": mem_draft.action,
                                            "rank": mem_draft.rank,
                                            "public": mem_draft.public,
                                        },
                                        source="world_sim",
                                        source_event_id=fac_evt.id,
                                        created_day=end_day,
                                    )
                                )
                        for rumor_draft in item.new_rumors:
                            if self._is_public_rumor_safe(
                                rumor_draft.content,
                                world=updated_world,
                                scenes=scenes,
                                active_rumors=active_rumors,
                            ):
                                updated_world.macro_state.public_rumors.append(
                                    RumorItem(
                                        id=f"rumor_{uuid.uuid4().hex[:8]}",
                                        content=rumor_draft.content,
                                        created_day=end_day,
                                        expires_day=(
                                            end_day
                                            + (
                                                rumor_draft.ttl_days
                                                or DEFAULT_RUMOR_TTL_DAYS
                                            )
                                        ),
                                    )
                                )
                                active_rumors.append(rumor_draft.content)
                            else:
                                filtered_output_count += 1
                                filtered_warnings.append(
                                    f"已拦截势力「{fac.name}」包含未公开秘密的传闻草案"
                                )

                # ---------------- 阶段 3：角色议程（L1 + L3）----------------
                l1_results: dict[str, CharacterSimItemOutput] = {}
                char_item_interests: dict[str, str] = {}
                degraded_set = set(plan["degraded_ids"])
                extra_l3_ids: list[str] = list(plan["l3_ids"])

                for batch_ids in plan["l1_batches"]:
                    if self._cost_budget_reached(handle):
                        for cid in batch_ids:
                            if cid not in degraded_set:
                                degraded_set.add(cid)
                                extra_l3_ids.append(cid)
                        filtered_warnings.append(
                            "达到 TIMESKIP_MAX_COST_USD 上限，剩余角色降级为 L3 处理"
                        )
                        continue
                    batch_out = await self._run_character_batch(
                        world=updated_world,
                        character_ids=batch_ids,
                        char_map=char_map,
                        fac_map=fac_map,
                        locations=locations,
                        items=items,
                        facts=facts,
                        power_system=power_system,
                        faction_updates=faction_updates,
                        days=request.days,
                        start_day=start_day,
                        end_day=end_day,
                        end_time_desc=end_time_desc,
                        active_rumors=active_rumors,
                    )
                    actual_calls += 1
                    for char_item in batch_out.results:
                        if char_item.character_id not in batch_ids:
                            continue
                        l1_results[char_item.character_id] = char_item
                        if (
                            char_item.target_item_id is not None
                            and char_item.target_item_id in items
                        ):
                            char_item_interests[char_item.character_id] = (
                                char_item.target_item_id
                            )
                        for minor_id, note in (
                            char_item.minor_character_notes.items()
                        ):
                            if (
                                minor_id in char_map
                                and char_map[minor_id].status.alive
                                and minor_id not in minor_notes_map
                            ):
                                minor_notes_map[minor_id] = note

                # 先计算本轮所有非公开知识作用域（确保跨角色交叉泄密 100% 可被识别）
                batch_entity_scope = self._collect_scope_entities(
                    char_map.values(), fac_map.values(), locations, items
                )
                all_other_thoughts = (
                    self._repo.all_other_private_thoughts()
                    if self._repo is not None
                    else []
                )
                timeline_briefs: list[DailyBrief] = []
                simulated_l1_ids: list[str] = []

                for cid in plan["l1_ids"]:
                    if cid in degraded_set:
                        continue
                    simulated_l1_ids.append(cid)
                    char = char_map[cid]
                    sim_item = l1_results.get(cid)
                    if sim_item is None:
                        fallback = (
                            f"{char.immutable_core.name}在这 {request.days} 天内"
                            "按既定目标稳步修行与筹谋。"
                        )
                        timeline_briefs.append(
                            self._append_daily_record(
                                char=char,
                                brief_text=fallback,
                                memory_note=fallback,
                                end_day=end_day,
                                exp_gained=exp_gained_map.get(cid, 0),
                                new_events=new_events,
                            )
                        )
                        continue

                    if sim_item.updated_agenda is not None:
                        char.agenda = self._sanitize_agenda(
                            sim_item.updated_agenda, locations
                        )

                    # ADR-V17-05 观察者二次安检
                    # （对 brief / memory_note / updated_goal 逐项过滤）
                    brief_safe, brief_warn, brief_prop = (
                        self._check_observer_secondary_safety(
                            sim_item.brief,
                            char=char,
                            world=updated_world,
                            scenes=scenes,
                            facts=facts,
                            hidden_names=hidden_names,
                            batch_entity_scope=batch_entity_scope,
                            other_thoughts=all_other_thoughts,
                            other_agendas=self._other_agenda_phrases(
                                char_map, fac_map, exclude_char_id=cid
                            ),
                            field_label="日常简报",
                            end_day=end_day,
                            existing_pending_fact_ids=existing_pending_fact_ids,
                        )
                    )
                    if brief_prop is not None:
                        new_proposals.append(brief_prop)
                    if brief_safe:
                        safe_brief = sim_item.brief
                    else:
                        filtered_output_count += 1
                        if brief_warn:
                            filtered_warnings.append(brief_warn)
                        safe_brief = (
                            f"{char.immutable_core.name}在这 {request.days} 天里"
                            "专心调息修炼，暂未涉足外界隐秘风波。"
                        )

                    safe_memory: str | None = None
                    if sim_item.memory_note:
                        mem_safe, mem_warn, mem_prop = (
                            self._check_observer_secondary_safety(
                                sim_item.memory_note,
                                char=char,
                                world=updated_world,
                                scenes=scenes,
                                facts=facts,
                                hidden_names=hidden_names,
                                batch_entity_scope=batch_entity_scope,
                                other_thoughts=all_other_thoughts,
                                other_agendas=self._other_agenda_phrases(
                                    char_map, fac_map, exclude_char_id=cid
                                ),
                                field_label="主观记忆",
                                end_day=end_day,
                                existing_pending_fact_ids=existing_pending_fact_ids,
                            )
                        )
                        if mem_prop is not None:
                            new_proposals.append(mem_prop)
                        if mem_safe:
                            safe_memory = sim_item.memory_note
                        else:
                            filtered_output_count += 1
                            if mem_warn:
                                filtered_warnings.append(mem_warn)
                    elif brief_safe:
                        safe_memory = safe_brief

                    if sim_item.updated_goal:
                        goal_safe, goal_warn, goal_prop = (
                            self._check_observer_secondary_safety(
                                sim_item.updated_goal,
                                char=char,
                                world=updated_world,
                                scenes=scenes,
                                facts=facts,
                                hidden_names=hidden_names,
                                batch_entity_scope=batch_entity_scope,
                                other_thoughts=all_other_thoughts,
                                other_agendas=self._other_agenda_phrases(
                                    char_map, fac_map, exclude_char_id=cid
                                ),
                                field_label="当前目标",
                                end_day=end_day,
                                existing_pending_fact_ids=existing_pending_fact_ids,
                            )
                        )
                        if goal_prop is not None:
                            new_proposals.append(goal_prop)
                        if goal_safe:
                            char.cognitive_card.current_goal = (
                                sim_item.updated_goal
                            )
                        else:
                            filtered_output_count += 1
                            if goal_warn:
                                filtered_warnings.append(goal_warn)

                    brief_entry = self._append_daily_record(
                        char=char,
                        brief_text=safe_brief,
                        memory_note=safe_memory,
                        end_day=end_day,
                        exp_gained=exp_gained_map.get(cid, 0),
                        new_events=new_events,
                    )
                    timeline_briefs.append(brief_entry)

                    source_evt_id = (
                        char.memories[-1].event_id
                        if char.memories
                        else None
                    )
                    for draft in sim_item.proposals:
                        converted = self._convert_sim_proposal(
                            draft=draft,
                            owner_char=char,
                            char_map=char_map,
                            items=items,
                            locations=locations,
                            facts=facts,
                            power_system=power_system,
                            end_day=end_day,
                            source_event_id=source_evt_id,
                        )
                        if converted is not None:
                            new_proposals.append(converted)

                # L3 角色（minor 与降级 L1）零额外 LLM 调用
                final_l3_ids = list(dict.fromkeys(extra_l3_ids))
                for cid in final_l3_ids:
                    char = char_map[cid]
                    candidate_note = minor_notes_map.get(cid)
                    safe_l3_brief = (
                        f"{char.immutable_core.name}随周边局势稳步修养与历练。"
                    )
                    if candidate_note:
                        l3_safe, l3_warn, l3_prop = (
                            self._check_observer_secondary_safety(
                                candidate_note,
                                char=char,
                                world=updated_world,
                                scenes=scenes,
                                facts=facts,
                                hidden_names=hidden_names,
                                batch_entity_scope=batch_entity_scope,
                                other_thoughts=all_other_thoughts,
                                other_agendas=self._other_agenda_phrases(
                                    char_map, fac_map, exclude_char_id=cid
                                ),
                                field_label="次要角色附带动态",
                                end_day=end_day,
                                existing_pending_fact_ids=existing_pending_fact_ids,
                            )
                        )
                        if l3_prop is not None:
                            new_proposals.append(l3_prop)
                        if l3_safe:
                            safe_l3_brief = candidate_note
                        else:
                            filtered_output_count += 1
                            if l3_warn:
                                filtered_warnings.append(l3_warn)
                    timeline_briefs.append(
                        self._append_daily_record(
                            char=char,
                            brief_text=safe_l3_brief,
                            memory_note=safe_l3_brief,
                            end_day=end_day,
                            exp_gained=exp_gained_map.get(cid, 0),
                            new_events=new_events,
                        )
                    )

                # ---------------- 阶段 4：确定性冲突检测（零 LLM）----------------
                commitments = (
                    self._repo.list_commitments()
                    if self._repo is not None
                    else self._state.list_commitments()
                )
                updated_commitments, commitment_hooks = (
                    self._evaluate_commitments(
                        commitments=commitments,
                        char_map=char_map,
                        fac_map=fac_map,
                        locations=locations,
                        facts_map={f.id: f for f in facts},
                        end_day=end_day,
                        frozen_ids=l0_set,
                    )
                )
                conflict_hooks = self._detect_conflicts(
                    char_map=char_map,
                    fac_map=fac_map,
                    locations=locations,
                    items=items,
                    l1_ids=simulated_l1_ids,
                    moved_ids=moved_character_ids,
                    char_item_interests=char_item_interests,
                    end_day=end_day,
                    frozen_ids=l0_set,
                )
                conflict_hooks = [*commitment_hooks, *conflict_hooks]
                conflict_hooks.sort(key=lambda h: (-h.priority, h.kind, h.id))

                sim_stats = SimStats(
                    budget_max_calls=plan["max_calls"],
                    estimated_calls=plan["estimated_calls"],
                    actual_calls=actual_calls,
                    l0_skipped_ids=plan["l0_ids"],
                    l1_simulated_ids=simulated_l1_ids,
                    l2_faction_ids=plan["l2_ids"],
                    l3_character_ids=final_l3_ids,
                    degraded_character_ids=sorted(degraded_set),
                    filtered_output_count=filtered_output_count,
                    proposals_created=len(new_proposals),
                    hooks_created=len(conflict_hooks),
                )

                entry = TimelineEntry(
                    id=f"timeline_{uuid.uuid4().hex[:8]}",
                    start_day=start_day,
                    end_day=end_day,
                    days_elapsed=request.days,
                    time_desc=updated_world.clock.time_desc,
                    briefs=timeline_briefs,
                    faction_updates=faction_updates,
                    conflict_hooks=conflict_hooks,
                    sim_stats=sim_stats,
                )
                timeline = self._state.load_timeline()
                updated_timeline = timeline.model_copy(
                    update={"entries": [*timeline.entries, entry]}
                )

                event_chunks = self._memory.prepare_append_events(new_events)
                self._state.commit(
                    StateWrites(
                        world=updated_world,
                        characters=list(char_map.values()),
                        factions=list(fac_map.values()),
                        timeline=updated_timeline,
                        event_chunks=event_chunks,
                        proposals=new_proposals,
                        commitments=updated_commitments,
                    )
                )
                if self._history is not None:
                    self._history.commit(
                        "timeskip_sim",
                        summary=(
                            f"+{request.days} days (calls={actual_calls}, "
                            f"hooks={len(conflict_hooks)}, "
                            f"proposals={len(new_proposals)})"
                        ),
                        day=end_day,
                    )

                all_proposals = self._proposals.list_proposals()
                return WorldSimTimeskipPayload(
                    timeline_entry=entry,
                    world=updated_world,
                    characters=list(char_map.values()),
                    factions=list(fac_map.values()),
                    scenes=scenes,
                    triggered_clocks=[],
                    conflict_hooks=conflict_hooks,
                    proposals=all_proposals,
                    filtered_warnings=filtered_warnings,
                    sim_stats=sim_stats,
                    usage=(
                        self._usage.summary_for(handle)
                        if self._usage is not None and handle is not None
                        else None
                    ),
                )
            finally:
                if self._usage is not None and handle is not None:
                    await self._usage.finish_operation(handle)

    # ------------------------------------------------------------------ L4 群演
    async def spawn_extras(
        self,
        request: SpawnExtraRequest,
    ) -> SpawnExtraResponse:
        async with self._locks.write_lock():
            world = self._load_world()
            try:
                loc = (
                    self._repo.get_location(request.location_id)
                    if self._repo is not None
                    else self._state.load_location(request.location_id)
                )
            except FileNotFoundError as exc:
                raise ResourceNotFoundError(
                    f"地点不存在：{request.location_id}"
                ) from exc

            faction: Faction | None = None
            if request.faction_id is not None:
                try:
                    faction = (
                        self._repo.get_faction(request.faction_id)
                        if self._repo is not None
                        else self._state.load_faction(request.faction_id)
                    )
                except FileNotFoundError as exc:
                    raise ResourceNotFoundError(
                        f"势力不存在：{request.faction_id}"
                    ) from exc

            existing_chars = self._list_characters()
            existing_ids = {c.id for c in existing_chars}
            existing_names = {c.immutable_core.name for c in existing_chars}

            ps = (
                self._repo.get_power_system()
                if self._repo is not None
                else self._state.load_power_system()
            )
            default_realm_id = ps.realms[0].id if ps is not None else None
            default_stage = (
                0 if ps is not None and ps.realms[0].stages else None
            )
            default_tier = (
                ps.format_realm_label(default_realm_id, default_stage)
                if ps is not None and default_realm_id is not None
                else "炼气初期"
            )

            role_hint = (request.role_hint or "").strip()
            spawned: list[Character] = []
            updated_faction = (
                faction.model_copy(deep=True) if faction is not None else None
            )

            for index in range(request.count):
                char_id = self._new_character_id(existing_ids)
                existing_ids.add(char_id)
                char_name = self._pick_extra_name(
                    request.name if index == 0 else None,
                    existing_names,
                    seed_offset=len(existing_names) + index,
                )
                existing_names.add(char_name)
                role_label = role_hint or _EXTRA_ROLES[
                    len(existing_names) % len(_EXTRA_ROLES)
                ]
                origin_text = (
                    f"{loc.name}一带的{faction.name}{role_label}"
                    if faction is not None
                    else f"{loc.name}当地的{role_label}"
                )
                char = Character(
                    id=char_id,
                    tier_level="extra",
                    location=loc.name,
                    location_id=loc.id,
                    faction_ids=[faction.id] if faction is not None else [],
                    status=CharacterStatus(hp="健康", alive=True, debuffs=[]),
                    inventory=[],
                    immutable_core=ImmutableCore(
                        name=char_name,
                        origin=origin_text,
                        core_obsession="在乱世中安身立命",
                    ),
                    evolving_profile=EvolvingProfile(
                        identity=role_label,
                        temperament="察言观色、谨慎务实",
                        abilities=["基础身手"],
                        traits=["地方人脉"],
                    ),
                    progression=Progression(
                        tier=default_tier,
                        realm_id=default_realm_id,
                        stage_index=default_stage,
                        exp_progress=10,
                        bottleneck=Bottleneck(
                            locked=False,
                            requirement="经历机缘或历练",
                        ),
                    ),
                    cognitive_card=CognitiveCard(
                        subjective_worldview=f"{loc.name}风波渐起，凡事多留一份心眼。",
                        current_goal=f"守好本分，留意{loc.name}近日动静。",
                    ),
                )
                validate_character_visible_fields(
                    self._context,
                    self._state,
                    world,
                    char,
                    repo=self._repo,
                    knowledge=self._knowledge,
                )
                spawned.append(char)
                if updated_faction is not None:
                    updated_faction.members.append(
                        FactionMember(
                            character_id=char.id,
                            rank=role_label,
                            public=True,
                        )
                    )

            if self._history is not None:
                self._history.ensure_repo()
            try:
                self._state.commit(
                    StateWrites(
                        characters=spawned,
                        factions=(
                            [updated_faction]
                            if updated_faction is not None
                            else ()
                        ),
                    )
                )
            except StateError as exc:
                raise InvalidOperationError(str(exc)) from exc
            if self._history is not None:
                self._history.commit(
                    "spawn_extras",
                    summary=f"{loc.name} +{len(spawned)} extra",
                    day=world.clock.current_day,
                )
            return SpawnExtraResponse(
                characters=spawned,
                faction=updated_faction,
            )

    async def promote_character(
        self,
        character_id: str,
        request: PromoteCharacterRequest,
    ) -> Character:
        async with self._locks.write_lock():
            world = self._load_world()
            try:
                char = (
                    self._repo.get_character(character_id)
                    if self._repo is not None
                    else load_character_or_404(self._state, character_id)
                )
            except FileNotFoundError as exc:
                raise ResourceNotFoundError(
                    f"角色不存在：{character_id}"
                ) from exc

            cur_rank = _PROMOTE_ORDER.get(char.tier_level, 0)
            target_rank = _PROMOTE_ORDER[request.target_tier_level]
            if target_rank <= cur_rank:
                raise InvalidOperationError(
                    f"角色当前已为 {char.tier_level}，"
                    f"无法晋升/降级为 {request.target_tier_level}"
                )

            updated = char.model_copy(
                update={"tier_level": request.target_tier_level}
            )
            allow_core = False
            if request.core_obsession:
                updated = updated.model_copy(
                    update={
                        "immutable_core": ImmutableCore(
                            name=char.immutable_core.name,
                            origin=char.immutable_core.origin,
                            core_obsession=request.core_obsession,
                        )
                    }
                )
                allow_core = True
            if request.evolving_profile is not None:
                updated = updated.model_copy(
                    update={"evolving_profile": request.evolving_profile}
                )
            if request.cognitive_card is not None:
                updated = updated.model_copy(
                    update={"cognitive_card": request.cognitive_card}
                )
            if request.agenda is not None:
                updated = updated.model_copy(update={"agenda": request.agenda})

            validate_character_visible_fields(
                self._context,
                self._state,
                world,
                updated,
                repo=self._repo,
                knowledge=self._knowledge,
            )
            if self._history is not None:
                self._history.ensure_repo()
            try:
                self._state.commit(
                    StateWrites(
                        characters=[updated],
                        allow_immutable_core_change=allow_core,
                    )
                )
            except StateError as exc:
                raise InvalidOperationError(str(exc)) from exc
            if self._history is not None:
                self._history.commit(
                    "promote_character",
                    summary=f"{updated.immutable_core.name} -> {updated.tier_level}",
                    day=world.clock.current_day,
                )
            return updated

    # ------------------------------------------------------------------ 内部辅助
    def _load_world(self) -> World:
        return (
            self._repo.get_world()
            if self._repo is not None
            else self._state.load_world()
        )

    def _list_characters(self) -> list[Character]:
        return (
            self._repo.list_characters()
            if self._repo is not None
            else self._state.list_characters()
        )

    def _list_factions(self) -> list[Faction]:
        return (
            self._repo.list_factions()
            if self._repo is not None
            else self._state.list_factions()
        )

    def _list_locations(self) -> list[Location]:
        return (
            self._repo.list_locations()
            if self._repo is not None
            else self._state.list_locations()
        )

    def _list_items(self) -> list[Item]:
        return (
            self._repo.list_items()
            if self._repo is not None
            else self._state.list_items()
        )

    def _list_facts(self) -> list[Fact]:
        return (
            self._repo.list_facts()
            if self._repo is not None
            else self._state.list_facts()
        )

    def _list_scenes(self) -> list[Any]:
        return (
            self._repo.list_scenes()
            if self._repo is not None
            else self._state.list_scenes()
        )

    def _plan_lod(
        self,
        *,
        characters: Sequence[Character],
        factions: Sequence[Faction],
        scenes: Sequence[Any],
        include_ids: Sequence[str],
        exclude_ids: Sequence[str],
        max_calls: int | None,
    ) -> dict[str, Any]:
        budget = max_calls or self._settings.timeskip_max_calls
        active_scenes = [sc for sc in scenes if sc.status == "ACTIVE"]
        suspended_scenes = [sc for sc in scenes if sc.status == "SUSPENDED"]
        active_scene_ids = [sc.scene_id for sc in active_scenes]
        blocked_reason = (
            f"存在进行中的场景 {', '.join(active_scene_ids)}，"
            "快进前请先喊卡结算或挂起"
            if active_scenes
            else None
        )

        # 挂起场景中的参与者同样视为镜头内冻结（L0），不参与快进推演或冲突检测。
        on_stage_ids = {
            pid
            for sc in (*active_scenes, *suspended_scenes)
            for pid in sc.participants
        }
        include_set = set(include_ids)
        exclude_set = set(exclude_ids)

        l0_ids: list[str] = []
        l1_candidates: list[Character] = []
        l3_ids: list[str] = []

        for char in characters:
            if not char.status.alive:
                continue
            if char.id in on_stage_ids:
                l0_ids.append(char.id)
                continue
            if char.id in include_set or (
                char.tier_level in {"protagonist", "major"}
                and char.id not in exclude_set
            ):
                l1_candidates.append(char)
            else:
                l3_ids.append(char.id)

        def _last_active(cid: str) -> int:
            return (
                self._repo.character_last_active_day(cid)
                if self._repo is not None
                else 0
            )

        tier_rank = {"protagonist": 0, "major": 1, "minor": 2, "extra": 3}
        l1_candidates.sort(
            key=lambda c: (
                0 if c.id in include_set else 1,
                tier_rank.get(c.tier_level, 3),
                -_last_active(c.id),
                c.id,
            )
        )
        l1_ids = [c.id for c in l1_candidates]

        sorted_factions = sorted(
            factions,
            key=lambda f: (-f.strength.size_level, -len(f.members), f.id),
        )
        l2_ids = [f.id for f in sorted_factions]

        l2_batch_size = self._settings.sim_faction_batch_size
        l1_batch_size = self._settings.sim_batch_size

        l2_batches = _chunk_list(l2_ids, l2_batch_size)
        kept_l1 = list(l1_ids)
        degraded_ids: list[str] = []

        while (
            len(l2_batches) + math.ceil(len(kept_l1) / l1_batch_size) > budget
            and kept_l1
        ):
            dropped = kept_l1.pop()
            degraded_ids.append(dropped)
            l3_ids.append(dropped)

        if len(l2_batches) > budget and l2_ids:
            l2_batches = _split_evenly(l2_ids, budget)

        l1_batches = _chunk_list(kept_l1, l1_batch_size)
        estimated_calls = len(l2_batches) + len(l1_batches)

        return {
            "blocked_reason": blocked_reason,
            "active_scene_ids": active_scene_ids,
            "suspended_scene_ids": [sc.scene_id for sc in suspended_scenes],
            "l0_ids": sorted(l0_ids),
            "l1_ids": l1_ids,
            "l1_batches": l1_batches,
            "l2_ids": l2_ids,
            "l2_batches": l2_batches,
            "l3_ids": sorted(dict.fromkeys(l3_ids)),
            "degraded_ids": degraded_ids,
            "estimated_calls": estimated_calls,
            "max_calls": budget,
            "within_budget": estimated_calls <= budget,
        }

    def _cost_budget_reached(self, handle: OperationHandle | None) -> bool:
        limit = self._settings.timeskip_max_cost_usd
        if limit is None or self._usage is None or handle is None:
            return False
        summary = self._usage.summary_for(handle)
        return summary.cost_usd >= limit

    @staticmethod
    def _recover_light_injuries(character: Character, days: int) -> None:
        if not character.status.alive or days < 3:
            return
        if character.status.hp in _LIGHT_INJURY_HPS:
            character.status.hp = "健康"
        if character.status.debuffs:
            character.status.debuffs = [
                d for d in character.status.debuffs if d not in _LIGHT_INJURY_DEBUFFS
            ]

    def _advance_character_travel(
        self,
        character: Character,
        days: int,
        *,
        end_day: int,
        locations: Mapping[str, Location],
    ) -> WorldEvent | None:
        agenda = character.agenda
        if agenda is None or agenda.location_intent_id is None:
            return None
        target_id = agenda.location_intent_id
        target_loc = locations.get(target_id)
        if target_loc is None:
            agenda.location_intent_id = None
            agenda.travel_days_progress = 0
            return None

        if character.location_id == target_id:
            agenda.location_intent_id = None
            agenda.travel_days_progress = 0
            return None

        if character.location_id is None or character.location_id not in locations:
            character.location_id = target_id
            character.location = target_loc.name
            agenda.location_intent_id = None
            agenda.travel_days_progress = 0
            summary = f"{character.immutable_core.name}动身抵达「{target_loc.name}」"
            evt = WorldEvent(
                id=self._memory.new_event_id("evt_mov"),
                day=end_day,
                kind="sim_step",
                summary=summary,
                location_id=target_id,
                participant_ids=[character.id],
                entity_tags=[character.id, target_id],
                importance=2,
                visible_to=[character.id],
            )
            character.memories.append(
                MemoryRef(
                    event_id=evt.id,
                    note=summary,
                    importance=2,
                    pinned=False,
                )
            )
            return evt

        path = _shortest_location_path(
            locations, character.location_id, target_id
        )
        if not path:
            return None

        budget_days = agenda.travel_days_progress + days
        cur_id = character.location_id
        for next_id, step_cost in path:
            if budget_days >= step_cost:
                budget_days -= step_cost
                cur_id = next_id
            else:
                break

        moved = cur_id != character.location_id
        cur_loc = locations[cur_id]
        character.location_id = cur_id
        character.location = cur_loc.name
        if cur_id == target_id:
            agenda.location_intent_id = None
            agenda.travel_days_progress = 0
            summary = f"{character.immutable_core.name}历经跋涉抵达「{cur_loc.name}」"
        else:
            agenda.travel_days_progress = budget_days
            if not moved:
                return None
            summary = (
                f"{character.immutable_core.name}前往「{target_loc.name}」途中，"
                f"暂抵「{cur_loc.name}」"
            )

        evt = WorldEvent(
            id=self._memory.new_event_id("evt_mov"),
            day=end_day,
            kind="sim_step",
            summary=summary,
            location_id=cur_id,
            participant_ids=[character.id],
            entity_tags=[character.id, cur_id],
            importance=2,
            visible_to=[character.id],
        )
        character.memories.append(
            MemoryRef(
                event_id=evt.id,
                note=summary,
                importance=2,
                pinned=False,
            )
        )
        return evt

    @staticmethod
    def _sanitize_agenda(
        agenda: Agenda,
        locations: Mapping[str, Location],
    ) -> Agenda:
        loc_id = agenda.location_intent_id
        if loc_id is not None and loc_id not in locations:
            return agenda.model_copy(
                update={"location_intent_id": None, "travel_days_progress": 0}
            )
        return agenda

    async def _run_faction_batch(
        self,
        *,
        world: World,
        faction_ids: Sequence[str],
        fac_map: Mapping[str, Faction],
        char_map: Mapping[str, Character],
        locations: Mapping[str, Location],
        power_system: Any,
        days: int,
        start_day: int,
        end_day: int,
        end_time_desc: str,
        active_rumors: Sequence[str],
    ) -> FactionSimBatchOutput:
        factions_batch: list[dict[str, Any]] = []
        lore_entries = self._lore.match(
            " ".join(fac_map[fid].name for fid in faction_ids),
            allow_referee_only=False,
        )
        for fid in faction_ids:
            fac = fac_map[fid]
            hq_name = (
                locations[fac.hq_location_id].name
                if fac.hq_location_id and fac.hq_location_id in locations
                else None
            )
            top_realm_name = None
            if fac.strength.top_realm_id and power_system is not None:
                realm = power_system.realm_by_id(fac.strength.top_realm_id)
                if realm is not None:
                    top_realm_name = realm.name
            major_members: list[dict[str, Any]] = []
            minor_members: list[dict[str, Any]] = []
            for member in fac.members:
                c = char_map.get(member.character_id)
                if c is None or not c.status.alive:
                    continue
                entry = {
                    "id": c.id,
                    "name": c.immutable_core.name,
                    "rank": member.rank,
                    "location_name": c.location,
                }
                if c.tier_level in {"protagonist", "major"}:
                    major_members.append(entry)
                elif c.tier_level == "minor":
                    minor_members.append(entry)
            factions_batch.append(
                {
                    "id": fac.id,
                    "name": fac.name,
                    "description": fac.description,
                    "hq_location_id": fac.hq_location_id,
                    "hq_location_name": hq_name,
                    "size_level": fac.strength.size_level,
                    "top_realm_name": top_realm_name,
                    "relations": dict(fac.relations),
                    "agenda": (
                        fac.agenda.model_dump(mode="json")
                        if fac.agenda is not None
                        else None
                    ),
                    "major_members": major_members,
                    "minor_members": minor_members,
                }
            )

        prompt = self._context.render(
            "sim_faction_batch.j2",
            days=days,
            start_day=start_day,
            end_day=end_day,
            end_time_desc=end_time_desc,
            tone=world.meta.tone,
            world_rules=world.world_rules,
            public_rumors=active_rumors,
            factions_batch=factions_batch,
            known_locations=[
                {
                    "id": loc.id,
                    "name": loc.name,
                    "kind": loc.kind,
                    "danger_level": loc.danger_level,
                }
                for loc in sorted(locations.values(), key=lambda x: x.id)
            ],
            known_factions=[
                {"id": f.id, "name": f.name}
                for f in sorted(fac_map.values(), key=lambda x: x.id)
            ],
            lore_entries=lore_entries,
        )
        return await self._gateway.complete_structured(
            [{"role": "user", "content": prompt}],
            FactionSimBatchOutput,
            tier="fast",
            temperature=0.6,
            operation="timeskip_sim",
        )

    async def _run_character_batch(
        self,
        *,
        world: World,
        character_ids: Sequence[str],
        char_map: Mapping[str, Character],
        fac_map: Mapping[str, Faction],
        locations: Mapping[str, Location],
        items: Mapping[str, Item],
        facts: Sequence[Fact],
        power_system: Any,
        faction_updates: Sequence[FactionSimUpdate],
        days: int,
        start_day: int,
        end_day: int,
        end_time_desc: str,
        active_rumors: Sequence[str],
    ) -> CharacterSimBatchOutput:
        characters_batch: list[dict[str, Any]] = []
        lore_seeds: list[str] = []
        for cid in character_ids:
            char = char_map[cid]
            lore_seeds.append(char.immutable_core.name)
            lore_seeds.append(char.location)
            tier_label = (
                power_system.format_realm_label(
                    char.progression.realm_id, char.progression.stage_index
                )
                if power_system is not None
                and char.progression.realm_id is not None
                else char.progression.tier
            )
            held_items = [
                items[iid].name for iid in char.item_ids if iid in items
            ]
            fac_names = [
                fac_map[fid].name for fid in char.faction_ids if fid in fac_map
            ]
            recent_memories = [m.note for m in char.memories[-5:]]
            known_facts = [
                fact.content
                for fact in facts
                if fact.secrecy != "public"
                and self._knowledge.knows(char.id, fact)
            ]
            nearby_minors = [
                {"id": other.id, "name": other.immutable_core.name}
                for other in char_map.values()
                if other.id != char.id
                and other.status.alive
                and other.tier_level == "minor"
                and char.location_id is not None
                and other.location_id == char.location_id
            ]
            characters_batch.append(
                {
                    "id": char.id,
                    "name": char.immutable_core.name,
                    "tier_level": char.tier_level,
                    "location_id": char.location_id,
                    "location_name": char.location,
                    "hp": char.status.hp,
                    "debuffs": list(char.status.debuffs),
                    "tier_label": tier_label,
                    "exp_progress": char.progression.exp_progress,
                    "bottleneck_locked": char.progression.bottleneck.locked,
                    "bottleneck_requirement": (
                        char.progression.bottleneck.requirement
                    ),
                    "core_obsession": char.immutable_core.core_obsession,
                    "identity": char.evolving_profile.identity,
                    "temperament": char.evolving_profile.temperament,
                    "current_goal": char.cognitive_card.current_goal,
                    "faction_names": fac_names,
                    "held_items": held_items,
                    "agenda": (
                        char.agenda.model_dump(mode="json")
                        if char.agenda is not None
                        else None
                    ),
                    "recent_memories": recent_memories,
                    "known_facts": known_facts,
                    "nearby_minors": nearby_minors,
                }
            )

        lore_entries = self._lore.match(
            " ".join(lore_seeds),
            allow_referee_only=False,
        )
        prompt = self._context.render(
            "sim_character_batch.j2",
            days=days,
            start_day=start_day,
            end_day=end_day,
            end_time_desc=end_time_desc,
            tone=world.meta.tone,
            world_rules=world.world_rules,
            public_rumors=active_rumors,
            faction_summaries=faction_updates,
            characters_batch=characters_batch,
            known_locations=[
                {"id": loc.id, "name": loc.name}
                for loc in sorted(locations.values(), key=lambda x: x.id)
            ],
            known_items=[
                {
                    "id": item.id,
                    "name": item.name,
                    "kind": item.kind,
                    "unique": item.unique,
                    "holder_character_id": item.holder_character_id,
                    "location_id": item.location_id,
                }
                for item in sorted(items.values(), key=lambda x: x.id)
            ],
            lore_entries=lore_entries,
        )
        return await self._gateway.complete_structured(
            [{"role": "user", "content": prompt}],
            CharacterSimBatchOutput,
            tier="fast",
            temperature=0.6,
            operation="timeskip_sim",
        )

    def _is_public_rumor_safe(
        self,
        content: str,
        *,
        world: World,
        scenes: Sequence[Any],
        active_rumors: Sequence[str],
    ) -> bool:
        allowed = self._context.public_rumor_allowlist(scenes, active_rumors)
        public_facts = self._knowledge.public_fact_phrases()
        forbidden_thoughts = [
            thought
            for sc in scenes
            for thought in self._context.other_private_thoughts(sc)
        ]
        try:
            self._context.assert_no_world_secret(
                content,
                scenes,
                allowed_phrases=allowed,
                allowed_truth_phrases=public_facts,
                forbidden_private_thoughts=forbidden_thoughts,
            )
            self._knowledge.assert_observer_text_safe(
                content,
                None,
                allowed_phrases=[*allowed, *public_facts],
                forbidden_private_thoughts=forbidden_thoughts,
                include_all_non_public=True,
                location="世界模拟传闻草案",
            )
        except ContextIsolationError:
            return False
        return True

    def _check_observer_secondary_safety(
        self,
        text: str,
        *,
        char: Character,
        world: World,
        scenes: Sequence[Any],
        facts: Sequence[Fact],
        hidden_names: Sequence[str],
        batch_entity_scope: Iterable[str],
        other_thoughts: Sequence[str],
        other_agendas: Sequence[str],
        field_label: str,
        end_day: int,
        existing_pending_fact_ids: set[str],
    ) -> tuple[bool, str | None, Proposal | None]:
        """ADR-V17-05：天道视角批量输出写回角色前必须按目标角色二次安检。"""
        spec = self._knowledge.security_spec_for(
            char,
            extra_entity_ids=batch_entity_scope,
        )
        public_facts = self._knowledge.public_fact_phrases()
        allowed = [
            *char.revealed_phrases,
            *spec.allowed_phrases,
            *public_facts,
        ]
        known = self._context.character_known_phrases(char)
        forbidden_thoughts = list(
            dict.fromkeys([*spec.forbidden_private_thoughts, *other_thoughts])
        )
        # 额外收集全体非公开 Fact 短语（覆盖可能跨批次出现的他者秘密）
        extra_secret_phrases: list[str] = list(hidden_names)
        matched_fact: Fact | None = None
        for fact in facts:
            if fact.secrecy == "public" or self._knowledge.knows(char.id, fact):
                continue
            terms = [*split_fact_clauses(fact.content), *fact.keywords]
            for term in terms:
                if term and term not in extra_secret_phrases:
                    extra_secret_phrases.append(term)
            if matched_fact is None:
                for term in terms:
                    if term and term not in allowed and contains_secret(text, term):
                        matched_fact = fact
                        break

        for phrase in other_agendas:
            if phrase and phrase not in known and contains_secret(text, phrase):
                return (
                    False,
                    f"已拦截写回「{char.immutable_core.name}」{field_label}中的他人秘密议程",
                    None,
                )

        try:
            self._context.assert_agent_output_safe(
                text,
                world,
                allowed_phrases=allowed,
                known_phrases=known,
                extra_secret_phrases=extra_secret_phrases,
                forbidden_private_thoughts=forbidden_thoughts,
                location=f"{char.immutable_core.name} 的{field_label}",
            )
            self._knowledge.assert_observer_text_safe(
                text,
                char,
                extra_entity_ids=batch_entity_scope,
                allowed_phrases=allowed,
                forbidden_private_thoughts=forbidden_thoughts,
                location=f"{char.immutable_core.name} 的{field_label}",
            )
        except ContextIsolationError:
            proposal: Proposal | None = None
            if (
                matched_fact is not None
                and matched_fact.id not in existing_pending_fact_ids
            ):
                existing_pending_fact_ids.add(matched_fact.id)
                proposal = Proposal(
                    id=self._proposals.new_proposal_id(),
                    kind="publicize_fact",
                    title=f"二次安检提示公开化：{matched_fact.id}",
                    summary=(
                        f"世界模拟在「{char.immutable_core.name}」的输出中提及了"
                        "尚未对其公开的事实，已拦截写回；如需普及请审批公开。"
                    ),
                    reason="ADR-V17-05 观察者二次安检拦截",
                    payload={"fact_id": matched_fact.id},
                    source="world_sim",
                    created_day=end_day,
                )
            return (
                False,
                f"已拦截写回「{char.immutable_core.name}」{field_label}中的未授权秘密或他人内心",
                proposal,
            )
        return True, None, None

    @staticmethod
    def _collect_scope_entities(
        characters: Iterable[Character],
        factions: Iterable[Faction],
        locations: Mapping[str, Location],
        items: Mapping[str, Item],
    ) -> list[str]:
        scope: list[str] = []
        for c in characters:
            scope.append(c.id)
        for f in factions:
            scope.append(f.id)
        scope.extend(locations.keys())
        scope.extend(items.keys())
        return scope

    @staticmethod
    def _other_agenda_phrases(
        char_map: Mapping[str, Character],
        fac_map: Mapping[str, Faction],
        *,
        exclude_char_id: str,
    ) -> list[str]:
        phrases: list[str] = []
        for cid, other in char_map.items():
            if cid == exclude_char_id or other.agenda is None:
                continue
            goal = other.agenda.long_term_goal.strip()
            if len(goal) >= 6:
                phrases.append(goal)
            for step in other.agenda.current_plan:
                desc = step.description.strip()
                if len(desc) >= 6:
                    phrases.append(desc)
        # 所属势力之外其他势力的长期议程也视为天道视角秘密
        char_factions = set(char_map[exclude_char_id].faction_ids)
        for fid, fac in fac_map.items():
            if fid in char_factions or fac.agenda is None:
                continue
            goal = fac.agenda.long_term_goal.strip()
            if len(goal) >= 6:
                phrases.append(goal)
        return phrases

    def _append_daily_record(
        self,
        *,
        char: Character,
        brief_text: str,
        memory_note: str | None,
        end_day: int,
        exp_gained: int,
        new_events: list[WorldEvent],
    ) -> DailyBrief:
        note_body = memory_note or brief_text
        daily_note = f"【第{end_day}天·日常】{note_body}"
        char.private_memory.append(daily_note)
        tags: list[str] = [char.id, *char.faction_ids]
        if char.location_id is not None:
            tags.append(char.location_id)
        evt = WorldEvent(
            id=self._memory.new_event_id("evt_daily"),
            day=end_day,
            kind="daily",
            summary=daily_note,
            location_id=char.location_id,
            participant_ids=[char.id],
            entity_tags=tags,
            importance=2,
            visible_to=[char.id],
        )
        new_events.append(evt)
        char.memories.append(
            MemoryRef(
                event_id=evt.id,
                note=daily_note,
                importance=2,
                pinned=False,
            )
        )
        return DailyBrief(
            character_id=char.id,
            name=char.immutable_core.name,
            brief=brief_text,
            exp_gained=exp_gained,
            exp_progress=char.progression.exp_progress,
            bottleneck_locked=char.progression.bottleneck.locked,
        )

    def _convert_sim_proposal(
        self,
        *,
        draft: SimProposalDraft,
        owner_char: Character,
        char_map: Mapping[str, Character],
        items: Mapping[str, Item],
        locations: Mapping[str, Location],
        facts: Sequence[Fact],
        power_system: Any,
        end_day: int,
        source_event_id: str | None,
    ) -> Proposal | None:
        fact_ids = {f.id for f in facts}
        target_cid = draft.target_character_id or owner_char.id
        if target_cid not in char_map:
            return None

        payload: dict[str, Any] = {}
        if draft.kind == "death":
            if not char_map[target_cid].status.alive:
                return None
            payload = {"character_id": target_cid, "reason": draft.reason}
        elif draft.kind == "item_transfer":
            if draft.item_id is None or draft.item_id not in items:
                return None
            if (
                draft.to_character_id is not None
                and draft.to_character_id not in char_map
            ):
                return None
            if (
                draft.to_location_id is not None
                and draft.to_location_id not in locations
            ):
                return None
            if (
                draft.to_character_id is not None
                and draft.to_location_id is not None
            ):
                return None
            payload = {
                "item_id": draft.item_id,
                "from_character_id": draft.from_character_id,
                "to_character_id": draft.to_character_id or owner_char.id,
                "to_location_id": draft.to_location_id,
                "summary": draft.summary,
            }
            if draft.to_location_id is not None and draft.to_character_id is None:
                payload["to_character_id"] = None
        elif draft.kind == "breakthrough":
            if (
                draft.target_realm_id is not None
                and power_system is not None
                and power_system.realm_by_id(draft.target_realm_id) is None
            ):
                return None
            if not draft.target_realm_id and not draft.new_tier:
                return None
            payload = {
                "character_id": target_cid,
                "target_realm_id": draft.target_realm_id,
                "target_stage_index": draft.target_stage_index,
                "new_tier": draft.new_tier,
            }
        elif draft.kind == "publicize_fact":
            if draft.fact_id is None or draft.fact_id not in fact_ids:
                return None
            payload = {"fact_id": draft.fact_id}
        elif draft.kind == "evolution":
            if draft.evolving_profile is None:
                return None
            payload = {
                "character_id": target_cid,
                "evolving_profile": draft.evolving_profile.model_dump(
                    mode="json"
                ),
            }
        else:
            return None

        return Proposal(
            id=self._proposals.new_proposal_id(),
            kind=draft.kind,
            title=draft.title,
            summary=draft.summary,
            reason=draft.reason,
            payload=payload,
            source="world_sim",
            source_event_id=source_event_id,
            created_day=end_day,
        )

    def _detect_conflicts(
        self,
        *,
        char_map: Mapping[str, Character],
        fac_map: Mapping[str, Faction],
        locations: Mapping[str, Location],
        items: Mapping[str, Item],
        l1_ids: Sequence[str],
        moved_ids: set[str],
        char_item_interests: Mapping[str, str],
        end_day: int,
        frozen_ids: set[str] | frozenset[str] = frozenset(),
    ) -> list[ConflictHook]:
        hooks: list[ConflictHook] = []
        seen_keys: set[tuple[Any, ...]] = set()

        def add_hook(hook: ConflictHook) -> None:
            key = (
                hook.kind,
                hook.location_id,
                frozenset(hook.participant_ids),
                hook.related_item_id,
            )
            if key in seen_keys:
                return
            seen_keys.add(key)
            hooks.append(hook)

        # 1. 争夺同一 unique 物品
        interested_by_item: dict[str, list[str]] = {}
        for cid, item_id in char_item_interests.items():
            item = items.get(item_id)
            if item is not None and item.unique:
                interested_by_item.setdefault(item_id, []).append(cid)

        for item in items.values():
            if not item.unique:
                continue
            contenders = [
                cid
                for cid in interested_by_item.get(item.id, ())
                if cid not in frozen_ids
            ]
            if (
                item.holder_character_id is not None
                and item.holder_character_id not in frozen_ids
                and item.holder_character_id in char_map
                and char_map[item.holder_character_id].status.alive
                and contenders
                and item.holder_character_id not in contenders
            ):
                contenders.insert(0, item.holder_character_id)
            # 无主 unique 物品所在地有多个 L1 相遇也触发争夺
            if (
                not contenders
                and item.location_id is not None
                and item.holder_character_id is None
            ):
                at_item_loc = [
                    cid
                    for cid in l1_ids
                    if char_map[cid].location_id == item.location_id
                ]
                if len(at_item_loc) >= 2:
                    contenders = at_item_loc
            if len(contenders) >= 2:
                loc_id = item.location_id or char_map[contenders[0]].location_id
                loc_name = (
                    locations[loc_id].name
                    if loc_id and loc_id in locations
                    else char_map[contenders[0]].location
                )
                names = "、".join(
                    char_map[cid].immutable_core.name for cid in contenders[:4]
                )
                add_hook(
                    ConflictHook(
                        id=f"hook_{uuid.uuid4().hex[:8]}",
                        kind="unique_item_contest",
                        priority=5,
                        title=f"争夺唯一异宝「{item.name}」",
                        location_id=loc_id,
                        location_name=loc_name,
                        participant_ids=contenders[:4],
                        initial_conflict=(
                            f"{names}同时盯上了唯一关键物品「{item.name}」，"
                            "局势一触即发。"
                        ),
                        suggested_hidden_truth=(
                            f"「{item.name}」暗藏额外反噬或真正认主条件，强取者未必能掌控。"
                        ),
                        related_item_id=item.id,
                        created_day=end_day,
                    )
                )

        # 2. 同地势力敌对 / 对峙
        alive_by_loc: dict[str, list[Character]] = {}
        for char in char_map.values():
            if (
                char.status.alive
                and char.id not in frozen_ids
                and char.location_id is not None
            ):
                alive_by_loc.setdefault(char.location_id, []).append(char)

        for loc_id, chars_here in alive_by_loc.items():
            loc = locations.get(loc_id)
            loc_name = loc.name if loc is not None else loc_id
            if len(chars_here) >= 2:
                hostile_pairs: list[tuple[Character, Character, str, str]] = []
                for idx, left in enumerate(chars_here):
                    for right in chars_here[idx + 1 :]:
                        for lf in left.faction_ids:
                            f_left = fac_map.get(lf)
                            if f_left is None:
                                continue
                            for rf in right.faction_ids:
                                if lf == rf:
                                    continue
                                f_right = fac_map.get(rf)
                                if f_right is None:
                                    continue
                                rel = (
                                    f_left.relations.get(rf)
                                    or f_right.relations.get(lf)
                                )
                                if rel in {"hostile", "rival"}:
                                    hostile_pairs.append((left, right, lf, rf))
                if hostile_pairs:
                    participants = sorted(
                        {
                            c.id
                            for pair in hostile_pairs
                            for c in (pair[0], pair[1])
                        }
                    )[:4]
                    rel_factions = sorted(
                        {
                            fid
                            for pair in hostile_pairs
                            for fid in (pair[2], pair[3])
                        }
                    )
                    names = "、".join(
                        char_map[cid].immutable_core.name for cid in participants
                    )
                    fac_names = " 与 ".join(
                        fac_map[fid].name for fid in rel_factions[:2]
                    )
                    add_hook(
                        ConflictHook(
                            id=f"hook_{uuid.uuid4().hex[:8]}",
                            kind="hostile_factions",
                            priority=4,
                            title=f"{loc_name} · 敌对势力狭路相逢",
                            location_id=loc_id,
                            location_name=loc_name,
                            participant_ids=participants,
                            initial_conflict=(
                                f"{fac_names}互为敌对/竞争势力，"
                                f"{names}在「{loc_name}」正面相遇。"
                            ),
                            suggested_hidden_truth=(
                                f"双方势力在「{loc_name}」另有暗中部署，现场或许只是试探。"
                            ),
                            related_faction_ids=rel_factions,
                            created_day=end_day,
                        )
                    )

        # 3. L1 同地相交（co_location）
        l1_set = set(l1_ids)
        for loc_id, chars_here in alive_by_loc.items():
            l1_here = [c for c in chars_here if c.id in l1_set]
            if len(l1_here) < 2:
                continue
            loc = locations.get(loc_id)
            loc_name = loc.name if loc is not None else loc_id
            has_tension = False
            for idx, left in enumerate(l1_here):
                for right in l1_here[idx + 1 :]:
                    rel_l = left.relationships.get(right.id)
                    rel_r = right.relationships.get(left.id)
                    if (rel_l and rel_l.trust < 0) or (rel_r and rel_r.trust < 0):
                        has_tension = True
                        break
            has_travel = any(c.id in moved_ids for c in l1_here)
            danger = loc.danger_level if loc is not None else 0
            priority = 4 if (has_tension or has_travel) else (3 if danger >= 2 else 2)
            participants = [c.id for c in l1_here[:4]]
            names = "、".join(c.immutable_core.name for c in l1_here[:4])
            add_hook(
                ConflictHook(
                    id=f"hook_{uuid.uuid4().hex[:8]}",
                    kind="co_location",
                    priority=priority,
                    title=f"{loc_name} · 要员汇合",
                    location_id=loc_id,
                    location_name=loc_name,
                    participant_ids=participants,
                    initial_conflict=(
                        f"{names}同时现身于「{loc_name}」，各自带着议程与暗流碰面。"
                    ),
                    suggested_hidden_truth=(
                        f"「{loc_name}」近期看似平静，实则已有第三方势力在暗处窥伺。"
                    ),
                    created_day=end_day,
                )
            )

        hooks.sort(key=lambda h: (-h.priority, h.kind, h.id))
        return hooks

    @staticmethod
    def _evaluate_commitments(
        *,
        commitments: Sequence[Commitment],
        char_map: Mapping[str, Character],
        fac_map: Mapping[str, Faction],
        locations: Mapping[str, Location],
        facts_map: Mapping[str, Fact],
        end_day: int,
        frozen_ids: set[str] | frozenset[str],
    ) -> tuple[list[Commitment], list[ConflictHook]]:
        updated: list[Commitment] = []
        hooks: list[ConflictHook] = []
        for cmt in commitments:
            if cmt.status != "pending":
                continue
            is_due = end_day >= cmt.deadline_day
            is_pre_warn = (
                not is_due
                and cmt.warn_days_before > 0
                and end_day >= max(1, cmt.deadline_day - cmt.warn_days_before)
                and not cmt.warned_pre_due
            )
            if not is_due and not is_pre_warn:
                continue

            participants: list[str] = []
            for pid in cmt.party_ids:
                if pid in char_map and char_map[pid].status.alive:
                    if pid not in frozen_ids and pid not in participants:
                        participants.append(pid)
                elif pid in fac_map:
                    for member in fac_map[pid].members:
                        cid = member.character_id
                        if (
                            cid in char_map
                            and char_map[cid].status.alive
                            and cid not in frozen_ids
                            and cid not in participants
                        ):
                            participants.append(cid)
                            break
            if not participants:
                participants = [
                    c.id
                    for c in char_map.values()
                    if c.status.alive and c.id not in frozen_ids
                ][:2]
            if not participants:
                continue

            loc_id = cmt.location_id or char_map[participants[0]].location_id
            loc_name = (
                locations[loc_id].name
                if loc_id and loc_id in locations
                else char_map[participants[0]].location
            )
            secret_fact = (
                facts_map.get(cmt.secrecy_fact_id)
                if cmt.secrecy_fact_id is not None
                else None
            )
            is_secret_cmt = (
                secret_fact is not None and secret_fact.secrecy != "public"
            )
            days_left = cmt.deadline_day - end_day
            if is_due:
                priority = 5
                title = f"约定到期：{cmt.title}"
                conflict_text = (
                    f"第 {cmt.deadline_day} 天之约期至，相关方齐聚「{loc_name}」，"
                    "一场履约与了断已无可回避。"
                    if is_secret_cmt
                    else f"世界级约定「{cmt.title}」期至（第 {cmt.deadline_day} 天），"
                    f"赌注：{cmt.stakes}。"
                )
                if end_day > cmt.deadline_day:
                    updated.append(cmt.model_copy(update={"status": "expired"}))
            else:
                priority = 4
                title = f"约定将至（余 {days_left} 天）：{cmt.title}"
                conflict_text = (
                    f"距一桩暗中约定仅余 {days_left} 天，"
                    f"各方在「{loc_name}」暗潮涌动。"
                    if is_secret_cmt
                    else f"「{cmt.title}」距第 {cmt.deadline_day} 天期限"
                    f"仅余 {days_left} 天（赌注：{cmt.stakes}），各方筹谋进入倒计时。"
                )
                updated.append(cmt.model_copy(update={"warned_pre_due": True}))

            suggested_truth = (
                secret_fact.content
                if is_secret_cmt and secret_fact is not None
                else f"约定背后另有隐藏筹码：{cmt.stakes}"
            )
            hooks.append(
                ConflictHook(
                    id=f"hook_{uuid.uuid4().hex[:8]}",
                    kind="commitment_due",
                    priority=priority,
                    title=(
                        f"秘密约定触及期限（{loc_name}）"
                        if is_secret_cmt
                        else title
                    ),
                    location_id=loc_id,
                    location_name=loc_name,
                    participant_ids=participants[:4],
                    initial_conflict=conflict_text,
                    suggested_hidden_truth=suggested_truth,
                    related_commitment_id=cmt.id,
                    created_day=end_day,
                )
            )
        return updated, hooks

    @staticmethod
    def _new_character_id(existing_ids: set[str]) -> str:
        for _ in range(32):
            candidate = f"char_{uuid.uuid4().hex[:8]}"
            if candidate not in existing_ids:
                return candidate
        raise RuntimeError("无法生成唯一角色 ID")

    @staticmethod
    def _pick_extra_name(
        explicit_name: str | None,
        existing_names: set[str],
        *,
        seed_offset: int,
    ) -> str:
        if explicit_name and explicit_name.strip():
            return explicit_name.strip()
        for step in range(100):
            idx = seed_offset + step
            surname = _EXTRA_SURNAMES[idx % len(_EXTRA_SURNAMES)]
            role = _EXTRA_ROLES[(idx // len(_EXTRA_SURNAMES)) % len(_EXTRA_ROLES)]
            suffix = "" if step < len(_EXTRA_SURNAMES) else str(step)
            candidate = f"{surname}{role[:2]}{suffix}"
            if candidate not in existing_names:
                return candidate
        return f"路人_{uuid.uuid4().hex[:4]}"


def _chunk_list(items: Sequence[str], size: int) -> list[list[str]]:
    if not items:
        return []
    return [list(items[i : i + size]) for i in range(0, len(items), size)]


def _split_evenly(items: Sequence[str], buckets: int) -> list[list[str]]:
    if not items or buckets <= 0:
        return []
    count = min(buckets, len(items))
    q, r = divmod(len(items), count)
    result: list[list[str]] = []
    start = 0
    for idx in range(count):
        step = q + (1 if idx < r else 0)
        result.append(list(items[start : start + step]))
        start += step
    return result


def _shortest_location_path(
    locations: Mapping[str, Location],
    start_id: str,
    target_id: str,
) -> list[tuple[str, int]]:
    """Dijkstra 最短路：优先使用有向 adjacent，缺省时兼容反向边。"""
    neighbors: dict[str, dict[str, int]] = {lid: {} for lid in locations}
    for loc in locations.values():
        for dst, cost in loc.adjacent.items():
            if dst in locations:
                neighbors[loc.id][dst] = cost
                neighbors[dst].setdefault(loc.id, cost)

    dist: dict[str, int] = {start_id: 0}
    prev: dict[str, tuple[str, int]] = {}
    heap: list[tuple[int, str]] = [(0, start_id)]
    while heap:
        cur_cost, cur = heapq.heappop(heap)
        if cur == target_id:
            break
        if cur_cost > dist.get(cur, 10**9):
            continue
        for nxt, weight in neighbors.get(cur, {}).items():
            cand = cur_cost + weight
            if cand < dist.get(nxt, 10**9):
                dist[nxt] = cand
                prev[nxt] = (cur, weight)
                heapq.heappush(heap, (cand, nxt))

    if target_id not in prev:
        return []
    steps: list[tuple[str, int]] = []
    cursor = target_id
    while cursor != start_id:
        parent, cost = prev[cursor]
        steps.append((cursor, cost))
        cursor = parent
    steps.reverse()
    return steps
