"""剧本推荐场景预设 Schema（data/scene_presets.json）。

推荐场景预设从前端硬编码解耦，独立存放于 `scene_presets.json`，
不混入 `world.json`（保持世界慢变量与副本局部秘密的职责边界）。
"""

from __future__ import annotations

from typing import Any

from pydantic import Field, model_validator

from app.schemas.common import (
    CharacterId,
    NonEmptyStr,
    PresetId,
    StrictModel,
    TrimmedStr,
)
from app.schemas.scene import HiddenOpportunity, Scene, SceneMode
from app.schemas.world import TickingClock


class ScenePreset(StrictModel):
    """一条开台推荐场景 / 副本预设。"""

    id: PresetId
    name: NonEmptyStr = Field(max_length=80)
    description: str = Field(default="", max_length=300)
    mode: SceneMode = "DUNGEON"
    location: NonEmptyStr
    participant_ids: list[CharacterId] = Field(default_factory=list)
    initial_conflict: NonEmptyStr
    override_rules: TrimmedStr | None = None
    hidden_truth: NonEmptyStr | None = None
    secret_keywords: list[NonEmptyStr] = Field(default_factory=list)
    local_state: dict[str, Any] = Field(default_factory=dict)
    ticking_clocks: list[TickingClock] = Field(default_factory=list)
    hidden_opportunities: list[HiddenOpportunity] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_preset(self) -> ScenePreset:
        if len(self.participant_ids) != len(set(self.participant_ids)):
            raise ValueError("participant_ids 中存在重复角色")
        clock_ids = [clock.id for clock in self.ticking_clocks]
        if len(clock_ids) != len(set(clock_ids)):
            raise ValueError("ticking_clocks 中存在重复 id")
        opp_ids = [item.id for item in self.hidden_opportunities]
        if len(opp_ids) != len(set(opp_ids)):
            raise ValueError("hidden_opportunities 中存在重复 id")
        return self

    def to_validation_scene(self) -> Scene:
        """构造一个只用于隔离安检的临时 Scene（至少保留一个占位参与者）。"""
        participants = self.participant_ids or ["char_preset_check"]
        return Scene(
            scene_id="scene_preset_check",
            mode=self.mode,
            location=self.location,
            participants=participants,
            initial_conflict=self.initial_conflict,
            override_rules=self.override_rules,
            hidden_truth=self.hidden_truth,
            secret_keywords=self.secret_keywords,
            local_state=self.local_state,
            ticking_clocks=self.ticking_clocks,
            hidden_opportunities=self.hidden_opportunities,
        )


class ScenePresetLibrary(StrictModel):
    """scene_presets.json 的根对象。"""

    presets: list[ScenePreset] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique_ids(self) -> ScenePresetLibrary:
        ids = [item.id for item in self.presets]
        if len(ids) != len(set(ids)):
            raise ValueError("scene_presets 中存在重复 id")
        return self
