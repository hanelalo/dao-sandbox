"""离线作家室路由：章节库 CRUD、导出与同步 / 流式成文。"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, Query
from fastapi.responses import Response, StreamingResponse

from app.api.deps import ServicesDep
from app.api.sse import format_sse
from app.core.context_builder import ContextIsolationError
from app.schemas.api import WriterPayload, WriterRenderRequest
from app.schemas.chapter import (
    ChapterDetail,
    ChapterMeta,
    ChapterPatch,
    DeleteChapterResponse,
)
from app.services.errors import ServiceError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/writer", tags=["writer"])


@router.get("/chapters", response_model=list[ChapterMeta])
async def list_chapters(
    services: ServicesDep,
    order: Literal["asc", "desc"] = Query(default="asc"),
) -> list[ChapterMeta]:
    return services.writer.list_chapters(order=order)


@router.get("/chapters/export")
async def export_chapters(
    services: ServicesDep,
    chapter_ids: str | None = Query(default=None),
) -> Response:
    selected = (
        [item.strip() for item in chapter_ids.split(",") if item.strip()]
        if chapter_ids is not None
        else None
    )
    utf8_name, ascii_fallback, content = services.writer.export_chapters(
        selected
    )
    disposition = (
        f'attachment; filename="{ascii_fallback}"; '
        f"filename*=UTF-8''{quote(utf8_name)}"
    )
    return Response(
        content=content.encode("utf-8"),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": disposition},
    )


@router.get("/chapters/{chapter_id}", response_model=ChapterDetail)
async def get_chapter(
    chapter_id: str,
    services: ServicesDep,
) -> ChapterDetail:
    return services.writer.get_chapter(chapter_id)


@router.patch("/chapters/{chapter_id}", response_model=ChapterDetail)
async def update_chapter(
    chapter_id: str,
    patch: ChapterPatch,
    services: ServicesDep,
) -> ChapterDetail:
    return await services.writer.update_chapter(chapter_id, patch)


@router.delete("/chapters/{chapter_id}", response_model=DeleteChapterResponse)
async def delete_chapter(
    chapter_id: str,
    services: ServicesDep,
) -> DeleteChapterResponse:
    return await services.writer.delete_chapter(chapter_id)


@router.post("/render", response_model=WriterPayload)
async def render(
    request: WriterRenderRequest,
    services: ServicesDep,
) -> WriterPayload:
    return await services.writer.render(request)


@router.post("/render_stream")
async def render_stream(
    request: WriterRenderRequest,
    services: ServicesDep,
) -> StreamingResponse:
    # 先在打开 SSE 流前完成同步校验与跨章衔接安检，让 404 / 422 返回真实 HTTP 状态码。
    prepared = services.writer.prepare_render(request)

    async def event_stream() -> AsyncIterator[str]:
        try:
            async for event in services.writer.stream_prepared(prepared):
                yield format_sse(event.name, event.data)
        except Exception as exc:
            logger.exception("render_stream SSE 失败")
            if isinstance(exc, ServiceError):
                message = str(exc)
            elif isinstance(exc, ContextIsolationError):
                message = "信息隔离安检拦截，本次成文未落盘"
            else:
                message = "流式成文失败，请重试"
            yield format_sse(
                "error",
                {
                    "message": message,
                    "error_type": type(exc).__name__,
                    "status_code": getattr(exc, "status_code", 500),
                },
            )

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
