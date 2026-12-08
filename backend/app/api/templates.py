"""剧本 / 世界观模板路由。"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import FileResponse

from app.api.deps import ServicesDep
from app.config import get_settings
from app.schemas.api import WorldOverview
from app.schemas.common import TEMPLATE_ID_RE
from app.schemas.template import (
    TemplateActivateRequest,
    TemplateCreateRequest,
    TemplateDetail,
    TemplateSummary,
)
from app.services.errors import InvalidOperationError, TemplateError

router = APIRouter(prefix="/api/templates", tags=["templates"])


def _require_template_id(template_id: str) -> str:
    """路由层提前校验模板 ID，避免 StateManager 的 ValueError 变成 500。"""
    if not TEMPLATE_ID_RE.fullmatch(template_id):
        raise InvalidOperationError(f"非法模板 ID：{template_id!r}")
    return template_id


TemplateIdDep = Annotated[str, Depends(_require_template_id)]


def _zip_response(path: str, filename: str) -> FileResponse:
    return FileResponse(
        path,
        media_type="application/zip",
        filename=filename,
    )


@router.get("", response_model=list[TemplateSummary])
async def list_templates(services: ServicesDep) -> list[TemplateSummary]:
    return services.templates.list_templates()


@router.get("/current/export")
async def export_current(services: ServicesDep) -> FileResponse:
    async with services.locks.write_lock():
        path = services.templates.export_current()
    return _zip_response(str(path), "current.zip")


@router.get("/{template_id}/export")
async def export_template(
    template_id: TemplateIdDep,
    services: ServicesDep,
) -> FileResponse:
    path = services.templates.export(template_id)
    return _zip_response(str(path), f"{template_id}.zip")


@router.get("/{template_id}", response_model=TemplateDetail)
async def template_detail(
    template_id: TemplateIdDep,
    services: ServicesDep,
) -> TemplateDetail:
    return services.templates.detail(template_id)


@router.post("", response_model=TemplateSummary)
async def save_template(
    request: TemplateCreateRequest,
    services: ServicesDep,
) -> TemplateSummary:
    async with services.locks.write_lock():
        return services.templates.save_current(request)


@router.delete("/{template_id}")
async def delete_template(
    template_id: TemplateIdDep,
    services: ServicesDep,
) -> dict[str, bool]:
    async with services.locks.write_lock():
        services.templates.delete(template_id)
    return {"deleted": True}


@router.post("/import", response_model=TemplateSummary)
async def import_template(
    services: ServicesDep,
    file: Annotated[UploadFile, File()],
    overwrite: Annotated[bool, Form()] = False,
) -> TemplateSummary:
    limit = get_settings().template_zip_max_bytes
    payload = await file.read(limit + 1)
    if len(payload) > limit:
        raise TemplateError(f"zip 超过 {limit} 字节上限")
    async with services.locks.write_lock():
        return services.templates.import_zip(payload, overwrite=overwrite)


@router.post("/{template_id}/activate", response_model=WorldOverview)
async def activate_template(
    template_id: TemplateIdDep,
    request: TemplateActivateRequest,
    services: ServicesDep,
) -> WorldOverview:
    async with services.locks.write_lock():
        services.templates.activate(template_id, confirm=request.confirm)
        world, characters, scenes, timeline = services.state.read_overview()
        return WorldOverview(
            world=world,
            characters=characters,
            scenes=scenes,
            timeline=timeline,
            lorebook=services.state.load_lorebook(),
            scene_presets=services.state.load_scene_presets().presets,
        )
