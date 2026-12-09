"""V2.0 M21 统一待审批提案队列服务：7 类高影响变更的原子落盘与事件记录。"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Any, Literal

from pydantic import ValidationError

from app.core.context_builder import ContextBuilder
from app.core.state_manager import StateError, StateManager, StateWrites
from app.schemas.character import Character, EvolvingProfile
from app.schemas.entities import Faction, FactionMember, Item
from app.schemas.events import MemoryRef, WorldEvent
from app.schemas.knowledge import Acquaintance, Fact
from app.schemas.proposals import (
    Proposal,
    ProposalKind,
    ProposalStatus,
    ResolveProposalResponse,
)
from app.schemas.world import World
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
from app.services.knowledge_service import KnowledgeService
from app.services.memory_service import MemoryService
from app.services.scene_locks import SceneLocks

if TYPE_CHECKING:
    from app.core.world_repository import WorldRepository


class ProposalService:
    """统一管理 `proposals/prop_*.json` 的查询、审批、驳回与清理。"""

    def __init__(
        self,
        *,
        state: StateManager,
        locks: SceneLocks,
        context: ContextBuilder,
        repo: WorldRepository | None = None,
        knowledge: KnowledgeService | None = None,
        memory: MemoryService | None = None,
        history: HistoryService | None = None,
    ) -> None:
        self._state = state
        self._locks = locks
        self._context = context
        self._repo = repo
        self._knowledge = knowledge or KnowledgeService(
            state=state, repo=repo, context=context
        )
        self._memory = memory or MemoryService(
            state=state, repo=repo, knowledge=self._knowledge, context=context
        )
        self._history = history

    @staticmethod
    def new_proposal_id() -> str:
        return f"prop_{uuid.uuid4().hex[:8]}"

    def list_proposals(
        self,
        *,
        status: ProposalStatus | None = None,
        kind: ProposalKind | None = None,
        source_scene_id: str | None = None,
    ) -> list[Proposal]:
        if self._repo is not None:
            return self._repo.list_proposals(
                status=status,
                kind=kind,
                source_scene_id=source_scene_id,
            )
        items = self._state.list_proposals()
        result: list[Proposal] = []
        for item in items:
            if status is not None and item.status != status:
                continue
            if kind is not None and item.kind != kind:
                continue
            if (
                source_scene_id is not None
                and item.source_scene_id != source_scene_id
            ):
                continue
            result.append(item)
        result.sort(
            key=lambda item: (
                0 if item.status == "pending" else 1,
                -item.created_day,
                item.id,
            )
        )
        return result

    def get_proposal(self, proposal_id: str) -> Proposal:
        try:
            if self._repo is not None:
                return self._repo.get_proposal(proposal_id)
            return self._state.load_proposal(proposal_id)
        except FileNotFoundError as exc:
            raise ResourceNotFoundError(f"提案不存在：{proposal_id}") from exc
        except ValueError as exc:
            raise InvalidOperationError(str(exc)) from exc

    async def delete_proposal(
        self,
        proposal_id: str,
        *,
        force: bool = False,
    ) -> None:
        async with self._locks.write_lock():
            proposal = self.get_proposal(proposal_id)
            if proposal.status == "pending" and not force:
                raise OperationConflictError(
                    "待审批提案不能直接删除，请先采纳/驳回或传入 force=true"
                )
            world = self._load_world()
            if self._history is not None:
                self._history.ensure_repo()
            self._state.commit(StateWrites(delete_proposal_ids=[proposal_id]))
            if self._history is not None:
                self._history.commit(
                    "delete_proposal",
                    summary=proposal.title[:40],
                    day=world.clock.current_day,
                )

    async def resolve_proposal(
        self,
        proposal_id: str,
        decision: Literal["accept", "reject"],
        *,
        override_payload: dict[str, Any] | None = None,
        resolution_note: str | None = None,
    ) -> ResolveProposalResponse:
        async with self._locks.write_lock():
            proposal = self.get_proposal(proposal_id)
            if proposal.status != "pending":
                raise OperationConflictError(
                    f"提案 {proposal_id} 状态为 {proposal.status}，无法重复审批"
                )
            world = self._load_world()
            if self._history is not None:
                self._history.ensure_repo()

            if decision == "reject":
                rejected = proposal.model_copy(
                    update={
                        "status": "rejected",
                        "resolved_day": world.clock.current_day,
                        "resolution_note": resolution_note,
                    }
                )
                self._state.commit(StateWrites(proposals=[rejected]))
                if self._history is not None:
                    self._history.commit(
                        "reject_proposal",
                        summary=rejected.title[:40],
                        day=world.clock.current_day,
                    )
                return ResolveProposalResponse(proposal=rejected, world=world)

            payload = dict(proposal.payload)
            if override_payload:
                payload.update(override_payload)

            modified_chars: list[Character] = []
            modified_factions: list[Faction] = []
            modified_items: list[Item] = []
            modified_facts: list[Fact] = []
            new_event: WorldEvent | None = None

            if proposal.kind == "death":
                char, new_event = self._apply_death(world, proposal, payload)
                modified_chars.append(char)
            elif proposal.kind == "item_transfer":
                item, touched_chars, new_event = self._apply_item_transfer(
                    world, proposal, payload
                )
                modified_items.append(item)
                modified_chars.extend(touched_chars)
            elif proposal.kind == "breakthrough":
                char, new_event = self._apply_breakthrough(
                    world, proposal, payload
                )
                modified_chars.append(char)
            elif proposal.kind == "faction_relation":
                modified_factions, new_event = self._apply_faction_relation(
                    world, payload
                )
            elif proposal.kind == "faction_membership":
                fac, char, new_event = self._apply_faction_membership(
                    world, payload
                )
                modified_factions.append(fac)
                modified_chars.append(char)
            elif proposal.kind == "publicize_fact":
                fact, touched_chars, new_event = self._apply_publicize_fact(
                    world, payload
                )
                modified_facts.append(fact)
                modified_chars.extend(touched_chars)
            elif proposal.kind == "evolution":
                char, new_event = self._apply_evolution(
                    world, proposal, payload
                )
                modified_chars.append(char)
            else:
                raise InvalidOperationError(f"不支持的提案类型：{proposal.kind}")

            accepted = proposal.model_copy(
                update={
                    "status": "accepted",
                    "payload": payload,
                    "resolved_day": world.clock.current_day,
                    "resolution_note": resolution_note,
                }
            )
            event_chunks = (
                self._memory.prepare_append_events([new_event])
                if new_event is not None
                else []
            )
            try:
                self._state.commit(
                    StateWrites(
                        characters=modified_chars,
                        factions=modified_factions,
                        items=modified_items,
                        facts=modified_facts,
                        proposals=[accepted],
                        event_chunks=event_chunks,
                    )
                )
            except StateError as exc:
                raise InvalidOperationError(str(exc)) from exc

            if self._history is not None:
                self._history.commit(
                    "accept_proposal",
                    summary=f"{accepted.kind}:{accepted.title[:30]}",
                    day=world.clock.current_day,
                )

            return ResolveProposalResponse(
                proposal=accepted,
                world=world,
                characters=modified_chars,
                factions=modified_factions,
                items=modified_items,
                facts=modified_facts,
                event=new_event,
            )

    async def batch_resolve(
        self, items: list[dict[str, Any]]
    ) -> dict[str, Any]:
        """按顺序批量审批提案，单条失败不影响其余提案提交。"""
        resolved_ids: list[str] = []
        failed: list[dict[str, str]] = []
        resolved_proposals: list[Proposal] = []
        for entry in items:
            pid = str(entry["proposal_id"])
            decision = entry["decision"]
            override_payload = entry.get("override_payload")
            resolution_note = entry.get("resolution_note")
            try:
                res = await self.resolve_proposal(
                    pid,
                    decision,
                    override_payload=override_payload,
                    resolution_note=resolution_note,
                )
                resolved_ids.append(pid)
                resolved_proposals.append(res.proposal)
            except (
                InvalidOperationError,
                OperationConflictError,
                ResourceNotFoundError,
            ) as exc:
                failed.append({"proposal_id": pid, "error": str(exc)})
        return {
            "resolved_ids": resolved_ids,
            "failed": failed,
            "proposals": resolved_proposals,
        }

    # ------------------------------------------------------------------ 内部执行
    def _load_world(self) -> World:
        if self._repo is not None:
            return self._repo.get_world()
        return self._state.load_world()

    def _load_character(self, character_id: str) -> Character:
        if self._repo is not None:
            try:
                return self._repo.get_character(character_id)
            except FileNotFoundError as exc:
                raise ResourceNotFoundError(
                    f"角色不存在：{character_id}"
                ) from exc
        return load_character_or_404(self._state, character_id)

    def _load_faction(self, faction_id: str) -> Faction:
        try:
            if self._repo is not None:
                return self._repo.get_faction(faction_id)
            return self._state.load_faction(faction_id)
        except FileNotFoundError as exc:
            raise ResourceNotFoundError(f"势力不存在：{faction_id}") from exc

    def _load_item(self, item_id: str) -> Item:
        try:
            if self._repo is not None:
                return self._repo.get_item(item_id)
            return self._state.load_item(item_id)
        except FileNotFoundError as exc:
            raise ResourceNotFoundError(f"物品不存在：{item_id}") from exc

    def _load_fact(self, fact_id: str) -> Fact:
        try:
            if self._repo is not None:
                return self._repo.get_fact(fact_id)
            return self._state.load_fact(fact_id)
        except FileNotFoundError as exc:
            raise ResourceNotFoundError(f"事实不存在：{fact_id}") from exc

    def _load_location_exists(self, location_id: str) -> None:
        try:
            if self._repo is not None:
                self._repo.get_location(location_id)
            else:
                self._state.load_location(location_id)
        except FileNotFoundError as exc:
            raise ResourceNotFoundError(f"地点不存在：{location_id}") from exc

    def _apply_death(
        self,
        world: World,
        proposal: Proposal,
        payload: dict[str, Any],
    ) -> tuple[Character, WorldEvent]:
        character_id = payload.get("character_id")
        if not isinstance(character_id, str) or not character_id:
            raise InvalidOperationError("死亡提案缺少 character_id")
        char = self._load_character(character_id).model_copy(deep=True)
        if not char.status.alive:
            raise OperationConflictError(
                f"角色 {char.immutable_core.name} 已处于死亡状态"
            )
        char.status.alive = False
        char.status.hp = "陨落"
        reason = str(payload.get("reason") or proposal.reason or "").strip()
        summary = f"{char.immutable_core.name}身死道消" + (
            f"（{reason}）" if reason else ""
        )
        tags: list[str] = [char.id, *char.faction_ids]
        if char.location_id is not None:
            tags.append(char.location_id)
        event = WorldEvent(
            id=self._memory.new_event_id("evt_die"),
            day=world.clock.current_day,
            kind="death",
            summary=summary,
            location_id=char.location_id,
            participant_ids=[char.id],
            entity_tags=tags,
            importance=5,
            visible_to=None,
            source_scene_id=proposal.source_scene_id,
        )
        return char, event

    def _apply_item_transfer(
        self,
        world: World,
        proposal: Proposal,
        payload: dict[str, Any],
    ) -> tuple[Item, list[Character], WorldEvent]:
        item_id = payload.get("item_id")
        if not isinstance(item_id, str) or not item_id:
            raise InvalidOperationError("物品易主提案缺少 item_id")
        item = self._load_item(item_id)
        from_char_id = payload.get("from_character_id")
        to_char_id = payload.get("to_character_id")
        to_loc_id = payload.get("to_location_id")

        if to_char_id is not None and to_loc_id is not None:
            raise InvalidOperationError(
                "物品不能同时转移给角色与地点（holder 与 location 互斥）"
            )
        if (
            from_char_id is not None
            and item.holder_character_id != from_char_id
        ):
            raise OperationConflictError(
                f"物品「{item.name}」当前持有者已变更，易主提案已失效"
            )

        touched: dict[str, Character] = {}
        participants: list[str] = []
        if item.holder_character_id is not None:
            old_char = self._load_character(
                item.holder_character_id
            ).model_copy(deep=True)
            old_char.item_ids = [
                iid for iid in old_char.item_ids if iid != item.id
            ]
            touched[old_char.id] = old_char
            participants.append(old_char.id)

        dest_label = "无主状态"
        dest_location_id = item.location_id
        if to_char_id is not None:
            if not isinstance(to_char_id, str):
                raise InvalidOperationError("to_character_id 必须是字符串")
            new_char = touched.get(to_char_id) or self._load_character(
                to_char_id
            ).model_copy(deep=True)
            if not new_char.status.alive:
                raise InvalidOperationError(
                    f"目标角色 {new_char.immutable_core.name} 已死亡，不能接收物品"
                )
            if item.id not in new_char.item_ids:
                new_char.item_ids.append(item.id)
            touched[new_char.id] = new_char
            if new_char.id not in participants:
                participants.append(new_char.id)
            dest_label = new_char.immutable_core.name
            dest_location_id = new_char.location_id
        elif to_loc_id is not None:
            if not isinstance(to_loc_id, str):
                raise InvalidOperationError("to_location_id 必须是字符串")
            self._load_location_exists(to_loc_id)
            dest_location_id = to_loc_id
            dest_label = to_loc_id

        summary = (
            str(payload.get("summary") or proposal.summary).strip()
            or f"关键物品「{item.name}」归属于 {dest_label}"
        )
        event = WorldEvent(
            id=self._memory.new_event_id("evt_itm"),
            day=world.clock.current_day,
            kind="item_transfer",
            summary=summary,
            location_id=dest_location_id,
            participant_ids=participants,
            entity_tags=[item.id, *participants],
            importance=4,
            visible_to=None,
            source_scene_id=proposal.source_scene_id,
        )
        updated_item = item.model_copy(
            update={
                "holder_character_id": to_char_id,
                "location_id": to_loc_id,
                "provenance_event_ids": [*item.provenance_event_ids, event.id],
            }
        )
        for char in touched.values():
            char.memories.append(
                MemoryRef(
                    event_id=event.id,
                    note=summary,
                    importance=4,
                    pinned=False,
                )
            )
        return updated_item, list(touched.values()), event

    def _apply_breakthrough(
        self,
        world: World,
        proposal: Proposal,
        payload: dict[str, Any],
    ) -> tuple[Character, WorldEvent]:
        character_id = payload.get("character_id")
        if not isinstance(character_id, str) or not character_id:
            raise InvalidOperationError("破境提案缺少 character_id")
        char = self._load_character(character_id).model_copy(deep=True)
        if not char.status.alive:
            raise InvalidOperationError(
                f"角色 {char.immutable_core.name} 已死亡，不能破境"
            )

        ps = (
            self._repo.get_power_system()
            if self._repo is not None
            else self._state.load_power_system()
        )
        target_realm_id = payload.get("target_realm_id")
        target_stage_index = payload.get("target_stage_index")
        next_tier = payload.get("new_tier")
        if next_tier is None and isinstance(payload.get("proposed"), dict):
            next_tier = payload["proposed"].get("tier")
            if target_realm_id is None:
                target_realm_id = payload["proposed"].get("realm_id")
            if target_stage_index is None:
                target_stage_index = payload["proposed"].get("stage_index")

        if isinstance(target_realm_id, str) and target_realm_id:
            if ps is None:
                raise InvalidOperationError("尚未配置境界体系，无法按 realm_id 破境")
            realm = ps.realm_by_id(target_realm_id)
            if realm is None:
                raise InvalidOperationError(f"目标境界不存在：{target_realm_id}")
            stage_idx: int | None = None
            if realm.stages:
                if target_stage_index is None:
                    stage_idx = 0
                else:
                    stage_idx = int(target_stage_index)
                    if not (0 <= stage_idx < len(realm.stages)):
                        raise InvalidOperationError(
                            f"境界 {realm.name} 不存在星级索引 {stage_idx}"
                        )
            char.progression.realm_id = realm.id
            char.progression.stage_index = stage_idx
            char.progression.tier = ps.format_realm_label(realm.id, stage_idx)
        elif isinstance(next_tier, str) and next_tier.strip():
            cleaned_tier = next_tier.strip()
            if cleaned_tier == char.progression.tier:
                raise InvalidOperationError(
                    "批准破境时必须填写与当前不同的新境界"
                )
            char.progression.tier = cleaned_tier
        else:
            raise InvalidOperationError(
                "破境提案缺少 target_realm_id 或 new_tier"
            )

        char.progression.exp_progress = 0
        char.progression.bottleneck.locked = False
        next_req = payload.get("next_requirement")
        if isinstance(next_req, str) and next_req.strip():
            char.progression.bottleneck.requirement = next_req.strip()
        elif isinstance(payload.get("proposed"), dict):
            prop_req = (
                payload["proposed"].get("bottleneck", {}).get("requirement")
            )
            if isinstance(prop_req, str) and prop_req.strip():
                char.progression.bottleneck.requirement = prop_req.strip()

        summary = (
            f"{char.immutable_core.name}破境成功，踏入「{char.progression.tier}」"
        )
        tags: list[str] = [char.id, *char.faction_ids]
        if char.location_id is not None:
            tags.append(char.location_id)
        if char.progression.realm_id is not None:
            tags.append(char.progression.realm_id)
        event = WorldEvent(
            id=self._memory.new_event_id("evt_brk"),
            day=world.clock.current_day,
            kind="breakthrough",
            summary=summary,
            location_id=char.location_id,
            participant_ids=[char.id],
            entity_tags=tags,
            importance=4,
            visible_to=None,
            source_scene_id=proposal.source_scene_id,
        )
        char.memories.append(
            MemoryRef(
                event_id=event.id,
                note=summary,
                importance=4,
                pinned=False,
            )
        )
        return char, event

    def _apply_faction_relation(
        self,
        world: World,
        payload: dict[str, Any],
    ) -> tuple[list[Faction], WorldEvent]:
        faction_id = payload.get("faction_id")
        target_id = payload.get("target_faction_id")
        new_rel = payload.get("new_relation")
        symmetric = bool(payload.get("symmetric", True))
        if not isinstance(faction_id, str) or not isinstance(target_id, str):
            raise InvalidOperationError(
                "势力关系提案缺少 faction_id 或 target_faction_id"
            )
        if faction_id == target_id:
            raise InvalidOperationError("势力外交关系目标不能指向自身")
        fac = self._load_faction(faction_id)
        target = self._load_faction(target_id)
        try:
            next_relations = dict(fac.relations)
            next_relations[target_id] = new_rel  # type: ignore[assignment]
            updated_fac = Faction.model_validate(
                {**fac.model_dump(mode="python"), "relations": next_relations}
            )
            updated_list = [updated_fac]
            if symmetric:
                target_rels = dict(target.relations)
                target_rels[faction_id] = new_rel  # type: ignore[assignment]
                updated_target = Faction.model_validate(
                    {
                        **target.model_dump(mode="python"),
                        "relations": target_rels,
                    }
                )
                updated_list.append(updated_target)
        except ValidationError as exc:
            raise InvalidOperationError(f"非法势力关系值：{exc}") from exc

        summary = (
            f"势力【{updated_fac.name}】与【{target.name}】外交关系调整为「{new_rel}」"
        )
        event = WorldEvent(
            id=self._memory.new_event_id("evt_fac"),
            day=world.clock.current_day,
            kind="faction_change",
            summary=summary,
            location_id=updated_fac.hq_location_id,
            participant_ids=[],
            entity_tags=[updated_fac.id, target.id],
            importance=3,
            visible_to=None,
        )
        return updated_list, event

    def _apply_faction_membership(
        self,
        world: World,
        payload: dict[str, Any],
    ) -> tuple[Faction, Character, WorldEvent]:
        faction_id = payload.get("faction_id")
        character_id = payload.get("character_id")
        action = payload.get("action", "join")
        rank = str(payload.get("rank") or "成员").strip() or "成员"
        public = bool(payload.get("public", True))
        if not isinstance(faction_id, str) or not isinstance(character_id, str):
            raise InvalidOperationError("势力成员提案缺少 faction_id 或 character_id")
        fac = self._load_faction(faction_id)
        char = self._load_character(character_id).model_copy(deep=True)
        members = [m.model_copy(deep=True) for m in fac.members]

        if action == "leave":
            members = [m for m in members if m.character_id != character_id]
            char.faction_ids = [
                fid for fid in char.faction_ids if fid != faction_id
            ]
            desc = f"{char.immutable_core.name}退出【{fac.name}】"
        elif action in {"join", "rank_change"}:
            found = False
            for member in members:
                if member.character_id == character_id:
                    member.rank = rank
                    member.public = public
                    found = True
                    break
            if not found:
                members.append(
                    FactionMember(
                        character_id=character_id,
                        rank=rank,
                        public=public,
                    )
                )
            if faction_id not in char.faction_ids:
                char.faction_ids.append(faction_id)
            verb = "加入" if not found else "职位调整为"
            desc = (
                f"{char.immutable_core.name}{verb}【{fac.name}】"
                + (f"（{rank}）" if found else f"担任「{rank}」")
            )
        else:
            raise InvalidOperationError(f"非法成员变动动作：{action}")

        updated_fac = fac.model_copy(update={"members": members})
        event = WorldEvent(
            id=self._memory.new_event_id("evt_fac"),
            day=world.clock.current_day,
            kind="faction_change",
            summary=desc,
            location_id=updated_fac.hq_location_id,
            participant_ids=[char.id],
            entity_tags=[updated_fac.id, char.id],
            importance=3,
            visible_to=None if public else [char.id],
        )
        if public:
            char.memories.append(
                MemoryRef(
                    event_id=event.id,
                    note=desc,
                    importance=3,
                    pinned=False,
                )
            )
        return updated_fac, char, event

    def _apply_publicize_fact(
        self,
        world: World,
        payload: dict[str, Any],
    ) -> tuple[Fact, list[Character], WorldEvent]:
        fact_id = payload.get("fact_id")
        if not isinstance(fact_id, str) or not fact_id:
            raise InvalidOperationError("公开化提案缺少 fact_id")
        fact = self._load_fact(fact_id)
        updated_fact = fact.model_copy(update={"secrecy": "public"})
        updated_chars: list[Character] = []
        if updated_fact.identity_target_character_id is not None:
            target_id = updated_fact.identity_target_character_id
            all_chars = (
                self._repo.list_characters()
                if self._repo is not None
                else self._state.list_characters()
            )
            for char in all_chars:
                if char.id == target_id:
                    continue
                cur = char.acquaintances.get(target_id)
                if cur is not None and not cur.knows_true_identity:
                    next_acqs = dict(char.acquaintances)
                    next_acqs[target_id] = Acquaintance(
                        persona_id=cur.persona_id,
                        knows_true_identity=True,
                    )
                    updated_chars.append(
                        char.model_copy(update={"acquaintances": next_acqs})
                    )

        event = WorldEvent(
            id=self._memory.new_event_id("evt_pub"),
            day=world.clock.current_day,
            kind="divine",
            summary=f"事实公开化：{updated_fact.content[:60]}",
            location_id=None,
            participant_ids=[],
            entity_tags=list(updated_fact.subject_ids),
            fact_ids=[updated_fact.id],
            importance=4,
            visible_to=None,
        )
        return updated_fact, updated_chars, event

    def _apply_evolution(
        self,
        world: World,
        proposal: Proposal,
        payload: dict[str, Any],
    ) -> tuple[Character, WorldEvent]:
        character_id = payload.get("character_id")
        if not isinstance(character_id, str) or not character_id:
            raise InvalidOperationError("蜕变提案缺少 character_id")
        char = self._load_character(character_id).model_copy(deep=True)
        raw_profile = payload.get("evolving_profile")
        if raw_profile is None:
            raw_profile = {
                key: payload[key]
                for key in ("identity", "temperament", "abilities", "traits")
                if key in payload
            }
        try:
            profile = EvolvingProfile.model_validate(raw_profile)
        except ValidationError as exc:
            raise InvalidOperationError(f"蜕变档案格式不合法：{exc}") from exc
        char.evolving_profile = profile
        validate_character_visible_fields(
            self._context,
            self._state,
            world,
            char,
            repo=self._repo,
            knowledge=self._knowledge,
        )
        tags: list[str] = [char.id, *char.faction_ids]
        if char.location_id is not None:
            tags.append(char.location_id)
        summary = f"{char.immutable_core.name}完成质变蜕变（{profile.identity}）"
        event = WorldEvent(
            id=self._memory.new_event_id("evt_evo"),
            day=world.clock.current_day,
            kind="sim_step",
            summary=summary,
            location_id=char.location_id,
            participant_ids=[char.id],
            entity_tags=tags,
            importance=4,
            visible_to=[char.id],
            source_scene_id=proposal.source_scene_id,
        )
        char.memories.append(
            MemoryRef(
                event_id=event.id,
                note=summary,
                importance=4,
                pinned=False,
            )
        )
        return char, event
