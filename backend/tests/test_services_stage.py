"""StageService：单步推演、SSE 事件顺序与硬性校验。"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import pytest

from app.core.context_builder import ContextIsolationError
from app.core.state_manager import StateManager
from app.schemas.agent_io import (
    CharacterActionOutput,
    CharacterStateUpdate,
    PickActorOutput,
    RefereeOutput,
    RefereeStateDiff,
)
from app.schemas.api import CreateSceneRequest
from app.schemas.scene import HiddenOpportunity, Scene, SceneEvent
from app.schemas.world import RumorItem, TickingClock
from app.services.errors import InvalidOperationError
from app.services.guards import apply_referee_state_diff
from app.services.runtime import Services, build_services
from app.services.stage_service import StageEvent
from tests.fakes import FakeGateway


def _services(
    state: StateManager,
    handlers: dict[type, Any],
) -> tuple[Services, FakeGateway]:
    gateway = FakeGateway(handlers)  # type: ignore[arg-type]
    return build_services(state=state, gateway=gateway), gateway


def _create_scene(
    services: Services,
    *,
    scene_id: str = "scene_stage",
    participants: list[str] | None = None,
) -> Scene:
    return services.stage.create_scene(
        CreateSceneRequest(
            scene_id=scene_id,
            mode="DUNGEON",
            location="秘境石室",
            participants=participants or ["char_lin", "char_zhao", "char_su"],
            initial_conflict="石室中央的玉瓶同时被三人盯上。",
            override_rules="秘境内空间紊乱，所有传音符彻底失效；灵力消耗速度加倍。",
            hidden_truth=(
                "落日秘境是上古剑修设下的养蛊场，"
                "玉瓶中的筑基丹涂有无色慢性散功毒。"
            ),
            secret_keywords=["养蛊场", "散功毒"],
            local_state={
                "环境": "毒瘴正从门缝渗入石室。",
                "场上物件": ["石台中央的玉瓶", "西北角落的焦黑残碑"],
            },
            ticking_clocks=[
                TickingClock(
                    id="clk_realm_collapse",
                    name="落日秘境毒瘴合拢、彻底崩塌",
                    remaining_hours=72,
                )
            ],
            hidden_opportunities=[
                HiddenOpportunity(
                    id="opp_1",
                    name="残缺剑意石碑",
                    trigger_condition="放弃争夺丹药并观察角落焦黑石碑",
                    reward="领悟剑意，解锁筑基瓶颈",
                )
            ],
        )
    )


def _action() -> CharacterActionOutput:
    return CharacterActionOutput(
        thought="赵无极修为碾压我，先示弱拖延。",
        action_intent="后退半步，手按剑柄",
        speech="赵师兄先请。",
    )


def _referee(**overrides: object) -> RefereeOutput:
    payload: dict[str, object] = {
        "referee_result": "林渊后退半步，赵无极冷笑并未立刻动手。",
        "state_diff": RefereeStateDiff(),
        "triggered_opportunity_id": None,
    }
    payload.update(overrides)
    return RefereeOutput.model_validate(payload)


async def test_forced_turn_emits_events_and_persists_diff(
    temp_state: StateManager,
) -> None:
    services, gateway = _services(
        temp_state,
        {
            CharacterActionOutput: _action(),
            RefereeOutput: _referee(
                state_diff=RefereeStateDiff(
                    scene_local_state={"玉瓶（带毒筑基丹）": "被林渊握在手中"},
                    character_updates={
                        "char_lin": CharacterStateUpdate(
                            hp="轻伤",
                            debuffs=["左臂剑伤"],
                        )
                    },
                ),
                triggered_opportunity_id="opp_1",
            ),
        },
    )
    scene = _create_scene(services)

    events = [
        event
        async for event in services.stage.next_turn(
            scene.scene_id,
            forced_actor_id="char_lin",
        )
    ]

    assert [event.name for event in events] == [
        "actor_picked",
        "char_acted",
        "turn_done",
    ]
    assert events[0].data["actor_id"] == "char_lin"
    assert events[1].data["thought"] == "赵无极修为碾压我，先示弱拖延。"

    payload = events[2].data
    assert payload["event"]["triggered_opportunity_id"] == "opp_1"
    assert payload["event"]["turn"] == 1
    assert payload["scene"]["status"] == "ACTIVE"
    assert len(payload["scene"]["events"]) == 1

    assert gateway.calls_for(PickActorOutput) == []
    lin = temp_state.load_character("char_lin")
    assert lin.status.hp == "轻伤"
    assert lin.status.debuffs == ["左臂剑伤"]
    stored_scene = temp_state.load_scene(scene.scene_id)
    assert stored_scene.local_state["玉瓶（带毒筑基丹）"] == (
        "被林渊握在手中"
    )
    assert temp_state.load_scene(scene.scene_id).events[0].actor_id == "char_lin"
    assert list(temp_state.data_dir.rglob("*.tmp")) == []


async def test_actor_context_isolated_and_referee_sees_hidden_truth(
    temp_state: StateManager,
) -> None:
    services, gateway = _services(
        temp_state,
        {
            CharacterActionOutput: _action(),
            RefereeOutput: _referee(),
        },
    )
    scene = _create_scene(services)
    scene.events.append(
        SceneEvent(
            turn=1,
            type="CHARACTER_TURN",
            actor_id="char_zhao",
            actor_name="赵无极",
            private_thought="赵无极的秘密计划：先稳住两人再逐个除掉。",
            action_intent="暗中掐诀",
            speech="算你识相。",
            referee_result="赵无极按住剑柄。",
        )
    )
    temp_state.save_scene(scene)

    await _collect(
        services.stage.next_turn(scene.scene_id, forced_actor_id="char_lin")
    )

    actor_call = gateway.calls_for(CharacterActionOutput)[0]
    assert "养蛊场" not in actor_call.joined
    assert "赵无极的秘密计划" not in actor_call.joined
    assert "赵无极（char_zhao）" in actor_call.joined
    assert "苏晚（char_su）" in actor_call.joined

    referee_call = gateway.calls_for(RefereeOutput)[0]
    assert "养蛊场" in referee_call.joined
    assert "赵无极的秘密计划" not in referee_call.joined
    assert "赵无极按住剑柄" in referee_call.joined
    assert referee_call.tier == "strong"


async def test_auto_pick_uses_fast_model_and_minimal_projection(
    temp_state: StateManager,
) -> None:
    services, gateway = _services(
        temp_state,
        {
            PickActorOutput: PickActorOutput(actor_id="char_su"),
            CharacterActionOutput: _action(),
            RefereeOutput: _referee(),
        },
    )
    scene = _create_scene(services)

    events = [
        event
        async for event in services.stage.next_turn(scene.scene_id)
    ]

    assert events[0].data["actor_id"] == "char_su"
    pick_call = gateway.calls_for(PickActorOutput)[0]
    assert pick_call.tier == "fast"
    assert "寿元无多" not in pick_call.joined
    assert "袖中蚀骨粉" not in pick_call.joined
    assert "char_lin｜林渊" in pick_call.joined


async def test_invalid_pick_result_is_rejected(
    temp_state: StateManager,
) -> None:
    services, _ = _services(
        temp_state,
        {
            PickActorOutput: PickActorOutput(actor_id="char_ghost"),
            CharacterActionOutput: _action(),
            RefereeOutput: _referee(),
        },
    )
    scene = _create_scene(services)

    with pytest.raises(InvalidOperationError, match="不在场景"):
        await _collect(services.stage.next_turn(scene.scene_id))

    assert temp_state.load_scene(scene.scene_id).events == []


async def test_dead_forced_actor_is_rejected(
    temp_state: StateManager,
) -> None:
    services, _ = _services(temp_state, {})
    scene = _create_scene(services)
    su = temp_state.load_character("char_su")
    su.status.alive = False
    temp_state.save_character(su)

    with pytest.raises(InvalidOperationError, match="已死亡"):
        await _collect(
            services.stage.next_turn(
                scene.scene_id,
                forced_actor_id="char_su",
            )
        )


async def test_state_diff_cannot_touch_non_participant(
    temp_state: StateManager,
) -> None:
    services, _ = _services(
        temp_state,
        {
            CharacterActionOutput: _action(),
            RefereeOutput: _referee(
                state_diff=RefereeStateDiff(
                    character_updates={
                        "char_su": CharacterStateUpdate(hp="重伤")
                    }
                )
            ),
        },
    )
    scene = _create_scene(services, participants=["char_lin", "char_zhao"])

    with pytest.raises(InvalidOperationError, match="非在场角色"):
        await _collect(
            services.stage.next_turn(scene.scene_id, forced_actor_id="char_lin")
        )

    assert temp_state.load_scene(scene.scene_id).events == []
    assert temp_state.load_character("char_su").status.hp == "健康"


async def test_referee_output_leaking_secret_is_not_persisted(
    temp_state: StateManager,
) -> None:
    services, _ = _services(
        temp_state,
        {
            CharacterActionOutput: _action(),
            RefereeOutput: _referee(referee_result="这里其实是养蛊场。"),
        },
    )
    scene = _create_scene(services)

    with pytest.raises(ContextIsolationError, match="裁判"):
        await _collect(
            services.stage.next_turn(scene.scene_id, forced_actor_id="char_lin")
        )
    assert temp_state.load_scene(scene.scene_id).events == []


async def test_actor_output_leaking_secret_is_not_persisted(
    temp_state: StateManager,
) -> None:
    services, _ = _services(
        temp_state,
        {
            CharacterActionOutput: CharacterActionOutput(
                thought="我得试探一下。",
                action_intent="环顾四周",
                speech="这里其实是养蛊场。",
            ),
            RefereeOutput: _referee(),
        },
    )
    scene = _create_scene(services)

    with pytest.raises(ContextIsolationError, match="speech"):
        await _collect(
            services.stage.next_turn(scene.scene_id, forced_actor_id="char_lin")
        )
    assert temp_state.load_scene(scene.scene_id).events == []


async def test_referee_can_reveal_triggered_opportunity_name(
    temp_state: StateManager,
) -> None:
    services, _ = _services(
        temp_state,
        {
            CharacterActionOutput: _action(),
            RefereeOutput: _referee(
                referee_result="林渊看见了角落那块残缺剑意石碑。",
                triggered_opportunity_id="opp_1",
            ),
        },
    )
    scene = _create_scene(services)

    events = await _collect(
        services.stage.next_turn(scene.scene_id, forced_actor_id="char_lin")
    )

    assert events[-1].data["event"]["triggered_opportunity_id"] == "opp_1"


async def test_referee_output_cannot_echo_private_thought(
    temp_state: StateManager,
) -> None:
    services, _ = _services(
        temp_state,
        {
            CharacterActionOutput: _action(),
            RefereeOutput: _referee(
                referee_result="赵无极修为碾压我，先示弱拖延。",
            ),
        },
    )
    scene = _create_scene(services)

    with pytest.raises(ContextIsolationError, match="裁判"):
        await _collect(
            services.stage.next_turn(scene.scene_id, forced_actor_id="char_lin")
        )
    assert temp_state.load_scene(scene.scene_id).events == []


async def test_pick_prompt_cannot_contain_leaked_secret(
    temp_state: StateManager,
) -> None:
    services, gateway = _services(
        temp_state,
        {PickActorOutput: PickActorOutput(actor_id="char_lin")},
    )
    scene = _create_scene(services)
    scene.events.append(
        SceneEvent(
            turn=1,
            type="DIVINE_INJECT",
            referee_result="这里其实是养蛊场。",
        )
    )
    temp_state.save_scene(scene)

    with pytest.raises(ContextIsolationError, match="选角 Prompt"):
        await _collect(services.stage.next_turn(scene.scene_id))
    assert gateway.calls == []


async def test_state_diff_cannot_carry_hidden_opportunity_name(
    temp_state: StateManager,
) -> None:
    services, _ = _services(
        temp_state,
        {
            CharacterActionOutput: _action(),
            RefereeOutput: _referee(
                state_diff=RefereeStateDiff(
                    character_updates={
                        "char_lin": CharacterStateUpdate(
                            debuffs=["残缺剑意石碑"]
                        )
                    }
                )
            ),
        },
    )
    scene = _create_scene(services)

    with pytest.raises(ContextIsolationError, match="裁判"):
        await _collect(
            services.stage.next_turn(scene.scene_id, forced_actor_id="char_lin")
        )
    assert temp_state.load_scene(scene.scene_id).events == []


async def test_state_diff_cannot_carry_secret_keyword_in_key_item(
    temp_state: StateManager,
) -> None:
    services, _ = _services(
        temp_state,
        {
            CharacterActionOutput: _action(),
            RefereeOutput: _referee(
                state_diff=RefereeStateDiff(
                    scene_local_state={"线索": "这里其实是养蛊场。"}
                )
            ),
        },
    )
    scene = _create_scene(services)

    with pytest.raises(ContextIsolationError, match="裁判"):
        await _collect(
            services.stage.next_turn(scene.scene_id, forced_actor_id="char_lin")
        )
    assert temp_state.load_scene(scene.scene_id).events == []


async def test_triggered_opportunity_allows_name_in_state_diff(
    temp_state: StateManager,
) -> None:
    services, _ = _services(
        temp_state,
        {
            CharacterActionOutput: _action(),
            RefereeOutput: _referee(
                triggered_opportunity_id="opp_1",
                state_diff=RefereeStateDiff(
                    character_updates={
                        "char_lin": CharacterStateUpdate(
                            debuffs=["残缺剑意石碑"]
                        )
                    }
                ),
            ),
        },
    )
    scene = _create_scene(services)

    events = await _collect(
        services.stage.next_turn(scene.scene_id, forced_actor_id="char_lin")
    )

    assert events[-1].data["event"]["triggered_opportunity_id"] == "opp_1"
    assert temp_state.load_character("char_lin").status.debuffs == [
        "残缺剑意石碑"
    ]
    assert "残缺剑意石碑" in temp_state.load_character(
        "char_lin"
    ).revealed_phrases


async def test_short_trigger_condition_does_not_block_actor_action(
    temp_state: StateManager,
) -> None:
    services, _ = _services(
        temp_state,
        {
            CharacterActionOutput: CharacterActionOutput(
                thought="先看看那块石头。",
                action_intent="观察石碑",
                speech="",
            ),
            RefereeOutput: _referee(),
        },
    )
    scene = services.stage.create_scene(
        CreateSceneRequest(
            scene_id="scene_short",
            mode="DUNGEON",
            location="秘境石室",
            participants=["char_lin", "char_zhao"],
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
    )

    events = await _collect(
        services.stage.next_turn(scene.scene_id, forced_actor_id="char_lin")
    )
    assert events[-1].name == "turn_done"


async def test_actor_output_still_blocks_unrevealed_opportunity_name(
    temp_state: StateManager,
) -> None:
    services, _ = _services(
        temp_state,
        {
            CharacterActionOutput: CharacterActionOutput(
                thought="我好像认得它。",
                action_intent="走近角落",
                speech="这是残缺剑意石碑。",
            ),
            RefereeOutput: _referee(),
        },
    )
    scene = _create_scene(services)

    with pytest.raises(ContextIsolationError, match="残缺剑意石碑"):
        await _collect(
            services.stage.next_turn(scene.scene_id, forced_actor_id="char_lin")
        )
    assert temp_state.load_scene(scene.scene_id).events == []


async def test_actor_can_repeat_name_from_own_known_field(
    temp_state: StateManager,
) -> None:
    lin = temp_state.load_character("char_lin")
    lin.progression.bottleneck.requirement = "观察残缺剑意石碑"
    temp_state.save_character(lin)
    services, _ = _services(
        temp_state,
        {
            CharacterActionOutput: CharacterActionOutput(
                thought="我记得瓶颈条件。",
                action_intent="低声自语",
                speech="残缺剑意石碑",
            ),
            RefereeOutput: _referee(),
        },
    )
    scene = _create_scene(services)

    events = await _collect(
        services.stage.next_turn(scene.scene_id, forced_actor_id="char_lin")
    )
    assert events[-1].name == "turn_done"


async def test_public_revealed_opportunity_name_does_not_block_new_scene(
    temp_state: StateManager,
) -> None:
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
    services, _ = _services(
        temp_state,
        {
            CharacterActionOutput: _action(),
            RefereeOutput: _referee(),
        },
    )
    scene = _create_scene(services)

    events = await _collect(
        services.stage.next_turn(scene.scene_id, forced_actor_id="char_lin")
    )
    assert events[-1].name == "turn_done"


async def test_inject_secret_requires_explicit_reveal(
    temp_state: StateManager,
) -> None:
    services, _ = _services(temp_state, {})
    scene = _create_scene(services)

    with pytest.raises(InvalidOperationError, match="未声明的秘密"):
        await services.stage.inject(
            scene.scene_id,
            "这里其实是养蛊场。",
        )
    assert temp_state.load_scene(scene.scene_id).events == []

    event = await services.stage.inject(
        scene.scene_id,
        "这里其实是养蛊场。",
        reveal_phrases=["养蛊场"],
    )
    assert event.revealed_phrases == ["养蛊场"]
    assert "养蛊场" in temp_state.load_character("char_lin").revealed_phrases

    with pytest.raises(InvalidOperationError, match="必须出现在"):
        await services.stage.inject(
            scene.scene_id,
            "无事发生。",
            reveal_phrases=["养蛊场"],
        )


async def test_injected_reveal_allows_next_actor_context(
    temp_state: StateManager,
) -> None:
    services, _ = _services(
        temp_state,
        {
            CharacterActionOutput: _action(),
            RefereeOutput: _referee(),
        },
    )
    scene = _create_scene(services)
    await services.stage.inject(
        scene.scene_id,
        "这里其实是养蛊场。",
        reveal_phrases=["养蛊场"],
    )

    events = await _collect(
        services.stage.next_turn(scene.scene_id, forced_actor_id="char_lin")
    )
    assert events[-1].name == "turn_done"


async def test_inject_cannot_copy_private_thought(
    temp_state: StateManager,
) -> None:
    services, _ = _services(temp_state, {})
    scene = _create_scene(services)
    private_thought = "赵无极的秘密计划：先稳住两人再逐个除掉。"
    scene.events.append(
        SceneEvent(
            turn=1,
            type="CHARACTER_TURN",
            actor_id="char_zhao",
            actor_name="赵无极",
            private_thought=private_thought,
            action_intent="暗中掐诀",
            speech="算你识相。",
            referee_result="赵无极按住剑柄。",
            visible_to=["char_zhao"],
        )
    )
    temp_state.save_scene(scene)

    with pytest.raises(InvalidOperationError, match="他人内心"):
        await services.stage.inject(scene.scene_id, private_thought)
    assert len(temp_state.load_scene(scene.scene_id).events) == 1


async def test_inject_cannot_copy_cross_scene_private_thought(
    temp_state: StateManager,
) -> None:
    services, _ = _services(temp_state, {})
    scene_a = _create_scene(services, scene_id="scene_a")
    private_thought = "苏晚只对空气说的秘密：袖中蚀骨粉只剩最后一撮。"
    scene_a.events.append(
        SceneEvent(
            turn=1,
            type="CHARACTER_TURN",
            actor_id="char_su",
            actor_name="苏晚",
            private_thought=private_thought,
            action_intent="低头整理袖口",
            speech="小女子只求活命。",
            referee_result="苏晚退到角落。",
            visible_to=["char_su"],
        )
    )
    scene_a.status = "SETTLED"
    temp_state.save_scene(scene_a)
    scene_b = _create_scene(services, scene_id="scene_b")

    with pytest.raises(InvalidOperationError, match="他人内心"):
        await services.stage.inject(scene_b.scene_id, private_thought)
    assert temp_state.load_scene(scene_b.scene_id).events == []


async def test_inject_opportunity_name_requires_reveal(
    temp_state: StateManager,
) -> None:
    services, _ = _services(
        temp_state,
        {
            CharacterActionOutput: _action(),
            RefereeOutput: _referee(),
        },
    )
    scene = _create_scene(services)

    with pytest.raises(InvalidOperationError, match="未声明的秘密"):
        await services.stage.inject(
            scene.scene_id,
            "角落那块残缺剑意石碑似乎有古怪。",
        )

    await services.stage.inject(
        scene.scene_id,
        "角落那块残缺剑意石碑似乎有古怪。",
        reveal_phrases=["残缺剑意石碑"],
    )
    assert "残缺剑意石碑" in temp_state.load_character(
        "char_lin"
    ).revealed_phrases

    events = await _collect(
        services.stage.next_turn(scene.scene_id, forced_actor_id="char_lin")
    )
    assert events[-1].name == "turn_done"


async def test_character_revealed_phrase_persists_across_scenes(
    temp_state: StateManager,
) -> None:
    services, _ = _services(
        temp_state,
        {
            CharacterActionOutput: _action(),
            RefereeOutput: _referee(),
        },
    )
    scene_a = _create_scene(services, scene_id="scene_a")
    await services.stage.inject(
        scene_a.scene_id,
        "这里其实是养蛊场。",
        reveal_phrases=["养蛊场"],
    )
    lin = temp_state.load_character("char_lin")
    lin.private_memory.append("我终于确认这里其实是养蛊场。")
    temp_state.save_character(lin)
    scene_a.status = "SETTLED"
    temp_state.save_scene(scene_a)

    scene_b = _create_scene(services, scene_id="scene_b")
    events = await _collect(
        services.stage.next_turn(scene_b.scene_id, forced_actor_id="char_lin")
    )
    assert events[-1].name == "turn_done"


async def test_hidden_opportunity_cannot_trigger_twice(
    temp_state: StateManager,
) -> None:
    services, _ = _services(
        temp_state,
        {
            CharacterActionOutput: _action(),
            RefereeOutput: _referee(triggered_opportunity_id="opp_1"),
        },
    )
    scene = _create_scene(services)
    scene.events.append(
        SceneEvent(
            turn=1,
            type="CHARACTER_TURN",
            actor_id="char_lin",
            actor_name="林渊",
            private_thought="我已经看过石碑。",
            action_intent="观察石碑",
            speech="",
            referee_result="林渊发现了残缺剑意石碑。",
            triggered_opportunity_id="opp_1",
        )
    )
    temp_state.save_scene(scene)

    # 模型重复“触发”同一机缘时，本轮仍可落盘，但不得再次写入 ID：
    # 已触发事实只能保留一次，后续同物象描写按普通叙事处理。
    events = await _collect(
        services.stage.next_turn(scene.scene_id, forced_actor_id="char_lin")
    )
    assert events[-1].name == "turn_done"

    stored = temp_state.load_scene(scene.scene_id)
    triggered = [
        event
        for event in stored.events
        if event.triggered_opportunity_id == "opp_1"
    ]
    assert len(triggered) == 1
    assert stored.events[-1].triggered_opportunity_id is None


async def test_triggered_opportunity_must_belong_to_scene(
    temp_state: StateManager,
) -> None:
    services, _ = _services(
        temp_state,
        {
            CharacterActionOutput: _action(),
            RefereeOutput: _referee(triggered_opportunity_id="opp_missing"),
        },
    )
    scene = _create_scene(services)

    with pytest.raises(InvalidOperationError, match="隐藏机缘"):
        await _collect(
            services.stage.next_turn(scene.scene_id, forced_actor_id="char_lin")
        )
    assert temp_state.load_scene(scene.scene_id).events == []


def test_state_diff_cannot_resurrect_dead_character(
    temp_state: StateManager,
) -> None:
    world = temp_state.load_world()
    lin = temp_state.load_character("char_lin")
    lin.status.alive = False
    characters = {"char_lin": lin}
    scene = Scene(
        scene_id="scene_check",
        mode="NORMAL",
        location="秘境石室",
        participants=["char_lin"],
        initial_conflict="尸检。",
    )

    with pytest.raises(InvalidOperationError, match="复活"):
        apply_referee_state_diff(
            world,
            characters,
            scene,
            RefereeStateDiff(
                character_updates={
                    "char_lin": CharacterStateUpdate(alive=True)
                }
            ),
        )


async def test_inject_broadcast_and_visible_to_validation(
    temp_state: StateManager,
) -> None:
    services, _ = _services(temp_state, {})
    scene = _create_scene(services)

    event = await services.stage.inject(
        scene.scene_id,
        "石室顶部突然落下巨石。",
    )
    assert event.type == "DIVINE_INJECT"
    assert event.visible_to is None
    assert event.turn == 1

    hidden = await services.stage.inject(
        scene.scene_id,
        "只有苏晚看见一道暗门。",
        visible_to=["char_su"],
    )
    assert hidden.visible_to == ["char_su"]
    assert hidden.turn == 2

    with pytest.raises(InvalidOperationError, match="非在场角色"):
        await services.stage.inject(
            scene.scene_id,
            "不存在的角色。",
            visible_to=["char_ghost"],
        )


async def test_referee_diff_applies_inventory_local_state_clocks_and_rumors(
    temp_state: StateManager,
) -> None:
    services, _ = _services(
        temp_state,
        {
            CharacterActionOutput: _action(),
            RefereeOutput: _referee(
                state_diff=RefereeStateDiff(
                    scene_local_state={"石门": "毒瘴已封死"},
                    ticking_clocks={"clk_realm_collapse": 48},
                    character_updates={
                        "char_lin": CharacterStateUpdate(
                            inventory_add=["玉瓶（带毒筑基丹）"]
                        ),
                        "char_su": CharacterStateUpdate(
                            inventory_remove=[
                                "蚀骨粉（无色无味，接触伤口发作）"
                            ]
                        ),
                    },
                    new_public_rumors=["落日秘境深处传来崩塌声。"],
                )
            ),
        },
    )
    scene = _create_scene(services)

    await _collect(
        services.stage.next_turn(scene.scene_id, forced_actor_id="char_lin")
    )

    stored_scene = temp_state.load_scene(scene.scene_id)
    assert stored_scene.local_state["石门"] == "毒瘴已封死"
    assert stored_scene.ticking_clocks[0].remaining_hours == 48
    assert "玉瓶（带毒筑基丹）" in temp_state.load_character(
        "char_lin"
    ).inventory
    assert "蚀骨粉（无色无味，接触伤口发作）" not in temp_state.load_character(
        "char_su"
    ).inventory
    new_rumor = next(
        rumor
        for rumor in temp_state.load_world().macro_state.public_rumors
        if rumor.content == "落日秘境深处传来崩塌声。"
    )
    assert new_rumor.id.startswith("rumor_")
    assert new_rumor.created_day == 1
    assert new_rumor.expires_day == 15


async def test_referee_diff_cannot_remove_unheld_inventory(
    temp_state: StateManager,
) -> None:
    services, _ = _services(
        temp_state,
        {
            CharacterActionOutput: _action(),
            RefereeOutput: _referee(
                state_diff=RefereeStateDiff(
                    character_updates={
                        "char_lin": CharacterStateUpdate(
                            inventory_remove=["从未见过的储物袋"]
                        )
                    }
                )
            ),
        },
    )
    scene = _create_scene(services)

    with pytest.raises(InvalidOperationError, match="未持有"):
        await _collect(
            services.stage.next_turn(scene.scene_id, forced_actor_id="char_lin")
        )
    assert temp_state.load_scene(scene.scene_id).events == []


async def test_referee_diff_cannot_touch_unknown_scene_clock(
    temp_state: StateManager,
) -> None:
    services, _ = _services(
        temp_state,
        {
            CharacterActionOutput: _action(),
            RefereeOutput: _referee(
                state_diff=RefereeStateDiff(
                    ticking_clocks={"clk_missing": 10}
                )
            ),
        },
    )
    scene = _create_scene(services)

    with pytest.raises(InvalidOperationError, match="不存在的倒计时"):
        await _collect(
            services.stage.next_turn(scene.scene_id, forced_actor_id="char_lin")
        )
    assert temp_state.load_scene(scene.scene_id).events == []


async def test_referee_new_public_rumor_cannot_leak_hidden_truth(
    temp_state: StateManager,
) -> None:
    services, _ = _services(
        temp_state,
        {
            CharacterActionOutput: _action(),
            RefereeOutput: _referee(
                state_diff=RefereeStateDiff(
                    new_public_rumors=["这里其实是上古剑修设下的养蛊场。"]
                )
            ),
        },
    )
    scene = _create_scene(services)

    with pytest.raises(ContextIsolationError, match="new_public_rumors"):
        await _collect(
            services.stage.next_turn(scene.scene_id, forced_actor_id="char_lin")
        )
    assert temp_state.load_scene(scene.scene_id).events == []
    assert not any(
        "养蛊场" in rumor
        for rumor in temp_state.load_world().macro_state.public_rumors
    )


async def test_referee_new_public_rumor_cannot_repeat_private_event(
    temp_state: StateManager,
) -> None:
    services, _ = _services(
        temp_state,
        {
            CharacterActionOutput: _action(),
            RefereeOutput: _referee(
                state_diff=RefereeStateDiff(
                    new_public_rumors=["只有赵无极听见的密语"]
                )
            ),
        },
    )
    scene = _create_scene(services)
    scene.events.append(
        SceneEvent(
            turn=1,
            type="CHARACTER_TURN",
            actor_id="char_zhao",
            actor_name="赵无极",
            private_thought="不能让别人知道。",
            action_intent="低声传音",
            speech="只有赵无极听见的密语",
            referee_result="赵无极以传音入密对某人说了一句话。",
            visible_to=["char_zhao"],
        )
    )
    temp_state.save_scene(scene)

    with pytest.raises(ContextIsolationError, match="私密事件"):
        await _collect(
            services.stage.next_turn(scene.scene_id, forced_actor_id="char_lin")
        )
    assert len(temp_state.load_scene(scene.scene_id).events) == 1


async def test_referee_result_cannot_repeat_private_event(
    temp_state: StateManager,
) -> None:
    services, _ = _services(
        temp_state,
        {
            CharacterActionOutput: _action(),
            RefereeOutput: _referee(
                referee_result="只有赵无极听见的密语"
            ),
        },
    )
    scene = _create_scene(services)
    scene.events.append(
        SceneEvent(
            turn=1,
            type="CHARACTER_TURN",
            actor_id="char_zhao",
            actor_name="赵无极",
            private_thought="不能让别人知道。",
            action_intent="低声传音",
            speech="只有赵无极听见的密语",
            referee_result="赵无极以传音入密对某人说了一句话。",
            visible_to=["char_zhao"],
        )
    )
    temp_state.save_scene(scene)

    with pytest.raises(ContextIsolationError, match="私密事件"):
        await _collect(
            services.stage.next_turn(scene.scene_id, forced_actor_id="char_lin")
        )
    assert len(temp_state.load_scene(scene.scene_id).events) == 1


async def _collect(
    iterator: AsyncIterator[StageEvent],
) -> list[StageEvent]:
    return [event async for event in iterator]
