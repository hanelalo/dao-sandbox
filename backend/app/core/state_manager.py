"""本地 JSON 存档的唯一读写入口：原子落盘、快照与事务提交。"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import tempfile
import threading
import uuid
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any, Literal

from pydantic import ValidationError

from app.config import (
    APP_VERSION,
    FIXTURES_DIR,
    SCHEMA_VERSION,
    get_settings,
)
from app.core.avatar_utils import (
    AVATAR_FILE_RE,
    detect_avatar_format,
    validate_avatar_filename_and_bytes,
)
from app.schemas.chapter import (
    ChapterIndex,
    ChapterMeta,
    count_chapter_words,
    extract_chapter_title,
)
from app.schemas.character import Character, CharacterVisual
from app.schemas.common import (
    CHAPTER_ID_RE,
    CHARACTER_ID_RE,
    COMMITMENT_ID_RE,
    FACT_ID_RE,
    FACTION_ID_RE,
    ITEM_ID_RE,
    LOCATION_ID_RE,
    PROMPT_NAME_RE,
    PROPOSAL_ID_RE,
    SCENE_ID_RE,
    SUMMARY_ID_RE,
    TEMPLATE_ID_RE,
    THREAD_ID_RE,
)
from app.schemas.entities import Faction, Item, Location, PowerSystem
from app.schemas.events import EventChunk, SummaryNode, WorldEvent
from app.schemas.knowledge import Fact
from app.schemas.lore import Lorebook
from app.schemas.manifest import DataManifest, parse_version
from app.schemas.narrative import Commitment, Thread, VolumeLibrary
from app.schemas.preset import ScenePresetLibrary
from app.schemas.proposals import Proposal
from app.schemas.scene import Scene
from app.schemas.timeline import Timeline
from app.schemas.usage import UsageLedger
from app.schemas.world import World

if TYPE_CHECKING:
    from app.core.world_repository import WorldRepository

logger = logging.getLogger(__name__)

_LEGACY_SCHEMA_HINT = (
    "若存档来自旧版 schema（世界 / 场景生命周期重构前），"
    "请先备份 backend/data/，再按 README 的重置流程恢复初始剧本。"
)

_STORY_SINGLE_FILES = frozenset(
    {
        "manifest.json",
        "world.json",
        "power_system.json",
        "timeline.json",
        "lorebook.json",
        "scene_presets.json",
    }
)
_STORY_DIRS = frozenset(
    {
        "characters",
        "scenes",
        "chapters",
        "locations",
        "factions",
        "items",
        "facts",
        "events",
        "summaries",
        "proposals",
    }
)
_EVENT_CHUNK_RE = re.compile(r"^chunk_(\d{6})$")
_PROMPT_HISTORY_DIR = ".history"
_TEMPLATE_STAGING_PREFIX = ".staging_"
_TEMPLATE_TRASH_PREFIX = ".trash_"

# 同一进程内按目标路径串行化写入；RLock 允许 create_scene -> save_scene 重入。
_PATH_LOCKS: dict[Path, threading.RLock] = {}
_PATH_LOCKS_GUARD = threading.Lock()


def _path_lock(path: Path) -> threading.RLock:
    key = path.resolve()
    with _PATH_LOCKS_GUARD:
        lock = _PATH_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _PATH_LOCKS[key] = lock
        return lock


def _fsync_directory(directory: Path) -> None:
    """尽量把目录项刷盘，提升 os.replace 后断电场景的持久性。"""
    if os.name != "posix":
        return
    try:
        descriptor = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(descriptor)
    except OSError:
        pass
    finally:
        os.close(descriptor)


class StateError(RuntimeError):
    """存档损坏、Schema 不合法或文件名与实体 ID 不一致。"""


@dataclass(frozen=True)
class StateWrites:
    """一次业务操作需要一起落盘的全部文件。

    `commit()` 会把它们作为一个事务写入：先备份原文件，再逐文件原子替换，
    最后写 COMMITTED 标记。进程若在中途崩溃，下次 `StateManager` 初始化时
    会回滚到事务开始前的状态，避免“角色已更新但场景未更新”的半提交。
    """

    world: World | None = None
    power_system: PowerSystem | None = None
    timeline: Timeline | None = None
    characters: Sequence[Character] = ()
    delete_character_ids: Sequence[str] = ()
    locations: Sequence[Location] = ()
    delete_location_ids: Sequence[str] = ()
    factions: Sequence[Faction] = ()
    delete_faction_ids: Sequence[str] = ()
    items: Sequence[Item] = ()
    delete_item_ids: Sequence[str] = ()
    facts: Sequence[Fact] = ()
    delete_fact_ids: Sequence[str] = ()
    event_chunks: Sequence[EventChunk] = ()
    summaries: Sequence[SummaryNode] = ()
    delete_summary_ids: Sequence[str] = ()
    proposals: Sequence[Proposal] = ()
    delete_proposal_ids: Sequence[str] = ()
    volumes: VolumeLibrary | None = None
    commitments: Sequence[Commitment] = ()
    delete_commitment_ids: Sequence[str] = ()
    threads: Sequence[Thread] = ()
    delete_thread_ids: Sequence[str] = ()
    scene: Scene | None = None
    scenes: Sequence[Scene] = ()
    scene_presets: ScenePresetLibrary | None = None
    chapter: tuple[str, str] | None = None
    chapter_index: ChapterIndex | None = None
    delete_chapter_ids: Sequence[str] = ()
    binary_writes: Sequence[tuple[str, bytes]] = ()
    delete_relative_paths: Sequence[str] = ()
    allow_immutable_core_change: bool = False
    skip_integrity_check: bool = False


@dataclass(frozen=True)
class _PendingWrite:
    path: Path
    kind: Literal["json", "text", "bytes"]
    payload: Mapping[str, Any] | str | bytes


class StateManager:
    """只允许该类读写 data/ 目录。"""

    def __init__(self, data_dir: Path | str | None = None) -> None:
        self.data_dir = (
            Path(data_dir).expanduser().resolve()
            if data_dir is not None
            else get_settings().data_dir
        )
        self.characters_dir = self.data_dir / "characters"
        self.scenes_dir = self.data_dir / "scenes"
        self.chapters_dir = self.data_dir / "chapters"
        self.locations_dir = self.data_dir / "locations"
        self.factions_dir = self.data_dir / "factions"
        self.items_dir = self.data_dir / "items"
        self.facts_dir = self.data_dir / "facts"
        self.events_dir = self.data_dir / "events"
        self.summaries_dir = self.data_dir / "summaries"
        self.proposals_dir = self.data_dir / "proposals"
        self.narrative_dir = self.data_dir / "narrative"
        self.commitments_dir = self.narrative_dir / "commitments"
        self.threads_dir = self.narrative_dir / "threads"
        self.cache_dir = self.data_dir / ".cache"
        self.assets_dir = self.data_dir / "assets"
        self.avatars_dir = self.assets_dir / "avatars"
        self.snapshots_dir = self.data_dir / "snapshots"
        self.prompts_dir = self.data_dir / "prompts"
        self.prompt_history_dir = self.prompts_dir / _PROMPT_HISTORY_DIR
        self.templates_dir = self.data_dir / "templates"
        self.exports_dir = self.data_dir / "exports"
        self.backups_dir = self.data_dir / "backups"
        self.imports_dir = self.data_dir / "imports"
        # 事务 journal：每次多文件提交一个子目录，成功后删除。
        self.transactions_dir = self.data_dir / ".transactions"
        # 读快照与写事务共用的短锁。它在同步落盘阶段持有，不跨越 LLM await。
        self._commit_lock = threading.RLock()
        self._repository: WorldRepository | None = None
        self._recover_pending_transactions()

    def attach_repository(self, repository: WorldRepository | None) -> None:
        with self._commit_lock:
            self._repository = repository

    # ------------------------------------------------------------------ 路径
    @property
    def world_path(self) -> Path:
        return self.data_dir / "world.json"

    @property
    def power_system_path(self) -> Path:
        return self.data_dir / "power_system.json"

    @property
    def timeline_path(self) -> Path:
        return self.data_dir / "timeline.json"

    @property
    def manifest_path(self) -> Path:
        return self.data_dir / "manifest.json"

    @property
    def lorebook_path(self) -> Path:
        return self.data_dir / "lorebook.json"

    @property
    def scene_presets_path(self) -> Path:
        return self.data_dir / "scene_presets.json"

    @property
    def usage_path(self) -> Path:
        return self.data_dir / "usage.json"

    def character_path(self, character_id: str) -> Path:
        self._require_character_id(character_id)
        return self.characters_dir / f"{character_id}.json"

    def scene_path(self, scene_id: str) -> Path:
        self._require_scene_id(scene_id)
        return self.scenes_dir / f"{scene_id}.json"

    def chapter_path(self, chapter_id: str) -> Path:
        self._require_chapter_id(chapter_id)
        return self.chapters_dir / f"{chapter_id}.md"

    def location_path(self, location_id: str) -> Path:
        self._require_location_id(location_id)
        return self.locations_dir / f"{location_id}.json"

    def faction_path(self, faction_id: str) -> Path:
        self._require_faction_id(faction_id)
        return self.factions_dir / f"{faction_id}.json"

    def item_path(self, item_id: str) -> Path:
        self._require_item_id(item_id)
        return self.items_dir / f"{item_id}.json"

    def fact_path(self, fact_id: str) -> Path:
        self._require_fact_id(fact_id)
        return self.facts_dir / f"{fact_id}.json"

    def event_chunk_path(self, chunk_index: int) -> Path:
        if chunk_index < 1:
            raise ValueError(f"非法事件分块索引：{chunk_index!r}")
        return self.events_dir / f"chunk_{chunk_index:06d}.json"

    def summary_path(self, summary_id: str) -> Path:
        self._require_summary_id(summary_id)
        return self.summaries_dir / f"{summary_id}.json"

    def proposal_path(self, proposal_id: str) -> Path:
        self._require_proposal_id(proposal_id)
        return self.proposals_dir / f"{proposal_id}.json"

    @property
    def volumes_path(self) -> Path:
        return self.narrative_dir / "volumes.json"

    def commitment_path(self, commitment_id: str) -> Path:
        self._require_commitment_id(commitment_id)
        return self.commitments_dir / f"{commitment_id}.json"

    def thread_path(self, thread_id: str) -> Path:
        self._require_thread_id(thread_id)
        return self.threads_dir / f"{thread_id}.json"

    @property
    def chapter_index_path(self) -> Path:
        return self.chapters_dir / "index.json"

    # ------------------------------------------------------------------ 世界
    def load_world(self) -> World:
        with self._commit_lock:
            return self._load_world_unlocked()

    def _load_world_unlocked(self) -> World:
        payload = self._read_json(self.world_path)
        try:
            return World.model_validate(payload)
        except ValidationError as exc:
            raise StateError(
                f"世界存档校验失败：{self.world_path}\n{exc}\n"
                f"{_LEGACY_SCHEMA_HINT}"
            ) from exc

    def save_world(self, world: World) -> None:
        with self._commit_lock:
            self._atomic_write_json(self.world_path, world.model_dump(mode="json"))
            self._touch_manifest_best_effort()
            if self._repository is not None:
                self._repository.update_world(world)

    # -------------------------------------------------------------- V1.7 实体
    def load_power_system(self) -> PowerSystem | None:
        with self._commit_lock:
            if not self.power_system_path.is_file():
                return None
            try:
                return PowerSystem.model_validate(
                    self._read_json(self.power_system_path)
                )
            except ValidationError as exc:
                raise StateError(
                    f"境界体系校验失败：{self.power_system_path}\n{exc}"
                ) from exc

    def save_power_system(self, power_system: PowerSystem) -> None:
        with self._commit_lock:
            self._atomic_write_json(
                self.power_system_path,
                power_system.model_dump(mode="json"),
            )
            self._touch_manifest_best_effort()
            if self._repository is not None:
                self._repository.update_power_system(power_system)

    def load_location(self, location_id: str) -> Location:
        with self._commit_lock:
            path = self.location_path(location_id)
            if not path.exists():
                raise FileNotFoundError(f"地点档案不存在：{path}")
            return self._load_location_file(path)

    def list_locations(self) -> list[Location]:
        with self._commit_lock:
            if not self.locations_dir.is_dir():
                return []
            return [
                self._load_location_file(path)
                for path in sorted(self.locations_dir.glob("loc_*.json"))
            ]

    def load_faction(self, faction_id: str) -> Faction:
        with self._commit_lock:
            path = self.faction_path(faction_id)
            if not path.exists():
                raise FileNotFoundError(f"势力档案不存在：{path}")
            return self._load_faction_file(path)

    def list_factions(self) -> list[Faction]:
        with self._commit_lock:
            if not self.factions_dir.is_dir():
                return []
            return [
                self._load_faction_file(path)
                for path in sorted(self.factions_dir.glob("fac_*.json"))
            ]

    def load_item(self, item_id: str) -> Item:
        with self._commit_lock:
            path = self.item_path(item_id)
            if not path.exists():
                raise FileNotFoundError(f"物品档案不存在：{path}")
            return self._load_item_file(path)

    def list_items(self) -> list[Item]:
        with self._commit_lock:
            if not self.items_dir.is_dir():
                return []
            return [
                self._load_item_file(path)
                for path in sorted(self.items_dir.glob("item_*.json"))
            ]

    def load_fact(self, fact_id: str) -> Fact:
        with self._commit_lock:
            path = self.fact_path(fact_id)
            if not path.exists():
                raise FileNotFoundError(f"事实档案不存在：{path}")
            return self._load_fact_file(path)

    def list_facts(self) -> list[Fact]:
        with self._commit_lock:
            if not self.facts_dir.is_dir():
                return []
            return [
                self._load_fact_file(path)
                for path in sorted(self.facts_dir.glob("fact_*.json"))
            ]

    def load_event_chunk(self, chunk_index: int) -> EventChunk:
        with self._commit_lock:
            path = self.event_chunk_path(chunk_index)
            if not path.exists():
                raise FileNotFoundError(f"事件分块不存在：{path}")
            return self._load_event_chunk_file(path)

    def list_event_chunks(self) -> list[EventChunk]:
        with self._commit_lock:
            if not self.events_dir.is_dir():
                return []
            chunks = [
                self._load_event_chunk_file(path)
                for path in sorted(self.events_dir.glob("chunk_*.json"))
            ]
            chunks.sort(key=lambda item: item.chunk_index)
            return chunks

    def list_events(self) -> list[WorldEvent]:
        with self._commit_lock:
            events: list[WorldEvent] = []
            for chunk in self.list_event_chunks():
                events.extend(chunk.events)
            return events

    def load_summary(self, summary_id: str) -> SummaryNode:
        with self._commit_lock:
            path = self.summary_path(summary_id)
            if not path.exists():
                raise FileNotFoundError(f"摘要节点不存在：{path}")
            return self._load_summary_file(path)

    def list_summaries(self) -> list[SummaryNode]:
        with self._commit_lock:
            if not self.summaries_dir.is_dir():
                return []
            return [
                self._load_summary_file(path)
                for path in sorted(self.summaries_dir.glob("sum_*.json"))
            ]

    def load_proposal(self, proposal_id: str) -> Proposal:
        with self._commit_lock:
            path = self.proposal_path(proposal_id)
            if not path.exists():
                raise FileNotFoundError(f"提案不存在：{path}")
            return self._load_proposal_file(path)

    def list_proposals(self) -> list[Proposal]:
        with self._commit_lock:
            if not self.proposals_dir.is_dir():
                return []
            return [
                self._load_proposal_file(path)
                for path in sorted(self.proposals_dir.glob("prop_*.json"))
            ]

    def load_volumes(self) -> VolumeLibrary:
        with self._commit_lock:
            if not self.volumes_path.is_file():
                return VolumeLibrary()
            try:
                return VolumeLibrary.model_validate(
                    self._read_json(self.volumes_path)
                )
            except ValidationError as exc:
                raise StateError(
                    f"卷/弧线存档校验失败：{self.volumes_path}\n{exc}"
                ) from exc

    def load_commitment(self, commitment_id: str) -> Commitment:
        with self._commit_lock:
            path = self.commitment_path(commitment_id)
            if not path.exists():
                raise FileNotFoundError(f"世界级约定不存在：{path}")
            return self._load_commitment_file(path)

    def list_commitments(self) -> list[Commitment]:
        with self._commit_lock:
            if not self.commitments_dir.is_dir():
                return []
            return [
                self._load_commitment_file(path)
                for path in sorted(self.commitments_dir.glob("cmt_*.json"))
            ]

    def load_thread(self, thread_id: str) -> Thread:
        with self._commit_lock:
            path = self.thread_path(thread_id)
            if not path.exists():
                raise FileNotFoundError(f"伏笔档案不存在：{path}")
            return self._load_thread_file(path)

    def list_threads(self) -> list[Thread]:
        with self._commit_lock:
            if not self.threads_dir.is_dir():
                return []
            return [
                self._load_thread_file(path)
                for path in sorted(self.threads_dir.glob("thr_*.json"))
            ]

    # -------------------------------------------------------------- 目录 / 清单
    def ensure_dirs(self) -> None:
        """创建 V1.5 运行时目录（不创建事务目录，避免空目录残留）。"""
        for directory in (
            self.data_dir,
            self.characters_dir,
            self.scenes_dir,
            self.chapters_dir,
            self.facts_dir,
            self.events_dir,
            self.summaries_dir,
            self.proposals_dir,
            self.narrative_dir,
            self.commitments_dir,
            self.threads_dir,
            self.snapshots_dir,
            self.prompts_dir,
            self.prompt_history_dir,
            self.templates_dir,
            self.exports_dir,
            self.backups_dir,
            self.imports_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)

    def ensure_manifest(self) -> DataManifest:
        """读取或创建 `manifest.json`；必要时执行版本迁移并备份旧清单。"""
        with self._commit_lock:
            if not self.manifest_path.exists():
                manifest = DataManifest(
                    schema_version=SCHEMA_VERSION,
                    app_version=APP_VERSION,
                )
                self._atomic_write_json(
                    self.manifest_path,
                    manifest.model_dump(mode="json"),
                )
                return manifest

            try:
                raw = self._read_json(self.manifest_path)
                manifest = DataManifest.model_validate(raw)
            except ValidationError as exc:
                raise StateError(
                    f"manifest.json 校验失败：{self.manifest_path}\n{exc}"
                ) from exc

            current = parse_version(SCHEMA_VERSION)
            found = parse_version(manifest.schema_version)
            if found > current:
                raise StateError(
                    "存档 schema_version 高于当前应用版本："
                    f"{manifest.schema_version} > {SCHEMA_VERSION}；"
                    "请升级后端后再打开该存档。"
                )
            if found < current:
                self._backup_manifest_for_migration(
                    manifest.schema_version,
                    SCHEMA_VERSION,
                )
                if (
                    self.chapters_dir.is_dir()
                    and not self.chapter_index_path.exists()
                    and any(self.chapters_dir.glob("chapter_*.md"))
                ):
                    rebuilt = self.load_chapter_index()
                    self._atomic_write_json(
                        self.chapter_index_path,
                        rebuilt.model_dump(mode="json"),
                    )
                if found < (1, 7, 0) and self.world_path.is_file():
                    from app.core.migration_v17 import migrate_1_6_to_1_7

                    manifest = migrate_1_6_to_1_7(self, manifest)
                else:
                    manifest = manifest.model_copy(
                        update={
                            "schema_version": SCHEMA_VERSION,
                            "app_version": APP_VERSION,
                            "updated_at": datetime.now(UTC),
                            "revision": manifest.revision + 1,
                        }
                    )
                    self._atomic_write_json(
                        self.manifest_path,
                        manifest.model_dump(mode="json"),
                    )
            return manifest

    def load_manifest(self) -> DataManifest:
        return self.ensure_manifest()

    def seed_initial_if_missing(self, seed_dir: Path | None = None) -> bool:
        """world.json 缺失时从固定初始剧本基线引导存档（幂等、不覆盖）。

        仅适用于“完全空的数据目录”（例如新克隆后 `backend/data/` 尚未
        生成）。只要已有任何故事文件就跳过，避免把两个世界的文件混在
        一起。所有写入仍经由 `StateManager` 的原子写入口。
        """
        with self._commit_lock:
            if self.world_path.exists():
                return False
            existing = self._story_file_paths()
            if existing:
                logger.warning(
                    "world.json 缺失但已存在 %d 个故事文件，跳过初始剧本引导",
                    len(existing),
                )
                return False
            source = (seed_dir or (FIXTURES_DIR / "initial")).expanduser()
            if not (source / "world.json").is_file():
                logger.warning("初始剧本基线缺失，无法引导存档：%s", source)
                return False
            copied = 0
            for path in sorted(source.rglob("*")):
                if not path.is_file() or path.is_symlink():
                    continue
                relative = path.relative_to(source).as_posix()
                if self.normalize_story_relative(relative) is None:
                    continue
                target = self.data_dir / relative
                if target.exists():
                    continue
                self._atomic_write_bytes(target, path.read_bytes())
                copied += 1
            logger.warning(
                "world.json 缺失，已从 %s 引导初始剧本（%d 个文件）",
                source,
                copied,
            )
            return copied > 0

    def touch_manifest(self) -> None:
        """尽力刷新 `updated_at`；清单缺失/损坏/写入失败都不得影响主流程。"""
        with self._commit_lock:
            if not self.manifest_path.is_file():
                return
            try:
                manifest = DataManifest.model_validate(
                    self._read_json(self.manifest_path)
                )
            except (StateError, ValidationError):
                return
            except OSError:
                logger.warning(
                    "读取 manifest 刷新 updated_at 失败（非致命）：%s",
                    self.manifest_path,
                    exc_info=True,
                )
                return
            manifest.updated_at = datetime.now(UTC)
            manifest.revision += 1
            try:
                self._atomic_write_json(
                    self.manifest_path,
                    manifest.model_dump(mode="json"),
                )
            except OSError:
                logger.warning(
                    "刷新 manifest.updated_at 失败（非致命）：%s",
                    self.manifest_path,
                    exc_info=True,
                )

    def _touch_manifest_best_effort(self) -> None:
        """调用点级兜底：即使 `touch_manifest` 被替换为抛错实现也不致命。"""
        try:
            self.touch_manifest()
        except OSError:
            logger.warning(
                "刷新 manifest.updated_at 失败（非致命）",
                exc_info=True,
            )

    def _backup_manifest_for_migration(
        self,
        from_version: str,
        to_version: str,
    ) -> None:
        destination = self.backups_dir / (
            f"migrate_{from_version}_to_{to_version}"
        )
        destination.mkdir(parents=True, exist_ok=True)
        shutil.copy2(
            self.manifest_path,
            destination / "manifest.json",
        )

    # -------------------------------------------------------------- Lorebook
    def load_lorebook(self) -> Lorebook:
        with self._commit_lock:
            if not self.lorebook_path.exists():
                return Lorebook()
            try:
                return Lorebook.model_validate(self._read_json(self.lorebook_path))
            except ValidationError as exc:
                raise StateError(
                    f"Lorebook 校验失败：{self.lorebook_path}\n{exc}"
                ) from exc

    def save_lorebook(self, lorebook: Lorebook) -> None:
        with self._commit_lock:
            self._atomic_write_json(
                self.lorebook_path,
                lorebook.model_dump(mode="json"),
            )
            self._touch_manifest_best_effort()

    # -------------------------------------------------------------- 场景预设
    def load_scene_presets(self) -> ScenePresetLibrary:
        with self._commit_lock:
            if not self.scene_presets_path.exists():
                return ScenePresetLibrary()
            try:
                return ScenePresetLibrary.model_validate(
                    self._read_json(self.scene_presets_path)
                )
            except ValidationError as exc:
                raise StateError(
                    f"场景预设校验失败：{self.scene_presets_path}\n{exc}"
                ) from exc

    def save_scene_presets(self, library: ScenePresetLibrary) -> None:
        with self._commit_lock:
            self._atomic_write_json(
                self.scene_presets_path,
                library.model_dump(mode="json"),
            )
            self._touch_manifest_best_effort()

    # -------------------------------------------------------------- Usage
    def load_usage_ledger(self) -> UsageLedger | None:
        with self._commit_lock:
            if not self.usage_path.exists():
                return None
            try:
                return UsageLedger.model_validate(self._read_json(self.usage_path))
            except (StateError, ValidationError) as exc:
                # 遥测损坏不阻塞启动：视为空账本，等待下一次 flush 覆盖。
                logger.warning("usage.json 损坏，已视为空账本：%s", exc)
                return None

    def save_usage_ledger(self, ledger: UsageLedger) -> None:
        with self._commit_lock:
            self._atomic_write_json(
                self.usage_path,
                ledger.model_dump(mode="json"),
            )

    # ------------------------------------------------------------------ 角色
    def load_character(self, character_id: str) -> Character:
        with self._commit_lock:
            path = self.character_path(character_id)
            if not path.exists():
                raise FileNotFoundError(f"角色存档不存在：{path}")
            return self._load_character_file(path)

    def list_characters(self) -> list[Character]:
        with self._commit_lock:
            if not self.characters_dir.is_dir():
                return []
            return [
                self._load_character_file(path)
                for path in sorted(self.characters_dir.glob("char_*.json"))
            ]

    def create_character(self, character: Character) -> Path:
        """原子创建角色文件；若已存在则拒绝覆盖。"""
        path = self.character_path(character.id)
        with self._commit_lock:
            if path.exists():
                raise FileExistsError(f"角色已存在，拒绝覆盖：{character.id}")
            self._atomic_write_json(path, character.model_dump(mode="json"))
            self._touch_manifest_best_effort()
            if self._repository is not None:
                self._repository.update_character(character)
        return path

    def save_character(
        self,
        character: Character,
        *,
        allow_immutable_core_change: bool = False,
    ) -> None:
        """落盘角色。

        普通结算/Agent 路径禁止修改 `immutable_core`；天道在 X 光面板里的
        手动编辑属于产品允许的例外，调用方必须显式传入
        `allow_immutable_core_change=True`。
        """
        path = self.character_path(character.id)
        with self._commit_lock:
            if path.exists() and not allow_immutable_core_change:
                existing = self._load_character_file(path)
                if existing.immutable_core != character.immutable_core:
                    raise StateError(
                        "immutable_core 不允许通过结算/Agent 路径修改；"
                        "天道手动编辑请显式传入 allow_immutable_core_change=True"
                    )
            self._atomic_write_json(path, character.model_dump(mode="json"))
            self._touch_manifest_best_effort()
            if self._repository is not None:
                self._repository.update_character(character)

    # ------------------------------------------------------------------ 头像
    def avatar_relative_path(self, filename: str) -> str:
        relative = f"assets/avatars/{filename}"
        return self._norm_story_relative(relative)

    def list_character_avatar_relatives(self, character_id: str) -> list[str]:
        self._require_character_id(character_id)
        with self._commit_lock:
            if not self.avatars_dir.is_dir():
                return []
            prefix = f"{character_id}."
            result: list[str] = []
            for path in sorted(self.avatars_dir.iterdir()):
                if (
                    path.is_file()
                    and path.name.startswith(prefix)
                    and AVATAR_FILE_RE.fullmatch(path.name)
                ):
                    result.append(f"assets/avatars/{path.name}")
            return result

    def load_character_avatar(self, character_id: str) -> tuple[bytes, str] | None:
        self._require_character_id(character_id)
        with self._commit_lock:
            character = self.load_character(character_id)
            if character.visual is None or character.visual.avatar_file is None:
                return None
            filename = character.visual.avatar_file
            path = self.avatars_dir / filename
            if not path.is_file():
                return None
            payload = path.read_bytes()
            _, media_type = validate_avatar_filename_and_bytes(filename, payload)
            return payload, media_type

    def save_character_avatar(
        self,
        character: Character,
        payload: bytes,
    ) -> Character:
        ext, _ = detect_avatar_format(payload)
        filename = f"{character.id}.{ext}"
        relative = self.avatar_relative_path(filename)
        old_relatives = [
            path
            for path in self.list_character_avatar_relatives(character.id)
            if path != relative
        ]
        updated = character.model_copy(
            update={
                "visual": CharacterVisual(
                    accent_color=(
                        character.visual.accent_color
                        if character.visual is not None
                        else None
                    ),
                    seal_text=(
                        character.visual.seal_text
                        if character.visual is not None
                        else None
                    ),
                    avatar_file=filename,
                )
            }
        )
        self.commit(
            StateWrites(
                characters=[updated],
                binary_writes=[(relative, payload)],
                delete_relative_paths=old_relatives,
            )
        )
        return updated

    def delete_character_avatar(self, character: Character) -> Character:
        existing = self.list_character_avatar_relatives(character.id)
        accent_color = (
            character.visual.accent_color
            if character.visual is not None
            else None
        )
        seal_text = (
            character.visual.seal_text
            if character.visual is not None
            else None
        )
        next_visual = (
            CharacterVisual(
                accent_color=accent_color,
                seal_text=seal_text,
                avatar_file=None,
            )
            if (accent_color is not None or seal_text is not None)
            else None
        )
        updated = character.model_copy(update={"visual": next_visual})
        self.commit(
            StateWrites(
                characters=[updated],
                delete_relative_paths=existing,
            )
        )
        return updated

    # ------------------------------------------------------------------ 场景
    def load_scene(self, scene_id: str) -> Scene:
        with self._commit_lock:
            path = self.scene_path(scene_id)
            if not path.exists():
                raise FileNotFoundError(f"场景存档不存在：{path}")
            return self._load_scene_file(path)

    def list_scenes(self) -> list[Scene]:
        with self._commit_lock:
            if not self.scenes_dir.is_dir():
                return []
            return [
                self._load_scene_file(path)
                for path in sorted(self.scenes_dir.glob("scene_*.json"))
            ]

    def create_scene(self, scene: Scene) -> Path:
        """原子创建场景文件。

        V1.5 起不再自动生成全量快照（§5.9 / ADR-V15-07）：场景前保护
        由事务 journal 与场景创建后的 Git 提交承担。
        """
        path = self.scene_path(scene.scene_id)
        with self._commit_lock:
            if path.exists():
                raise FileExistsError(f"场景已存在，拒绝覆盖：{scene.scene_id}")
            self.save_scene(scene)
        return path

    def save_scene(self, scene: Scene) -> None:
        with self._commit_lock:
            self._atomic_write_json(
                self.scene_path(scene.scene_id),
                scene.model_dump(mode="json"),
            )
            self._touch_manifest_best_effort()
            if self._repository is not None:
                self._repository.update_scene(scene)

    # ------------------------------------------------------------------ 时间轴
    def load_timeline(self) -> Timeline:
        with self._commit_lock:
            if not self.timeline_path.exists():
                return Timeline()
            try:
                return Timeline.model_validate(self._read_json(self.timeline_path))
            except ValidationError as exc:
                raise StateError(
                    f"时间轴存档校验失败：{self.timeline_path}\n{exc}"
                ) from exc

    def save_timeline(self, timeline: Timeline) -> None:
        with self._commit_lock:
            self._atomic_write_json(
                self.timeline_path,
                timeline.model_dump(mode="json"),
            )
            self._touch_manifest_best_effort()

    # ------------------------------------------------------------------ 章节
    def save_chapter(self, chapter_id: str, markdown: str) -> Path:
        """原子写入 Markdown 章节，返回文件路径。"""
        path = self.chapter_path(chapter_id)
        with self._commit_lock:
            self._atomic_write_text(path, markdown)
            self._touch_manifest_best_effort()
        return path

    def read_chapter_markdown(self, chapter_id: str) -> str:
        """读取指定章节 Markdown 正文；缺失抛 FileNotFoundError。"""
        path = self.chapter_path(chapter_id)
        with self._commit_lock:
            if not path.is_file():
                raise FileNotFoundError(f"章节不存在：{chapter_id}")
            return path.read_text(encoding="utf-8")

    def load_chapter_index(self) -> ChapterIndex:
        """加载并自愈 `chapters/index.json`（只读返回，不写盘）。

        - 过滤索引中文件已缺失的幽灵条目；
        - 发现磁盘上未登记的 `chapter_*.md` 时自动按 mtime、首行标题与字数补齐。
        """
        with self._commit_lock:
            indexed: list[ChapterMeta] = []
            if self.chapter_index_path.is_file():
                try:
                    loaded = ChapterIndex.model_validate(
                        self._read_json(self.chapter_index_path)
                    )
                except ValidationError as exc:
                    raise StateError(
                        f"章节索引校验失败：{self.chapter_index_path}\n{exc}"
                    ) from exc
                indexed = loaded.chapters

            disk_files: dict[str, Path] = {}
            if self.chapters_dir.is_dir():
                for path in sorted(self.chapters_dir.glob("chapter_*.md")):
                    if path.is_file() and CHAPTER_ID_RE.fullmatch(path.stem):
                        disk_files[path.stem] = path

            reconciled: list[ChapterMeta] = []
            seen: set[str] = set()
            for item in indexed:
                if item.chapter_id not in disk_files:
                    continue
                seen.add(item.chapter_id)
                reconciled.append(item)

            for chapter_id, path in disk_files.items():
                if chapter_id in seen:
                    continue
                text = path.read_text(encoding="utf-8")
                mtime = datetime.fromtimestamp(path.stat().st_mtime, tz=UTC)
                reconciled.append(
                    ChapterMeta(
                        chapter_id=chapter_id,
                        title=extract_chapter_title(text, chapter_id),
                        word_count=count_chapter_words(text),
                        created_at=mtime,
                        updated_at=mtime,
                    )
                )

            return ChapterIndex(chapters=reconciled)

    def save_chapter_index(self, index: ChapterIndex) -> None:
        with self._commit_lock:
            self._atomic_write_json(
                self.chapter_index_path,
                index.model_dump(mode="json"),
            )
            self._touch_manifest_best_effort()

    # ------------------------------------------------------------------ 一致性读取
    def read_overview(
        self,
    ) -> tuple[World, list[Character], list[Scene], Timeline]:
        """在一次短锁内读取世界、角色、场景与时间轴，避免读到半提交状态。"""
        with self._commit_lock:
            return (
                self.load_world(),
                self.list_characters(),
                self.list_scenes(),
                self.load_timeline(),
            )

    @contextmanager
    def consistent_read(self) -> Iterator[None]:
        """持读锁执行多文件读取；内部调用 load_* 时 RLock 可重入。"""
        with self._commit_lock:
            yield

    # ------------------------------------------------------------------ 事务
    def commit(self, writes: StateWrites) -> None:
        """把一组文件变更作为单个事务提交。

        单文件写入仍由 `save_*` 负责；本方法用于 `next_turn / settle /
        timeskip / inject` 这类必须一起生效的多文件变更。
        """
        pending: list[_PendingWrite] = []
        seen: set[Path] = set()

        def add(
            path: Path,
            kind: Literal["json", "text", "bytes"],
            payload: Any,
        ) -> None:
            if path in seen:
                raise StateError(f"同一事务重复写入路径：{path}")
            seen.add(path)
            pending.append(_PendingWrite(path=path, kind=kind, payload=payload))

        if writes.world is not None:
            add(self.world_path, "json", writes.world.model_dump(mode="json"))
        if writes.power_system is not None:
            add(
                self.power_system_path,
                "json",
                writes.power_system.model_dump(mode="json"),
            )
        if writes.timeline is not None:
            add(
                self.timeline_path,
                "json",
                writes.timeline.model_dump(mode="json"),
            )
        for character in writes.characters:
            add(
                self.character_path(character.id),
                "json",
                character.model_dump(mode="json"),
            )
        for location in writes.locations:
            add(
                self.location_path(location.id),
                "json",
                location.model_dump(mode="json"),
            )
        for faction in writes.factions:
            add(
                self.faction_path(faction.id),
                "json",
                faction.model_dump(mode="json"),
            )
        for item in writes.items:
            add(
                self.item_path(item.id),
                "json",
                item.model_dump(mode="json"),
            )
        for fact in writes.facts:
            add(
                self.fact_path(fact.id),
                "json",
                fact.model_dump(mode="json"),
            )
        for chunk in writes.event_chunks:
            add(
                self.event_chunk_path(chunk.chunk_index),
                "json",
                chunk.model_dump(mode="json"),
            )
        for summary in writes.summaries:
            add(
                self.summary_path(summary.id),
                "json",
                summary.model_dump(mode="json"),
            )
        for proposal in writes.proposals:
            add(
                self.proposal_path(proposal.id),
                "json",
                proposal.model_dump(mode="json"),
            )
        if writes.volumes is not None:
            add(
                self.volumes_path,
                "json",
                writes.volumes.model_dump(mode="json"),
            )
        for commitment in writes.commitments:
            add(
                self.commitment_path(commitment.id),
                "json",
                commitment.model_dump(mode="json"),
            )
        for thread in writes.threads:
            add(
                self.thread_path(thread.id),
                "json",
                thread.model_dump(mode="json"),
            )
        if writes.scene is not None:
            add(
                self.scene_path(writes.scene.scene_id),
                "json",
                writes.scene.model_dump(mode="json"),
            )
        for scene in writes.scenes:
            add(
                self.scene_path(scene.scene_id),
                "json",
                scene.model_dump(mode="json"),
            )
        if writes.scene_presets is not None:
            add(
                self.scene_presets_path,
                "json",
                writes.scene_presets.model_dump(mode="json"),
            )
        if writes.chapter is not None:
            chapter_id, markdown = writes.chapter
            add(self.chapter_path(chapter_id), "text", markdown)
        if writes.chapter_index is not None:
            add(
                self.chapter_index_path,
                "json",
                writes.chapter_index.model_dump(mode="json"),
            )
        for raw_relative, raw_bytes in writes.binary_writes:
            relative = self._norm_story_relative(raw_relative)
            add(self.data_dir / relative, "bytes", raw_bytes)

        deletes: list[Path] = []
        delete_seen: set[Path] = set()

        def add_delete(path: Path) -> None:
            if path in seen:
                raise StateError(f"同一事务不能同时写入与删除路径：{path}")
            if path in delete_seen:
                return
            delete_seen.add(path)
            deletes.append(path)

        for character_id in writes.delete_character_ids:
            add_delete(self.character_path(character_id))
        for location_id in writes.delete_location_ids:
            add_delete(self.location_path(location_id))
        for faction_id in writes.delete_faction_ids:
            add_delete(self.faction_path(faction_id))
        for item_id in writes.delete_item_ids:
            add_delete(self.item_path(item_id))
        for fact_id in writes.delete_fact_ids:
            add_delete(self.fact_path(fact_id))
        for summary_id in writes.delete_summary_ids:
            add_delete(self.summary_path(summary_id))
        for proposal_id in writes.delete_proposal_ids:
            add_delete(self.proposal_path(proposal_id))
        for commitment_id in writes.delete_commitment_ids:
            add_delete(self.commitment_path(commitment_id))
        for thread_id in writes.delete_thread_ids:
            add_delete(self.thread_path(thread_id))
        for chapter_id in writes.delete_chapter_ids:
            add_delete(self.chapter_path(chapter_id))
        for raw_relative in writes.delete_relative_paths:
            relative = self._norm_story_relative(raw_relative)
            if relative == "manifest.json":
                raise StateError("事务不允许删除 manifest.json")
            add_delete(self.data_dir / relative)

        if not pending and not deletes:
            return

        with self._commit_lock:
            # 上次进程若在事务中途崩溃，先回滚，再允许新的提交。
            self._recover_pending_transactions()
            self._ensure_immutable_cores(
                writes.characters,
                allow=writes.allow_immutable_core_change,
            )
            if not writes.skip_integrity_check:
                self._validate_referential_integrity_locked(writes)
            self._commit_locked(pending, deletes)
            self._touch_manifest_best_effort()
            if self._repository is not None:
                self._repository.apply_writes(writes)

    def _validate_referential_integrity_locked(
        self,
        writes: StateWrites,
    ) -> None:
        """在写盘前校验所有实体引用完整性与树无环约束。"""
        has_entity_writes = bool(
            writes.power_system is not None
            or writes.locations
            or writes.delete_location_ids
            or writes.factions
            or writes.delete_faction_ids
            or writes.items
            or writes.delete_item_ids
            or writes.facts
            or writes.delete_fact_ids
            or writes.event_chunks
            or writes.summaries
            or writes.delete_summary_ids
            or writes.proposals
            or writes.delete_proposal_ids
            or writes.volumes is not None
            or writes.commitments
            or writes.delete_commitment_ids
            or writes.threads
            or writes.delete_thread_ids
            or writes.delete_character_ids
            or any(
                c.location_id is not None
                or c.progression.realm_id is not None
                or c.faction_ids
                or c.item_ids
                or c.acquaintances
                or c.memories
                or (c.agenda is not None and c.agenda.location_intent_id is not None)
                for c in writes.characters
            )
            or any(
                f.agenda is not None and f.agenda.location_intent_id is not None
                for f in writes.factions
            )
            or writes.scene is not None
            or bool(writes.scenes)
        )
        if not has_entity_writes:
            return

        if self._repository is not None:
            (
                power_system,
                locations,
                factions,
                items,
                facts,
                characters,
                scenes,
            ) = self._repository.snapshot_entities()
            event_chunks, summaries = (
                self._repository.snapshot_events_and_summaries()
            )
            volumes_lib, commitments, threads = (
                self._repository.snapshot_narrative()
            )
        else:
            power_system = self.load_power_system()
            locations = {loc.id: loc for loc in self.list_locations()}
            factions = {fac.id: fac for fac in self.list_factions()}
            items = {item.id: item for item in self.list_items()}
            facts = {fact.id: fact for fact in self.list_facts()}
            characters = {char.id: char for char in self.list_characters()}
            scenes = {sc.scene_id: sc for sc in self.list_scenes()}
            event_chunks = {
                chunk.chunk_index: chunk for chunk in self.list_event_chunks()
            }
            summaries = {node.id: node for node in self.list_summaries()}
            volumes_lib = self.load_volumes()
            commitments = {c.id: c for c in self.list_commitments()}
            threads = {t.id: t for t in self.list_threads()}

        if writes.volumes is not None:
            volumes_lib = writes.volumes
        for cmt in writes.commitments:
            commitments[cmt.id] = cmt
        for cmt_id in writes.delete_commitment_ids:
            commitments.pop(cmt_id, None)
        for thr in writes.threads:
            threads[thr.id] = thr
        for thr_id in writes.delete_thread_ids:
            threads.pop(thr_id, None)

        if writes.power_system is not None:
            power_system = writes.power_system
        for chunk in writes.event_chunks:
            event_chunks[chunk.chunk_index] = chunk
        for summary in writes.summaries:
            summaries[summary.id] = summary
        for summary_id in writes.delete_summary_ids:
            summaries.pop(summary_id, None)
        event_ids = {
            event.id
            for chunk in event_chunks.values()
            for event in chunk.events
        }
        for loc in writes.locations:
            locations[loc.id] = loc
        for loc_id in writes.delete_location_ids:
            locations.pop(loc_id, None)
        for fac in writes.factions:
            factions[fac.id] = fac
        for fac_id in writes.delete_faction_ids:
            factions.pop(fac_id, None)
        for item in writes.items:
            items[item.id] = item
        for item_id in writes.delete_item_ids:
            items.pop(item_id, None)
        for fact in writes.facts:
            facts[fact.id] = fact
        for fact_id in writes.delete_fact_ids:
            facts.pop(fact_id, None)
        for char in writes.characters:
            characters[char.id] = char
        for char_id in writes.delete_character_ids:
            characters.pop(char_id, None)
        if writes.scene is not None:
            scenes[writes.scene.scene_id] = writes.scene
        for sc in writes.scenes:
            scenes[sc.scene_id] = sc

        realm_map = (
            {realm.id: realm for realm in power_system.realms}
            if power_system is not None
            else {}
        )

        # 1. 地点引用与树无环
        for loc in locations.values():
            if loc.parent_id is not None:
                if loc.parent_id not in locations:
                    raise StateError(
                        f"地点 {loc.id} 引用了不存在的父地点：{loc.parent_id}"
                    )
                visited: set[str] = {loc.id}
                cursor: str | None = loc.parent_id
                while cursor is not None:
                    if cursor in visited:
                        raise StateError(f"地点树存在环路：{loc.id}")
                    visited.add(cursor)
                    parent_node = locations.get(cursor)
                    if parent_node is None:
                        raise StateError(
                            f"地点 {loc.id} 的祖先链断裂：{cursor}"
                        )
                    cursor = parent_node.parent_id
            if loc.controlled_by is not None and loc.controlled_by not in factions:
                raise StateError(
                    f"地点 {loc.id} 的控制势力不存在：{loc.controlled_by}"
                )
            for adj_id in loc.adjacent:
                if adj_id not in locations:
                    raise StateError(
                        f"地点 {loc.id} 的相邻地点不存在：{adj_id}"
                    )

        # 2. 势力引用
        for fac in factions.values():
            if (
                fac.hq_location_id is not None
                and fac.hq_location_id not in locations
            ):
                raise StateError(
                    f"势力 {fac.id} 的总部地点不存在：{fac.hq_location_id}"
                )
            if (
                fac.strength.top_realm_id is not None
                and power_system is not None
                and fac.strength.top_realm_id not in realm_map
            ):
                raise StateError(
                    f"势力 {fac.id} 引用了不存在的境界：{fac.strength.top_realm_id}"
                )
            for member in fac.members:
                if member.character_id not in characters:
                    raise StateError(
                        f"势力 {fac.id} 的成员角色不存在：{member.character_id}"
                    )
            for rel_id in fac.relations:
                if rel_id not in factions:
                    raise StateError(
                        f"势力 {fac.id} 的外交关系目标不存在：{rel_id}"
                    )
            if (
                fac.agenda is not None
                and fac.agenda.location_intent_id is not None
                and fac.agenda.location_intent_id not in locations
            ):
                raise StateError(
                    f"势力 {fac.id} 的议程目标地点不存在："
                    f"{fac.agenda.location_intent_id}"
                )

        # 3. 物品引用
        for item in items.values():
            if (
                item.holder_character_id is not None
                and item.holder_character_id not in characters
            ):
                raise StateError(
                    f"物品 {item.id} 的持有者不存在：{item.holder_character_id}"
                )
            if item.location_id is not None and item.location_id not in locations:
                raise StateError(
                    f"物品 {item.id} 的所在地点不存在：{item.location_id}"
                )

        # 4. 角色引用（在删角色/改境界/删地点/改实体时均检查）
        chars_to_check = (
            characters.values()
            if (
                writes.power_system is not None
                or writes.delete_location_ids
                or writes.delete_faction_ids
                or writes.delete_item_ids
            )
            else writes.characters
        )
        for char in chars_to_check:
            if char.location_id is not None and char.location_id not in locations:
                raise StateError(
                    f"角色 {char.id} 的 location_id 不存在：{char.location_id}"
                )
            if char.progression.realm_id is not None and power_system is not None:
                realm = realm_map.get(char.progression.realm_id)
                if realm is None:
                    raise StateError(
                        f"角色 {char.id} 的 realm_id 不存在："
                        f"{char.progression.realm_id}"
                    )
                if (
                    char.progression.stage_index is not None
                    and realm.stages
                    and char.progression.stage_index >= len(realm.stages)
                ):
                    raise StateError(
                        f"角色 {char.id} 的 stage_index {char.progression.stage_index} "
                        f"超出境界 {realm.id} 范围"
                    )
            for fid in char.faction_ids:
                if fid not in factions:
                    raise StateError(
                        f"角色 {char.id} 引用的势力不存在：{fid}"
                    )
            for iid in char.item_ids:
                if iid not in items:
                    raise StateError(
                        f"角色 {char.id} 引用的物品不存在：{iid}"
                    )
            for other_id, acq in char.acquaintances.items():
                if other_id not in characters:
                    raise StateError(
                        f"角色 {char.id} 的 acquaintances 引用了不存在的"
                        f"角色：{other_id}"
                    )
                if characters[other_id].persona_by_id(acq.persona_id) is None:
                    raise StateError(
                        f"角色 {char.id} 的 acquaintances[{other_id}] 引用了"
                        f"不存在的面具：{acq.persona_id}"
                    )
            for mem in char.memories:
                if mem.event_id not in event_ids:
                    raise StateError(
                        f"角色 {char.id} 的 memories 引用了不存在的事件："
                        f"{mem.event_id}"
                    )
            if (
                char.agenda is not None
                and char.agenda.location_intent_id is not None
                and char.agenda.location_intent_id not in locations
            ):
                raise StateError(
                    f"角色 {char.id} 的议程目标地点不存在："
                    f"{char.agenda.location_intent_id}"
                )

        # 5. 场景地点与面具引用
        scenes_to_check = (
            scenes.values()
            if (writes.delete_location_ids or writes.delete_character_ids)
            else [
                *(writes.scenes),
                *([writes.scene] if writes.scene is not None else []),
            ]
        )
        for sc in scenes_to_check:
            if sc.location_id is not None and sc.location_id not in locations:
                raise StateError(
                    f"场景 {sc.scene_id} 的 location_id 不存在：{sc.location_id}"
                )
            for cid, opt in sc.participant_options.items():
                target_char = characters.get(cid)
                if target_char is None:
                    raise StateError(
                        f"场景 {sc.scene_id} 的 participant_options 引用了"
                        f"不存在的角色：{cid}"
                    )
                if (
                    opt.persona_id is not None
                    and target_char.persona_by_id(opt.persona_id) is None
                ):
                    raise StateError(
                        f"场景 {sc.scene_id} 为角色 {cid} 配置了不存在的"
                        f"面具：{opt.persona_id}"
                    )

        # 5b. 多舞台角色互斥（同一角色同一时刻最多在一个 ACTIVE/SUSPENDED 场景中）
        if writes.scene is not None or writes.scenes:
            participant_owner: dict[str, str] = {}
            for sc in scenes.values():
                if sc.status not in {"ACTIVE", "SUSPENDED"}:
                    continue
                for cid in sc.participants:
                    prev_sid = participant_owner.get(cid)
                    if prev_sid is not None and prev_sid != sc.scene_id:
                        raise StateError(
                            f"角色 {cid} 不能同时出现在多个未结算场景中："
                            f"{prev_sid} 与 {sc.scene_id}"
                        )
                    participant_owner[cid] = sc.scene_id

        # 6. 事实账本引用完整性
        facts_to_check = (
            facts.values()
            if (
                writes.delete_character_ids
                or writes.delete_location_ids
                or writes.delete_faction_ids
                or writes.delete_item_ids
                or writes.delete_fact_ids
            )
            else writes.facts
        )
        known_entities = (
            set(characters)
            | set(locations)
            | set(factions)
            | set(items)
            | set(facts)
            | set(realm_map)
            | set(scenes)
        )
        for fact in facts_to_check:
            for sid in fact.subject_ids:
                if sid not in known_entities:
                    raise StateError(
                        f"事实 {fact.id} 的 subject_ids 引用了不存在的实体：{sid}"
                    )
            for cid in fact.known_by:
                if cid not in characters:
                    raise StateError(
                        f"事实 {fact.id} 的 known_by 引用了不存在的角色：{cid}"
                    )
            for fid in fact.known_by_factions:
                if fid not in factions:
                    raise StateError(
                        f"事实 {fact.id} 的 known_by_factions 引用了不存在的势力：{fid}"
                    )
            if (
                fact.scope_scene_id is not None
                and fact.scope_scene_id not in scenes
            ):
                raise StateError(
                    f"事实 {fact.id} 的 scope_scene_id 不存在：{fact.scope_scene_id}"
                )
            if (
                fact.identity_target_character_id is not None
                and fact.identity_target_character_id not in characters
            ):
                raise StateError(
                    f"事实 {fact.id} 的 identity_target_character_id 不存在："
                    f"{fact.identity_target_character_id}"
                )

        # 7. 分层摘要节点引用完整性
        summaries_to_check = (
            summaries.values()
            if writes.delete_character_ids
            else writes.summaries
        )
        for summary in summaries_to_check:
            if (
                summary.owner_character_id is not None
                and summary.owner_character_id not in characters
            ):
                raise StateError(
                    f"摘要 {summary.id} 的 owner_character_id 不存在："
                    f"{summary.owner_character_id}"
                )
            if (
                summary.event_id is not None
                and summary.event_id not in event_ids
            ):
                raise StateError(
                    f"摘要 {summary.id} 的 event_id 不存在：{summary.event_id}"
                )

        # 8. 统一提案队列引用完整性
        for proposal in writes.proposals:
            if (
                proposal.source_event_id is not None
                and proposal.source_event_id not in event_ids
            ):
                raise StateError(
                    f"提案 {proposal.id} 的 source_event_id 不存在："
                    f"{proposal.source_event_id}"
                )
            if (
                proposal.source_scene_id is not None
                and proposal.source_scene_id not in scenes
            ):
                raise StateError(
                    f"提案 {proposal.id} 的 source_scene_id 不存在："
                    f"{proposal.source_scene_id}"
                )

        # 9. 叙事层引用完整性（卷/弧线、世界级约定、伏笔）
        vol_map = {vol.id: vol for vol in volumes_lib.volumes}
        arc_map = {
            arc.id: arc
            for vol in volumes_lib.volumes
            for arc in vol.arcs
        }
        if writes.volumes is not None:
            for vol in volumes_lib.volumes:
                if vol.summary_id is not None and vol.summary_id not in summaries:
                    raise StateError(
                        f"卷 {vol.id} 的 summary_id 不存在：{vol.summary_id}"
                    )
                for arc in vol.arcs:
                    if arc.summary_id is not None and arc.summary_id not in summaries:
                        raise StateError(
                            f"弧线 {arc.id} 的 summary_id 不存在：{arc.summary_id}"
                        )
                    for sid in arc.scene_ids:
                        if sid not in scenes:
                            raise StateError(
                                f"弧线 {arc.id} 引用了不存在的场景：{sid}"
                            )

        for sc in scenes_to_check:
            if sc.arc_id is not None and sc.arc_id not in arc_map:
                raise StateError(f"场景 {sc.scene_id} 的 arc_id 不存在：{sc.arc_id}")

        for summary in summaries_to_check:
            if summary.arc_id is not None and summary.arc_id not in arc_map:
                raise StateError(
                    f"摘要 {summary.id} 的 arc_id 不存在：{summary.arc_id}"
                )
            if (
                summary.volume_id is not None
                and summary.volume_id not in vol_map
            ):
                raise StateError(
                    f"摘要 {summary.id} 的 volume_id 不存在：{summary.volume_id}"
                )

        commitments_to_check = (
            commitments.values()
            if (
                writes.delete_character_ids
                or writes.delete_faction_ids
                or writes.delete_location_ids
                or writes.delete_fact_ids
            )
            else writes.commitments
        )
        for cmt in commitments_to_check:
            for pid in cmt.party_ids:
                if pid not in characters and pid not in factions:
                    raise StateError(
                        f"约定 {cmt.id} 的 party_ids 引用了不存在的实体：{pid}"
                    )
            if cmt.location_id is not None and cmt.location_id not in locations:
                raise StateError(
                    f"约定 {cmt.id} 的 location_id 不存在：{cmt.location_id}"
                )
            if (
                cmt.secrecy_fact_id is not None
                and cmt.secrecy_fact_id not in facts
            ):
                raise StateError(
                    f"约定 {cmt.id} 的 secrecy_fact_id 不存在：{cmt.secrecy_fact_id}"
                )

        threads_to_check = (
            threads.values()
            if (writes.volumes is not None or writes.delete_fact_ids)
            else writes.threads
        )
        for thr in threads_to_check:
            if thr.planted_event_id not in event_ids:
                raise StateError(
                    f"伏笔 {thr.id} 的 planted_event_id 不存在：{thr.planted_event_id}"
                )
            for eid in thr.hint_event_ids:
                if eid not in event_ids:
                    raise StateError(
                        f"伏笔 {thr.id} 的 hint_event_ids 引用了不存在的事件：{eid}"
                    )
            if thr.payoff_event_id is not None and thr.payoff_event_id not in event_ids:
                raise StateError(
                    f"伏笔 {thr.id} 的 payoff_event_id 不存在：{thr.payoff_event_id}"
                )
            if thr.arc_id is not None and thr.arc_id not in arc_map:
                raise StateError(f"伏笔 {thr.id} 的 arc_id 不存在：{thr.arc_id}")
            if thr.secrecy_fact_id is not None and thr.secrecy_fact_id not in facts:
                raise StateError(
                    f"伏笔 {thr.id} 的 secrecy_fact_id 不存在：{thr.secrecy_fact_id}"
                )

    def _ensure_immutable_cores(
        self,
        characters: Sequence[Character],
        *,
        allow: bool,
    ) -> None:
        if allow:
            return
        for character in characters:
            path = self.character_path(character.id)
            if not path.exists():
                continue
            existing = self._load_character_file(path)
            if existing.immutable_core != character.immutable_core:
                raise StateError(
                    "immutable_core 不允许通过结算/Agent 路径修改；"
                    "天道手动编辑请显式传入 allow_immutable_core_change=True"
                )

    def _commit_locked(
        self,
        pending: Sequence[_PendingWrite],
        deletes: Sequence[Path] = (),
    ) -> None:
        transaction_id = uuid.uuid4().hex
        tx_dir = self.transactions_dir / transaction_id
        backup_dir = tx_dir / "backup"
        entries: list[dict[str, Any]] = []
        applied = False

        try:
            tx_dir.mkdir(parents=True, exist_ok=False)
            all_paths = [*(write.path for write in pending), *deletes]
            for path in all_paths:
                relative = path.relative_to(self.data_dir)
                existed = path.is_file()
                backup_relative: str | None = None
                if existed:
                    backup_path = backup_dir / relative
                    self._atomic_write_bytes(
                        backup_path,
                        path.read_bytes(),
                    )
                    backup_relative = backup_path.relative_to(
                        self.data_dir
                    ).as_posix()
                entries.append(
                    {
                        "path": relative.as_posix(),
                        "existed": existed,
                        "backup": backup_relative,
                    }
                )

            manifest: dict[str, Any] = {
                "state": "PENDING",
                "created_at": datetime.now(UTC).isoformat(),
                "entries": entries,
            }
            self._write_manifest(tx_dir, manifest)

            applied = True
            for write in pending:
                if write.kind == "json":
                    assert isinstance(write.payload, Mapping)
                    self._atomic_write_json(write.path, write.payload)
                elif write.kind == "text":
                    assert isinstance(write.payload, str)
                    self._atomic_write_text(write.path, write.payload)
                else:
                    assert isinstance(write.payload, bytes)
                    self._atomic_write_bytes(write.path, write.payload)
            for path in deletes:
                path.unlink(missing_ok=True)

            manifest["state"] = "COMMITTED"
            self._write_manifest(tx_dir, manifest)
        except Exception:
            if applied:
                try:
                    self._rollback_entries(entries)
                except Exception:
                    logger.exception(
                        "事务回滚失败，保留 journal 等待下次启动恢复：%s",
                        tx_dir,
                    )
                    raise
            shutil.rmtree(tx_dir, ignore_errors=True)
            self._remove_empty_transactions_dir()
            raise
        else:
            shutil.rmtree(tx_dir, ignore_errors=True)
            self._remove_empty_transactions_dir()

    def _write_manifest(self, tx_dir: Path, manifest: Mapping[str, Any]) -> None:
        self._atomic_write_json(tx_dir / "manifest.json", manifest)

    def _recover_pending_transactions(self) -> None:
        if not self.transactions_dir.is_dir():
            return
        for tx_dir in sorted(
            path for path in self.transactions_dir.iterdir() if path.is_dir()
        ):
            manifest_path = tx_dir / "manifest.json"
            if not manifest_path.is_file():
                # 还没写 manifest 就崩溃：尚未开始 apply，直接清理。
                shutil.rmtree(tx_dir, ignore_errors=True)
                continue
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise StateError(
                    f"事务 journal 损坏，拒绝启动以免破坏存档：{manifest_path}"
                ) from exc

            state = manifest.get("state")
            entries = manifest.get("entries", [])
            if state == "COMMITTED":
                shutil.rmtree(tx_dir, ignore_errors=True)
                continue
            if state != "PENDING":
                raise StateError(
                    f"事务 journal 状态未知：{state!r}（{manifest_path}）"
                )
            logger.warning("检测到未完成事务，正在回滚：%s", tx_dir)
            self._rollback_entries(entries)
            shutil.rmtree(tx_dir, ignore_errors=True)
        self._remove_empty_transactions_dir()

    def _rollback_entries(self, entries: Sequence[Mapping[str, Any]]) -> None:
        # 先校验所有备份都在，再开始回滚，避免恢复到一半才发现备份缺失。
        plan: list[tuple[Path, Path | None]] = []
        for entry in entries:
            relative = self._safe_relative(str(entry["path"]))
            target = self.data_dir / relative
            if entry.get("existed"):
                backup_value = entry.get("backup")
                if not isinstance(backup_value, str) or not backup_value:
                    raise StateError("事务 journal 缺少备份路径")
                backup = self._safe_relative(backup_value)
                if not backup.is_file():
                    raise StateError(f"事务备份缺失：{backup}")
                plan.append((target, backup))
            else:
                plan.append((target, None))

        for restore_target, restore_backup in plan:
            if restore_backup is None:
                restore_target.unlink(missing_ok=True)
            else:
                self._atomic_write_bytes(
                    restore_target,
                    restore_backup.read_bytes(),
                )

    def _remove_empty_transactions_dir(self) -> None:
        with suppress(OSError):
            self.transactions_dir.rmdir()

    def _safe_relative(self, value: str) -> Path:
        candidate = (self.data_dir / value).resolve()
        try:
            candidate.relative_to(self.data_dir.resolve())
        except ValueError as exc:
            raise StateError(f"事务 journal 路径越界：{value!r}") from exc
        return candidate

    # ------------------------------------------------------------------ 快照
    def snapshot(self, reason: str) -> Path:
        """把 world / characters / scenes / chapters / timeline 复制到快照目录。"""
        with self._commit_lock:
            timestamp = datetime.now(UTC)
            slug = (
                re.sub(r"[^\w\-]+", "_", reason.strip(), flags=re.UNICODE).strip("_")
                or "snapshot"
            )
            destination = self.snapshots_dir / (
                f"{timestamp.strftime('%Y%m%dT%H%M%S%fZ')}_{slug}_"
                f"{uuid.uuid4().hex[:8]}"
            )
            destination.mkdir(parents=True, exist_ok=False)

            copied: list[str] = []
            try:
                for source in self._snapshot_sources():
                    relative = source.relative_to(self.data_dir)
                    target = destination / relative
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, target)
                    copied.append(relative.as_posix())

                self._atomic_write_json(
                    destination / "manifest.json",
                    {
                        "created_at": timestamp.isoformat(),
                        "reason": reason,
                        "files": copied,
                    },
                )
            except Exception:
                shutil.rmtree(destination, ignore_errors=True)
                raise
        settings = get_settings()
        self.prune_snapshots(
            settings.snapshot_max_count,
            settings.snapshot_max_age_days,
        )
        return destination

    def snapshot_before_scene(self, scene_id: str) -> Path:
        self._require_scene_id(scene_id)
        return self.snapshot(f"before_{scene_id}")

    # -------------------------------------------------------------- 故事树
    def story_tree(self) -> dict[str, bytes]:
        """读取全部允许的故事文件（相对路径 → 原始字节）。"""
        with self._commit_lock:
            return {
                path.relative_to(self.data_dir).as_posix(): path.read_bytes()
                for path in self._story_file_paths()
            }

    def replace_story_tree(
        self,
        files: Mapping[str, bytes | str] | Mapping[Path, bytes | str],
        *,
        delete_missing: bool,
        reason: str,
    ) -> None:
        """事务性替换故事树（时光机恢复 / 模板激活的共同底座）。

        - 只允许 `manifest.json`、`world.json`、`timeline.json`、
          `lorebook.json`、`characters/*.json`、`scenes/*.json`、
          `chapters/*.md`；
        - 覆盖与删除前都会备份到事务 journal，失败自动回滚；
        - `manifest.json` 永不因 `delete_missing` 被删除，避免丢失版本信息。
        """
        targets: dict[Path, bytes] = {}
        for raw_path, raw_payload in files.items():
            relative = self._norm_story_relative(raw_path)
            payload = (
                raw_payload.encode("utf-8")
                if isinstance(raw_payload, str)
                else raw_payload
            )
            if not isinstance(payload, bytes):
                raise StateError(f"故事树写入内容必须是 bytes/str：{relative}")
            if relative.endswith(".json"):
                try:
                    parsed = json.loads(payload.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    raise StateError(
                        f"故事树 JSON 非法：{relative}\n{exc}"
                    ) from exc
                if not isinstance(parsed, dict):
                    raise StateError(f"故事树 JSON 顶层必须是对象：{relative}")
            targets[self.data_dir / relative] = payload

        if not targets:
            raise StateError("replace_story_tree 拒绝空文件集合")

        with self._commit_lock:
            self._recover_pending_transactions()
            deletes: list[Path] = []
            if delete_missing:
                for existing in self._story_file_paths():
                    if existing == self.manifest_path:
                        continue
                    if existing not in targets:
                        deletes.append(existing)
            self._commit_tree_locked(targets, deletes, reason)
            self._touch_manifest_best_effort()
            if self._repository is not None:
                self._repository.reload()

    def _commit_tree_locked(
        self,
        targets: Mapping[Path, bytes],
        deletes: Sequence[Path],
        reason: str,
    ) -> None:
        transaction_id = uuid.uuid4().hex
        tx_dir = self.transactions_dir / transaction_id
        backup_dir = tx_dir / "backup"
        entries: list[dict[str, Any]] = []
        applied = False

        try:
            tx_dir.mkdir(parents=True, exist_ok=False)
            for path in [*targets, *deletes]:
                relative = path.relative_to(self.data_dir)
                existed = path.is_file()
                backup_relative: str | None = None
                if existed:
                    backup_path = backup_dir / relative
                    self._atomic_write_bytes(
                        backup_path,
                        path.read_bytes(),
                    )
                    backup_relative = backup_path.relative_to(
                        self.data_dir
                    ).as_posix()
                entries.append(
                    {
                        "path": relative.as_posix(),
                        "existed": existed,
                        "backup": backup_relative,
                    }
                )
            manifest: dict[str, Any] = {
                "state": "PENDING",
                "reason": reason,
                "created_at": datetime.now(UTC).isoformat(),
                "entries": entries,
            }
            self._write_manifest(tx_dir, manifest)

            applied = True
            for path, payload in targets.items():
                self._atomic_write_bytes(path, payload)
            for path in deletes:
                path.unlink(missing_ok=True)

            manifest["state"] = "COMMITTED"
            self._write_manifest(tx_dir, manifest)
        except Exception:
            if applied:
                try:
                    self._rollback_entries(entries)
                except Exception:
                    logger.exception(
                        "故事树事务回滚失败，保留 journal 等待下次启动恢复：%s",
                        tx_dir,
                    )
                    raise
            shutil.rmtree(tx_dir, ignore_errors=True)
            self._remove_empty_transactions_dir()
            raise
        else:
            shutil.rmtree(tx_dir, ignore_errors=True)
            self._remove_empty_transactions_dir()

    def _story_file_paths(self) -> list[Path]:
        paths: list[Path] = []
        for path in (
            self.manifest_path,
            self.world_path,
            self.power_system_path,
            self.timeline_path,
            self.lorebook_path,
            self.scene_presets_path,
            self.volumes_path,
        ):
            if path.is_file():
                paths.append(path)
        for directory, pattern in (
            (self.characters_dir, "char_*.json"),
            (self.scenes_dir, "scene_*.json"),
            (self.locations_dir, "loc_*.json"),
            (self.factions_dir, "fac_*.json"),
            (self.items_dir, "item_*.json"),
            (self.facts_dir, "fact_*.json"),
            (self.events_dir, "chunk_*.json"),
            (self.summaries_dir, "sum_*.json"),
            (self.proposals_dir, "prop_*.json"),
            (self.commitments_dir, "cmt_*.json"),
            (self.threads_dir, "thr_*.json"),
            (self.chapters_dir, "*.md"),
        ):
            if directory.is_dir():
                paths.extend(sorted(directory.glob(pattern)))
        if self.chapter_index_path.is_file():
            paths.append(self.chapter_index_path)
        if self.avatars_dir.is_dir():
            for path in sorted(self.avatars_dir.iterdir()):
                if path.is_file() and AVATAR_FILE_RE.fullmatch(path.name):
                    paths.append(path)
        return paths

    def normalize_story_relative(self, raw_path: Path | str) -> str | None:
        """公开的允许路径检查；非法时返回 None（历史恢复过滤用）。"""
        try:
            return self._norm_story_relative(raw_path)
        except StateError:
            return None

    def _norm_story_relative(self, raw_path: Path | str) -> str:
        candidate = Path(raw_path)
        if candidate.is_absolute():
            try:
                candidate = candidate.resolve().relative_to(self.data_dir)
            except ValueError as exc:
                raise StateError(f"故事树路径越界：{raw_path!r}") from exc
        relative = PurePosixPath(candidate.as_posix())
        if relative.is_absolute() or ".." in relative.parts:
            raise StateError(f"故事树路径越界：{raw_path!r}")
        text = relative.as_posix()
        if text in _STORY_SINGLE_FILES:
            return text
        parts = relative.parts
        if len(parts) == 2 and parts[0] in _STORY_DIRS:
            name = parts[1]
            if parts[0] == "characters":
                if name.endswith(".json") and CHARACTER_ID_RE.fullmatch(
                    name[:-5]
                ):
                    return text
            elif parts[0] == "scenes":
                if name.endswith(".json") and SCENE_ID_RE.fullmatch(
                    name[:-5]
                ):
                    return text
            elif parts[0] == "locations":
                if name.endswith(".json") and LOCATION_ID_RE.fullmatch(
                    name[:-5]
                ):
                    return text
            elif parts[0] == "factions":
                if name.endswith(".json") and FACTION_ID_RE.fullmatch(
                    name[:-5]
                ):
                    return text
            elif parts[0] == "items":
                if name.endswith(".json") and ITEM_ID_RE.fullmatch(
                    name[:-5]
                ):
                    return text
            elif parts[0] == "facts":
                if name.endswith(".json") and FACT_ID_RE.fullmatch(
                    name[:-5]
                ):
                    return text
            elif parts[0] == "events":
                if name.endswith(".json") and _EVENT_CHUNK_RE.fullmatch(
                    name[:-5]
                ):
                    return text
            elif parts[0] == "summaries":
                if name.endswith(".json") and SUMMARY_ID_RE.fullmatch(
                    name[:-5]
                ):
                    return text
            elif parts[0] == "proposals":
                if name.endswith(".json") and PROPOSAL_ID_RE.fullmatch(
                    name[:-5]
                ):
                    return text
            elif (
                parts[0] == "chapters"
                and (
                    name == "index.json"
                    or (name.endswith(".md") and name not in {".md", "..md"})
                )
            ):
                return text
        if (
            len(parts) == 3
            and parts[0] == "assets"
            and parts[1] == "avatars"
            and AVATAR_FILE_RE.fullmatch(parts[2])
        ):
            return text
        if (
            len(parts) == 2
            and parts[0] == "narrative"
            and parts[1] == "volumes.json"
        ):
            return text
        if (
            len(parts) == 3
            and parts[0] == "narrative"
            and parts[1] == "commitments"
            and parts[2].endswith(".json")
            and COMMITMENT_ID_RE.fullmatch(parts[2][:-5])
        ):
            return text
        if (
            len(parts) == 3
            and parts[0] == "narrative"
            and parts[1] == "threads"
            and parts[2].endswith(".json")
            and THREAD_ID_RE.fullmatch(parts[2][:-5])
        ):
            return text
        raise StateError(f"不允许的故事文件路径：{text}")

    # -------------------------------------------------------------- Prompt 覆盖
    def prompt_override_path(self, name: str) -> Path:
        if not PROMPT_NAME_RE.fullmatch(name):
            raise ValueError(f"非法 Prompt 名称：{name!r}")
        return self.prompts_dir / name

    def read_prompt_override(self, name: str) -> str | None:
        path = self.prompt_override_path(name)
        with self._commit_lock:
            if not path.is_file():
                return None
            return path.read_text(encoding="utf-8")

    def write_prompt_override(self, name: str, content: str) -> Path:
        path = self.prompt_override_path(name)
        with self._commit_lock:
            self._atomic_write_text(path, content)
        return path

    def delete_prompt_override(self, name: str) -> bool:
        path = self.prompt_override_path(name)
        with self._commit_lock:
            if not path.is_file():
                return False
            path.unlink()
            return True

    def list_prompt_overrides(self) -> dict[str, str]:
        with self._commit_lock:
            if not self.prompts_dir.is_dir():
                return {}
            result: dict[str, str] = {}
            for path in sorted(self.prompts_dir.glob("*.j2")):
                if PROMPT_NAME_RE.fullmatch(path.name):
                    result[path.name] = path.read_text(encoding="utf-8")
            return result

    def archive_prompt_override(self, name: str, content: str) -> Path:
        """把旧覆盖写入 `<prompts>/.history/<name>/<timestamp>.j2`。"""
        if not PROMPT_NAME_RE.fullmatch(name):
            raise ValueError(f"非法 Prompt 名称：{name!r}")
        directory = self.prompt_history_dir / name
        timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        path = directory / f"{timestamp}_{uuid.uuid4().hex[:8]}.j2"
        with self._commit_lock:
            self._atomic_write_text(path, content)
        return path

    def list_prompt_history(self, name: str) -> list[Path]:
        if not PROMPT_NAME_RE.fullmatch(name):
            raise ValueError(f"非法 Prompt 名称：{name!r}")
        directory = self.prompt_history_dir / name
        with self._commit_lock:
            if not directory.is_dir():
                return []
            return sorted(directory.glob("*.j2"), reverse=True)

    def prune_prompt_history(self, name: str, keep: int = 20) -> None:
        if keep < 1:
            raise ValueError("keep 必须大于 0")
        history = self.list_prompt_history(name)
        for path in history[keep:]:
            with suppress(OSError):
                path.unlink()

    # -------------------------------------------------------------- 模板
    def template_path(self, template_id: str) -> Path:
        if not TEMPLATE_ID_RE.fullmatch(template_id):
            raise ValueError(f"非法模板 ID：{template_id!r}")
        return self.templates_dir / template_id

    def template_exists(self, template_id: str) -> bool:
        path = self.template_path(template_id)
        return (path / "template.json").is_file()

    def list_template_ids(self) -> list[str]:
        with self._commit_lock:
            if not self.templates_dir.is_dir():
                return []
            result: list[str] = []
            for path in sorted(self.templates_dir.iterdir()):
                if not path.is_dir() or path.name.startswith("."):
                    continue
                if TEMPLATE_ID_RE.fullmatch(path.name) and (
                    path / "template.json"
                ).is_file():
                    result.append(path.name)
            return result

    def read_template_tree(self, template_id: str) -> dict[str, bytes]:
        root = self.template_path(template_id)
        with self._commit_lock:
            if not (root / "template.json").is_file():
                raise FileNotFoundError(f"模板不存在：{template_id}")
            result: dict[str, bytes] = {}
            for path in sorted(root.rglob("*")):
                if path.is_symlink():
                    raise StateError(f"模板中不允许符号链接：{path}")
                if not path.is_file():
                    continue
                relative = path.relative_to(root).as_posix()
                result[relative] = path.read_bytes()
            return result

    def save_template_tree(
        self,
        template_id: str,
        files: Mapping[str, bytes | str],
        *,
        overwrite: bool = False,
    ) -> Path:
        """先写临时目录再原子替换，避免留下半成品模板。"""
        target = self.template_path(template_id)
        staging = self.templates_dir / (
            f"{_TEMPLATE_STAGING_PREFIX}{uuid.uuid4().hex}"
        )
        trash: Path | None = None
        try:
            staging.mkdir(parents=True, exist_ok=False)
            for raw_relative, raw_payload in files.items():
                relative = PurePosixPath(raw_relative)
                if (
                    relative.is_absolute()
                    or ".." in relative.parts
                    or not relative.parts
                ):
                    raise StateError(f"模板路径越界：{raw_relative!r}")
                payload = (
                    raw_payload.encode("utf-8")
                    if isinstance(raw_payload, str)
                    else raw_payload
                )
                destination = staging / Path(relative.as_posix())
                # 逐文件原子写；staging 本身尚未对用户可见。
                self._atomic_write_bytes(destination, payload)
            with self._commit_lock:
                if target.exists():
                    if not overwrite:
                        raise FileExistsError(f"模板已存在：{template_id}")
                    trash = self.templates_dir / (
                        f"{_TEMPLATE_TRASH_PREFIX}{uuid.uuid4().hex}"
                    )
                    os.replace(target, trash)
                os.replace(staging, target)
            if trash is not None:
                shutil.rmtree(trash, ignore_errors=True)
            return target
        except Exception:
            shutil.rmtree(staging, ignore_errors=True)
            if trash is not None:
                if not target.exists() and trash.exists():
                    # 新模板尚未落位：把旧模板从 trash 原子还原，绝不删除。
                    try:
                        os.replace(trash, target)
                    except OSError:
                        logger.exception(
                            "模板覆盖失败且旧模板还原失败，旧模板保留在 %s",
                            trash,
                        )
                elif target.exists():
                    # 新模板已落位，旧模板才允许清理。
                    shutil.rmtree(trash, ignore_errors=True)
            raise

    def delete_template_tree(self, template_id: str) -> None:
        target = self.template_path(template_id)
        with self._commit_lock:
            if not target.is_dir():
                raise FileNotFoundError(f"模板不存在：{template_id}")
            trash = self.templates_dir / (
                f"{_TEMPLATE_TRASH_PREFIX}{uuid.uuid4().hex}"
            )
            os.replace(target, trash)
        shutil.rmtree(trash, ignore_errors=True)

    # -------------------------------------------------------------- 导出 / 备份
    def write_export(self, filename: str, payload: bytes) -> Path:
        safe_name = Path(filename).name
        if not safe_name or safe_name != filename:
            raise ValueError(f"非法导出文件名：{filename!r}")
        path = self.exports_dir / safe_name
        with self._commit_lock:
            self._atomic_write_bytes(path, payload)
        return path

    def prune_exports(self, keep: int = 20) -> None:
        if keep < 1:
            return
        with self._commit_lock:
            if not self.exports_dir.is_dir():
                return
            files = sorted(
                (path for path in self.exports_dir.glob("*.zip") if path.is_file()),
                key=lambda path: path.stat().st_mtime,
                reverse=True,
            )
            for path in files[keep:]:
                with suppress(OSError):
                    path.unlink()

    def backup_story_tree(self, label: str) -> Path:
        slug = (
            re.sub(r"[^\w\-]+", "_", label.strip(), flags=re.UNICODE).strip("_")
            or "backup"
        )
        timestamp = datetime.now(UTC)
        destination = self.backups_dir / (
            f"{slug}_{timestamp.strftime('%Y%m%dT%H%M%S%fZ')}_"
            f"{uuid.uuid4().hex[:8]}"
        )
        with self._commit_lock:
            destination.mkdir(parents=True, exist_ok=False)
            try:
                for relative, payload in self.story_tree().items():
                    self._atomic_write_bytes(destination / relative, payload)
                self._atomic_write_json(
                    destination / "_backup.json",
                    {
                        "created_at": timestamp.isoformat(),
                        "reason": label,
                        "files": sorted(self.story_tree()),
                    },
                )
            except Exception:
                shutil.rmtree(destination, ignore_errors=True)
                raise
        return destination

    def prune_backups(self, keep: int = 5) -> None:
        if keep < 1:
            return
        with self._commit_lock:
            if not self.backups_dir.is_dir():
                return
            directories = sorted(
                (
                    path
                    for path in self.backups_dir.iterdir()
                    if path.is_dir() and not path.name.startswith("migrate_")
                ),
                key=lambda path: path.stat().st_mtime,
                reverse=True,
            )
            for path in directories[keep:]:
                shutil.rmtree(path, ignore_errors=True)

    def prune_snapshots(
        self,
        keep: int = 10,
        max_age_days: int = 30,
    ) -> None:
        """仅保留最近 N 个手动快照，并删除超过 `max_age_days` 的旧快照。"""
        if keep < 1:
            return
        cutoff = datetime.now(UTC) - timedelta(days=max(1, max_age_days))
        with self._commit_lock:
            if not self.snapshots_dir.is_dir():
                return
            directories = sorted(
                (
                    path
                    for path in self.snapshots_dir.iterdir()
                    if path.is_dir()
                ),
                key=lambda path: path.stat().st_mtime,
                reverse=True,
            )
            for index, path in enumerate(directories):
                modified = datetime.fromtimestamp(
                    path.stat().st_mtime, tz=UTC
                )
                if index >= keep or modified < cutoff:
                    shutil.rmtree(path, ignore_errors=True)

    # ------------------------------------------------------------------ 内部
    def _snapshot_sources(self) -> list[Path]:
        sources: list[Path] = []
        for path in (
            self.world_path,
            self.power_system_path,
            self.timeline_path,
            self.lorebook_path,
            self.scene_presets_path,
            self.volumes_path,
        ):
            if path.is_file():
                sources.append(path)
        for directory, pattern in (
            (self.characters_dir, "char_*.json"),
            (self.scenes_dir, "scene_*.json"),
            (self.locations_dir, "loc_*.json"),
            (self.factions_dir, "fac_*.json"),
            (self.items_dir, "item_*.json"),
            (self.facts_dir, "fact_*.json"),
            (self.events_dir, "chunk_*.json"),
            (self.summaries_dir, "sum_*.json"),
            (self.proposals_dir, "prop_*.json"),
            (self.commitments_dir, "cmt_*.json"),
            (self.threads_dir, "thr_*.json"),
            (self.chapters_dir, "*.md"),
        ):
            if directory.is_dir():
                sources.extend(sorted(directory.glob(pattern)))
        if self.chapter_index_path.is_file():
            sources.append(self.chapter_index_path)
        if self.avatars_dir.is_dir():
            for path in sorted(self.avatars_dir.iterdir()):
                if path.is_file() and AVATAR_FILE_RE.fullmatch(path.name):
                    sources.append(path)
        return sources

    def _load_character_file(self, path: Path) -> Character:
        try:
            character = Character.model_validate(self._read_json(path))
        except ValidationError as exc:
            raise StateError(f"角色存档校验失败：{path}\n{exc}") from exc
        if character.id != path.stem:
            raise StateError(
                f"角色 ID 与文件名不一致：{path.name} 声明为 {character.id!r}"
            )
        return character

    def _load_scene_file(self, path: Path) -> Scene:
        try:
            scene = Scene.model_validate(self._read_json(path))
        except ValidationError as exc:
            raise StateError(
                f"场景存档校验失败：{path}\n{exc}\n{_LEGACY_SCHEMA_HINT}"
            ) from exc
        if scene.scene_id != path.stem:
            raise StateError(
                f"场景 ID 与文件名不一致：{path.name} 声明为 {scene.scene_id!r}"
            )
        return scene

    def _load_location_file(self, path: Path) -> Location:
        try:
            loc = Location.model_validate(self._read_json(path))
        except ValidationError as exc:
            raise StateError(f"地点存档校验失败：{path}\n{exc}") from exc
        if loc.id != path.stem:
            raise StateError(
                f"地点 ID 与文件名不一致：{path.name} 声明为 {loc.id!r}"
            )
        return loc

    def _load_faction_file(self, path: Path) -> Faction:
        try:
            fac = Faction.model_validate(self._read_json(path))
        except ValidationError as exc:
            raise StateError(f"势力存档校验失败：{path}\n{exc}") from exc
        if fac.id != path.stem:
            raise StateError(
                f"势力 ID 与文件名不一致：{path.name} 声明为 {fac.id!r}"
            )
        return fac

    def _load_item_file(self, path: Path) -> Item:
        try:
            item = Item.model_validate(self._read_json(path))
        except ValidationError as exc:
            raise StateError(f"物品存档校验失败：{path}\n{exc}") from exc
        if item.id != path.stem:
            raise StateError(
                f"物品 ID 与文件名不一致：{path.name} 声明为 {item.id!r}"
            )
        return item

    def _load_fact_file(self, path: Path) -> Fact:
        try:
            fact = Fact.model_validate(self._read_json(path))
        except ValidationError as exc:
            raise StateError(f"事实存档校验失败：{path}\n{exc}") from exc
        if fact.id != path.stem:
            raise StateError(
                f"事实 ID 与文件名不一致：{path.name} 声明为 {fact.id!r}"
            )
        return fact

    def _load_event_chunk_file(self, path: Path) -> EventChunk:
        try:
            chunk = EventChunk.model_validate(self._read_json(path))
        except ValidationError as exc:
            raise StateError(f"事件分块校验失败：{path}\n{exc}") from exc
        expected_stem = f"chunk_{chunk.chunk_index:06d}"
        if expected_stem != path.stem:
            raise StateError(
                f"事件分块文件名与 chunk_index 不一致："
                f"{path.name} 声明为 {chunk.chunk_index}"
            )
        return chunk

    def _load_summary_file(self, path: Path) -> SummaryNode:
        try:
            summary = SummaryNode.model_validate(self._read_json(path))
        except ValidationError as exc:
            raise StateError(f"摘要节点校验失败：{path}\n{exc}") from exc
        if summary.id != path.stem:
            raise StateError(
                f"摘要 ID 与文件名不一致：{path.name} 声明为 {summary.id!r}"
            )
        return summary

    def _load_proposal_file(self, path: Path) -> Proposal:
        try:
            proposal = Proposal.model_validate(self._read_json(path))
        except ValidationError as exc:
            raise StateError(f"提案存档校验失败：{path}\n{exc}") from exc
        if proposal.id != path.stem:
            raise StateError(
                f"提案 ID 与文件名不一致：{path.name} 声明为 {proposal.id!r}"
            )
        return proposal

    def _load_commitment_file(self, path: Path) -> Commitment:
        try:
            commitment = Commitment.model_validate(self._read_json(path))
        except ValidationError as exc:
            raise StateError(f"世界级约定存档校验失败：{path}\n{exc}") from exc
        if commitment.id != path.stem:
            raise StateError(
                f"约定 ID 与文件名不一致：{path.name} 声明为 {commitment.id!r}"
            )
        return commitment

    def _load_thread_file(self, path: Path) -> Thread:
        try:
            thread = Thread.model_validate(self._read_json(path))
        except ValidationError as exc:
            raise StateError(f"伏笔存档校验失败：{path}\n{exc}") from exc
        if thread.id != path.stem:
            raise StateError(
                f"伏笔 ID 与文件名不一致：{path.name} 声明为 {thread.id!r}"
            )
        return thread

    @staticmethod
    def _read_json(path: Path) -> dict[str, Any]:
        try:
            raw = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            raise
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise StateError(f"JSON 解析失败：{path}\n{exc}") from exc
        if not isinstance(payload, dict):
            raise StateError(f"JSON 顶层必须是对象：{path}")
        return payload

    @staticmethod
    def _atomic_write_json(path: Path, payload: Mapping[str, Any]) -> None:
        """先写唯一 .tmp，fsync 后再 os.replace 原子替换。"""
        path.parent.mkdir(parents=True, exist_ok=True)
        with _path_lock(path):
            descriptor, tmp_name = tempfile.mkstemp(
                dir=path.parent,
                prefix=f".{path.name}.",
                suffix=".tmp",
            )
            tmp_path = Path(tmp_name)
            try:
                with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                    json.dump(payload, handle, ensure_ascii=False, indent=2)
                    handle.write("\n")
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(tmp_path, path)
                _fsync_directory(path.parent)
            finally:
                tmp_path.unlink(missing_ok=True)

    @staticmethod
    def _atomic_write_text(path: Path, text: str) -> None:
        """先写唯一 .tmp，fsync 后再 os.replace 原子替换。"""
        path.parent.mkdir(parents=True, exist_ok=True)
        with _path_lock(path):
            descriptor, tmp_name = tempfile.mkstemp(
                dir=path.parent,
                prefix=f".{path.name}.",
                suffix=".tmp",
            )
            tmp_path = Path(tmp_name)
            try:
                with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                    handle.write(text)
                    if not text.endswith("\n"):
                        handle.write("\n")
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(tmp_path, path)
                _fsync_directory(path.parent)
            finally:
                tmp_path.unlink(missing_ok=True)

    @staticmethod
    def _atomic_write_bytes(path: Path, payload: bytes) -> None:
        """事务备份与回滚使用的二进制原子写入。"""
        path.parent.mkdir(parents=True, exist_ok=True)
        with _path_lock(path):
            descriptor, tmp_name = tempfile.mkstemp(
                dir=path.parent,
                prefix=f".{path.name}.",
                suffix=".tmp",
            )
            tmp_path = Path(tmp_name)
            try:
                with os.fdopen(descriptor, "wb") as handle:
                    handle.write(payload)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(tmp_path, path)
                _fsync_directory(path.parent)
            finally:
                tmp_path.unlink(missing_ok=True)

    @staticmethod
    def _require_character_id(character_id: str) -> None:
        if not CHARACTER_ID_RE.fullmatch(character_id):
            raise ValueError(f"非法角色 ID：{character_id!r}")

    @staticmethod
    def _require_scene_id(scene_id: str) -> None:
        if not SCENE_ID_RE.fullmatch(scene_id):
            raise ValueError(f"非法场景 ID：{scene_id!r}")

    @staticmethod
    def _require_chapter_id(chapter_id: str) -> None:
        if not CHAPTER_ID_RE.fullmatch(chapter_id):
            raise ValueError(f"非法章节 ID：{chapter_id!r}")

    @staticmethod
    def _require_location_id(location_id: str) -> None:
        if not LOCATION_ID_RE.fullmatch(location_id):
            raise ValueError(f"非法地点 ID：{location_id!r}")

    @staticmethod
    def _require_faction_id(faction_id: str) -> None:
        if not FACTION_ID_RE.fullmatch(faction_id):
            raise ValueError(f"非法势力 ID：{faction_id!r}")

    @staticmethod
    def _require_item_id(item_id: str) -> None:
        if not ITEM_ID_RE.fullmatch(item_id):
            raise ValueError(f"非法物品 ID：{item_id!r}")

    @staticmethod
    def _require_fact_id(fact_id: str) -> None:
        if not FACT_ID_RE.fullmatch(fact_id):
            raise ValueError(f"非法事实 ID：{fact_id!r}")

    @staticmethod
    def _require_summary_id(summary_id: str) -> None:
        if not SUMMARY_ID_RE.fullmatch(summary_id):
            raise ValueError(f"非法摘要 ID：{summary_id!r}")

    @staticmethod
    def _require_proposal_id(proposal_id: str) -> None:
        if not PROPOSAL_ID_RE.fullmatch(proposal_id):
            raise ValueError(f"非法提案 ID：{proposal_id!r}")

    @staticmethod
    def _require_commitment_id(commitment_id: str) -> None:
        if not COMMITMENT_ID_RE.fullmatch(commitment_id):
            raise ValueError(f"非法约定 ID：{commitment_id!r}")

    @staticmethod
    def _require_thread_id(thread_id: str) -> None:
        if not THREAD_ID_RE.fullmatch(thread_id):
            raise ValueError(f"非法伏笔 ID：{thread_id!r}")
