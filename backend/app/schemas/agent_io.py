"""LLM Agent 的强制结构化输入/输出 Schema。"""

from __future__ import annotations

from typing import Any

from pydantic import Field, model_validator

from app.schemas.character import EvolvingProfile, Progression
from app.schemas.common import (
    CHARACTER_ID_RE,
    CharacterId,
    ClockId,
    ItemId,
    LocationId,
    NonEmptyStr,
    OpportunityId,
    RealmId,
    RumorId,
    StrictModel,
    TrimmedStr,
)
from app.schemas.knowledge import FactRevealProposal
from app.schemas.narrative import ThreadSuggestion
from app.schemas.world import RumorProposal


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


class CharacterStateUpdate(StrictModel):
    """裁判对单个在场角色的客观变更：状态 + 随身物品增减。"""

    hp: NonEmptyStr | None = None
    alive: bool | None = None
    debuffs: list[NonEmptyStr] | None = None
    inventory_add: list[NonEmptyStr] = Field(default_factory=list)
    inventory_remove: list[NonEmptyStr] = Field(default_factory=list)

    @model_validator(mode="after")
    def _inventory_changes_do_not_overlap(self) -> CharacterStateUpdate:
        overlap = set(self.inventory_add) & set(self.inventory_remove)
        if overlap:
            raise ValueError(
                f"inventory_add 与 inventory_remove 不得包含同一物品：{sorted(overlap)}"
            )
        return self


class ItemTransferDiff(StrictModel):
    """裁判声明的关键物品易主请求（由规则护栏路由到提案队列）。"""

    item_id: ItemId
    from_character_id: CharacterId | None = None
    to_character_id: CharacterId | None = None
    to_location_id: LocationId | None = None
    reason: TrimmedStr = ""


class LocationMoveDiff(StrictModel):
    """裁判声明的角色地点移动（需目标地点存在且非死者）。"""

    character_id: CharacterId
    to_location_id: LocationId


class RealmChangeDiff(StrictModel):
    """裁判声明的境界或星级变化（跨阶须走提案，同阶受单场上限约束）。"""

    character_id: CharacterId
    new_realm_id: RealmId | None = None
    stage_delta: int = Field(default=0, ge=-10, le=10)
    reason: TrimmedStr = ""


class DeathDiff(StrictModel):
    """裁判声明的角色死亡（须由规则护栏转交作者审批）。"""

    character_id: CharacterId
    reason: TrimmedStr = ""


class RefereeStateDiff(StrictModel):
    """裁判允许提交的客观状态变更；不存在字段一律拒绝。

    作用域严格区分：
    - `scene_local_state` / `ticking_clocks`：只改当前场景，随场景封存；
    - `character_updates`：只改在场角色的状态与随身物品；
    - `new_public_rumors`：仅当发生轰动外界的大事时，才写入天下公告板；
    - V1.7 M20 实体字段：`item_transfers` / `location_moves` / `realm_changes`
      / `deaths`，提交前由 RulesService 执行硬校验与提案路由。
    """

    scene_local_state: dict[str, Any] = Field(default_factory=dict)
    ticking_clocks: dict[ClockId, int] = Field(default_factory=dict)
    character_updates: dict[str, CharacterStateUpdate] = Field(default_factory=dict)
    new_public_rumors: list[NonEmptyStr] = Field(default_factory=list)
    item_transfers: list[ItemTransferDiff] = Field(default_factory=list)
    location_moves: list[LocationMoveDiff] = Field(default_factory=list)
    realm_changes: list[RealmChangeDiff] = Field(default_factory=list)
    deaths: list[DeathDiff] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_state_diff(self) -> RefereeStateDiff:
        _validate_character_id_keys(self.character_updates, "character_updates")
        for clock_id, remaining_hours in self.ticking_clocks.items():
            if remaining_hours < 0:
                raise ValueError(
                    f"ticking_clocks[{clock_id}] 的剩余小时数不能为负"
                )
        if len(self.new_public_rumors) != len(set(self.new_public_rumors)):
            raise ValueError("new_public_rumors 中存在重复传闻")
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
    memory_note: NonEmptyStr | None = None
    importance: int = Field(default=3, ge=1, le=5)
    updated_worldview: NonEmptyStr
    updated_goal: NonEmptyStr
    relationship_updates: dict[str, RelationshipUpdate] = Field(default_factory=dict)
    bottleneck_unlocked: bool = False

    def effective_memory_note(self) -> str:
        return self.memory_note or self.memory_summary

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
    scene_beats: list[NonEmptyStr] = Field(default_factory=list, max_length=5)
    character_notes: list[AftermathCharacterNote] = Field(default_factory=list)
    fact_reveal_proposals: list[FactRevealProposal] = Field(default_factory=list)
    thread_suggestions: list[ThreadSuggestion] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique_character_notes(self) -> AftermathSummaryOutput:
        ids = [note.character_id for note in self.character_notes]
        if len(ids) != len(set(ids)):
            raise ValueError("character_notes 中存在重复角色")
        return self


class PublicRumorsOutput(StrictModel):
    """aftermath：仅基于公开历史的传闻生命周期建议。

    - `obsolete_rumor_ids`：因本场事件完结或被证伪而建议下架的旧传闻；
    - `new_rumors`：本场引发的新传闻草案（含建议保质期 `ttl_days`）。
    """

    obsolete_rumor_ids: list[RumorId] = Field(default_factory=list)
    new_rumors: list[RumorProposal] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique_rumors(self) -> PublicRumorsOutput:
        ids = self.obsolete_rumor_ids
        if len(ids) != len(set(ids)):
            raise ValueError("obsolete_rumor_ids 中存在重复传闻 ID")
        contents = [rumor.content for rumor in self.new_rumors]
        if len(contents) != len(set(contents)):
            raise ValueError("new_rumors 中存在重复传闻")
        return self


class AftermathOutput(StrictModel):
    """settle：战后余波单（传闻下架/新增建议 + 角色代价备注）。"""

    summary: NonEmptyStr
    obsolete_rumor_ids: list[RumorId] = Field(default_factory=list)
    new_rumors: list[RumorProposal] = Field(default_factory=list)
    character_notes: list[AftermathCharacterNote] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique_rumors_and_notes(self) -> AftermathOutput:
        ids = [note.character_id for note in self.character_notes]
        if len(ids) != len(set(ids)):
            raise ValueError("character_notes 中存在重复角色")
        obsolete = self.obsolete_rumor_ids
        if len(obsolete) != len(set(obsolete)):
            raise ValueError("obsolete_rumor_ids 中存在重复传闻 ID")
        contents = [rumor.content for rumor in self.new_rumors]
        if len(contents) != len(set(contents)):
            raise ValueError("new_rumors 中存在重复传闻")
        return self


class WriterOutput(StrictModel):
    """writer_render：离线成文的标题与 Markdown 正文（STRONG_MODEL）。"""

    title: NonEmptyStr
    markdown: NonEmptyStr


class StageSummaryOutput(StrictModel):
    """memory_summarize：快模型压缩角色旧记忆生成的阶段摘要。"""

    summary: NonEmptyStr


class HistoryFoldOutput(StrictModel):
    """fold_history：快模型折叠单场早期轮次为本场前情摘要。"""

    folded_summary: NonEmptyStr


class WorldRulesSummaryOutput(StrictModel):
    """world_rules_summary：快模型提炼世界常识的可知摘要草案。"""

    character_rules_summary: NonEmptyStr
