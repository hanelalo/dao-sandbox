"""离线作家：章节库持久化 CRUD、跨章衔接隔离安检、同步/流式成文与合集导出。"""

from __future__ import annotations

import asyncio
import re
import uuid
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Literal

from app.core.context_builder import ContextBuilder, ContextIsolationError
from app.core.llm_gateway import LLMGateway
from app.core.state_manager import StateManager, StateWrites
from app.core.usage_tracker import OperationHandle, UsageTracker
from app.schemas.agent_io import WriterOutput
from app.schemas.api import WriterPayload, WriterRenderRequest
from app.schemas.chapter import (
    ChapterDetail,
    ChapterIndex,
    ChapterMeta,
    ChapterPatch,
    DeleteChapterResponse,
    count_chapter_words,
)
from app.schemas.character import Character
from app.schemas.common import CHAPTER_ID_RE
from app.schemas.scene import Scene
from app.schemas.usage import UsageSummary
from app.schemas.world import World
from app.services.errors import InvalidOperationError, ResourceNotFoundError
from app.services.guards import load_character_or_404, load_scene_or_404
from app.services.history_service import HistoryService
from app.services.knowledge_service import KnowledgeService
from app.services.lore_service import LoreService
from app.services.scene_locks import SceneLocks

if TYPE_CHECKING:
    from app.core.world_repository import WorldRepository

OMNISCIENT_POV = "omniscient"
PREVIOUS_EXCERPT_MAX_CHARS = 600
_UNSAFE_FILENAME_RE = re.compile(r'[\\/:*?"<>|\x00-\x1f\x7f]+')


@dataclass(frozen=True)
class WriterEvent:
    """流式成文 SSE 事件。"""

    name: str
    data: dict[str, Any]


@dataclass(frozen=True)
class _PreparedRender:
    request: WriterRenderRequest
    resolved_scene_ids: list[str]
    resolved_arc_id: str | None
    world: World
    scenes: list[Scene]
    pov_character: Character | None
    prompt: str
    style_instruction: str
    reveal_phrases: list[str]
    hidden_truth_phrases: list[str]


