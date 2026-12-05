"""世界状态 Schema：贯穿全作的慢变量（世界宪法 + 天下公告板）。

`World` 只承载跨场景长期有效的全局设定：
- `meta`：标题、基调、主题；
- `world_rules`：世界常识与硬规则；
- `clock`：宏观天数时钟；
- `macro_state`：大势力格局与全天下公开传闻。

局部秘密、副本布景、倒计时与场上物件属于 `Scene`，不进入本模型。
"""

from __future__ import annotations

from pydantic import Field

from app.schemas.common import ClockId, NonEmptyStr, StrictModel, TrimmedStr


class WorldMeta(StrictModel):
    title: NonEmptyStr
    tone: NonEmptyStr
    theme: NonEmptyStr


class TickingClock(StrictModel):
    """只在所属场景 / 副本内生效的倒计时。"""

    id: ClockId
    name: NonEmptyStr
    remaining_hours: int = Field(ge=0)


class WorldClock(StrictModel):
    current_day: int = Field(ge=1)
    time_desc: NonEmptyStr


class MacroState(StrictModel):
    """天下公告板：大势力格局与已经传遍天下的公开传闻。"""

    factions: dict[str, NonEmptyStr] = Field(default_factory=dict)
    public_rumors: list[TrimmedStr] = Field(default_factory=list)


class World(StrictModel):
    meta: WorldMeta
    world_rules: NonEmptyStr
    clock: WorldClock
    macro_state: MacroState
