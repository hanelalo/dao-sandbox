"""V2.0 M24 大世界工作台（全局搜索、反向引用、三类图谱、收件箱）Schema。"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from app.schemas.character import AccentColor, CharacterTier
from app.schemas.common import (
    ArcId,
    CharacterId,
    FactionId,
    LocationId,
    NonEmptyStr,
    StrictModel,
    TrimmedStr,
)
from app.schemas.entities import FactionRelation, LocationKind
from app.schemas.knowledge import Secrecy
from app.schemas.proposals import Proposal
from app.schemas.timeline import ConflictHook

SearchEntityKind = Literal[
    "character",
    "location",
    "faction",
    "item",
    "fact",
    "event",
]


class SearchHit(StrictModel):
    kind: SearchEntityKind
    id: str
    title: str
    subtitle: str = ""
    tags: list[str] = Field(default_factory=list)
    extra: dict[str, Any] = Field(default_factory=dict)


class WorkbenchSearchResponse(StrictModel):
    query: str
    total: int
    hits: list[SearchHit] = Field(default_factory=list)


class EntityReferenceItem(StrictModel):
    kind: str
    id: str
    title: str
    relation: str


class EntityReferencesResponse(StrictModel):
    kind: SearchEntityKind
    id: str
    title: str
    summary: str = ""
    references: list[EntityReferenceItem] = Field(default_factory=list)


class RelationGraphNode(StrictModel):
    id: CharacterId
    name: str
    tier_level: CharacterTier
    realm_label: str
    location_id: LocationId | None = None
    location_name: str = ""
    faction_ids: list[FactionId] = Field(default_factory=list)
    alive: bool = True
    accent_color: AccentColor | None = None
    seal_text: str | None = None
    avatar_file: str | None = None


class RelationGraphEdge(StrictModel):
    source: CharacterId
    target: CharacterId
    trust: int = Field(ge=-100, le=100)
    impression: str = ""
    knows_true_identity: bool = True


class RelationGraphResponse(StrictModel):
    nodes: list[RelationGraphNode] = Field(default_factory=list)
    edges: list[RelationGraphEdge] = Field(default_factory=list)
    total_matching_characters: int = 0
    truncated: bool = False


class FactionGraphNode(StrictModel):
    id: FactionId
    name: str
    description: str
    size_level: int = Field(ge=1, le=5)
    top_realm_name: str | None = None
    member_count: int = 0
    hq_location_id: LocationId | None = None
    hq_location_name: str | None = None


class FactionGraphEdge(StrictModel):
    source: FactionId
    target: FactionId
    relation: FactionRelation


class FactionGraphResponse(StrictModel):
    nodes: list[FactionGraphNode] = Field(default_factory=list)
    edges: list[FactionGraphEdge] = Field(default_factory=list)


class LocationMapNode(StrictModel):
    id: LocationId
    name: str
    kind: LocationKind
    parent_id: LocationId | None = None
    description: str
    danger_level: int = Field(ge=0, le=5)
    controlled_by: FactionId | None = None
    controlled_by_name: str | None = None
    adjacent: dict[LocationId, int] = Field(default_factory=dict)
    character_ids: list[CharacterId] = Field(default_factory=list)
    character_names: list[str] = Field(default_factory=list)
    item_count: int = 0
    tags: list[str] = Field(default_factory=list)


class LocationMapResponse(StrictModel):
    locations: list[LocationMapNode] = Field(default_factory=list)


class InboxHookItem(StrictModel):
    entry_id: str
    entry_day: int
    hook: ConflictHook


class InboxResponse(StrictModel):
    pending_proposals: list[Proposal] = Field(default_factory=list)
    hooks: list[InboxHookItem] = Field(default_factory=list)


class BatchResolveItem(StrictModel):
    proposal_id: NonEmptyStr
    decision: Literal["accept", "reject"]
    override_payload: dict[str, Any] | None = None
    resolution_note: TrimmedStr | None = None


class BatchResolveProposalsRequest(StrictModel):
    items: list[BatchResolveItem] = Field(min_length=1, max_length=100)


class BatchResolveFailure(StrictModel):
    proposal_id: str
    error: str


class BatchResolveProposalsResponse(StrictModel):
    resolved_ids: list[str] = Field(default_factory=list)
    failed: list[BatchResolveFailure] = Field(default_factory=list)
    proposals: list[Proposal] = Field(default_factory=list)


class RelationFilterQuery(StrictModel):
    faction_id: FactionId | None = None
    location_id: LocationId | None = None
    arc_id: ArcId | None = None
    tier: CharacterTier | None = None
    q: str | None = None
    limit: int = Field(default=80, ge=1, le=300)


class FactVisibilityPreview(StrictModel):
    id: str
    secrecy: Secrecy
    content: str
