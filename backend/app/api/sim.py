"""V2.0 M21 分级世界模拟与 L4 群演按需生成 / 晋升路由。"""

from __future__ import annotations

from fastapi import APIRouter, status

from app.api.deps import ServicesDep
from app.schemas.character import Character
from app.schemas.common import CHARACTER_ID_RE
from app.schemas.sim import (
    PromoteCharacterRequest,
    SpawnExtraRequest,
    SpawnExtraResponse,
    TimeskipPreviewRequest,
    TimeskipPreviewResponse,
    WorldSimTimeskipPayload,
    WorldSimTimeskipRequest,
)
from app.services.errors import InvalidOperationError

router = APIRouter(prefix="/api", tags=["world_sim"])


@router.post("/world/sim/preview", response_model=TimeskipPreviewResponse)
async def preview_timeskip(
    request: TimeskipPreviewRequest,
    services: ServicesDep,
) -> TimeskipPreviewResponse:
    """零 LLM 调用预估分级世界模拟的 LOD 分布、批次数与降级名单。"""
    return services.world_sim.preview_timeskip(request)


@router.post("/world/sim/timeskip", response_model=WorldSimTimeskipPayload)
async def sim_timeskip(
    request: WorldSimTimeskipRequest,
    services: ServicesDep,
) -> WorldSimTimeskipPayload:
    """执行 V2.0 五阶段分级世界模拟快进流水线。"""
    return await services.world_sim.timeskip(request)


@router.post(
    "/characters/extras/spawn",
    response_model=SpawnExtraResponse,
    status_code=status.HTTP_201_CREATED,
)
async def spawn_extras(
    request: SpawnExtraRequest,
    services: ServicesDep,
) -> SpawnExtraResponse:
    """按地点与可选势力模板按需生成 L4 群演角色。"""
    return await services.world_sim.spawn_extras(request)


@router.post(
    "/characters/{character_id}/promote",
    response_model=Character,
)
async def promote_character(
    character_id: str,
    request: PromoteCharacterRequest,
    services: ServicesDep,
) -> Character:
    """将 L4 extra 或 minor 角色晋升为更高分级（如 minor / major）。"""
    if not CHARACTER_ID_RE.fullmatch(character_id):
        raise InvalidOperationError(f"非法角色 ID：{character_id}")
    return await services.world_sim.promote_character(character_id, request)
