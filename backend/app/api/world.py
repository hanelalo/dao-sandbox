"""世界状态与宏观日常路由。"""

from __future__ import annotations

import json
from datetime import UTC, datetime

from fastapi import APIRouter

from app.api.deps import ServicesDep
from app.config import APP_VERSION, SCHEMA_VERSION, get_settings
from app.core.context_builder import ContextIsolationError
from app.schemas.api import (
    ResetWorldRequest,
    TimeskipPayload,
    TimeskipRequest,
    WorldOverview,
    WorldPatch,
)
from app.schemas.events import WorldRulesSummaryDraftResponse
from app.schemas.lore import Lorebook
from app.schemas.manifest import DataManifest
from app.schemas.preset import ScenePresetLibrary
from app.schemas.sim import WorldSimTimeskipRequest
from app.schemas.timeline import Timeline
from app.schemas.world import World
from app.services.errors import InvalidOperationError, OperationConflictError
from app.services.guards import validate_world_visible_fields
from app.services.runtime import Services

router = APIRouter(prefix="/api", tags=["world"])


def _validate_public_rumors(
    world: World,
    services: Services,
    *,
    prior_public_rumors: tuple[str, ...] = (),
) -> None:
    """执行公开传闻安检；PATCH 与全量覆写共用。

    传闻的 id / content 唯一性由 `MacroState` 校验器保证；这里只负责
    秘密安检。`prior_public_rumors` 必须是写入前的公告板内容；未公开
    机缘名不能靠候选传闻自身获得授权，只能来自旧传闻、已广播触发的
    机缘或已广播揭示。
    """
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
    public_facts = services.knowledge.public_fact_phrases()
    try:
        for rumor in world.macro_state.public_rumors:
            services.context.assert_no_world_secret(
                rumor.content,
                scenes,
                allowed_phrases=allowed,
                allowed_truth_phrases=public_facts,
                forbidden_private_thoughts=forbidden_thoughts,
            )
            services.knowledge.assert_observer_text_safe(
                rumor.content,
                None,
                allowed_phrases=[*allowed, *public_facts],
                forbidden_private_thoughts=forbidden_thoughts,
                include_all_non_public=True,
                location="公开传闻",
            )
    except ContextIsolationError as exc:
        raise InvalidOperationError(
            "公开传闻不得包含场景隐藏真相、未公开机缘或他人内心；"
            "如为合法揭示，请通过 inject.reveal_phrases 写入"
        ) from exc


@router.get("/world", response_model=WorldOverview)
async def get_world(services: ServicesDep) -> WorldOverview:
    with services.state.consistent_read():
        world = services.repo.get_world()
        characters = services.repo.list_characters()
        scenes = services.repo.list_scenes()
        timeline = services.state.load_timeline()
        lorebook = services.state.load_lorebook()
        presets = services.state.load_scene_presets()
        power_system = services.repo.get_power_system()
        locations = services.repo.list_locations()
        factions = services.repo.list_factions()
        items = services.repo.list_items()
        facts = services.repo.list_facts()
        proposals = services.repo.list_proposals()
        volumes = services.repo.list_volumes()
        commitments = services.repo.list_commitments()
        threads = services.repo.list_threads()
        migration_notes = (
            services.state.load_manifest().migration_notes
            if services.state.manifest_path.is_file()
            else []
        )
    return WorldOverview(
        world=world,
        characters=characters,
        scenes=scenes,
        timeline=timeline,
        lorebook=lorebook,
        scene_presets=presets.presets,
        power_system=power_system,
        locations=locations,
        factions=factions,
        items=items,
        facts=facts,
        proposals=proposals,
        volumes=volumes,
        commitments=commitments,
        threads=threads,
        migration_notes=migration_notes,
    )


@router.patch("/world", response_model=World)
async def patch_world(patch: WorldPatch, services: ServicesDep) -> World:
    async with services.locks.write_lock():
        before = services.state.load_world()
        world = patch.apply(before)
        prior = tuple(
            rumor.content for rumor in before.macro_state.public_rumors
        )
        _validate_public_rumors(
            world,
            services,
            prior_public_rumors=prior,
        )
        validate_world_visible_fields(
            services.context,
            services.state,
            world,
            prior_public_rumors=prior,
            repo=services.repo,
            knowledge=services.knowledge,
        )
        services.state.save_world(world)
        return world


@router.put("/world", response_model=World)
async def replace_world(world: World, services: ServicesDep) -> World:
    """天道世界编辑器：整体覆写世界设定（替代 PATCH 的深合并语义）。"""
    async with services.locks.write_lock():
        before = services.state.load_world()
        prior = tuple(
            rumor.content for rumor in before.macro_state.public_rumors
        )
        _validate_public_rumors(
            world,
            services,
            prior_public_rumors=prior,
        )
        validate_world_visible_fields(
            services.context,
            services.state,
            world,
            prior_public_rumors=prior,
            repo=services.repo,
            knowledge=services.knowledge,
        )
        services.state.save_world(world)
        return world


