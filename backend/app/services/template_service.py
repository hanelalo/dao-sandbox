"""剧本 / 世界观模板：保存、导出、导入与激活。"""

from __future__ import annotations

import io
import json
import logging
import stat
import zipfile
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

from pydantic import ValidationError

from app.config import (
    APP_VERSION,
    FIXTURES_DIR,
    SCHEMA_VERSION,
    Settings,
    get_settings,
)
from app.core.avatar_utils import (
    AVATAR_FILE_RE,
    validate_avatar_filename_and_bytes,
)
from app.core.context_builder import ContextBuilder, ContextIsolationError
from app.core.state_manager import StateManager
from app.schemas.chapter import ChapterIndex
from app.schemas.character import Character
from app.schemas.entities import Faction, Item, Location, PowerSystem
from app.schemas.events import EventChunk, SummaryNode
from app.schemas.knowledge import Fact
from app.schemas.lore import Lorebook
from app.schemas.manifest import DataManifest, parse_version
from app.schemas.narrative import Commitment, Thread, VolumeLibrary
from app.schemas.preset import ScenePresetLibrary
from app.schemas.proposals import Proposal
from app.schemas.scene import Scene
from app.schemas.template import (
    TemplateCreateRequest,
    TemplateDetail,
    TemplateManifest,
    TemplateSummary,
)
from app.schemas.timeline import Timeline
from app.schemas.world import World
from app.services.errors import (
    InvalidOperationError,
    OperationConflictError,
    ReadOnlyTemplateError,
    ResourceNotFoundError,
    TemplateError,
)
from app.services.history_service import HistoryService
from app.services.lore_service import LoreService

logger = logging.getLogger(__name__)

BUILTIN_TEMPLATE_ID = "initial"
# 与 `GET /api/templates/current/export` 路由冲突，禁止用户创建同名模板。
RESERVED_TEMPLATE_IDS = frozenset({"current"})
_BUILTIN_MANIFEST_SUFFIX = "_template.json"

# zip 炸弹防御：正常 JSON/Markdown 的压缩比远低于此阈值。
_MAX_ZIP_COMPRESSION_RATIO = 200
_ZIP_READ_CHUNK = 64 * 1024

_TEMPLATE_SINGLE_FILES = {
    "template.json",
    "world.json",
    "power_system.json",
    "lorebook.json",
    "timeline.json",
    "scene_presets.json",
}


