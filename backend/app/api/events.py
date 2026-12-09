"""V1.7 M19 全局事件库查询路由（天道视角）。"""

from __future__ import annotations

from fastapi import APIRouter, Query

from app.api.deps import ServicesDep
from app.schemas.events import EventListResponse, WorldEventKind

router = APIRouter(prefix="/api", tags=["events"])


@router.get("/events", response_model=EventListResponse)
async def list_events(
    services: ServicesDep,
    participant_id: str | None = None,
    entity_id: str | None = None,
    location_id: str | None = None,
    kind: WorldEventKind | None = None,
    day_from: int | None = Query(default=None, ge=1),
    day_to: int | None = Query(default=None, ge=1),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> EventListResponse:
    matched = services.repo.list_events(
        participant_id=participant_id,
        entity_id=entity_id,
        location_id=location_id,
        kind=kind,
        day_from=day_from,
        day_to=day_to,
    )
    total = len(matched)
    # 默认返回最新发生事件优先，方便作者回溯时间线
    ordered = list(reversed(matched))
    return EventListResponse(
        events=ordered[offset : offset + limit],
        total=total,
    )
