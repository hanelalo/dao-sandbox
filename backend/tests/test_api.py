"""REST / SSE 路由：全量接口、响应模型与错误映射。"""

from __future__ import annotations

import asyncio
from typing import Any

import httpx

from app.core.state_manager import StateManager
from app.main import create_app
from app.schemas.agent_io import (
    AftermathSummaryOutput,
    CharacterActionOutput,
    DailyBriefOutput,
    EvolutionProposal,
    PublicRumorsOutput,
    RefereeOutput,
    RefereeStateDiff,
    ReflectionOutput,
    WriterOutput,
)
from app.schemas.scene import Scene, SceneEvent
from app.services.runtime import Services, build_services
from tests.fakes import FakeGateway


def _rumor(
    content: str,
    *,
    rumor_id: str = "rumor_test",
    created_day: int = 1,
    expires_day: int = 30,
) -> dict[str, Any]:
    return {
        "id": rumor_id,
        "content": content,
        "created_day": created_day,
        "expires_day": expires_day,
    }


SCENE_BODY: dict[str, Any] = {
    "scene_id": "scene_api",
    "mode": "DUNGEON",
    "location": "秘境石室",
    "participants": ["char_lin", "char_zhao", "char_su"],
    "initial_conflict": "石室中央的玉瓶同时被三人盯上。",
    "override_rules": "秘境内空间紊乱，所有传音符彻底失效；灵力消耗速度加倍。",
    "hidden_truth": (
        "落日秘境是上古剑修设下的养蛊场，"
        "玉瓶中的筑基丹涂有无色慢性散功毒。"
    ),
    "secret_keywords": ["养蛊场", "散功毒"],
    "local_state": {
        "环境": "毒瘴正从门缝渗入石室。",
        "场上物件": ["石台中央的玉瓶", "西北角落的焦黑残碑"],
    },
    "ticking_clocks": [
        {
            "id": "clk_realm_collapse",
            "name": "秘境毒瘴合拢、彻底崩塌",
            "remaining_hours": 72,
        }
    ],
    "hidden_opportunities": [
        {
            "id": "opp_1",
            "name": "残缺剑意石碑",
            "trigger_condition": "放弃争夺丹药并观察角落焦黑石碑",
            "reward": "领悟剑意，解锁筑基瓶颈",
        }
    ],
}


def _services(
    state: StateManager,
    handlers: dict[type, Any] | None = None,
) -> tuple[Services, FakeGateway]:
    gateway = FakeGateway(handlers or {})  # type: ignore[arg-type]
    return build_services(state=state, gateway=gateway), gateway


def _client(services: Services) -> httpx.AsyncClient:
    app = create_app()
    app.state.services = services
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    )


def _handlers() -> dict[type, Any]:
    return {
        CharacterActionOutput: CharacterActionOutput(
            thought="先示弱，摸清底牌。",
            action_intent="后退半步，手按剑柄",
            speech="赵师兄先请。",
        ),
        RefereeOutput: RefereeOutput(
            referee_result="林渊后退半步，赵无极冷笑。",
            state_diff=RefereeStateDiff(),
            triggered_opportunity_id=None,
        ),
        ReflectionOutput: ReflectionOutput(
            memory_summary="我暂时活了下来。",
            updated_worldview="不能相信任何人。",
            updated_goal="先找出口。",
            relationship_updates={},
            bottleneck_unlocked=False,
        ),
        EvolutionProposal: EvolutionProposal(
            identity="蜕变后身份",
            temperament="更冷",
            abilities=["杀伐果断"],
            traits=["阴影"],
            reason="生死对峙。",
        ),
        AftermathSummaryOutput: AftermathSummaryOutput(
            summary="石室对峙暂告段落。",
            character_notes=[],
        ),
        PublicRumorsOutput: PublicRumorsOutput(
            new_rumors=[{"content": "石室传出剑鸣。", "ttl_days": 14}]
        ),
        DailyBriefOutput: DailyBriefOutput(brief="这些天我一直在修炼。"),
        WriterOutput: WriterOutput(
            title="第一章",
            markdown="石室里没有风。",
        ),
    }


