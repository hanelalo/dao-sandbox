"""世界状态与宏观日常路由。"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import ServicesDep
from app.core.context_builder import ContextIsolationError
from app.schemas.api import (
    TimeskipPayload,
    TimeskipRequest,
    WorldOverview,
    WorldPatch,
)
from app.schemas.world import World
from app.services.errors import InvalidOperationError

router = APIRouter(prefix="/api", tags=["world"])


@router.get("/world", response_model=WorldOverview)
async def get_world(services: ServicesDep) -> WorldOverview:
    state = services.state
    return WorldOverview(
        world=state.load_world(),
        characters=state.list_characters(),
        scenes=state.list_scenes(),
        timeline=state.load_timeline(),
    )


@router.patch("/world", response_model=World)
async def patch_world(patch: WorldPatch, services: ServicesDep) -> World:
    async with services.locks.write_lock():
        world = patch.apply(services.state.load_world())
        # 确认余波传闻时顺手去重，避免前端累积重复条目。
        world.dynamic_state.public_rumors = list(
            dict.fromkeys(world.dynamic_state.public_rumors)
        )
        # 公开传闻只允许机缘名；hidden truth / secret keywords 必须走
        # inject.reveal_phrases，不能被 PATCH 隐式变成公开知识。
        try:
            for rumor in world.dynamic_state.public_rumors:
                services.context.assert_no_world_secret(rumor, world)
        except ContextIsolationError as exc:
            raise InvalidOperationError(
                "公开传闻不得包含世界真相或秘密关键词；"
                "如为合法揭示，请通过 inject.reveal_phrases 写入"
            ) from exc
        services.state.save_world(world)
        return world


@router.post("/world/timeskip", response_model=TimeskipPayload)
async def timeskip(
    request: TimeskipRequest,
    services: ServicesDep,
) -> TimeskipPayload:
    return await services.daily.timeskip(request.days)
