"""微观舞台场景与事件日志 Schema。"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, model_validator

from app.schemas.agent_io import AftermathOutput, RefereeStateDiff
from app.schemas.character import Character
from app.schemas.common import (
    ArcId,
    CharacterId,
    LocationId,
    NonEmptyStr,
    OpportunityId,
    RumorId,
    SceneId,
    StrictModel,
    TrimmedStr,
)
from app.schemas.knowledge import Fact, ParticipantOption
from app.schemas.rules import FateDiceRoll, RuleProposal
from app.schemas.world import TickingClock

SceneMode = Literal["NORMAL", "DUNGEON"]
SceneStatus = Literal["ACTIVE", "SUSPENDED", "SETTLED"]
SceneEventType = Literal["CHARACTER_TURN", "DIVINE_INJECT"]
MAX_TURN_SNAPSHOTS = 5


class TurnSnapshot(StrictModel):
    """单轮执行前的精确恢复点；仅 ACTIVE 场景保留最近 5 轮，settle 时清空。"""

    turn: int = Field(ge=1)
    event_type: SceneEventType
    previous_characters: list[Character] = Field(default_factory=list)
    previous_local_state: dict[str, Any] = Field(default_factory=dict)
    previous_ticking_clocks: list[TickingClock] = Field(default_factory=list)
    added_rumor_ids: list[RumorId] = Field(default_factory=list)
    previous_facts: list[Fact] = Field(default_factory=list)
    previous_proposal_count: int = Field(default=0, ge=0)
    # 若该轮触发了同轮自动追加的倒计时危机事件，撤回/重骰时一并回滚。
    extra_event_count: int = Field(default=0, ge=0)


class HiddenOpportunity(StrictModel):
    id: OpportunityId
    name: NonEmptyStr
    trigger_condition: NonEmptyStr
    reward: NonEmptyStr


class SceneEvent(StrictModel):
    """一条已落盘的场景事件。

    - CHARACTER_TURN：角色行动 + 裁判结果，`private_thought` 仅本人可见。
    - DIVINE_INJECT：天道最高客观事实，正文写入 `referee_result`。

    `visible_to` 语义：
    - `None`：字段省略，默认对全场在场角色广播；
    - `[]`：显式声明“无人可见”，绝不 fail-open；
    - `[char_id, ...]`：仅列出的角色可见。
    """

    turn: int = Field(ge=1)
    type: SceneEventType
    actor_id: CharacterId | None = None
    actor_name: TrimmedStr | None = None
    private_thought: NonEmptyStr | None = None
    action_intent: NonEmptyStr | None = None
    speech: TrimmedStr | None = None
    referee_result: NonEmptyStr | None = None
    visible_to: list[CharacterId] | None = None
    state_diff: RefereeStateDiff = Field(default_factory=RefereeStateDiff)
    triggered_opportunity_id: OpportunityId | None = None
    revealed_phrases: list[NonEmptyStr] = Field(default_factory=list)
    fate_dice: FateDiceRoll | None = None
    rule_warnings: list[NonEmptyStr] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_event_shape(self) -> SceneEvent:
        if self.revealed_phrases:
            if self.type != "DIVINE_INJECT":
                raise ValueError("只有 DIVINE_INJECT 可以声明 revealed_phrases")
            if len(self.revealed_phrases) != len(set(self.revealed_phrases)):
                raise ValueError("revealed_phrases 中存在重复短语")
            missing = [
                phrase
                for phrase in self.revealed_phrases
                if phrase not in (self.referee_result or "")
            ]
            if missing:
                raise ValueError(
                    f"revealed_phrases 必须出现在事件正文中：{missing}"
                )
        if self.type == "CHARACTER_TURN":
            if self.actor_id is None:
                raise ValueError("CHARACTER_TURN 必须提供 actor_id")
            if self.private_thought is None:
                raise ValueError("CHARACTER_TURN 必须提供 private_thought")
            if self.action_intent is None:
                raise ValueError("CHARACTER_TURN 必须提供 action_intent")
            if self.speech is None:
                raise ValueError("CHARACTER_TURN 必须提供 speech（允许空字符串）")
        else:
            if self.actor_id is not None:
                raise ValueError("DIVINE_INJECT 不能携带 actor_id")
            if self.triggered_opportunity_id is not None:
                raise ValueError("只有 CHARACTER_TURN 可以触发隐藏机缘")
            if any(
                value is not None
                for value in (
                    self.private_thought,
                    self.action_intent,
                    self.speech,
                )
            ):
                raise ValueError("DIVINE_INJECT 只能使用 referee_result 承载事件正文")
        if self.referee_result is None:
            raise ValueError("场景事件必须包含非空的 referee_result")
        return self


class Scene(StrictModel):
    scene_id: SceneId
    mode: SceneMode
    status: SceneStatus = "ACTIVE"
    arc_id: ArcId | None = None
    start_day: int | None = Field(default=None, ge=1)
    end_day: int | None = Field(default=None, ge=1)
    location: NonEmptyStr
    location_id: LocationId | None = None
    participants: list[CharacterId] = Field(min_length=1)
    # V1.7 M18：单场参与者的出场面具与隐匿存在配置。
    participant_options: dict[CharacterId, ParticipantOption] = Field(
        default_factory=dict
    )
    # V1.6 新增：中途退场角色名单（participants 子集），保持历史校验与结算复盘兼容。
    exited_participants: list[CharacterId] = Field(default_factory=list)
    initial_conflict: NonEmptyStr
    override_rules: TrimmedStr | None = None
    # 本场 / 副本专属隐藏真相，仅裁判与天道可见，绝不进入角色上下文。
    hidden_truth: NonEmptyStr | None = None
    # 从 hidden_truth 中提炼的短关键词；只用于输出侧隔离安检，不注入任何 Prompt。
    # 完整子句检查无法拦住模型复述的短片段，因此由作者显式维护这些禁词。
    secret_keywords: list[NonEmptyStr] = Field(default_factory=list)
    # 本场局部环境与场上无主物件（如环境描述、可拾取道具、机关状态）。
    local_state: dict[str, Any] = Field(default_factory=dict)
    # 副本倒计时：只在当前场景内生效，喊卡结算后随场景封存。
    ticking_clocks: list[TickingClock] = Field(default_factory=list)
    hidden_opportunities: list[HiddenOpportunity] = Field(default_factory=list)
    events: list[SceneEvent] = Field(default_factory=list)
    pending_rule_proposals: list[RuleProposal] = Field(default_factory=list)
    # V1.6 新增：最近最多 5 轮轮前快照，供撤回 / 重骰使用；结算时清空。
    turn_snapshots: list[TurnSnapshot] = Field(default_factory=list)
    aftermath: AftermathOutput | None = None

    @model_validator(mode="after")
    def _validate_scene_consistency(self) -> Scene:
        if len(self.participants) != len(set(self.participants)):
            raise ValueError("participants 中存在重复角色")
        if len(self.exited_participants) != len(set(self.exited_participants)):
            raise ValueError("exited_participants 中存在重复角色")
        unknown_exited = set(self.exited_participants) - set(self.participants)
        if unknown_exited:
            raise ValueError(
                f"exited_participants 包含非本场参与者：{sorted(unknown_exited)}"
            )

        clock_ids = [clock.id for clock in self.ticking_clocks]
        if len(clock_ids) != len(set(clock_ids)):
            raise ValueError("ticking_clocks 中存在重复的 id")

        opportunity_ids = [item.id for item in self.hidden_opportunities]
        if len(opportunity_ids) != len(set(opportunity_ids)):
            raise ValueError("hidden_opportunities 中存在重复 id")

        turns = [event.turn for event in self.events]
        if turns != sorted(turns) or len(turns) != len(set(turns)):
            raise ValueError("events.turn 必须唯一且严格递增")

        triggered_ids = [
            event.triggered_opportunity_id
            for event in self.events
            if event.triggered_opportunity_id is not None
        ]
        if len(triggered_ids) != len(set(triggered_ids)):
            raise ValueError("同一隐藏机缘不得在场景中重复触发")

        participant_set = set(self.participants)
        for char_id, option in self.participant_options.items():
            if char_id not in participant_set:
                raise ValueError(
                    f"participant_options 包含非本场参与者：{char_id}"
                )
            unknown_aware = set(option.aware_character_ids) - participant_set
            if unknown_aware:
                raise ValueError(
                    f"participant_options[{char_id}].aware_character_ids "
                    f"包含非本场参与者：{sorted(unknown_aware)}"
                )
        opportunity_id_set = set(opportunity_ids)
        for event in self.events:
            if event.actor_id is not None and event.actor_id not in participant_set:
                raise ValueError(f"事件行动者 {event.actor_id} 不在 participants 中")

            triggered_id = event.triggered_opportunity_id
            if triggered_id is not None and triggered_id not in opportunity_id_set:
                raise ValueError(f"事件触发了本场不存在的隐藏机缘：{triggered_id}")

            if event.visible_to is not None:
                unknown_viewers = set(event.visible_to) - participant_set
                if unknown_viewers:
                    raise ValueError(
                        f"事件可见范围包含非在场角色：{sorted(unknown_viewers)}"
                    )
                if (
                    event.type == "CHARACTER_TURN"
                    and event.actor_id not in event.visible_to
                ):
                    raise ValueError("角色自己的行动必须对其本人可见")

        if self.end_day is not None:
            if self.status != "SETTLED":
                raise ValueError("只有已结算场景才能记录 end_day")
            if self.start_day is not None and self.end_day < self.start_day:
                raise ValueError("end_day 不能早于 start_day")

        if self.aftermath is not None:
            if self.status != "SETTLED":
                raise ValueError("只有已结算场景才能携带 aftermath")
            unknown_notes = {
                note.character_id for note in self.aftermath.character_notes
            } - participant_set
            if unknown_notes:
                raise ValueError(
                    f"余波单包含非在场角色：{sorted(unknown_notes)}"
                )
        return self

    def is_open(self) -> bool:
        """未结算场景（进行中或已挂起）均视为开放舞台。"""
        return self.status in {"ACTIVE", "SUSPENDED"}

    def active_participants(self) -> list[str]:
        """返回当前仍在舞台上的角色 ID 列表（排除已退场角色）。"""
        exited = set(self.exited_participants)
        return [cid for cid in self.participants if cid not in exited]

    def is_hidden_presence(self, character_id: str) -> bool:
        opt = self.participant_options.get(character_id)
        return bool(opt is not None and opt.hidden_presence)

    def hidden_aware_ids(self, character_id: str) -> set[str]:
        opt = self.participant_options.get(character_id)
        if opt is None:
            return set()
        return set(opt.aware_character_ids)

    def visible_active_participants_for(
        self,
        observer_id: str | None,
    ) -> list[str]:
        """返回对指定观察者可见的在场角色（隐匿者只对本人与知情者可见）。"""
        visible: list[str] = []
        for cid in self.active_participants():
            if not self.is_hidden_presence(cid):
                visible.append(cid)
                continue
            if observer_id is not None and (
                cid == observer_id or observer_id in self.hidden_aware_ids(cid)
            ):
                visible.append(cid)
        return visible

    def public_active_participants(self) -> list[str]:
        """返回对非隐匿/公开选角可见的在场角色。"""
        return [
            cid
            for cid in self.active_participants()
            if not self.is_hidden_presence(cid)
        ]

    def opportunity(self, opportunity_id: str) -> HiddenOpportunity | None:
        for item in self.hidden_opportunities:
            if item.id == opportunity_id:
                return item
        return None
