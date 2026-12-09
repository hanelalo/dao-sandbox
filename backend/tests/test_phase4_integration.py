"""M4 联调回归：SSE 契约、全局写锁、失败不落盘与完整闭环。"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest

from app.core.state_manager import StateManager
from app.main import create_app
from app.schemas.agent_io import (
    AftermathSummaryOutput,
    CharacterActionOutput,
    DailyBriefOutput,
    PublicRumorsOutput,
    RefereeOutput,
    RefereeStateDiff,
    ReflectionOutput,
    WriterOutput,
)
from app.schemas.api import (
    CreateSceneRequest,
    WriterRenderRequest,
)
from app.services.runtime import Services, build_services
from tests.fakes import FakeGateway

SCENE_BODY: dict[str, Any] = {
    "scene_id": "scene_phase4",
    "mode": "DUNGEON",
    "location": "秘境石室",
    "participants": ["char_lin", "char_zhao", "char_su"],
    "initial_conflict": "石室中央的玉瓶同时被三人盯上。",
    "override_rules": "秘境内空间紊乱，所有传音符彻底失效；灵力消耗速度加倍。",
}


def _action(messages: list[dict[str, str]]) -> CharacterActionOutput:
    text = "\n".join(message["content"] for message in messages)
    if "你正在扮演角色【赵无极】" in text:
        return CharacterActionOutput(
            thought="两个蝼蚁，先看他们互相试探。",
            action_intent="按住剑柄，灵识扫过石室角落",
            speech="算你识相。",
        )
    if "你正在扮演角色【苏晚】" in text:
        return CharacterActionOutput(
            thought="让他们先争，我只在最乱时出手。",
            action_intent="低头整理袖口，指尖捻住毒粉",
            speech="小女子只求活命。",
        )
    return CharacterActionOutput(
        thought="先示弱，摸清底牌。",
        action_intent="后退半步，手按剑柄",
        speech="赵师兄先请。",
    )


def _handlers() -> dict[type, Any]:
    return {
        CharacterActionOutput: _action,
        RefereeOutput: RefereeOutput(
            referee_result="林渊后退半步，赵无极冷笑。",
            state_diff=RefereeStateDiff(),
        ),
        ReflectionOutput: ReflectionOutput(
            memory_summary="我暂时活了下来。",
            updated_worldview="不能相信任何人。",
            updated_goal="先找出口。",
            relationship_updates={},
            bottleneck_unlocked=False,
        ),
        DailyBriefOutput: DailyBriefOutput(brief="这些天闭门修炼，顺便打听消息。"),
        AftermathSummaryOutput: AftermathSummaryOutput(
            summary="石室暂时安静下来。",
            character_notes=[],
        ),
        PublicRumorsOutput: PublicRumorsOutput(
            new_rumors=[
                {
                    "content": "有人在落日谷听见石室方向传来异响。",
                    "ttl_days": 14,
                }
            ],
        ),
        WriterOutput: WriterOutput(
            title="第一章 落日残碑",
            markdown="石室里没有风。\n\n林渊按住剑柄，听见毒瘴在门外合拢。",
        ),
    }


def _services(
    state: StateManager,
    gateway: FakeGateway,
) -> Services:
    return build_services(state=state, gateway=gateway)


def _create_scene(services: Services) -> str:
    scene = services.stage.create_scene(
        CreateSceneRequest(**SCENE_BODY)
    )
    return scene.scene_id


class BlockingActionGateway(FakeGateway):
    """在角色行动处阻塞，用于观察全局写锁的串行化行为。"""

    def __init__(self, handlers: dict[type, Any]) -> None:
        super().__init__(handlers)
        self.action_started = asyncio.Event()
        self.release_action = asyncio.Event()

    async def complete_structured(
        self,
        messages: Any,
        response_model: Any,
        *,
        tier: str = "strong",
        **kwargs: Any,
    ) -> Any:
        if response_model is CharacterActionOutput:
            self.action_started.set()
            await self.release_action.wait()
        return await super().complete_structured(
            messages,
            response_model,
            tier=tier,
            **kwargs,
        )


class RepeatOpportunityGateway(FakeGateway):
    """每轮都声称触发了同一隐藏机缘，验证服务层降级而非整轮失败。"""

    async def complete_structured(
        self,
        messages: Any,
        response_model: Any,
        *,
        tier: str = "strong",
        **kwargs: Any,
    ) -> Any:
        if response_model is RefereeOutput:
            return RefereeOutput(
                referee_result="林渊在残碑上看见一线剑痕。",
                state_diff=RefereeStateDiff(),
                triggered_opportunity_id="opp_1",
            )
        return await super().complete_structured(
            messages,
            response_model,
            tier=tier,
            **kwargs,
        )


class RepeatNamedOpportunityGateway(FakeGateway):
    """重复触发且裁判复述机缘名/条件/奖励；验证降级轮白名单。"""

    async def complete_structured(
        self,
        messages: Any,
        response_model: Any,
        *,
        tier: str = "strong",
        **kwargs: Any,
    ) -> Any:
        if response_model is RefereeOutput:
            return RefereeOutput(
                referee_result=(
                    "林渊再次看清了残缺剑意石碑，想起"
                    "“放弃争夺丹药并观察角落焦黑石碑”，"
                    "但“领悟剑意，解锁筑基瓶颈”的机会已经过去。"
                ),
                state_diff=RefereeStateDiff(),
                triggered_opportunity_id="opp_1",
            )
        return await super().complete_structured(
            messages,
            response_model,
            tier=tier,
            **kwargs,
        )


class FailingRefereeGateway(FakeGateway):
    """角色行动成功、裁判失败：验证本轮不会留下半状态。"""

    async def complete_structured(
        self,
        messages: Any,
        response_model: Any,
        *,
        tier: str = "strong",
        **kwargs: Any,
    ) -> Any:
        if response_model is RefereeOutput:
            raise RuntimeError("referee boom")
        return await super().complete_structured(
            messages,
            response_model,
            tier=tier,
            **kwargs,
        )


async def test_inject_waits_for_inflight_turn_and_then_persists(
    temp_state: StateManager,
) -> None:
    gateway = BlockingActionGateway(_handlers())
    services = _services(temp_state, gateway)
    scene_id = _create_scene(services)

    seen: list[str] = []

    async def consume_turn() -> None:
        async for event in services.stage.next_turn(
            scene_id,
            forced_actor_id="char_lin",
        ):
            seen.append(event.name)

    turn_task = asyncio.create_task(consume_turn())
    await asyncio.wait_for(gateway.action_started.wait(), timeout=1.0)

    inject_task = asyncio.create_task(
        services.stage.inject(scene_id, "石室大门开始坍塌。")
    )
    await asyncio.sleep(0.05)
    # 全局写锁：本轮尚未 turn_done 落盘，inject 必须等待。
    assert not inject_task.done()
    assert seen == ["actor_picked"]

    gateway.release_action.set()
    await asyncio.wait_for(turn_task, timeout=1.0)
    injected = await asyncio.wait_for(inject_task, timeout=1.0)
    assert injected.type == "DIVINE_INJECT"

    scene = temp_state.load_scene(scene_id)
    assert [event.type for event in scene.events] == [
        "CHARACTER_TURN",
        "DIVINE_INJECT",
    ]


async def test_failed_turn_leaves_no_partial_state_and_releases_lock(
    temp_state: StateManager,
) -> None:
    gateway = FailingRefereeGateway(_handlers())
    services = _services(temp_state, gateway)
    scene_id = _create_scene(services)

    with pytest.raises(RuntimeError, match="referee boom"):
        async for _ in services.stage.next_turn(
            scene_id,
            forced_actor_id="char_lin",
        ):
            pass

    scene = temp_state.load_scene(scene_id)
    assert scene.events == []
    lin = temp_state.load_character("char_lin")
    assert lin.status.hp == "健康"

    # 异常退出后锁必须释放，后续 inject 仍可正常落盘。
    injected = await asyncio.wait_for(
        services.stage.inject(scene_id, "石室大门开始坍塌。"),
        timeout=1.0,
    )
    assert injected.type == "DIVINE_INJECT"
    assert len(temp_state.load_scene(scene_id).events) == 1


async def test_repeat_opportunity_is_downgraded_to_narrative(
    temp_state: StateManager,
) -> None:
    gateway = RepeatOpportunityGateway(_handlers())
    services = _services(temp_state, gateway)
    scene = services.stage.create_scene(
        CreateSceneRequest(
            **{
                **SCENE_BODY,
                "scene_id": "scene_phase4_opp",
                "hidden_opportunities": [
                    {
                        "id": "opp_1",
                        "name": "残缺剑意石碑",
                        "trigger_condition": "观察角落焦黑石碑",
                        "reward": "领悟剑意，解锁筑基瓶颈",
                    }
                ],
            }
        )
    )

    for actor_id in ("char_lin", "char_zhao"):
        async for _ in services.stage.next_turn(
            scene.scene_id,
            forced_actor_id=actor_id,
        ):
            pass

    stored = temp_state.load_scene(scene.scene_id)
    assert [event.triggered_opportunity_id for event in stored.events] == [
        "opp_1",
        None,
    ]


async def test_repeat_opportunity_details_are_allowed_after_broadcast_trigger(
    temp_state: StateManager,
) -> None:
    gateway = RepeatNamedOpportunityGateway(_handlers())
    services = _services(temp_state, gateway)
    scene = services.stage.create_scene(
        CreateSceneRequest(
            **{
                **SCENE_BODY,
                "scene_id": "scene_phase4_named",
                "hidden_opportunities": [
                    {
                        "id": "opp_1",
                        "name": "残缺剑意石碑",
                        "trigger_condition": "放弃争夺丹药并观察角落焦黑石碑",
                        "reward": "领悟剑意，解锁筑基瓶颈",
                    }
                ],
            }
        )
    )

    for actor_id in ("char_lin", "char_zhao"):
        async for _ in services.stage.next_turn(
            scene.scene_id,
            forced_actor_id=actor_id,
        ):
            pass

    stored = temp_state.load_scene(scene.scene_id)
    assert [event.triggered_opportunity_id for event in stored.events] == [
        "opp_1",
        None,
    ]
    # 首轮广播触发后，第二轮重复触发虽被降级为 null，裁判仍可复述
    # 已公开的机缘名、触发条件与奖励，不应被隔离安检整轮拦截。
    second = stored.events[1].referee_result
    assert "残缺剑意石碑" in second
    assert "放弃争夺丹药并观察角落焦黑石碑" in second
    assert "领悟剑意，解锁筑基瓶颈" in second


async def test_sse_turn_done_payload_matches_frontend_contract(
    temp_state: StateManager,
) -> None:
    gateway = FakeGateway(_handlers())
    services = _services(temp_state, gateway)
    app = create_app()
    app.state.services = services

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        create = await client.post("/api/scenes", json=SCENE_BODY)
        assert create.status_code == 201
        scene_id = create.json()["scene_id"]

        response = await client.post(
            f"/api/scenes/{scene_id}/next_turn",
            json={"forced_actor_id": "char_lin"},
            headers={"accept": "text/event-stream"},
        )
        assert response.status_code == 200
        assert response.headers["content-type"].startswith(
            "text/event-stream"
        )

    frames = [
        block
        for block in response.text.strip().split("\n\n")
        if block.strip()
    ]
    names = [
        line.removeprefix("event:").strip()
        for block in frames
        for line in block.splitlines()
        if line.startswith("event:")
    ]
    assert names == ["actor_picked", "char_acted", "turn_done"]

    done_data = json.loads(
        [line for line in frames[-1].splitlines() if line.startswith("data:")][
            0
        ].removeprefix("data:")
    )
    # V1.5 追加 usage，V1.6 追加 triggered_clocks，V1.7 M20 追加规则护栏字段；只增不删。
    assert set(done_data) == {
        "event",
        "scene",
        "characters",
        "triggered_clocks",
        "rule_warnings",
        "rule_proposals",
        "usage",
    }
    assert done_data["usage"] is not None
    assert done_data["usage"]["calls"] >= 1
    assert done_data["event"]["state_diff"] == {
        "scene_local_state": {},
        "ticking_clocks": {},
        "character_updates": {},
        "new_public_rumors": [],
        "item_transfers": [],
        "location_moves": [],
        "realm_changes": [],
        "deaths": [],
    }
    assert done_data["scene"]["scene_id"] == scene_id
    assert len(done_data["characters"]) == 3


async def test_full_loop_timeskip_stage_settle_writer(
    temp_state: StateManager,
) -> None:
    gateway = FakeGateway(_handlers())
    services = _services(temp_state, gateway)

    daily = await services.daily.timeskip(1)
    assert daily.timeline_entry.end_day == 2

    scene_id = _create_scene(services)
    for actor_id in ("char_lin", "char_zhao"):
        async for _ in services.stage.next_turn(
            scene_id,
            forced_actor_id=actor_id,
        ):
            pass

    await services.stage.inject(scene_id, "石室北侧通道轰然坍塌。")
    settlement = await services.settle.settle(scene_id)
    assert settlement.scene.status == "SETTLED"
    assert settlement.aftermath.new_rumors

    chapter = await services.writer.render(
        WriterRenderRequest(
            scene_ids=[scene_id],
            pov_char_id="omniscient",
            word_count=600,
        )
    )
    chapter_path = temp_state.data_dir / "chapters" / f"{chapter.chapter_id}.md"
    assert chapter_path.is_file()
    assert chapter.markdown.startswith("# 第一章")

    assert not list(temp_state.data_dir.rglob("*.tmp"))
    for path in temp_state.data_dir.rglob("*.json"):
        json.loads(path.read_text(encoding="utf-8"))
