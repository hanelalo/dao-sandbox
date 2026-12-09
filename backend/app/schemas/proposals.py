"""V2.0 M21 统一待审批提案队列 Schema（proposals/prop_*.json）。"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from app.schemas.character import Character
from app.schemas.common import (
    EventId,
    NonEmptyStr,
    ProposalId,
    SceneId,
    StrictModel,
    TrimmedStr,
)
from app.schemas.entities import Faction, Item
from app.schemas.events import WorldEvent
from app.schemas.knowledge import Fact
from app.schemas.world import World

ProposalKind = Literal[
    "death",
    "item_transfer",
    "breakthrough",
    "faction_relation",
    "faction_membership",
    "publicize_fact",
    "evolution",
]
ProposalStatus = Literal["pending", "accepted", "rejected"]
ProposalSource = Literal["world_sim", "stage_rule", "settle", "manual"]


class Proposal(StrictModel):
    """落盘于 `proposals/prop_*.json` 的高影响变更提案。"""

    id: ProposalId
    kind: ProposalKind
    title: NonEmptyStr
    summary: NonEmptyStr
    reason: TrimmedStr = ""
    payload: dict[str, Any] = Field(default_factory=dict)
    source: ProposalSource = "world_sim"
    source_event_id: EventId | None = None
    source_scene_id: SceneId | None = None
    status: ProposalStatus = "pending"
    created_day: int = Field(ge=1)
    resolved_day: int | None = Field(default=None, ge=1)
    resolution_note: TrimmedStr | None = None


class ResolveProposalRequest(StrictModel):
    """采纳或驳回统一提案。"""

    decision: Literal["accept", "reject"]
    override_payload: dict[str, Any] | None = None
    resolution_note: TrimmedStr | None = None


class ResolveProposalResponse(StrictModel):
    """审批统一提案后返回受影响实体的最新快照。"""

    proposal: Proposal
    world: World | None = None
    characters: list[Character] = Field(default_factory=list)
    factions: list[Faction] = Field(default_factory=list)
    items: list[Item] = Field(default_factory=list)
    facts: list[Fact] = Field(default_factory=list)
    event: WorldEvent | None = None


class DeleteProposalResponse(StrictModel):
    deleted: bool = True
    proposal_id: ProposalId