async def test_world_overview_and_patches(temp_state: StateManager) -> None:
    services, _ = _services(temp_state)
    async with _client(services) as client:
        response = await client.get("/api/world")
        assert response.status_code == 200
        overview = response.json()
        assert overview["world"]["meta"]["title"] == "落日残碑"
        assert len(overview["characters"]) == 3
        assert overview["scenes"] == []
        assert overview["timeline"]["entries"] == []

        response = await client.patch(
            "/api/characters/char_lin",
            json={
                "evolving_profile": {
                    "identity": "落日谷独行剑修",
                    "temperament": "更冷",
                }
            },
        )
        assert response.status_code == 200
        patched_lin = temp_state.load_character("char_lin")
        assert patched_lin.evolving_profile.identity == "落日谷独行剑修"
        # B-1：未提交的嵌套字段必须保留，不能被默认值清空。
        assert "基础敛息术（能隐藏部分修为波动）" in (
            patched_lin.evolving_profile.abilities
        )
        assert patched_lin.evolving_profile.traits == []

        response = await client.patch(
            "/api/characters/char_lin",
            json={
                "status": {
                    "hp": "健康",
                    "alive": True,
                    "debuffs": ["左臂旧伤"],
                }
            },
        )
        assert response.status_code == 200
        response = await client.patch(
            "/api/characters/char_lin",
            json={"status": {"hp": "轻伤", "alive": True}},
        )
        assert response.status_code == 200
        patched_lin = temp_state.load_character("char_lin")
        assert patched_lin.status.hp == "轻伤"
        assert patched_lin.status.debuffs == ["左臂旧伤"]

        response = await client.patch(
            "/api/characters/char_su",
            json={"inventory": ["新毒囊", "半块干粮"]},
        )
        assert response.status_code == 200
        assert temp_state.load_character("char_su").inventory == [
            "新毒囊",
            "半块干粮",
        ]

        response = await client.patch(
            "/api/characters/char_lin",
            json={
                "immutable_core": {
                    "name": "林渊·改",
                    "origin": "边陲凡人村落出身",
                    "core_obsession": "活下去",
                }
            },
        )
        assert response.status_code == 200
        assert temp_state.load_character("char_lin").immutable_core.name == (
            "林渊·改"
        )

        response = await client.patch(
            "/api/characters/char_lin",
            json={"private_memory": ["我重新整理了自己的记忆。"]},
        )
        assert response.status_code == 200
        assert temp_state.load_character("char_lin").private_memory == [
            "我重新整理了自己的记忆。"
        ]

        response = await client.patch(
            "/api/characters/char_ghost",
            json={"location": "落日谷外围"},
        )
        assert response.status_code == 404

        factions_before = temp_state.load_world().macro_state.factions
        world_rules_before = temp_state.load_world().world_rules
        response = await client.patch(
            "/api/world",
            json={
                "macro_state": {
                    "public_rumors": [
                        _rumor("确认后的余波传闻。", rumor_id="rumor_confirm")
                    ],
                }
            },
        )
        assert response.status_code == 200
        patched_world = temp_state.load_world()
        assert [
            rumor.content for rumor in patched_world.macro_state.public_rumors
        ] == ["确认后的余波传闻。"]
        # B-1：只改传闻不能清空势力格局或世界规则。
        assert patched_world.macro_state.factions == factions_before
        assert patched_world.world_rules == world_rules_before

        response = await client.patch(
            "/api/world",
            json={"clock": {"current_day": 5, "time_desc": "第5天 戌时"}},
        )
        assert response.status_code == 200
        patched_world = temp_state.load_world()
        assert patched_world.clock.current_day == 5
        # B-1：只改时钟不能清空世界规则或天下公告板。
        assert patched_world.world_rules == world_rules_before
        assert [
            rumor.content for rumor in patched_world.macro_state.public_rumors
        ] == ["确认后的余波传闻。"]


async def test_create_scene_and_sse_next_turn(temp_state: StateManager) -> None:
    services, gateway = _services(temp_state, _handlers())
    async with _client(services) as client:
        response = await client.post("/api/scenes", json=SCENE_BODY)
        assert response.status_code == 201
        scene_id = response.json()["scene_id"]

        response = await client.post(
            f"/api/scenes/{scene_id}/next_turn",
            json={"forced_actor_id": "char_lin"},
            headers={"accept": "text/event-stream"},
        )
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        text = response.text
        assert text.index("event: actor_picked") < text.index("event: char_acted")
        assert text.index("event: char_acted") < text.index("event: turn_done")
        assert "林渊后退半步" in text

    scene = temp_state.load_scene(scene_id)
    assert len(scene.events) == 1
    assert scene.events[0].actor_id == "char_lin"
    assert len(gateway.calls) == 2


