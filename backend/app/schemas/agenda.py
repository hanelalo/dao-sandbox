"""V2.0 M21 角色与势力议程 Schema（天道视角，不直接注入其他角色）。"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from app.schemas.common import LocationId, NonEmptyStr, StrictModel

AgendaStepStatus = Literal[
    "pending",
    "in_progress",
    "done",
    "failed",
    "abandoned",
]


class AgendaStep(StrictModel):
    """议程中的单步行动计划。"""

    description: NonEmptyStr
    status: AgendaStepStatus = "pending"


class Agenda(StrictModel):
    """L1 角色与 L2 势力共用的议程结构。"""

    long_term_goal: NonEmptyStr
    current_plan: list[AgendaStep] = Field(default_factory=list, max_length=5)
    location_intent_id: LocationId | None = None
    travel_days_progress: int = Field(default=0, ge=0)


def coerce_agenda(value: Any) -> Any:
    """将 V1.7 遗留字符串格式的 Faction.agenda 无损转为 Agenda 结构。"""
    if value is None:
        return None
    if isinstance(value, str):
        cleaned = value.strip()
        if not cleaned:
            return None
        return {"long_term_goal": cleaned}
    return value
