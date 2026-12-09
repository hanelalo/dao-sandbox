"""V1.7 Milestone 20（规则护栏、战力对比提示、diff 硬校验与可选命运骰）增量测试。"""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from app.config import FIXTURES_DIR, Settings
from app.core.state_manager import StateManager, StateWrites
from app.main import create_app
from app.schemas.agent_io import (
    CharacterActionOutput,
    CharacterStateUpdate,
    DeathDiff,
    ItemTransferDiff,
    LocationMoveDiff,
    PickActorOutput,
    RealmChangeDiff,
    RefereeOutput,
    RefereeStateDiff,
)
from app.schemas.entities import (
    Item,
    Location,
    PowerSystem,
    Realm,
    RealmStage,
)
from app.schemas.scene import Scene
from app.services.runtime import Services, build_services
from tests.fakes import FakeGateway


def _services_and_client(
    state: StateManager,
    handlers: dict[type[Any], Any],
    *,
    settings: Settings | None = None,
) -> tuple[Services, FakeGateway, httpx.AsyncClient]:
    gateway = FakeGateway(handlers)
    services = build_services(
        settings=settings,
        state=state,
        gateway=gateway,
    )
    app = create_app()
    app.state.services = services
    transport = httpx.ASGITransport(app=app)
    client = httpx.AsyncClient(transport=transport, base_url="http://test")
    return services, gateway, client


def _seed_power_and_entities(temp_state: StateManager) -> Scene:
    ps = PowerSystem(
        name="斗气大陆境界",
        realms=[
            Realm(
                id="realm_dou_shi",
                name="斗师",
                order=0,
                stages=[
                    RealmStage(name="一星"),
                    RealmStage(name="二星"),
                    RealmStage(name="三星"),
                ],
            ),
            Realm(
                id="realm_da_dou_shi",
                name="大斗师",
                order=1,
                stages=[
                    RealmStage(name="一星"),
                    RealmStage(name="二星"),
                ],
            ),
            Realm(
                id="realm_dou_wang",
                name="斗王",
                order=2,
                stages=[RealmStage(name="一星")],
            ),
        ],
        cross_realm_rule="高阶压制低阶，越阶须借助异火或秘法且代价高昂。",
    )
    loc_arena = Location(
        id="loc_arena",
        name="比试石台",
        kind="site",
        description="青石砌成的比斗高台。",
    )
    loc_cliff = Location(
        id="loc_cliff",
        name="断魂崖边",
        kind="site",
        description="云雾缭绕的悬崖。",
    )
    flame = Item(
        id="item_green_flame",
        name="青莲地心火",
        kind="flame",
        unique=True,
        holder_character_id="char_lin",
        location_id=None,
        public_description="天地奇火之一。",
        effects=["焚尽斗气"],
    )
    lin = temp_state.load_character("char_lin").model_copy(
        update={
            "location": "比试石台",
            "location_id": "loc_arena",
            "item_ids": ["item_green_flame"],
            "progression": temp_state.load_character("char_lin")
            .progression.model_copy(
                update={
                    "tier": "斗师·三星",
                    "realm_id": "realm_dou_shi",
                    "stage_index": 2,
                }
            ),
        }
    )
    zhao = temp_state.load_character("char_zhao").model_copy(
        update={
            "location": "比试石台",
            "location_id": "loc_arena",
            "progression": temp_state.load_character("char_zhao")
            .progression.model_copy(
                update={
                    "tier": "大斗师·一星",
                    "realm_id": "realm_da_dou_shi",
                    "stage_index": 0,
                }
            ),
        }
    )
    su = temp_state.load_character("char_su").model_copy(
        update={
            "location": "比试石台",
            "location_id": "loc_arena",
            "progression": temp_state.load_character("char_su")
            .progression.model_copy(
                update={
                    "tier": "斗师·一星",
                    "realm_id": "realm_dou_shi",
                    "stage_index": 0,
                }
            ),
        }
    )
    scene = Scene(
        scene_id="scene_rules_test",
        mode="DUNGEON",
        location="比试石台",
        location_id="loc_arena",
        participants=["char_lin", "char_zhao", "char_su"],
        initial_conflict="三人立于石台之上，空气凝重。",
    )
    temp_state.commit(
        StateWrites(
            power_system=ps,
            locations=[loc_arena, loc_cliff],
            items=[flame],
            characters=[lin, zhao, su],
            scene=scene,
        )
    )
    return scene


