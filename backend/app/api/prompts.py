"""Prompt 热更新路由。"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import ServicesDep
from app.schemas.prompt import (
    PromptDetail,
    PromptInfo,
    PromptPreviewRequest,
    PromptPreviewResult,
    PromptSaveRequest,
)

router = APIRouter(prefix="/api/prompts", tags=["prompts"])


@router.get("", response_model=list[PromptInfo])
async def list_prompts(services: ServicesDep) -> list[PromptInfo]:
    return services.prompts.list_prompts()


@router.get("/{name}", response_model=PromptDetail)
async def get_prompt(
    name: str,
    services: ServicesDep,
) -> PromptDetail:
    return services.prompts.detail(name)


@router.put("/{name}", response_model=PromptDetail)
async def save_prompt(
    name: str,
    request: PromptSaveRequest,
    services: ServicesDep,
) -> PromptDetail:
    return services.prompts.save_override(name, request.content)


@router.delete("/{name}", response_model=PromptDetail)
async def restore_prompt(
    name: str,
    services: ServicesDep,
) -> PromptDetail:
    return services.prompts.restore_default(name)


@router.post("/{name}/preview", response_model=PromptPreviewResult)
async def preview_prompt(
    name: str,
    request: PromptPreviewRequest,
    services: ServicesDep,
) -> PromptPreviewResult:
    return services.prompts.preview(name, request.content)
