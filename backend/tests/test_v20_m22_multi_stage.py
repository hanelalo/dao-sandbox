"""V2.0 Milestone 22（多舞台并行、挂起/恢复、细粒度锁与跨场景校验）端到端测试。"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest

from app.config import Settings
from app.core.state_manager import StateError, StateManager, StateWrites
from app.core.world_repository import _CACHE_VERSION, WorldRepository
from app.main import create_app
from app.schemas.agenda import Agenda
from app.schemas.agent_io import (
    AftermathSummaryOutput,
    CharacterActionOutput,
    ItemTransferDiff,
    PickActorOutput,
    PublicRumorsOutput,
    RefereeOutput,
    RefereeStateDiff,
    ReflectionOutput,
)
from app.schemas.character import (
    Bottleneck,
    Character,
    CharacterStatus,
    CognitiveCard,
    EvolvingProfile,
    ImmutableCore,
    Progression,
)
from app.schemas.entities import (
    Item,
    Location,
    PowerSystem,
    Realm,
    RealmStage,
)
from app.schemas.knowledge import Persona
from app.schemas.scene import Scene
from app.schemas.sim import (
    CharacterSimBatchOutput,
    CharacterSimItemOutput,
    FactionSimBatchOutput,
)
from app.services.runtime import Services, build_services
from app.services.scene_locks import SceneLocks
from tests.fakes import FakeGateway


def _make_char(
    char_id: str,
    name: str,
    *,
    location_id: str | None = None,
    location_name: str = "黑岩城",
    tier_level: str = "major",
    hp: str = "健康",
    exp_progress: int = 10,
    agenda: Agenda | None = None,
) -> Character:
    return Character(
        id=char_id,
        tier_level=tier_level,  # type: ignore[arg-type]
        location=location_name,
        location_id=location_id,
        status=CharacterStatus(hp=hp, alive=True, debuffs=[]),
        inventory=[],
        immutable_core=ImmutableCore(
            name=name,
            origin=f"{location_name}出身",
            core_obsession="大道争锋",
        ),
        evolving_profile=EvolvingProfile(
            identity="历练修士",
            temperament="冷静果决",
            abilities=["御气术"],
            traits=[],
        ),
        progression=Progression(
            tier="炼气·一层",
            realm_id="realm_qi",
            stage_index=0,
            exp_progress=exp_progress,
            bottleneck=Bottleneck(locked=False, requirement="心境突破"),
        ),
        cognitive_card=CognitiveCard(
            subjective_worldview="实力为尊。",
            current_goal="探寻机缘。",
        ),
        personas=[
            Persona(
                id=f"psn_{char_id}",
                display_name=name,
                is_true_identity=True,
            )
        ],
        agenda=agenda,
    )


def _seed_power_and_locations(state: StateManager) -> None:
    ps = PowerSystem(
        name="修仙境界",
        realms=[
            Realm(
                id="realm_qi",
                name="炼气",
                order=0,
                stages=[RealmStage(name="一层"), RealmStage(name="二层")],
            ),
            Realm(
                id="realm_zhuji",
                name="筑基",
                order=1,
                stages=[RealmStage(name="初期")],
            ),
        ],
        cross_realm_rule="差一阶极难匹敌，异宝可勉强周旋。",
    )
    loc_a = Location(
        id="loc_city_a",
        name="青阳城",
        kind="city",
        description="边陲重镇。",
        adjacent={"loc_valley_b": 3},
    )
    loc_b = Location(
        id="loc_valley_b",
        name="断魂谷",
        kind="site",
        description="幽深峡谷。",
        adjacent={"loc_city_a": 3},
    )
    state.commit(StateWrites(power_system=ps, locations=[loc_a, loc_b]))


def _services_and_client(
    state: StateManager,
    gateway: Any,
    *,
    settings: Settings | None = None,
) -> tuple[Services, httpx.AsyncClient]:
    services = build_services(
        settings=settings,
        state=state,
        gateway=gateway,
    )
    app = create_app()
    app.state.services = services
    transport = httpx.ASGITransport(app=app)
    client = httpx.AsyncClient(transport=transport, base_url="http://test")
    return services, client


def _default_stage_handlers(
    *,
    actor_fn: Any = None,
    action_fn: Any = None,
    referee_fn: Any = None,
) -> dict[type[Any], Any]:
    return {
        PickActorOutput: actor_fn
        or (
            lambda msgs: PickActorOutput(
                actor_id="char_lin"
                if "char_lin" in "\n".join(m["content"] for m in msgs)
                else "char_zhao",
            )
        ),
        CharacterActionOutput: action_fn
        or CharacterActionOutput(
            thought="静观其变，探明对方虚实。",
            action_intent="拱手试探",
            speech="阁下此来所为何事？",
        ),
        RefereeOutput: referee_fn
        or RefereeOutput(
            referee_result="双方各自戒备，局势暗流涌动。",
            state_diff=RefereeStateDiff(),
        ),
        ReflectionOutput: ReflectionOutput(
            memory_summary="经历了一场多方交锋。",
            memory_note="经历了一场多方交锋。",
            importance=3,
            updated_worldview="江湖路险，步步为营。",
            updated_goal="提升修为，静观局势。",
            relationship_updates={},
            bottleneck_unlocked=False,
        ),
        AftermathSummaryOutput: AftermathSummaryOutput(
            summary="风波暂息，各方各自退去。",
            character_notes=[],
        ),
        PublicRumorsOutput: PublicRumorsOutput(
            obsolete_rumor_ids=[],
            new_rumors=[],
        ),
    }


def _scene_payload(
    scene_id: str,
    participants: list[str],
    *,
    location: str = "荒古石窟",
    hidden_truth: str | None = None,
    secret_keywords: list[str] | None = None,
    ticking_clocks: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "scene_id": scene_id,
        "mode": "DUNGEON",
        "location": location,
        "participants": participants,
        "initial_conflict": f"{location}内众人对峙。",
        "hidden_truth": hidden_truth,
        "secret_keywords": secret_keywords or [],
        "ticking_clocks": ticking_clocks or [],
    }


# ---------------------------------------------------------------------------
# 1. 多舞台并行开台 & 同角色互斥约束
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_multi_stage_disjoint_participants_allowed_and_overlap_rejected(
    temp_state: StateManager,
) -> None:
    char_han = _make_char("char_han", "韩墨")
    char_qin = _make_char("char_qin", "秦霜")
    temp_state.commit(StateWrites(characters=[char_han, char_qin]))

    gateway = FakeGateway(_default_stage_handlers())
    services, client = _services_and_client(temp_state, gateway)

    async with client:
        res_a = await client.post(
            "/api/scenes",
            json=_scene_payload(
                "scene_alpha",
                ["char_lin", "char_su"],
                location="青阳废墟",
            ),
        )
        assert res_a.status_code == 201
        scene_a = res_a.json()
        assert scene_a["status"] == "ACTIVE"
        assert scene_a["start_day"] == 1
        assert scene_a["end_day"] is None

        # 互不重叠的另一组角色可以并行开启第二座舞台
        res_b = await client.post(
            "/api/scenes",
            json=_scene_payload(
                "scene_beta",
                ["char_zhao", "char_han"],
                location="断魂谷口",
            ),
        )
        assert res_b.status_code == 201
        scene_b = res_b.json()
        assert scene_b["status"] == "ACTIVE"
        assert scene_b["start_day"] == 1

        # 与 scene_alpha 角色重叠开第三场 -> 409 且不落盘
        res_overlap = await client.post(
            "/api/scenes",
            json=_scene_payload(
                "scene_overlap",
                ["char_lin", "char_qin"],
                location="落霞岭",
            ),
        )
        assert res_overlap.status_code == 409
        assert not temp_state.scene_path("scene_overlap").exists()

        # 场内改局试图拉入已在 scene_alpha 的角色 -> 409
        patch_overlap = await client.patch(
            "/api/scenes/scene_beta",
            json={"add_participants": ["char_lin"]},
        )
        assert patch_overlap.status_code == 409

        # 挂起 scene_alpha 后，其参与者仍受占用保护，也不能被删除
        sus_res = await client.post("/api/scenes/scene_alpha/suspend")
        assert sus_res.status_code == 200
        assert sus_res.json()["status"] == "SUSPENDED"

        res_sus_overlap = await client.post(
            "/api/scenes",
            json=_scene_payload(
                "scene_sus_overlap",
                ["char_su", "char_qin"],
                location="外坊",
            ),
        )
        assert res_sus_overlap.status_code == 409

        del_res = await client.delete("/api/characters/char_lin")
        assert del_res.status_code == 409

        # 结算 scene_alpha 后释放角色，可再次开台
        settle_res = await client.post(
            "/api/scenes/scene_alpha/settle",
            json={"trigger_evolution_ids": []},
        )
        assert settle_res.status_code == 200
        settled_a = settle_res.json()["scene"]
        assert settled_a["status"] == "SETTLED"
        assert settled_a["end_day"] >= settled_a["start_day"]

        res_c = await client.post(
            "/api/scenes",
            json=_scene_payload(
                "scene_gamma",
                ["char_lin", "char_qin"],
                location="落霞岭",
            ),
        )
        assert res_c.status_code == 201
        assert len(services.repo.active_scenes()) == 2


# ---------------------------------------------------------------------------
# 2. 挂起 / 恢复生命周期、快进前置条件与冻结语义
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_suspend_resume_lifecycle_and_timeskip_preconditions(
    temp_state: StateManager,
) -> None:
    _seed_power_and_locations(temp_state)
    lin = temp_state.load_character("char_lin").model_copy(
        update={
            "location_id": "loc_city_a",
            "location": "青阳城",
            "status": CharacterStatus(hp="轻伤", alive=True, debuffs=[]),
            "progression": Progression(
                tier="炼气·一层",
                realm_id="realm_qi",
                stage_index=0,
                exp_progress=10,
                bottleneck=Bottleneck(locked=False, requirement="心境突破"),
            ),
            "agenda": Agenda(
                long_term_goal="前往断魂谷",
                location_intent_id="loc_valley_b",
                travel_days_progress=0,
            ),
        }
    )
    char_han = _make_char("char_han", "韩墨", location_id="loc_city_a")
    char_free = _make_char(
        "char_free",
        "苏闲",
        location_id="loc_city_a",
        hp="轻伤",
        exp_progress=5,
        agenda=Agenda(
            long_term_goal="赶赴断魂谷",
            location_intent_id="loc_valley_b",
            travel_days_progress=0,
        ),
    )
    temp_state.commit(StateWrites(characters=[lin, char_han, char_free]))

    handlers = {
        **_default_stage_handlers(
            actor_fn=lambda msgs: PickActorOutput(actor_id="char_lin")
        ),
        FactionSimBatchOutput: FactionSimBatchOutput(results=[]),
        CharacterSimBatchOutput: CharacterSimBatchOutput(
            results=[
                CharacterSimItemOutput(
                    character_id="char_free",
                    brief="苏闲沿山路抵达断魂谷外围。",
                    memory_note="历练前往断魂谷。",
                )
            ]
        ),
    }
    gateway = FakeGateway(handlers)
    services, client = _services_and_client(temp_state, gateway)

    async with client:
        assert (
            await client.post(
                "/api/scenes",
                json=_scene_payload(
                    "scene_a",
                    ["char_lin", "char_su"],
                    location="青阳废墟",
                    ticking_clocks=[
                        {
                            "id": "clk_a",
                            "name": "阵法蓄能",
                            "remaining_hours": 12,
                            "hours_per_turn": 2,
                        }
                    ],
                ),
            )
        ).status_code == 201
        assert (
            await client.post(
                "/api/scenes",
                json=_scene_payload(
                    "scene_b",
                    ["char_zhao", "char_han"],
                    location="北城黑市",
                ),
            )
        ).status_code == 201

        # 存在两个 ACTIVE 场景时快进必须阻塞
        prev_both = await client.post("/api/world/sim/preview", json={"days": 5})
        assert prev_both.status_code == 200
        assert set(prev_both.json()["active_scene_ids"]) == {
            "scene_a",
            "scene_b",
        }
        assert prev_both.json()["blocked_reason"] is not None
        assert (
            await client.post("/api/world/sim/timeskip", json={"days": 5})
        ).status_code == 409

        # 仅挂起 scene_a：scene_b 仍 ACTIVE -> 依然阻塞，且 scene_a 禁止一切演戏/改局
        assert (
            await client.post("/api/scenes/scene_a/suspend")
        ).status_code == 200
        assert (
            await client.post("/api/scenes/scene_a/suspend")
        ).status_code == 409  # 重复挂起 -> 409
        assert (
            await client.post("/api/scenes/scene_a/next_turn", json={})
        ).status_code == 409
        assert (
            await client.post(
                "/api/scenes/scene_a/inject",
                json={"event_text": "雷鸣突降"},
            )
        ).status_code == 409
        assert (
            await client.patch(
                "/api/scenes/scene_a",
                json={"location": "新地点"},
            )
        ).status_code == 409
        assert (
            await client.post("/api/scenes/scene_a/undo_turn")
        ).status_code == 409

        prev_one = await client.post("/api/world/sim/preview", json={"days": 5})
        assert prev_one.json()["active_scene_ids"] == ["scene_b"]
        assert prev_one.json()["suspended_scene_ids"] == ["scene_a"]
        assert prev_one.json()["blocked_reason"] is not None

        # 全部挂起后：允许快进，挂起场景所有角色归入 L0 冻结
        assert (
            await client.post("/api/scenes/scene_b/suspend")
        ).status_code == 200
        prev_ready = await client.post("/api/world/sim/preview", json={"days": 5})
        assert prev_ready.json()["blocked_reason"] is None
        assert set(prev_ready.json()["suspended_scene_ids"]) == {
            "scene_a",
            "scene_b",
        }
        assert {
            "char_lin",
            "char_su",
            "char_zhao",
            "char_han",
        } <= set(prev_ready.json()["l0_character_ids"])

        sim_res = await client.post("/api/world/sim/timeskip", json={"days": 5})
        assert sim_res.status_code == 200
        assert sim_res.json()["world"]["clock"]["current_day"] == 6

        # 冻结校验：char_lin 经验/轻伤/位置/记忆未变，char_free 正常成长治愈位移
        lin_after = temp_state.load_character("char_lin")
        assert lin_after.progression.exp_progress == 10
        assert lin_after.status.hp == "轻伤"
        assert lin_after.location_id == "loc_city_a"
        assert lin_after.memories == []

        free_after = temp_state.load_character("char_free")
        assert free_after.status.hp == "健康"
        assert free_after.location_id == "loc_valley_b"
        assert free_after.progression.exp_progress > 5

        # scene_a 倒计时保持 12h 冻结
        scene_a_frozen = temp_state.load_scene("scene_a")
        assert scene_a_frozen.ticking_clocks[0].remaining_hours == 12

        # 恢复 scene_a 后继续推演（倒计时恢复扣减），结算后对齐第 6 天
        assert (
            await client.post("/api/scenes/scene_a/resume")
        ).status_code == 200
        assert (
            await client.post("/api/scenes/scene_a/resume")
        ).status_code == 409  # 重复恢复 -> 409

        turn_res = await client.post("/api/scenes/scene_a/next_turn", json={})
        assert turn_res.status_code == 200
        assert turn_res.json()["scene"]["ticking_clocks"][0]["remaining_hours"] == 10

        settle_a = await client.post(
            "/api/scenes/scene_a/settle", json={"trigger_evolution_ids": []}
        )
        assert settle_a.status_code == 200
        assert settle_a.json()["scene"]["start_day"] == 1
        assert settle_a.json()["scene"]["end_day"] == 6

        # 已挂起场景支持直接结算，结算后禁止 suspend / resume
        settle_b = await client.post(
            "/api/scenes/scene_b/settle", json={"trigger_evolution_ids": []}
        )
        assert settle_b.status_code == 200
        assert settle_b.json()["scene"]["status"] == "SETTLED"
        assert settle_b.json()["scene"]["end_day"] == 6
        assert (
            await client.post("/api/scenes/scene_b/suspend")
        ).status_code == 409
        assert (
            await client.post("/api/scenes/scene_b/resume")
        ).status_code == 409
        assert len(services.repo.open_scenes()) == 0


# ---------------------------------------------------------------------------
# 3. SceneLocks 固定加锁顺序 + 真并行双舞台推演 + Usage 分账
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_scene_locks_order_enforcement_and_parallel_execution(
    temp_state: StateManager,
) -> None:
    locks = SceneLocks()

    # 违规 1：持有 world_lock 时申请 scene_lock
    with pytest.raises(RuntimeError, match="锁顺序违规"):
        async with locks.world_lock(), locks.scene_lock("scene_a"):
            pass

    # 违规 2：逆序获取多场景锁
    with pytest.raises(RuntimeError, match="锁顺序违规"):
        async with locks.scene_lock("scene_b"), locks.scene_lock("scene_a"):
            pass

    # 违规 3：重入 world_lock
    with pytest.raises(RuntimeError, match="锁顺序违规"):
        async with locks.world_lock(), locks.world_lock():
            pass

    # 合法顺序：scene_locks 自动排序 + world_lock
    async with locks.scene_locks(["scene_b", "scene_a"]):
        held_scenes, has_world = locks.held_locks_for_current_task()
        assert held_scenes == ("scene_a", "scene_b")
        assert has_world is False
        async with locks.world_lock():
            held_scenes2, has_world2 = locks.held_locks_for_current_task()
            assert held_scenes2 == ("scene_a", "scene_b")
            assert has_world2 is True

    # 并行双舞台 next_turn：双屏障要求两个场景必须同时进入 CharacterActionOutput
    char_han = _make_char("char_han", "韩墨")
    char_qin = _make_char("char_qin", "秦霜")
    temp_state.commit(StateWrites(characters=[char_han, char_qin]))

    entered_a = asyncio.Event()
    entered_b = asyncio.Event()

    class DualBarrierGateway(FakeGateway):
        async def complete_structured(
            self,
            messages: Any,
            response_model: type[Any],
            *,
            tier: str = "strong",
            **kwargs: Any,
        ) -> Any:
            scene_id = kwargs.get("scene_id")
            if response_model is CharacterActionOutput:
                if scene_id == "scene_a":
                    entered_a.set()
                    await asyncio.wait_for(entered_b.wait(), timeout=2.0)
                elif scene_id == "scene_b":
                    entered_b.set()
                    await asyncio.wait_for(entered_a.wait(), timeout=2.0)
            return await super().complete_structured(
                messages, response_model, tier=tier, **kwargs
            )

    def pick_actor(msgs: list[dict[str, str]]) -> PickActorOutput:
        joined = "\n".join(m["content"] for m in msgs)
        if "char_lin" in joined:
            return PickActorOutput(actor_id="char_lin")
        return PickActorOutput(actor_id="char_han")

    def resolve_referee(msgs: list[dict[str, str]]) -> RefereeOutput:
        joined = "\n".join(m["content"] for m in msgs)
        if "林渊" in joined:
            return RefereeOutput(
                referee_result="林渊剑气破开石壁。",
                state_diff=RefereeStateDiff(new_public_rumors=["甲场传闻"]),
            )
        return RefereeOutput(
            referee_result="韩墨掌风震碎幽灯。",
            state_diff=RefereeStateDiff(new_public_rumors=["乙场传闻"]),
        )

    gateway = DualBarrierGateway(
        _default_stage_handlers(actor_fn=pick_actor, referee_fn=resolve_referee)
    )
    services, client = _services_and_client(temp_state, gateway)

    async with client:
        assert (
            await client.post(
                "/api/scenes",
                json=_scene_payload(
                    "scene_a", ["char_lin", "char_su"], location="甲场"
                ),
            )
        ).status_code == 201
        assert (
            await client.post(
                "/api/scenes",
                json=_scene_payload(
                    "scene_b", ["char_zhao", "char_han"], location="乙场"
                ),
            )
        ).status_code == 201

        res_a, res_b = await asyncio.wait_for(
            asyncio.gather(
                client.post("/api/scenes/scene_a/next_turn", json={}),
                client.post("/api/scenes/scene_b/next_turn", json={}),
            ),
            timeout=3.0,
        )
        assert res_a.status_code == 200
        assert res_b.status_code == 200

        # 两个并发场次的新传闻必须全部合入 world.json，不得互相覆盖丢失
        world_rumors = {
            r.content
            for r in temp_state.load_world().macro_state.public_rumors
        }
        assert {"甲场传闻", "乙场传闻"} <= world_rumors

        # UsageTracker 必须精确区分两个并发舞台的 scene_id，不串账
        recent = services.usage.ledger.recent
        a_records = [r for r in recent if r.scene_id == "scene_a"]
        b_records = [r for r in recent if r.scene_id == "scene_b"]
        assert len(a_records) == 3
        assert len(b_records) == 3

        # 验证同一场景内 next_turn 与 inject 仍严格串行
        entered_a.clear()
        single_turn_started = asyncio.Event()
        release_single_turn = asyncio.Event()

        class SingleSceneBlockingGateway(FakeGateway):
            async def complete_structured(
                self,
                messages: Any,
                response_model: type[Any],
                *,
                tier: str = "strong",
                **kwargs: Any,
            ) -> Any:
                if response_model is CharacterActionOutput:
                    single_turn_started.set()
                    await asyncio.wait_for(
                        release_single_turn.wait(), timeout=2.0
                    )
                return await super().complete_structured(
                    messages, response_model, tier=tier, **kwargs
                )

        svc2 = build_services(
            state=temp_state,
            gateway=SingleSceneBlockingGateway(
                _default_stage_handlers(actor_fn=pick_actor)
            ),
        )
        turn_task = asyncio.create_task(
            _drain_turn(svc2, "scene_a", "char_lin")
        )
        await asyncio.wait_for(single_turn_started.wait(), timeout=1.0)
        inject_task = asyncio.create_task(
            svc2.stage.inject("scene_a", "石门突然落下。")
        )
        await asyncio.sleep(0.05)
        assert not inject_task.done()
        release_single_turn.set()
        await asyncio.wait_for(turn_task, timeout=2.0)
        await asyncio.wait_for(inject_task, timeout=2.0)
        scene_a_final = temp_state.load_scene("scene_a")
        assert [e.type for e in scene_a_final.events[-2:]] == [
            "CHARACTER_TURN",
            "DIVINE_INJECT",
        ]


async def _drain_turn(
    services: Services, scene_id: str, actor_id: str
) -> None:
    async for _ in services.stage.next_turn(scene_id, forced_actor_id=actor_id):
        pass


# ---------------------------------------------------------------------------
# 4. 跨场景状态即时生效 & 在途冲突提交期重校验拦截
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_cross_scene_immediate_effect_and_rule_conflict_interception(
    temp_state: StateManager,
) -> None:
    char_han = _make_char("char_han", "韩墨")
    jade = Item(
        id="item_jade",
        name="玄火玉简",
        kind="treasure",
        unique=True,
        holder_character_id="char_lin",
        public_description="上古玄火传承玉简",
        effects=["增强火属性威能"],
    )
    sword = Item(
        id="item_sword",
        name="青冥古剑",
        kind="artifact",
        unique=True,
        holder_character_id="char_zhao",
        public_description="锋锐无比的古剑",
        effects=["剑气增幅"],
    )
    lin = temp_state.load_character("char_lin").model_copy(
        update={"item_ids": ["item_jade"]}
    )
    zhao = temp_state.load_character("char_zhao").model_copy(
        update={"item_ids": ["item_sword"]}
    )
    temp_state.commit(
        StateWrites(characters=[lin, zhao, char_han], items=[jade, sword])
    )

    transfer_ready = asyncio.Event()
    release_referee = asyncio.Event()

    class InterceptGateway(FakeGateway):
        async def complete_structured(
            self,
            messages: Any,
            response_model: type[Any],
            *,
            tier: str = "strong",
            **kwargs: Any,
        ) -> Any:
            if (
                response_model is RefereeOutput
                and kwargs.get("scene_id") == "scene_b"
                and kwargs.get("character_id") == "char_zhao"
                and not release_referee.is_set()
            ):
                transfer_ready.set()
                await asyncio.wait_for(release_referee.wait(), timeout=2.0)
            return await super().complete_structured(
                messages, response_model, tier=tier, **kwargs
            )

    def referee_fn(msgs: list[dict[str, str]]) -> RefereeOutput:
        joined = "\n".join(m["content"] for m in msgs)
        if "青冥古剑" in joined or "赵" in joined:
            return RefereeOutput(
                referee_result="赵无极挥动青冥古剑，不料古剑脱手飞向韩墨。",
                state_diff=RefereeStateDiff(
                    item_transfers=[
                        ItemTransferDiff(
                            item_id="item_sword",
                            from_character_id="char_zhao",
                            to_character_id="char_han",
                            reason="剑柄被震脱手",
                        )
                    ]
                ),
            )
        return RefereeOutput(
            referee_result="双方收剑罢手。",
            state_diff=RefereeStateDiff(),
        )

    gateway = InterceptGateway(
        _default_stage_handlers(
            actor_fn=lambda msgs: PickActorOutput(actor_id="char_zhao"),
            referee_fn=referee_fn,
        )
    )
    services, client = _services_and_client(temp_state, gateway)

    async with client:
        assert (
            await client.post(
                "/api/scenes",
                json=_scene_payload(
                    "scene_a", ["char_lin", "char_su"], location="甲场"
                ),
            )
        ).status_code == 201
        assert (
            await client.post(
                "/api/scenes",
                json=_scene_payload(
                    "scene_b", ["char_zhao", "char_han"], location="乙场"
                ),
            )
        ).status_code == 201

        # 1) 外部/A 场把玄火玉简转给赵无极后，B 场 power_brief 立即可见最新持有人
        transfer_jade = await client.patch(
            "/api/items/item_jade",
            json={"holder_character_id": "char_zhao", "confirm_transfer": True},
        )
        assert transfer_jade.status_code == 200
        brief_b = services.rules.power_brief(
            services.repo.get_scene("scene_b"),
            {
                cid: services.repo.get_character(cid)
                for cid in ("char_zhao", "char_han")
            },
        )
        assert "玄火玉简" in brief_b

        # 2) Scene B 在途推演拟转移 item_sword，外部先移走后由提交期重校验拦截
        b_turn_task = asyncio.create_task(
            client.post(
                "/api/scenes/scene_b/next_turn",
                json={"forced_actor_id": "char_zhao"},
            )
        )
        await asyncio.wait_for(transfer_ready.wait(), timeout=2.0)

        steal_sword = await client.patch(
            "/api/items/item_sword",
            json={"holder_character_id": "char_lin", "confirm_transfer": True},
        )
        assert steal_sword.status_code == 200
        release_referee.set()

        b_res = await asyncio.wait_for(b_turn_task, timeout=2.0)
        assert b_res.status_code == 200
        payload = b_res.json()
        assert any("规则冲突已拦截" in w for w in payload["rule_warnings"])
        assert payload["rule_proposals"] == []
        assert payload["scene"]["pending_rule_proposals"] == []
        assert services.repo.get_item("item_sword").holder_character_id == "char_lin"


# ---------------------------------------------------------------------------
# 5. 交替多舞台推演 & 物理信息隔离零泄漏
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_alternating_multi_stage_turns_and_isolation_preserved(
    temp_state: StateManager,
) -> None:
    char_han = _make_char("char_han", "韩墨")
    temp_state.commit(StateWrites(characters=[char_han]))

    def pick_fn(msgs: list[dict[str, str]]) -> PickActorOutput:
        joined = "\n".join(m["content"] for m in msgs)
        if "char_lin" in joined:
            return PickActorOutput(actor_id="char_lin")
        return PickActorOutput(actor_id="char_zhao")

    def action_fn(msgs: list[dict[str, str]]) -> CharacterActionOutput:
        system_msg = msgs[0]["content"]
        if "你正在扮演角色【林渊】" in system_msg:
            return CharacterActionOutput(
                thought="甲场林渊独白：绝密心事甲",
                action_intent="扫视四周",
                speech="此处大阵甚是诡异。",
            )
        return CharacterActionOutput(
            thought="乙场赵无极独白：绝密心事乙",
            action_intent="握紧长刀",
            speech="谁在暗中窥视？",
        )

    gateway = FakeGateway(
        _default_stage_handlers(actor_fn=pick_fn, action_fn=action_fn)
    )
    services, client = _services_and_client(temp_state, gateway)

    async with client:
        assert (
            await client.post(
                "/api/scenes",
                json=_scene_payload(
                    "scene_a",
                    ["char_lin", "char_su"],
                    location="黑塔",
                    hidden_truth="黑塔暗门通往地脉禁区",
                    secret_keywords=["黑塔暗门"],
                ),
            )
        ).status_code == 201
        assert (
            await client.post(
                "/api/scenes",
                json=_scene_payload(
                    "scene_b",
                    ["char_zhao", "char_han"],
                    location="血契阁",
                    hidden_truth="血契名册记录着宗门叛徒",
                    secret_keywords=["血契名册"],
                ),
            )
        ).status_code == 201

        assert (
            await client.post("/api/scenes/scene_a/next_turn", json={})
        ).status_code == 200
        assert (
            await client.post("/api/scenes/scene_b/next_turn", json={})
        ).status_code == 200
        assert (
            await client.post(
                "/api/scenes/scene_a/inject",
                json={"event_text": "石阶突然震动。"},
            )
        ).status_code == 200
        assert (
            await client.post("/api/scenes/scene_b/next_turn", json={})
        ).status_code == 200
        assert (
            await client.post("/api/scenes/scene_b/undo_turn")
        ).status_code == 200
        assert (
            await client.post("/api/scenes/scene_b/next_turn", json={})
        ).status_code == 200

        # 校验全部角色上下文未跨场泄漏任何秘密与内心独白
        for call in gateway.calls_for(CharacterActionOutput):
            joined = call.joined
            sid = call.kwargs.get("scene_id")
            assert "黑塔暗门" not in joined
            assert "血契名册" not in joined
            if sid == "scene_a":
                assert "绝密心事乙" not in joined
            elif sid == "scene_b":
                assert "绝密心事甲" not in joined

        assert (
            await client.post(
                "/api/scenes/scene_a/settle", json={"trigger_evolution_ids": []}
            )
        ).status_code == 200
        assert (
            await client.post(
                "/api/scenes/scene_b/settle", json={"trigger_evolution_ids": []}
            )
        ).status_code == 200

        assert services.repo.active_scenes() == []
        assert services.repo.suspended_scenes() == []
        assert services.repo.open_scene_by_participant == {}


# ---------------------------------------------------------------------------
# 6. StateManager 底层角色互斥校验 & WorldRepository 缓存恢复
# ---------------------------------------------------------------------------


def test_state_manager_commit_rejects_overlapping_open_scenes_and_repo_cache(
    temp_state: StateManager,
) -> None:
    repo = WorldRepository(temp_state)
    temp_state.attach_repository(repo)

    char_han = _make_char("char_han", "韩墨")
    temp_state.commit(StateWrites(characters=[char_han]))

    scene_a = Scene(
        scene_id="scene_a",
        mode="DUNGEON",
        status="ACTIVE",
        start_day=1,
        location="秘境一层",
        participants=["char_lin", "char_su"],
        initial_conflict="对峙。",
    )
    temp_state.commit(StateWrites(scene=scene_a))

    # 共享 char_lin 的另一个未结算场景必须被 commit() 拒绝且不落盘
    scene_bad = Scene(
        scene_id="scene_bad",
        mode="DUNGEON",
        status="SUSPENDED",
        start_day=1,
        location="秘境二层",
        participants=["char_lin", "char_han"],
        initial_conflict="冲突。",
    )
    with pytest.raises(StateError, match="不能同时出现在多个未结算场景"):
        temp_state.commit(StateWrites(scene=scene_bad))
    assert not temp_state.scene_path("scene_bad").exists()

    # 无重叠的 SUSPENDED 场景落盘后校验缓存版本与重启恢复
    scene_b = Scene(
        scene_id="scene_b",
        mode="DUNGEON",
        status="SUSPENDED",
        start_day=1,
        location="秘境二层",
        participants=["char_zhao", "char_han"],
        initial_conflict="等待。",
    )
    temp_state.commit(StateWrites(scene=scene_b))

    cache_payload = json.loads(
        (temp_state.cache_dir / "index.json").read_text(encoding="utf-8")
    )
    assert cache_payload["version"] == _CACHE_VERSION
    assert cache_payload["active_scene_ids"] == ["scene_a"]
    assert cache_payload["suspended_scene_ids"] == ["scene_b"]
    assert cache_payload["open_scene_by_participant"] == {
        "char_han": "scene_b",
        "char_lin": "scene_a",
        "char_su": "scene_a",
        "char_zhao": "scene_b",
    }

    reloaded_repo = WorldRepository(temp_state)
    assert {sc.scene_id for sc in reloaded_repo.active_scenes()} == {"scene_a"}
    assert {sc.scene_id for sc in reloaded_repo.suspended_scenes()} == {
        "scene_b"
    }
    assert reloaded_repo.open_scene_for_character("char_han") is not None
    assert (
        reloaded_repo.open_scene_for_character("char_han").scene_id  # type: ignore[union-attr]
        == "scene_b"
    )

    # 损坏缓存后仍可静默重建准确索引
    (temp_state.cache_dir / "index.json").write_text(
        "{broken json", encoding="utf-8"
    )
    rebuilt_repo = WorldRepository(temp_state)
    assert {sc.scene_id for sc in rebuilt_repo.suspended_scenes()} == {
        "scene_b"
    }
    assert rebuilt_repo.open_scene_for_character("char_lin") is not None


# ---------------------------------------------------------------------------
# 7. SUSPENDED 场景阻止重置世界与激活模板
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_reset_world_and_template_activate_block_on_suspended_scenes(
    temp_state: StateManager,
) -> None:
    gateway = FakeGateway(_default_stage_handlers())
    services, client = _services_and_client(temp_state, gateway)

    async with client:
        assert (
            await client.post(
                "/api/scenes",
                json=_scene_payload(
                    "scene_sus", ["char_lin", "char_su"], location="挂起殿"
                ),
            )
        ).status_code == 201
        assert (
            await client.post("/api/scenes/scene_sus/suspend")
        ).status_code == 200

        world_json = services.repo.get_world().model_dump(mode="json")
        reset_res = await client.post(
            "/api/world/reset",
            json={"world": world_json, "confirm": True},
        )
        assert reset_res.status_code == 409

        activate_res = await client.post(
            "/api/templates/initial/activate",
            json={"confirm": True},
        )
        assert activate_res.status_code == 409

        # 结算后允许正常激活模板
        assert (
            await client.post(
                "/api/scenes/scene_sus/settle",
                json={"trigger_evolution_ids": []},
            )
        ).status_code == 200
        activate_ok = await client.post(
            "/api/templates/initial/activate",
            json={"confirm": True},
        )
        assert activate_ok.status_code == 200


# ---------------------------------------------------------------------------
# 8. 场景 A 并发 settle 与场景 B 并发 next_turn
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_multi_stage_concurrent_settle_and_turn(
    temp_state: StateManager,
) -> None:
    char_han = _make_char("char_han", "韩墨")
    temp_state.commit(StateWrites(characters=[char_han]))

    settle_entered = asyncio.Event()
    turn_entered = asyncio.Event()

    class SettleAndTurnBarrierGateway(FakeGateway):
        async def complete_structured(
            self,
            messages: Any,
            response_model: type[Any],
            *,
            tier: str = "strong",
            **kwargs: Any,
        ) -> Any:
            if response_model is ReflectionOutput:
                settle_entered.set()
                await asyncio.wait_for(turn_entered.wait(), timeout=2.0)
            elif response_model is CharacterActionOutput:
                turn_entered.set()
                await asyncio.wait_for(settle_entered.wait(), timeout=2.0)
            return await super().complete_structured(
                messages, response_model, tier=tier, **kwargs
            )

    gateway = SettleAndTurnBarrierGateway(
        _default_stage_handlers(
            actor_fn=lambda _msgs: PickActorOutput(actor_id="char_han")
        )
    )
    services, client = _services_and_client(temp_state, gateway)

    async with client:
        assert (
            await client.post(
                "/api/scenes",
                json=_scene_payload(
                    "scene_a", ["char_lin", "char_su"], location="甲场"
                ),
            )
        ).status_code == 201
        assert (
            await client.post(
                "/api/scenes",
                json=_scene_payload(
                    "scene_b", ["char_zhao", "char_han"], location="乙场"
                ),
            )
        ).status_code == 201

        settle_res, turn_res = await asyncio.wait_for(
            asyncio.gather(
                client.post(
                    "/api/scenes/scene_a/settle",
                    json={"trigger_evolution_ids": []},
                ),
                client.post("/api/scenes/scene_b/next_turn", json={}),
            ),
            timeout=3.0,
        )
        assert settle_res.status_code == 200
        assert turn_res.status_code == 200
        assert settle_res.json()["scene"]["status"] == "SETTLED"
        assert settle_res.json()["scene"]["end_day"] == 1
        assert len(turn_res.json()["scene"]["events"]) == 1
        assert len(services.repo.list_events(kind="scene_summary")) == 1
