"""角色档案 Schema：不可变内核与可演化表层严格分离。"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import ConfigDict, Field, field_validator, model_validator

from app.core.avatar_utils import AVATAR_FILE_RE
from app.schemas.agenda import Agenda
from app.schemas.common import (
    CHARACTER_ID_RE,
    CharacterId,
    FactionId,
    ItemId,
    LocationId,
    NonEmptyStr,
    RealmId,
    StrictModel,
    TrimmedStr,
)
from app.schemas.events import (
    MAX_CORE_COMMITMENTS,
    MAX_PINNED_MEMORIES,
    MemoryRef,
)
from app.schemas.knowledge import Acquaintance, Persona

CharacterTier = Literal["protagonist", "major", "minor", "extra"]

AccentColor = Literal[
    "gold",
    "jade",
    "cinnabar",
    "indigo",
    "amber",
    "plum",
    "slate",
    "teal",
]


def _normalize_optional_seal(value: Any) -> Any:
    if isinstance(value, str) and value.strip() == "":
        return None
    return value


class CharacterVisual(StrictModel):
    """角色视觉标识：主题色标、汉字印章与可选本地头像文件名。"""

    accent_color: AccentColor | None = None
    seal_text: TrimmedStr | None = Field(default=None, max_length=2)
    avatar_file: str | None = None

    @field_validator("seal_text", mode="before")
    @classmethod
    def _clean_seal_text(cls, value: Any) -> Any:
        return _normalize_optional_seal(value)

    @field_validator("avatar_file", mode="before")
    @classmethod
    def _validate_avatar_file(cls, value: Any) -> Any:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("avatar_file 必须是字符串")
        cleaned = value.strip()
        if not cleaned:
            return None
        if "/" in cleaned or "\\" in cleaned or ".." in cleaned:
            raise ValueError(f"avatar_file 不允许路径分隔符：{cleaned!r}")
        if not AVATAR_FILE_RE.fullmatch(cleaned):
            raise ValueError(f"非法 avatar_file：{cleaned!r}")
        return cleaned


class CharacterVisualPatch(StrictModel):
    """前端创建/编辑角色时可提交的视觉字段（禁止伪造 avatar_file）。"""

    accent_color: AccentColor | None = None
    seal_text: TrimmedStr | None = Field(default=None, max_length=2)

    @field_validator("seal_text", mode="before")
    @classmethod
    def _clean_seal_text(cls, value: Any) -> Any:
        return _normalize_optional_seal(value)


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
    realm_id: RealmId | None = None
    stage_index: int | None = Field(default=None, ge=0)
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
    tier_level: CharacterTier = "major"
    location: NonEmptyStr
    location_id: LocationId | None = None
    # 派生缓存：唯一事实来源分别为 Faction.members 与 Item.holder_character_id。
    faction_ids: list[FactionId] = Field(default_factory=list)
    item_ids: list[ItemId] = Field(default_factory=list)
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
    visual: CharacterVisual | None = None
    # V1.7 M18：身份面具与相识关系（为空时自动补全唯一真身面具）。
    personas: list[Persona] = Field(default_factory=list)
    acquaintances: dict[CharacterId, Acquaintance] = Field(default_factory=dict)
    # V1.7 M19：全局事件库记忆指针与核心承诺。
    memories: list[MemoryRef] = Field(default_factory=list)
    core_commitments: list[NonEmptyStr] = Field(
        default_factory=list,
        max_length=MAX_CORE_COMMITMENTS,
    )
    # V2.0 M21：天道视角角色议程（绝不注入其他角色）。
    agenda: Agenda | None = None

    @model_validator(mode="after")
    def _validate_relationship_keys(self) -> Character:
        for other_id in self.relationships:
            if not CHARACTER_ID_RE.fullmatch(other_id):
                raise ValueError(f"relationships 包含非法角色 ID：{other_id!r}")
            if other_id == self.id:
                raise ValueError("relationships 不允许包含角色自身")
        for other_id in self.acquaintances:
            if not CHARACTER_ID_RE.fullmatch(other_id):
                raise ValueError(f"acquaintances 包含非法角色 ID：{other_id!r}")
            if other_id == self.id:
                raise ValueError("acquaintances 不允许包含角色自身")
        if (
            self.visual is not None
            and self.visual.avatar_file is not None
            and not self.visual.avatar_file.startswith(f"{self.id}.")
        ):
            raise ValueError(
                f"avatar_file {self.visual.avatar_file!r} 与角色 ID {self.id!r} 不匹配"
            )
        if not self.personas:
            default_persona = Persona(
                id=f"psn_{self.id}_true",
                display_name=self.immutable_core.name,
                is_true_identity=True,
            )
            object.__setattr__(self, "personas", [default_persona])
        else:
            persona_ids = [item.id for item in self.personas]
            if len(persona_ids) != len(set(persona_ids)):
                raise ValueError("personas 中存在重复的 id")
            true_count = sum(1 for item in self.personas if item.is_true_identity)
            if true_count != 1:
                raise ValueError(
                    f"角色 {self.id} 必须恰好包含 1 个 is_true_identity=True "
                    f"的面具（当前：{true_count}）"
                )
        mem_ids = [item.event_id for item in self.memories]
        if len(mem_ids) != len(set(mem_ids)):
            raise ValueError(f"角色 {self.id} 的 memories 中存在重复 event_id")
        pinned_count = sum(1 for item in self.memories if item.pinned)
        if pinned_count > MAX_PINNED_MEMORIES:
            raise ValueError(
                f"角色 {self.id} 钉住记忆不得超过 {MAX_PINNED_MEMORIES} 条"
                f"（当前：{pinned_count}）"
            )
        return self

    def true_persona(self) -> Persona:
        for item in self.personas:
            if item.is_true_identity:
                return item
        return self.personas[0]

    def persona_by_id(self, persona_id: str | None) -> Persona | None:
        if persona_id is None:
            return None
        for item in self.personas:
            if item.id == persona_id:
                return item
        return None
