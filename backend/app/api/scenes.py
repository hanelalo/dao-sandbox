"""微观舞台路由：创建场景、单步推演（SSE / JSON）、天道干预与喊卡结算。"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Request, status
from fastapi.responses import StreamingResponse

from app.api.deps import ServicesDep
from app.api.sse import format_sse
from app.core.context_builder import ContextIsolationError
from app.schemas.api import (
    CreateSceneRequest,
    InjectRequest,
    NextTurnPayload,
    NextTurnRequest,
    SettlePayload,
    SettleRequest,
)
from app.schemas.preset import ScenePreset, ScenePresetLibrary
from app.schemas.scene import Scene, SceneEvent
from app.services.errors import InvalidOperationError, ServiceError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/scenes", tags=["scenes"])


@router.get("/presets", response_model=list[ScenePreset])
async def list_scene_presets(services: ServicesDep) -> list[ScenePreset]:
    return services.state.load_scene_presets().presets


@router.put("/presets", response_model=list[ScenePreset])
async def replace_scene_presets(
    library: ScenePresetLibrary,
    services: ServicesDep,
) -> list[ScenePreset]:
    async with services.locks.write_lock():
        world = services.state.load_world()
        for preset in library.presets:
            try:
                services.context.assert_scene_setup_safe(
                    world,
                    preset.to_validation_scene(),
                )
            except ContextIsolationError as exc:
                raise InvalidOperationError(
                    f"场景预设 {preset.name} 未通过信息隔离安检：{exc}"
                ) from exc
        services.history.ensure_repo()
        services.state.save_scene_presets(library)
        services.history.commit(
            "update_presets",
            summary=f"{len(library.presets)} presets",
            day=world.clock.current_day,
            required=False,
        )
        return library.presets


@router.post("", response_model=Scene, status_code=status.HTTP_201_CREATED)
async def create_scene(
    request: CreateSceneRequest,
    services: ServicesDep,
) -> Scene:
    async with services.locks.write_lock():
        return services.stage.create_scene(request)


@router.post("/{scene_id}/next_turn", response_model=NextTurnPayload)
async def next_turn(
    scene_id: str,
    http_request: Request,
    services: ServicesDep,
    body: NextTurnRequest | None = None,
) -> StreamingResponse | dict[str, Any]:
    forced_actor_id = body.forced_actor_id if body is not None else None
    accept = http_request.headers.get("accept", "").lower()

    if "text/event-stream" in accept:

        async def event_stream() -> AsyncIterator[str]:
            try:
                async for event in services.stage.next_turn(
                    scene_id,
                    forced_actor_id,
                ):
                    yield format_sse(event.name, event.data)
            except Exception as exc:
                # SSE 已开始传输，无法改 HTTP 状态码，统一转成 error 事件。
                # 详细异常只写日志，避免把本地路径/模型输出片段发给前端。
                logger.exception("next_turn SSE 失败：%s", scene_id)
                if isinstance(exc, ServiceError):
                    message = str(exc)
                elif isinstance(exc, ContextIsolationError):
                    message = "信息隔离安检拦截，本轮未落盘"
                else:
                    message = "本轮推演失败，请重试"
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

    last: dict[str, Any] | None = None
    async for event in services.stage.next_turn(scene_id, forced_actor_id):
        if event.name == "turn_done":
            last = event.data
    if last is None:
        raise RuntimeError("next_turn 未产出 turn_done")
    return last


@router.post("/{scene_id}/inject", response_model=SceneEvent)
async def inject(
    scene_id: str,
    request: InjectRequest,
    services: ServicesDep,
) -> SceneEvent:
    return await services.stage.inject(
        scene_id,
        request.event_text,
        request.visible_to,
        request.reveal_phrases,
    )


@router.post("/{scene_id}/settle", response_model=SettlePayload)
async def settle(
    scene_id: str,
    request: SettleRequest,
    services: ServicesDep,
) -> SettlePayload:
    return await services.settle.settle(
        scene_id,
        request.trigger_evolution_ids,
    )
