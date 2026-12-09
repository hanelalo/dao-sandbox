"""时光机：独立的 `<data_dir>/.git` 故事仓库。

红线：只允许 `git add/commit/branch/symbolic-ref/show/ls-tree/...` 等
不修改工作区的命令；绝不使用 `git checkout` / `git reset --hard` /
`git clean`。恢复内容一律经 `StateManager.replace_story_tree()`。
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
import subprocess
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError

from app.config import APP_VERSION, SCHEMA_VERSION, Settings, get_settings
from app.core.avatar_utils import validate_avatar_filename_and_bytes
from app.core.context_builder import ContextBuilder
from app.core.state_manager import StateManager
from app.schemas.chapter import ChapterIndex
from app.schemas.character import Character
from app.schemas.common import BRANCH_NAME_RE
from app.schemas.entities import Faction, Item, Location, PowerSystem
from app.schemas.events import EventChunk, SummaryNode
from app.schemas.history import (
    BranchInfo,
    CommitDiffFile,
    CommitDiffResult,
    CommitInfo,
    HistoryOverview,
    RestoreResult,
)
from app.schemas.knowledge import Fact
from app.schemas.lore import Lorebook
from app.schemas.manifest import DataManifest
from app.schemas.narrative import Commitment, Thread, VolumeLibrary
from app.schemas.preset import ScenePresetLibrary
from app.schemas.proposals import Proposal
from app.schemas.scene import Scene
from app.schemas.timeline import Timeline
from app.schemas.world import World
from app.services.errors import (
    HistoryError,
    HistoryUnavailableError,
    InvalidOperationError,
    OperationConflictError,
)
from app.services.lore_service import LoreService

logger = logging.getLogger(__name__)

GITIGNORE_CONTENT = """# 非故事状态，不进入时光机
usage.json
prompts/
templates/
exports/
backups/
snapshots/
.cache/
.transactions/
imports/
*.tmp
.DS_Store
"""

_SHA_RE = re.compile(r"^[0-9a-fA-F]{4,40}$")
# 记录分隔使用 NUL：Git 提交信息不允许 NUL，避免正文中的控制字符破坏解析。
_COMMIT_FORMAT = "%H%x1f%aI%x1f%B%x00"
_METADATA_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]+")
_METADATA_KEY_RE = re.compile(r"[a-z_]+")


def _sanitize_metadata(value: str) -> str:
    """把换行/控制字符压成空格，防止伪造提交字段或破坏记录分隔。"""
    return _METADATA_CONTROL_RE.sub(" ", value).strip()


class HistoryService:
    def __init__(
        self,
        *,
        state: StateManager,
        settings: Settings | None = None,
        context: ContextBuilder | None = None,
    ) -> None:
        self._state = state
        self._settings = settings or get_settings()
        self._context = context or ContextBuilder()
        self.data_dir = state.data_dir
        self._git_executable = shutil.which("git")
        self._available = False
        self._initialized = False

    # ------------------------------------------------------------------ 自检
    @property
    def git_available(self) -> bool:
        return self._available

    def ensure_repo(self) -> bool:
        """初始化数据仓库；失败时降级（返回 False）而不是拒绝启动。"""
        if self._initialized:
            return self._available
        self._initialized = True
        if not self._settings.data_git_enabled:
            logger.info("DATA_GIT_ENABLED=false，时光机功能禁用")
            self._available = False
            return False
        if self._git_executable is None:
            logger.warning("未找到 git，时光机功能降级为不可用")
            self._available = False
            return False
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            if not (self.data_dir / ".git").is_dir():
                result = self._run(["init", "-b", "main"], check=False)
                if result.returncode != 0:
                    self._run(["init"], check=True)
                    self._run(
                        ["symbolic-ref", "HEAD", "refs/heads/main"],
                        check=False,
                    )
            self._write_gitignore()
            self._ensure_identity()
            self._available = True
            if not self._has_head():
                if self._has_pending_changes():
                    self._run(["add", "-A"], check=True)
                    self._run(
                        [
                            "commit",
                            "-m",
                            self._build_message(
                                operation="initial",
                                summary="imported baseline",
                            ),
                        ],
                        check=True,
                    )
            else:
                dirty = self._dirty_files()
                if dirty:
                    logger.warning(
                        "数据仓库存在未提交变更（%s 个文件），"
                        "不会自动提交未知变更",
                        len(dirty),
                    )
            return True
        except (OSError, subprocess.SubprocessError, HistoryError) as exc:
            logger.warning("数据仓库初始化失败，时光机不可用：%s", exc)
            self._available = False
            return False

    def _write_gitignore(self) -> None:
        path = self.data_dir / ".gitignore"
        if not path.exists():
            path.write_text(GITIGNORE_CONTENT, encoding="utf-8")

    def _ensure_identity(self) -> None:
        for key, value in (
            ("user.name", "DaoSandbox"),
            ("user.email", "daosandbox@localhost"),
        ):
            current = self._run(
                ["config", "--local", key],
                check=False,
            )
            if current.returncode != 0 or not current.stdout.strip():
                self._run(["config", "--local", key, value], check=True)

    def _has_head(self) -> bool:
        result = self._run(
            ["rev-parse", "--verify", "HEAD"],
            check=False,
        )
        return result.returncode == 0

    def _has_pending_changes(self) -> bool:
        return bool(self._dirty_files())

    def _dirty_files(self) -> list[str]:
        result = self._run(
            ["status", "--porcelain"],
            check=False,
        )
        if result.returncode != 0:
            return []
        return [
            line[3:].strip()
            for line in result.stdout.splitlines()
            if line.strip()
        ]

    # ------------------------------------------------------------------ 提交
    def commit(
        self,
        operation: str,
        *,
        summary: str | None = None,
        scene_id: str | None = None,
        day: int | None = None,
        extra: Mapping[str, str] | None = None,
        required: bool = False,
        allow_empty: bool = False,
    ) -> CommitInfo | None:
        if not self.ensure_repo():
            if required:
                raise HistoryUnavailableError(
                    "Git 不可用，无法创建历史检查点"
                )
            return None
        if day is None:
            day = self._current_day()
        message = self._build_message(
            operation=operation,
            summary=summary or operation,
            scene_id=scene_id,
            day=day,
            extra=extra,
        )
        try:
            self._run(["add", "-A"], check=True)
            if not allow_empty:
                staged = self._run(
                    ["diff", "--cached", "--quiet"],
                    check=False,
                )
                if staged.returncode == 0:
                    # 没有变化：不制造空提交。
                    return self._head_commit()
            self._run(
                ["commit", "-m", message, *(["--allow-empty"] if allow_empty else [])],
                check=True,
            )
        except (OSError, HistoryError, subprocess.SubprocessError) as exc:
            logger.error("Git 提交失败（operation=%s）：%s", operation, exc)
            if required:
                raise HistoryError(f"历史记录提交失败：{exc}") from exc
            return None
        return self._head_commit()

    def manual_commit(self, summary: str | None = None) -> CommitInfo:
        info = self.commit(
            "manual",
            summary=summary or "手动保存检查点",
            required=True,
            allow_empty=True,
        )
        if info is None:
            raise HistoryError("历史记录提交失败")
        return info

    def _build_message(
        self,
        *,
        operation: str,
        summary: str,
        scene_id: str | None = None,
        day: int | None = None,
        extra: Mapping[str, str] | None = None,
    ) -> str:
        safe_operation = _sanitize_metadata(operation) or "operation"
        safe_summary = _sanitize_metadata(summary) or safe_operation
        lines = [
            f"[dao-sandbox] {safe_operation}: {safe_summary}",
            "",
            f"operation={safe_operation}",
        ]
        if scene_id:
            lines.append(f"scene={_sanitize_metadata(scene_id)}")
        if day is not None:
            lines.append(f"day={day}")
        lines.append(f"schema={SCHEMA_VERSION}")
        lines.append(f"prompt_rev={self.prompt_rev()}")
        for key, value in sorted((extra or {}).items()):
            safe_key = _sanitize_metadata(key)
            if not _METADATA_KEY_RE.fullmatch(safe_key):
                continue
            lines.append(f"{safe_key}={_sanitize_metadata(value)}")
        return "\n".join(lines)

    def prompt_rev(self) -> str:
        digest = hashlib.sha256()
        defaults = self._context_default_prompts()
        for default_name, default_bytes in defaults:
            digest.update(b"default:")
            digest.update(default_name.encode("utf-8"))
            digest.update(default_bytes)
        overrides = sorted(self._state.list_prompt_overrides().items())
        for override_name, override_text in overrides:
            digest.update(b"override:")
            digest.update(override_name.encode("utf-8"))
            digest.update(override_text.encode("utf-8"))
        return digest.hexdigest()[:12]

    def _context_default_prompts(self) -> list[tuple[str, bytes]]:
        prompt_dir = Path(__file__).resolve().parents[1] / "prompts"
        result: list[tuple[str, bytes]] = []
        if prompt_dir.is_dir():
            for path in sorted(prompt_dir.glob("*.j2")):
                result.append((path.name, path.read_bytes()))
        return result

    def _current_day(self) -> int | None:
        try:
            return self._state.load_world().clock.current_day
        except Exception:
            return None

    # ------------------------------------------------------------------ 查询
    def list_commits(self, limit: int = 100) -> list[CommitInfo]:
        if not self.ensure_repo():
            return []
        result = self._run(
            ["log", f"--pretty=format:{_COMMIT_FORMAT}", f"-n{max(1, limit)}"],
            check=False,
        )
        if result.returncode != 0:
            return []
        commits: list[CommitInfo] = []
        for chunk in result.stdout.split("\x00"):
            chunk = chunk.strip("\n")
            if not chunk:
                continue
            parts = chunk.split("\x1f", 2)
            if len(parts) != 3:
                continue
            sha, date_text, body = parts
            commits.append(self._parse_commit(sha, date_text, body))
        return commits

    def _parse_commit(self, sha: str, date_text: str, body: str) -> CommitInfo:
        lines = [line for line in body.splitlines()]
        subject = lines[0].strip() if lines else ""
        summary = subject
        if subject.startswith("[dao-sandbox]"):
            summary = subject.removeprefix("[dao-sandbox]").strip()
            if ": " in summary:
                summary = summary.split(": ", 1)[1]
            elif summary.startswith(":"):
                summary = summary[1:].strip()
        summary = _sanitize_metadata(summary)
        fields: dict[str, str] = {}
        for line in lines[1:]:
            if "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = _sanitize_metadata(key)
            if _METADATA_KEY_RE.fullmatch(key):
                fields[key] = _sanitize_metadata(value)
        operation = fields.get("operation", "unknown")
        try:
            committed_at = datetime.fromisoformat(date_text)
        except ValueError:
            committed_at = datetime.now(UTC)
        day: int | None = None
        if fields.get("day", "").isdigit():
            day = int(fields["day"])
        known = {
            "operation",
            "scene",
            "day",
            "schema",
            "prompt_rev",
        }
        return CommitInfo(
            sha=sha,
            short_sha=sha[:8],
            summary=summary,
            operation=operation,
            scene_id=fields.get("scene"),
            day=day,
            schema_version=fields.get("schema"),
            prompt_rev=fields.get("prompt_rev"),
            extra={
                key: value
                for key, value in fields.items()
                if key not in known
            },
            committed_at=committed_at,
        )

    def list_branches(self) -> list[BranchInfo]:
        if not self.ensure_repo():
            return []
        current = self.current_branch()
        result = self._run(
            [
                "for-each-ref",
                "--format=%(refname:short)%1f%(objectname)",
                "refs/heads",
            ],
            check=False,
        )
        if result.returncode != 0:
            return []
        branches: list[BranchInfo] = []
        for line in result.stdout.splitlines():
            if "\x1f" not in line:
                continue
            name, sha = line.split("\x1f", 1)
            branches.append(
                BranchInfo(
                    name=name,
                    sha=sha,
                    short_sha=sha[:8],
                    is_current=name == current,
                )
            )
        return branches

    def current_branch(self) -> str | None:
        result = self._run(
            ["symbolic-ref", "--short", "HEAD"],
            check=False,
        )
        if result.returncode != 0:
            return None
        return result.stdout.strip() or None

    def overview(self, *, commit_limit: int = 100) -> HistoryOverview:
        available = self.ensure_repo()
        if not available:
            return HistoryOverview(git_available=False)
        dirty = self._dirty_files()
        return HistoryOverview(
            commits=self.list_commits(commit_limit),
            branches=self.list_branches(),
            current_branch=self.current_branch(),
            dirty=bool(dirty),
            dirty_files=dirty[:200],
            git_available=True,
        )

    # ------------------------------------------------------------------ 恢复
    def restore(
        self,
        commit_sha: str,
        *,
        branch_name: str | None = None,
    ) -> RestoreResult:
        self._require_available()
        sha = self._resolve_commit(commit_sha)
        if branch_name is not None:
            self._validate_branch_name(branch_name)
            exists = self._run(
                ["rev-parse", "--verify", f"refs/heads/{branch_name}"],
                check=False,
            )
            if exists.returncode == 0:
                raise OperationConflictError(f"分支已存在：{branch_name}")
        files = self._read_story_tree_at(sha)

        created_branch = False
        if branch_name is not None:
            # 在改写工作区之前创建分支；即使后续失败也不会留下“数据已恢复
            # 但分支/HEAD 不完整”的半成品状态。
            self._run(["branch", branch_name, sha], check=True)
            created_branch = True

        branch = self.current_branch()
        try:
            self.commit(
                "pre_restore",
                summary=f"restore to {sha[:8]}",
                extra={"target": sha[:8]},
                required=True,
                allow_empty=True,
            )
            self._state.replace_story_tree(
                files,
                delete_missing=True,
                reason=f"restore:{sha[:8]}",
            )
        except Exception:
            if created_branch and branch_name is not None:
                self._run(["branch", "-D", branch_name], check=False)
            raise
        if branch_name is not None:
            self._run(
                ["symbolic-ref", "HEAD", f"refs/heads/{branch_name}"],
                check=True,
            )
            branch = branch_name
        new_commit = self.commit(
            "restore",
            summary=f"restore to {sha[:8]}",
            extra={"restored_from": sha[:8]},
            required=False,
            allow_empty=True,
        )
        return RestoreResult(
            restored_commit=sha,
            new_commit=new_commit.sha if new_commit else None,
            branch=branch,
        )

    def create_branch(self, name: str, from_commit: str) -> BranchInfo:
        self._require_available()
        self._validate_branch_name(name)
        sha = self._resolve_commit(from_commit)
        exists = self._run(
            ["rev-parse", "--verify", f"refs/heads/{name}"],
            check=False,
        )
        if exists.returncode == 0:
            raise OperationConflictError(f"分支已存在：{name}")
        self._run(["branch", name, sha], check=True)
        return BranchInfo(
            name=name,
            sha=sha,
            short_sha=sha[:8],
            is_current=name == self.current_branch(),
        )

    def switch_branch(self, name: str) -> RestoreResult:
        self._require_available()
        self._validate_branch_name(name)
        target = self._run(
            ["rev-parse", "--verify", f"refs/heads/{name}"],
            check=False,
        )
        if target.returncode != 0:
            raise InvalidOperationError(f"分支不存在：{name}")
        sha = target.stdout.strip()
        if name == self.current_branch():
            return RestoreResult(
                restored_commit=sha,
                new_commit=None,
                branch=name,
            )
        files = self._read_story_tree_at(sha)
        self.commit(
            "pre_restore",
            summary=f"switch to {name}",
            extra={"target_branch": name},
            required=True,
            allow_empty=True,
        )
        self._state.replace_story_tree(
            files,
            delete_missing=True,
            reason=f"switch:{name}",
        )
        self._run(
            ["symbolic-ref", "HEAD", f"refs/heads/{name}"],
            check=True,
        )
        new_commit = self.commit(
            "restore",
            summary=f"switch to {name}",
            extra={"branch": name},
            required=False,
            allow_empty=True,
        )
        return RestoreResult(
            restored_commit=sha,
            new_commit=new_commit.sha if new_commit else None,
            branch=name,
        )

    def delete_branch(self, name: str, *, force: bool = False) -> None:
        self._require_available()
        self._validate_branch_name(name)
        if name == self.current_branch():
            raise OperationConflictError("不能删除当前所在分支")
        flag = "-D" if force else "-d"
        result = self._run(["branch", flag, name], check=False)
        if result.returncode != 0:
            message = (result.stderr or result.stdout).strip()
            raise OperationConflictError(f"删除分支失败：{message}")

    def diff_summary(self, commit_sha: str) -> CommitDiffResult:
        self._require_available()
        sha = self._resolve_commit(commit_sha)
        numstat = self._run(
            ["diff-tree", "--root", "--no-commit-id", "--numstat", "-r", sha],
            check=False,
        )
        name_status = self._run(
            [
                "diff-tree",
                "--root",
                "--no-commit-id",
                "--name-status",
                "-r",
                sha,
            ],
            check=False,
        )
        status_by_path: dict[str, str] = {}
        if name_status.returncode == 0:
            for line in name_status.stdout.splitlines():
                parts = line.split("\t")
                if len(parts) >= 2:
                    status_by_path[parts[-1]] = parts[0]
        files: list[CommitDiffFile] = []
        if numstat.returncode == 0:
            for line in numstat.stdout.splitlines():
                parts = line.split("\t")
                if len(parts) != 3:
                    continue
                additions_text, deletions_text, path = parts
                files.append(
                    CommitDiffFile(
                        path=path,
                        status=status_by_path.get(path, "M"),
                        additions=(
                            int(additions_text)
                            if additions_text.isdigit()
                            else None
                        ),
                        deletions=(
                            int(deletions_text)
                            if deletions_text.isdigit()
                            else None
                        ),
                    )
                )
        return CommitDiffResult(sha=sha, files=files)

    # ------------------------------------------------------------------ 内部
    def _require_available(self) -> None:
        if not self.ensure_repo():
            raise HistoryUnavailableError(
                "Git 不可用，时光机功能已降级；其他功能不受影响"
            )

    def _validate_branch_name(self, name: str) -> None:
        if (
            not BRANCH_NAME_RE.fullmatch(name)
            or ".." in name
            or name.startswith("-")
            or name.endswith("/")
            or name.endswith(".lock")
        ):
            raise InvalidOperationError(
                f"非法分支名：{name!r}"
                "（只允许字母数字 . _ / -，不能以 - 开头或包含 ..）"
            )
        # 正则允许但 Git 拒绝的名字（如 "a." / "a//b"）必须提前 422，
        # 而不是等到 `git branch` 阶段才 500（那时数据可能已恢复一半）。
        check = self._run(
            ["check-ref-format", "--branch", name],
            check=False,
        )
        if check.returncode != 0:
            message = (check.stderr or check.stdout).strip()
            raise InvalidOperationError(
                f"非法分支名：{name!r}"
                + (f"（{message}）" if message else "")
            )

    def _resolve_commit(self, commit_sha: str) -> str:
        if not _SHA_RE.fullmatch(commit_sha):
            raise InvalidOperationError(f"非法提交 SHA：{commit_sha!r}")
        check = self._run(
            ["cat-file", "-e", f"{commit_sha}^{{commit}}"],
            check=False,
        )
        if check.returncode != 0:
            raise InvalidOperationError(f"提交不存在：{commit_sha}")
        resolved = self._run(["rev-parse", commit_sha], check=True)
        return resolved.stdout.strip()

    def _read_story_tree_at(self, sha: str) -> dict[str, bytes]:
        listing = self._run(
            ["ls-tree", "-r", "--name-only", sha],
            check=True,
        )
        files: dict[str, bytes] = {}
        for raw_path in listing.stdout.splitlines():
            raw_path = raw_path.strip()
            if not raw_path:
                continue
            relative = self._state.normalize_story_relative(raw_path)
            if relative is None:
                continue
            files[relative] = self._show_blob(sha, relative)
        if "world.json" not in files:
            raise InvalidOperationError(
                f"提交 {sha[:8]} 缺少 world.json，拒绝恢复"
            )
        self._validate_story_tree(files)
        return files

    def _show_blob(self, sha: str, path: str) -> bytes:
        result = self._run_bytes(["show", f"{sha}:{path}"], check=True)
        return result.stdout

    def _validate_story_tree(self, files: Mapping[str, bytes]) -> None:
        """内存中预校验；任何失败都返回 422 且不写盘。"""
        for path, payload in files.items():
            try:
                if path == "manifest.json":
                    DataManifest.model_validate_json(payload)
                elif path == "world.json":
                    World.model_validate_json(payload)
                elif path == "power_system.json":
                    PowerSystem.model_validate_json(payload)
                elif path == "timeline.json":
                    Timeline.model_validate_json(payload)
                elif path == "lorebook.json":
                    Lorebook.model_validate_json(payload)
                elif path == "scene_presets.json":
                    ScenePresetLibrary.model_validate_json(payload)
                elif path.startswith("locations/"):
                    loc = Location.model_validate_json(payload)
                    if loc.id != Path(path).stem:
                        raise ValueError("地点 ID 与文件名不一致")
                elif path.startswith("factions/"):
                    fac = Faction.model_validate_json(payload)
                    if fac.id != Path(path).stem:
                        raise ValueError("势力 ID 与文件名不一致")
                elif path.startswith("items/"):
                    item = Item.model_validate_json(payload)
                    if item.id != Path(path).stem:
                        raise ValueError("物品 ID 与文件名不一致")
                elif path.startswith("facts/"):
                    fact = Fact.model_validate_json(payload)
                    if fact.id != Path(path).stem:
                        raise ValueError("事实 ID 与文件名不一致")
                elif path.startswith("events/"):
                    chunk = EventChunk.model_validate_json(payload)
                    if f"chunk_{chunk.chunk_index:06d}" != Path(path).stem:
                        raise ValueError("事件分块索引与文件名不一致")
                elif path.startswith("summaries/"):
                    summary = SummaryNode.model_validate_json(payload)
                    if summary.id != Path(path).stem:
                        raise ValueError("摘要 ID 与文件名不一致")
                elif path.startswith("proposals/"):
                    proposal = Proposal.model_validate_json(payload)
                    if proposal.id != Path(path).stem:
                        raise ValueError("提案 ID 与文件名不一致")
                elif path == "narrative/volumes.json":
                    VolumeLibrary.model_validate_json(payload)
                elif path.startswith("narrative/commitments/"):
                    cmt = Commitment.model_validate_json(payload)
                    if cmt.id != Path(path).stem:
                        raise ValueError("约定 ID 与文件名不一致")
                elif path.startswith("narrative/threads/"):
                    thr = Thread.model_validate_json(payload)
                    if thr.id != Path(path).stem:
                        raise ValueError("伏笔 ID 与文件名不一致")
                elif path.startswith("characters/"):
                    character = Character.model_validate_json(payload)
                    if character.id != Path(path).stem:
                        raise ValueError("角色 ID 与文件名不一致")
                elif path.startswith("scenes/"):
                    scene = Scene.model_validate_json(payload)
                    if scene.scene_id != Path(path).stem:
                        raise ValueError("场景 ID 与文件名不一致")
                elif path == "chapters/index.json":
                    ChapterIndex.model_validate_json(payload)
                elif path.startswith("chapters/"):
                    payload.decode("utf-8")
                elif path.startswith("assets/avatars/"):
                    validate_avatar_filename_and_bytes(
                        Path(path).name,
                        payload,
                    )
            except (ValidationError, ValueError, UnicodeDecodeError) as exc:
                raise InvalidOperationError(
                    f"提交中的 {path} 校验失败，拒绝恢复：{exc}"
                ) from exc

        # 恢复同样不得绕过 Lorebook 信息隔离安检（导入/旧提交可能携带脏词条）。
        world_payload = files.get("world.json")
        if world_payload is None:
            return
        world = World.model_validate_json(world_payload)
        scenes = [
            Scene.model_validate_json(payload)
            for path, payload in files.items()
            if path.startswith("scenes/")
        ]
        lorebook = (
            Lorebook.model_validate_json(files["lorebook.json"])
            if "lorebook.json" in files
            else Lorebook()
        )
        try:
            LoreService.validate_with_context(
                self._context,
                world,
                scenes,
                lorebook.entries,
                [rumor.content for rumor in world.macro_state.public_rumors],
            )
        except InvalidOperationError as exc:
            raise InvalidOperationError(
                f"提交中的 Lorebook 未通过信息隔离安检，拒绝恢复：{exc}"
            ) from exc

    def _head_commit(self) -> CommitInfo | None:
        result = self._run(
            ["log", "-1", f"--pretty=format:{_COMMIT_FORMAT}"],
            check=False,
        )
        if result.returncode != 0:
            return None
        chunk = result.stdout.strip("\x00\n")
        if not chunk:
            return None
        parts = chunk.split("\x1f", 2)
        if len(parts) != 3:
            return None
        return self._parse_commit(*parts)

    def _run(
        self,
        args: Sequence[str],
        *,
        check: bool,
    ) -> subprocess.CompletedProcess[str]:
        if self._git_executable is None:
            raise HistoryUnavailableError("未找到 git 可执行文件")
        completed = subprocess.run(
            [self._git_executable, "-C", str(self.data_dir), *args],
            capture_output=True,
            text=True,
            check=False,
            env=self._git_env(),
        )
        if check and completed.returncode != 0:
            message = (completed.stderr or completed.stdout).strip()
            raise HistoryError(f"git {' '.join(args)} 失败：{message}")
        return completed

    def _run_bytes(
        self,
        args: Sequence[str],
        *,
        check: bool,
    ) -> subprocess.CompletedProcess[bytes]:
        if self._git_executable is None:
            raise HistoryUnavailableError("未找到 git 可执行文件")
        completed = subprocess.run(
            [self._git_executable, "-C", str(self.data_dir), *args],
            capture_output=True,
            text=False,
            check=False,
            env=self._git_env(),
        )
        if check and completed.returncode != 0:
            message = completed.stderr.decode("utf-8", errors="replace").strip()
            raise HistoryError(f"git {' '.join(args)} 失败：{message}")
        return completed

    @staticmethod
    def _git_env() -> dict[str, str]:
        env = dict(os.environ)
        env.update(
            {
                "GIT_TERMINAL_PROMPT": "0",
                "GIT_AUTHOR_NAME": "DaoSandbox",
                "GIT_AUTHOR_EMAIL": "daosandbox@localhost",
                "GIT_COMMITTER_NAME": "DaoSandbox",
                "GIT_COMMITTER_EMAIL": "daosandbox@localhost",
                "TZ": "UTC",
            }
        )
        return env

    @staticmethod
    def app_version() -> str:
        return APP_VERSION

    @staticmethod
    def schema_version() -> str:
        return SCHEMA_VERSION
