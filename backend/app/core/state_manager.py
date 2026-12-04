"""本地 JSON 存档的唯一读写入口：原子落盘、快照与 Schema 校验。"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import threading
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from app.config import get_settings
from app.schemas.character import Character
from app.schemas.common import CHAPTER_ID_RE, CHARACTER_ID_RE, SCENE_ID_RE
from app.schemas.scene import Scene
from app.schemas.timeline import Timeline
from app.schemas.world import World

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
        payload = self._read_json(self.world_path)
        try:
            return World.model_validate(payload)
        except ValidationError as exc:
            raise StateError(f"世界存档校验失败：{self.world_path}\n{exc}") from exc

    def save_world(self, world: World) -> None:
        self._atomic_write_json(self.world_path, world.model_dump(mode="json"))

    # ------------------------------------------------------------------ 角色
    def load_character(self, character_id: str) -> Character:
        path = self.character_path(character_id)
        if not path.exists():
            raise FileNotFoundError(f"角色存档不存在：{path}")
        return self._load_character_file(path)

    def list_characters(self) -> list[Character]:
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
        with _path_lock(path):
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
        path = self.scene_path(scene_id)
        if not path.exists():
            raise FileNotFoundError(f"场景存档不存在：{path}")
        return self._load_scene_file(path)

    def list_scenes(self) -> list[Scene]:
        if not self.scenes_dir.is_dir():
            return []
        return [
            self._load_scene_file(path)
            for path in sorted(self.scenes_dir.glob("scene_*.json"))
        ]

    def create_scene(self, scene: Scene) -> Path:
        """场景首次落盘前自动快照，随后原子写入场景文件。"""
        path = self.scene_path(scene.scene_id)
        with _path_lock(path):
            if path.exists():
                raise FileExistsError(f"场景已存在，拒绝覆盖：{scene.scene_id}")
            self.snapshot(f"before_{scene.scene_id}")
            self.save_scene(scene)
        return path

    def save_scene(self, scene: Scene) -> None:
        path = self.scene_path(scene.scene_id)
        self._atomic_write_json(path, scene.model_dump(mode="json"))

    # ------------------------------------------------------------------ 时间轴
    def load_timeline(self) -> Timeline:
        if not self.timeline_path.exists():
            return Timeline()
        try:
            return Timeline.model_validate(self._read_json(self.timeline_path))
        except ValidationError as exc:
            raise StateError(
                f"时间轴存档校验失败：{self.timeline_path}\n{exc}"
            ) from exc

    def save_timeline(self, timeline: Timeline) -> None:
        self._atomic_write_json(
            self.timeline_path,
            timeline.model_dump(mode="json"),
        )

    # ------------------------------------------------------------------ 章节
    def save_chapter(self, chapter_id: str, markdown: str) -> Path:
        """原子写入 Markdown 章节，返回文件路径。"""
        path = self.chapter_path(chapter_id)
        self._atomic_write_text(path, markdown)
        return path

    # ------------------------------------------------------------------ 快照
    def snapshot(self, reason: str) -> Path:
        """把 world / characters / scenes / chapters / timeline 复制到快照目录。"""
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
            raise StateError(f"场景存档校验失败：{path}\n{exc}") from exc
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
