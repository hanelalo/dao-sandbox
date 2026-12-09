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
    RegenerateTurnRequest,
    ResolveRuleProposalRequest,
    ResolveRuleProposalResponse,
    ScenePatch,
    SettlePayload,
    SettleRequest,
    UndoTurnPayload,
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
    async with services.locks.world_lock():
        return services.stage.create_scene(request)


@router.post("/{scene_id}/suspend", response_model=Scene)
async def suspend_scene(
    scene_id: str,
    services: ServicesDep,
) -> Scene:
    """将进行中场景挂起（冻结参与者与倒计时）。"""
    return await services.stage.suspend_scene(scene_id)


@router.post("/{scene_id}/resume", response_model=Scene)
async def resume_scene(
    scene_id: str,
    services: ServicesDep,
) -> Scene:
    """将已挂起场景恢复为进行中。"""
    return await services.stage.resume_scene(scene_id)


@router.post("/{scene_id}/next_turn", response_model=NextTurnPayload)
async def next_turn(
    scene_id: str,
    http_request: Request,
    services: ServicesDep,
    body: NextTurnRequest | None = None,
) -> StreamingResponse | dict[str, Any]:
    forced_actor_id = body.forced_actor_id if body is not None else None
    use_fate_dice = body.use_fate_dice if body is not None else False
    fate_dice_seed = body.fate_dice_seed if body is not None else None
    accept = http_request.headers.get("accept", "").lower()

    if "text/event-stream" in accept:

        async def event_stream() -> AsyncIterator[str]:
            try:
                async for event in services.stage.next_turn(
                    scene_id,
                    forced_actor_id,
                    use_fate_dice=use_fate_dice,
                    fate_dice_seed=fate_dice_seed,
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
    async for event in services.stage.next_turn(
        scene_id,
        forced_actor_id,
        use_fate_dice=use_fate_dice,
        fate_dice_seed=fate_dice_seed,
    ):
        if event.name == "turn_done":
            last = event.data
    if last is None:
        raise RuntimeError("next_turn 未产出 turn_done")
    return last


@router.patch("/{scene_id}", response_model=Scene)
async def patch_scene(
    scene_id: str,
    patch: ScenePatch,
    services: ServicesDep,
) -> Scene:
    return await services.stage.patch_scene(scene_id, patch)


@router.post("/{scene_id}/undo_turn", response_model=UndoTurnPayload)
async def undo_turn(
    scene_id: str,
    services: ServicesDep,
) -> UndoTurnPayload:
    return await services.stage.undo_turn(scene_id)


@router.post("/{scene_id}/regenerate_turn", response_model=NextTurnPayload)
async def regenerate_turn(
    scene_id: str,
    http_request: Request,
    services: ServicesDep,
    body: RegenerateTurnRequest | None = None,
) -> StreamingResponse | dict[str, Any]:
    forced_actor_id = body.forced_actor_id if body is not None else None
    director_note = body.director_note if body is not None else None
    use_fate_dice = body.use_fate_dice if body is not None else None
    fate_dice_seed = body.fate_dice_seed if body is not None else None
    accept = http_request.headers.get("accept", "").lower()

    if "text/event-stream" in accept:

        async def event_stream() -> AsyncIterator[str]:
            try:
                async for event in services.stage.regenerate_turn(
                    scene_id,
                    forced_actor_id=forced_actor_id,
                    director_note=director_note,
                    use_fate_dice=use_fate_dice,
                    fate_dice_seed=fate_dice_seed,
                ):
                    yield format_sse(event.name, event.data)
            except Exception as exc:
                logger.exception("regenerate_turn SSE 失败：%s", scene_id)
                if isinstance(exc, ServiceError):
                    message = str(exc)
                elif isinstance(exc, ContextIsolationError):
                    message = "信息隔离安检拦截，原轮未被覆盖"
                else:
                    message = "重骰本轮失败，原轮未被修改，请重试"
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
    async for event in services.stage.regenerate_turn(
        scene_id,
        forced_actor_id=forced_actor_id,
        director_note=director_note,
        use_fate_dice=use_fate_dice,
        fate_dice_seed=fate_dice_seed,
    ):
        if event.name == "turn_done":
            last = event.data
    if last is None:
        raise RuntimeError("regenerate_turn 未产出 turn_done")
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
        request.reveal_fact_ids,
        use_fate_dice=request.use_fate_dice,
        fate_dice_seed=request.fate_dice_seed,
    )


@router.post(
    "/{scene_id}/proposals/{proposal_id}",
    response_model=ResolveRuleProposalResponse,
)
async def resolve_rule_proposal(
    scene_id: str,
    proposal_id: str,
    request: ResolveRuleProposalRequest,
    services: ServicesDep,
) -> ResolveRuleProposalResponse:
    """作者审批或驳回由规则护栏拦截的高影响提案（死亡/易主/跨阶突破）。"""
    return await services.stage.resolve_rule_proposal(
        scene_id,
        proposal_id,
        request.decision,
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
