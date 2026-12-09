"""Lorebook：确定性子串匹配、角色/裁判语料与写入时安检。"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from app.core.world_repository import WorldRepository
    from app.services.knowledge_service import KnowledgeService

from app.core.context_builder import ContextBuilder, ContextIsolationError
from app.core.secret_text import contains_secret, entry_match_surfaces
from app.core.state_manager import StateManager
from app.schemas.character import Character
from app.schemas.lore import (
    Lorebook,
    LoreEntry,
    LoreEntryDraft,
    LorePreviewResult,
)
from app.schemas.scene import Scene
from app.schemas.world import World
from app.services.errors import InvalidOperationError, ResourceNotFoundError

MAX_ENTRIES = 8
MAX_CHARS = 2000
CONTENT_LIMIT = 4000


class LoreService:
    def __init__(
        self,
        *,
        state: StateManager,
        context: ContextBuilder,
        repo: WorldRepository | None = None,
        knowledge: KnowledgeService | None = None,
    ) -> None:
        self._state = state
        self._context = context
        self._repo = repo
        self._knowledge = knowledge

    # ------------------------------------------------------------------ 匹配
    @staticmethod
    def select_entries(
        entries: Sequence[LoreEntry],
        corpus: str,
        *,
        allow_referee_only: bool,
        max_entries: int = MAX_ENTRIES,
        max_chars: int = MAX_CHARS,
    ) -> list[LoreEntry]:
        lowered = corpus.lower()
        candidates = [
            entry
            for entry in entries
            if entry.enabled
            and (entry.visibility == "public" or allow_referee_only)
        ]
        matched = [
            entry
            for entry in candidates
            if any(keyword.lower() in lowered for keyword in entry.keywords)
        ]
        matched.sort(key=lambda entry: (-entry.priority, entry.id))
        selected: list[LoreEntry] = []
        used_chars = 0
        for entry in matched:
            cost = len(entry.title) + len(entry.content)
            if len(selected) >= max_entries:
                break
            # 第一条即使超预算也保留，保证至少有一条命中。
            if selected and used_chars + cost > max_chars:
                continue
            selected.append(entry)
            used_chars += cost
        return selected

    def match(
        self,
        corpus: str,
        *,
        allow_referee_only: bool,
    ) -> list[LoreEntry]:
        return self.select_entries(
            self._state.load_lorebook().entries,
            corpus,
            allow_referee_only=allow_referee_only,
        )

    # ------------------------------------------------------------------ 语料
    def corpus_for_character(
        self,
        world: World,
        character: Character,
        scene: Scene,
    ) -> str:
        """角色侧语料：绝不含 hidden_truth / 隐藏机缘 / 秘密关键词。"""
        return "\n".join(
            [
                scene.location,
                scene.initial_conflict,
                scene.override_rules or "",
                _state_text(scene.local_state),
                *[clock.name for clock in scene.ticking_clocks],
                self._context.format_visible_history(character, scene),
                character.location,
                character.cognitive_card.subjective_worldview,
                character.cognitive_card.current_goal,
                *character.inventory,
                *character.private_memory[-3:],
                *[
                    rumor.content
                    for rumor in self._context.active_public_rumors(world)
                ],
                world.meta.tone,
                world.meta.theme,
            ]
        )

    def corpus_for_referee(
        self,
        world: World,
        scene: Scene,
        characters: Mapping[str, Character],
    ) -> str:
        return "\n".join(
            [
                world.world_rules,
                scene.override_rules or "",
                scene.hidden_truth or "",
                _state_text(scene.local_state),
                *[clock.name for clock in scene.ticking_clocks],
                *[
                    f"{item.name} {item.trigger_condition} {item.reward}"
                    for item in scene.hidden_opportunities
                ],
                self._context.format_referee_history(scene),
                *[
                    f"{character_id} {character.status.hp} "
                    f"{' '.join(character.inventory)}"
                    for character_id, character in characters.items()
                ],
            ]
        )

    def corpus_for_reflection(
        self,
        world: World,
        character: Character,
        scene: Scene,
    ) -> str:
        return "\n".join(
            [
                self._context.format_visible_history(character, scene),
                character.immutable_core.name,
                character.immutable_core.origin,
                character.immutable_core.core_obsession,
                character.evolving_profile.identity,
                character.evolving_profile.temperament,
                *character.evolving_profile.abilities,
                *character.evolving_profile.traits,
                character.cognitive_card.subjective_worldview,
                character.cognitive_card.current_goal,
                character.progression.tier,
                character.progression.bottleneck.requirement,
                *[
                    relation.impression
                    for relation in character.relationships.values()
                ],
                scene.location,
                scene.initial_conflict,
                world.meta.tone,
                world.meta.theme,
            ]
        )

    def corpus_for_daily(
        self,
        world: World,
        character: Character,
    ) -> str:
        return "\n".join(
            [
                character.location,
                character.status.hp,
                *character.status.debuffs,
                *character.inventory,
                character.progression.tier,
                character.progression.bottleneck.requirement,
                character.cognitive_card.subjective_worldview,
                character.cognitive_card.current_goal,
                *character.private_memory[-3:],
                *[
                    rumor.content
                    for rumor in self._context.active_public_rumors(world)
                ],
                world.world_rules,
                world.meta.tone,
                world.meta.theme,
            ]
        )

    def corpus_for_aftermath_summary(
        self,
        world: World,
        scene: Scene,
    ) -> str:
        return "\n".join(
            [
                world.meta.tone,
                world.meta.theme,
                scene.location,
                scene.initial_conflict,
                scene.hidden_truth or "",
                self._context.format_referee_history(scene),
                *[clock.name for clock in scene.ticking_clocks],
            ]
        )

    def corpus_for_aftermath_rumors(
        self,
        world: World,
        scene: Scene,
    ) -> str:
        return "\n".join(
            [
                world.meta.tone,
                world.meta.theme,
                scene.location,
                scene.initial_conflict,
                self._context.format_public_history(scene),
                *[
                    rumor.content
                    for rumor in self._context.active_public_rumors(world)
                ],
            ]
        )

    def corpus_for_writer(
        self,
        world: World,
        scenes_text: str,
        public_rumors: Iterable[str],
    ) -> str:
        return "\n".join(
            [
                world.meta.tone,
                world.meta.theme,
                scenes_text,
                *public_rumors,
            ]
        )

    def select_for_character(
        self,
        world: World,
        character: Character,
        scene: Scene,
    ) -> list[LoreEntry]:
        return self._filter_character_entries(
            world,
            self.match(
                self.corpus_for_character(world, character, scene),
                allow_referee_only=False,
            ),
            character=character,
            scene=scene,
        )

    def select_for_referee(
        self,
        world: World,
        scene: Scene,
        characters: Mapping[str, Character],
    ) -> list[LoreEntry]:
        return self.match(
            self.corpus_for_referee(world, scene, characters),
            allow_referee_only=True,
        )

    def select_for_reflection(
        self,
        world: World,
        character: Character,
        scene: Scene,
    ) -> list[LoreEntry]:
        return self._filter_character_entries(
            world,
            self.match(
                self.corpus_for_reflection(world, character, scene),
                allow_referee_only=False,
            ),
            character=character,
            scene=scene,
        )

    def select_for_daily(
        self,
        world: World,
        character: Character,
    ) -> list[LoreEntry]:
        return self._filter_character_entries(
            world,
            self.match(
                self.corpus_for_daily(world, character),
                allow_referee_only=False,
            ),
            character=character,
        )

    def select_for_aftermath_summary(
        self,
        world: World,
        scene: Scene,
    ) -> list[LoreEntry]:
        return self.match(
            self.corpus_for_aftermath_summary(world, scene),
            allow_referee_only=True,
        )

    def select_for_aftermath_rumors(
        self,
        world: World,
        scene: Scene,
    ) -> list[LoreEntry]:
        return self._filter_character_entries(
            world,
            self.match(
                self.corpus_for_aftermath_rumors(world, scene),
                allow_referee_only=False,
            ),
            scene=scene,
        )

    def select_for_writer(
        self,
        world: World,
        scenes_text: str,
        public_rumors: Iterable[str],
    ) -> list[LoreEntry]:
        return self._filter_character_entries(
            world,
            self.match(
                self.corpus_for_writer(world, scenes_text, public_rumors),
                allow_referee_only=False,
            ),
        )

    # ------------------------------------------------------------------ 写入安检
    def validate_entries(
        self,
        world: World,
        scenes: Sequence[Scene],
        entries: Sequence[LoreEntry],
        prior_public_rumors: Sequence[str] = (),
        *,
        knowledge: KnowledgeService | None = None,
    ) -> None:
        """公共词条复用公开传闻级安检；referee_only 仍禁止他人内心。"""
        self.validate_with_context(
            self._context,
            world,
            scenes,
            entries,
            prior_public_rumors,
            knowledge=knowledge or self._knowledge,
        )

    @staticmethod
    def validate_with_context(
        context: ContextBuilder,
        world: World,
        scenes: Sequence[Scene],
        entries: Sequence[LoreEntry],
        prior_public_rumors: Sequence[str] = (),
        *,
        knowledge: KnowledgeService | None = None,
    ) -> None:
        """与写入路径完全一致的词条安检，供模板导入/激活与时光机恢复复用。"""
        del world
        scene_list = list(scenes)
        public_facts = (
            knowledge.public_fact_phrases() if knowledge is not None else []
        )
        private_thoughts = [
            thought
            for scene in scene_list
            for thought in context.other_private_thoughts(scene)
        ]
        allowed_names = context.public_rumor_allowlist(
            scene_list,
            prior_public_rumors,
        )
        allowed_details = [
            *[
                phrase
                for scene in scene_list
                for phrase in context.revealed_opportunity_phrases(
                    scene,
                    broadcast_only=True,
                    include_details=True,
                )
            ],
            *[
                phrase
                for scene in scene_list
                for phrase in context.revealed_event_phrases(
                    scene,
                    broadcast_only=True,
                )
            ],
        ]
        for entry in entries:
            if len(entry.content) > CONTENT_LIMIT:
                raise InvalidOperationError(
                    f"词条 {entry.id} 内容超过 {CONTENT_LIMIT} 字符"
                )
            if entry.visibility == "referee_only":
                LoreService._reject_private_thoughts(
                    entry,
                    private_thoughts,
                )
                continue
            # 逐字段 + 拼接面（无分隔/带分隔）都要检查，避免把一个秘密
            # 拆到 keyword 与 content 后绕过子串匹配。
            for label, text in entry_match_surfaces(
                entry.title,
                entry.keywords,
                entry.content,
            ):
                location = f"Lorebook 词条 {entry.id} 的 {label}"
                try:
                    context.assert_no_world_secret(
                        text,
                        scene_list,
                        allowed_phrases=allowed_names,
                        allowed_truth_phrases=public_facts,
                        forbidden_private_thoughts=private_thoughts,
                        location=location,
                    )
                    context.assert_no_hidden_opportunity_details(
                        text,
                        scene_list,
                        allowed_phrases=allowed_details,
                        location=location,
                    )
                    if knowledge is not None:
                        knowledge.assert_observer_text_safe(
                            text,
                            None,
                            allowed_phrases=[
                                *allowed_names,
                                *allowed_details,
                                *public_facts,
                            ],
                            include_all_non_public=True,
                            location=location,
                        )
                except ContextIsolationError as exc:
                    raise InvalidOperationError(
                        f"公共词条 {entry.id} 的 {label} 包含未公开的秘密或"
                        "他人内心；如为已知设定，请先通过公开传闻或 "
                        "inject.reveal_phrases 揭示"
                    ) from exc

    @staticmethod
    def _reject_private_thoughts(
        entry: LoreEntry,
        private_thoughts: Sequence[str],
    ) -> None:
        # 裁判模板会渲染 `- 【{{ entry.title }}】{{ entry.content }}`，
        # 因此 title 与 keywords 同样是泄露面；拼接面也要检查。
        surfaces = entry_match_surfaces(
            entry.title,
            entry.keywords,
            entry.content,
        )
        for thought in private_thoughts:
            for label, text in surfaces:
                if contains_secret(text, thought):
                    raise InvalidOperationError(
                        f"referee_only 词条 {entry.id} 的 {label} "
                        "不得包含其他角色的内心独白"
                    )

    # ------------------------------------------------------------------ CRUD
    def create_entry(self, draft: LoreEntryDraft) -> LoreEntry:
        world = self._state.load_world()
        scenes = self._state.list_scenes()
        book = self._state.load_lorebook()
        entry_id = draft.id or self._new_id()
        if book.by_id(entry_id) is not None:
            raise InvalidOperationError(f"词条 ID 已存在：{entry_id}")
        entry = self._build_entry(draft, entry_id, world)
        next_book = Lorebook(entries=[*book.entries, entry])
        self.validate_entries(
            world,
            scenes,
            next_book.entries,
            self._prior_rumors(world),
        )
        self._state.save_lorebook(next_book)
        return entry

    def update_entry(self, entry_id: str, draft: LoreEntryDraft) -> LoreEntry:
        world = self._state.load_world()
        scenes = self._state.list_scenes()
        book = self._state.load_lorebook()
        existing = book.by_id(entry_id)
        if existing is None:
            raise ResourceNotFoundError(f"词条不存在：{entry_id}")
        entry = self._build_entry(
            draft,
            entry_id,
            world,
            created_day=existing.created_day,
        )
        next_book = Lorebook(
            entries=[
                entry if item.id == entry_id else item
                for item in book.entries
            ]
        )
        self.validate_entries(
            world,
            scenes,
            next_book.entries,
            self._prior_rumors(world),
        )
        self._state.save_lorebook(next_book)
        return entry

    def delete_entry(self, entry_id: str) -> None:
        book = self._state.load_lorebook()
        if book.by_id(entry_id) is None:
            raise ResourceNotFoundError(f"词条不存在：{entry_id}")
        self._state.save_lorebook(
            Lorebook(entries=[item for item in book.entries if item.id != entry_id])
        )

    def replace_book(self, book: Lorebook) -> Lorebook:
        world = self._state.load_world()
        scenes = self._state.list_scenes()
        self.validate_entries(
            world,
            scenes,
            book.entries,
            self._prior_rumors(world),
        )
        self._state.save_lorebook(book)
        return book

    def preview(
        self,
        corpus: str,
        *,
        allow_referee_only: bool,
    ) -> LorePreviewResult:
        entries = self._state.load_lorebook().entries
        selected = self.select_entries(
            entries,
            corpus,
            allow_referee_only=allow_referee_only,
        )
        matched = [
            entry
            for entry in entries
            if entry.enabled
            and (entry.visibility == "public" or allow_referee_only)
            and any(keyword.lower() in corpus.lower() for keyword in entry.keywords)
        ]
        total_chars = sum(
            len(entry.title) + len(entry.content) for entry in selected
        )
        return LorePreviewResult(
            entries=selected,
            total_chars=total_chars,
            truncated=len(matched) > len(selected),
            corpus_chars=len(corpus),
        )

    # ------------------------------------------------------------------ 内部
    def _all_known_scenes(self, scene: Scene | None = None) -> list[Scene]:
        scenes = (
            self._repo.list_scenes()
            if self._repo is not None
            else self._state.list_scenes()
        )
        if scene is not None and all(
            item.scene_id != scene.scene_id for item in scenes
        ):
            scenes.append(scene)
        return scenes

    def _filter_character_entries(
        self,
        world: World,
        entries: Sequence[LoreEntry],
        *,
        character: Character | None = None,
        scene: Scene | None = None,
    ) -> list[LoreEntry]:
        """所有角色侧 / 公开侧注入统一走这里。

        `scenes` 始终取全部场景（可补入尚未落盘的新场景），避免只看当前
        场景而漏掉跨场景的 hidden_truth / 机缘 name/trigger/reward。
        """
        if not entries:
            return []
        scenes = self._all_known_scenes(scene)
        forbidden = [
            thought
            for item in scenes
            for thought in self._context.other_private_thoughts(
                item,
                exclude_character_id=(
                    character.id if character is not None else None
                ),
            )
        ]
        extra_allowed = (
            self._knowledge.security_spec_for(character, scene=scene).allowed_phrases
            if self._knowledge is not None
            else ()
        )
        return self._context.filter_character_lore_entries(
            world,
            character,
            scenes,
            entries,
            forbidden_private_thoughts=forbidden,
            extra_allowed_phrases=extra_allowed,
        )

    def _build_entry(
        self,
        draft: LoreEntryDraft,
        entry_id: str,
        world: World,
        *,
        created_day: int | None = None,
    ) -> LoreEntry:
        return LoreEntry(
            id=entry_id,
            title=draft.title,
            keywords=draft.keywords,
            content=draft.content,
            priority=draft.priority,
            enabled=draft.enabled,
            visibility=draft.visibility,
            tags=draft.tags,
            created_day=(
                draft.created_day
                if draft.created_day is not None
                else (created_day or world.clock.current_day)
            ),
            updated_at=datetime.now(UTC),
        )

    @staticmethod
    def _prior_rumors(world: World) -> list[str]:
        return [
            rumor.content for rumor in world.macro_state.public_rumors
        ]

    @staticmethod
    def _new_id() -> str:
        return f"lore_{uuid.uuid4().hex[:12]}"


def _state_text(local_state: Mapping[str, Any]) -> str:
    return "\n".join(
        f"{key}: {_state_value(value)}"
        for key, value in local_state.items()
    )


def _state_value(value: Any) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False)