@router.post("/world/reset", response_model=WorldOverview)
async def reset_world(
    request: ResetWorldRequest,
    services: ServicesDep,
) -> WorldOverview:
    """从零新建 / 重置世界：先自动备份并提交 Git，再原子替换故事树。"""
    if not request.confirm:
        raise InvalidOperationError("重置世界必须显式 confirm=true")
    async with services.locks.write_lock():
        active = [
            scene
            for scene in services.state.list_scenes()
            if scene.status in {"ACTIVE", "SUSPENDED"}
        ]
        if active:
            raise OperationConflictError(
                f"存在未结算的场景 {active[0].scene_id}（{active[0].status}），"
                "请先喊卡结算后再重置世界"
            )

        retained_characters = (
            []
            if request.clear_characters
            else services.state.list_characters()
        )
        retained_lorebook = (
            Lorebook()
            if request.clear_lorebook
            else services.state.load_lorebook()
        )
        retained_presets = (
            ScenePresetLibrary()
            if request.clear_presets
            else services.state.load_scene_presets()
        )

        # 保留预设时校验新世界下预设自身依然满足隔离安检。
        for preset in retained_presets.presets:
            try:
                services.context.assert_scene_setup_safe(
                    request.world,
                    preset.to_validation_scene(),
                )
            except ContextIsolationError as exc:
                raise InvalidOperationError(
                    f"保留的场景预设 {preset.name} 与新世界冲突：{exc}"
                ) from exc

        services.history.ensure_repo()
        services.history.commit(
            "pre_reset",
            summary=f"before reset to {request.world.meta.title}",
            required=False,
            allow_empty=True,
        )
        services.state.backup_story_tree("reset_world")
        services.state.prune_backups(get_settings().backup_max_count)

        def _dump(payload: object) -> bytes:
            return (
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
            ).encode("utf-8")

        manifest = DataManifest(
            schema_version=SCHEMA_VERSION,
            app_version=APP_VERSION,
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )
        targets: dict[str, bytes] = {
            "manifest.json": _dump(manifest.model_dump(mode="json")),
            "world.json": _dump(request.world.model_dump(mode="json")),
            "lorebook.json": _dump(retained_lorebook.model_dump(mode="json")),
            "timeline.json": _dump(Timeline().model_dump(mode="json")),
            "scene_presets.json": _dump(
                retained_presets.model_dump(mode="json")
            ),
        }
        for character in retained_characters:
            cleaned_char = character.model_copy(
                update={
                    "location_id": None,
                    "faction_ids": [],
                    "item_ids": [],
                    "progression": character.progression.model_copy(
                        update={"realm_id": None, "stage_index": None}
                    ),
                }
            )
            targets[f"characters/{cleaned_char.id}.json"] = _dump(
                cleaned_char.model_dump(mode="json")
            )

        services.state.replace_story_tree(
            targets,
            delete_missing=True,
            reason=f"reset_world:{request.world.meta.title}",
        )
        services.history.commit(
            "reset_world",
            summary=request.world.meta.title,
            day=request.world.clock.current_day,
            required=False,
            allow_empty=True,
        )

        with services.state.consistent_read():
            world = services.repo.get_world()
            characters = services.repo.list_characters()
            scenes = services.repo.list_scenes()
            timeline = services.state.load_timeline()
            lorebook = services.state.load_lorebook()
            presets = services.state.load_scene_presets()
        return WorldOverview(
            world=world,
            characters=characters,
            scenes=scenes,
            timeline=timeline,
            lorebook=lorebook,
            scene_presets=presets.presets,
            power_system=services.repo.get_power_system(),
            locations=services.repo.list_locations(),
            factions=services.repo.list_factions(),
            items=services.repo.list_items(),
            facts=services.repo.list_facts(),
            proposals=services.repo.list_proposals(),
            migration_notes=[],
        )


@router.post("/world/timeskip", response_model=TimeskipPayload)
async def timeskip(
    request: TimeskipRequest,
    services: ServicesDep,
) -> TimeskipPayload:
    if request.mode == "sim":
        sim_result = await services.world_sim.timeskip(
            WorldSimTimeskipRequest(
                days=request.days,
                include_character_ids=request.include_character_ids,
                exclude_character_ids=request.exclude_character_ids,
                max_calls=request.max_calls,
            )
        )
        return TimeskipPayload(
            timeline_entry=sim_result.timeline_entry,
            world=sim_result.world,
            characters=sim_result.characters,
            scenes=sim_result.scenes,
            triggered_clocks=[],
            usage=sim_result.usage,
        )
    return await services.daily.timeskip(request.days)


@router.post(
    "/world/rules-summary",
    response_model=WorldRulesSummaryDraftResponse,
)
async def draft_world_rules_summary(
    services: ServicesDep,
) -> WorldRulesSummaryDraftResponse:
    """用快模型提炼世界常识的可知摘要草案（须作者确认后再保存进世界设定）。"""
    world = services.repo.get_world()
    handle = services.usage.start_operation("world_rules_summary")
    try:
        try:
            draft = await services.memory.draft_world_rules_summary(world)
        except ContextIsolationError as exc:
            raise InvalidOperationError(str(exc)) from exc
        return WorldRulesSummaryDraftResponse(
            character_rules_summary=draft.character_rules_summary,
            usage=services.usage.summary_for(handle),
        )
    finally:
        await services.usage.finish_operation(handle)
