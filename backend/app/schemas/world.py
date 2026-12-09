"""世界状态 Schema：贯穿全作的慢变量（世界宪法 + 天下公告板）。

`World` 只承载跨场景长期有效的全局设定：
- `meta`：标题、基调、主题；
- `world_rules`：世界常识与硬规则；
- `clock`：宏观天数时钟；
- `macro_state`：大势力格局与带生命周期的全天下公开传闻。

局部秘密、副本布景、倒计时与场上物件属于 `Scene`，不进入本模型。
"""

from __future__ import annotations

from typing import Any

from pydantic import Field, field_validator, model_validator

from app.schemas.common import ClockId, NonEmptyStr, RumorId, StrictModel, TrimmedStr

# 新传闻的默认保质期；作者可在前端逐条覆盖。
DEFAULT_RUMOR_TTL_DAYS = 14
MAX_RUMOR_TTL_DAYS = 365


class WorldMeta(StrictModel):
    title: NonEmptyStr
    tone: NonEmptyStr
    theme: NonEmptyStr


class TickingClock(StrictModel):
    """只在所属场景 / 副本内生效的倒计时。"""

    id: ClockId
    name: NonEmptyStr
    remaining_hours: int = Field(ge=0)
    # V1.6 新增：每轮 CHARACTER_TURN 自动扣减小时数；0 表示仅靠快进或裁判显式扣减。
    hours_per_turn: int = Field(default=0, ge=0, le=24)
    # V1.6 新增：归零时自动生成的危机提示 / 天道钩子正文（必须通过秘密安检）。
    expiry_hook: TrimmedStr | None = None
    # V1.6 新增：是否已触发过归零危机，防止重复触发。
    expired_triggered: bool = False


class WorldClock(StrictModel):
    current_day: int = Field(ge=1)
    time_desc: NonEmptyStr


class RumorItem(StrictModel):
    """天下公告板上的一条公开传闻。

    传闻只在 `expires_day` 当天及之前有效；宏观快进推进到
    `current_day > expires_day` 时由确定性代码清理，零 LLM 消耗。
    """

    id: RumorId
    content: NonEmptyStr
    created_day: int = Field(ge=1)
    expires_day: int = Field(ge=1)

    @model_validator(mode="after")
    def _expires_after_created(self) -> RumorItem:
        if self.expires_day < self.created_day:
            raise ValueError("expires_day 不能早于 created_day")
        return self


class RumorProposal(StrictModel):
    """LLM 余波单给出的新传闻草案；确认后才由作者转成 RumorItem。"""

    content: NonEmptyStr
    ttl_days: int = Field(
        default=DEFAULT_RUMOR_TTL_DAYS,
        ge=1,
        le=MAX_RUMOR_TTL_DAYS,
    )


class MacroState(StrictModel):
    """天下公告板：大势力格局与已经传遍天下的公开传闻。"""

    factions: dict[str, NonEmptyStr] = Field(default_factory=dict)
    public_rumors: list[RumorItem] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique_rumors(self) -> MacroState:
        ids = [rumor.id for rumor in self.public_rumors]
        if len(ids) != len(set(ids)):
            raise ValueError("public_rumors 中存在重复 id")
        contents = [rumor.content for rumor in self.public_rumors]
        if len(contents) != len(set(contents)):
            raise ValueError("public_rumors 中存在重复内容")
        return self


class World(StrictModel):
    meta: WorldMeta
    world_rules: NonEmptyStr
    # V1.7 M19：面向角色 System 注入的世界常识摘要（绝不泄露秘密与禁词）。
    character_rules_summary: TrimmedStr | None = None
    clock: WorldClock
    macro_state: MacroState

    @field_validator("character_rules_summary", mode="before")
    @classmethod
    def _clean_character_rules_summary(cls, value: Any) -> Any:
        if isinstance(value, str) and value.strip() == "":
            return None
        return value
