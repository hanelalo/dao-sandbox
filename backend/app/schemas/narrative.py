"""V2.0 M23 叙事层 Schema：卷、弧线、世界级约定、伏笔追踪与接口契约。"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from app.schemas.common import (
    ArcId,
    CharacterId,
    CommitmentId,
    EventId,
    FactId,
    FactionId,
    LocationId,
    NonEmptyStr,
    SceneId,
    StrictModel,
    SummaryId,
    ThreadId,
    TrimmedStr,
    VolumeId,
)
from app.schemas.events import SummaryNode, WorldEvent
from app.schemas.usage import UsageSummary

ArcStatus = Literal["planned", "active", "closed"]
CommitmentStatus = Literal["pending", "fulfilled", "broken", "expired"]
ThreadStatus = Literal["planted", "hinted", "paid_off", "dropped"]
PartyId = CharacterId | FactionId


def _dedupe(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result


class Arc(StrictModel):
    """卷下的单条故事弧线。"""

    id: ArcId
    title: NonEmptyStr
    status: ArcStatus = "planned"
    synopsis: TrimmedStr | None = None
    scene_ids: list[SceneId] = Field(default_factory=list)
    summary_id: SummaryId | None = None

    @model_validator(mode="after")
    def _dedupe_scenes(self) -> Arc:
        object.__setattr__(self, "scene_ids", _dedupe(self.scene_ids))
        return self


class Volume(StrictModel):
    """故事大卷：聚合若干弧线。"""

    id: VolumeId
    title: NonEmptyStr
    synopsis: TrimmedStr | None = None
    arcs: list[Arc] = Field(default_factory=list)
    summary_id: SummaryId | None = None


class VolumeLibrary(StrictModel):
    """`narrative/volumes.json` 根对象；全局校验卷 ID 与弧线 ID 唯一。"""

    volumes: list[Volume] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_unique_ids(self) -> VolumeLibrary:
        vol_ids = [vol.id for vol in self.volumes]
        if len(vol_ids) != len(set(vol_ids)):
            raise ValueError("narrative/volumes.json 中存在重复的 volume.id")
        arc_ids = [arc.id for vol in self.volumes for arc in vol.arcs]
        if len(arc_ids) != len(set(arc_ids)):
            raise ValueError("narrative/volumes.json 中存在重复的 arc.id")
        return self


class Commitment(StrictModel):
    """世界级约定 / 倒计时（如“三年之约”）。"""

    id: CommitmentId
    title: NonEmptyStr
    party_ids: list[PartyId] = Field(min_length=1)
    deadline_day: int = Field(ge=1)
    warn_days_before: int = Field(default=7, ge=0, le=365)
    stakes: NonEmptyStr
    location_id: LocationId | None = None
    secrecy_fact_id: FactId | None = None
    status: CommitmentStatus = "pending"
    warned_pre_due: bool = False
    created_day: int = Field(default=1, ge=1)

    @model_validator(mode="after")
    def _dedupe_parties(self) -> Commitment:
        object.__setattr__(self, "party_ids", _dedupe(self.party_ids))
        return self


class Thread(StrictModel):
    """长篇伏笔追踪条目。"""

    id: ThreadId
    title: NonEmptyStr
    description: TrimmedStr | None = None
    planted_event_id: EventId
    hint_event_ids: list[EventId] = Field(default_factory=list)
    payoff_event_id: EventId | None = None
    arc_id: ArcId | None = None
    secrecy_fact_id: FactId | None = None
    status: ThreadStatus = "planted"

    @model_validator(mode="after")
    def _validate_thread(self) -> Thread:
        object.__setattr__(
            self, "hint_event_ids", _dedupe(self.hint_event_ids)
        )
        if self.status == "paid_off" and self.payoff_event_id is None:
            raise ValueError("已回收（paid_off）伏笔必须关联 payoff_event_id")
        return self


class ThreadSuggestion(StrictModel):
    """结算复盘提出的伏笔埋设 / 推进 / 回收建议（需作者审批）。"""

    action: Literal["plant", "hint", "payoff"]
    thread_id: ThreadId | None = None
    title: NonEmptyStr
    reason: NonEmptyStr


class NarrativeOverview(StrictModel):
    volumes: list[Volume] = Field(default_factory=list)
    commitments: list[Commitment] = Field(default_factory=list)
    threads: list[Thread] = Field(default_factory=list)
    summaries: list[SummaryNode] = Field(default_factory=list)


class CreateVolumeRequest(StrictModel):
    id: VolumeId | None = None
    title: NonEmptyStr
    synopsis: TrimmedStr | None = None


class UpdateVolumeRequest(StrictModel):
    title: NonEmptyStr | None = None
    synopsis: TrimmedStr | None = None
    clear_synopsis: bool = False


class CreateArcRequest(StrictModel):
    id: ArcId | None = None
    title: NonEmptyStr
    status: ArcStatus = "planned"
    synopsis: TrimmedStr | None = None


class UpdateArcRequest(StrictModel):
    title: NonEmptyStr | None = None
    status: ArcStatus | None = None
    synopsis: TrimmedStr | None = None
    clear_synopsis: bool = False


class CreateCommitmentRequest(StrictModel):
    id: CommitmentId | None = None
    title: NonEmptyStr
    party_ids: list[PartyId] = Field(min_length=1)
    deadline_day: int = Field(ge=1)
    warn_days_before: int = Field(default=7, ge=0, le=365)
    stakes: NonEmptyStr
    location_id: LocationId | None = None
    secrecy_fact_id: FactId | None = None


class UpdateCommitmentRequest(StrictModel):
    title: NonEmptyStr | None = None
    party_ids: list[PartyId] | None = Field(default=None, min_length=1)
    deadline_day: int | None = Field(default=None, ge=1)
    warn_days_before: int | None = Field(default=None, ge=0, le=365)
    stakes: NonEmptyStr | None = None
    location_id: LocationId | None = None
    clear_location_id: bool = False
    secrecy_fact_id: FactId | None = None
    clear_secrecy_fact_id: bool = False
    status: CommitmentStatus | None = None


class CreateThreadRequest(StrictModel):
    id: ThreadId | None = None
    title: NonEmptyStr
    description: TrimmedStr | None = None
    planted_event_id: EventId | None = None
    hint_event_ids: list[EventId] = Field(default_factory=list)
    payoff_event_id: EventId | None = None
    arc_id: ArcId | None = None
    secrecy_fact_id: FactId | None = None
    status: ThreadStatus = "planted"


class UpdateThreadRequest(StrictModel):
    title: NonEmptyStr | None = None
    description: TrimmedStr | None = None
    clear_description: bool = False
    add_hint_event_id: EventId | None = None
    payoff_event_id: EventId | None = None
    arc_id: ArcId | None = None
    clear_arc_id: bool = False
    secrecy_fact_id: FactId | None = None
    clear_secrecy_fact_id: bool = False
    status: ThreadStatus | None = None


class ApplyThreadSuggestionRequest(StrictModel):
    scene_id: SceneId
    action: Literal["plant", "hint", "payoff"]
    thread_id: ThreadId | None = None
    title: NonEmptyStr
    reason: TrimmedStr = ""
    arc_id: ArcId | None = None
    secrecy_fact_id: FactId | None = None


class ThreadMutationResponse(StrictModel):
    thread: Thread
    event: WorldEvent | None = None


class NarrativeSummaryResponse(StrictModel):
    summary: SummaryNode
    event: WorldEvent | None = None
    volumes: list[Volume] = Field(default_factory=list)
    usage: UsageSummary | None = None


class DeleteNarrativeItemResponse(StrictModel):
    deleted: bool = True
    id: str
