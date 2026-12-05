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
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import ValidationError

from app.config import get_settings
from app.schemas.character import Character
from app.schemas.common import CHAPTER_ID_RE, CHARACTER_ID_RE, SCENE_ID_RE
from app.schemas.scene import Scene
from app.schemas.timeline import Timeline
from app.schemas.world import World

logger = logging.getLogger(__name__)

_LEGACY_SCHEMA_HINT = (
    "若存档来自旧版 schema（世界 / 场景生命周期重构前），"
    "请先备份 backend/data/，再按 README 的重置流程恢复初始剧本。"
)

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
    timeline: Timeline | None = None
    characters: Sequence[Character] = ()
    scene: Scene | None = None
    chapter: tuple[str, str] | None = None
    allow_immutable_core_change: bool = False


@dataclass(frozen=True)
class _PendingWrite:
    path: Path
    kind: Literal["json", "text"]
    payload: Mapping[str, Any] | str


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
        self.snapshots_dir = self.data_dir / "snapshots"
        # 事务 journal：每次多文件提交一个子目录，成功后删除。
        self.transactions_dir = self.data_dir / ".transactions"
        # 读快照与写事务共用的短锁。它在同步落盘阶段持有，不跨越 LLM await。
        self._commit_lock = threading.RLock()
        self._recover_pending_transactions()

    # ------------------------------------------------------------------ 路径
    @property
    def world_path(self) -> Path:
        return self.data_dir / "world.json"

    @property
    def timeline_path(self) -> Path:
        return self.data_dir / "timeline.json"

    def character_path(self, character_id: str) -> Path:
        self._require_character_id(character_id)
        return self.characters_dir / f"{character_id}.json"

    def scene_path(self, scene_id: str) -> Path:
        self._require_scene_id(scene_id)
        return self.scenes_dir / f"{scene_id}.json"

    def chapter_path(self, chapter_id: str) -> Path:
        self._require_chapter_id(chapter_id)
        return self.chapters_dir / f"{chapter_id}.md"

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
        """场景首次落盘前自动快照，随后原子写入场景文件。"""
        path = self.scene_path(scene.scene_id)
        with self._commit_lock:
            if path.exists():
                raise FileExistsError(f"场景已存在，拒绝覆盖：{scene.scene_id}")
            self.snapshot(f"before_{scene.scene_id}")
            self.save_scene(scene)
        return path

    def save_scene(self, scene: Scene) -> None:
        with self._commit_lock:
            self._atomic_write_json(
                self.scene_path(scene.scene_id),
                scene.model_dump(mode="json"),
            )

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

    # ------------------------------------------------------------------ 章节
    def save_chapter(self, chapter_id: str, markdown: str) -> Path:
        """原子写入 Markdown 章节，返回文件路径。"""
        path = self.chapter_path(chapter_id)
        with self._commit_lock:
            self._atomic_write_text(path, markdown)
        return path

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

        def add(path: Path, kind: Literal["json", "text"], payload: Any) -> None:
            if path in seen:
                raise StateError(f"同一事务重复写入路径：{path}")
            seen.add(path)
            pending.append(_PendingWrite(path=path, kind=kind, payload=payload))

        if writes.world is not None:
            add(self.world_path, "json", writes.world.model_dump(mode="json"))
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
        if writes.scene is not None:
            add(
                self.scene_path(writes.scene.scene_id),
                "json",
                writes.scene.model_dump(mode="json"),
            )
        if writes.chapter is not None:
            chapter_id, markdown = writes.chapter
            add(self.chapter_path(chapter_id), "text", markdown)

        if not pending:
            return

        with self._commit_lock:
            # 上次进程若在事务中途崩溃，先回滚，再允许新的提交。
            self._recover_pending_transactions()
            self._ensure_immutable_cores(
                writes.characters,
                allow=writes.allow_immutable_core_change,
            )
            self._commit_locked(pending)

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

    def _commit_locked(self, pending: Sequence[_PendingWrite]) -> None:
        transaction_id = uuid.uuid4().hex
        tx_dir = self.transactions_dir / transaction_id
        backup_dir = tx_dir / "backup"
        entries: list[dict[str, Any]] = []
        applied = False

        try:
            tx_dir.mkdir(parents=True, exist_ok=False)
            for write in pending:
                relative = write.path.relative_to(self.data_dir)
                existed = write.path.is_file()
                backup_relative: str | None = None
                if existed:
                    backup_path = backup_dir / relative
                    self._atomic_write_bytes(
                        backup_path,
                        write.path.read_bytes(),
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
                else:
                    assert isinstance(write.payload, str)
                    self._atomic_write_text(write.path, write.payload)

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
            return destination

    def snapshot_before_scene(self, scene_id: str) -> Path:
        self._require_scene_id(scene_id)
        return self.snapshot(f"before_{scene_id}")

    # ------------------------------------------------------------------ 内部
    def _snapshot_sources(self) -> list[Path]:
        sources: list[Path] = []
        for path in (self.world_path, self.timeline_path):
            if path.is_file():
                sources.append(path)
        for directory, pattern in (
            (self.characters_dir, "char_*.json"),
            (self.scenes_dir, "scene_*.json"),
            (self.chapters_dir, "*.md"),
        ):
            if directory.is_dir():
                sources.extend(sorted(directory.glob(pattern)))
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
