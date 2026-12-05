"""离线作家：按指定 POV 将多场已结算 JSON 日志渲染为 Markdown。"""

from __future__ import annotations

import uuid

from app.core.context_builder import ContextBuilder
from app.core.llm_gateway import LLMGateway
from app.core.state_manager import StateManager
from app.core.usage_tracker import OperationHandle, UsageTracker
from app.schemas.agent_io import WriterOutput
from app.schemas.api import WriterPayload, WriterRenderRequest
from app.schemas.character import Character
from app.schemas.scene import Scene
from app.schemas.world import World
from app.services.errors import InvalidOperationError
from app.services.guards import load_character_or_404, load_scene_or_404
from app.services.lore_service import LoreService

OMNISCIENT_POV = "omniscient"


class WriterService:
    def __init__(
        self,
        *,
        state: StateManager,
        context: ContextBuilder,
        gateway: LLMGateway,
        usage: UsageTracker | None = None,
        lore: LoreService | None = None,
    ) -> None:
        self._state = state
        self._context = context
        self._gateway = gateway
        self._usage = usage
        self._lore = lore or LoreService(state=state, context=context)

    async def render(self, request: WriterRenderRequest) -> WriterPayload:
        if len(request.scene_ids) != len(set(request.scene_ids)):
            raise InvalidOperationError("scene_ids 中存在重复场景")

        handle: OperationHandle | None = None
        if self._usage is not None:
            handle = self._usage.start_operation(
                "writer",
                scene_id=request.scene_ids[0],
            )
        try:
            # 场景、世界与 POV 角色必须在同一个读快照里取，避免读到结算/
            # 快进的半提交状态。LLM 调用前释放锁，不阻塞读接口。
            with self._state.consistent_read():
                scenes = [
                    load_scene_or_404(self._state, scene_id)
                    for scene_id in request.scene_ids
                ]
                for scene in scenes:
                    if scene.status != "SETTLED":
                        raise InvalidOperationError(
                            f"场景 {scene.scene_id} 尚未结算，不能进入成文"
                        )

                pov_character = self._resolve_pov(
                    request.pov_char_id, scenes
                )
                world = self._state.load_world()
                if pov_character is None:
                    reveal_phrases = [
                        phrase
                        for scene in scenes
                        for phrase in self._context.revealed_event_phrases(
                            scene
                        )
                    ]
                else:
                    reveal_phrases = [
                        *pov_character.revealed_phrases,
                        *[
                            phrase
                            for scene in scenes
                            for phrase in self._context.revealed_event_phrases(
                                scene,
                                character_id=pov_character.id,
                            )
                        ],
                    ]
                scenes_text = "\n\n".join(
                    self._scene_block(world, scene, pov_character)
                    for scene in scenes
                )
                hidden_truth_phrases = [
                    phrase
                    for scene in scenes
                    for phrase in self._context.scene_hidden_truth_phrases(
                        scene
                    )
                ]
                public_rumors = [
                    rumor.content
                    for rumor in self._context.active_public_rumors(world)
                ]
            lore_entries = self._lore.select_for_writer(
                world,
                scenes_text,
                public_rumors,
            )
            prompt = self._context.render(
                "writer_render.j2",
                tone=world.meta.tone,
                theme=world.meta.theme,
                pov_label=self._pov_label(pov_character),
                word_count=request.word_count,
                scenes_text=scenes_text,
                lore_entries=lore_entries,
            )
            self._context.assert_text_safe(
                prompt,
                world,
                allowed_phrases=reveal_phrases,
                extra_secret_phrases=hidden_truth_phrases,
                location="作家 Prompt",
            )
            result = await self._gateway.complete_structured(
                [{"role": "user", "content": prompt}],
                WriterOutput,
                tier="strong",
                temperature=0.8,
                max_tokens=min(16000, max(2000, request.word_count * 3)),
                operation="writer",
                scene_id=request.scene_ids[0],
                character_id=(
                    pov_character.id if pov_character is not None else None
                ),
            )
            self._context.assert_text_safe(
                result.title,
                world,
                allowed_phrases=reveal_phrases,
                extra_secret_phrases=hidden_truth_phrases,
                location="作家标题",
            )
            self._context.assert_text_safe(
                result.markdown,
                world,
                allowed_phrases=reveal_phrases,
                extra_secret_phrases=hidden_truth_phrases,
                location="作家正文",
            )

            chapter_id = f"chapter_{uuid.uuid4().hex[:8]}"
            markdown = f"# {result.title}\n\n{result.markdown.strip()}\n"
            path = self._state.save_chapter(chapter_id, markdown)
            return WriterPayload(
                chapter_id=chapter_id,
                title=result.title,
                markdown=markdown,
                path=str(path),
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
    def _resolve_pov(
        self,
        pov_char_id: str,
        scenes: list[Scene],
    ) -> Character | None:
        if pov_char_id == OMNISCIENT_POV:
            return None
        character = load_character_or_404(self._state, pov_char_id)
        if not any(pov_char_id in scene.participants for scene in scenes):
            raise InvalidOperationError(
                f"POV 角色 {pov_char_id} 未参与所选任何场景"
            )
        return character

    @staticmethod
    def _pov_label(character: Character | None) -> str:
        if character is None:
            return "上帝视角（全知）"
        return (
            f"以{character.immutable_core.name}（{character.id}）为限知视角"
        )

    def _scene_block(
        self,
        world: World,
        scene: Scene,
        pov_character: Character | None,
    ) -> str:
        lines = [
            f"### 场景 {scene.scene_id}｜{scene.location}",
            f"初始局势：{scene.initial_conflict}",
        ]
        if scene.override_rules:
            lines.append(f"本场规则：{scene.override_rules}")

        if pov_character is None:
            lines.append("【客观事件（上帝视角，含已发生事实）】")
            lines.append(self._context.format_referee_history(scene))
            thoughts = self._private_thoughts(scene)
            if thoughts:
                lines.append("【角色内心（仅作家可见，不要直接照抄为公开台词）】")
                lines.extend(thoughts)
            block = self._aftermath_block(
                world,
                scene,
                None,
                "\n".join(lines),
            )
            # 上帝视角可以使用私密事件与内心，但仍不得出现世界真相。
            self._context.assert_text_safe(
                block,
                world,
                allowed_phrases=self._context.revealed_event_phrases(scene),
                extra_secret_phrases=self._context.scene_hidden_truth_phrases(
                    scene
                ),
                location=f"场景 {scene.scene_id} 的上帝视角素材",
            )
            return block

        if pov_character.id in scene.participants:
            lines.append(
                f"【{pov_character.immutable_core.name}的限知经历】"
            )
            lines.append(
                self._context.format_visible_history(pov_character, scene)
            )
            allowed = [
                *self._context.revealed_opportunity_phrases(
                    scene,
                    character_id=pov_character.id,
                    include_details=True,
                ),
                *self._context.revealed_event_phrases(
                    scene,
                    character_id=pov_character.id,
                ),
                *pov_character.revealed_phrases,
            ]
            forbidden = self._context.other_private_thoughts(
                scene,
                exclude_character_id=pov_character.id,
            )
        else:
            lines.append("【POV 角色不在场，仅使用全场公开事件】")
            lines.append(self._context.format_pick_history(scene))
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
            ]
            forbidden = self._context.other_private_thoughts(scene)

        block = self._aftermath_block(
            world,
            scene,
            pov_character,
            "\n".join(lines),
        )
        self._context.assert_agent_output_safe(
            block,
            world,
            scene,
            allowed_phrases=allowed,
            forbidden_private_thoughts=forbidden,
            known_phrases=self._context.character_known_phrases(pov_character),
            location=f"场景 {scene.scene_id} 的限知素材",
        )
        return block

    @staticmethod
    def _aftermath_block(
        world: World,
        scene: Scene,
        pov_character: Character | None,
        block: str,
    ) -> str:
        aftermath = scene.aftermath
        if aftermath is None:
            return block
        lines = [block]
        if pov_character is None:
            lines.append(f"【战后余波】{aftermath.summary}")
            for note in aftermath.character_notes:
                lines.append(f"- {note.character_id}：{note.note}")
        else:
            own_notes = [
                note.note
                for note in aftermath.character_notes
                if note.character_id == pov_character.id
            ]
            if own_notes:
                lines.append(f"【你付出的代价】{'；'.join(own_notes)}")
        # 只有用户通过 PATCH /api/world 确认过的传闻才进入成文素材。
        confirmed = {
            rumor.content for rumor in world.macro_state.public_rumors
        }
        rumors = [
            proposal.content
            for proposal in aftermath.new_rumors
            if proposal.content in confirmed
        ]
        if rumors:
            lines.append("【公开传闻】")
            lines.extend(f"- {rumor}" for rumor in rumors)
        return "\n".join(lines)

    @staticmethod
    def _private_thoughts(scene: Scene) -> list[str]:
        thoughts: list[str] = []
        for event in scene.events:
            if event.type != "CHARACTER_TURN" or not event.private_thought:
                continue
            name = event.actor_name or event.actor_id or "未知角色"
            thoughts.append(f"- {name}：{event.private_thought}")
        return thoughts