class WriterService:
    def __init__(
        self,
        *,
        state: StateManager,
        context: ContextBuilder,
        gateway: LLMGateway,
        locks: SceneLocks | None = None,
        usage: UsageTracker | None = None,
        history: HistoryService | None = None,
        lore: LoreService | None = None,
        repo: WorldRepository | None = None,
        knowledge: KnowledgeService | None = None,
    ) -> None:
        self._state = state
        self._context = context
        self._gateway = gateway
        self._locks = locks or SceneLocks()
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

    # -------------------------------------------------------------- 章节库 CRUD
    def list_chapters(
        self,
        *,
        order: Literal["asc", "desc"] = "asc",
    ) -> list[ChapterMeta]:
        with self._state.consistent_read():
            chapters = list(self._state.load_chapter_index().chapters)
        chapters.sort(
            key=lambda item: (item.created_at, item.chapter_id),
            reverse=(order == "desc"),
        )
        return chapters

    def get_chapter(self, chapter_id: str) -> ChapterDetail:
        self._require_valid_chapter_id(chapter_id)
        with self._state.consistent_read():
            try:
                markdown = self._state.read_chapter_markdown(chapter_id)
            except FileNotFoundError as exc:
                raise ResourceNotFoundError(
                    f"章节不存在：{chapter_id}"
                ) from exc
            index = self._state.load_chapter_index()
            meta = next(
                (item for item in index.chapters if item.chapter_id == chapter_id),
                None,
            )
            if meta is None:
                raise ResourceNotFoundError(f"章节不存在：{chapter_id}")
            return ChapterDetail(
                **meta.model_dump(mode="python"),
                markdown=markdown,
            )

    async def update_chapter(
        self,
        chapter_id: str,
        patch: ChapterPatch,
    ) -> ChapterDetail:
        self._require_valid_chapter_id(chapter_id)
        if patch.title is None and patch.markdown is None:
            raise InvalidOperationError("请至少提供需要修改的标题或正文")
        if patch.markdown is not None and not patch.markdown.strip():
            raise InvalidOperationError("章节正文不能为空")

        async with self._locks.write_lock():
            try:
                existing_markdown = self._state.read_chapter_markdown(
                    chapter_id
                )
            except FileNotFoundError as exc:
                raise ResourceNotFoundError(
                    f"章节不存在：{chapter_id}"
                ) from exc
            index = self._state.load_chapter_index()
            pos = next(
                (
                    idx
                    for idx, item in enumerate(index.chapters)
                    if item.chapter_id == chapter_id
                ),
                None,
            )
            if pos is None:
                raise ResourceNotFoundError(f"章节不存在：{chapter_id}")
            current_meta = index.chapters[pos]
            next_title = (
                patch.title if patch.title is not None else current_meta.title
            )
            next_markdown = (
                patch.markdown
                if patch.markdown is not None
                else existing_markdown
            )
            if not next_markdown.endswith("\n"):
                next_markdown = f"{next_markdown}\n"
            now = datetime.now(UTC)
            updated_meta = current_meta.model_copy(
                update={
                    "title": next_title,
                    "word_count": count_chapter_words(next_markdown),
                    "updated_at": now,
                }
            )
            next_chapters = list(index.chapters)
            next_chapters[pos] = updated_meta
            next_index = ChapterIndex(chapters=next_chapters)

            if self._history is not None:
                self._history.ensure_repo()
            self._state.commit(
                StateWrites(
                    chapter=(chapter_id, next_markdown),
                    chapter_index=next_index,
                )
            )
            if self._history is not None:
                self._history.commit(
                    "edit_chapter",
                    summary=next_title,
                    extra={"chapter": chapter_id},
                )
            return ChapterDetail(
                **updated_meta.model_dump(mode="python"),
                markdown=next_markdown,
            )

    async def delete_chapter(self, chapter_id: str) -> DeleteChapterResponse:
        self._require_valid_chapter_id(chapter_id)
        async with self._locks.write_lock():
            try:
                self._state.read_chapter_markdown(chapter_id)
            except FileNotFoundError as exc:
                raise ResourceNotFoundError(
                    f"章节不存在：{chapter_id}"
                ) from exc
            index = self._state.load_chapter_index()
            target_meta = next(
                (item for item in index.chapters if item.chapter_id == chapter_id),
                None,
            )
            if target_meta is None:
                raise ResourceNotFoundError(f"章节不存在：{chapter_id}")
            next_index = ChapterIndex(
                chapters=[
                    item
                    for item in index.chapters
                    if item.chapter_id != chapter_id
                ]
            )
            if self._history is not None:
                self._history.ensure_repo()
            self._state.commit(
                StateWrites(
                    chapter_index=next_index,
                    delete_chapter_ids=[chapter_id],
                )
            )
            if self._history is not None:
                self._history.commit(
                    "delete_chapter",
                    summary=target_meta.title,
                    extra={"chapter": chapter_id},
                )
            return DeleteChapterResponse(deleted=True, chapter_id=chapter_id)

    def export_chapters(
        self,
        chapter_ids: Sequence[str] | None = None,
    ) -> tuple[str, str, str]:
        """导出单章或合集 Markdown，返回 `(utf8_filename, ascii_fallback, content)`。"""
        with self._state.consistent_read():
            world = self._state.load_world()
            index = self._state.load_chapter_index()
            by_id = {item.chapter_id: item for item in index.chapters}

            selected_metas: list[ChapterMeta] = []
            if chapter_ids is not None:
                seen: set[str] = set()
                for raw_id in chapter_ids:
                    chapter_id = raw_id.strip()
                    if not chapter_id:
                        continue
                    self._require_valid_chapter_id(chapter_id)
                    if chapter_id in seen:
                        continue
                    seen.add(chapter_id)
                    meta = by_id.get(chapter_id)
                    if meta is None:
                        raise ResourceNotFoundError(f"章节不存在：{chapter_id}")
                    selected_metas.append(meta)
                if not selected_metas:
                    raise InvalidOperationError("请至少指定一个有效章节 ID")
            else:
                selected_metas = sorted(
                    index.chapters,
                    key=lambda item: (item.created_at, item.chapter_id),
                )
                if not selected_metas:
                    raise InvalidOperationError("当前章节库为空，无法导出")

            blocks: list[str] = []
            for meta in selected_metas:
                try:
                    content = self._state.read_chapter_markdown(
                        meta.chapter_id
                    ).strip()
                except FileNotFoundError as exc:
                    raise ResourceNotFoundError(
                        f"章节不存在：{meta.chapter_id}"
                    ) from exc
                blocks.append(content)

        combined = "\n\n---\n\n".join(blocks) + "\n"
        if len(selected_metas) == 1:
            meta = selected_metas[0]
            utf8_name = f"{_sanitize_filename(meta.title, meta.chapter_id)}.md"
            ascii_name = f"{meta.chapter_id}.md"
        else:
            world_slug = _sanitize_filename(world.meta.title, "dao_sandbox")
            utf8_name = f"{world_slug}_合集.md"
            ascii_name = "chapters_collection.md"
        return utf8_name, ascii_name, combined

    # -------------------------------------------------------------- 同步 / 流式成文
    def prepare_render(self, request: WriterRenderRequest) -> _PreparedRender:
        if len(request.scene_ids) != len(set(request.scene_ids)):
            raise InvalidOperationError("scene_ids 中存在重复场景")

        # 场景、世界、POV 与上一章必须在同一个读快照里取，避免半提交状态。
        # LLM 调用前释放锁，不阻塞读接口。
        with self._state.consistent_read():
            resolved_scene_ids, resolved_arc_id = self._resolve_render_scope(
                request
            )
            scenes = [
                load_scene_or_404(self._state, scene_id)
                for scene_id in resolved_scene_ids
            ]
            for scene in scenes:
                if scene.status != "SETTLED":
                    raise InvalidOperationError(
                        f"场景 {scene.scene_id} 尚未结算，不能进入成文"
                    )

            pov_character = self._resolve_pov(request.pov_char_id, scenes)
            world = self._state.load_world()
            all_scenes = (
                self._repo.list_scenes()
                if self._repo is not None
                else self._state.list_scenes()
            )
            arc_summary_text = self._resolve_arc_summary(
                arc_id=resolved_arc_id if request.use_arc_summary else None,
                world=world,
                all_scenes=all_scenes,
                pov_character=pov_character,
            )
            payoff_threads = self._resolve_payoff_threads(
                thread_ids=request.payoff_thread_ids,
                world=world,
                all_scenes=all_scenes,
                pov_character=pov_character,
            )

            style_instruction = (request.style_instruction or "").strip()
            previous_excerpt = ""
            if request.previous_chapter_id is not None:
                try:
                    prev_markdown = self._state.read_chapter_markdown(
                        request.previous_chapter_id
                    )
                except FileNotFoundError as exc:
                    raise ResourceNotFoundError(
                        f"上一章不存在：{request.previous_chapter_id}"
                    ) from exc
                previous_excerpt = prev_markdown.strip()[
                    -PREVIOUS_EXCERPT_MAX_CHARS:
                ].strip()

            self._assert_continuity_and_style_safe(
                world=world,
                all_scenes=all_scenes,
                pov_character=pov_character,
                previous_excerpt=previous_excerpt,
                style_instruction=style_instruction,
            )

            public_facts = self._knowledge.public_fact_phrases()
            if pov_character is None:
                reveal_phrases = [
                    *public_facts,
                    *[
                        phrase
                        for scene in scenes
                        for phrase in self._context.revealed_event_phrases(scene)
                    ],
                ]
            else:
                pov_spec_all = [
                    *self._knowledge.security_spec_for(
                        pov_character,
                        extra_entity_ids=[sc.scene_id for sc in scenes],
                    ).allowed_phrases,
                    *(
                        phrase
                        for sc in scenes
                        for phrase in self._knowledge.security_spec_for(
                            pov_character, scene=sc
                        ).allowed_phrases
                    ),
                ]
                reveal_phrases = [
                    *public_facts,
                    *pov_character.revealed_phrases,
                    *pov_spec_all,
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
                for phrase in self._context.scene_hidden_truth_phrases(scene)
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
            style_instruction=style_instruction,
            previous_excerpt=previous_excerpt,
            arc_summary=arc_summary_text,
            payoff_threads=payoff_threads,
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
        if pov_character is not None:
            for sc in scenes:
                self._knowledge.assert_observer_text_safe(
                    prompt,
                    pov_character,
                    scene=sc,
                    allowed_phrases=reveal_phrases,
                    location="作家 Prompt",
                )
        return _PreparedRender(
            request=request,
            resolved_scene_ids=resolved_scene_ids,
            resolved_arc_id=resolved_arc_id,
            world=world,
            scenes=scenes,
            pov_character=pov_character,
            prompt=prompt,
            style_instruction=style_instruction,
            reveal_phrases=reveal_phrases,
            hidden_truth_phrases=hidden_truth_phrases,
        )

    async def render(self, request: WriterRenderRequest) -> WriterPayload:
        prepared = self.prepare_render(request)
        handle: OperationHandle | None = None
        if self._usage is not None:
            handle = self._usage.start_operation(
                "writer",
                scene_id=prepared.resolved_scene_ids[0],
            )
        try:
            result = await self._gateway.complete_structured(
                [{"role": "user", "content": prepared.prompt}],
                WriterOutput,
                tier="strong",
                temperature=0.8,
                max_tokens=min(16000, max(2000, request.word_count * 3)),
                operation="writer",
                scene_id=prepared.resolved_scene_ids[0],
                character_id=(
                    prepared.pov_character.id
                    if prepared.pov_character is not None
                    else None
                ),
            )
            usage = (
                self._usage.summary_for(handle)
                if self._usage is not None and handle is not None
                else None
            )
            return await self._validate_output_and_persist(
                prepared,
                result,
                usage,
            )
        finally:
            if self._usage is not None and handle is not None:
                await self._usage.finish_operation(handle)

    async def stream_prepared(
        self,
        prepared: _PreparedRender,
    ) -> AsyncIterator[WriterEvent]:
        request = prepared.request
        handle: OperationHandle | None = None
        if self._usage is not None:
            handle = self._usage.start_operation(
                "writer",
                scene_id=prepared.resolved_scene_ids[0],
            )
        try:
            result: WriterOutput | None = None
            max_tokens = min(16000, max(2000, request.word_count * 3))
            character_id = (
                prepared.pov_character.id
                if prepared.pov_character is not None
                else None
            )
            if self._supports_streaming():
                queue: asyncio.Queue[WriterEvent | None] = asyncio.Queue()

                async def on_delta(field: str, piece: str) -> None:
                    queue.put_nowait(
                        WriterEvent(
                            "writer_delta",
                            {"field": field, "delta": piece},
                        )
                    )

                async def run_stream() -> WriterOutput:
                    try:
                        return await self._gateway.stream_structured(
                            [{"role": "user", "content": prepared.prompt}],
                            WriterOutput,
                            tier="strong",
                            temperature=0.8,
                            max_tokens=max_tokens,
                            operation="writer",
                            scene_id=prepared.resolved_scene_ids[0],
                            character_id=character_id,
                            stream_fields=("title", "markdown"),
                            on_field_delta=on_delta,
                        )
                    finally:
                        queue.put_nowait(None)

                task = asyncio.create_task(run_stream())
                try:
                    while True:
                        item = await queue.get()
                        if item is None:
                            break
                        yield item
                    result = await task
                finally:
                    if not task.done():
                        task.cancel()
            else:
                result = await self._gateway.complete_structured(
                    [{"role": "user", "content": prepared.prompt}],
                    WriterOutput,
                    tier="strong",
                    temperature=0.8,
                    max_tokens=max_tokens,
                    operation="writer",
                    scene_id=prepared.resolved_scene_ids[0],
                    character_id=character_id,
                )

            assert result is not None
            usage = (
                self._usage.summary_for(handle)
                if self._usage is not None and handle is not None
                else None
            )
            payload = await self._validate_output_and_persist(
                prepared,
                result,
                usage,
            )
        finally:
            if self._usage is not None and handle is not None:
                await self._usage.finish_operation(handle)

        yield WriterEvent("writer_done", payload.model_dump(mode="json"))

    # ------------------------------------------------------------------ 内部
    def _resolve_render_scope(
        self, request: WriterRenderRequest
    ) -> tuple[list[str], str | None]:
        if request.scene_ids:
            resolved_ids = list(request.scene_ids)
            if request.arc_id is not None:
                return resolved_ids, request.arc_id
            arc_ids = {
                sc.arc_id
                for sid in resolved_ids
                for sc in [load_scene_or_404(self._state, sid)]
                if sc.arc_id is not None
            }
            return resolved_ids, (next(iter(arc_ids)) if len(arc_ids) == 1 else None)

        assert request.arc_id is not None
        volumes = (
            self._repo.list_volumes()
            if self._repo is not None
            else list(self._state.load_volumes().volumes)
        )
        target_arc = next(
            (arc for vol in volumes for arc in vol.arcs if arc.id == request.arc_id),
            None,
        )
        if target_arc is None:
            raise ResourceNotFoundError(f"弧线不存在：{request.arc_id}")
        settled_ids = [
            sid
            for sid in target_arc.scene_ids
            if load_scene_or_404(self._state, sid).status == "SETTLED"
        ]
        if not settled_ids:
            raise InvalidOperationError(
                f"弧线「{target_arc.title}」尚无已结算场景，无法按弧线成书"
            )
        return settled_ids, target_arc.id

    def _resolve_arc_summary(
        self,
        *,
        arc_id: str | None,
        world: World,
        all_scenes: Sequence[Scene],
        pov_character: Character | None,
    ) -> str:
        if arc_id is None:
            return ""
        summaries = (
            self._repo.list_summaries_for_arc(arc_id)
            if self._repo is not None
            else [
                node
                for node in self._state.list_summaries()
                if node.arc_id == arc_id
            ]
        )
        if not summaries:
            return ""
        latest = sorted(summaries, key=lambda n: (n.day_end, n.day_start))[-1]
        content = latest.content.strip()
        if not content:
            return ""
        try:
            self._assert_continuity_and_style_safe(
                world=world,
                all_scenes=all_scenes,
                pov_character=pov_character,
                previous_excerpt=content,
                style_instruction="",
            )
        except InvalidOperationError:
            return ""
        return content

    def _resolve_payoff_threads(
        self,
        *,
        thread_ids: Sequence[str],
        world: World,
        all_scenes: Sequence[Scene],
        pov_character: Character | None,
    ) -> list[dict[str, str]]:
        if not thread_ids:
            return []
        resolved: list[dict[str, str]] = []
        for tid in thread_ids:
            try:
                thr = (
                    self._repo.get_thread(tid)
                    if self._repo is not None
                    else self._state.load_thread(tid)
                )
            except FileNotFoundError as exc:
                raise ResourceNotFoundError(f"伏笔不存在：{tid}") from exc
            if pov_character is not None and thr.secrecy_fact_id is not None:
                try:
                    fact = (
                        self._repo.get_fact(thr.secrecy_fact_id)
                        if self._repo is not None
                        else self._state.load_fact(thr.secrecy_fact_id)
                    )
                except FileNotFoundError:
                    fact = None
                if fact is not None and not self._knowledge.knows(
                    pov_character.id, fact
                ):
                    raise InvalidOperationError(
                        f"伏笔「{thr.title}」关联当前 POV 不可知的秘密事实，"
                        "请切换全知 POV 或移除该伏笔"
                    )
            probe_text = f"{thr.title} {thr.description or ''}".strip()
            try:
                self._assert_continuity_and_style_safe(
                    world=world,
                    all_scenes=all_scenes,
                    pov_character=pov_character,
                    previous_excerpt=probe_text,
                    style_instruction="",
                )
            except InvalidOperationError as exc:
                raise InvalidOperationError(
                    f"伏笔「{thr.title}」包含当前 POV 不可知的信息，"
                    "请改用全知视角或移除"
                ) from exc
            resolved.append(
                {
                    "id": thr.id,
                    "title": thr.title,
                    "description": thr.description or "",
                    "status": thr.status,
                }
            )
        return resolved

    def _supports_streaming(self) -> bool:
        return callable(getattr(self._gateway, "stream_structured", None))

    def _assert_continuity_and_style_safe(
        self,
        *,
        world: World,
        all_scenes: Sequence[Scene],
        pov_character: Character | None,
        previous_excerpt: str,
        style_instruction: str,
    ) -> None:
        checks: list[tuple[str, str]] = []
        if previous_excerpt:
            checks.append(("previous_excerpt", previous_excerpt))
        if style_instruction:
            checks.append(("style_instruction", style_instruction))
        if not checks:
            return

        public_facts = self._knowledge.public_fact_phrases()
        for kind, text in checks:
            try:
                if pov_character is None:
                    hidden_truth = [
                        phrase
                        for scene in all_scenes
                        for phrase in self._context.scene_hidden_truth_phrases(
                            scene
                        )
                    ]
                    revealed = [
                        *public_facts,
                        *[
                            phrase
                            for scene in all_scenes
                            for phrase in self._context.revealed_event_phrases(
                                scene
                            )
                        ],
                    ]
                    self._context.assert_text_safe(
                        text,
                        world,
                        allowed_phrases=revealed,
                        extra_secret_phrases=hidden_truth,
                        location=(
                            "上一章结尾"
                            if kind == "previous_excerpt"
                            else "文风指令"
                        ),
                    )
                else:
                    pov_allowed: list[str] = [
                        *public_facts,
                        *pov_character.revealed_phrases,
                        *self._knowledge.security_spec_for(
                            pov_character
                        ).allowed_phrases,
                    ]
                    for scene in all_scenes:
                        if pov_character.id in scene.participants:
                            pov_allowed.extend(
                                self._context.revealed_opportunity_phrases(
                                    scene,
                                    character_id=pov_character.id,
                                    include_details=True,
                                )
                            )
                            pov_allowed.extend(
                                self._context.revealed_event_phrases(
                                    scene,
                                    character_id=pov_character.id,
                                )
                            )
                        else:
                            pov_allowed.extend(
                                self._context.revealed_opportunity_phrases(
                                    scene,
                                    broadcast_only=True,
                                    include_details=True,
                                )
                            )
                            pov_allowed.extend(
                                self._context.revealed_event_phrases(
                                    scene,
                                    broadcast_only=True,
                                )
                            )
                    known = self._context.character_known_phrases(pov_character)
                    if not all_scenes:
                        self._context.assert_agent_output_safe(
                            text,
                            world,
                            None,
                            allowed_phrases=pov_allowed,
                            known_phrases=known,
                            location=(
                                "上一章结尾"
                                if kind == "previous_excerpt"
                                else "文风指令"
                            ),
                        )
                    else:
                        for scene in all_scenes:
                            self._context.assert_agent_output_safe(
                                text,
                                world,
                                scene,
                                allowed_phrases=pov_allowed,
                                forbidden_private_thoughts=(
                                    self._context.other_private_thoughts(
                                        scene,
                                        exclude_character_id=pov_character.id,
                                    )
                                ),
                                known_phrases=known,
                                location=(
                                    "上一章结尾"
                                    if kind == "previous_excerpt"
                                    else "文风指令"
                                ),
                            )
                            self._knowledge.assert_observer_text_safe(
                                text,
                                pov_character,
                                scene=scene,
                                allowed_phrases=pov_allowed,
                                location=(
                                    "上一章结尾"
                                    if kind == "previous_excerpt"
                                    else "文风指令"
                                ),
                            )
            except ContextIsolationError as exc:
                if kind == "previous_excerpt":
                    raise InvalidOperationError(
                        "上一章结尾包含当前 POV 不可知的信息，"
                        "请先精修上一章或取消跨章衔接"
                    ) from exc
                raise InvalidOperationError(
                    "文风指令包含当前 POV 不可知的秘密或他人内心，请修改后重试"
                ) from exc

    async def _validate_output_and_persist(
        self,
        prepared: _PreparedRender,
        result: WriterOutput,
        usage: UsageSummary | None,
    ) -> WriterPayload:
        for label, text in (
            ("作家标题", result.title),
            ("作家正文", result.markdown),
        ):
            self._context.assert_text_safe(
                text,
                prepared.world,
                allowed_phrases=prepared.reveal_phrases,
                extra_secret_phrases=prepared.hidden_truth_phrases,
                location=label,
            )
            if prepared.pov_character is not None:
                for scene in prepared.scenes:
                    self._context.assert_agent_output_safe(
                        text,
                        prepared.world,
                        scene,
                        allowed_phrases=[
                            *prepared.reveal_phrases,
                            *self._context.revealed_opportunity_phrases(
                                scene,
                                character_id=prepared.pov_character.id,
                                include_details=True,
                            ),
                        ],
                        forbidden_private_thoughts=(
                            self._context.other_private_thoughts(
                                scene,
                                exclude_character_id=prepared.pov_character.id,
                            )
                        ),
                        known_phrases=self._context.character_known_phrases(
                            prepared.pov_character
                        ),
                        location=label,
                    )
                    self._knowledge.assert_observer_text_safe(
                        text,
                        prepared.pov_character,
                        scene=scene,
                        allowed_phrases=prepared.reveal_phrases,
                        location=label,
                    )

        body = result.markdown.strip()
        if body.startswith(f"# {result.title}"):
            markdown = f"{body}\n"
        else:
            markdown = f"# {result.title}\n\n{body}\n"

        chapter_id = f"chapter_{uuid.uuid4().hex[:8]}"
        now = datetime.now(UTC)
        meta = ChapterMeta(
            chapter_id=chapter_id,
            title=result.title,
            scene_ids=list(prepared.resolved_scene_ids),
            arc_id=prepared.resolved_arc_id,
            pov_char_id=prepared.request.pov_char_id,
            style_instruction=prepared.style_instruction,
            previous_chapter_id=prepared.request.previous_chapter_id,
            word_count=count_chapter_words(markdown),
            created_at=now,
            updated_at=now,
        )

        async with self._locks.write_lock():
            index = self._state.load_chapter_index()
            next_index = ChapterIndex(chapters=[*index.chapters, meta])
            if self._history is not None:
                self._history.ensure_repo()
            self._state.commit(
                StateWrites(
                    chapter=(chapter_id, markdown),
                    chapter_index=next_index,
                )
            )
            if self._history is not None:
                self._history.commit(
                    "write_chapter",
                    summary=result.title,
                    scene_id=prepared.resolved_scene_ids[0],
                    day=prepared.world.clock.current_day,
                    extra={"chapter": chapter_id},
                )

        path = self._state.chapter_path(chapter_id)
        return WriterPayload(
            chapter_id=chapter_id,
            title=result.title,
            markdown=markdown,
            path=str(path),
            chapter=meta,
            usage=usage,
        )

    @staticmethod
    def _require_valid_chapter_id(chapter_id: str) -> None:
        if not CHAPTER_ID_RE.fullmatch(chapter_id):
            raise InvalidOperationError(f"非法章节 ID：{chapter_id!r}")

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


def _sanitize_filename(raw: str, fallback: str) -> str:
    cleaned = _UNSAFE_FILENAME_RE.sub("_", raw.strip()).strip(" ._")
    return cleaned[:80] if cleaned else fallback
