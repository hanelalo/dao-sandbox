"""离线作家室路由。"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import ServicesDep
from app.schemas.api import WriterPayload, WriterRenderRequest

router = APIRouter(prefix="/api/writer", tags=["writer"])


@router.post("/render", response_model=WriterPayload)
async def render(
    request: WriterRenderRequest,
    services: ServicesDep,
) -> WriterPayload:
    return await services.writer.render(request)
