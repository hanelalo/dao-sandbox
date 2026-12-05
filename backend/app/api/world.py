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


def _normalize_public_rumors(
    world: World,
    services: Services,
    *,
    prior_public_rumors: tuple[str, ...] = (),
) -> None:
    """去重并执行公开传闻安检；PATCH 与全量覆写共用。

    `prior_public_rumors` 必须是写入前的公告板；未公开机缘名不能靠
    候选传闻自身获得授权，只能来自旧传闻、已广播触发的机缘或已广播揭示。
    """
    world.macro_state.public_rumors = list(
        dict.fromkeys(world.macro_state.public_rumors)
    )
    scenes = services.state.list_scenes()
    forbidden_thoughts = [
        thought
        for scene in scenes
        for thought in services.context.other_private_thoughts(scene)
    ]
    allowed = services.context.public_rumor_allowlist(
        scenes,
        prior_public_rumors,
    )
    try:
        for rumor in world.macro_state.public_rumors:
            services.context.assert_no_world_secret(
                rumor,
                scenes,
                allowed_phrases=allowed,
                forbidden_private_thoughts=forbidden_thoughts,
            )
    except ContextIsolationError as exc:
        raise InvalidOperationError(
            "公开传闻不得包含场景隐藏真相、未公开机缘或他人内心；"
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
        before = services.state.load_world()
        world = patch.apply(before)
        prior = tuple(before.macro_state.public_rumors)
        _normalize_public_rumors(
            world,
            services,
            prior_public_rumors=prior,
        )
        validate_world_visible_fields(
            services.context,
            services.state,
            world,
            prior_public_rumors=prior,
        )
        services.state.save_world(world)
        return world


@router.put("/world", response_model=World)
async def replace_world(world: World, services: ServicesDep) -> World:
    """天道世界编辑器：整体覆写世界设定（替代 PATCH 的深合并语义）。"""
    async with services.locks.write_lock():
        before = services.state.load_world()
        prior = tuple(before.macro_state.public_rumors)
        _normalize_public_rumors(
            world,
            services,
            prior_public_rumors=prior,
        )
        validate_world_visible_fields(
            services.context,
            services.state,
            world,
            prior_public_rumors=prior,
        )
        services.state.save_world(world)
        return world


@router.post("/world/timeskip", response_model=TimeskipPayload)
async def timeskip(
    request: TimeskipRequest,
    services: ServicesDep,
) -> TimeskipPayload:
    return await services.daily.timeskip(request.days)