class TemplateService:
    def __init__(
        self,
        *,
        state: StateManager,
        history: HistoryService,
        settings: Settings | None = None,
        context: ContextBuilder | None = None,
    ) -> None:
        self._state = state
        self._history = history
        self._settings = settings or get_settings()
        self._context = context or ContextBuilder()

    # ------------------------------------------------------------------ 查询
    def list_templates(self) -> list[TemplateSummary]:
        summaries: list[TemplateSummary] = []
        builtin_ids = self._builtin_template_ids()
        for builtin_id in builtin_ids:
            try:
                summaries.append(self._builtin_summary(builtin_id))
            except (OSError, ValidationError, TemplateError) as exc:
                logger.warning("跳过损坏的内置模板 %s：%s", builtin_id, exc)
        builtin_set = set(builtin_ids)
        for template_id in self._state.list_template_ids():
            if template_id in builtin_set:
                continue
            try:
                files = self._state.read_template_tree(template_id)
                summaries.append(self._summary_from_files(template_id, files))
            except (OSError, ValidationError, TemplateError) as exc:
                logger.warning("跳过损坏的用户模板 %s：%s", template_id, exc)
        return summaries

    def detail(self, template_id: str) -> TemplateDetail:
        files = self._read_template_files(template_id)
        manifest = self._validate_template_files(files, expected_id=template_id)
        world = self._optional_world(files)
        return TemplateDetail(
            manifest=manifest,
            world_title=world.meta.title if world else "",
            world_tone=world.meta.tone if world else "",
            character_count=self._count(files, "characters/"),
            scene_count=self._count(files, "scenes/"),
            has_timeline="timeline.json" in files,
            has_lorebook="lorebook.json" in files,
        )

    # ------------------------------------------------------------------ 保存
    def save_current(self, request: TemplateCreateRequest) -> TemplateSummary:
        if request.id in self._builtin_template_ids():
            raise ReadOnlyTemplateError(f"不能覆盖内置模板 {request.id}")
        if request.id in RESERVED_TEMPLATE_IDS:
            raise InvalidOperationError(
                f"模板 ID {request.id!r} 为系统保留，不能用于用户模板"
            )
        if self._state.template_exists(request.id) and not request.overwrite:
            raise OperationConflictError(f"模板已存在：{request.id}")
        files = self._build_current_files(request)
        self._validate_template_files(files, expected_id=request.id)
        # 即使 include_history=false（模板不含 scenes/），也要用当前场景
        # 校验现有 Lorebook，避免把已污染的存档保存成模板。
        self._validate_template_lore(
            files,
            extra_scenes=self._state.list_scenes(),
        )
        self._state.save_template_tree(
            request.id,
            files,
            overwrite=request.overwrite,
        )
        return self._summary_from_files(request.id, files)

    def _build_current_files(
        self,
        request: TemplateCreateRequest,
    ) -> dict[str, bytes]:
        story = self._state.story_tree()
        if "world.json" not in story:
            raise TemplateError("当前存档缺少 world.json，无法保存模板")
        manifest = TemplateManifest(
            id=request.id,
            name=request.name,
            description=request.description,
            schema_version=SCHEMA_VERSION,
            source_app_version=APP_VERSION,
            tags=request.tags,
            builtin=False,
        )
        files: dict[str, bytes] = {
            "template.json": _json_bytes(
                manifest.model_dump(mode="json")
            ),
            "world.json": story["world.json"],
            "lorebook.json": story.get(
                "lorebook.json",
                _json_bytes(Lorebook().model_dump(mode="json")),
            ),
            "scene_presets.json": story.get(
                "scene_presets.json",
                _json_bytes(ScenePresetLibrary().model_dump(mode="json")),
            ),
        }
        for path, payload in story.items():
            if (
                path.startswith("characters/")
                or path.startswith("assets/avatars/")
                or path.startswith("locations/")
                or path.startswith("factions/")
                or path.startswith("items/")
                or path == "power_system.json"
            ):
                files[path] = payload
            elif path.startswith("facts/"):
                fact = Fact.model_validate_json(payload)
                if request.include_history or fact.scope_scene_id is None:
                    files[path] = payload
            elif path.startswith("narrative/commitments/"):
                files[path] = payload
        if "narrative/volumes.json" in story:
            if request.include_history:
                files["narrative/volumes.json"] = story[
                    "narrative/volumes.json"
                ]
            else:
                lib = VolumeLibrary.model_validate_json(
                    story["narrative/volumes.json"]
                )
                stripped = VolumeLibrary(
                    volumes=[
                        vol.model_copy(
                            update={
                                "summary_id": None,
                                "arcs": [
                                    arc.model_copy(
                                        update={
                                            "scene_ids": [],
                                            "summary_id": None,
                                        }
                                    )
                                    for arc in vol.arcs
                                ],
                            }
                        )
                        for vol in lib.volumes
                    ]
                )
                files["narrative/volumes.json"] = _json_bytes(
                    stripped.model_dump(mode="json")
                )
        if request.include_history:
            files["timeline.json"] = story.get(
                "timeline.json",
                _json_bytes(Timeline().model_dump(mode="json")),
            )
            for path, payload in story.items():
                if (
                    path.startswith("scenes/")
                    or path.startswith("chapters/")
                    or path.startswith("events/")
                    or path.startswith("summaries/")
                    or path.startswith("narrative/threads/")
                ):
                    files[path] = payload
                elif path.startswith("proposals/"):
                    proposal = Proposal.model_validate_json(payload)
                    # 已处理（accepted / rejected）的提案不进入模板包（docs/07 §5.1）。
                    if proposal.status == "pending":
                        files[path] = payload
        return files

    def delete(self, template_id: str) -> None:
        if template_id in self._builtin_template_ids():
            raise ReadOnlyTemplateError("内置模板只读，不能删除")
        if not self._state.template_exists(template_id):
            raise ResourceNotFoundError(f"模板不存在：{template_id}")
        self._state.delete_template_tree(template_id)

    # ------------------------------------------------------------------ 导出
    def export(self, template_id: str) -> Path:
        files = self._read_template_files(template_id)
        payload = _zip_files(template_id, files)
        path = self._state.write_export(f"{template_id}.zip", payload)
        self._state.prune_exports(self._settings.export_max_count)
        return path

    def export_current(self) -> Path:
        # 导出是只读动作，不写故事状态；真正的隔离闸门在导入/激活路径上，
        # 因此此处不因当前 Lorebook 被污染而阻断导出。
        world = self._state.load_world()
        request = TemplateCreateRequest(
            id="current",
            name=world.meta.title,
            description="当前存档导出",
            include_history=True,
        )
        files = self._build_current_files(request)
        self._validate_template_files(files, expected_id="current")
        payload = _zip_files("current", files)
        path = self._state.write_export("current.zip", payload)
        self._state.prune_exports(self._settings.export_max_count)
        return path

    # ------------------------------------------------------------------ 导入
    def import_zip(
        self,
        data: bytes,
        *,
        overwrite: bool = False,
    ) -> TemplateSummary:
        limit = self._settings.template_zip_max_bytes
        if len(data) > limit:
            raise TemplateError(f"zip 超过 {limit} 字节上限")
        try:
            archive = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile as exc:
            raise TemplateError("上传文件不是合法 zip") from exc

        stored: dict[str, bytes] = {}
        with archive:
            files, manifest = self._read_zip(archive)
            template_id = manifest.id
            if template_id in self._builtin_template_ids():
                raise ReadOnlyTemplateError(
                    f"不能导入与内置模板同名的模板：{template_id}"
                )
            if template_id in RESERVED_TEMPLATE_IDS:
                raise TemplateError(
                    f"模板 ID {template_id!r} 为系统保留，不能导入"
                )
            if self._state.template_exists(template_id) and not overwrite:
                raise OperationConflictError(f"模板已存在：{template_id}")

            validated = self._validate_template_files(
                files,
                expected_id=template_id,
            )
            # 导入/激活同样必须通过 Lorebook 信息隔离安检，避免绕过写入路径。
            self._validate_template_lore(files)
            # 导入的用户模板永远不是 builtin，并升级到当前 schema。
            migrated = validated.model_copy(
                update={
                    "schema_version": SCHEMA_VERSION,
                    "builtin": False,
                }
            )
            stored = dict(files)
            stored["template.json"] = _json_bytes(
                migrated.model_dump(mode="json")
            )
            # 只由 StateManager 暂存并原子替换，不再向 data/imports/ 直写。
            self._state.save_template_tree(
                template_id,
                stored,
                overwrite=overwrite,
            )
        return self._summary_from_files(template_id, stored)

    def _read_zip(
        self,
        archive: zipfile.ZipFile,
    ) -> tuple[dict[str, bytes], TemplateManifest]:
        infos = [info for info in archive.infolist() if not info.is_dir()]
        if len(infos) > self._settings.template_zip_max_files:
            raise TemplateError("zip 文件数超过限制")
        total_uncompressed = 0
        raw_entries: dict[str, zipfile.ZipInfo] = {}
        for info in infos:
            name = info.filename
            if name.startswith("__MACOSX/") or name.endswith(".DS_Store"):
                continue
            if "\\" in name or "\x00" in name:
                raise TemplateError(f"zip 包含非法路径：{name!r}")
            pure = PurePosixPath(name)
            if pure.is_absolute() or ".." in pure.parts:
                raise TemplateError(f"zip 包含路径穿越：{name!r}")
            mode = (info.external_attr >> 16) & 0o170000
            if mode == stat.S_IFLNK:
                raise TemplateError(f"zip 不允许符号链接：{name}")
            if pure.suffix not in {".json", ".md", ".png", ".jpg", ".webp"}:
                raise TemplateError(f"zip 包含不允许的文件类型：{name}")
            if info.file_size < 0 or info.compress_size < 0:
                raise TemplateError(f"zip 条目大小非法：{name}")
            if info.file_size > 0 and info.compress_size == 0:
                raise TemplateError(f"zip 条目压缩信息异常：{name}")
            if (
                info.compress_size > 0
                and info.file_size
                > info.compress_size * _MAX_ZIP_COMPRESSION_RATIO
            ):
                raise TemplateError(f"zip 条目压缩比异常：{name}")
            total_uncompressed += info.file_size
            if total_uncompressed > (
                self._settings.template_zip_max_uncompressed_bytes
            ):
                raise TemplateError("zip 解压后体积超过限制")
            raw_entries[name] = info
        if not raw_entries:
            raise TemplateError("zip 为空")
        prefix = _detect_root_prefix(set(raw_entries))
        if prefix is None:
            raise TemplateError("zip 根目录必须包含 template.json")
        files: dict[str, bytes] = {}
        actual_uncompressed = 0
        max_uncompressed = self._settings.template_zip_max_uncompressed_bytes
        for name, info in raw_entries.items():
            relative = name[len(prefix) :]
            if not relative:
                continue
            remaining = max_uncompressed - actual_uncompressed
            try:
                payload = self._read_zip_entry(
                    archive,
                    info,
                    name=name,
                    remaining=remaining,
                )
            except TemplateError:
                raise
            except (zipfile.BadZipFile, RuntimeError, OSError) as exc:
                raise TemplateError(f"读取 zip 条目失败：{name}") from exc
            actual_uncompressed += len(payload)
            if actual_uncompressed > max_uncompressed:
                raise TemplateError("zip 实际解压体积超过限制")
            if relative in files:
                raise TemplateError(f"zip 包含重复文件：{relative}")
            files[relative] = payload
        manifest = self._validate_template_files(files)
        return files, manifest

    @staticmethod
    def _read_zip_entry(
        archive: zipfile.ZipFile,
        info: zipfile.ZipInfo,
        *,
        name: str,
        remaining: int,
    ) -> bytes:
        """有界读取单个条目，避免声明大小造假导致解压后超限。"""
        chunks: list[bytes] = []
        total = 0
        limit = max(0, remaining) + 1
        with archive.open(info) as handle:
            while total < limit:
                chunk = handle.read(
                    min(_ZIP_READ_CHUNK, limit - total)
                )
                if not chunk:
                    break
                total += len(chunk)
                if total > remaining:
                    raise TemplateError(
                        f"zip 条目实际解压体积超过限制：{name}"
                    )
                chunks.append(chunk)
        return b"".join(chunks)

    # ------------------------------------------------------------------ 激活
    def activate(self, template_id: str, *, confirm: bool) -> None:
        if not confirm:
            raise InvalidOperationError("激活模板必须显式 confirm=true")
        active = [
            scene
            for scene in self._state.list_scenes()
            if scene.status in {"ACTIVE", "SUSPENDED"}
        ]
        if active:
            raise OperationConflictError(
                f"存在未结算的场景 {active[0].scene_id}（{active[0].status}），"
                "请先喊卡结算"
            )
        files = self._read_template_files(template_id)
        manifest = self._validate_template_files(
            files,
            expected_id=template_id,
        )
        # 激活会直接覆盖当前故事树，必须在任何写盘/备份前完成隔离安检。
        self._validate_template_lore(files)
        world = World.model_validate_json(files["world.json"])
        lorebook = (
            Lorebook.model_validate_json(files["lorebook.json"])
            if "lorebook.json" in files
            else Lorebook()
        )
        timeline = (
            Timeline.model_validate_json(files["timeline.json"])
            if "timeline.json" in files
            else Timeline()
        )
        scene_presets = (
            ScenePresetLibrary.model_validate_json(files["scene_presets.json"])
            if "scene_presets.json" in files
            else ScenePresetLibrary()
        )
        characters: list[bytes] = [
            payload
            for path, payload in files.items()
            if path.startswith("characters/")
        ]

        # Git 不可用时仍允许激活：磁盘备份是硬性要求，历史提交是尽力而为。
        self._history.commit(
            "pre_activate",
            summary=f"before activate {template_id}",
            extra={"template": template_id},
            required=False,
            allow_empty=True,
        )
        self._state.backup_story_tree(f"activate_{template_id}")
        self._state.prune_backups(self._settings.backup_max_count)

        data_manifest = DataManifest(
            schema_version=SCHEMA_VERSION,
            app_version=APP_VERSION,
            created_at=manifest.created_at,
            updated_at=datetime.now(UTC),
        )
        targets: dict[str, bytes] = {
            "manifest.json": _json_bytes(
                data_manifest.model_dump(mode="json")
            ),
            "world.json": _json_bytes(world.model_dump(mode="json")),
            "lorebook.json": _json_bytes(
                lorebook.model_dump(mode="json")
            ),
            "timeline.json": _json_bytes(
                timeline.model_dump(mode="json")
            ),
            "scene_presets.json": _json_bytes(
                scene_presets.model_dump(mode="json")
            ),
        }
        for payload in characters:
            character = Character.model_validate_json(payload)
            targets[f"characters/{character.id}.json"] = payload
        for path, payload in files.items():
            if (
                path.startswith("scenes/")
                or path.startswith("chapters/")
                or path.startswith("assets/avatars/")
                or path.startswith("locations/")
                or path.startswith("factions/")
                or path.startswith("items/")
                or path.startswith("facts/")
                or path.startswith("events/")
                or path.startswith("summaries/")
                or path.startswith("proposals/")
                or path.startswith("narrative/")
                or path == "power_system.json"
            ):
                targets[path] = payload
        self._state.replace_story_tree(
            targets,
            delete_missing=True,
            reason=f"activate:{template_id}",
        )
        if parse_version(manifest.schema_version) < parse_version(SCHEMA_VERSION):
            # 老版本模板激活后自动迁移实体底座（power_system / locations / factions）
            old_manifest = data_manifest.model_copy(
                update={"schema_version": manifest.schema_version}
            )
            self._state._atomic_write_json(
                self._state.manifest_path,
                old_manifest.model_dump(mode="json"),
            )
            self._state.ensure_manifest()
        self._history.commit(
            "activate",
            summary=f"activate template {template_id}",
            extra={"template": template_id},
            required=False,
        )

    # ------------------------------------------------------------------ 内部
    def _validate_template_lore(
        self,
        files: Mapping[str, bytes],
        *,
        extra_scenes: Sequence[Scene] = (),
    ) -> None:
        """对模板内 Lorebook 复用 LoreService 的公开词条隔离安检。

        `extra_scenes` 用于“保存当前存档为模板”：即使 `include_history`
        为 false（模板不含 scenes/），也必须用当前场景校验现有 Lorebook。
        """
        world = World.model_validate_json(files["world.json"])
        scene_by_id: dict[str, Scene] = {
            scene.scene_id: scene for scene in extra_scenes
        }
        for path, payload in files.items():
            if path.startswith("scenes/"):
                scene = Scene.model_validate_json(payload)
                scene_by_id[scene.scene_id] = scene
        scenes = list(scene_by_id.values())
        lorebook = (
            Lorebook.model_validate_json(files["lorebook.json"])
            if "lorebook.json" in files
            else Lorebook()
        )
        prior_public_rumors = [
            rumor.content for rumor in world.macro_state.public_rumors
        ]
        try:
            LoreService.validate_with_context(
                self._context,
                world,
                scenes,
                lorebook.entries,
                prior_public_rumors,
            )
        except InvalidOperationError as exc:
            raise TemplateError(
                f"模板 Lorebook 未通过信息隔离安检：{exc}"
            ) from exc

    def _builtin_template_ids(self) -> list[str]:
        if not FIXTURES_DIR.is_dir():
            return []
        discovered: list[str] = []
        for path in sorted(FIXTURES_DIR.glob(f"*{_BUILTIN_MANIFEST_SUFFIX}")):
            if not path.is_file():
                continue
            template_id = path.name[: -len(_BUILTIN_MANIFEST_SUFFIX)]
            if not template_id:
                continue
            if (FIXTURES_DIR / template_id).is_dir():
                discovered.append(template_id)
        if BUILTIN_TEMPLATE_ID in discovered:
            discovered.remove(BUILTIN_TEMPLATE_ID)
            discovered.insert(0, BUILTIN_TEMPLATE_ID)
        return discovered

    def _read_template_files(self, template_id: str) -> dict[str, bytes]:
        if template_id in self._builtin_template_ids():
            return self._read_builtin_tree(template_id)
        files = self._state.read_template_tree(template_id)
        self._validate_template_files(files, expected_id=template_id)
        return files

    def _read_builtin_tree(self, template_id: str) -> dict[str, bytes]:
        manifest_path = FIXTURES_DIR / f"{template_id}{_BUILTIN_MANIFEST_SUFFIX}"
        story_dir = FIXTURES_DIR / template_id
        try:
            manifest = TemplateManifest.model_validate_json(
                manifest_path.read_bytes()
            )
        except (OSError, ValidationError) as exc:
            raise TemplateError(f"内置模板清单缺失或损坏：{template_id}") from exc
        files: dict[str, bytes] = {
            "template.json": _json_bytes(
                manifest.model_dump(mode="json")
            ),
        }
        if not story_dir.is_dir():
            raise TemplateError(f"内置剧本目录缺失：{template_id}")
        for path in sorted(story_dir.rglob("*")):
            if not path.is_file() or path.is_symlink():
                continue
            relative = path.relative_to(story_dir).as_posix()
            if _template_relative_allowed(relative):
                files[relative] = path.read_bytes()
        files.setdefault(
            "lorebook.json",
            _json_bytes(Lorebook().model_dump(mode="json")),
        )
        files.setdefault(
            "scene_presets.json",
            _json_bytes(ScenePresetLibrary().model_dump(mode="json")),
        )
        return files

    def _builtin_summary(
        self,
        template_id: str = BUILTIN_TEMPLATE_ID,
    ) -> TemplateSummary:
        files = self._read_builtin_tree(template_id)
        return self._summary_from_files(template_id, files)

    def _summary_from_files(
        self,
        template_id: str,
        files: Mapping[str, bytes],
    ) -> TemplateSummary:
        manifest = self._validate_template_files(files, expected_id=template_id)
        return TemplateSummary(
            id=manifest.id,
            name=manifest.name,
            description=manifest.description,
            schema_version=manifest.schema_version,
            source_app_version=manifest.source_app_version,
            created_at=manifest.created_at,
            tags=manifest.tags,
            builtin=template_id in self._builtin_template_ids(),
            character_count=self._count(files, "characters/"),
            scene_count=self._count(files, "scenes/"),
        )

    def _validate_template_files(
        self,
        files: Mapping[str, bytes],
        *,
        expected_id: str | None = None,
    ) -> TemplateManifest:
        raw_manifest = files.get("template.json")
        if raw_manifest is None:
            raise TemplateError("模板缺少 template.json")
        try:
            manifest = TemplateManifest.model_validate_json(raw_manifest)
        except ValidationError as exc:
            raise TemplateError(f"template.json 校验失败：{exc}") from exc
        if expected_id is not None and manifest.id != expected_id:
            raise TemplateError(
                f"模板 id 与目录不一致：{manifest.id} != {expected_id}"
            )
        try:
            if parse_version(manifest.schema_version) > parse_version(
                SCHEMA_VERSION
            ):
                raise TemplateError(
                    f"模板 schema_version {manifest.schema_version} "
                    f"高于当前 {SCHEMA_VERSION}"
                )
        except ValueError as exc:
            raise TemplateError(str(exc)) from exc
        if "world.json" not in files:
            raise TemplateError("模板缺少 world.json")
        world: World | None = None
        presets: ScenePresetLibrary | None = None
        for relative, payload in files.items():
            if not _template_relative_allowed(relative):
                raise TemplateError(f"模板包含不允许的文件：{relative}")
            try:
                if relative == "world.json":
                    world = World.model_validate_json(payload)
                elif relative == "power_system.json":
                    PowerSystem.model_validate_json(payload)
                elif relative == "lorebook.json":
                    Lorebook.model_validate_json(payload)
                elif relative == "timeline.json":
                    Timeline.model_validate_json(payload)
                elif relative == "scene_presets.json":
                    presets = ScenePresetLibrary.model_validate_json(payload)
                elif relative.startswith("locations/"):
                    loc = Location.model_validate_json(payload)
                    if loc.id != Path(relative).stem:
                        raise TemplateError(
                            f"地点 ID 与文件名不一致：{relative}"
                        )
                elif relative.startswith("factions/"):
                    fac = Faction.model_validate_json(payload)
                    if fac.id != Path(relative).stem:
                        raise TemplateError(
                            f"势力 ID 与文件名不一致：{relative}"
                        )
                elif relative.startswith("items/"):
                    item = Item.model_validate_json(payload)
                    if item.id != Path(relative).stem:
                        raise TemplateError(
                            f"物品 ID 与文件名不一致：{relative}"
                        )
                elif relative.startswith("facts/"):
                    fact = Fact.model_validate_json(payload)
                    if fact.id != Path(relative).stem:
                        raise TemplateError(
                            f"事实 ID 与文件名不一致：{relative}"
                        )
                elif relative.startswith("events/"):
                    chunk = EventChunk.model_validate_json(payload)
                    if f"chunk_{chunk.chunk_index:06d}" != Path(relative).stem:
                        raise TemplateError(
                            f"事件分块索引与文件名不一致：{relative}"
                        )
                elif relative.startswith("summaries/"):
                    summary = SummaryNode.model_validate_json(payload)
                    if summary.id != Path(relative).stem:
                        raise TemplateError(
                            f"摘要 ID 与文件名不一致：{relative}"
                        )
                elif relative.startswith("proposals/"):
                    proposal = Proposal.model_validate_json(payload)
                    if proposal.id != Path(relative).stem:
                        raise TemplateError(
                            f"提案 ID 与文件名不一致：{relative}"
                        )
                elif relative == "narrative/volumes.json":
                    VolumeLibrary.model_validate_json(payload)
                elif relative.startswith("narrative/commitments/"):
                    cmt = Commitment.model_validate_json(payload)
                    if cmt.id != Path(relative).stem:
                        raise TemplateError(
                            f"约定 ID 与文件名不一致：{relative}"
                        )
                elif relative.startswith("narrative/threads/"):
                    thr = Thread.model_validate_json(payload)
                    if thr.id != Path(relative).stem:
                        raise TemplateError(
                            f"伏笔 ID 与文件名不一致：{relative}"
                        )
                elif relative.startswith("characters/"):
                    character = Character.model_validate_json(payload)
                    if character.id != Path(relative).stem:
                        raise TemplateError(
                            f"角色 ID 与文件名不一致：{relative}"
                        )
                elif relative.startswith("scenes/"):
                    scene = Scene.model_validate_json(payload)
                    if scene.scene_id != Path(relative).stem:
                        raise TemplateError(
                            f"场景 ID 与文件名不一致：{relative}"
                        )
                elif relative == "chapters/index.json":
                    ChapterIndex.model_validate_json(payload)
                elif relative.startswith("chapters/"):
                    payload.decode("utf-8")
                elif relative.startswith("assets/avatars/"):
                    validate_avatar_filename_and_bytes(
                        Path(relative).name,
                        payload,
                    )
            except (ValidationError, ValueError) as exc:
                raise TemplateError(
                    f"模板文件 {relative} 校验失败：{exc}"
                ) from exc
            except UnicodeDecodeError as exc:
                raise TemplateError(
                    f"章节文件不是 UTF-8：{relative}"
                ) from exc
        if world is not None and presets is not None:
            for preset in presets.presets:
                try:
                    self._context.assert_scene_setup_safe(
                        world,
                        preset.to_validation_scene(),
                    )
                except ContextIsolationError as exc:
                    raise TemplateError(
                        f"模板场景预设 {preset.name} 未通过信息隔离安检：{exc}"
                    ) from exc
        return manifest

    @staticmethod
    def _optional_world(files: Mapping[str, bytes]) -> World | None:
        payload = files.get("world.json")
        if payload is None:
            return None
        try:
            return World.model_validate_json(payload)
        except ValidationError:
            return None

    @staticmethod
    def _count(files: Mapping[str, bytes], prefix: str) -> int:
        return sum(1 for path in files if path.startswith(prefix))


