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
from app.services.guards import validate_world_visible_fields
from app.services.runtime import Services

router = APIRouter(prefix="/api", tags=["world"])


def _normalize_public_rumors(world: World, services: Services) -> None:
    """去重并执行公开传闻安检；PATCH 与全量覆写共用。"""
    world.dynamic_state.public_rumors = list(
        dict.fromkeys(world.dynamic_state.public_rumors)
    )
    scenes = services.state.list_scenes()
    forbidden_thoughts = [
        thought
        for scene in scenes
        for thought in services.context.other_private_thoughts(scene)
    ]
    # 公开传闻只允许机缘名；hidden truth / secret keywords 必须走
    # inject.reveal_phrases，不能被世界编辑隐式变成公开知识。
    try:
        for rumor in world.dynamic_state.public_rumors:
            services.context.assert_no_world_secret(rumor, world)
            for thought in forbidden_thoughts:
                cleaned = thought.strip()
                if cleaned and cleaned in rumor:
                    raise ContextIsolationError(
                        "公开传闻即将泄露他人的 private_thought"
                    )
    except ContextIsolationError as exc:
        raise InvalidOperationError(
            "公开传闻不得包含世界真相、秘密关键词或他人内心；"
            "如为合法揭示，请通过 inject.reveal_phrases 写入"
        ) from exc


@router.get("/world", response_model=WorldOverview)
async def get_world(services: ServicesDep) -> WorldOverview:
    world, characters, scenes, timeline = services.state.read_overview()
    return WorldOverview(
        world=world,
        characters=characters,
        scenes=scenes,
        timeline=timeline,
    )


@router.patch("/world", response_model=World)
async def patch_world(patch: WorldPatch, services: ServicesDep) -> World:
    async with services.locks.write_lock():
        world = patch.apply(services.state.load_world())
        _normalize_public_rumors(world, services)
        validate_world_visible_fields(services.context, services.state, world)
        services.state.save_world(world)
        return world


@router.put("/world", response_model=World)
async def replace_world(world: World, services: ServicesDep) -> World:
    """天道世界编辑器：整体覆写世界设定（替代 PATCH 的深合并语义）。"""
    async with services.locks.write_lock():
        _normalize_public_rumors(world, services)
        validate_world_visible_fields(services.context, services.state, world)
        services.state.save_world(world)
        return world


@router.post("/world/timeskip", response_model=TimeskipPayload)
async def timeskip(
    request: TimeskipRequest,
    services: ServicesDep,
) -> TimeskipPayload:
    return await services.daily.timeskip(request.days)
