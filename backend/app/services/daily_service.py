"""宏观日常快进：并发简报、经验累加、瓶颈锁定与时间轴落盘。"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING

from app.core.context_builder import ContextBuilder
from app.core.llm_gateway import LLMGateway
from app.core.state_manager import StateManager, StateWrites
from app.core.usage_tracker import OperationHandle, UsageTracker
from app.schemas.agent_io import DailyBriefOutput
from app.schemas.api import ExpiredClockNotice, TimeskipPayload
from app.schemas.character import Character
from app.schemas.events import MemoryRef, WorldEvent
from app.schemas.scene import Scene, SceneEvent
from app.schemas.timeline import DailyBrief, TimelineEntry
from app.schemas.world import World
from app.services.history_service import HistoryService
from app.services.knowledge_service import KnowledgeService
from app.services.lore_service import LoreService
from app.services.memory_service import MemoryService
from app.services.scene_locks import SceneLocks

if TYPE_CHECKING:
    from app.core.world_repository import WorldRepository

# 每天固定累积 2 点经验；纯代码结算，避免 LLM 自行篡改数值。
EXP_PER_DAY = 2
MAX_TIMESKIP_DAYS = 365


class DailyService:
    def __init__(
        self,
        *,
        state: StateManager,
        context: ContextBuilder,
        gateway: LLMGateway,
        locks: SceneLocks,
        usage: UsageTracker | None = None,
        history: HistoryService | None = None,
        lore: LoreService | None = None,
        repo: WorldRepository | None = None,
        knowledge: KnowledgeService | None = None,
        memory: MemoryService | None = None,
    ) -> None:
        self._state = state
        self._context = context
        self._gateway = gateway
        self._locks = locks
        self._usage = usage
        self._history = history
        self._repo = repo
        self._knowledge = knowledge or KnowledgeService(
            state=state, repo=repo, context=context
        )
        self._lore = lore or LoreService(
            state=state,
            context=context,
            repo=repo,
            knowledge=self._knowledge,
        )
        self._memory = memory or MemoryService(
            state=state,
            repo=repo,
            knowledge=self._knowledge,
            context=context,
            gateway=gateway,
        )

    async def timeskip(self, days: int) -> TimeskipPayload:
        if not 1 <= days <= MAX_TIMESKIP_DAYS:
            raise ValueError(f"days 必须在 1~{MAX_TIMESKIP_DAYS} 之间")

        async with self._locks.write_lock():
            if self._history is not None:
                self._history.ensure_repo()
            handle: OperationHandle | None = None
            if self._usage is not None:
                handle = self._usage.start_operation("timeskip")
            try:
                world = (
                    self._repo.get_world()
                    if self._repo is not None
                    else self._state.load_world()
                )
                characters = (
                    self._repo.list_characters()
                    if self._repo is not None
                    else self._state.list_characters()
                )
                scenes = (
                    self._repo.list_scenes()
                    if self._repo is not None
                    else self._state.list_scenes()
                )
                suspended_char_ids = {
                    pid
                    for sc in scenes
                    if sc.status == "SUSPENDED"
                    for pid in sc.participants
                }
                alive = [
                    character
                    for character in characters
                    if character.status.alive
                    and character.id not in suspended_char_ids
                ]
                start_day = world.clock.current_day
                end_day = start_day + days
                end_time_desc = _advance_time_desc(
                    world.clock.time_desc,
                    end_day,
                )
                # 快进结束当天的有效传闻才是角色仍可能听说的消息；
                # 已过期的传闻不再进入日常简报。
                active_rumor_contents = [
                    rumor.content
                    for rumor in world.macro_state.public_rumors
                    if rumor.expires_day >= end_day
                ]
                hidden_names = (
                    self._repo.all_scene_secret_phrases()
                    if self._repo is not None
                    else [
                        phrase
                        for scene in scenes
                        for phrase in self._context.scene_secret_phrases(scene)
                    ]
                )
                briefs = await asyncio.gather(
                    *[
                        self._brief(
                            world,
                            character,
                            days,
                            start_day,
                            end_day,
                            end_time_desc,
                            self._knowledge.names_for(character),
                            hidden_names,
                            active_rumor_contents,
                        )
                        for character in alive
                    ]
                )

                updated_world = world.model_copy(deep=True)
                updated_world.clock.current_day = end_day
                updated_world.clock.time_desc = end_time_desc
                # 传闻生命周期：确定性清理过期刊物，不消耗任何 LLM Token。
                updated_world.macro_state.public_rumors = [
                    rumor
                    for rumor in updated_world.macro_state.public_rumors
                    if rumor.expires_day >= end_day
                ]

                # 副本倒计时属于场景；V1 单舞台最多一个 ACTIVE 场景。
                updated_active_scene: Scene | None = None
                updated_scenes: list[Scene] = []
                triggered_clocks: list[ExpiredClockNotice] = []
                for scene in scenes:
                    updated_scene = scene.model_copy(deep=True)
                    if updated_scene.status == "ACTIVE":
                        next_turn = (
                            max(event.turn for event in updated_scene.events) + 1
                            if updated_scene.events
                            else 1
                        )
                        event_visible_to = (
                            list(updated_scene.active_participants())
                            if updated_scene.exited_participants
                            else None
                        )
                        extra_events: list[SceneEvent] = []
                        for clock in updated_scene.ticking_clocks:
                            clock.remaining_hours = max(
                                0,
                                clock.remaining_hours - days * 24,
                            )
                            if (
                                clock.remaining_hours == 0
                                and not clock.expired_triggered
                            ):
                                clock.expired_triggered = True
                                triggered_clocks.append(
                                    ExpiredClockNotice(
                                        clock_id=clock.id,
                                        name=clock.name,
                                        expiry_hook=clock.expiry_hook,
                                    )
                                )
                                if clock.expiry_hook:
                                    extra_events.append(
                                        SceneEvent(
                                            turn=next_turn,
                                            type="DIVINE_INJECT",
                                            referee_result=(
                                                f"【倒计时归零 · {clock.name}】"
                                                f"{clock.expiry_hook}"
                                            ),
                                            visible_to=event_visible_to,
                                        )
                                    )
                                    next_turn += 1
                        if extra_events:
                            updated_scene.events = [
                                *updated_scene.events,
                                *extra_events,
                            ]
                        updated_active_scene = updated_scene
                    updated_scenes.append(updated_scene)

                updated_characters: dict[str, Character] = {}
                timeline_briefs: list[DailyBrief] = []
                daily_events: list[WorldEvent] = []
                for character, output in zip(alive, briefs, strict=True):
                    updated = character.model_copy(deep=True)
                    exp_gained = _grow_experience(updated, days)
                    daily_note = f"【第{end_day}天·日常】{output.brief}"
                    updated.private_memory.append(daily_note)
                    tags: list[str] = [updated.id, *updated.faction_ids]
                    if updated.location_id is not None:
                        tags.append(updated.location_id)
                    daily_evt = WorldEvent(
                        id=self._memory.new_event_id("evt_daily"),
                        day=end_day,
                        kind="daily",
                        summary=daily_note,
                        location_id=updated.location_id,
                        participant_ids=[updated.id],
                        entity_tags=tags,
                        importance=2,
                        visible_to=[updated.id],
                    )
                    daily_events.append(daily_evt)
                    updated.memories.append(
                        MemoryRef(
                            event_id=daily_evt.id,
                            note=daily_note,
                            importance=2,
                            pinned=False,
                        )
                    )
                    updated_characters[updated.id] = updated
                    timeline_briefs.append(
                        DailyBrief(
                            character_id=updated.id,
                            name=updated.immutable_core.name,
                            brief=output.brief,
                            exp_gained=exp_gained,
                            exp_progress=updated.progression.exp_progress,
                            bottleneck_locked=(
                                updated.progression.bottleneck.locked
                            ),
                        )
                    )

                entry = TimelineEntry(
                    id=f"timeline_{uuid.uuid4().hex[:8]}",
                    start_day=start_day,
                    end_day=end_day,
                    days_elapsed=days,
                    time_desc=updated_world.clock.time_desc,
                    briefs=timeline_briefs,
                )
                timeline = self._state.load_timeline()
                updated_timeline = timeline.model_copy(
                    update={"entries": [*timeline.entries, entry]}
                )

                event_chunks = self._memory.prepare_append_events(daily_events)
                # 角色、世界、事件与时间轴作为单个事务落盘；崩溃时不会重复累加经验。
                self._state.commit(
                    StateWrites(
                        world=updated_world,
                        characters=list(updated_characters.values()),
                        scene=updated_active_scene,
                        timeline=updated_timeline,
                        event_chunks=event_chunks,
                    )
                )
                if self._history is not None:
                    self._history.commit(
                        "timeskip",
                        summary=f"+{days} days",
                        day=end_day,
                    )

                return TimeskipPayload(
                    timeline_entry=entry,
                    world=updated_world,
                    characters=[
                        updated_characters.get(
                            character.id,
                            character,
                        )
                        for character in characters
                    ],
                    scenes=updated_scenes,
                    triggered_clocks=triggered_clocks,
                    usage=(
                        self._usage.summary_for(handle)
                        if self._usage is not None and handle is not None
                        else None
                    ),
                )
            finally:
                if self._usage is not None and handle is not None:
                    await self._usage.finish_operation(handle)

    async def _brief(
        self,
        world: World,
        character: Character,
        days: int,
        start_day: int,
        end_day: int,
        end_time_desc: str,
        known_names: Mapping[str, str],
        hidden_names: Sequence[str],
        public_rumors: Sequence[str],
    ) -> DailyBriefOutput:
        lore_entries = self._lore.select_for_daily(world, character)
        prompt = self._context.render(
            "daily_brief.j2",
            lore_entries=lore_entries,
            days=days,
            start_day=start_day,
            end_day=end_day,
            end_time_desc=end_time_desc,
            core=character.immutable_core,
            profile=character.evolving_profile,
            location=character.location,
            status=character.status,
            inventory=character.inventory,
            progression=character.progression,
            cognitive=character.cognitive_card,
            recent_memory=character.private_memory[-3:],
            rels=character.relationships,
            known_names=known_names,
            public_rumors=public_rumors,
        )
        spec = self._knowledge.security_spec_for(character)
        public_facts = self._knowledge.public_fact_phrases()
        allowed = [
            *character.revealed_phrases,
            *spec.allowed_phrases,
            *public_facts,
        ]
        known = self._context.character_known_phrases(character)
        location = f"{character.immutable_core.name} 的日常简报"
        self._context.assert_agent_output_safe(
            prompt,
            world,
            allowed_phrases=allowed,
            known_phrases=known,
            extra_secret_phrases=hidden_names,
            forbidden_private_thoughts=spec.forbidden_private_thoughts,
            location=f"{location} Prompt",
        )
        self._knowledge.assert_observer_text_safe(
            prompt,
            character,
            allowed_phrases=allowed,
            location=f"{location} Prompt",
        )
        output = await self._gateway.complete_structured(
            [{"role": "user", "content": prompt}],
            DailyBriefOutput,
            tier="fast",
            temperature=0.6,
            operation="daily_brief",
            character_id=character.id,
        )
        self._context.assert_agent_output_safe(
            output.brief,
            world,
            allowed_phrases=allowed,
            known_phrases=known,
            extra_secret_phrases=hidden_names,
            forbidden_private_thoughts=spec.forbidden_private_thoughts,
            location=f"{location}输出",
        )
        self._knowledge.assert_observer_text_safe(
            output.brief,
            character,
            allowed_phrases=allowed,
            location=f"{location}输出",
        )
        return output


def _grow_experience(character: Character, days: int) -> int:
    """返回本次获得的经验；达到 100 时锁定硬瓶颈。"""
    progression = character.progression
    if progression.bottleneck.locked:
        # 锁定即代表已到 100% 阈值；修复手工编辑留下的不一致状态。
        progression.exp_progress = 100
        return 0
    gained = min(days * EXP_PER_DAY, 100 - progression.exp_progress)
    progression.exp_progress += gained
    if progression.exp_progress >= 100:
        progression.exp_progress = 100
        progression.bottleneck.locked = True
    return gained


def _advance_time_desc(time_desc: str, day: int) -> str:
    parts = time_desc.split(maxsplit=1)
    suffix = parts[1].strip() if len(parts) > 1 else ""
    return f"第{day}天 {suffix}".strip()
