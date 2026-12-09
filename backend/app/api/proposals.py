"""V2.0 M21 统一待审批提案队列路由。"""

from __future__ import annotations

from fastapi import APIRouter, Query

from app.api.deps import ServicesDep
from app.schemas.common import PROPOSAL_ID_RE
from app.schemas.proposals import (
    DeleteProposalResponse,
    Proposal,
    ProposalKind,
    ProposalStatus,
    ResolveProposalRequest,
    ResolveProposalResponse,
)
from app.schemas.workbench import (
    BatchResolveFailure,
    BatchResolveProposalsRequest,
    BatchResolveProposalsResponse,
)
from app.services.errors import InvalidOperationError

router = APIRouter(prefix="/api/proposals", tags=["proposals"])


def _require_proposal_id(proposal_id: str) -> None:
    if not PROPOSAL_ID_RE.fullmatch(proposal_id):
        raise InvalidOperationError(f"非法提案 ID：{proposal_id}")


@router.get("", response_model=list[Proposal])
async def list_proposals(
    services: ServicesDep,
    status: ProposalStatus | None = None,
    kind: ProposalKind | None = None,
    source_scene_id: str | None = None,
) -> list[Proposal]:
    return services.proposals.list_proposals(
        status=status,
        kind=kind,
        source_scene_id=source_scene_id,
    )


@router.get("/{proposal_id}", response_model=Proposal)
async def get_proposal(proposal_id: str, services: ServicesDep) -> Proposal:
    _require_proposal_id(proposal_id)
    return services.proposals.get_proposal(proposal_id)


@router.post("/{proposal_id}/resolve", response_model=ResolveProposalResponse)
async def resolve_proposal(
    proposal_id: str,
    request: ResolveProposalRequest,
    services: ServicesDep,
) -> ResolveProposalResponse:
    _require_proposal_id(proposal_id)
    return await services.proposals.resolve_proposal(
        proposal_id,
        request.decision,
        override_payload=request.override_payload,
        resolution_note=request.resolution_note,
    )


@router.delete("/{proposal_id}", response_model=DeleteProposalResponse)
async def delete_proposal(
    proposal_id: str,
    services: ServicesDep,
    force: bool = Query(default=False),
) -> DeleteProposalResponse:
    _require_proposal_id(proposal_id)
    await services.proposals.delete_proposal(proposal_id, force=force)
    return DeleteProposalResponse(deleted=True, proposal_id=proposal_id)


@router.post("/batch-resolve", response_model=BatchResolveProposalsResponse)
async def batch_resolve_proposals(
    request: BatchResolveProposalsRequest,
    services: ServicesDep,
) -> BatchResolveProposalsResponse:
    for item in request.items:
        _require_proposal_id(item.proposal_id)
    result = await services.proposals.batch_resolve(
        [item.model_dump(mode="python") for item in request.items]
    )
    return BatchResolveProposalsResponse(
        resolved_ids=result["resolved_ids"],
        failed=[BatchResolveFailure(**f) for f in result["failed"]],
        proposals=result["proposals"],
    )
