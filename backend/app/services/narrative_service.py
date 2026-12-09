"""V2.0 M23 叙事层服务：卷 / 弧线、世界级约定、伏笔追踪与分层摘要。"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from app.core.context_builder import ContextBuilder
from app.core.llm_gateway import LLMGateway
from app.core.state_manager import StateError, StateManager, StateWrites
from app.core.usage_tracker import OperationHandle, UsageTracker
from app.schemas.agent_io import StageSummaryOutput
from app.schemas.events import SummaryNode, WorldEvent
from app.schemas.narrative import (
    ApplyThreadSuggestionRequest,
    Arc,
    Commitment,
    CreateArcRequest,
    CreateCommitmentRequest,
    CreateThreadRequest,
    CreateVolumeRequest,
    NarrativeOverview,
    NarrativeSummaryResponse,
    Thread,
    ThreadMutationResponse,
    UpdateArcRequest,
    UpdateCommitmentRequest,
    UpdateThreadRequest,
    UpdateVolumeRequest,
    Volume,
    VolumeLibrary,
)
from app.schemas.scene import Scene
from app.schemas.world import World
from app.services.errors import (
    InvalidOperationError,
    OperationConflictError,
    ResourceNotFoundError,
)
from app.services.history_service import HistoryService
from app.services.knowledge_service import KnowledgeService
from app.services.memory_service import MemoryService
from app.services.scene_locks import SceneLocks

if TYPE_CHECKING:
    from app.core.world_repository import WorldRepository


class NarrativeService:
    """统一管理卷、弧线、世界级约定、伏笔以及弧线/卷摘要。"""

    def __init__(
        self,
        *,
        state: StateManager,
        locks: SceneLocks,
        context: ContextBuilder,
        repo: WorldRepository | None = None,
        knowledge: KnowledgeService | None = None,
        memory: MemoryService | None = None,
        gateway: LLMGateway | None = None,
        usage: UsageTracker | None = None,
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
            state=state,
            repo=repo,
            knowledge=self._knowledge,
            context=context,
            gateway=gateway,
        )
        self._gateway = gateway
        self._usage = usage
        self._history = history

    # ------------------------------------------------------------------ 查询
    def overview(self) -> NarrativeOverview:
        if self._repo is not None:
            volumes = self._repo.list_volumes()
            commitments = self._repo.list_commitments()
            threads = self._repo.list_threads()
            summaries = [
                node
                for node in self._repo.list_summaries()
                if node.scope in {"arc", "volume"}
            ]
        else:
            volumes = list(self._state.load_volumes().volumes)
            commitments = sorted(
                self._state.list_commitments(),
                key=lambda item: (item.deadline_day, item.id),
            )
            threads = sorted(
                self._state.list_threads(),
                key=lambda item: item.id,
            )
            summaries = [
                node
                for node in self._state.list_summaries()
                if node.scope in {"arc", "volume"}
            ]
        return NarrativeOverview(
            volumes=volumes,
            commitments=commitments,
            threads=threads,
            summaries=summaries,
        )

    # ------------------------------------------------------------------ 卷 / 弧线
    async def create_volume(self, request: CreateVolumeRequest) -> Volume:
        async with self._locks.write_lock():
            lib = self._load_volumes()
            vol_id = request.id or f"vol_{uuid.uuid4().hex[:8]}"
            if any(v.id == vol_id for v in lib.volumes):
                raise OperationConflictError(f"卷已存在：{vol_id}")
            volume = Volume(
                id=vol_id,
                title=request.title,
                synopsis=request.synopsis,
            )
            next_lib = VolumeLibrary(volumes=[*lib.volumes, volume])
            self._commit(
                StateWrites(volumes=next_lib),
                operation="create_volume",
                summary=volume.title,
            )
            return volume

    async def update_volume(
        self, volume_id: str, request: UpdateVolumeRequest
    ) -> Volume:
        async with self._locks.write_lock():
            lib = self._load_volumes()
            volumes = list(lib.volumes)
            idx = self._find_volume_index(volumes, volume_id)
            cur = volumes[idx]
            synopsis = (
                None
                if request.clear_synopsis
                else (
                    request.synopsis
                    if request.synopsis is not None
                    else cur.synopsis
                )
            )
            updated = cur.model_copy(
                update={
                    "title": request.title if request.title is not None else cur.title,
                    "synopsis": synopsis,
                }
            )
            volumes[idx] = updated
            self._commit(
                StateWrites(volumes=VolumeLibrary(volumes=volumes)),
                operation="update_volume",
                summary=updated.title,
            )
            return updated

    async def delete_volume(self, volume_id: str) -> None:
        async with self._locks.write_lock():
            lib = self._load_volumes()
            volumes = list(lib.volumes)
            idx = self._find_volume_index(volumes, volume_id)
            target = volumes.pop(idx)
            arc_ids = {arc.id for arc in target.arcs}
            scenes_to_update = self._clear_arc_refs_from_scenes(arc_ids)
            threads_to_update = self._clear_arc_refs_from_threads(arc_ids)
            delete_summary_ids = [
                sid
                for sid in (
                    target.summary_id,
                    *(arc.summary_id for arc in target.arcs),
                )
                if sid is not None
            ]
            self._commit(
                StateWrites(
                    volumes=VolumeLibrary(volumes=volumes),
                    scenes=scenes_to_update,
                    threads=threads_to_update,
                    delete_summary_ids=delete_summary_ids,
                ),
                operation="delete_volume",
                summary=target.title,
            )

    async def create_arc(
        self, volume_id: str, request: CreateArcRequest
    ) -> Arc:
        async with self._locks.write_lock():
            lib = self._load_volumes()
            volumes = list(lib.volumes)
            idx = self._find_volume_index(volumes, volume_id)
            arc_id = request.id or f"arc_{uuid.uuid4().hex[:8]}"
            if any(
                arc.id == arc_id for vol in volumes for arc in vol.arcs
            ):
                raise OperationConflictError(f"弧线已存在：{arc_id}")
            arc = Arc(
                id=arc_id,
                title=request.title,
                status=request.status,
                synopsis=request.synopsis,
            )
            vol = volumes[idx]
            volumes[idx] = vol.model_copy(
                update={"arcs": [*vol.arcs, arc]}
            )
            self._commit(
                StateWrites(volumes=VolumeLibrary(volumes=volumes)),
                operation="create_arc",
                summary=arc.title,
            )
            return arc

    async def update_arc(
        self, arc_id: str, request: UpdateArcRequest
    ) -> Arc:
        async with self._locks.write_lock():
            lib = self._load_volumes()
            volumes = list(lib.volumes)
            vol_idx, arc_idx = self._find_arc_index(volumes, arc_id)
            vol = volumes[vol_idx]
            cur = vol.arcs[arc_idx]
            synopsis = (
                None
                if request.clear_synopsis
                else (
                    request.synopsis
                    if request.synopsis is not None
                    else cur.synopsis
                )
            )
            updated = cur.model_copy(
                update={
                    "title": (
                        request.title if request.title is not None else cur.title
                    ),
                    "status": (
                        request.status
                        if request.status is not None
                        else cur.status
                    ),
                    "synopsis": synopsis,
                }
            )
            arcs = list(vol.arcs)
            arcs[arc_idx] = updated
            volumes[vol_idx] = vol.model_copy(update={"arcs": arcs})
            self._commit(
                StateWrites(volumes=VolumeLibrary(volumes=volumes)),
                operation="update_arc",
                summary=updated.title,
            )
            return updated

    async def delete_arc(self, arc_id: str) -> None:
        async with self._locks.write_lock():
            lib = self._load_volumes()
            volumes = list(lib.volumes)
            vol_idx, arc_idx = self._find_arc_index(volumes, arc_id)
            vol = volumes[vol_idx]
            arcs = list(vol.arcs)
            target = arcs.pop(arc_idx)
            volumes[vol_idx] = vol.model_copy(update={"arcs": arcs})
            scenes_to_update = self._clear_arc_refs_from_scenes({arc_id})
            threads_to_update = self._clear_arc_refs_from_threads({arc_id})
            delete_summary_ids = (
                [target.summary_id] if target.summary_id is not None else []
            )
            self._commit(
                StateWrites(
                    volumes=VolumeLibrary(volumes=volumes),
                    scenes=scenes_to_update,
                    threads=threads_to_update,
                    delete_summary_ids=delete_summary_ids,
                ),
                operation="delete_arc",
                summary=target.title,
            )

    # ------------------------------------------------------------------ 世界级约定
    async def create_commitment(
        self, request: CreateCommitmentRequest
    ) -> Commitment:
        async with self._locks.write_lock():
            world = self._load_world()
            cmt_id = request.id or f"cmt_{uuid.uuid4().hex[:8]}"
            if self._commitment_exists(cmt_id):
                raise OperationConflictError(f"约定已存在：{cmt_id}")
            commitment = Commitment(
                id=cmt_id,
                title=request.title,
                party_ids=list(request.party_ids),
                deadline_day=request.deadline_day,
                warn_days_before=request.warn_days_before,
                stakes=request.stakes,
                location_id=request.location_id,
                secrecy_fact_id=request.secrecy_fact_id,
                created_day=world.clock.current_day,
            )
            self._assert_commitment_public_safe(world, commitment)
            try:
                self._commit(
                    StateWrites(commitments=[commitment]),
                    operation="create_commitment",
                    summary=commitment.title,
                    day=world.clock.current_day,
                )
            except StateError as exc:
                raise InvalidOperationError(str(exc)) from exc
            return commitment

    async def update_commitment(
        self, commitment_id: str, request: UpdateCommitmentRequest
    ) -> Commitment:
        async with self._locks.write_lock():
            world = self._load_world()
            cur = self._load_commitment(commitment_id)
            next_loc = (
                None
                if request.clear_location_id
                else (
                    request.location_id
                    if request.location_id is not None
                    else cur.location_id
                )
            )
            next_fact = (
                None
                if request.clear_secrecy_fact_id
                else (
                    request.secrecy_fact_id
                    if request.secrecy_fact_id is not None
                    else cur.secrecy_fact_id
                )
            )
            next_deadline = (
                request.deadline_day
                if request.deadline_day is not None
                else cur.deadline_day
            )
            updated = cur.model_copy(
                update={
                    "title": request.title if request.title is not None else cur.title,
                    "party_ids": (
                        list(request.party_ids)
                        if request.party_ids is not None
                        else cur.party_ids
                    ),
                    "deadline_day": next_deadline,
                    "warn_days_before": (
                        request.warn_days_before
                        if request.warn_days_before is not None
                        else cur.warn_days_before
                    ),
                    "stakes": (
                        request.stakes if request.stakes is not None else cur.stakes
                    ),
                    "location_id": next_loc,
                    "secrecy_fact_id": next_fact,
                    "status": (
                        request.status if request.status is not None else cur.status
                    ),
                    "warned_pre_due": (
                        False
                        if request.deadline_day is not None
                        and request.deadline_day > cur.deadline_day
                        else cur.warned_pre_due
                    ),
                }
            )
            self._assert_commitment_public_safe(world, updated)
            try:
                self._commit(
                    StateWrites(commitments=[updated]),
                    operation="update_commitment",
                    summary=updated.title,
                    day=world.clock.current_day,
                )
            except StateError as exc:
                raise InvalidOperationError(str(exc)) from exc
            return updated

    async def delete_commitment(self, commitment_id: str) -> None:
        async with self._locks.write_lock():
            cur = self._load_commitment(commitment_id)
            self._commit(
                StateWrites(delete_commitment_ids=[commitment_id]),
                operation="delete_commitment",
                summary=cur.title,
            )

    # ------------------------------------------------------------------ 伏笔追踪
    async def create_thread(
        self, request: CreateThreadRequest
    ) -> ThreadMutationResponse:
        async with self._locks.write_lock():
            world = self._load_world()
            thr_id = request.id or f"thr_{uuid.uuid4().hex[:8]}"
            if self._thread_exists(thr_id):
                raise OperationConflictError(f"伏笔已存在：{thr_id}")

            created_event: WorldEvent | None = None
            planted_event_id = request.planted_event_id
            if planted_event_id is None:
                created_event = WorldEvent(
                    id=self._memory.new_event_id("evt_thr"),
                    day=world.clock.current_day,
                    kind="commitment",
                    summary=f"埋下伏笔：{request.title}",
                    importance=3,
                    visible_to=[] if request.secrecy_fact_id else None,
                    fact_ids=(
                        [request.secrecy_fact_id]
                        if request.secrecy_fact_id
                        else []
                    ),
                    arc_id=request.arc_id,
                )
                planted_event_id = created_event.id

            thread = Thread(
                id=thr_id,
                title=request.title,
                description=request.description,
                planted_event_id=planted_event_id,
                hint_event_ids=list(request.hint_event_ids),
                payoff_event_id=request.payoff_event_id,
                arc_id=request.arc_id,
                secrecy_fact_id=request.secrecy_fact_id,
                status=request.status,
            )
            event_chunks = (
                self._memory.prepare_append_events([created_event])
                if created_event is not None
                else []
            )
            try:
                self._commit(
                    StateWrites(threads=[thread], event_chunks=event_chunks),
                    operation="create_thread",
                    summary=thread.title,
                    day=world.clock.current_day,
                )
            except StateError as exc:
                raise InvalidOperationError(str(exc)) from exc
            return ThreadMutationResponse(thread=thread, event=created_event)

    async def update_thread(
        self, thread_id: str, request: UpdateThreadRequest
    ) -> ThreadMutationResponse:
        async with self._locks.write_lock():
            world = self._load_world()
            cur = self._load_thread(thread_id)
            hint_ids = list(cur.hint_event_ids)
            if request.add_hint_event_id is not None:
                hint_ids.append(request.add_hint_event_id)

            next_status = request.status if request.status is not None else cur.status
            next_payoff = (
                request.payoff_event_id
                if request.payoff_event_id is not None
                else cur.payoff_event_id
            )
            created_event: WorldEvent | None = None
            if next_status == "paid_off" and next_payoff is None:
                created_event = WorldEvent(
                    id=self._memory.new_event_id("evt_payoff"),
                    day=world.clock.current_day,
                    kind="commitment",
                    summary=f"回收伏笔：{request.title or cur.title}",
                    importance=4,
                    visible_to=[] if cur.secrecy_fact_id else None,
                    fact_ids=[cur.secrecy_fact_id] if cur.secrecy_fact_id else [],
                    arc_id=request.arc_id if request.arc_id is not None else cur.arc_id,
                )
                next_payoff = created_event.id

            updated = cur.model_copy(
                update={
                    "title": request.title if request.title is not None else cur.title,
                    "description": (
                        None
                        if request.clear_description
                        else (
                            request.description
                            if request.description is not None
                            else cur.description
                        )
                    ),
                    "hint_event_ids": hint_ids,
                    "payoff_event_id": next_payoff,
                    "arc_id": (
                        None
                        if request.clear_arc_id
                        else (
                            request.arc_id
                            if request.arc_id is not None
                            else cur.arc_id
                        )
                    ),
                    "secrecy_fact_id": (
                        None
                        if request.clear_secrecy_fact_id
                        else (
                            request.secrecy_fact_id
                            if request.secrecy_fact_id is not None
                            else cur.secrecy_fact_id
                        )
                    ),
                    "status": next_status,
                }
            )
            event_chunks = (
                self._memory.prepare_append_events([created_event])
                if created_event is not None
                else []
            )
            try:
                self._commit(
                    StateWrites(threads=[updated], event_chunks=event_chunks),
                    operation="update_thread",
                    summary=updated.title,
                    day=world.clock.current_day,
                )
            except StateError as exc:
                raise InvalidOperationError(str(exc)) from exc
            return ThreadMutationResponse(thread=updated, event=created_event)

    async def delete_thread(self, thread_id: str) -> None:
        async with self._locks.write_lock():
            cur = self._load_thread(thread_id)
            self._commit(
                StateWrites(delete_thread_ids=[thread_id]),
                operation="delete_thread",
                summary=cur.title,
            )

    async def apply_thread_suggestion(
        self, request: ApplyThreadSuggestionRequest
    ) -> ThreadMutationResponse:
        """采纳结算复盘产出的伏笔建议，关联本场摘要事件或创建新记录事件。"""
        async with self._locks.write_lock():
            world = self._load_world()
            scene = self._load_scene(request.scene_id)
            events = (
                self._repo.events_for_entities([scene.scene_id])
                if self._repo is not None
                else [
                    evt
                    for evt in self._state.list_events()
                    if evt.source_scene_id == scene.scene_id
                ]
            )
            anchor_event = next(
                (evt for evt in reversed(events) if evt.kind == "scene_summary"),
                events[-1] if events else None,
            )
            created_event: WorldEvent | None = None
            if anchor_event is not None:
                anchor_event_id = anchor_event.id
            else:
                created_event = WorldEvent(
                    id=self._memory.new_event_id("evt_thr"),
                    day=world.clock.current_day,
                    kind="commitment",
                    summary=f"伏笔节点（{scene.location}）：{request.title}",
                    location_id=scene.location_id,
                    participant_ids=list(scene.participants),
                    importance=3,
                    source_scene_id=scene.scene_id,
                    arc_id=request.arc_id or scene.arc_id,
                )
                anchor_event_id = created_event.id

            event_chunks = (
                self._memory.prepare_append_events([created_event])
                if created_event is not None
                else []
            )
            if request.action == "plant":
                thr_id = f"thr_{uuid.uuid4().hex[:8]}"
                thread = Thread(
                    id=thr_id,
                    title=request.title,
                    description=request.reason or None,
                    planted_event_id=anchor_event_id,
                    arc_id=request.arc_id or scene.arc_id,
                    secrecy_fact_id=request.secrecy_fact_id,
                    status="planted",
                )
            else:
                if request.thread_id is None:
                    raise InvalidOperationError("推进或回收伏笔必须指定 thread_id")
                cur = self._load_thread(request.thread_id)
                if request.action == "hint":
                    thread = cur.model_copy(
                        update={
                            "hint_event_ids": [
                                *cur.hint_event_ids,
                                anchor_event_id,
                            ],
                            "status": (
                                "hinted" if cur.status == "planted" else cur.status
                            ),
                        }
                    )
                else:
                    thread = cur.model_copy(
                        update={
                            "payoff_event_id": anchor_event_id,
                            "status": "paid_off",
                        }
                    )

            try:
                self._commit(
                    StateWrites(threads=[thread], event_chunks=event_chunks),
                    operation="apply_thread_suggestion",
                    summary=thread.title,
                    day=world.clock.current_day,
                )
            except StateError as exc:
                raise InvalidOperationError(str(exc)) from exc
            return ThreadMutationResponse(thread=thread, event=created_event)

    # ------------------------------------------------------------------ 弧线 / 卷摘要
    async def summarize_arc(self, arc_id: str) -> NarrativeSummaryResponse:
        async with self._locks.write_lock():
            world = self._load_world()
            lib = self._load_volumes()
            volumes = list(lib.volumes)
            vol_idx, arc_idx = self._find_arc_index(volumes, arc_id)
            vol = volumes[vol_idx]
            arc = vol.arcs[arc_idx]

            scenes = [
                self._load_scene(sid)
                for sid in arc.scene_ids
                if self._scene_exists(sid)
            ]
            events = [
                evt
                for evt in self._list_events()
                if evt.arc_id == arc.id
                or (
                    evt.source_scene_id is not None
                    and evt.source_scene_id in arc.scene_ids
                )
            ]
            threads = self._list_threads(arc_id=arc.id)
            handle: OperationHandle | None = None
            if self._usage is not None:
                handle = self._usage.start_operation("narrative_summarize")
            try:
                summary_text = await self._compose_arc_summary_text(
                    world=world,
                    arc=arc,
                    scenes=scenes,
                    events=events,
                    threads=threads,
                )
                usage = (
                    self._usage.summary_for(handle)
                    if self._usage is not None and handle is not None
                    else None
                )
            finally:
                if self._usage is not None and handle is not None:
                    await self._usage.finish_operation(handle)

            day_start = min(
                (evt.day for evt in events),
                default=world.clock.current_day,
            )
            day_end = max(
                (evt.day for evt in events),
                default=world.clock.current_day,
            )
            summary_id = arc.summary_id or f"sum_{uuid.uuid4().hex[:10]}"
            event_id = self._memory.new_event_id("evt_arc_sum")
            event = WorldEvent(
                id=event_id,
                day=max(world.clock.current_day, day_end),
                kind="summary",
                summary=f"【弧线摘要·{arc.title}】{summary_text}",
                entity_tags=[],
                importance=4,
                visible_to=None,
                arc_id=arc.id,
            )
            node = SummaryNode(
                id=summary_id,
                scope="arc",
                arc_id=arc.id,
                volume_id=vol.id,
                day_start=day_start,
                day_end=max(day_start, day_end),
                covered_event_ids=[evt.id for evt in events],
                content=summary_text,
                event_id=event_id,
            )
            arcs = list(vol.arcs)
            arcs[arc_idx] = arc.model_copy(update={"summary_id": summary_id})
            volumes[vol_idx] = vol.model_copy(update={"arcs": arcs})
            event_chunks = self._memory.prepare_append_events([event])
            self._commit(
                StateWrites(
                    volumes=VolumeLibrary(volumes=volumes),
                    summaries=[node],
                    event_chunks=event_chunks,
                ),
                operation="summarize_arc",
                summary=arc.title,
                day=world.clock.current_day,
            )
            return NarrativeSummaryResponse(
                summary=node,
                event=event,
                volumes=volumes,
                usage=usage,
            )

    async def summarize_volume(
        self, volume_id: str
    ) -> NarrativeSummaryResponse:
        async with self._locks.write_lock():
            world = self._load_world()
            lib = self._load_volumes()
            volumes = list(lib.volumes)
            vol_idx = self._find_volume_index(volumes, volume_id)
            vol = volumes[vol_idx]
            arc_summaries = [
                self._load_summary(arc.summary_id)
                for arc in vol.arcs
                if arc.summary_id is not None and self._summary_exists(arc.summary_id)
            ]
            arc_ids = {arc.id for arc in vol.arcs}
            events = [
                evt
                for evt in self._list_events()
                if evt.arc_id is not None and evt.arc_id in arc_ids
            ]

            lines = []
            for arc in vol.arcs:
                matched = next(
                    (s for s in arc_summaries if s.id == arc.summary_id), None
                )
                if matched is not None:
                    lines.append(f"《{arc.title}》：{matched.content}")
                elif arc.synopsis:
                    lines.append(f"《{arc.title}》：{arc.synopsis}")
            if not lines:
                lines.append(
                    f"本卷《{vol.title}》共含 {len(vol.arcs)} 条弧线，推进尚在展开。"
                )
            summary_text = "；".join(lines)[:500]

            day_start = min(
                (evt.day for evt in events),
                default=world.clock.current_day,
            )
            day_end = max(
                (evt.day for evt in events),
                default=world.clock.current_day,
            )
            summary_id = vol.summary_id or f"sum_{uuid.uuid4().hex[:10]}"
            event_id = self._memory.new_event_id("evt_vol_sum")
            event = WorldEvent(
                id=event_id,
                day=max(world.clock.current_day, day_end),
                kind="summary",
                summary=f"【卷摘要·{vol.title}】{summary_text}",
                importance=5,
                visible_to=None,
            )
            node = SummaryNode(
                id=summary_id,
                scope="volume",
                volume_id=vol.id,
                day_start=day_start,
                day_end=max(day_start, day_end),
                covered_event_ids=[evt.id for evt in events],
                content=summary_text,
                event_id=event_id,
            )
            volumes[vol_idx] = vol.model_copy(update={"summary_id": summary_id})
            event_chunks = self._memory.prepare_append_events([event])
            self._commit(
                StateWrites(
                    volumes=VolumeLibrary(volumes=volumes),
                    summaries=[node],
                    event_chunks=event_chunks,
                ),
                operation="summarize_volume",
                summary=vol.title,
                day=world.clock.current_day,
            )
            return NarrativeSummaryResponse(
                summary=node,
                event=event,
                volumes=volumes,
            )

    def build_deterministic_arc_summary(
        self,
        *,
        arc: Arc,
        volume_id: str,
        scenes: list[Scene],
        events: list[WorldEvent],
        current_day: int,
    ) -> tuple[SummaryNode, WorldEvent]:
        """结算时零额外 LLM 成本生成/刷新弧线阶段摘要。"""
        snippets: list[str] = []
        for sc in scenes[-5:]:
            if sc.aftermath is not None:
                snippets.append(f"{sc.location}：{sc.aftermath.summary}")
            else:
                snippets.append(f"{sc.location}（{sc.initial_conflict[:30]}）")
        content = (
            "；".join(snippets)[:400]
            if snippets
            else (arc.synopsis or f"弧线「{arc.title}」正在推进。")
        )
        day_start = min((evt.day for evt in events), default=current_day)
        day_end = max((evt.day for evt in events), default=current_day)
        summary_id = arc.summary_id or f"sum_{uuid.uuid4().hex[:10]}"
        event_id = self._memory.new_event_id("evt_arc_sum")
        event = WorldEvent(
            id=event_id,
            day=max(current_day, day_end),
            kind="summary",
            summary=f"【弧线摘要·{arc.title}】{content}",
            importance=4,
            visible_to=None,
            arc_id=arc.id,
        )
        node = SummaryNode(
            id=summary_id,
            scope="arc",
            arc_id=arc.id,
            volume_id=volume_id,
            day_start=day_start,
            day_end=max(day_start, day_end),
            covered_event_ids=[evt.id for evt in events],
            content=content,
            event_id=event_id,
        )
        return node, event

    # ------------------------------------------------------------------ 内部辅助
    async def _compose_arc_summary_text(
        self,
        *,
        world: World,
        arc: Arc,
        scenes: list[Scene],
        events: list[WorldEvent],
        threads: list[Thread],
    ) -> str:
        bullets = [
            f"- {sc.location}（{sc.status}）："
            f"{sc.aftermath.summary if sc.aftermath else sc.initial_conflict}"
            for sc in scenes
        ]
        for evt in events[-10:]:
            if evt.kind != "summary":
                bullets.append(f"- 第{evt.day}天：{evt.summary}")
        if threads:
            bullets.append(
                "- 关联伏笔："
                + "、".join(f"{t.title}({t.status})" for t in threads)
            )
        fallback = (
            "；".join(item.lstrip("- ") for item in bullets[:6])[:400]
            or arc.synopsis
            or f"弧线「{arc.title}」当前共关联 {len(scenes)} 场戏。"
        )
        if self._gateway is None or not bullets:
            return fallback
        prompt = (
            f"请把故事弧线《{arc.title}》的进展浓缩为 120~250 字的客观阶段摘要，"
            "只陈述已发生事件与公开格局变化，不要泄露任何未公开秘密或角色内心。\n"
            f"世界基调：{world.meta.tone}\n"
            + "\n".join(bullets)
        )
        try:
            res = await self._gateway.complete_structured(
                [{"role": "user", "content": prompt}],
                StageSummaryOutput,
                tier="fast",
                temperature=0.3,
                operation="narrative_summarize",
            )
            return res.summary.strip() or fallback
        except Exception:
            return fallback

    def _assert_commitment_public_safe(
        self, world: World, commitment: Commitment
    ) -> None:
        if commitment.secrecy_fact_id is not None:
            return
        scenes = self._list_scenes()
        allowed = [
            *self._knowledge.public_fact_phrases(),
            *(r.content for r in self._context.active_public_rumors(world)),
            *(
                phrase
                for sc in scenes
                for phrase in self._context.revealed_event_phrases(
                    sc, broadcast_only=True
                )
            ),
        ]
        extra_secrets = [
            phrase
            for sc in scenes
            for phrase in self._context.scene_secret_phrases(sc)
        ]
        thoughts = [
            t
            for sc in scenes
            for t in self._context.other_private_thoughts(sc)
        ]
        for label, text in (
            ("约定标题", commitment.title),
            ("约定赌注", commitment.stakes),
        ):
            self._context.assert_text_safe(
                text,
                world,
                allowed_phrases=allowed,
                forbidden_private_thoughts=thoughts,
                extra_secret_phrases=extra_secrets,
                location=label,
            )

    def _clear_arc_refs_from_scenes(self, arc_ids: set[str]) -> list[Scene]:
        if not arc_ids:
            return []
        updated: list[Scene] = []
        for sc in self._list_scenes():
            if sc.arc_id in arc_ids:
                updated.append(sc.model_copy(update={"arc_id": None}))
        return updated

    def _clear_arc_refs_from_threads(self, arc_ids: set[str]) -> list[Thread]:
        if not arc_ids:
            return []
        updated: list[Thread] = []
        for thr in self._list_threads():
            if thr.arc_id in arc_ids:
                updated.append(thr.model_copy(update={"arc_id": None}))
        return updated

    def _commit(
        self,
        writes: StateWrites,
        *,
        operation: str,
        summary: str,
        day: int | None = None,
    ) -> None:
        if self._history is not None:
            self._history.ensure_repo()
        self._state.commit(writes)
        if self._history is not None:
            self._history.commit(
                operation,
                summary=summary[:40],
                day=day,
            )

    def _load_world(self) -> World:
        return (
            self._repo.get_world()
            if self._repo is not None
            else self._state.load_world()
        )

    def _load_volumes(self) -> VolumeLibrary:
        return (
            self._repo.get_volumes()
            if self._repo is not None
            else self._state.load_volumes()
        )

    def _list_scenes(self) -> list[Scene]:
        return (
            self._repo.list_scenes()
            if self._repo is not None
            else self._state.list_scenes()
        )

    def _load_scene(self, scene_id: str) -> Scene:
        try:
            return (
                self._repo.get_scene(scene_id)
                if self._repo is not None
                else self._state.load_scene(scene_id)
            )
        except FileNotFoundError as exc:
            raise ResourceNotFoundError(f"场景不存在：{scene_id}") from exc

    def _scene_exists(self, scene_id: str) -> bool:
        try:
            self._load_scene(scene_id)
            return True
        except ResourceNotFoundError:
            return False

    def _commitment_exists(self, commitment_id: str) -> bool:
        try:
            self._load_commitment(commitment_id)
            return True
        except ResourceNotFoundError:
            return False

    def _load_commitment(self, commitment_id: str) -> Commitment:
        try:
            return (
                self._repo.get_commitment(commitment_id)
                if self._repo is not None
                else self._state.load_commitment(commitment_id)
            )
        except FileNotFoundError as exc:
            raise ResourceNotFoundError(f"世界级约定不存在：{commitment_id}") from exc

    def _thread_exists(self, thread_id: str) -> bool:
        try:
            self._load_thread(thread_id)
            return True
        except ResourceNotFoundError:
            return False

    def _load_thread(self, thread_id: str) -> Thread:
        try:
            return (
                self._repo.get_thread(thread_id)
                if self._repo is not None
                else self._state.load_thread(thread_id)
            )
        except FileNotFoundError as exc:
            raise ResourceNotFoundError(f"伏笔不存在：{thread_id}") from exc

    def _list_threads(self, arc_id: str | None = None) -> list[Thread]:
        if self._repo is not None:
            return self._repo.list_threads(arc_id=arc_id)
        items = self._state.list_threads()
        if arc_id is not None:
            items = [item for item in items if item.arc_id == arc_id]
        return items

    def _list_events(self) -> list[WorldEvent]:
        return (
            self._repo.list_events()
            if self._repo is not None
            else self._state.list_events()
        )

    def _load_summary(self, summary_id: str) -> SummaryNode:
        return self._state.load_summary(summary_id)

    def _summary_exists(self, summary_id: str) -> bool:
        return self._state.summary_path(summary_id).is_file()

    @staticmethod
    def _find_volume_index(volumes: list[Volume], volume_id: str) -> int:
        for idx, vol in enumerate(volumes):
            if vol.id == volume_id:
                return idx
        raise ResourceNotFoundError(f"卷不存在：{volume_id}")

    @staticmethod
    def _find_arc_index(
        volumes: list[Volume], arc_id: str
    ) -> tuple[int, int]:
        for vol_idx, vol in enumerate(volumes):
            for arc_idx, arc in enumerate(vol.arcs):
                if arc.id == arc_id:
                    return vol_idx, arc_idx
        raise ResourceNotFoundError(f"弧线不存在：{arc_id}")
