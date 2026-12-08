"""V1.6 Milestone 13（微观舞台导演手感升级）专项集成与隔离测试。"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from openai import APIStatusError

from app.core.context_builder import ContextBuilder
from app.core.llm_gateway import LLMGateway
from app.core.pricing_table import PricingTable
from app.core.state_manager import StateManager
from app.core.streaming_json import StreamingJsonFieldExtractor
from app.core.usage_tracker import UsageTracker
from app.main import create_app
from app.schemas.agent_io import (
    AftermathSummaryOutput,
    CharacterActionOutput,
    CharacterStateUpdate,
    DailyBriefOutput,
    PickActorOutput,
    PublicRumorsOutput,
    RefereeOutput,
    RefereeStateDiff,
    ReflectionOutput,
)
from app.schemas.api import CreateSceneRequest
from app.schemas.lore import LoreEntry
from app.schemas.scene import HiddenOpportunity
from app.schemas.world import RumorItem, TickingClock
from app.services.runtime import build_services
from tests.fakes import FakeGateway


def _make_scene_request(**overrides: Any) -> CreateSceneRequest:
    base: dict[str, Any] = {
        "scene_id": "scene_m13",
        "mode": "DUNGEON",
        "location": "秘境石室",
        "participants": ["char_lin", "char_zhao"],
        "initial_conflict": "石台中央摆着玉瓶，门外毒瘴正在合拢。",
        "override_rules": "传音符失效。",
        "hidden_truth": "落日秘境是上古剑修设下的养蛊场：筑基丹涂有慢性散功毒。",
        "secret_keywords": ["养蛊场", "散功毒"],
        "local_state": {"环境": "石室阴冷", "石台": "玉瓶完好"},
        "ticking_clocks": [
            TickingClock(
                id="clk_poison",
                name="毒瘴合拢",
                remaining_hours=4,
                hours_per_turn=2,
                expiry_hook="石室南门轰然封死，毒雾倒灌进内室！",
            ),
            TickingClock(
                id="clk_seal",
                name="石室阵法衰减",
                remaining_hours=10,
                hours_per_turn=2,
            ),
        ],
        "hidden_opportunities": [
            HiddenOpportunity(
                id="opp_sword",
                name="残缺剑意石碑",
                trigger_condition="放弃玉瓶并凝视西北角石碑",
                reward="领悟一丝剑意",
            )
        ],
    }
    base.update(overrides)
    return CreateSceneRequest(**base)


def _client_for(
    state: StateManager,
    gateway: Any,
) -> httpx.AsyncClient:
    app = create_app()
    app.state.services = build_services(state=state, gateway=gateway)
    transport = httpx.ASGITransport(app=app)
    return httpx.AsyncClient(transport=transport, base_url="http://test")


async def _consume_sse(
    client: httpx.AsyncClient,
    url: str,
    payload: dict[str, Any],
) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    event_name: str | None = None
    async with client.stream(
        "POST",
        url,
        json=payload,
        headers={"accept": "text/event-stream"},
    ) as response:
        assert response.status_code == 200, response.status_code
        async for line in response.aiter_lines():
            if line.startswith("event:"):
                event_name = line[6:].strip()
            elif line.startswith("data:"):
                assert event_name is not None
                events.append((event_name, json.loads(line[5:].strip())))
    return events


# ---------------------------------------------------------------------------
# 1. 单轮撤回（Undo Turn）精确还原状态、物品、布景、倒计时与传闻
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_undo_turn_restores_state_without_deleting_manual_rumor(
    temp_state: StateManager,
) -> None:
    gateway = FakeGateway(
        {
            PickActorOutput: PickActorOutput(actor_id="char_lin"),
            CharacterActionOutput: CharacterActionOutput(
                thought="先借机试探西北角石碑，避开玉瓶陷阱。",
                action_intent="收剑后退，凝视西北角落焦黑石碑",
                speech="赵师兄既想要玉瓶，不妨先去取。",
            ),
            RefereeOutput: RefereeOutput(
                referee_result="林渊避开石台并从焦黑残碑中悟得一丝锋芒，赵无极被震退轻伤。",
                state_diff=RefereeStateDiff(
                    scene_local_state={"石台": "玉瓶微颤"},
                    ticking_clocks={"clk_seal": 7},
                    character_updates={
                        "char_zhao": CharacterStateUpdate(
                            hp="轻伤",
                            debuffs=["虎口震裂"],
                            inventory_add=["断剑残片"],
                        )
                    },
                    new_public_rumors=["落日秘境石室传出剑鸣异象"],
                ),
                triggered_opportunity_id="opp_sword",
            ),
        }
    )
    async with _client_for(temp_state, gateway) as client:
        created = await client.post(
            "/api/scenes",
            json=_make_scene_request().model_dump(mode="json"),
        )
        assert created.status_code == 201, created.text
        scene_id = created.json()["scene_id"]

        zhao_before = temp_state.load_character("char_zhao")
        lin_before = temp_state.load_character("char_lin")

        turn_res = await client.post(
            f"/api/scenes/{scene_id}/next_turn",
            json={"forced_actor_id": "char_lin"},
        )
        assert turn_res.status_code == 200, turn_res.text

        # 验证本轮确实改动了角色、局部布景、倒计时、机缘揭示与传闻。
        zhao_mid = temp_state.load_character("char_zhao")
        assert zhao_mid.status.hp == "轻伤"
        assert "断剑残片" in zhao_mid.inventory
        assert "残缺剑意石碑" in zhao_mid.revealed_phrases

        # 作者在本轮之后手动投放一条新传闻，撤回时绝不能误删。
        world_mid = temp_state.load_world()
        manual_rumor = RumorItem(
            id="rumor_manual_keep",
            content="青云宗山门外近日有商队驻扎",
            created_day=world_mid.clock.current_day,
            expires_day=world_mid.clock.current_day + 14,
        )
        patch_world = await client.patch(
            "/api/world",
            json={
                "macro_state": {
                    "public_rumors": [
                        *[
                            r.model_dump(mode="json")
                            for r in world_mid.macro_state.public_rumors
                        ],
                        manual_rumor.model_dump(mode="json"),
                    ]
                }
            },
        )
        assert patch_world.status_code == 200, patch_world.text

        # 执行撤回。
        undo_res = await client.post(f"/api/scenes/{scene_id}/undo_turn")
        assert undo_res.status_code == 200, undo_res.text
        undo_data = undo_res.json()
        assert undo_data["undone_event"]["turn"] == 1
        assert undo_data["scene"]["events"] == []
        assert undo_data["scene"]["local_state"] == {
            "环境": "石室阴冷",
            "石台": "玉瓶完好",
        }
        clocks_after = {
            c["id"]: c["remaining_hours"]
            for c in undo_data["scene"]["ticking_clocks"]
        }
        assert clocks_after == {"clk_poison": 4, "clk_seal": 10}

        # 角色血量、物品、debuffs、revealed_phrases 精确回滚。
        assert temp_state.load_character("char_zhao") == zhao_before
        assert temp_state.load_character("char_lin") == lin_before

        # 裁判新增传闻被移除，但作者手动投放的传闻完好保留。
        rumor_contents = [
            r.content
            for r in temp_state.load_world().macro_state.public_rumors
        ]
        assert "落日秘境石室传出剑鸣异象" not in rumor_contents
        assert "青云宗山门外近日有商队驻扎" in rumor_contents

        # 再次撤回无事件 -> 409。
        second_undo = await client.post(f"/api/scenes/{scene_id}/undo_turn")
        assert second_undo.status_code == 409

        # 时光机记录了 undo_turn 提交。
        history_res = await client.get("/api/history")
        assert history_res.status_code == 200
        ops = [c["operation"] for c in history_res.json()["commits"]]
        assert "undo_turn" in ops


@pytest.mark.asyncio
async def test_undo_divine_inject_restores_revealed_phrases_and_snapshot_cap(
    temp_state: StateManager,
) -> None:
    gateway = FakeGateway(
        {
            PickActorOutput: PickActorOutput(actor_id="char_lin"),
            CharacterActionOutput: CharacterActionOutput(
                thought="按兵不动，观察石室四周。",
                action_intent="握紧断剑戒备",
                speech="别急着动手。",
            ),
            RefereeOutput: RefereeOutput(
                referee_result="石室内气氛愈发紧绷。",
                state_diff=RefereeStateDiff(),
            ),
        }
    )
    async with _client_for(temp_state, gateway) as client:
        created = await client.post(
            "/api/scenes",
            json=_make_scene_request(ticking_clocks=[]).model_dump(mode="json"),
        )
        scene_id = created.json()["scene_id"]

        # 连续推进 6 轮，验证快照上限为 5。
        for _ in range(6):
            res = await client.post(
                f"/api/scenes/{scene_id}/next_turn",
                json={"forced_actor_id": "char_lin"},
            )
            assert res.status_code == 200
        scene = temp_state.load_scene(scene_id)
        assert len(scene.turn_snapshots) == 5

        # 追加一条带 reveal_phrases 的天道注入，再撤回 -> 角色 revealed_phrases 精准回滚
        inj = await client.post(
            f"/api/scenes/{scene_id}/inject",
            json={
                "event_text": "石壁刻痕显露出养蛊场的古老字样。",
                "reveal_phrases": ["养蛊场"],
            },
        )
        assert inj.status_code == 200
        assert "养蛊场" in temp_state.load_character("char_lin").revealed_phrases

        undone = await client.post(f"/api/scenes/{scene_id}/undo_turn")
        assert undone.status_code == 200
        assert undone.json()["undone_event"]["type"] == "DIVINE_INJECT"
        assert "养蛊场" not in temp_state.load_character("char_lin").revealed_phrases

        # 最多还能再撤回 4 轮（共 5 条快照窗口），第 6 次撤回因无快照返回 409。
        for _ in range(4):
            res_undo = await client.post(f"/api/scenes/{scene_id}/undo_turn")
            assert res_undo.status_code == 200
        blocked = await client.post(f"/api/scenes/{scene_id}/undo_turn")
        assert blocked.status_code == 409


# ---------------------------------------------------------------------------
# 2. 单轮重骰（Regenerate Turn）：失败零破坏、异角色状态/传闻覆写、director_note 隔离
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_regenerate_turn_failure_preserves_disk_and_success_reverts_old_diff(
    temp_state: StateManager,
) -> None:
    turn_actions = [
        # 原第 1 轮：林渊发言
        CharacterActionOutput(
            thought="先夺玉瓶再说。",
            action_intent="掠向石台",
            speech="玉瓶归我了。",
        ),
        # 重骰第 1 次尝试：故意泄露秘密，触发隔离拦截 -> 磁盘零改动！
        CharacterActionOutput(
            thought="我知道这丹药里涂了散功毒。",
            action_intent="退后一步",
            speech="这丹药有毒。",
        ),
        # 重骰第 2 次尝试：改由赵无极稳住局势
        CharacterActionOutput(
            thought="先按导演指示强硬施压。",
            action_intent="重刀顿地，逼问林渊",
            speech="林渊，说出你知道的一切，否则休想离开石室！",
        ),
    ]
    referee_outputs = [
        # 原第 1 轮：伤到赵无极 + 新增传闻 R1
        RefereeOutput(
            referee_result="赵无极迎面挡剑，左臂划伤。",
            state_diff=RefereeStateDiff(
                scene_local_state={"石台": "留下剑痕"},
                character_updates={
                    "char_zhao": CharacterStateUpdate(
                        hp="中伤",
                        inventory_add=["染血布条"],
                    )
                },
                new_public_rumors=["赵无极在石室血战负伤"],
            ),
        ),
        # 重骰成功轮：只轻微擦伤林渊，不伤赵无极，也不产生新传闻
        RefereeOutput(
            referee_result="刀气震落石尘，林渊后退两步，呼吸略乱。",
            state_diff=RefereeStateDiff(
                scene_local_state={"石台": "刀气震尘"},
                character_updates={
                    "char_lin": CharacterStateUpdate(hp="微喘"),
                },
            ),
        ),
    ]
    gateway = FakeGateway(
        {
            PickActorOutput: PickActorOutput(actor_id="char_lin"),
            CharacterActionOutput: turn_actions,
            RefereeOutput: referee_outputs,
        }
    )

    async with _client_for(temp_state, gateway) as client:
        created = await client.post(
            "/api/scenes",
            json=_make_scene_request(ticking_clocks=[]).model_dump(mode="json"),
        )
        scene_id = created.json()["scene_id"]
        zhao_initial = temp_state.load_character("char_zhao")

        # 第 1 轮正常推进
        res1 = await client.post(
            f"/api/scenes/{scene_id}/next_turn",
            json={"forced_actor_id": "char_lin"},
        )
        assert res1.status_code == 200
        scene_after_turn1 = temp_state.load_scene(scene_id)
        zhao_after_turn1 = temp_state.load_character("char_zhao")
        assert zhao_after_turn1.status.hp == "中伤"
        assert "染血布条" in zhao_after_turn1.inventory

        # director_note 含未公开秘密 -> 422 且不调用 LLM、不破坏原轮
        bad_note = await client.post(
            f"/api/scenes/{scene_id}/regenerate_turn",
            json={"director_note": "让他拆穿这里的养蛊场真相"},
        )
        assert bad_note.status_code == 422
        assert temp_state.load_scene(scene_id) == scene_after_turn1

        # 重骰期间 LLM 输出违规导致隔离拦截 -> 磁盘上原轮与角色状态字节级完好！
        failed_regen = await client.post(
            f"/api/scenes/{scene_id}/regenerate_turn",
            json={"forced_actor_id": "char_lin"},
        )
        assert failed_regen.status_code == 500
        assert temp_state.load_scene(scene_id) == scene_after_turn1
        assert temp_state.load_character("char_zhao") == zhao_after_turn1

        # 带合法 director_note 成功重骰并改由赵无极发言
        ok_regen = await client.post(
            f"/api/scenes/{scene_id}/regenerate_turn",
            json={
                "forced_actor_id": "char_zhao",
                "director_note": "语气更强硬，逼问对手不要退让",
            },
        )
        assert ok_regen.status_code == 200, ok_regen.text
        regen_data = ok_regen.json()
        assert regen_data["event"]["turn"] == 1
        assert regen_data["event"]["actor_id"] == "char_zhao"
        assert len(regen_data["scene"]["events"]) == 1
        assert regen_data["scene"]["local_state"]["石台"] == "刀气震尘"

        # 关键断言：旧轮修改的赵无极伤势、物品与旧传闻必须已回滚！
        assert temp_state.load_character("char_zhao") == zhao_initial
        assert temp_state.load_character("char_lin").status.hp == "微喘"
        rumors = [
            r.content
            for r in temp_state.load_world().macro_state.public_rumors
        ]
        assert "赵无极在石室血战负伤" not in rumors

        # 确认 director_note 只进入最后一条动态消息，不破坏 System / User[0] 前缀缓存！
        act_calls = gateway.calls_for(CharacterActionOutput)
        last_msgs = act_calls[-1].messages
        assert "语气更强硬" not in last_msgs[0]["content"]
        assert "语气更强硬" not in last_msgs[1]["content"]
        assert "语气更强硬" in last_msgs[-1]["content"]

        # 若最后一条是 DIVINE_INJECT，重骰返回 422
        inj = await client.post(
            f"/api/scenes/{scene_id}/inject",
            json={"event_text": "石门突然震动了一下。"},
        )
        assert inj.status_code == 200
        regen_inject = await client.post(
            f"/api/scenes/{scene_id}/regenerate_turn",
            json={},
        )
        assert regen_inject.status_code == 422


def test_director_note_keeps_prompt_cache_prefix_identical(
    temp_state: StateManager,
) -> None:
    cb = ContextBuilder()
    world = temp_state.load_world()
    lin = temp_state.load_character("char_lin")
    scene = _make_scene_request().to_scene("scene_cache")

    msgs_plain = cb.build_character_messages(
        world, lin, scene, all_scenes=[scene]
    )
    msgs_note = cb.build_character_messages(
        world,
        lin,
        scene,
        all_scenes=[scene],
        director_note="逼问对手，切勿妥协",
    )
    assert msgs_plain[0] == msgs_note[0]
    assert msgs_plain[1] == msgs_note[1]
    assert msgs_plain[2] == msgs_note[2]
    assert "逼问对手，切勿妥协" not in msgs_plain[3]["content"]
    assert "逼问对手，切勿妥协" in msgs_note[3]["content"]


# ---------------------------------------------------------------------------
# 3. 场内动态改局（PATCH /api/scenes/{id}）与进退场物理信息隔离负向测试
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_patch_scene_dynamic_join_and_exit_enforces_physical_isolation(
    temp_state: StateManager,
) -> None:
    lin_thought = "绝不能让任何人知道我袖中藏着断剑剑诀。"
    turn1_speech = "石室里只有我们两人，不妨先摊牌。"
    turn2_speech = "林渊走了，苏晚我们联手打开石台。"

    gateway = FakeGateway(
        {
            PickActorOutput: PickActorOutput(actor_id="char_zhao"),
            CharacterActionOutput: [
                CharacterActionOutput(
                    thought=lin_thought,
                    action_intent="横剑挡在石台前",
                    speech=turn1_speech,
                ),
                CharacterActionOutput(
                    thought="趁林渊离场，先试探苏晚的底牌。",
                    action_intent="向苏晚抱拳示意",
                    speech=turn2_speech,
                ),
            ],
            RefereeOutput: [
                RefereeOutput(
                    referee_result="林渊与赵无极剑拔弩张。",
                    state_diff=RefereeStateDiff(),
                ),
                RefereeOutput(
                    referee_result="赵无极转向新入场的苏晚，气氛陡变。",
                    state_diff=RefereeStateDiff(),
                ),
            ],
            ReflectionOutput: ReflectionOutput(
                memory_summary="一场短暂对峙。",
                updated_worldview="石室暗流涌动。",
                updated_goal="保全性命。",
                relationship_updates={},
                bottleneck_unlocked=False,
            ),
            AftermathSummaryOutput: AftermathSummaryOutput(
                summary="众人各自退去。",
                character_notes=[],
            ),
            PublicRumorsOutput: PublicRumorsOutput(
                obsolete_rumor_ids=[],
                new_rumors=[],
            ),
        }
    )

    async with _client_for(temp_state, gateway) as client:
        created = await client.post(
            "/api/scenes",
            json=_make_scene_request(
                participants=["char_lin", "char_zhao"],
                ticking_clocks=[],
            ).model_dump(mode="json"),
        )
        scene_id = created.json()["scene_id"]

        # Turn 1：仅林渊、赵无极在场
        t1 = await client.post(
            f"/api/scenes/{scene_id}/next_turn",
            json={"forced_actor_id": "char_lin"},
        )
        assert t1.status_code == 200

        # 改局 1：拉入苏晚进场，并更新局部布景
        patch_join = await client.patch(
            f"/api/scenes/{scene_id}",
            json={
                "add_participants": ["char_su"],
                "local_state": {"环境": "北侧石门缓缓开启", "石台": "玉瓶完好"},
            },
        )
        assert patch_join.status_code == 200, patch_join.text
        scene_joined = temp_state.load_scene(scene_id)
        assert scene_joined.events[0].visible_to == ["char_lin", "char_zhao"]
        assert "char_su" in scene_joined.participants

        # 物理隔离负向测试 1：苏晚看不到进场前的 Turn 1（含对话、裁判结果与林渊内心）！
        cb = ContextBuilder()
        su = temp_state.load_character("char_su")
        world = temp_state.load_world()
        su_msgs = cb.build_character_messages(
            world, su, scene_joined, all_scenes=[scene_joined]
        )
        su_joined_text = "\n".join(m["content"] for m in su_msgs)
        assert turn1_speech not in su_joined_text
        assert "剑拔弩张" not in su_joined_text
        assert lin_thought not in su_joined_text

        # 改局 2：让林渊中途退场
        patch_exit = await client.patch(
            f"/api/scenes/{scene_id}",
            json={"remove_participants": ["char_lin"]},
        )
        assert patch_exit.status_code == 200, patch_exit.text
        scene_exited = temp_state.load_scene(scene_id)
        assert scene_exited.exited_participants == ["char_lin"]
        assert scene_exited.active_participants() == ["char_zhao", "char_su"]

        # 已退场角色不可再被强制指定发言，也不可作为 inject.visible_to
        forced_exited = await client.post(
            f"/api/scenes/{scene_id}/next_turn",
            json={"forced_actor_id": "char_lin"},
        )
        assert forced_exited.status_code == 422

        inject_exited = await client.post(
            f"/api/scenes/{scene_id}/inject",
            json={
                "event_text": "风声掠过石室。",
                "visible_to": ["char_lin"],
            },
        )
        assert inject_exited.status_code == 422

        # Turn 2：赵无极与苏晚演戏
        t2 = await client.post(
            f"/api/scenes/{scene_id}/next_turn",
            json={"forced_actor_id": "char_zhao"},
        )
        assert t2.status_code == 200, t2.text
        scene_t2 = temp_state.load_scene(scene_id)
        assert scene_t2.events[1].visible_to == ["char_zhao", "char_su"]

        # 物理隔离负向测试 2：已退场的林渊可看离场前的 Turn 1，绝不能看 Turn 2！
        lin = temp_state.load_character("char_lin")
        lin_history = cb.format_visible_history(lin, scene_t2)
        assert turn1_speech in lin_history
        assert turn2_speech not in lin_history
        assert "气氛陡变" not in lin_history

        # 试图把林渊的历史内心或隐藏秘密写入 local_state -> 422
        leak_thought_patch = await client.patch(
            f"/api/scenes/{scene_id}",
            json={"local_state": {"墙上涂鸦": lin_thought}},
        )
        assert leak_thought_patch.status_code == 422
        leak_secret_patch = await client.patch(
            f"/api/scenes/{scene_id}",
            json={"local_state": {"墙上涂鸦": "这里是养蛊场"}},
        )
        assert leak_secret_patch.status_code == 422

        # 试图把所有人都退场 -> 422
        empty_patch = await client.patch(
            f"/api/scenes/{scene_id}",
            json={"remove_participants": ["char_zhao", "char_su"]},
        )
        assert empty_patch.status_code == 422

        # 喊卡结算后，turn_snapshots 清空，且不再允许 PATCH（409）
        settled = await client.post(
            f"/api/scenes/{scene_id}/settle",
            json={"trigger_evolution_ids": []},
        )
        assert settled.status_code == 200, settled.text
        assert temp_state.load_scene(scene_id).turn_snapshots == []
        patch_settled = await client.patch(
            f"/api/scenes/{scene_id}",
            json={"location": "新地点"},
        )
        assert patch_settled.status_code == 409


@pytest.mark.asyncio
async def test_patch_scene_protects_triggered_opportunity_and_lorebook(
    temp_state: StateManager,
) -> None:
    # 先存一条公开 Lorebook 词条
    lb = temp_state.load_lorebook()
    lb.entries.append(
        LoreEntry(
            id="lore_iron",
            title="玄铁剑谱",
            keywords=["玄铁"],
            content="玄铁剑谱乃百年前锻剑宗师所留。",
            visibility="public",
        )
    )
    temp_state.save_lorebook(lb)

    gateway = FakeGateway(
        {
            CharacterActionOutput: CharacterActionOutput(
                thought="观察西北石碑。",
                action_intent="凝视西北角落残碑",
                speech="这石碑有异。",
            ),
            RefereeOutput: RefereeOutput(
                referee_result="林渊从残碑领悟剑意。",
                state_diff=RefereeStateDiff(),
                triggered_opportunity_id="opp_sword",
            ),
        }
    )
    async with _client_for(temp_state, gateway) as client:
        created = await client.post(
            "/api/scenes",
            json=_make_scene_request(ticking_clocks=[]).model_dump(mode="json"),
        )
        scene_id = created.json()["scene_id"]
        assert (
            await client.post(
                f"/api/scenes/{scene_id}/next_turn",
                json={"forced_actor_id": "char_lin"},
            )
        ).status_code == 200

        # 试图删除已触发机缘 -> 422
        del_opp = await client.patch(
            f"/api/scenes/{scene_id}",
            json={"hidden_opportunities": []},
        )
        assert del_opp.status_code == 422

        # 试图把公开 Lorebook 词条关键词设成 secret_keywords -> 422（V1.5 F1 复检）
        bad_secret = await client.patch(
            f"/api/scenes/{scene_id}",
            json={"secret_keywords": ["养蛊场", "散功毒", "玄铁剑谱"]},
        )
        assert bad_secret.status_code == 422


# ---------------------------------------------------------------------------
# 4. 副本倒计时真实流逝、归零自动触发危机钩子与撤回联动
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_clock_tick_expiry_hook_and_undo_rollback(
    temp_state: StateManager,
) -> None:
    gateway = FakeGateway(
        {
            CharacterActionOutput: CharacterActionOutput(
                thought="注意时间流逝。",
                action_intent="查看石门缝隙",
                speech="毒瘴逼近了。",
            ),
            RefereeOutput: [
                # 第 1 轮：裁判显式把 clk_seal 扣到 7，clk_poison 自动扣 2h -> 2h
                RefereeOutput(
                    referee_result="阵法光幕黯淡，剩余时间缩短。",
                    state_diff=RefereeStateDiff(ticking_clocks={"clk_seal": 7}),
                ),
                # 第 2 轮：裁判不改倒计时 -> clk_poison 从 2h 扣到 0h，触发归零钩子！
                RefereeOutput(
                    referee_result="石室剧烈震颤。",
                    state_diff=RefereeStateDiff(),
                ),
                # 第 3 轮：clk_poison 已触发过，绝不重复追加危机事件
                RefereeOutput(
                    referee_result="众人屏息寻找生路。",
                    state_diff=RefereeStateDiff(),
                ),
            ],
            DailyBriefOutput: DailyBriefOutput(brief="在石室内苦撑度日。"),
        }
    )

    async with _client_for(temp_state, gateway) as client:
        # expiry_hook 含秘密关键词时建场必须被 422 拦截
        leaky_scene = _make_scene_request(
            ticking_clocks=[
                TickingClock(
                    id="clk_bad",
                    name="毒雾倒计时",
                    remaining_hours=2,
                    hours_per_turn=2,
                    expiry_hook="真相暴露，这里其实是养蛊场！",
                )
            ]
        )
        assert (
            await client.post(
                "/api/scenes", json=leaky_scene.model_dump(mode="json")
            )
        ).status_code == 422

        # 合法建场
        created = await client.post(
            "/api/scenes",
            json=_make_scene_request().model_dump(mode="json"),
        )
        assert created.status_code == 201
        scene_id = created.json()["scene_id"]

        # Turn 1：clk_seal 被裁判改到 7（不叠加自动扣减），clk_poison 自动 4 -> 2
        t1 = (
            await client.post(
                f"/api/scenes/{scene_id}/next_turn",
                json={"forced_actor_id": "char_lin"},
            )
        ).json()
        assert t1["triggered_clocks"] == []
        clocks1 = {c["id"]: c for c in t1["scene"]["ticking_clocks"]}
        assert clocks1["clk_poison"]["remaining_hours"] == 2
        assert clocks1["clk_poison"]["expired_triggered"] is False
        assert clocks1["clk_seal"]["remaining_hours"] == 7

        # Turn 2：clk_poison 2 -> 0，触发归零告警 + 自动追加 DIVINE_INJECT 危机事件
        t2 = (
            await client.post(
                f"/api/scenes/{scene_id}/next_turn",
                json={"forced_actor_id": "char_lin"},
            )
        ).json()
        assert len(t2["triggered_clocks"]) == 1
        assert t2["triggered_clocks"][0]["clock_id"] == "clk_poison"
        assert len(t2["scene"]["events"]) == 3
        crisis = t2["scene"]["events"][-1]
        assert crisis["type"] == "DIVINE_INJECT"
        assert "毒瘴合拢" in crisis["referee_result"]
        assert "毒雾倒灌进内室" in crisis["referee_result"]

        # Turn 3：已触发过，不再重复触发
        t3 = (
            await client.post(
                f"/api/scenes/{scene_id}/next_turn",
                json={"forced_actor_id": "char_lin"},
            )
        ).json()
        assert t3["triggered_clocks"] == []
        assert len(t3["scene"]["events"]) == 4

        # 撤回 Turn 3 再撤回 Turn 2：Turn 2 与同轮危机事件一并回滚且标志复位
        undo3 = await client.post(f"/api/scenes/{scene_id}/undo_turn")
        assert undo3.status_code == 200
        undo2 = await client.post(f"/api/scenes/{scene_id}/undo_turn")
        assert undo2.status_code == 200
        undo2_data = undo2.json()
        assert undo2_data["undone_event"]["turn"] == 2
        assert len(undo2_data["undone_extra_events"]) == 1
        assert len(undo2_data["scene"]["events"]) == 1
        clocks_restored = {
            c["id"]: c for c in undo2_data["scene"]["ticking_clocks"]
        }
        assert clocks_restored["clk_poison"]["remaining_hours"] == 2
        assert clocks_restored["clk_poison"]["expired_triggered"] is False

        # timeskip 推进 1 天（24h），让 clk_poison 与 clk_seal 同时归零并触发通知
        ts = await client.post("/api/world/timeskip", json={"days": 1})
        assert ts.status_code == 200, ts.text
        ts_data = ts.json()
        triggered_ids = {c["clock_id"] for c in ts_data["triggered_clocks"]}
        assert triggered_ids == {"clk_poison", "clk_seal"}
        active_after_ts = temp_state.load_scene(scene_id)
        assert any(
            e.type == "DIVINE_INJECT" and "毒雾倒灌进内室" in (e.referee_result or "")
            for e in active_after_ts.events
        )


# ---------------------------------------------------------------------------
# 5. 422 秘密安检交互平滑化：candidates 提取与 private_thought 红线
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_inject_422_returns_candidates_and_never_exposes_private_thought(
    temp_state: StateManager,
) -> None:
    secret_thought = "我其实早已偷偷把家传玉佩藏在鞋底。"
    gateway = FakeGateway(
        {
            CharacterActionOutput: CharacterActionOutput(
                thought=secret_thought,
                action_intent="微微低头",
                speech="我也没什么线索。",
            ),
            RefereeOutput: RefereeOutput(
                referee_result="林渊沉默不语。",
                state_diff=RefereeStateDiff(),
            ),
        }
    )

    async with _client_for(temp_state, gateway) as client:
        created = await client.post(
            "/api/scenes",
            json=_make_scene_request(ticking_clocks=[]).model_dump(mode="json"),
        )
        scene_id = created.json()["scene_id"]
        assert (
            await client.post(
                f"/api/scenes/{scene_id}/next_turn",
                json={"forced_actor_id": "char_lin"},
            )
        ).status_code == 200

        # 1) 命中多个秘密短语 -> 422 + SECRET_REVEAL_REQUIRED + 按序返回 candidates
        event_text = "石壁机关突然翻开，露出古代碑文：此地实为养蛊场，丹药含散功毒！"
        res_422 = await client.post(
            f"/api/scenes/{scene_id}/inject",
            json={"event_text": event_text},
        )
        assert res_422.status_code == 422
        body = res_422.json()
        assert body["code"] == "SECRET_REVEAL_REQUIRED"
        assert body["candidates"] == ["养蛊场", "散功毒"]

        # 勾选全部 candidates 加入 reveal_phrases 重发 -> 200 成功落盘！
        res_ok = await client.post(
            f"/api/scenes/{scene_id}/inject",
            json={
                "event_text": event_text,
                "reveal_phrases": body["candidates"],
            },
        )
        assert res_ok.status_code == 200, res_ok.text
        assert res_ok.json()["revealed_phrases"] == ["养蛊场", "散功毒"]

        # 2) 红线负向测试（ADR-V16-06）：命中他人 private_thought 绝不返回 candidates
        res_thought = await client.post(
            f"/api/scenes/{scene_id}/inject",
            json={"event_text": f"天空中响起声音：{secret_thought}"},
        )
        assert res_thought.status_code == 422
        thought_body = res_thought.json()
        assert "candidates" not in thought_body
        assert thought_body.get("code") != "SECRET_REVEAL_REQUIRED"
        assert secret_thought not in thought_body["detail"]

        # 即使同时混杂未公开秘密与他人的内心，依然绝不返回 candidates！
        res_mixed = await client.post(
            f"/api/scenes/{scene_id}/inject",
            json={
                "event_text": (
                    f"残缺剑意石碑浮现，同时泄露了秘密：{secret_thought}"
                )
            },
        )
        assert res_mixed.status_code == 422
        mixed_body = res_mixed.json()
        assert "candidates" not in mixed_body
        assert mixed_body.get("code") != "SECRET_REVEAL_REQUIRED"


# ---------------------------------------------------------------------------
# 6. 流式 JSON 字段提取器、LLMGateway.stream_structured 与 SSE 增量事件顺序
# ---------------------------------------------------------------------------


def test_streaming_json_field_extractor_handles_escapes_unicode_and_nesting() -> None:
    payload = (
        "```json\n"
        '{"thought": "他暗道：\\"不可轻举妄动\\"\\n再等片刻",'
        ' "nested": {"thought": "嵌套同名字段绝不能被提取"},'
        ' "action_intent": "\\u63e1\\u7d27\\u65ad\\u5251\\uD83D\\uDDE1",'
        ' "speech": "退后！"}'
        "\n```"
    )
    extractor = StreamingJsonFieldExtractor(("thought", "action_intent", "speech"))
    collected: dict[str, list[str]] = {
        "thought": [],
        "action_intent": [],
        "speech": [],
    }
    # 极端逐字符切片，验证所有跨 chunk 转义序列都能精确还原。
    for ch in payload:
        for field, delta in extractor.feed(ch):
            collected[field].append(delta)

    assert "".join(collected["thought"]) == '他暗道："不可轻举妄动"\n再等片刻'
    assert "".join(collected["action_intent"]) == "握紧断剑🗡"
    assert "".join(collected["speech"]) == "退后！"


class _FakeAsyncStream:
    def __init__(self, chunks: list[Any]) -> None:
        self._chunks = chunks

    def __aiter__(self) -> AsyncIterator[Any]:
        return self._iterate()

    async def _iterate(self) -> AsyncIterator[Any]:
        for chunk in self._chunks:
            yield chunk


def _make_chunk(text: str | None = None, usage: dict[str, Any] | None = None) -> Any:
    choices = (
        [SimpleNamespace(delta=SimpleNamespace(content=text))]
        if text is not None
        else []
    )
    return SimpleNamespace(choices=choices, usage=usage)


@pytest.mark.asyncio
async def test_gateway_stream_structured_downgrades_stream_options_and_retries(
    tmp_path: Path,
) -> None:
    calls: list[dict[str, Any]] = []

    async def fake_create(**kwargs: Any) -> Any:
        calls.append(dict(kwargs))
        # 第一次调用携带 stream_options，模拟不支持该参数的厂商抛出 400
        if len(calls) == 1 and "stream_options" in kwargs:
            req = httpx.Request("POST", "https://example.test/v1/chat/completions")
            resp = httpx.Response(400, request=req, text="unsupported stream_options")
            raise APIStatusError(
                "unsupported stream_options",
                response=resp,
                body={"error": "unsupported"},
            )
        # 第二次调用（无 stream_options 流式）：返回损坏 JSON 触发非流式回退重试
        if len(calls) == 2:
            return _FakeAsyncStream([_make_chunk('{"thought": "半截')])
        # 第三次调用（非流式校验重试）：返回完整合法 JSON + usage
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content=json.dumps(
                            {
                                "thought": "稳住心神",
                                "action_intent": "按住剑柄",
                                "speech": "慢着。",
                            },
                            ensure_ascii=False,
                        )
                    )
                )
            ],
            usage={
                "prompt_tokens": 100,
                "completion_tokens": 30,
                "prompt_tokens_details": {"cached_tokens": 40},
            },
        )

    fake_client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=fake_create))
    )
    state = StateManager(tmp_path)
    tracker = UsageTracker(
        state=state,
        pricing=PricingTable(tmp_path / "pricing.json"),
    )
    gateway = LLMGateway(client=fake_client, usage_tracker=tracker)

    deltas: list[tuple[str, str]] = []
    handle = tracker.start_operation("char_act")
    result = await gateway.stream_structured(
        [{"role": "user", "content": "演戏"}],
        CharacterActionOutput,
        tier="strong",
        operation="char_act",
        stream_fields=("thought", "action_intent", "speech"),
        on_field_delta=lambda field, piece: deltas.append((field, piece)),
    )
    await tracker.finish_operation(handle)

    assert result.speech == "慢着。"
    # 第 1 次 400 降级去掉 stream_options，第 2 次无 usage 流式，第 3 次回退非流式
    assert "stream_options" in calls[0]
    assert "stream_options" not in calls[1]
    assert calls[1]["stream"] is True
    assert "stream" not in calls[2]
    assert any(field == "thought" and "半截" in piece for field, piece in deltas)

    recent = sorted(tracker.recent(10), key=lambda r: r.validation_attempt)
    assert len(recent) == 2
    # 第 1 次流式调用未返回 usage，应标记 usage_available=False；第 2 次重试调用有 usage
    assert recent[0].validation_attempt == 1
    assert recent[0].usage_available is False
    assert recent[1].validation_attempt == 2
    assert recent[1].usage_available is True


class _StreamingFakeGateway(FakeGateway):
    """支持 stream_structured 的测试网关，逐块推送字段增量。"""

    async def stream_structured(
        self,
        messages: Any,
        response_model: type[Any],
        *,
        tier: str = "strong",
        stream_fields: tuple[str, ...] = (),
        on_field_delta: Callable[[str, str], Any] | None = None,
        **kwargs: Any,
    ) -> Any:
        result = await self.complete_structured(
            messages, response_model, tier=tier, **kwargs
        )
        if stream_fields and on_field_delta is not None:
            raw = result.model_dump_json()
            extractor = StreamingJsonFieldExtractor(stream_fields)
            for idx in range(0, len(raw), 5):
                for field, piece in extractor.feed(raw[idx : idx + 5]):
                    maybe = on_field_delta(field, piece)
                    if maybe is not None:
                        await maybe
        return result


@pytest.mark.asyncio
async def test_sse_next_turn_and_regenerate_emit_ordered_delta_events(
    temp_state: StateManager,
) -> None:
    gateway = _StreamingFakeGateway(
        {
            PickActorOutput: PickActorOutput(actor_id="char_lin"),
            CharacterActionOutput: [
                CharacterActionOutput(
                    thought="先看清石台局势。",
                    action_intent="缓步上前",
                    speech="此地不宜久留。",
                ),
                CharacterActionOutput(
                    thought="换一种更强硬的开场。",
                    action_intent="长剑出鞘半寸",
                    speech="谁动玉瓶，我便斩谁。",
                ),
            ],
            RefereeOutput: [
                RefereeOutput(
                    referee_result="石室寒意更重，无人轻举妄动。",
                    state_diff=RefereeStateDiff(),
                ),
                RefereeOutput(
                    referee_result="寒光映壁，赵无极眼神骤冷。",
                    state_diff=RefereeStateDiff(),
                ),
            ],
        }
    )

    async with _client_for(temp_state, gateway) as client:
        created = await client.post(
            "/api/scenes",
            json=_make_scene_request(ticking_clocks=[]).model_dump(mode="json"),
        )
        scene_id = created.json()["scene_id"]

        events = await _consume_sse(
            client,
            f"/api/scenes/{scene_id}/next_turn",
            {"forced_actor_id": "char_lin"},
        )
        names = [name for name, _ in events]
        assert names[0] == "actor_picked"
        assert names[-1] == "turn_done"
        char_acted_idx = names.index("char_acted")
        char_deltas = [
            data for name, data in events[:char_acted_idx] if name == "char_delta"
        ]
        ref_deltas = [
            data
            for name, data in events[char_acted_idx + 1 : -1]
            if name == "referee_delta"
        ]
        assert len(char_deltas) > 0
        assert len(ref_deltas) > 0
        # 拼接后的流式增量必须与最终结构化结果完全一致
        reconstructed_speech = "".join(
            d["delta"] for d in char_deltas if d["field"] == "speech"
        )
        reconstructed_ref = "".join(d["delta"] for d in ref_deltas)
        assert reconstructed_speech == "此地不宜久留。"
        assert reconstructed_ref == "石室寒意更重，无人轻举妄动。"

        # 重骰 SSE 同样遵循严格事件顺序
        regen_events = await _consume_sse(
            client,
            f"/api/scenes/{scene_id}/regenerate_turn",
            {"forced_actor_id": "char_lin", "director_note": "更强硬一点"},
        )
        regen_names = [name for name, _ in regen_events]
        assert regen_names[0] == "actor_picked"
        assert "char_delta" in regen_names
        assert "char_acted" in regen_names
        assert "referee_delta" in regen_names
        assert regen_names[-1] == "turn_done"
        assert (
            regen_events[-1][1]["event"]["speech"] == "谁动玉瓶，我便斩谁。"
        )
