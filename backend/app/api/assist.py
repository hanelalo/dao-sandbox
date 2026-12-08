"""AI 辅助创世向导路由：世界 / 角色 / 场景企划草稿生成（只读无副作用）。"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import ServicesDep
from app.schemas.api import (
    AssistCharacterRequest,
    AssistCharacterResponse,
    AssistSceneRequest,
    AssistSceneResponse,
    AssistWorldRequest,
    AssistWorldResponse,
)

router = APIRouter(prefix="/api/assist", tags=["assist"])


@router.post("/world", response_model=AssistWorldResponse)
async def assist_world(
    request: AssistWorldRequest,
    services: ServicesDep,
) -> AssistWorldResponse:
    return await services.assist.draft_world(request)


@router.post("/character", response_model=AssistCharacterResponse)
async def assist_character(
    request: AssistCharacterRequest,
    services: ServicesDep,
) -> AssistCharacterResponse:
    return await services.assist.draft_character(request)


@router.post("/scene", response_model=AssistSceneResponse)
async def assist_scene(
    request: AssistSceneRequest,
    services: ServicesDep,
) -> AssistSceneResponse:
    return await services.assist.draft_scene(request)