@pytest.mark.asyncio
async def test_power_brief_enters_referee_only_never_character_prompt(
    temp_state: StateManager,
) -> None:
    """确定性战力参考只进入裁判 Prompt，绝不进入角色扮演或选角上下文。"""
    _seed_power_and_entities(temp_state)
    services, gateway, _client = _services_and_client(
        temp_state,
        {
            PickActorOutput: PickActorOutput(actor_id="char_lin"),
            CharacterActionOutput: CharacterActionOutput(
                thought="赵无极高我一阶，须谨慎试探。",
                action_intent="掌心燃起青莲火苗戒备",
                speech="赵师兄，请吧。",
            ),
            RefereeOutput: RefereeOutput(
                referee_result="林渊掌心青火一闪，赵无极神色微凝。",
                state_diff=RefereeStateDiff(),
            ),
        },
    )

    async for _ev in services.stage.next_turn(
        "scene_rules_test", forced_actor_id="char_lin"
    ):
        pass

    char_calls = gateway.calls_for(CharacterActionOutput)
    ref_calls = gateway.calls_for(RefereeOutput)
    assert len(char_calls) == 1
    assert len(ref_calls) == 1
    assert "【战力参考" not in char_calls[0].joined
    assert "高阶压制低阶，越阶须借助" not in char_calls[0].joined
    assert "【战力参考（由规则计算，非剧情事实）】" in ref_calls[0].joined
    assert "青莲地心火" in ref_calls[0].joined
    assert "低 1 阶" in ref_calls[0].joined


@pytest.mark.asyncio
async def test_illegal_state_diffs_100_percent_intercepted_with_retry_and_fallback(
    temp_state: StateManager,
) -> None:
    """非法 diff 100% 被拦截，带错重试最多 2 次，失败时丢弃非法部分并告警。"""
    _seed_power_and_entities(temp_state)
    # 先验证死者再行动/超阶/不存在地点/unique冲突/未持有 5 种非法 diff 均被拦截
    su_orig = temp_state.load_character("char_su")
    su_dead = su_orig.model_copy(
        update={
            "status": su_orig.status.model_copy(
                update={"alive": False, "hp": "已死亡"}
            )
        }
    )
    temp_state.commit(StateWrites(characters=[su_dead]))

    services_check = build_services(state=temp_state, gateway=FakeGateway({}))
    scene = services_check.repo.get_scene("scene_rules_test")
    chars = {
        cid: services_check.repo.get_character(cid) for cid in scene.participants
    }

    bad_diff = RefereeStateDiff(
        # 1. 未持有者尝试转移 char_lin 的青莲地心火
        item_transfers=[
            ItemTransferDiff(
                item_id="item_green_flame",
                from_character_id="char_zhao",
                to_character_id="char_lin",
            )
        ],
        # 2. unique 物品同时再通过 inventory_add 塞给 char_zhao
        character_updates={
            "char_zhao": CharacterStateUpdate(
                inventory_add=["青莲地心火"]
            ),
            # 3. 死者 char_su 发生状态改变
            "char_su": CharacterStateUpdate(hp="轻伤"),
        },
        # 4. 不存在的地点
        location_moves=[
            LocationMoveDiff(
                character_id="char_lin",
                to_location_id="loc_nonexistent",
            )
        ],
        # 5. 超出单场 1 星上限 / 跨两阶（斗师 -> 斗王）
        realm_changes=[
            RealmChangeDiff(
                character_id="char_lin",
                new_realm_id="realm_dou_wang",
            )
        ],
    )
    res = services_check.rules.validate_state_diff(
        bad_diff, scene, chars, turn=1
    )
    assert len(res.errors) == 5
    assert res.sanitized_diff.character_updates["char_zhao"].inventory_add == []
    assert "char_su" not in res.sanitized_diff.character_updates
    assert res.sanitized_diff.location_moves == []
    assert res.sanitized_diff.realm_changes == []
    assert res.proposals == []

    # 测试：第 1 次裁判返回非法地点，带错重试 1 次后第 2 次合法修正并顺利落盘（0 警告）
    retry_ok_queue = [
        RefereeOutput(
            referee_result="林渊纵身跃向不存在的平台。",
            state_diff=RefereeStateDiff(
                location_moves=[
                    LocationMoveDiff(
                        character_id="char_lin",
                        to_location_id="loc_nowhere",
                    )
                ]
            ),
        ),
        RefereeOutput(
            referee_result="林渊稳稳落向断魂崖边。",
            state_diff=RefereeStateDiff(
                location_moves=[
                    LocationMoveDiff(
                        character_id="char_lin",
                        to_location_id="loc_cliff",
                    )
                ]
            ),
        ),
    ]
    retry_services, retry_gw, _ = _services_and_client(
        temp_state,
        {
            CharacterActionOutput: CharacterActionOutput(
                thought="退到崖边抢占地形。",
                action_intent="足尖一点飞身掠向断魂崖边",
                speech="接招！",
            ),
            RefereeOutput: lambda _m: retry_ok_queue.pop(0),
        },
    )
    events_ok: list[Any] = []
    async for ev in retry_services.stage.next_turn(
        "scene_rules_test", forced_actor_id="char_lin"
    ):
        if ev.name == "turn_done":
            events_ok.append(ev.data)
    ref_calls = retry_gw.calls_for(RefereeOutput)
    assert len(ref_calls) == 2
    assert "loc_nowhere" in ref_calls[1].joined
    assert events_ok[0]["rule_warnings"] == []
    assert temp_state.load_character("char_lin").location_id == "loc_cliff"

    # 连续 3 次仍返回非法 diff -> 丢弃非法部分、保留叙事、标记「规则冲突已拦截」
    exhausted_services, exhausted_gw, _ = _services_and_client(
        temp_state,
        {
            CharacterActionOutput: CharacterActionOutput(
                thought="强行连升两级！",
                action_intent="运转功法试图冲破枷锁",
                speech="破！",
            ),
            RefereeOutput: lambda _m: RefereeOutput(
                referee_result="林渊气息翻涌却未能冲破境界壁垒，反而虎口震裂。",
                state_diff=RefereeStateDiff(
                    realm_changes=[
                        RealmChangeDiff(
                            character_id="char_lin",
                            new_realm_id="realm_dou_wang",
                        )
                    ]
                ),
            ),
        },
    )
    exhausted_done: list[Any] = []
    async for ev in exhausted_services.stage.next_turn(
        "scene_rules_test", forced_actor_id="char_lin"
    ):
        if ev.name == "turn_done":
            exhausted_done.append(ev.data)
    assert len(exhausted_gw.calls_for(RefereeOutput)) == 3  # 1 initial + 2 retries
    payload = exhausted_done[0]
    assert any("规则冲突已拦截" in w for w in payload["rule_warnings"])
    assert "虎口震裂" in payload["event"]["referee_result"]
    # 非法突破被拦截，境界未改变
    assert temp_state.load_character("char_lin").progression.realm_id == "realm_dou_shi"


