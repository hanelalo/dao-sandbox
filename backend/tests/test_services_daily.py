"""DailyService：宏观快进、经验累加、瓶颈锁定与时间轴。"""

from __future__ import annotations

from typing import Any

import pytest

from app.core.context_builder import ContextIsolationError
from app.core.state_manager import StateManager
from app.schemas.agent_io import DailyBriefOutput
from app.schemas.scene import HiddenOpportunity, Scene
from app.schemas.world import RumorItem
from app.services.runtime import Services, build_services
from tests.fakes import FakeGateway


def _brief(messages: list[dict[str, str]]) -> DailyBriefOutput:
    text = messages[0]["content"]
    for name in ("林渊", "赵无极", "苏晚"):
        if f"【{name}】" in text:
            return DailyBriefOutput(brief=f"{name}这三十天里不断修炼与打探。")
    return DailyBriefOutput(brief="某人度过了平淡的日子。")


def _services(
    state: StateManager,
    handlers: dict[type, Any],
) -> tuple[Services, FakeGateway]:
    gateway = FakeGateway(handlers)  # type: ignore[arg-type]
    return build_services(state=state, gateway=gateway), gateway


async def test_timeskip_updates_clock_experience_and_timeline(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    temp_state.save_scene(scene)
    services, gateway = _services(
        temp_state,
        {DailyBriefOutput: _brief},
    )

    result = await services.daily.timeskip(30)

    assert result.world.clock.current_day == 31
    assert result.world.clock.time_desc == "第31天 戌时"
    # 副本倒计时随场景推进，不写回世界时钟。
    assert (
        temp_state.load_scene(scene.scene_id).ticking_clocks[0].remaining_hours
        == 0
    )
    payload_scene = next(
        item for item in result.scenes if item.scene_id == scene.scene_id
    )
    assert payload_scene.ticking_clocks[0].remaining_hours == 0
    assert result.timeline_entry.start_day == 1
    assert result.timeline_entry.end_day == 31
    assert result.timeline_entry.days_elapsed == 30
    assert len(result.timeline_entry.briefs) == 3

    lin = temp_state.load_character("char_lin")
    su = temp_state.load_character("char_su")
    zhao = temp_state.load_character("char_zhao")
    assert (lin.progression.exp_progress, lin.progression.bottleneck.locked) == (
        100,
        True,
    )
    assert (su.progression.exp_progress, su.progression.bottleneck.locked) == (
        100,
        True,
    )
    assert (
        zhao.progression.exp_progress,
        zhao.progression.bottleneck.locked,
    ) == (100, True)

    lin_brief = next(
        brief
        for brief in result.timeline_entry.briefs
        if brief.character_id == "char_lin"
    )
    assert lin_brief.exp_gained == 0
    assert lin_brief.bottleneck_locked is True
    su_brief = next(
        brief
        for brief in result.timeline_entry.briefs
        if brief.character_id == "char_su"
    )
    assert su_brief.exp_gained == 40

    assert lin.private_memory[-1].startswith("【第31天·日常】")
    assert "林渊这三十天里不断修炼与打探" in lin.private_memory[-1]

    timeline = temp_state.load_timeline()
    assert [entry.id for entry in timeline.entries] == [
        result.timeline_entry.id
    ]
    assert all(
        call.tier == "fast" for call in gateway.calls_for(DailyBriefOutput)
    )
    assert len(gateway.calls_for(DailyBriefOutput)) == 3
    assert list(temp_state.data_dir.rglob("*.tmp")) == []


async def test_timeskip_expires_stale_public_rumors(
    temp_state: StateManager,
) -> None:
    services, gateway = _services(
        temp_state,
        {DailyBriefOutput: _brief},
    )

    # 初始种子：rumor_001 第 15 天到期，rumor_002 第 30 天到期。
    result = await services.daily.timeskip(20)
    assert result.world.clock.current_day == 21
    assert [
        rumor.id for rumor in result.world.macro_state.public_rumors
    ] == ["rumor_002"]
    saved = temp_state.load_world()
    assert [rumor.id for rumor in saved.macro_state.public_rumors] == [
        "rumor_002"
    ]

    joined = "\n".join(
        call.joined for call in gateway.calls_for(DailyBriefOutput)
    )
    assert "三日前落日山脉剑气冲霄" not in joined
    assert "青云宗已派内门精英封锁落日谷" in joined

    # 再快进 10 天（第 31 天），最后一条也过期并被确定性清理。
    await services.daily.timeskip(10)
    assert temp_state.load_world().macro_state.public_rumors == []


async def test_timeskip_prompts_never_include_hidden_truth_or_secret_items(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    temp_state.save_scene(scene)
    services, gateway = _services(
        temp_state,
        {DailyBriefOutput: _brief},
    )

    await services.daily.timeskip(7)

    joined = "\n".join(
        call.joined for call in gateway.calls_for(DailyBriefOutput)
    )
    assert "养蛊场" not in joined
    assert "玉瓶（带毒筑基丹）" not in joined
    assert "秘境出口的传送阵" not in joined

    lin_prompt = next(
        call.joined
        for call in gateway.calls_for(DailyBriefOutput)
        if "请以角色【林渊】" in call.joined
    )
    assert "【时间跨度】第 1 天 → 第 8 天" in lin_prompt
    assert "寿元无多" in lin_prompt
    assert "赵无极（char_zhao）" in lin_prompt


async def test_daily_prompt_allows_revealed_secret_in_memory(
    temp_state: StateManager,
) -> None:
    lin = temp_state.load_character("char_lin")
    lin.private_memory.append("我终于确认这里其实是养蛊场。")
    lin.revealed_phrases.append("养蛊场")
    temp_state.save_character(lin)
    services, _ = _services(temp_state, {DailyBriefOutput: _brief})

    result = await services.daily.timeskip(1)

    assert result.timeline_entry.end_day == 2
    assert temp_state.load_character("char_lin").private_memory[-1].startswith(
        "【第2天·日常】"
    )


async def test_daily_allows_globally_public_hidden_opportunity_name(
    temp_state: StateManager,
) -> None:
    scene = Scene(
        scene_id="scene_public",
        mode="NORMAL",
        status="SETTLED",
        location="秘境石室",
        participants=["char_lin"],
        initial_conflict="角落立着一块石碑。",
        hidden_opportunities=[
            HiddenOpportunity(
                id="opp_1",
                name="残缺剑意石碑",
                trigger_condition="观察石碑",
                reward="领悟剑意",
            )
        ],
    )
    temp_state.save_scene(scene)
    world = temp_state.load_world()
    world.macro_state.public_rumors.append(
        RumorItem(
            id="rumor_opportunity",
            content="有人看见残缺剑意石碑。",
            created_day=1,
            expires_day=30,
        )
    )
    temp_state.save_world(world)
    services, _ = _services(temp_state, {DailyBriefOutput: _brief})

    result = await services.daily.timeskip(1)

    assert result.timeline_entry.end_day == 2


async def test_daily_memory_opportunity_name_requires_revealed_phrases(
    temp_state: StateManager,
) -> None:
    scene = Scene(
        scene_id="scene_memory",
        mode="NORMAL",
        status="SETTLED",
        location="秘境石室",
        participants=["char_lin"],
        initial_conflict="角落立着一块石碑。",
        hidden_opportunities=[
            HiddenOpportunity(
                id="opp_1",
                name="残缺剑意石碑",
                trigger_condition="观察石碑",
                reward="领悟剑意",
            )
        ],
    )
    temp_state.save_scene(scene)
    lin = temp_state.load_character("char_lin")
    lin.private_memory.append("我总觉得残缺剑意石碑很关键。")
    temp_state.save_character(lin)
    services, _ = _services(temp_state, {DailyBriefOutput: _brief})

    with pytest.raises(ContextIsolationError, match="日常简报 Prompt"):
        await services.daily.timeskip(1)

    lin = temp_state.load_character("char_lin")
    lin.revealed_phrases.append("残缺剑意石碑")
    temp_state.save_character(lin)
    result = await services.daily.timeskip(1)

    assert result.timeline_entry.end_day == 2


async def test_timeskip_rejects_out_of_range_days(
    temp_state: StateManager,
) -> None:
    services, _ = _services(temp_state, {DailyBriefOutput: _brief})

    with pytest.raises(ValueError, match="1~365"):
        await services.daily.timeskip(0)
    with pytest.raises(ValueError, match="1~365"):
        await services.daily.timeskip(366)


async def test_locked_bottleneck_repairs_inconsistent_exp(
    temp_state: StateManager,
) -> None:
    su = temp_state.load_character("char_su")
    su.progression.bottleneck.locked = True
    su.progression.exp_progress = 60
    temp_state.save_character(su)
    services, _ = _services(temp_state, {DailyBriefOutput: _brief})

    await services.daily.timeskip(1)

    su = temp_state.load_character("char_su")
    assert su.progression.exp_progress == 100
    assert su.progression.bottleneck.locked is True


async def test_short_timeskip_accumulates_without_premature_lock(
    temp_state: StateManager,
) -> None:
    services, _ = _services(
        temp_state,
        {DailyBriefOutput: _brief},
    )

    await services.daily.timeskip(1)

    su = temp_state.load_character("char_su")
    zhao = temp_state.load_character("char_zhao")
    assert (su.progression.exp_progress, su.progression.bottleneck.locked) == (
        62,
        False,
    )
    assert (
        zhao.progression.exp_progress,
        zhao.progression.bottleneck.locked,
    ) == (47, False)


async def test_timeskip_skips_dead_characters_and_appends_entries(
    temp_state: StateManager,
) -> None:
    su = temp_state.load_character("char_su")
    su.status.alive = False
    temp_state.save_character(su)
    services, gateway = _services(
        temp_state,
        {DailyBriefOutput: _brief},
    )

    first = await services.daily.timeskip(7)
    second = await services.daily.timeskip(7)

    assert len(gateway.calls_for(DailyBriefOutput)) == 4
    assert len(first.timeline_entry.briefs) == 2
    assert len(second.timeline_entry.briefs) == 2
    timeline = temp_state.load_timeline()
    assert len(timeline.entries) == 2
    assert timeline.entries[0].start_day == 1
    assert timeline.entries[0].end_day == 8
    assert timeline.entries[1].start_day == 8
    assert timeline.entries[1].end_day == 15

    dead_su = temp_state.load_character("char_su")
    assert dead_su.progression.exp_progress == 60
    assert not any(
        brief.character_id == "char_su"
        for brief in second.timeline_entry.briefs
    )
