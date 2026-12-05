"""时光机（数据 Git 仓库）请求与响应 Schema。"""

from __future__ import annotations

from datetime import datetime

from pydantic import Field

from app.schemas.common import BranchName, NonEmptyStr, StrictModel


class CommitInfo(StrictModel):
    sha: NonEmptyStr
    short_sha: NonEmptyStr
    summary: str = ""
    operation: str = "unknown"
    scene_id: str | None = None
    day: int | None = None
    schema_version: str | None = None
    prompt_rev: str | None = None
    extra: dict[str, str] = Field(default_factory=dict)
    committed_at: datetime


class BranchInfo(StrictModel):
    name: NonEmptyStr
    sha: NonEmptyStr
    short_sha: NonEmptyStr
    is_current: bool = False


class HistoryOverview(StrictModel):
    commits: list[CommitInfo] = Field(default_factory=list)
    branches: list[BranchInfo] = Field(default_factory=list)
    current_branch: str | None = None
    dirty: bool = False
    dirty_files: list[str] = Field(default_factory=list)
    git_available: bool = True


class ManualCommitRequest(StrictModel):
    summary: str | None = None


class RestoreRequest(StrictModel):
    commit_sha: NonEmptyStr
    branch_name: BranchName | None = None


class CreateBranchRequest(StrictModel):
    name: BranchName
    from_commit: NonEmptyStr


class DeleteBranchRequest(StrictModel):
    force: bool = False


class RestoreResult(StrictModel):
    restored_commit: str
    new_commit: str | None = None
    branch: str | None = None


class CommitDiffFile(StrictModel):
    path: NonEmptyStr
    status: str
    additions: int | None = None
    deletions: int | None = None


class CommitDiffResult(StrictModel):
    sha: NonEmptyStr
    files: list[CommitDiffFile] = Field(default_factory=list)