def _template_relative_allowed(relative: str) -> bool:
    if relative in _TEMPLATE_SINGLE_FILES:
        return True
    pure = PurePosixPath(relative)
    if (
        len(pure.parts) == 3
        and pure.parts[0] == "assets"
        and pure.parts[1] == "avatars"
        and AVATAR_FILE_RE.fullmatch(pure.parts[2])
    ):
        return True
    if len(pure.parts) == 2 and pure.parts == ("narrative", "volumes.json"):
        return True
    if (
        len(pure.parts) == 3
        and pure.parts[0] == "narrative"
        and pure.parts[1] == "commitments"
        and pure.parts[2].startswith("cmt_")
        and pure.parts[2].endswith(".json")
    ):
        return True
    if (
        len(pure.parts) == 3
        and pure.parts[0] == "narrative"
        and pure.parts[1] == "threads"
        and pure.parts[2].startswith("thr_")
        and pure.parts[2].endswith(".json")
    ):
        return True
    if len(pure.parts) != 2:
        return False
    directory, name = pure.parts
    if directory == "characters":
        return name.startswith("char_") and name.endswith(".json")
    if directory == "scenes":
        return name.startswith("scene_") and name.endswith(".json")
    if directory == "locations":
        return name.startswith("loc_") and name.endswith(".json")
    if directory == "factions":
        return name.startswith("fac_") and name.endswith(".json")
    if directory == "items":
        return name.startswith("item_") and name.endswith(".json")
    if directory == "facts":
        return name.startswith("fact_") and name.endswith(".json")
    if directory == "events":
        return name.startswith("chunk_") and name.endswith(".json")
    if directory == "summaries":
        return name.startswith("sum_") and name.endswith(".json")
    if directory == "proposals":
        return name.startswith("prop_") and name.endswith(".json")
    if directory == "chapters":
        return name == "index.json" or name.endswith(".md")
    return False


def _detect_root_prefix(names: set[str]) -> str | None:
    if "template.json" in names:
        return ""
    roots = {name.split("/", 1)[0] for name in names if "/" in name}
    if len(roots) != 1:
        return None
    root = roots.pop()
    prefix = f"{root}/"
    if f"{prefix}template.json" not in names:
        return None
    if any(not name.startswith(prefix) for name in names):
        return None
    return prefix


def _zip_files(root: str, files: Mapping[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(
        buffer,
        mode="w",
        compression=zipfile.ZIP_DEFLATED,
    ) as archive:
        for relative, payload in sorted(files.items()):
            archive.writestr(f"{root}/{relative}", payload)
    return buffer.getvalue()


def _json_bytes(payload: Any) -> bytes:
    return (
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    ).encode("utf-8")
