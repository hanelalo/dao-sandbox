"""V2.0 M23 叙事层路由：卷、弧线、世界级约定、伏笔追踪与弧线摘要。"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import ServicesDep
from app.schemas.narrative import (
    ApplyThreadSuggestionRequest,
    Arc,
    Commitment,
    CreateArcRequest,
    CreateCommitmentRequest,
    CreateThreadRequest,
    CreateVolumeRequest,
    DeleteNarrativeItemResponse,
    NarrativeOverview,
    NarrativeSummaryResponse,
    ThreadMutationResponse,
    UpdateArcRequest,
    UpdateCommitmentRequest,
    UpdateThreadRequest,
    UpdateVolumeRequest,
    Volume,
)

router = APIRouter(prefix="/api/narrative", tags=["narrative"])


@router.get("", response_model=NarrativeOverview)
def get_narrative_overview(services: ServicesDep) -> NarrativeOverview:
    return services.narrative.overview()


@router.post("/volumes", response_model=Volume, status_code=201)
async def create_volume(
    request: CreateVolumeRequest,
    services: ServicesDep,
) -> Volume:
    return await services.narrative.create_volume(request)


@router.patch("/volumes/{volume_id}", response_model=Volume)
async def update_volume(
    volume_id: str,
    request: UpdateVolumeRequest,
    services: ServicesDep,
) -> Volume:
    return await services.narrative.update_volume(volume_id, request)


@router.delete("/volumes/{volume_id}", response_model=DeleteNarrativeItemResponse)
async def delete_volume(
    volume_id: str,
    services: ServicesDep,
) -> DeleteNarrativeItemResponse:
    await services.narrative.delete_volume(volume_id)
    return DeleteNarrativeItemResponse(deleted=True, id=volume_id)


@router.post("/volumes/{volume_id}/arcs", response_model=Arc, status_code=201)
async def create_arc(
    volume_id: str,
    request: CreateArcRequest,
    services: ServicesDep,
) -> Arc:
    return await services.narrative.create_arc(volume_id, request)


@router.patch("/arcs/{arc_id}", response_model=Arc)
async def update_arc(
    arc_id: str,
    request: UpdateArcRequest,
    services: ServicesDep,
) -> Arc:
    return await services.narrative.update_arc(arc_id, request)


@router.delete("/arcs/{arc_id}", response_model=DeleteNarrativeItemResponse)
async def delete_arc(
    arc_id: str,
    services: ServicesDep,
) -> DeleteNarrativeItemResponse:
    await services.narrative.delete_arc(arc_id)
    return DeleteNarrativeItemResponse(deleted=True, id=arc_id)


@router.post("/arcs/{arc_id}/summarize", response_model=NarrativeSummaryResponse)
async def summarize_arc(
    arc_id: str,
    services: ServicesDep,
) -> NarrativeSummaryResponse:
    return await services.narrative.summarize_arc(arc_id)


@router.post(
    "/volumes/{volume_id}/summarize",
    response_model=NarrativeSummaryResponse,
)
async def summarize_volume(
    volume_id: str,
    services: ServicesDep,
) -> NarrativeSummaryResponse:
    return await services.narrative.summarize_volume(volume_id)


@router.post("/commitments", response_model=Commitment, status_code=201)
async def create_commitment(
    request: CreateCommitmentRequest,
    services: ServicesDep,
) -> Commitment:
    return await services.narrative.create_commitment(request)


@router.patch("/commitments/{commitment_id}", response_model=Commitment)
async def update_commitment(
    commitment_id: str,
    request: UpdateCommitmentRequest,
    services: ServicesDep,
) -> Commitment:
    return await services.narrative.update_commitment(commitment_id, request)


@router.delete(
    "/commitments/{commitment_id}",
    response_model=DeleteNarrativeItemResponse,
)
async def delete_commitment(
    commitment_id: str,
    services: ServicesDep,
) -> DeleteNarrativeItemResponse:
    await services.narrative.delete_commitment(commitment_id)
    return DeleteNarrativeItemResponse(deleted=True, id=commitment_id)


@router.post(
    "/threads",
    response_model=ThreadMutationResponse,
    status_code=201,
)
async def create_thread(
    request: CreateThreadRequest,
    services: ServicesDep,
) -> ThreadMutationResponse:
    return await services.narrative.create_thread(request)


@router.patch("/threads/{thread_id}", response_model=ThreadMutationResponse)
async def update_thread(
    thread_id: str,
    request: UpdateThreadRequest,
    services: ServicesDep,
) -> ThreadMutationResponse:
    return await services.narrative.update_thread(thread_id, request)


@router.delete(
    "/threads/{thread_id}",
    response_model=DeleteNarrativeItemResponse,
)
async def delete_thread(
    thread_id: str,
    services: ServicesDep,
) -> DeleteNarrativeItemResponse:
    await services.narrative.delete_thread(thread_id)
    return DeleteNarrativeItemResponse(deleted=True, id=thread_id)


@router.post(
    "/threads/apply-suggestion",
    response_model=ThreadMutationResponse,
)
async def apply_thread_suggestion(
    request: ApplyThreadSuggestionRequest,
    services: ServicesDep,
) -> ThreadMutationResponse:
    return await services.narrative.apply_thread_suggestion(request)