async def test_next_turn_json_and_error_mapping(temp_state: StateManager) -> None:
    services, _ = _services(temp_state, _handlers())
    async with _client(services) as client:
        response = await client.post("/api/scenes", json=SCENE_BODY)
        scene_id = response.json()["scene_id"]

        response = await client.post(
            f"/api/scenes/{scene_id}/next_turn",
            json={"forced_actor_id": "char_lin"},
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["event"]["actor_id"] == "char_lin"
        assert payload["scene"]["status"] == "ACTIVE"
        assert len(payload["characters"]) == 3

        response = await client.post(
            "/api/scenes/scene_missing/next_turn",
            json={},
        )
        assert response.status_code == 404

        su = temp_state.load_character("char_su")
        su.status.alive = False
        temp_state.save_character(su)
        response = await client.post(
            f"/api/scenes/{scene_id}/next_turn",
            json={"forced_actor_id": "char_su"},
        )
        assert response.status_code == 422

        settled = temp_state.load_scene(scene_id)
        settled.status = "SETTLED"
        temp_state.save_scene(settled)
        response = await client.post(
            f"/api/scenes/{scene_id}/next_turn",
            json={"forced_actor_id": "char_lin"},
        )
        assert response.status_code == 409


async def test_sse_returns_error_event_for_invalid_actor(
    temp_state: StateManager,
) -> None:
    services, _ = _services(temp_state, _handlers())
    async with _client(services) as client:
        response = await client.post("/api/scenes", json=SCENE_BODY)
        scene_id = response.json()["scene_id"]
        su = temp_state.load_character("char_su")
        su.status.alive = False
        temp_state.save_character(su)

        response = await client.post(
            f"/api/scenes/{scene_id}/next_turn",
            json={"forced_actor_id": "char_su"},
            headers={"accept": "text/event-stream"},
        )
        assert response.status_code == 200
        assert "event: error" in response.text
        assert '"status_code": 422' in response.text


async def test_inject_settle_and_timeskip_flow(
    temp_state: StateManager,
) -> None:
    services, _ = _services(temp_state, _handlers())
    async with _client(services) as client:
        response = await client.post("/api/scenes", json=SCENE_BODY)
        scene_id = response.json()["scene_id"]

        response = await client.post(
            f"/api/scenes/{scene_id}/inject",
            json={"event_text": "石室顶部突然落下巨石。"},
        )
        assert response.status_code == 200
        assert response.json()["type"] == "DIVINE_INJECT"

        response = await client.post(
            f"/api/scenes/{scene_id}/settle",
            json={"trigger_evolution_ids": []},
        )
        assert response.status_code == 200
        settlement = response.json()
        assert settlement["scene"]["status"] == "SETTLED"
        assert settlement["scene"]["override_rules"] is None
        assert settlement["aftermath"]["new_rumors"] == [
            {"content": "石室传出剑鸣。", "ttl_days": 14}
        ]
        assert settlement["evolution_proposals"] == {}
        assert settlement["progression_proposals"] == {}

        # 余波尚未审批：世界传闻池不应被 settle 自动写入。
        response = await client.get("/api/world")
        world_before_confirm = response.json()["world"]
        assert "石室传出剑鸣。" not in {
            rumor["content"]
            for rumor in world_before_confirm["macro_state"]["public_rumors"]
        }

        # 用户确认后通过 PATCH /api/world 写入确认后的传闻列表。
        response = await client.patch(
            "/api/world",
            json={
                "macro_state": {
                    "public_rumors": [
                        *world_before_confirm["macro_state"]["public_rumors"],
                        _rumor("石室传出剑鸣。", rumor_id="rumor_settle"),
                    ]
                }
            },
        )
        assert response.status_code == 200
        assert "石室传出剑鸣。" in {
            rumor.content
            for rumor in temp_state.load_world().macro_state.public_rumors
        }

        response = await client.post(
            "/api/world/timeskip",
            json={"days": 30},
        )
        assert response.status_code == 200
        timeskip = response.json()
        assert timeskip["world"]["clock"]["current_day"] == 31
        assert len(timeskip["timeline_entry"]["briefs"]) == 3


class PausableGateway(FakeGateway):
    """在角色 LLM 调用处暂停，用于复现长调用期间的并发 PATCH。"""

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


async def test_patch_during_turn_is_not_overwritten(
    temp_state: StateManager,
) -> None:
    gateway = PausableGateway(_handlers())
    services = build_services(state=temp_state, gateway=gateway)
    async with _client(services) as client:
        response = await client.post("/api/scenes", json=SCENE_BODY)
        scene_id = response.json()["scene_id"]

        turn_task = asyncio.create_task(
            client.post(
                f"/api/scenes/{scene_id}/next_turn",
                json={"forced_actor_id": "char_lin"},
            )
        )
        await asyncio.wait_for(gateway.action_started.wait(), timeout=1)

        patch_task = asyncio.create_task(
            client.patch(
                "/api/characters/char_lin",
                json={"location": "秘境入口"},
            )
        )
        await asyncio.sleep(0.05)
        assert not patch_task.done()

        gateway.release_action.set()
        turn_response, patch_response = await asyncio.gather(
            turn_task,
            patch_task,
        )
        assert turn_response.status_code == 200
        assert patch_response.status_code == 200

    # 全局写锁保证 PATCH 在 turn 落盘之后才读取并写入最新状态。
    assert temp_state.load_character("char_lin").location == "秘境入口"
    assert len(temp_state.load_scene(scene_id).events) == 1


async def test_writer_render_via_api(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    scene.status = "SETTLED"
    temp_state.save_scene(scene)
    services, _ = _services(temp_state, _handlers())
    async with _client(services) as client:
        response = await client.post(
            "/api/writer/render",
            json={
                "scene_ids": [scene.scene_id],
                "pov_char_id": "char_lin",
                "word_count": 1200,
            },
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["title"] == "第一章"
        assert payload["markdown"].startswith("# 第一章")
        assert temp_state.chapter_path(payload["chapter_id"]).is_file()


class FailingGateway(FakeGateway):
    async def complete_structured(
        self,
        messages: Any,
        response_model: Any,
        *,
        tier: str = "strong",
        **kwargs: Any,
    ) -> Any:
        del messages, tier, kwargs
        if response_model is CharacterActionOutput:
            raise RuntimeError("SECRET-INTERNAL-PATH /tmp/daosandbox")
        raise AssertionError(f"unexpected model: {response_model.__name__}")


async def test_sse_error_message_is_sanitized(temp_state: StateManager) -> None:
    services = build_services(state=temp_state, gateway=FailingGateway({}))
    async with _client(services) as client:
        response = await client.post("/api/scenes", json=SCENE_BODY)
        scene_id = response.json()["scene_id"]

        response = await client.post(
            f"/api/scenes/{scene_id}/next_turn",
            json={"forced_actor_id": "char_lin"},
            headers={"accept": "text/event-stream"},
        )
        assert response.status_code == 200
        assert "event: error" in response.text
        assert "本轮推演失败，请重试" in response.text
        assert "SECRET-INTERNAL-PATH" not in response.text


async def test_inject_secret_requires_explicit_reveal(
    temp_state: StateManager,
) -> None:
    services, _ = _services(temp_state, _handlers())
    async with _client(services) as client:
        response = await client.post("/api/scenes", json=SCENE_BODY)
        scene_id = response.json()["scene_id"]

        response = await client.post(
            f"/api/scenes/{scene_id}/inject",
            json={"event_text": "这里其实是养蛊场。"},
        )
        assert response.status_code == 422

        response = await client.post(
            f"/api/scenes/{scene_id}/inject",
            json={
                "event_text": "这里其实是养蛊场。",
                "reveal_phrases": ["养蛊场"],
            },
        )
        assert response.status_code == 200
        assert response.json()["revealed_phrases"] == ["养蛊场"]


async def test_create_scene_rejects_secret_in_visible_setup(
    temp_state: StateManager,
) -> None:
    services, _ = _services(temp_state)
    async with _client(services) as client:
        response = await client.post(
            "/api/scenes",
            json={
                **SCENE_BODY,
                "scene_id": "scene_leak_truth",
                "initial_conflict": "石室中央的【筑基丹】表面涂有无色慢性散功毒",
            },
        )
        assert response.status_code == 422
        assert not temp_state.scene_path("scene_leak_truth").exists()

        response = await client.post(
            "/api/scenes",
            json={
                **SCENE_BODY,
                "scene_id": "scene_leak_opp",
                "location": "残缺剑意石碑",
            },
        )
        assert response.status_code == 422
        assert not temp_state.scene_path("scene_leak_opp").exists()


async def test_create_scene_rejects_second_active_scene(
    temp_state: StateManager,
) -> None:
    services, _ = _services(temp_state)
    async with _client(services) as client:
        first = await client.post(
            "/api/scenes",
            json={**SCENE_BODY, "scene_id": "scene_first"},
        )
        assert first.status_code == 201

        second = await client.post(
            "/api/scenes",
            json={**SCENE_BODY, "scene_id": "scene_second"},
        )
        assert second.status_code == 409
        assert not temp_state.scene_path("scene_second").exists()

        first_scene = temp_state.load_scene("scene_first")
        first_scene.status = "SETTLED"
        temp_state.save_scene(first_scene)

        third = await client.post(
            "/api/scenes",
            json={**SCENE_BODY, "scene_id": "scene_third"},
        )
        assert third.status_code == 201


async def test_dungeon_scene_requires_two_participants(
    temp_state: StateManager,
) -> None:
    services, _ = _services(temp_state)
    async with _client(services) as client:
        response = await client.post(
            "/api/scenes",
            json={
                **SCENE_BODY,
                "scene_id": "scene_solo_dungeon",
                "participants": ["char_lin"],
            },
        )
        assert response.status_code == 422

        normal_body = {
            **SCENE_BODY,
            "scene_id": "scene_solo_normal",
            "mode": "NORMAL",
            "participants": ["char_lin"],
        }
        normal_body.pop("hidden_opportunities", None)
        response = await client.post("/api/scenes", json=normal_body)
        assert response.status_code == 201


async def test_patch_world_rejects_secret_in_world_tone(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    temp_state.save_scene(scene)
    services, _ = _services(temp_state)
    before = temp_state.load_world()
    async with _client(services) as client:
        response = await client.patch(
            "/api/world",
            json={
                "meta": {
                    "title": before.meta.title,
                    "tone": "养蛊场崩塌",
                    "theme": before.meta.theme,
                }
            },
        )
        assert response.status_code == 422

    assert temp_state.load_world().meta.tone == before.meta.tone


async def test_patch_world_rejects_private_thought_in_public_rumor(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    temp_state.save_scene(scene)
    services, _ = _services(temp_state)
    thought = "赵无极的秘密心里话：先稳住二人，再逐个除掉。"
    async with _client(services) as client:
        response = await client.patch(
            "/api/world",
            json={
                "macro_state": {
                    "public_rumors": [
                        _rumor(thought, rumor_id="rumor_thought")
                    ]
                }
            },
        )
        assert response.status_code == 422

    assert thought not in {
        rumor.content
        for rumor in temp_state.load_world().macro_state.public_rumors
    }


async def test_patch_character_rejects_secret_in_private_memory(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    temp_state.save_scene(scene)
    services, _ = _services(temp_state)
    memory = "我确认这里其实是养蛊场。"
    async with _client(services) as client:
        response = await client.patch(
            "/api/characters/char_lin",
            json={"private_memory": [memory]},
        )
        assert response.status_code == 422
        assert memory not in temp_state.load_character(
            "char_lin"
        ).private_memory

        # 同一 PATCH 里显式声明 revealed_phrases 后，该记忆才被授权落盘。
        response = await client.patch(
            "/api/characters/char_lin",
            json={
                "private_memory": [memory],
                "revealed_phrases": ["养蛊场"],
            },
        )
        assert response.status_code == 200
        assert memory in temp_state.load_character("char_lin").private_memory


async def test_patch_world_rejects_duplicate_public_rumors(
    temp_state: StateManager,
) -> None:
    services, _ = _services(temp_state)
    before = temp_state.load_world()
    async with _client(services) as client:
        response = await client.patch(
            "/api/world",
            json={
                "macro_state": {
                    "public_rumors": [
                        _rumor("传闻甲", rumor_id="rumor_dup"),
                        _rumor("传闻甲", rumor_id="rumor_dup_2"),
                    ],
                }
            },
        )
        assert response.status_code == 422

    assert temp_state.load_world().macro_state.public_rumors == (
        before.macro_state.public_rumors
    )


async def test_patch_world_rejects_secret_public_rumor(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    temp_state.save_scene(scene)
    services, _ = _services(temp_state)
    async with _client(services) as client:
        response = await client.patch(
            "/api/world",
            json={
                "macro_state": {
                    "public_rumors": [
                        _rumor("石室其实是养蛊场。", rumor_id="rumor_secret")
                    ]
                }
            },
        )
        assert response.status_code == 422
        assert "石室其实是养蛊场。" not in {
            rumor.content
            for rumor in temp_state.load_world().macro_state.public_rumors
        }

        # 未触发的机缘名不能靠公开传闻自我授权。
        response = await client.patch(
            "/api/world",
            json={
                "macro_state": {
                    "public_rumors": [
                        _rumor(
                            "有人看见残缺剑意石碑。",
                            rumor_id="rumor_opp",
                        )
                    ]
                }
            },
        )
        assert response.status_code == 422
        assert "有人看见残缺剑意石碑。" not in {
            rumor.content
            for rumor in temp_state.load_world().macro_state.public_rumors
        }


async def test_patch_world_allows_broadcast_triggered_opportunity_name(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    triggered = scene.model_copy(deep=True)
    triggered.events.append(
        SceneEvent(
            turn=5,
            type="CHARACTER_TURN",
            actor_id="char_lin",
            actor_name="林渊",
            private_thought="这块残碑果然有古怪。",
            action_intent="伸手拂去碑面积灰",
            speech="",
            referee_result="林渊看见了残缺剑意石碑。",
            visible_to=None,
            triggered_opportunity_id="opp_1",
        )
    )
    temp_state.save_scene(triggered)
    services, _ = _services(temp_state)
    async with _client(services) as client:
        response = await client.patch(
            "/api/world",
            json={
                "macro_state": {
                    "public_rumors": [
                        _rumor(
                            "有人看见残缺剑意石碑。",
                            rumor_id="rumor_opp",
                        )
                    ]
                }
            },
        )
        assert response.status_code == 200
        assert "有人看见残缺剑意石碑。" in {
            rumor.content
            for rumor in temp_state.load_world().macro_state.public_rumors
        }


async def test_put_world_replaces_world_and_removes_nested_keys(
    temp_state: StateManager,
) -> None:
    services, _ = _services(temp_state)
    payload = temp_state.load_world().model_dump(mode="json")
    payload["meta"]["title"] = "新·落日残碑"
    payload["clock"]["current_day"] = 9
    payload["clock"]["time_desc"] = "第9天 午时"
    payload["world_rules"] = "新的世界硬规则。"
    payload["macro_state"]["factions"] = {"新势力": "新势力描述"}
    payload["macro_state"]["public_rumors"] = [
        _rumor("传闻甲", rumor_id="rumor_a"),
        _rumor("传闻乙", rumor_id="rumor_b"),
    ]

    async with _client(services) as client:
        response = await client.put("/api/world", json=payload)
        assert response.status_code == 200
        body = response.json()
        assert body["meta"]["title"] == "新·落日残碑"
        assert body["world_rules"] == "新的世界硬规则。"
        assert body["macro_state"]["factions"] == {"新势力": "新势力描述"}
        assert [
            rumor["content"]
            for rumor in body["macro_state"]["public_rumors"]
        ] == ["传闻甲", "传闻乙"]

    saved = temp_state.load_world()
    assert saved.meta.title == "新·落日残碑"
    assert saved.clock.current_day == 9
    assert saved.world_rules == "新的世界硬规则。"
    assert saved.macro_state.factions == {"新势力": "新势力描述"}
    assert [rumor.content for rumor in saved.macro_state.public_rumors] == [
        "传闻甲",
        "传闻乙",
    ]


async def test_put_world_rejects_secret_rumor_without_writing(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    temp_state.save_scene(scene)
    services, _ = _services(temp_state)
    before = temp_state.load_world()
    payload = before.model_dump(mode="json")
    payload["meta"]["title"] = "不应落盘的标题"
    payload["macro_state"]["public_rumors"] = [
        _rumor("石室其实是养蛊场。", rumor_id="rumor_leak")
    ]

    async with _client(services) as client:
        response = await client.put("/api/world", json=payload)
        assert response.status_code == 422

    saved = temp_state.load_world()
    assert saved.meta.title == before.meta.title
    assert saved.macro_state.public_rumors == before.macro_state.public_rumors