@pytest.mark.asyncio
async def test_death_item_transfer_and_cross_realm_routed_to_proposals_and_approved(
    temp_state: StateManager,
) -> None:
    """死亡、物品易主、跨阶突破一律先生成提案，作者审批后才落盘并写入事件库；撤回同步回滚提案。"""
    _seed_power_and_entities(temp_state)
    services, _gw, client = _services_and_client(
        temp_state,
        {
            CharacterActionOutput: CharacterActionOutput(
                thought="以异火引爆残余灵力，拼死一击。",
                action_intent="甩出青莲地心火击向赵无极并强行破境",
                speech="今日不死不休！",
            ),
            RefereeOutput: RefereeOutput(
                referee_result="青莲火浪吞没赵无极，戒指脱手飞向苏晚，林渊顺势触及大斗师门槛。",
                state_diff=RefereeStateDiff(
                    deaths=[DeathDiff(character_id="char_zhao", reason="异火焚身")],
                    item_transfers=[
                        ItemTransferDiff(
                            item_id="item_green_flame",
                            from_character_id="char_lin",
                            to_character_id="char_su",
                            reason="战斗脱手",
                        )
                    ],
                    realm_changes=[
                        RealmChangeDiff(
                            character_id="char_lin",
                            new_realm_id="realm_da_dou_shi",
                            reason="生死搏杀临阵破境",
                        )
                    ],
                ),
            ),
        },
    )

    async with client:
        turn_res = await client.post(
            "/api/scenes/scene_rules_test/next_turn",
            json={"forced_actor_id": "char_lin"},
        )
        assert turn_res.status_code == 200
        body = turn_res.json()
        assert body["rule_warnings"] == []
        proposals = body["rule_proposals"]
        assert {p["kind"] for p in proposals} == {
            "death",
            "item_transfer",
            "breakthrough",
        }
        # 审批前尚未修改真实状态
        assert temp_state.load_character("char_zhao").status.alive is True
        flame_item = temp_state.load_item("item_green_flame")
        assert flame_item.holder_character_id == "char_lin"
        assert (
            temp_state.load_character("char_lin").progression.realm_id
            == "realm_dou_shi"
        )

        # 先验证 undo_turn 会干净清除该轮生成的提案，再重跑并正式审批
        undo_res = await client.post("/api/scenes/scene_rules_test/undo_turn")
        assert undo_res.status_code == 200
        assert undo_res.json()["scene"]["pending_rule_proposals"] == []

        turn_res2 = await client.post(
            "/api/scenes/scene_rules_test/next_turn",
            json={"forced_actor_id": "char_lin"},
        )
        proposals = turn_res2.json()["rule_proposals"]
        for prop in proposals:
            approve_res = await client.post(
                f"/api/scenes/scene_rules_test/proposals/{prop['id']}",
                json={"decision": "approve"},
            )
            assert approve_res.status_code == 200
            assert approve_res.json()["proposal"]["status"] == "approved"

        assert temp_state.load_character("char_zhao").status.alive is False
        assert temp_state.load_item("item_green_flame").holder_character_id == "char_su"
        assert "item_green_flame" in temp_state.load_character("char_su").item_ids
        assert "item_green_flame" not in temp_state.load_character("char_lin").item_ids
        assert (
            temp_state.load_character("char_lin").progression.realm_id
            == "realm_da_dou_shi"
        )

        evts = (await client.get("/api/events")).json()["events"]
        kinds = {evt["kind"] for evt in evts}
        assert {"death", "item_transfer", "breakthrough"}.issubset(kinds)


