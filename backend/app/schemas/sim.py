"""V2.0 M21 分级世界模拟、冲突钩子、预算预估与 L4 群演 Schema。"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from app.schemas.agenda import Agenda
from app.schemas.character import (
    Character,
    CognitiveCard,
    EvolvingProfile,
)
from app.schemas.common import (
    CharacterId,
    FactId,
    FactionId,
    ItemId,
    LocationId,
    NonEmptyStr,
    RealmId,
    SceneId,
    StrictModel,
    TrimmedStr,
)
from app.schemas.entities import Faction, FactionRelation
from app.schemas.proposals import Proposal
from app.schemas.scene import Scene
from app.schemas.timeline import (
    ConflictHook,
    ConflictHookKind,
    FactionSimUpdate,
    SimStats,
    TimelineEntry,
)
from app.schemas.usage import UsageSummary
from app.schemas.world import RumorProposal, World

__all__ = [
    "CharacterSimBatchOutput",
    "CharacterSimItemOutput",
    "ConflictHook",
    "ConflictHookKind",
    "ExpiredClockSummary",
    "FactionMembershipProposalDraft",
    "FactionRelationProposalDraft",
    "FactionSimBatchOutput",
    "FactionSimItemOutput",
    "FactionSimUpdate",
    "PromoteCharacterRequest",
    "SimProposalDraft",
    "SimStats",
    "SpawnExtraRequest",
    "SpawnExtraResponse",
    "TimeskipPreviewRequest",
    "TimeskipPreviewResponse",
    "WorldSimTimeskipPayload",
    "WorldSimTimeskipRequest",
]


class TimeskipPreviewRequest(StrictModel):
    days: int = Field(default=30, ge=1, le=365)
    include_character_ids: list[CharacterId] = Field(default_factory=list)
    exclude_character_ids: list[CharacterId] = Field(default_factory=list)
    max_calls: int | None = Field(default=None, ge=1, le=200)


class TimeskipPreviewResponse(StrictModel):
    days: int = Field(ge=1, le=365)
    blocked_reason: str | None = None
    active_scene_ids: list[SceneId] = Field(default_factory=list)
    suspended_scene_ids: list[SceneId] = Field(default_factory=list)
    l0_character_ids: list[CharacterId] = Field(default_factory=list)
    l1_character_ids: list[CharacterId] = Field(default_factory=list)
    l1_batches: list[list[CharacterId]] = Field(default_factory=list)
    l2_faction_ids: list[FactionId] = Field(default_factory=list)
    l2_batches: list[list[FactionId]] = Field(default_factory=list)
    l3_character_ids: list[CharacterId] = Field(default_factory=list)
    degraded_character_ids: list[CharacterId] = Field(default_factory=list)
    estimated_calls: int = Field(ge=0)
    max_calls: int = Field(ge=1)
    within_budget: bool = True


class WorldSimTimeskipRequest(StrictModel):
    days: int = Field(default=30, ge=1, le=365)
    include_character_ids: list[CharacterId] = Field(default_factory=list)
    exclude_character_ids: list[CharacterId] = Field(default_factory=list)
    max_calls: int | None = Field(default=None, ge=1, le=200)


class ExpiredClockSummary(StrictModel):
    clock_id: str
    name: NonEmptyStr
    expiry_hook: TrimmedStr | None = None


class WorldSimTimeskipPayload(StrictModel):
    timeline_entry: TimelineEntry
    world: World
    characters: list[Character]
    factions: list[Faction] = Field(default_factory=list)
    scenes: list[Scene] = Field(default_factory=list)
    triggered_clocks: list[ExpiredClockSummary] = Field(default_factory=list)
    conflict_hooks: list[ConflictHook] = Field(default_factory=list)
    proposals: list[Proposal] = Field(default_factory=list)
    filtered_warnings: list[str] = Field(default_factory=list)
    sim_stats: SimStats
    usage: UsageSummary | None = None


# ---------------------------------------------------------------------------
# LLM 批量模拟结构化输出 Schema（L2 势力 + L1 角色）
# ---------------------------------------------------------------------------


class FactionRelationProposalDraft(StrictModel):
    target_faction_id: FactionId
    new_relation: FactionRelation
    symmetric: bool = True
    reason: NonEmptyStr


class FactionMembershipProposalDraft(StrictModel):
    action: Literal["join", "leave", "rank_change"]
    character_id: CharacterId
    rank: TrimmedStr = "成员"
    public: bool = True
    reason: NonEmptyStr


class FactionSimItemOutput(StrictModel):
    faction_id: FactionId
    summary: NonEmptyStr
    updated_agenda: Agenda | None = None
    minor_character_notes: dict[CharacterId, NonEmptyStr] = Field(
        default_factory=dict
    )
    relation_proposals: list[FactionRelationProposalDraft] = Field(
        default_factory=list
    )
    membership_proposals: list[FactionMembershipProposalDraft] = Field(
        default_factory=list
    )
    new_rumors: list[RumorProposal] = Field(default_factory=list)


class FactionSimBatchOutput(StrictModel):
    results: list[FactionSimItemOutput] = Field(default_factory=list)


class SimProposalDraft(StrictModel):
    kind: Literal[
        "death",
        "item_transfer",
        "breakthrough",
        "publicize_fact",
        "evolution",
    ]
    title: NonEmptyStr
    summary: NonEmptyStr
    reason: TrimmedStr = ""
    target_character_id: CharacterId | None = None
    item_id: ItemId | None = None
    from_character_id: CharacterId | None = None
    to_character_id: CharacterId | None = None
    to_location_id: LocationId | None = None
    target_realm_id: RealmId | None = None
    target_stage_index: int | None = Field(default=None, ge=0)
    new_tier: TrimmedStr | None = None
    fact_id: FactId | None = None
    evolving_profile: EvolvingProfile | None = None


class CharacterSimItemOutput(StrictModel):
    character_id: CharacterId
    brief: NonEmptyStr
    memory_note: NonEmptyStr | None = None
    updated_goal: TrimmedStr | None = None
    updated_agenda: Agenda | None = None
    target_item_id: ItemId | None = None
    minor_character_notes: dict[CharacterId, NonEmptyStr] = Field(
        default_factory=dict
    )
    proposals: list[SimProposalDraft] = Field(default_factory=list)


class CharacterSimBatchOutput(StrictModel):
    results: list[CharacterSimItemOutput] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# L4 群演按需生成与晋升 Schema
# ---------------------------------------------------------------------------


class SpawnExtraRequest(StrictModel):
    location_id: LocationId
    faction_id: FactionId | None = None
    role_hint: TrimmedStr | None = Field(default=None, max_length=120)
    name: TrimmedStr | None = Field(default=None, max_length=40)
    count: int = Field(default=1, ge=1, le=5)

    @model_validator(mode="after")
    def _validate_name_count(self) -> SpawnExtraRequest:
        if self.name and self.count > 1:
            raise ValueError("指定固定姓名时 count 只能为 1")
        return self


class SpawnExtraResponse(StrictModel):
    characters: list[Character]
    faction: Faction | None = None


class PromoteCharacterRequest(StrictModel):
    target_tier_level: Literal["minor", "major"] = "minor"
    core_obsession: TrimmedStr | None = None
    evolving_profile: EvolvingProfile | None = None
    cognitive_card: CognitiveCard | None = None
    agenda: Agenda | None = None
