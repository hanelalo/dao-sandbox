"""宏观日常时间轴 Schema。"""

from __future__ import annotations

from datetime import UTC, datetime

from pydantic import Field, model_validator

from app.schemas.common import (
    CharacterId,
    NonEmptyStr,
    StrictModel,
    TimelineId,
)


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
