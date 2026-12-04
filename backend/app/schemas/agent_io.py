"""LLM Agent 的强制结构化输入/输出 Schema。"""

from __future__ import annotations

from pydantic import Field, model_validator

from app.schemas.character import EvolvingProfile, Progression
from app.schemas.common import (
    CHARACTER_ID_RE,
    CharacterId,
    NonEmptyStr,
    OpportunityId,
    StrictModel,
    TrimmedStr,
)


def _validate_character_id_keys(keys: object, field_name: str) -> None:
    if not isinstance(keys, dict):
        return
    for key in keys:
        if not isinstance(key, str) or not CHARACTER_ID_RE.fullmatch(key):
            raise ValueError(f"{field_name} 包含非法角色 ID：{key!r}")


class CharacterActionOutput(StrictModel):
    """char_act：角色本轮内心、意图与台词。"""

    thought: NonEmptyStr
    action_intent: NonEmptyStr
    speech: TrimmedStr = ""


class CharacterStatusChange(StrictModel):
    hp: NonEmptyStr | None = None
    alive: bool | None = None
    debuffs: list[NonEmptyStr] | None = None


class RefereeStateDiff(StrictModel):
    """裁判允许提交的客观状态变更；不存在字段一律拒绝。"""

    key_items: dict[str, NonEmptyStr] = Field(default_factory=dict)
    character_status: dict[str, CharacterStatusChange] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_status_keys(self) -> RefereeStateDiff:
        _validate_character_id_keys(self.character_status, "character_status")
        return self


class RefereeOutput(StrictModel):
    """referee_resolve：中立裁判的客观结果与合法状态 Diff。"""

    referee_result: NonEmptyStr
    state_diff: RefereeStateDiff = Field(default_factory=RefereeStateDiff)
    triggered_opportunity_id: OpportunityId | None = None


class RelationshipUpdate(StrictModel):
    trust_delta: int = Field(ge=-100, le=100)
    impression: NonEmptyStr


class ReflectionOutput(StrictModel):
    """reflect：普通结算复盘结果（绝不包含 evolving_profile）。"""

    memory_summary: NonEmptyStr
    updated_worldview: NonEmptyStr
    updated_goal: NonEmptyStr
    relationship_updates: dict[str, RelationshipUpdate] = Field(default_factory=dict)
    bottleneck_unlocked: bool = False

    @model_validator(mode="after")
    def _validate_relationship_keys(self) -> ReflectionOutput:
        _validate_character_id_keys(self.relationship_updates, "relationship_updates")
        return self


class EvolutionProposal(StrictModel):
    """evolve_profile：待用户审批的蜕变建议单。"""

    identity: NonEmptyStr
    temperament: NonEmptyStr
    abilities: list[NonEmptyStr] = Field(default_factory=list)
    traits: list[NonEmptyStr] = Field(default_factory=list)
    reason: NonEmptyStr

    def to_evolving_profile(self) -> EvolvingProfile:
        return EvolvingProfile(
            identity=self.identity,
            temperament=self.temperament,
            abilities=self.abilities,
            traits=self.traits,
        )


class ProgressionProposal(StrictModel):
    """待作者审批的破境建议；settle 不直接修改 progression。"""

    character_id: CharacterId
    current: Progression
    proposed: Progression
    reason: NonEmptyStr


class PickActorParticipant(StrictModel):
    """选角 Prompt 的最小角色投影：只允许 id 与姓名进入 FAST_MODEL。"""

    id: CharacterId
    name: NonEmptyStr


class PickActorOutput(StrictModel):
    """pick_next_actor：自动选角结果（FAST_MODEL）。"""

    actor_id: CharacterId


class DailyBriefOutput(StrictModel):
    """timeskip：单个角色在宏观日常中的简报（FAST_MODEL）。"""

    brief: NonEmptyStr


class AftermathCharacterNote(StrictModel):
    """战后余波单中针对单个在场角色的不可逆备注。"""

    character_id: CharacterId
    note: NonEmptyStr


class AftermathSummaryOutput(StrictModel):
    """aftermath：作者侧余波综述 + 角色代价备注（可见私密事件）。"""

    summary: NonEmptyStr
    character_notes: list[AftermathCharacterNote] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique_character_notes(self) -> AftermathSummaryOutput:
        ids = [note.character_id for note in self.character_notes]
        if len(ids) != len(set(ids)):
            raise ValueError("character_notes 中存在重复角色")
        return self


class PublicRumorsOutput(StrictModel):
    """aftermath：仅基于公开历史的传闻生成结果。"""

    public_rumors: list[NonEmptyStr] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique_rumors(self) -> PublicRumorsOutput:
        if len(self.public_rumors) != len(set(self.public_rumors)):
            raise ValueError("public_rumors 中存在重复传闻")
        return self


class AftermathOutput(StrictModel):
    """settle：战后余波单（世界公开传闻 + 角色代价备注）。"""

    summary: NonEmptyStr
    public_rumors: list[NonEmptyStr] = Field(default_factory=list)
    character_notes: list[AftermathCharacterNote] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique_rumors_and_notes(self) -> AftermathOutput:
        ids = [note.character_id for note in self.character_notes]
        if len(ids) != len(set(ids)):
            raise ValueError("character_notes 中存在重复角色")
        if len(self.public_rumors) != len(set(self.public_rumors)):
            raise ValueError("public_rumors 中存在重复传闻")
        return self


class WriterOutput(StrictModel):
    """writer_render：离线成文的标题与 Markdown 正文（STRONG_MODEL）。"""

    title: NonEmptyStr
    markdown: NonEmptyStr
