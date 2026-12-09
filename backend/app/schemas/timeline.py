"""宏观日常时间轴 Schema。"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from pydantic import Field, model_validator

from app.schemas.common import (
    ArcId,
    CharacterId,
    CommitmentId,
    FactionId,
    HookId,
    ItemId,
    LocationId,
    NonEmptyStr,
    StrictModel,
    TimelineId,
    TrimmedStr,
)

ConflictHookKind = Literal[
    "co_location",
    "unique_item_contest",
    "hostile_factions",
    "commitment_due",
]


class ConflictHook(StrictModel):
    """确定性冲突检测产出的可一键预填开台钩子。"""

    id: HookId
    kind: ConflictHookKind
    priority: int = Field(default=3, ge=1, le=5)
    title: NonEmptyStr
    location_id: LocationId | None = None
    location_name: NonEmptyStr
    participant_ids: list[CharacterId] = Field(min_length=1)
    initial_conflict: NonEmptyStr
    suggested_hidden_truth: TrimmedStr | None = None
    related_item_id: ItemId | None = None
    related_faction_ids: list[FactionId] = Field(default_factory=list)
    related_commitment_id: CommitmentId | None = None
    arc_id: ArcId | None = None
    created_day: int = Field(ge=1)


class FactionSimUpdate(StrictModel):
    """单次世界模拟中单个势力的宏观动向简报。"""

    faction_id: FactionId
    faction_name: NonEmptyStr
    summary: NonEmptyStr


class SimStats(StrictModel):
    """分级世界模拟的 LOD 分布与预算统计。"""

    budget_max_calls: int = Field(ge=1)
    estimated_calls: int = Field(ge=0)
    actual_calls: int = Field(ge=0)
    l0_skipped_ids: list[CharacterId] = Field(default_factory=list)
    l1_simulated_ids: list[CharacterId] = Field(default_factory=list)
    l2_faction_ids: list[FactionId] = Field(default_factory=list)
    l3_character_ids: list[CharacterId] = Field(default_factory=list)
    degraded_character_ids: list[CharacterId] = Field(default_factory=list)
    filtered_output_count: int = Field(default=0, ge=0)
    proposals_created: int = Field(default=0, ge=0)
    hooks_created: int = Field(default=0, ge=0)


class DailyBrief(StrictModel):
    """一次 Time Skip 中单个角色的日常简报与经验结算。"""

    character_id: CharacterId
    name: NonEmptyStr
    brief: NonEmptyStr
    exp_gained: int = Field(ge=0, le=100)
    exp_progress: int = Field(ge=0, le=100)
    bottleneck_locked: bool


class TimelineEntry(StrictModel):
    """时间轴上的一个日常节点，追加写入 timeline.json。"""

    id: TimelineId
    start_day: int = Field(ge=1)
    end_day: int = Field(ge=1)
    days_elapsed: int = Field(ge=1)
    time_desc: NonEmptyStr
    briefs: list[DailyBrief] = Field(default_factory=list)
    faction_updates: list[FactionSimUpdate] = Field(default_factory=list)
    conflict_hooks: list[ConflictHook] = Field(default_factory=list)
    sim_stats: SimStats | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @model_validator(mode="after")
    def _validate_entry(self) -> TimelineEntry:
        if self.end_day != self.start_day + self.days_elapsed:
            raise ValueError("end_day 必须等于 start_day + days_elapsed")
        character_ids = [brief.character_id for brief in self.briefs]
        if len(character_ids) != len(set(character_ids)):
            raise ValueError("briefs 中存在重复角色")
        return self


class Timeline(StrictModel):
    """timeline.json 的根对象。"""

    entries: list[TimelineEntry] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique_entry_ids(self) -> Timeline:
        entry_ids = [entry.id for entry in self.entries]
        if len(entry_ids) != len(set(entry_ids)):
            raise ValueError("timeline entries 中存在重复 id")
        return self
