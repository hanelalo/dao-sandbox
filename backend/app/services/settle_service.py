"""软着陆结算：并发复盘、破境/手动蜕变建议单与战后余波。"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING

from app.core.context_builder import ContextBuilder, ContextIsolationError
from app.core.llm_gateway import LLMGateway
from app.core.state_manager import StateManager, StateWrites
from app.core.usage_tracker import OperationHandle, UsageTracker
from app.schemas.agent_io import (
    AftermathOutput,
    AftermathSummaryOutput,
    EvolutionProposal,
    ProgressionProposal,
    PublicRumorsOutput,
    ReflectionOutput,
    RelationshipUpdate,
)
from app.schemas.api import SettlePayload
from app.schemas.character import Character, CognitiveCard, Relationship
from app.schemas.events import MAX_PINNED_MEMORIES, MemoryRef, SummaryNode, WorldEvent
from app.schemas.knowledge import FactRevealProposal
from app.schemas.narrative import Thread, ThreadSuggestion, VolumeLibrary
from app.schemas.proposals import Proposal
from app.schemas.scene import Scene
from app.schemas.world import World
from app.services.errors import InvalidOperationError
from app.services.guards import (
    ensure_scene_open,
    load_character_or_404,
    load_scene_or_404,
    validate_evolution_targets,
    validate_relationship_updates,
)
from app.services.history_service import HistoryService
from app.services.knowledge_service import KnowledgeService
from app.services.lore_service import LoreService
from app.services.memory_service import MemoryService
from app.services.scene_locks import SceneLocks

if TYPE_CHECKING:
    from app.core.world_repository import WorldRepository


class SettleService:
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

    async def settle(
        self,
        scene_id: str,
        trigger_evolution_ids: Sequence[str] = (),
    ) -> SettlePayload:
        async with self._locks.scene_lock(scene_id):
            scene = load_scene_or_404(self._state, scene_id)
            ensure_scene_open(scene)
            handle: OperationHandle | None = None
            if self._usage is not None:
                handle = self._usage.start_operation(
                    "settle",
                    scene_id=scene_id,
                )
            try:
                world = (
                    self._repo.get_world()
                    if self._repo is not None
                    else self._state.load_world()
                )
                characters = {
                    character_id: (
                        self._repo.get_character(character_id)
                        if self._repo is not None
                        else load_character_or_404(self._state, character_id)
                    )
                    for character_id in scene.participants
                }
                forced_evolution = validate_evolution_targets(
                    scene,
                    characters,
                    trigger_evolution_ids,
                )

                alive_ids = [
                    character_id
                    for character_id in scene.participants
                    if characters[character_id].status.alive
                ]
                reflections = await asyncio.gather(
                    *[
                        self._reflect(
                            world,
                            scene,
                            characters[character_id],
                            self._knowledge.names_for(
                                characters[character_id], scene
                            ),
                        )
                        for character_id in alive_ids
                    ]
                )
                for character_id, reflection in zip(
                    alive_ids, reflections, strict=True
                ):
                    validate_relationship_updates(
                        character_id,
                        scene,
                        reflection.relationship_updates,
                    )

                evolution_ids = self._evolution_ids(
                    alive_ids,
                    reflections,
                    forced_evolution,
                )
                evolution_proposals: dict[str, EvolutionProposal] = {}
                if evolution_ids:
                    results = await asyncio.gather(
                        *[
                            self._evolve(
                                world,
                                scene,
                                characters[character_id],
                            )
                            for character_id in evolution_ids
                        ]
                    )
                    evolution_proposals = dict(
                        zip(evolution_ids, results, strict=True)
                    )

                progression_proposals = self._progression_proposals(
                    characters,
                    alive_ids,
                    reflections,
                )
                (
                    aftermath,
                    fact_reveal_proposals,
                    scene_beats,
                    thread_suggestions,
                ) = await self._aftermath(world, scene, characters)
                self._validate_aftermath(world, scene, aftermath)

                # 先在 scene_lock 内完成事件构造与可能调用 FAST_MODEL 的阶段摘要，
                # 绝不在持有 world_lock 期间执行任何 LLM 调用。
                pre_characters = {
                    character_id: character.model_copy(deep=True)
                    for character_id, character in characters.items()
                }
                scene_summary_event, beat_events = self._build_scene_events(
                    world,
                    scene,
                    pre_characters,
                    aftermath,
                    scene_beats,
                )
                self._apply_reflections(
                    pre_characters,
                    alive_ids,
                    reflections,
                    summary_event_id=scene_summary_event.id,
                )
                summary_results = await asyncio.gather(
                    *[
                        self._memory.maybe_summarize_character(
                            world,
                            pre_characters[character_id],
                            scene=scene,
                        )
                        for character_id in alive_ids
                    ]
                )
                new_summaries = [
                    pair[0] for pair in summary_results if pair is not None
                ]
                summary_events = [
                    pair[1] for pair in summary_results if pair is not None
                ]

                # 提交期短暂获取 world_lock（严格遵守 scene_lock -> world_lock），
                # 吸收在途期间并发场景提交的最新角色/世界时钟与事件分块状态。
                async with self._locks.world_lock():
                    if self._history is not None:
                        self._history.ensure_repo()
                    latest_world = (
                        self._repo.get_world()
                        if self._repo is not None
                        else self._state.load_world()
                    )
                    updated_characters: dict[str, Character] = {}
                    for character_id in scene.participants:
                        fresh_char = load_character_or_404(
                            self._state, character_id
                        )
                        pre_char = pre_characters[character_id]
                        updated_characters[character_id] = pre_char.model_copy(
                            update={
                                "item_ids": list(fresh_char.item_ids),
                                "faction_ids": list(fresh_char.faction_ids),
                                "status": (
                                    fresh_char.status.model_copy(deep=True)
                                    if not fresh_char.status.alive
                                    else pre_char.status.model_copy(deep=True)
                                ),
                            }
                        )
                    scene.status = "SETTLED"
                    scene.end_day = max(
                        latest_world.clock.current_day,
                        scene.start_day or 1,
                    )
                    scene.override_rules = None
                    scene.turn_snapshots = []
                    scene.aftermath = aftermath
                    arc_summary_pair = self._maybe_build_arc_summary(
                        scene=scene,
                        new_events=[scene_summary_event, *beat_events],
                        current_day=latest_world.clock.current_day,
                    )
                    all_new_events = [
                        scene_summary_event,
                        *beat_events,
                        *summary_events,
                    ]
                    all_summaries = list(new_summaries)
                    updated_volumes: VolumeLibrary | None = None
                    if arc_summary_pair is not None:
                        arc_node, arc_event, updated_volumes = arc_summary_pair
                        all_summaries.append(arc_node)
                        all_new_events.append(arc_event)
                    event_chunks = self._memory.prepare_append_events(
                        all_new_events
                    )
                    queued_proposals = self._build_unified_proposals(
                        world=latest_world,
                        scene=scene,
                        characters=updated_characters,
                        scene_summary_event_id=scene_summary_event.id,
                        evolution_proposals=evolution_proposals,
                        progression_proposals=progression_proposals,
                        fact_reveal_proposals=fact_reveal_proposals,
                    )

                    # 同步落盘阶段：所有输出已校验通过后才写入磁盘。
                    # 余波传闻不在此处写入 world：按 PRD/前端流程，用户确认后
                    # 通过 PATCH /api/world 写入，避免用户取消审批时无法撤销。
                    # 角色复盘、事件库、提案与场景状态必须一起生效，避免半提交。
                    self._state.commit(
                        StateWrites(
                            characters=list(updated_characters.values()),
                            scene=scene,
                            event_chunks=event_chunks,
                            summaries=all_summaries,
                            proposals=queued_proposals,
                            volumes=updated_volumes,
                        )
                    )
                    self._memory.invalidate_scene_cache(scene_id)
                    if self._history is not None:
                        self._history.commit(
                            "settle",
                            summary=f"{scene.location} · {scene.initial_conflict[:24]}",
                            scene_id=scene.scene_id,
                            day=latest_world.clock.current_day,
                        )

                return SettlePayload(
                    scene=scene,
                    updated_characters=[
                        updated_characters[character_id]
                        for character_id in scene.participants
                    ],
                    aftermath=aftermath,
                    evolution_proposals=evolution_proposals,
                    progression_proposals=progression_proposals,
                    fact_reveal_proposals=fact_reveal_proposals,
                    thread_suggestions=thread_suggestions,
                    usage=(
                        self._usage.summary_for(handle)
                        if self._usage is not None and handle is not None
                        else None
                    ),
                )
            finally:
                if self._usage is not None and handle is not None:
                    await self._usage.finish_operation(handle)

    # ------------------------------------------------------------------ 内部
    @staticmethod
    def _build_unified_proposals(
        *,
        world: World,
        scene: Scene,
        characters: Mapping[str, Character],
        scene_summary_event_id: str,
        evolution_proposals: Mapping[str, EvolutionProposal],
        progression_proposals: Mapping[str, ProgressionProposal],
        fact_reveal_proposals: Sequence[FactRevealProposal],
    ) -> list[Proposal]:
        import uuid

        result: list[Proposal] = []
        day = world.clock.current_day
        for cid, evo in evolution_proposals.items():
            name = characters[cid].immutable_core.name
            result.append(
                Proposal(
                    id=f"prop_{uuid.uuid4().hex[:8]}",
                    kind="evolution",
                    title=f"{name}质变蜕变建议",
                    summary=f"{name}拟蜕变为「{evo.identity}」",
                    reason=evo.reason,
                    payload={
                        "character_id": cid,
                        "evolving_profile": evo.to_evolving_profile().model_dump(
                            mode="json"
                        ),
                    },
                    source="settle",
                    source_event_id=scene_summary_event_id,
                    source_scene_id=scene.scene_id,
                    created_day=day,
                )
            )
        for cid, prog in progression_proposals.items():
            name = characters[cid].immutable_core.name
            result.append(
                Proposal(
                    id=f"prop_{uuid.uuid4().hex[:8]}",
                    kind="breakthrough",
                    title=f"{name}破境解锁建议",
                    summary=f"{name}本场满足瓶颈解锁条件（当前：{prog.current.tier}）",
                    reason=prog.reason,
                    payload={
                        "character_id": cid,
                        "current": prog.current.model_dump(mode="json"),
                        "proposed": prog.proposed.model_dump(mode="json"),
                    },
                    source="settle",
                    source_event_id=scene_summary_event_id,
                    source_scene_id=scene.scene_id,
                    created_day=day,
                )
            )
        for reveal in fact_reveal_proposals:
            if reveal.character_ids:
                continue
            result.append(
                Proposal(
                    id=f"prop_{uuid.uuid4().hex[:8]}",
                    kind="publicize_fact",
                    title=f"事实公开化建议：{reveal.fact_id}",
                    summary=reveal.reason,
                    reason=reveal.reason,
                    payload={"fact_id": reveal.fact_id},
                    source="settle",
                    source_event_id=scene_summary_event_id,
                    source_scene_id=scene.scene_id,
                    created_day=day,
                )
            )
        return result

    @staticmethod
    def _evolution_ids(
        alive_ids: Sequence[str],
        reflections: Sequence[ReflectionOutput],
        forced: Sequence[str],
    ) -> list[str]:
        result = list(forced)
        for character_id, reflection in zip(
            alive_ids, reflections, strict=True
        ):
            if reflection.bottleneck_unlocked and character_id not in result:
                result.append(character_id)
        return result

    @staticmethod
    def _progression_proposals(
        characters: Mapping[str, Character],
        alive_ids: Sequence[str],
        reflections: Sequence[ReflectionOutput],
    ) -> dict[str, ProgressionProposal]:
        """破境只生成待审批建议，不在 reflect 阶段直接改 progression。"""
        proposals: dict[str, ProgressionProposal] = {}
        for character_id, reflection in zip(
            alive_ids, reflections, strict=True
        ):
            character = characters[character_id]
            current = character.progression
            if not reflection.bottleneck_unlocked:
                continue
            if not current.bottleneck.locked:
                continue
            proposed = current.model_copy(deep=True)
            proposed.exp_progress = 0
            proposed.bottleneck.locked = False
            proposals[character_id] = ProgressionProposal(
                character_id=character_id,
                current=current,
                proposed=proposed,
                reason=(
                    "本场满足瓶颈条件；建议解锁瓶颈并重置经验。"
                    "具体境界名与下一瓶颈要求请作者在审批时确认。"
                ),
            )
        return proposals

    async def _reflect(
        self,
        world: World,
        scene: Scene,
        character: Character,
        known_names: Mapping[str, str],
    ) -> ReflectionOutput:
        lore_entries = self._lore.select_for_reflection(
            world,
            character,
            scene,
        )
        present_others = [
            {
                "id": pid,
                "name": known_names.get(pid, pid),
            }
            for pid in scene.participants
            if pid != character.id
            and (
                not scene.is_hidden_presence(pid)
                or character.id in scene.hidden_aware_ids(pid)
            )
        ]
        prompt = self._context.render(
            "reflection.j2",
            core=character.immutable_core,
            visible_log=self._context.format_visible_history(character, scene),
            cognitive=character.cognitive_card,
            progression=character.progression,
            status=character.status,
            inventory=character.inventory,
            rels=character.relationships,
            known_names=known_names,
            present_others=present_others,
            lore_entries=lore_entries,
        )
        spec = self._knowledge.security_spec_for(character, scene=scene)
        public_facts = self._knowledge.public_fact_phrases()
        allowed = [
            *self._context.revealed_opportunity_phrases(
                scene,
                character_id=character.id,
                include_details=True,
            ),
            *self._context.revealed_event_phrases(
                scene,
                character_id=character.id,
            ),
            *character.revealed_phrases,
            *spec.allowed_phrases,
            *public_facts,
        ]
        known = self._context.character_known_phrases(character)
        forbidden = list(
            dict.fromkeys(
                [
                    *self._context.other_private_thoughts(
                        scene,
                        exclude_character_id=character.id,
                    ),
                    *spec.forbidden_private_thoughts,
                ]
            )
        )
        location = f"{character.immutable_core.name} 的复盘"
        self._context.assert_agent_output_safe(
            prompt,
            world,
            scene,
            allowed_phrases=allowed,
            forbidden_private_thoughts=forbidden,
            known_phrases=known,
            location=f"{location} Prompt",
        )
        self._knowledge.assert_observer_text_safe(
            prompt,
            character,
            scene=scene,
            allowed_phrases=allowed,
            forbidden_private_thoughts=forbidden,
            location=f"{location} Prompt",
        )
        allowed_other_ids = [item["id"] for item in present_others]
        allowed_hint = (
            ", ".join(allowed_other_ids) if allowed_other_ids else "无（必须输出 {}）"
        )
        messages: list[dict[str, str]] = [{"role": "user", "content": prompt}]
        output: ReflectionOutput | None = None
        for attempt in range(3):
            candidate = await self._gateway.complete_structured(
                messages,
                ReflectionOutput,
                tier="fast",
                temperature=0.4,
                operation="reflect",
                scene_id=scene.scene_id,
                character_id=character.id,
            )
            try:
                validate_relationship_updates(
                    character.id,
                    scene,
                    candidate.relationship_updates,
                )
            except InvalidOperationError as exc:
                if attempt >= 2:
                    raise
                messages = [
                    {"role": "user", "content": prompt},
                    {
                        "role": "assistant",
                        "content": candidate.model_dump_json(),
                    },
                    {
                        "role": "user",
                        "content": (
                            f"relationship_updates 校验失败：{exc}。"
                            f"仅允许填写入场的其他角色 ID：{allowed_hint}；"
                            "绝不允许填写自身或场外人物，请重新输出合法 JSON。"
                        ),
                    },
                ]
                continue
            output = candidate
            break
        assert output is not None
        for label, text in (
            ("memory_summary", output.memory_summary),
            ("updated_worldview", output.updated_worldview),
            ("updated_goal", output.updated_goal),
        ):
            self._context.assert_agent_output_safe(
                text,
                world,
                scene,
                allowed_phrases=allowed,
                forbidden_private_thoughts=forbidden,
                known_phrases=known,
                location=f"{location}输出 {label}",
            )
            self._knowledge.assert_observer_text_safe(
                text,
                character,
                scene=scene,
                allowed_phrases=allowed,
                forbidden_private_thoughts=forbidden,
                location=f"{location}输出 {label}",
            )
        for other_id, update in output.relationship_updates.items():
            self._context.assert_agent_output_safe(
                update.impression,
                world,
                scene,
                allowed_phrases=allowed,
                forbidden_private_thoughts=forbidden,
                known_phrases=known,
                location=f"{location}输出印象 {other_id}",
            )
            self._knowledge.assert_observer_text_safe(
                update.impression,
                character,
                scene=scene,
                allowed_phrases=allowed,
                forbidden_private_thoughts=forbidden,
                location=f"{location}输出印象 {other_id}",
            )
        return output

    async def _evolve(
        self,
        world: World,
        scene: Scene,
        character: Character,
    ) -> EvolutionProposal:
        lore_entries = self._lore.select_for_reflection(
            world,
            character,
            scene,
        )
        prompt = self._context.render(
            "evolution.j2",
            core=character.immutable_core,
            profile=character.evolving_profile.model_dump(mode="json"),
            visible_log=self._context.format_visible_history(character, scene),
            lore_entries=lore_entries,
        )
        spec = self._knowledge.security_spec_for(character, scene=scene)
        public_facts = self._knowledge.public_fact_phrases()
        allowed = [
            *self._context.revealed_opportunity_phrases(
                scene,
                character_id=character.id,
                include_details=True,
            ),
            *self._context.revealed_event_phrases(
                scene,
                character_id=character.id,
            ),
            *character.revealed_phrases,
            *spec.allowed_phrases,
            *public_facts,
        ]
        known = self._context.character_known_phrases(character)
        forbidden = list(
            dict.fromkeys(
                [
                    *self._context.other_private_thoughts(
                        scene,
                        exclude_character_id=character.id,
                    ),
                    *spec.forbidden_private_thoughts,
                ]
            )
        )
        location = f"{character.immutable_core.name} 的蜕变"
        self._context.assert_agent_output_safe(
            prompt,
            world,
            scene,
            allowed_phrases=allowed,
            forbidden_private_thoughts=forbidden,
            known_phrases=known,
            location=f"{location} Prompt",
        )
        self._knowledge.assert_observer_text_safe(
            prompt,
            character,
            scene=scene,
            allowed_phrases=allowed,
            forbidden_private_thoughts=forbidden,
            location=f"{location} Prompt",
        )
        output = await self._gateway.complete_structured(
            [{"role": "user", "content": prompt}],
            EvolutionProposal,
            tier="strong",
            temperature=0.7,
            operation="evolution",
            scene_id=scene.scene_id,
            character_id=character.id,
        )
        for label, text in (
            ("identity", output.identity),
            ("temperament", output.temperament),
            ("reason", output.reason),
            *[
                (f"abilities[{index}]", value)
                for index, value in enumerate(output.abilities)
            ],
            *[
                (f"traits[{index}]", value)
                for index, value in enumerate(output.traits)
            ],
        ):
            self._context.assert_agent_output_safe(
                text,
                world,
                scene,
                allowed_phrases=allowed,
                forbidden_private_thoughts=forbidden,
                known_phrases=known,
                location=f"{location}输出 {label}",
            )
            self._knowledge.assert_observer_text_safe(
                text,
                character,
                scene=scene,
                allowed_phrases=allowed,
                forbidden_private_thoughts=forbidden,
                location=f"{location}输出 {label}",
            )
        return output

    async def _aftermath(
        self,
        world: World,
        scene: Scene,
        characters: Mapping[str, Character],
    ) -> tuple[
        AftermathOutput,
        list[FactRevealProposal],
        list[str],
        list[ThreadSuggestion],
    ]:
        summary_lore = self._lore.select_for_aftermath_summary(world, scene)
        active_threads = self._active_threads_for_aftermath(scene)
        summary_prompt = self._context.render(
            "aftermath_summary.j2",
            tone=world.meta.tone,
            theme=world.meta.theme,
            day=world.clock.current_day,
            time_desc=world.clock.time_desc,
            location=scene.location,
            initial_conflict=scene.initial_conflict,
            visible_history=self._context.format_referee_history(scene),
            lore_entries=summary_lore,
            active_threads=[
                {
                    "id": thr.id,
                    "title": thr.title,
                    "status": thr.status,
                    "description": thr.description or "",
                }
                for thr in active_threads
            ],
            character_states={
                character_id: {
                    "status": characters[character_id].status.model_dump(
                        mode="json"
                    ),
                    "inventory": list(characters[character_id].inventory),
                }
                for character_id in scene.participants
            },
        )
        active_rumors = self._context.active_public_rumors(world)
        rumors_lore = self._lore.select_for_aftermath_rumors(world, scene)
        rumors_prompt = self._context.render(
            "aftermath_rumors.j2",
            tone=world.meta.tone,
            theme=world.meta.theme,
            public_rumors=[
                {"id": rumor.id, "content": rumor.content}
                for rumor in active_rumors
            ],
            location=scene.location,
            initial_conflict=scene.initial_conflict,
            public_history=self._context.format_public_history(scene),
            lore_entries=rumors_lore,
        )
        # 综述仅作者可见，允许私密事件、隐藏真相与全部显式揭示；
        # 公开传闻只使用公开历史。综述输出仍受 `_validate_aftermath` 限制。
        all_reveals = self._context.revealed_event_phrases(scene)
        hidden_truth = self._context.scene_hidden_truth_phrases(scene)
        self._context.assert_text_safe(
            summary_prompt,
            world,
            allowed_phrases=[*all_reveals, *hidden_truth],
            extra_secret_phrases=hidden_truth,
            location="余波综述 Prompt",
        )
        rumor_allowed = [
            *self._context.revealed_opportunity_phrases(
                scene,
                broadcast_only=True,
                include_details=True,
            ),
            *self._context.revealed_event_phrases(
                scene,
                broadcast_only=True,
            ),
            *self._knowledge.public_fact_phrases(),
        ]
        self._context.assert_text_safe(
            rumors_prompt,
            world,
            scene,
            allowed_phrases=rumor_allowed,
            forbidden_private_thoughts=self._context.other_private_thoughts(
                scene
            ),
            location="余波传闻 Prompt",
        )
        self._knowledge.assert_observer_text_safe(
            rumors_prompt,
            None,
            scene=scene,
            allowed_phrases=rumor_allowed,
            forbidden_private_thoughts=self._context.other_private_thoughts(
                scene
            ),
            location="余波传闻 Prompt",
        )
        summary, rumors = await asyncio.gather(
            self._gateway.complete_structured(
                [{"role": "user", "content": summary_prompt}],
                AftermathSummaryOutput,
                tier="strong",
                temperature=0.6,
                operation="aftermath_summary",
                scene_id=scene.scene_id,
            ),
            self._gateway.complete_structured(
                [{"role": "user", "content": rumors_prompt}],
                PublicRumorsOutput,
                tier="strong",
                temperature=0.4,
                operation="aftermath_rumors",
                scene_id=scene.scene_id,
            ),
        )
        existing_by_id = {
            rumor.id: rumor
            for rumor in self._context.active_public_rumors(world)
        }
        # 模型可能编造旧传闻 ID；只保留真实存在的公告板条目。
        obsolete_ids = [
            rumor_id
            for rumor_id in rumors.obsolete_rumor_ids
            if rumor_id in existing_by_id
        ]
        existing_contents = {
            rumor.content for rumor in existing_by_id.values()
        }
        new_rumors = []
        for proposal in rumors.new_rumors:
            if proposal.content in existing_contents:
                continue
            existing_contents.add(proposal.content)
            new_rumors.append(proposal)

        valid_fact_ids = (
            {fact.id for fact in self._repo.list_facts()}
            if self._repo is not None
            else {fact.id for fact in self._state.list_facts()}
        )
        participant_set = set(scene.participants)
        reveal_proposals = [
            item.model_copy(
                update={
                    "character_ids": [
                        cid
                        for cid in item.character_ids
                        if cid in participant_set
                    ]
                }
            )
            for item in summary.fact_reveal_proposals
            if item.fact_id in valid_fact_ids
        ]
        valid_thread_ids = {thr.id for thr in active_threads}
        thread_suggestions: list[ThreadSuggestion] = []
        for item in summary.thread_suggestions:
            if item.action == "plant":
                thread_suggestions.append(
                    item.model_copy(update={"thread_id": None})
                )
            elif item.thread_id is not None and item.thread_id in valid_thread_ids:
                thread_suggestions.append(item)
        return (
            AftermathOutput(
                summary=summary.summary,
                obsolete_rumor_ids=obsolete_ids,
                new_rumors=new_rumors,
                character_notes=summary.character_notes,
            ),
            reveal_proposals,
            list(summary.scene_beats[:5]),
            thread_suggestions,
        )

    def _validate_aftermath(
        self,
        world: World,
        scene: Scene,
        aftermath: AftermathOutput,
    ) -> None:
        unknown_notes = {
            note.character_id for note in aftermath.character_notes
        } - set(scene.participants)
        if unknown_notes:
            raise InvalidOperationError(
                f"余波单包含非在场角色：{sorted(unknown_notes)}"
            )
        active_rumor_ids = {
            rumor.id for rumor in self._context.active_public_rumors(world)
        }
        unknown_rumors = set(aftermath.obsolete_rumor_ids) - active_rumor_ids
        if unknown_rumors:
            raise InvalidOperationError(
                f"余波单包含不存在的公开传闻 ID：{sorted(unknown_rumors)}"
            )
        allowed = [
            *self._context.revealed_opportunity_phrases(
                scene,
                broadcast_only=True,
                include_details=True,
            ),
            *self._context.revealed_event_phrases(
                scene,
                broadcast_only=True,
            ),
            *self._knowledge.public_fact_phrases(),
        ]
        forbidden = self._context.other_private_thoughts(scene)
        private_event_texts = self._context.private_event_texts(scene)
        for proposal in aftermath.new_rumors:
            rumor = proposal.content
            self._context.assert_text_safe(
                rumor,
                world,
                scene,
                allowed_phrases=allowed,
                forbidden_private_thoughts=forbidden,
                location="余波公开传闻",
            )
            self._knowledge.assert_observer_text_safe(
                rumor,
                None,
                scene=scene,
                allowed_phrases=allowed,
                forbidden_private_thoughts=forbidden,
                location="余波公开传闻",
            )
            for private_text in private_event_texts:
                # 既拦截整段照抄，也拦截足够长的片段式引用（rumor 是私密正文子串）。
                if private_text in rumor or (
                    len(rumor) >= 6 and rumor in private_text
                ):
                    raise ContextIsolationError(
                        "余波公开传闻即将泄露私密事件"
                    )
        summary_reveals = [
            *self._context.revealed_event_phrases(scene),
            *self._knowledge.public_fact_phrases(),
        ]
        hidden_truth = self._context.scene_hidden_truth_phrases(scene)
        self._context.assert_text_safe(
            aftermath.summary,
            world,
            allowed_phrases=summary_reveals,
            extra_secret_phrases=hidden_truth,
            location="余波综述",
        )
        for note in aftermath.character_notes:
            self._context.assert_text_safe(
                note.note,
                world,
                allowed_phrases=summary_reveals,
                extra_secret_phrases=hidden_truth,
                location=f"余波角色备注 {note.character_id}",
            )

    def _build_scene_events(
        self,
        world: World,
        scene: Scene,
        characters: Mapping[str, Character],
        aftermath: AftermathOutput,
        llm_beats: Sequence[str],
    ) -> tuple[WorldEvent, list[WorldEvent]]:
        tags: list[str] = [scene.scene_id, *scene.participants]
        if scene.location_id is not None:
            tags.append(scene.location_id)
        for cid in scene.participants:
            char = characters.get(cid)
            if char is not None:
                tags.extend(char.faction_ids)
                tags.extend(char.item_ids)
        if self._repo is not None:
            fact_ids = [
                fact.id for fact in self._repo.facts_for_scene(scene.scene_id)
            ]
        else:
            fact_ids = []
        tags.extend(fact_ids)

        has_hidden = any(
            opt.hidden_presence for opt in scene.participant_options.values()
        )
        summary_visible_to = list(scene.participants) if has_hidden else None

        summary_event = WorldEvent(
            id=self._memory.new_event_id("evt_sc"),
            day=world.clock.current_day,
            kind="scene_summary",
            summary=aftermath.summary,
            location_id=scene.location_id,
            participant_ids=list(scene.participants),
            entity_tags=tags,
            importance=4,
            visible_to=summary_visible_to,
            fact_ids=fact_ids,
            source_scene_id=scene.scene_id,
            arc_id=scene.arc_id,
        )

        # 关键节拍优先使用结算综述产出的 scene_beats（至多 5 条）；
        # 缺省时确定性抽取安全事件。
        beat_texts: list[str] = []
        hidden_truth = self._context.scene_hidden_truth_phrases(scene)
        summary_reveals = [
            *self._context.revealed_event_phrases(scene),
            *self._knowledge.public_fact_phrases(),
        ]
        for raw_beat in llm_beats[:5]:
            cleaned = raw_beat.strip()
            if not cleaned:
                continue
            self._context.assert_text_safe(
                cleaned,
                world,
                allowed_phrases=summary_reveals,
                extra_secret_phrases=hidden_truth,
                location="场景关键节拍",
            )
            beat_texts.append(cleaned)

        if not beat_texts:
            candidates = [
                evt
                for evt in scene.events
                if evt.triggered_opportunity_id is not None
                or evt.type == "DIVINE_INJECT"
            ]
            if not candidates:
                candidates = list(scene.events[-5:])
            for evt in candidates[:5]:
                prefix = (
                    f"{evt.actor_name}：" if evt.actor_name else ""
                )
                beat_texts.append(f"{prefix}{evt.referee_result}")

        beat_events = [
            WorldEvent(
                id=self._memory.new_event_id("evt_beat"),
                day=world.clock.current_day,
                kind="scene_beat",
                summary=text,
                location_id=scene.location_id,
                participant_ids=list(scene.participants),
                entity_tags=tags,
                importance=3,
                visible_to=summary_visible_to,
                fact_ids=fact_ids,
                source_scene_id=scene.scene_id,
                arc_id=scene.arc_id,
            )
            for text in beat_texts[:5]
        ]
        return summary_event, beat_events

    def _active_threads_for_aftermath(self, scene: Scene) -> list[Thread]:
        all_threads = (
            self._repo.list_threads()
            if self._repo is not None
            else self._state.list_threads()
        )
        return [
            thr
            for thr in all_threads
            if thr.status in {"planted", "hinted"}
            and (thr.arc_id is None or thr.arc_id == scene.arc_id)
        ]

    def _maybe_build_arc_summary(
        self,
        *,
        scene: Scene,
        new_events: Sequence[WorldEvent],
        current_day: int,
    ) -> tuple[SummaryNode, WorldEvent, VolumeLibrary] | None:
        if scene.arc_id is None:
            return None
        lib = (
            self._repo.get_volumes()
            if self._repo is not None
            else self._state.load_volumes()
        )
        volumes = [vol.model_copy(deep=True) for vol in lib.volumes]
        target_vol = None
        target_arc = None
        for vol in volumes:
            for arc in vol.arcs:
                if arc.id == scene.arc_id:
                    target_vol = vol
                    target_arc = arc
                    break
            if target_arc is not None:
                break
        if target_vol is None or target_arc is None:
            return None

        if scene.scene_id not in target_arc.scene_ids:
            target_arc.scene_ids = [*target_arc.scene_ids, scene.scene_id]
        arc_scenes: list[Scene] = []
        for sid in target_arc.scene_ids:
            if sid == scene.scene_id:
                arc_scenes.append(scene)
            else:
                try:
                    sc = (
                        self._repo.get_scene(sid)
                        if self._repo is not None
                        else self._state.load_scene(sid)
                    )
                    arc_scenes.append(sc)
                except FileNotFoundError:
                    continue

        existing_events = (
            self._repo.list_events()
            if self._repo is not None
            else self._state.list_events()
        )
        arc_events = [
            evt
            for evt in [*existing_events, *new_events]
            if evt.arc_id == target_arc.id
            or (
                evt.source_scene_id is not None
                and evt.source_scene_id in target_arc.scene_ids
            )
        ]
        snippets = [
            f"{sc.location}："
            f"{sc.aftermath.summary if sc.aftermath else sc.initial_conflict}"
            for sc in arc_scenes[-5:]
        ]
        content = (
            "；".join(snippets)[:400]
            if snippets
            else (target_arc.synopsis or f"弧线「{target_arc.title}」正在推进。")
        )
        day_start = min((evt.day for evt in arc_events), default=current_day)
        day_end = max((evt.day for evt in arc_events), default=current_day)
        summary_id = target_arc.summary_id or (
            f"sum_{self._memory.new_event_id('arc')[4:]}"
        )
        event_id = self._memory.new_event_id("evt_arc_sum")
        event = WorldEvent(
            id=event_id,
            day=max(current_day, day_end),
            kind="summary",
            summary=f"【弧线摘要·{target_arc.title}】{content}",
            importance=4,
            visible_to=None,
            arc_id=target_arc.id,
        )
        node = SummaryNode(
            id=summary_id,
            scope="arc",
            arc_id=target_arc.id,
            volume_id=target_vol.id,
            day_start=day_start,
            day_end=max(day_start, day_end),
            covered_event_ids=[evt.id for evt in arc_events],
            content=content,
            event_id=event_id,
        )
        target_arc.summary_id = summary_id
        return node, event, VolumeLibrary(volumes=volumes)

    @staticmethod
    def _apply_reflections(
        characters: dict[str, Character],
        alive_ids: Sequence[str],
        reflections: Sequence[ReflectionOutput],
        *,
        summary_event_id: str | None = None,
    ) -> None:
        for character_id, reflection in zip(
            alive_ids, reflections, strict=True
        ):
            character = characters[character_id]
            note_text = reflection.effective_memory_note()
            character.private_memory.append(reflection.memory_summary)
            if summary_event_id is not None:
                pinned_count = sum(1 for m in character.memories if m.pinned)
                auto_pin = (
                    reflection.importance >= 5
                    and pinned_count < MAX_PINNED_MEMORIES
                )
                character.memories.append(
                    MemoryRef(
                        event_id=summary_event_id,
                        note=note_text,
                        importance=reflection.importance,
                        pinned=auto_pin,
                    )
                )
            character.cognitive_card = CognitiveCard(
                subjective_worldview=reflection.updated_worldview,
                current_goal=reflection.updated_goal,
            )
            for other_id, update in reflection.relationship_updates.items():
                _apply_relationship(character, other_id, update)


def _apply_relationship(
    character: Character,
    other_id: str,
    update: RelationshipUpdate,
) -> None:
    current = character.relationships.get(other_id)
    base_trust = current.trust if current is not None else 0
    trust = max(-100, min(100, base_trust + update.trust_delta))
    character.relationships[other_id] = Relationship(
        trust=trust,
        impression=update.impression,
    )
