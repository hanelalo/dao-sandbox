"""时光机（数据 Git 仓库）路由。"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import ServicesDep
from app.schemas.history import (
    BranchInfo,
    CommitDiffResult,
    CommitInfo,
    CreateBranchRequest,
    DeleteBranchRequest,
    HistoryOverview,
    ManualCommitRequest,
    RestoreRequest,
    RestoreResult,
)

router = APIRouter(prefix="/api/history", tags=["history"])


@router.get("", response_model=HistoryOverview)
async def history_overview(services: ServicesDep) -> HistoryOverview:
    return services.history.overview()


@router.post("/commits", response_model=CommitInfo)
async def manual_commit(
    request: ManualCommitRequest,
    services: ServicesDep,
) -> CommitInfo:
    async with services.locks.write_lock():
        return services.history.manual_commit(request.summary)


@router.post("/restore", response_model=RestoreResult)
async def restore(
    request: RestoreRequest,
    services: ServicesDep,
) -> RestoreResult:
    async with services.locks.write_lock():
        return services.history.restore(
            request.commit_sha,
            branch_name=request.branch_name,
        )


@router.post("/branches", response_model=BranchInfo)
async def create_branch(
    request: CreateBranchRequest,
    services: ServicesDep,
) -> BranchInfo:
    async with services.locks.write_lock():
        return services.history.create_branch(
            request.name,
            request.from_commit,
        )


@router.post("/branches/{name:path}/switch", response_model=RestoreResult)
async def switch_branch(
    name: str,
    services: ServicesDep,
) -> RestoreResult:
    async with services.locks.write_lock():
        return services.history.switch_branch(name)


@router.delete("/branches/{name:path}")
async def delete_branch(
    name: str,
    services: ServicesDep,
    body: DeleteBranchRequest | None = None,
) -> dict[str, bool]:
    async with services.locks.write_lock():
        services.history.delete_branch(
            name,
            force=body.force if body is not None else False,
        )
    return {"deleted": True}


@router.get("/commits/{sha}/diff", response_model=CommitDiffResult)
async def commit_diff(
    sha: str,
    services: ServicesDep,
) -> CommitDiffResult:
    return services.history.diff_summary(sha)
