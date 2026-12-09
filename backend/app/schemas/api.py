"""REST / SSE 请求与响应模型。"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, model_validator

from app.schemas.agenda import Agenda
from app.schemas.agent_io import (
    AftermathOutput,
    EvolutionProposal,
    ProgressionProposal,
)
from app.schemas.chapter import ChapterMeta
from app.schemas.character import (
    Bottleneck,
    Character,
    CharacterStatus,
    CharacterTier,
    CharacterVisual,
    CharacterVisualPatch,
    CognitiveCard,
    EvolvingProfile,
    ImmutableCore,
    Progression,
    Relationship,
)
from app.schemas.common import (
    CHARACTER_ID_RE,
    ArcId,
    ChapterId,
    CharacterId,
    ClockId,
    FactId,
    LocationId,
    NonEmptyStr,
    PovId,
    SceneId,
    StrictModel,
    ThreadId,
    TrimmedStr,
)
from app.schemas.entities import Faction, Item, Location, PowerSystem
from app.schemas.events import MAX_CORE_COMMITMENTS, MemoryRef
from app.schemas.knowledge import (
    Acquaintance,
    Fact,
    FactRevealProposal,
    ParticipantOption,
    Persona,
)
from app.schemas.lore import Lorebook
from app.schemas.narrative import Commitment, Thread, ThreadSuggestion, Volume
from app.schemas.preset import ScenePreset
from app.schemas.proposals import Proposal
from app.schemas.rules import RuleProposal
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
    scene_presets: list[ScenePreset] = Field(default_factory=list)
    power_system: PowerSystem | None = None
    locations: list[Location] = Field(default_factory=list)
    factions: list[Faction] = Field(default_factory=list)
    items: list[Item] = Field(default_factory=list)
    facts: list[Fact] = Field(default_factory=list)
    proposals: list[Proposal] = Field(default_factory=list)
    volumes: list[Volume] = Field(default_factory=list)
    commitments: list[Commitment] = Field(default_factory=list)
    threads: list[Thread] = Field(default_factory=list)
    migration_notes: list[str] = Field(default_factory=list)


class ResetWorldRequest(StrictModel):
    """从零新建 / 重置世界；需显式 confirm=true，先备份再替换故事树。"""

    world: World
    confirm: bool = False
    clear_characters: bool = True
    clear_lorebook: bool = True
    clear_presets: bool = True


class CreateCharacterRequest(StrictModel):
    """新建角色请求；省略 id 时由服务端生成唯一 char_* ID。"""

    id: CharacterId | None = None
    tier_level: CharacterTier = "major"
    location: NonEmptyStr
    location_id: LocationId | None = None
    status: CharacterStatus = Field(
        default_factory=lambda: CharacterStatus(hp="健康", alive=True, debuffs=[])
    )
    inventory: list[NonEmptyStr] = Field(default_factory=list)
    immutable_core: ImmutableCore
    evolving_profile: EvolvingProfile
    progression: Progression = Field(
        default_factory=lambda: Progression(
            tier="初入局",
            exp_progress=0,
            bottleneck=Bottleneck(locked=False, requirement="经历重大抉择或顿悟"),
        )
    )
    cognitive_card: CognitiveCard
    relationships: dict[str, Relationship] = Field(default_factory=dict)
    private_memory: list[NonEmptyStr] = Field(default_factory=list)
    revealed_phrases: list[NonEmptyStr] = Field(default_factory=list)
    visual: CharacterVisualPatch | None = None
    personas: list[Persona] = Field(default_factory=list)
    acquaintances: dict[CharacterId, Acquaintance] = Field(default_factory=dict)
    memories: list[MemoryRef] = Field(default_factory=list)
    core_commitments: list[NonEmptyStr] = Field(
        default_factory=list,
        max_length=MAX_CORE_COMMITMENTS,
    )
    agenda: Agenda | None = None

    @model_validator(mode="after")
    def _validate_relationship_keys(self) -> CreateCharacterRequest:
        for other_id in self.relationships:
            if not CHARACTER_ID_RE.fullmatch(other_id):
                raise ValueError(f"relationships 包含非法角色 ID：{other_id!r}")
            if self.id is not None and other_id == self.id:
                raise ValueError("relationships 不允许包含角色自身")
        for other_id in self.acquaintances:
            if self.id is not None and other_id == self.id:
                raise ValueError("acquaintances 不允许包含角色自身")
        return self

    def to_character(self, character_id: str) -> Character:
        visual: CharacterVisual | None = None
        if self.visual is not None and (
            self.visual.accent_color is not None
            or self.visual.seal_text is not None
        ):
            visual = CharacterVisual(
                accent_color=self.visual.accent_color,
                seal_text=self.visual.seal_text,
            )
        return Character(
            id=character_id,
            tier_level=self.tier_level,
            location=self.location,
            location_id=self.location_id,
            status=self.status,
            inventory=self.inventory,
            immutable_core=self.immutable_core,
            evolving_profile=self.evolving_profile,
            progression=self.progression,
            cognitive_card=self.cognitive_card,
            relationships=self.relationships,
            private_memory=self.private_memory,
            revealed_phrases=self.revealed_phrases,
            visual=visual,
            personas=self.personas,
            acquaintances=self.acquaintances,
            memories=self.memories,
            core_commitments=self.core_commitments,
            agenda=self.agenda,
        )


class DeleteCharacterResponse(StrictModel):
    deleted: bool = True
    character_id: CharacterId
    updated_characters: list[Character] = Field(default_factory=list)


class WorldPatch(StrictModel):
    """天道手动微调世界；仅覆盖显式提供的字段。"""

    meta: WorldMeta | None = None
    world_rules: NonEmptyStr | None = None
    character_rules_summary: TrimmedStr | None = None
    clear_character_rules_summary: bool = False
    clock: WorldClock | None = None
    macro_state: MacroState | None = None

    def apply(self, world: World) -> World:
        updates = self.model_dump(exclude_unset=True, exclude_none=True)
        clear_summary = bool(updates.pop("clear_character_rules_summary", False))
        if not updates and not clear_summary:
            return world.model_copy(deep=True)
        merged = (
            _deep_merge(world.model_dump(mode="python"), updates)
            if updates
            else world.model_dump(mode="python")
        )
        if clear_summary or (
            "character_rules_summary" in self.model_fields_set
            and (
                self.character_rules_summary is None
                or self.character_rules_summary.strip() == ""
            )
        ):
            merged["character_rules_summary"] = None
        return World.model_validate(merged)


class CharacterPatch(StrictModel):
    """天道手动微调角色 / 审批蜕变；仅覆盖显式提供的字段。"""

    tier_level: CharacterTier | None = None
    location: NonEmptyStr | None = None
    location_id: LocationId | None = None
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
    visual: CharacterVisualPatch | None = None
    personas: list[Persona] | None = None
    acquaintances: dict[CharacterId, Acquaintance] | None = None
    acquaintance_removals: list[CharacterId] = Field(default_factory=list)
    core_commitments: list[NonEmptyStr] | None = Field(
        default=None,
        max_length=MAX_CORE_COMMITMENTS,
    )
    agenda: Agenda | None = None
    clear_agenda: bool = False

    def apply(self, character: Character) -> Character:
        updates = self.model_dump(exclude_unset=True, exclude_none=True)
        updates.pop("visual", None)
        clear_agenda = bool(updates.pop("clear_agenda", False))
        removals = updates.pop("relationship_removals", [])
        acq_removals = updates.pop("acquaintance_removals", [])
        base = character.model_dump(mode="python")
        # agenda 整块替换（避免 current_plan 被深合并残留或类型错乱）。
        agenda_explicit = "agenda" in self.model_fields_set
        updates.pop("agenda", None)
        merged = _deep_merge(base, updates) if updates else base
        if clear_agenda or (agenda_explicit and self.agenda is None):
            merged["agenda"] = None
        elif agenda_explicit and self.agenda is not None:
            merged["agenda"] = self.agenda.model_dump(mode="python")
        if "location_id" in self.model_fields_set and self.location_id is None:
            merged["location_id"] = None
        if "progression" in self.model_fields_set and self.progression is not None:
            prog_dict = merged.get("progression")
            if isinstance(prog_dict, dict):
                if (
                    "realm_id" in self.progression.model_fields_set
                    and self.progression.realm_id is None
                ):
                    prog_dict["realm_id"] = None
                if (
                    "stage_index" in self.progression.model_fields_set
                    and self.progression.stage_index is None
                ):
                    prog_dict["stage_index"] = None
        if "visual" in self.model_fields_set:
            existing_avatar = (
                character.visual.avatar_file if character.visual else None
            )
            if self.visual is None:
                merged["visual"] = (
                    {
                        "accent_color": None,
                        "seal_text": None,
                        "avatar_file": existing_avatar,
                    }
                    if existing_avatar
                    else None
                )
            else:
                accent_color = (
                    character.visual.accent_color if character.visual else None
                )
                seal_text = (
                    character.visual.seal_text if character.visual else None
                )
                if "accent_color" in self.visual.model_fields_set:
                    accent_color = self.visual.accent_color
                if "seal_text" in self.visual.model_fields_set:
                    seal_text = self.visual.seal_text
                if (
                    accent_color is None
                    and seal_text is None
                    and existing_avatar is None
                ):
                    merged["visual"] = None
                else:
                    merged["visual"] = {
                        "accent_color": accent_color,
                        "seal_text": seal_text,
                        "avatar_file": existing_avatar,
                    }
        if removals:
            relationships = merged.get("relationships")
            if isinstance(relationships, dict):
                for character_id in removals:
                    relationships.pop(character_id, None)
        if acq_removals:
            acqs = merged.get("acquaintances")
            if isinstance(acqs, dict):
                for character_id in acq_removals:
                    acqs.pop(character_id, None)
        if (
            self.immutable_core is not None
            and "personas" not in self.model_fields_set
        ):
            persona_list = merged.get("personas")
            if isinstance(persona_list, list):
                for item in persona_list:
                    if isinstance(item, dict) and item.get("is_true_identity"):
                        item["display_name"] = self.immutable_core.name
        return Character.model_validate(merged)


class CreateSceneRequest(StrictModel):
    scene_id: SceneId | None = None
    mode: SceneMode = "DUNGEON"
    arc_id: ArcId | None = None
    location: NonEmptyStr
    location_id: LocationId | None = None
    participants: list[CharacterId] = Field(min_length=1)
    participant_options: dict[CharacterId, ParticipantOption] = Field(
        default_factory=dict
    )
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

    def to_scene(
        self,
        scene_id: str,
        *,
        start_day: int | None = None,
    ) -> Scene:
        return Scene(
            scene_id=scene_id,
            mode=self.mode,
            arc_id=self.arc_id,
            start_day=start_day,
            location=self.location,
            location_id=self.location_id,
            participants=self.participants,
            participant_options=self.participant_options,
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
    use_fate_dice: bool = False
    fate_dice_seed: int | None = None


class RegenerateTurnRequest(StrictModel):
    forced_actor_id: CharacterId | None = None
    director_note: TrimmedStr | None = Field(default=None, max_length=300)
    use_fate_dice: bool | None = None
    fate_dice_seed: int | None = None


class ScenePatch(StrictModel):
    """ACTIVE 场景动态改局补丁（ADR-V16-02）。"""

    arc_id: ArcId | None = None
    clear_arc_id: bool = False
    location: NonEmptyStr | None = None
    location_id: LocationId | None = None
    override_rules: TrimmedStr | None = None
    clear_override_rules: bool = False
    hidden_truth: NonEmptyStr | None = None
    clear_hidden_truth: bool = False
    secret_keywords: list[NonEmptyStr] | None = None
    local_state: dict[str, Any] | None = None
    ticking_clocks: list[TickingClock] | None = None
    hidden_opportunities: list[HiddenOpportunity] | None = None
    participant_options: dict[CharacterId, ParticipantOption] | None = None
    add_participants: list[CharacterId] = Field(default_factory=list)
    remove_participants: list[CharacterId] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_patch_shape(self) -> ScenePatch:
        if len(self.add_participants) != len(set(self.add_participants)):
            raise ValueError("add_participants 中存在重复角色")
        if len(self.remove_participants) != len(set(self.remove_participants)):
            raise ValueError("remove_participants 中存在重复角色")
        overlap = set(self.add_participants) & set(self.remove_participants)
        if overlap:
            raise ValueError(
                f"add_participants 与 remove_participants 存在重叠：{sorted(overlap)}"
            )
        if self.ticking_clocks is not None:
            clock_ids = [clock.id for clock in self.ticking_clocks]
            if len(clock_ids) != len(set(clock_ids)):
                raise ValueError("ticking_clocks 中存在重复的 id")
        if self.hidden_opportunities is not None:
            opp_ids = [item.id for item in self.hidden_opportunities]
            if len(opp_ids) != len(set(opp_ids)):
                raise ValueError("hidden_opportunities 中存在重复的 id")
        return self


class ExpiredClockNotice(StrictModel):
    """本轮推演或宏观快进中刚归零的倒计时危机提示。"""

    clock_id: ClockId
    name: NonEmptyStr
    expiry_hook: TrimmedStr | None = None


class UndoTurnPayload(StrictModel):
    undone_event: SceneEvent
    undone_extra_events: list[SceneEvent] = Field(default_factory=list)
    scene: Scene
    world: World
    characters: list[Character]


class InjectRequest(StrictModel):
    event_text: NonEmptyStr
    visible_to: list[CharacterId] | None = None
    # 作者显式声明本事件合法公开的秘密短语；未声明的秘密会被 422 拒绝。
    reveal_phrases: list[NonEmptyStr] = Field(default_factory=list)
    reveal_fact_ids: list[FactId] = Field(default_factory=list)
    use_fate_dice: bool = False
    fate_dice_seed: int | None = None


class SettleRequest(StrictModel):
    trigger_evolution_ids: list[CharacterId] = Field(default_factory=list)


class TimeskipRequest(StrictModel):
    days: int = Field(default=30, ge=1, le=365)
    mode: Literal["legacy", "sim"] = "legacy"
    include_character_ids: list[CharacterId] = Field(default_factory=list)
    exclude_character_ids: list[CharacterId] = Field(default_factory=list)
    max_calls: int | None = Field(default=None, ge=1, le=200)


class WriterRenderRequest(StrictModel):
    scene_ids: list[SceneId] = Field(default_factory=list)
    arc_id: ArcId | None = None
    payoff_thread_ids: list[ThreadId] = Field(default_factory=list)
    use_arc_summary: bool = True
    pov_char_id: PovId
    word_count: int = Field(default=1500, ge=200, le=20000)
    style_instruction: TrimmedStr | None = Field(default=None, max_length=500)
    previous_chapter_id: ChapterId | None = None

    @model_validator(mode="after")
    def _validate_target_scope(self) -> WriterRenderRequest:
        if not self.scene_ids and self.arc_id is None:
            raise ValueError("scene_ids 与 arc_id 至少需要提供一项")
        if len(self.payoff_thread_ids) != len(set(self.payoff_thread_ids)):
            raise ValueError("payoff_thread_ids 中存在重复伏笔 ID")
        return self


class NextTurnPayload(StrictModel):
    event: SceneEvent
    scene: Scene
    characters: list[Character]
    triggered_clocks: list[ExpiredClockNotice] = Field(default_factory=list)
    rule_warnings: list[str] = Field(default_factory=list)
    rule_proposals: list[RuleProposal] = Field(default_factory=list)
    usage: UsageSummary | None = None


class ResolveRuleProposalRequest(StrictModel):
    decision: Literal["approve", "reject"]


class ResolveRuleProposalResponse(StrictModel):
    proposal: RuleProposal
    scene: Scene
    characters: list[Character] = Field(default_factory=list)
    items: list[Item] = Field(default_factory=list)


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
    fact_reveal_proposals: list[FactRevealProposal] = Field(
        default_factory=list
    )
    thread_suggestions: list[ThreadSuggestion] = Field(default_factory=list)
    usage: UsageSummary | None = None


class TimeskipPayload(StrictModel):
    timeline_entry: TimelineEntry
    world: World
    characters: list[Character]
    # 快进会推进当前 ACTIVE 场景的 ticking_clocks，前端据此同步舞台倒计时。
    scenes: list[Scene] = Field(default_factory=list)
    triggered_clocks: list[ExpiredClockNotice] = Field(default_factory=list)
    usage: UsageSummary | None = None


class WriterPayload(StrictModel):
    chapter_id: ChapterId
    title: NonEmptyStr
    markdown: NonEmptyStr
    path: str
    chapter: ChapterMeta | None = None
    usage: UsageSummary | None = None


class AssistWorldRequest(StrictModel):
    premise: NonEmptyStr = Field(max_length=1000)
    genre: TrimmedStr | None = Field(default=None, max_length=80)
    tone_hint: TrimmedStr | None = Field(default=None, max_length=160)
    faction_count: int = Field(default=3, ge=1, le=6)


class AssistWorldResponse(StrictModel):
    world: World
    usage: UsageSummary | None = None


class AssistCharacterRequest(StrictModel):
    concept: NonEmptyStr = Field(max_length=1000)
    role_hint: TrimmedStr | None = Field(default=None, max_length=120)
    include_relationships: bool = True


class AssistCharacterResponse(StrictModel):
    character: CreateCharacterRequest
    usage: UsageSummary | None = None


class AssistSceneRequest(StrictModel):
    concept: NonEmptyStr = Field(max_length=1000)
    mode: SceneMode = "DUNGEON"
    participant_ids: list[CharacterId] = Field(min_length=1, max_length=8)

    @model_validator(mode="after")
    def _validate_participants(self) -> AssistSceneRequest:
        if len(self.participant_ids) != len(set(self.participant_ids)):
            raise ValueError("participant_ids 中存在重复角色")
        if self.mode == "DUNGEON" and len(self.participant_ids) < 2:
            raise ValueError("副本模式企划至少需要 2 名参与者")
        return self


class AssistSceneResponse(StrictModel):
    scene: CreateSceneRequest
    usage: UsageSummary | None = None


__all__ = [
    "AftermathOutput",
    "AssistCharacterRequest",
    "AssistCharacterResponse",
    "AssistSceneRequest",
    "AssistSceneResponse",
    "AssistWorldRequest",
    "AssistWorldResponse",
    "CharacterPatch",
    "CreateCharacterRequest",
    "CreateSceneRequest",
    "DeleteCharacterResponse",
    "ExpiredClockNotice",
    "InjectRequest",
    "NextTurnPayload",
    "NextTurnRequest",
    "RegenerateTurnRequest",
    "ResetWorldRequest",
    "ScenePatch",
    "SettlePayload",
    "SettleRequest",
    "TimeskipPayload",
    "TimeskipRequest",
    "UndoTurnPayload",
    "WorldOverview",
    "WorldPatch",
    "WriterPayload",
    "WriterRenderRequest",
]