@pytest.mark.asyncio
async def test_fate_dice_deterministic_and_reproducible_across_undo_and_regenerate(
    temp_state: StateManager,
) -> None:
    """命运骰结果确定性可复现，受境界差修正，撤回/同种子重骰完全一致。"""
    _seed_power_and_entities(temp_state)
    captured_ref: list[str] = []
    captured_char: list[str] = []

    def on_char(messages: list[dict[str, str]]) -> CharacterActionOutput:
        captured_char.append("\n".join(m["content"] for m in messages))
        return CharacterActionOutput(
            thought="观察对手破绽。",
            action_intent="虚晃一招试探",
            speech="看剑。",
        )

    def on_ref(messages: list[dict[str, str]]) -> RefereeOutput:
        captured_ref.append("\n".join(m["content"] for m in messages))
        return RefereeOutput(
            referee_result="两人剑气一触即分。",
            state_diff=RefereeStateDiff(),
        )

    services, _gw, client = _services_and_client(
        temp_state,
        {
            CharacterActionOutput: on_char,
            RefereeOutput: on_ref,
        },
        settings=Settings(
            strong_model="strong-test",
            fast_model="fast-test",
            data_dir=temp_state.data_dir,
            pricing_file=FIXTURES_DIR.parent / "pricing.json",
        ),
    )

    async with client:
        res1 = await client.post(
            "/api/scenes/scene_rules_test/next_turn",
            json={
                "forced_actor_id": "char_lin",
                "use_fate_dice": True,
                "fate_dice_seed": 20261209,
            },
        )
        assert res1.status_code == 200
        dice1 = res1.json()["event"]["fate_dice"]
        assert dice1 is not None
        assert dice1["seed"] == 20261209
        assert "【命运骰硬约束】" in captured_ref[-1]
        assert "【命运骰硬约束】" not in captured_char[-1]

        # 境界修正方向校验：大斗师 char_zhao 相对斗师 char_lin 修正值高于 char_lin
        scene_obj = services.repo.get_scene("scene_rules_test")
        chars_map = {
            cid: services.repo.get_character(cid)
            for cid in scene_obj.participants
        }
        lin_roll = services.rules.roll_fate_dice(
            chars_map["char_lin"], scene_obj, chars_map, seed=20261209
        )
        zhao_roll = services.rules.roll_fate_dice(
            chars_map["char_zhao"], scene_obj, chars_map, seed=20261209
        )
        assert zhao_roll.modifier > lin_roll.modifier

        # 撤回再同种子推演 -> 掷骰结果字节级一致
        await client.post("/api/scenes/scene_rules_test/undo_turn")
        res2 = await client.post(
            "/api/scenes/scene_rules_test/next_turn",
            json={
                "forced_actor_id": "char_lin",
                "use_fate_dice": True,
                "fate_dice_seed": 20261209,
            },
        )
        assert res2.json()["event"]["fate_dice"] == dice1

        # 同种子重骰 -> 仍完全一致
        regen_res = await client.post(
            "/api/scenes/scene_rules_test/regenerate_turn",
            json={
                "forced_actor_id": "char_lin",
                "use_fate_dice": True,
                "fate_dice_seed": 20261209,
            },
        )
        assert regen_res.status_code == 200
        assert regen_res.json()["event"]["fate_dice"] == dice1
