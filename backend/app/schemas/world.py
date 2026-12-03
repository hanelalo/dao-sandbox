"""世界状态 Schema。"""

from __future__ import annotations

from pydantic import Field, model_validator

from app.schemas.common import ClockId, NonEmptyStr, StrictModel, TrimmedStr


class WorldMeta(StrictModel):
    title: NonEmptyStr
    tone: NonEmptyStr
    theme: NonEmptyStr


class TickingClock(StrictModel):
    id: ClockId
    name: NonEmptyStr
    remaining_hours: int = Field(ge=0)


class WorldClock(StrictModel):
    current_day: int = Field(ge=1)
    time_desc: NonEmptyStr
    ticking_clocks: list[TickingClock] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique_clock_ids(self) -> WorldClock:
        clock_ids = [clock.id for clock in self.ticking_clocks]
        if len(clock_ids) != len(set(clock_ids)):
            raise ValueError("ticking_clocks 中存在重复的 id")
        return self


class ObjectiveWorld(StrictModel):
    static_rules: NonEmptyStr
    hidden_truth: NonEmptyStr


class DynamicState(StrictModel):
    locations: dict[str, NonEmptyStr] = Field(default_factory=dict)
    key_items: dict[str, NonEmptyStr] = Field(default_factory=dict)
    public_rumors: list[TrimmedStr] = Field(default_factory=list)


class World(StrictModel):
    meta: WorldMeta
    objective_world: ObjectiveWorld
    clock: WorldClock
    dynamic_state: DynamicState
