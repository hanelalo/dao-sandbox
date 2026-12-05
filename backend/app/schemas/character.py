"""角色档案 Schema：不可变内核与可演化表层严格分离。"""

from __future__ import annotations

from pydantic import ConfigDict, Field, model_validator

from app.schemas.common import (
    CHARACTER_ID_RE,
    CharacterId,
    NonEmptyStr,
    StrictModel,
)


class CharacterStatus(StrictModel):
    hp: NonEmptyStr
    alive: bool
    debuffs: list[NonEmptyStr] = Field(default_factory=list)


class ImmutableCore(StrictModel):
    """角色出生即固定、任何结算/Agent 路径都不得改写的内核。

    字段级冻结阻止 `char.immutable_core.name = ...` 这类意外改写；
    天道在 X 光面板中的手动整块编辑由 StateManager 的显式白名单参数放行。
    """

    model_config = ConfigDict(
        extra="forbid",
        validate_assignment=True,
        frozen=True,
    )

    name: NonEmptyStr
    origin: NonEmptyStr
    core_obsession: NonEmptyStr


class EvolvingProfile(StrictModel):
    """可演化表层：只允许经用户审批的蜕变建议单覆写。"""

    identity: NonEmptyStr
    temperament: NonEmptyStr
    abilities: list[NonEmptyStr] = Field(default_factory=list)
    traits: list[NonEmptyStr] = Field(default_factory=list)


class Bottleneck(StrictModel):
    locked: bool
    requirement: NonEmptyStr


class Progression(StrictModel):
    tier: NonEmptyStr
    exp_progress: int = Field(ge=0, le=100)
    bottleneck: Bottleneck


class CognitiveCard(StrictModel):
    subjective_worldview: NonEmptyStr
    current_goal: NonEmptyStr


class Relationship(StrictModel):
    trust: int = Field(ge=-100, le=100)
    impression: NonEmptyStr


class Character(StrictModel):
    id: CharacterId
    location: NonEmptyStr
    status: CharacterStatus
    # 随身物品与保命底牌：场内容易消耗 / 拾取 / 易主，属于动态状态。
    inventory: list[NonEmptyStr] = Field(default_factory=list)
    immutable_core: ImmutableCore
    evolving_profile: EvolvingProfile
    progression: Progression
    cognitive_card: CognitiveCard
    relationships: dict[str, Relationship] = Field(default_factory=dict)
    private_memory: list[NonEmptyStr] = Field(default_factory=list)
    # 天道通过 inject.reveal_phrases 合法揭示给该角色的秘密短语。
    # 跨场景保留，作为角色侧隔离安检的持久 allowlist。
    revealed_phrases: list[NonEmptyStr] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_relationship_keys(self) -> Character:
        for other_id in self.relationships:
            if not CHARACTER_ID_RE.fullmatch(other_id):
                raise ValueError(f"relationships 包含非法角色 ID：{other_id!r}")
            if other_id == self.id:
                raise ValueError("relationships 不允许包含角色自身")
        return self
