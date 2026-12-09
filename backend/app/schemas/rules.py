"""V1.7 M20 规则护栏、高影响提案与可选命运骰 Schema。"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from app.schemas.common import (
    CharacterId,
    ItemId,
    LocationId,
    NonEmptyStr,
    RealmId,
    StrictModel,
    TrimmedStr,
)

FateDiceTier = Literal["大成功", "成功", "勉强", "失败", "大失败"]
RuleProposalKind = Literal["death", "item_transfer", "breakthrough"]
RuleProposalStatus = Literal["pending", "approved", "rejected"]


class FateDiceRoll(StrictModel):
    """单次命运骰确定性掷骰记录（写入事件以保证撤回/重骰可复现）。"""

    seed: int
    raw_roll: int = Field(ge=1, le=100)
    modifier: int = 0
    effective_roll: int = Field(ge=1, le=100)
    tier: FateDiceTier
    summary: NonEmptyStr


class RuleProposal(StrictModel):
    """由规则护栏拦截的高影响变更提案（死亡/易主/跨阶突破），须作者确认落盘。"""

    id: NonEmptyStr
    kind: RuleProposalKind
    character_id: CharacterId | None = None
    item_id: ItemId | None = None
    from_character_id: CharacterId | None = None
    to_character_id: CharacterId | None = None
    to_location_id: LocationId | None = None
    target_realm_id: RealmId | None = None
    target_stage_index: int | None = Field(default=None, ge=0)
    summary: NonEmptyStr
    reason: TrimmedStr = ""
    turn: int = Field(ge=1)
    status: RuleProposalStatus = "pending"
