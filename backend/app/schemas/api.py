"""REST / SSE 请求与响应模型。"""

from __future__ import annotations

from typing import Any

from pydantic import Field, model_validator

from app.schemas.agent_io import (
    AftermathOutput,
    EvolutionProposal,
    ProgressionProposal,
)
from app.schemas.character import (
    Character,
    CharacterStatus,
    CognitiveCard,
    EvolvingProfile,
    ImmutableCore,
    Progression,
    Relationship,
)
from app.schemas.common import (
    ChapterId,
    CharacterId,
    NonEmptyStr,
    PovId,
    SceneId,
    StrictModel,
    TrimmedStr,
)
from app.schemas.lore import Lorebook
from app.schemas.scene import HiddenOpportunity, Scene, SceneEvent, SceneMode
from app.schemas.timeline import Timeline, TimelineEntry
from app.schemas.usage import UsageSummary
from app.schemas.world import (
    MacroState,
    TickingClock,
    World,
    WorldClock,
    WorldMeta,
)


def _deep_merge(base: Any, patch: Any) -> Any:
    """递归合并 dict；列表与标量按 patch 整体替换。

    Pydantic 的 `exclude_unset=True` 会递归剔除未提交的嵌套字段，
    因此顶层展开 `{**base, **updates}` 会让未提交的嵌套字段回落到默认值。
    这里逐层合并，保证「只改传闻」不会清空势力格局或宏观时钟。
    """
    if isinstance(base, dict) and isinstance(patch, dict):
        if not patch:
            # 显式提交 {} 表示清空该嵌套字典（如 factions / relationships）。
            return {}
        merged = dict(base)
        for key, value in patch.items():
            if key in merged:
                merged[key] = _deep_merge(merged[key], value)
            else:
                merged[key] = value
        return merged
    return patch


class WorldOverview(StrictModel):
    world: World
    characters: list[Character]
    scenes: list[Scene] = Field(default_factory=list)
    timeline: Timeline = Field(default_factory=Timeline)
    lorebook: Lorebook = Field(default_factory=Lorebook)


class WorldPatch(StrictModel):
    """天道手动微调世界；仅覆盖显式提供的字段。"""

    meta: WorldMeta | None = None
    world_rules: NonEmptyStr | None = None
    clock: WorldClock | None = None
    macro_state: MacroState | None = None

    def apply(self, world: World) -> World:
        updates = self.model_dump(exclude_unset=True, exclude_none=True)
        if not updates:
            return world.model_copy(deep=True)
        return World.model_validate(
            _deep_merge(world.model_dump(mode="python"), updates)
        )


class CharacterPatch(StrictModel):
    """天道手动微调角色 / 审批蜕变；仅覆盖显式提供的字段。"""

    location: NonEmptyStr | None = None
    status: CharacterStatus | None = None
    inventory: list[NonEmptyStr] | None = None
    immutable_core: ImmutableCore | None = None
    evolving_profile: EvolvingProfile | None = None
    progression: Progression | None = None
    cognitive_card: CognitiveCard | None = None
    relationships: dict[str, Relationship] | None = None
    # 深合并无法删除单个字典键；用显式列表删除指定关系。
    relationship_removals: list[CharacterId] = Field(default_factory=list)
    private_memory: list[NonEmptyStr] | None = None
    revealed_phrases: list[NonEmptyStr] | None = None

    def apply(self, character: Character) -> Character:
        updates = self.model_dump(exclude_unset=True, exclude_none=True)
        removals = updates.pop("relationship_removals", [])
        base = character.model_dump(mode="python")
        merged = _deep_merge(base, updates) if updates else base
        if removals:
            relationships = merged.get("relationships")
            if isinstance(relationships, dict):
                for character_id in removals:
                    relationships.pop(character_id, None)
        return Character.model_validate(merged)


class CreateSceneRequest(StrictModel):
    scene_id: SceneId | None = None
    mode: SceneMode = "DUNGEON"
    location: NonEmptyStr
    participants: list[CharacterId] = Field(min_length=1)
    initial_conflict: NonEmptyStr
    override_rules: TrimmedStr | None = None
    hidden_truth: NonEmptyStr | None = None
    secret_keywords: list[NonEmptyStr] = Field(default_factory=list)
    local_state: dict[str, Any] = Field(default_factory=dict)
    ticking_clocks: list[TickingClock] = Field(default_factory=list)
    hidden_opportunities: list[HiddenOpportunity] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_participant_count(self) -> CreateSceneRequest:
        # 余韵小剧场允许 1 人 NORMAL；副本至少 2 人。
        if self.mode == "DUNGEON" and len(self.participants) < 2:
            raise ValueError("副本模式至少需要 2 名参与者")
        clock_ids = [clock.id for clock in self.ticking_clocks]
        if len(clock_ids) != len(set(clock_ids)):
            raise ValueError("ticking_clocks 中存在重复的 id")
        return self

    def to_scene(self, scene_id: str) -> Scene:
        return Scene(
            scene_id=scene_id,
            mode=self.mode,
            location=self.location,
            participants=self.participants,
            initial_conflict=self.initial_conflict,
            override_rules=self.override_rules,
            hidden_truth=self.hidden_truth,
            secret_keywords=self.secret_keywords,
            local_state=self.local_state,
            ticking_clocks=self.ticking_clocks,
            hidden_opportunities=self.hidden_opportunities,
        )


class NextTurnRequest(StrictModel):
    forced_actor_id: CharacterId | None = None


class InjectRequest(StrictModel):
    event_text: NonEmptyStr
    visible_to: list[CharacterId] | None = None
    # 作者显式声明本事件合法公开的秘密短语；未声明的秘密会被 422 拒绝。
    reveal_phrases: list[NonEmptyStr] = Field(default_factory=list)


class SettleRequest(StrictModel):
    trigger_evolution_ids: list[CharacterId] = Field(default_factory=list)


class TimeskipRequest(StrictModel):
    days: int = Field(default=30, ge=1, le=365)


class WriterRenderRequest(StrictModel):
    scene_ids: list[SceneId] = Field(min_length=1)
    pov_char_id: PovId
    word_count: int = Field(default=1500, ge=200, le=20000)


class NextTurnPayload(StrictModel):
    event: SceneEvent
    scene: Scene
    characters: list[Character]
    usage: UsageSummary | None = None


class SettlePayload(StrictModel):
    scene: Scene
    updated_characters: list[Character]
    aftermath: AftermathOutput
    evolution_proposals: dict[CharacterId, EvolutionProposal] = Field(
        default_factory=dict
    )
    progression_proposals: dict[CharacterId, ProgressionProposal] = Field(
        default_factory=dict
    )
    usage: UsageSummary | None = None


class TimeskipPayload(StrictModel):
    timeline_entry: TimelineEntry
    world: World
    characters: list[Character]
    # 快进会推进当前 ACTIVE 场景的 ticking_clocks，前端据此同步舞台倒计时。
    scenes: list[Scene] = Field(default_factory=list)
    usage: UsageSummary | None = None


class WriterPayload(StrictModel):
    chapter_id: ChapterId
    title: NonEmptyStr
    markdown: NonEmptyStr
    path: str
    usage: UsageSummary | None = None


__all__ = [
    "AftermathOutput",
    "CharacterPatch",
    "CreateSceneRequest",
    "InjectRequest",
    "NextTurnPayload",
    "NextTurnRequest",
    "SettlePayload",
    "SettleRequest",
    "TimeskipPayload",
    "TimeskipRequest",
    "WorldOverview",
    "WorldPatch",
    "WriterPayload",
    "WriterRenderRequest",
]
