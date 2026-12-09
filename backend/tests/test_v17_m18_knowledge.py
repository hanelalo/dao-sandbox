"""V1.7 Milestone 18（事实账本、身份面具、隐匿存在与观察者安检）增量测试。"""

from __future__ import annotations

import shutil
import time
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.config import FIXTURES_DIR, SCHEMA_VERSION
from app.core.context_builder import ContextIsolationError
from app.core.state_manager import StateManager, StateWrites
from app.main import create_app
from app.schemas.agent_io import (
    AftermathSummaryOutput,
    CharacterActionOutput,
    DailyBriefOutput,
    PickActorOutput,
    PublicRumorsOutput,
    RefereeOutput,
    RefereeStateDiff,
    ReflectionOutput,
)
from app.schemas.character import Character, ImmutableCore
from app.schemas.entities import Item, Location
from app.schemas.knowledge import Fact, Persona
from app.schemas.manifest import DataManifest
from app.services.runtime import Services, build_services
from scripts.gen_stress_world import generate_stress_world
from tests.fakes import FakeGateway


def _services_and_client(
    state: StateManager,
    handlers: dict[type[Any], Any],
) -> tuple[Services, FakeGateway, httpx.AsyncClient]:
    gateway = FakeGateway(handlers)
    services = build_services(state=state, gateway=gateway)
    app = create_app()
    app.state.services = services
    transport = httpx.ASGITransport(app=app)
    client = httpx.AsyncClient(transport=transport, base_url="http://test")
    return services, gateway, client


def _create_xiao_character(temp_state: StateManager) -> Character:
    char = temp_state.load_character("char_lin").model_copy(
        update={
            "id": "char_xiao",
            "immutable_core": ImmutableCore(
                name="萧炎",
                origin="乌坦城萧家",
                core_obsession="洗刷退婚之耻",
            ),
            "personas": [
                Persona(
                    id="psn_char_xiao_true",
                    display_name="萧炎",
                    is_true_identity=True,
                ),
                Persona(
                    id="psn_yanxiao",
                    display_name="岩枭",
                    appearance="黑袍斗篷少年",
                    cover_story="独行炼药师",
                    is_true_identity=False,
                ),
            ],
            "relationships": {},
            "acquaintances": {},
            "faction_ids": [],
            "item_ids": [],
            "private_memory": [],
            "revealed_phrases": [],
        }
    )
    temp_state.commit(StateWrites(characters=[char]))
    return char


@pytest.mark.asyncio
async def test_fact_lifecycle_restricted_and_publicize_no_false_positive(
    temp_state: StateManager,
) -> None:
    char_act_queue = [
        CharacterActionOutput(
            thought="先观察石室动静",
            action_intent="退后一步警戒",
            speech="诸位先请。",
        )
    ]

    def on_daily(messages: list[dict[str, str]]) -> DailyBriefOutput:
        joined = "\n".join(m["content"] for m in messages)
        if "赵无极" in joined:
            return DailyBriefOutput(brief="坊间传闻有人提及陨落龙魂。")
        return DailyBriefOutput(brief="闭门吐纳调息。")

    services, _gw, client = _services_and_client(
        temp_state,
        {
            PickActorOutput: lambda _m: PickActorOutput(actor_id="char_lin"),
            CharacterActionOutput: lambda _m: char_act_queue.pop(0),
            RefereeOutput: lambda _m: RefereeOutput(
                referee_result="林渊小心退后一步，戒备四周。",
                state_diff=RefereeStateDiff(),
            ),
            ReflectionOutput: lambda _m: ReflectionOutput(
                memory_summary="各方保持警惕。",
                updated_worldview="不可轻信他人。",
                updated_goal="寻找离开机会。",
            ),
            AftermathSummaryOutput: lambda _m: AftermathSummaryOutput(
                summary="众人暂时退却，未起正面冲突。"
            ),
            PublicRumorsOutput: lambda _m: PublicRumorsOutput(),
            DailyBriefOutput: on_daily,
        },
    )

    async with client:
        # 1. 创建含 hidden_truth 场景 -> 自动同步为场景作用域 secret Fact
        res = await client.post(
            "/api/scenes",
            json={
                "mode": "DUNGEON",
                "location": "黑岩地宫",
                "participants": ["char_lin", "char_zhao"],
                "initial_conflict": "石门前灵压紊乱。",
                "hidden_truth": "地底封印着一缕陨落龙魂。",
                "secret_keywords": ["陨落龙魂"],
            },
        )
        assert res.status_code == 201
        scene_id = res.json()["scene_id"]
        scene_fact_id = f"fact_{scene_id}_truth"

        facts_res = await client.get("/api/facts")
        assert facts_res.status_code == 200
        facts_by_id = {f["id"]: f for f in facts_res.json()}
        assert scene_fact_id in facts_by_id
        assert facts_by_id[scene_fact_id]["secrecy"] == "secret"

        # 2. 创建势力（char_lin 公开成员，char_su 暗中成员 public=False）
        fac_res = await client.post(
            "/api/factions",
            json={
                "id": "fac_shadow",
                "name": "暗影阁",
                "description": "隐秘情报组织",
                "members": [
                    {"character_id": "char_lin", "rank": "外使", "public": True},
                    {"character_id": "char_su", "rank": "暗桩", "public": False},
                ],
            },
        )
        assert fac_res.status_code == 201

        dark_fact_res = await client.post(
            "/api/facts",
            json={
                "id": "fact_scroll",
                "content": "暗库中藏着残缺的异火残图",
                "subject_ids": ["fac_shadow", "char_lin"],
                "secrecy": "secret",
                "keywords": ["异火残图"],
            },
        )
        assert dark_fact_res.status_code == 201

        # PATCH 不允许直接跳过审批设为 public
        bad_patch = await client.patch(
            "/api/facts/fact_scroll",
            json={"secrecy": "public"},
        )
        assert bad_patch.status_code == 422

        # 3. 揭示给暗影阁 -> secret 转 restricted，暗中成员 char_su 可知，局外人不知
        reveal_res = await client.post(
            "/api/facts/fact_scroll/reveal",
            json={"faction_ids": ["fac_shadow"]},
        )
        assert reveal_res.status_code == 200
        assert reveal_res.json()["secrecy"] == "restricted"

        fact_scroll = services.repo.get_fact("fact_scroll")
        assert services.knowledge.knows("char_lin", fact_scroll)
        assert services.knowledge.knows("char_su", fact_scroll)
        assert not services.knowledge.knows("char_zhao", fact_scroll)

        # 局外人 char_zhao 档案/公开实体均不能泄露 restricted 事实
        leak_char = await client.patch(
            "/api/characters/char_zhao",
            json={"private_memory": ["我听说暗影阁有异火残图"]},
        )
        assert leak_char.status_code == 422
        leak_item = await client.post(
            "/api/items",
            json={
                "name": "残图拓本",
                "kind": "other",
                "public_description": "记有异火残图坐标",
            },
        )
        assert leak_item.status_code == 422

        # 4. 结算后走公开化二次确认流程
        settle_res = await client.post(
            f"/api/scenes/{scene_id}/settle",
            json={"trigger_evolution_ids": []},
        )
        assert settle_res.status_code == 200

        # confirm=False 只返回预览，不写盘
        preview_res = await client.post(
            f"/api/facts/{scene_fact_id}/publicize",
            json={"confirm": False},
        )
        assert preview_res.status_code == 200
        assert preview_res.json()["requires_confirmation"] is True
        assert services.repo.get_fact(scene_fact_id).secrecy == "secret"

        # 未公开前公开传闻被拦截
        blocked_rumor = await client.patch(
            "/api/world",
            json={
                "macro_state": {
                    "public_rumors": [
                        {
                            "id": "rumor_pub",
                            "content": "黑岩地宫下藏有陨落龙魂",
                            "created_day": 1,
                            "expires_day": 15,
                        }
                    ]
                }
            },
        )
        assert blocked_rumor.status_code == 422

        # confirm=True 正式公开化后，传闻、日常快进与实体描述均不再误伤
        pub_res = await client.post(
            f"/api/facts/{scene_fact_id}/publicize",
            json={"confirm": True},
        )
        assert pub_res.status_code == 200
        assert pub_res.json()["fact"]["secrecy"] == "public"

        allowed_rumor = await client.patch(
            "/api/world",
            json={
                "macro_state": {
                    "public_rumors": [
                        {
                            "id": "rumor_pub",
                            "content": "黑岩地宫曾传出陨落龙魂异象",
                            "created_day": 1,
                            "expires_day": 15,
                        }
                    ]
                }
            },
        )
        assert allowed_rumor.status_code == 200

        timeskip_res = await client.post(
            "/api/world/timeskip",
            json={"days": 3},
        )
        assert timeskip_res.status_code == 200

        loc_res = await client.post(
            "/api/locations",
            json={
                "name": "龙魂古潭",
                "kind": "site",
                "description": "世人皆知陨落龙魂便沉眠于此。",
            },
        )
        assert loc_res.status_code == 201


@pytest.mark.asyncio
async def test_persona_disguise_blocks_true_name_and_identity_reveal_syncs(
    temp_state: StateManager,
) -> None:
    _create_xiao_character(temp_state)
    char_act_outputs = [
        CharacterActionOutput(
            thought="此人神秘莫测，先试探来历。",
            action_intent="抱拳试探对方身份",
            speech="敢问岩枭道友师承何处？",
        ),
        CharacterActionOutput(
            thought="绝不能让林渊知道我就是萧炎。",
            action_intent="压低斗篷拱手回礼",
            speech="一介散修罢了。",
        ),
        CharacterActionOutput(
            thought="他竟然认出我了。",
            action_intent="退后半步盯着对方",
            speech="你竟然知道我是萧炎！",
        ),
    ]

    services, gateway, client = _services_and_client(
        temp_state,
        {
            PickActorOutput: lambda _m: PickActorOutput(actor_id="char_xiao"),
            CharacterActionOutput: lambda _m: char_act_outputs.pop(0),
            RefereeOutput: lambda _m: RefereeOutput(
                referee_result="黑袍青年（岩枭）微微颔首，气息内敛。",
                state_diff=RefereeStateDiff(),
            ),
        },
    )

    async with client:
        create_res = await client.post(
            "/api/scenes",
            json={
                "mode": "DUNGEON",
                "location": "坊市茶肆",
                "participants": ["char_lin", "char_xiao"],
                "participant_options": {
                    "char_xiao": {
                        "persona_id": "psn_yanxiao",
                        "hidden_presence": False,
                        "aware_character_ids": [],
                    }
                },
                "initial_conflict": "黑袍青年与青云弟子狭路相逢。",
            },
        )
        assert create_res.status_code == 201
        scene_id = create_res.json()["scene_id"]

        # 建场后林渊对萧炎仅建立伪装面具相识记录，不知道真身
        lin = services.repo.get_character("char_lin")
        assert lin.acquaintances["char_xiao"].persona_id == "psn_yanxiao"
        assert lin.acquaintances["char_xiao"].knows_true_identity is False

        # Turn 1：林渊行动，Prompt 中只看到“岩枭”，绝不泄露真名“萧炎”
        t1 = await client.post(
            f"/api/scenes/{scene_id}/next_turn",
            json={"forced_actor_id": "char_lin"},
        )
        assert t1.status_code == 200
        act_calls = [
            c for c in gateway.calls if c.response_model is CharacterActionOutput
        ]
        lin_prompt = "\n".join(m["content"] for m in act_calls[0].messages)
        assert "岩枭（char_xiao）" in lin_prompt
        assert "萧炎" not in lin_prompt

        # Turn 2：自动选角只传“岩枭”，萧炎行动时 actor_name 为“岩枭”，裁判拿到伪装提示
        t2 = await client.post(f"/api/scenes/{scene_id}/next_turn", json={})
        assert t2.status_code == 200
        pick_calls = [
            c for c in gateway.calls if c.response_model is PickActorOutput
        ]
        pick_prompt = "\n".join(m["content"] for m in pick_calls[0].messages)
        assert "char_xiao｜岩枭" in pick_prompt
        assert "萧炎" not in pick_prompt
        assert t2.json()["event"]["actor_name"] == "岩枭"
        ref_calls = [
            c for c in gateway.calls if c.response_model is RefereeOutput
        ]
        ref_prompt = "\n".join(m["content"] for m in ref_calls[-1].messages)
        assert "身份伪装提示" in ref_prompt
        assert "岩枭" in ref_prompt

        # 林渊此时若强行在输出里叫破“萧炎”，必须被观察者安检拦下且不落盘
        char_act_outputs.insert(
            0,
            CharacterActionOutput(
                thought="你就是萧炎！",
                action_intent="指认对方身份",
                speech="你骗不了我，萧炎！",
            ),
        )
        bad_t3 = await client.post(
            f"/api/scenes/{scene_id}/next_turn",
            json={"forced_actor_id": "char_lin"},
        )
        assert bad_t3.status_code == 500
        assert len(services.repo.get_scene(scene_id).events) == 2

        # 登记身份识破 Fact 并揭示给林渊 -> 自动同步 knows_true_identity=True
        id_fact_res = await client.post(
            "/api/facts",
            json={
                "id": "fact_xiao_id",
                "content": "岩枭就是萧炎",
                "subject_ids": ["char_xiao"],
                "secrecy": "secret",
                "identity_target_character_id": "char_xiao",
            },
        )
        assert id_fact_res.status_code == 201
        rev_res = await client.post(
            "/api/facts/fact_xiao_id/reveal",
            json={"character_ids": ["char_lin"]},
        )
        assert rev_res.status_code == 200

        lin_after = services.repo.get_character("char_lin")
        assert lin_after.acquaintances["char_xiao"].knows_true_identity is True

        know_res = await client.get("/api/characters/char_lin/knowledge")
        assert know_res.status_code == 200
        know_body = know_res.json()
        assert any(
            item["fact"]["id"] == "fact_xiao_id" and item["source"] == "direct"
            for item in know_body["known_facts"]
        )
        assert any(
            acq["character_id"] == "char_xiao"
            and acq["knows_true_identity"] is True
            and acq["true_name"] == "萧炎"
            for acq in know_body["acquaintances"]
        )

        # 识破后再推演：林渊可合法提及“萧炎”
        char_act_outputs[0] = CharacterActionOutput(
            thought="果然是萧炎。",
            action_intent="低声点破对方身份",
            speech="萧炎，别来无恙。",
        )
        ok_t3 = await client.post(
            f"/api/scenes/{scene_id}/next_turn",
            json={"forced_actor_id": "char_lin"},
        )
        assert ok_t3.status_code == 200


@pytest.mark.asyncio
async def test_hidden_presence_invisible_to_unaware_and_pick_actor(
    temp_state: StateManager,
) -> None:
    yaolao = temp_state.load_character("char_su").model_copy(
        update={
            "id": "char_yaolao",
            "immutable_core": ImmutableCore(
                name="药尘",
                origin="远古炼药宗师残魂",
                core_obsession="重塑肉身再登巅峰",
            ),
            "personas": [
                Persona(
                    id="psn_char_yaolao_true",
                    display_name="药尘",
                    is_true_identity=True,
                )
            ],
            "relationships": {},
            "acquaintances": {},
            "private_memory": [],
            "revealed_phrases": [],
        }
    )
    temp_state.commit(StateWrites(characters=[yaolao]))

    act_outputs = [
        CharacterActionOutput(
            thought="静观其变。",
            action_intent="冷眼环视众人",
            speech="诸位有何打算？",
        ),
        CharacterActionOutput(
            thought="传音提醒林渊小心。",
            action_intent="在暗处向林渊传音",
            speech="林渊，左前方石缝有古怪。",
        ),
        CharacterActionOutput(
            thought="周围看似只有我一人了。",
            action_intent="收剑戒备",
            speech="此地不宜久留。",
        ),
    ]

    services, gateway, client = _services_and_client(
        temp_state,
        {
            PickActorOutput: lambda _m: PickActorOutput(actor_id="char_lin"),
            CharacterActionOutput: lambda _m: act_outputs.pop(0),
            RefereeOutput: lambda _m: RefereeOutput(
                referee_result="场中气机微微一动。",
                state_diff=RefereeStateDiff(),
            ),
        },
    )

    async with client:
        create_res = await client.post(
            "/api/scenes",
            json={
                "mode": "DUNGEON",
                "location": "幽谷石窟",
                "participants": ["char_lin", "char_zhao", "char_yaolao"],
                "participant_options": {
                    "char_yaolao": {
                        "persona_id": None,
                        "hidden_presence": True,
                        "aware_character_ids": ["char_lin"],
                    }
                },
                "initial_conflict": "石窟中雾气缭绕。",
            },
        )
        assert create_res.status_code == 201
        scene_id = create_res.json()["scene_id"]

        # 建场后林渊知晓药尘，赵无极不应把药尘写入 acquaintances
        zhao_init = services.repo.get_character("char_zhao")
        assert "char_yaolao" not in zhao_init.acquaintances
        lin_init = services.repo.get_character("char_lin")
        assert "char_yaolao" in lin_init.acquaintances

        # Turn 1：非知情者赵无极行动 -> scene_intro 与 known_names 中均看不到药尘
        t1 = await client.post(
            f"/api/scenes/{scene_id}/next_turn",
            json={"forced_actor_id": "char_zhao"},
        )
        assert t1.status_code == 200
        act_calls = [
            c for c in gateway.calls if c.response_model is CharacterActionOutput
        ]
        zhao_prompt = "\n".join(m["content"] for m in act_calls[0].messages)
        assert "药尘" not in zhao_prompt
        assert "char_yaolao" not in zhao_prompt

        # Turn 2：天道指定隐匿者药尘行动 -> visible_to 自动收窄为知情子集
        t2 = await client.post(
            f"/api/scenes/{scene_id}/next_turn",
            json={"forced_actor_id": "char_yaolao"},
        )
        assert t2.status_code == 200
        yao_evt = t2.json()["event"]
        assert yao_evt["visible_to"] == ["char_lin", "char_yaolao"]

        # 退场赵无极后，仅剩林渊与隐匿者药尘；自动选角仍看不到药尘及其发言
        patch_res = await client.patch(
            f"/api/scenes/{scene_id}",
            json={"remove_participants": ["char_zhao"]},
        )
        assert patch_res.status_code == 200
        t3 = await client.post(f"/api/scenes/{scene_id}/next_turn", json={})
        assert t3.status_code == 200
        pick_calls = [
            c for c in gateway.calls if c.response_model is PickActorOutput
        ]
        pick_prompt = "\n".join(m["content"] for m in pick_calls[0].messages)
        assert "药尘" not in pick_prompt
        assert "char_yaolao" not in pick_prompt
        assert "左前方石缝有古怪" not in pick_prompt

        # 非知情者赵无极视角不可见药尘事件与身份
        scene_now = services.repo.get_scene(scene_id)
        assert (
            scene_now.visible_active_participants_for("char_zhao")
            != scene_now.visible_active_participants_for("char_lin")
        )
        visible_hist_zhao = services.context.format_visible_history(
            services.repo.get_character("char_zhao"),
            scene_now,
        )
        assert "左前方石缝有古怪" not in visible_hist_zhao


@pytest.mark.asyncio
async def test_no_global_true_name_table_injection(
    temp_state: StateManager,
) -> None:
    stranger = temp_state.load_character("char_su").model_copy(
        update={
            "id": "char_stranger",
            "immutable_core": ImmutableCore(
                name="无名路人甲",
                origin="远方散修",
                core_obsession="安稳度日",
            ),
            "relationships": {},
            "acquaintances": {},
            "private_memory": [],
            "revealed_phrases": [],
        }
    )
    temp_state.commit(StateWrites(characters=[stranger]))

    services, gateway, client = _services_and_client(
        temp_state,
        {
            CharacterActionOutput: lambda _m: CharacterActionOutput(
                thought="先观望",
                action_intent="静立不动",
                speech="小心行事。",
            ),
            RefereeOutput: lambda _m: RefereeOutput(
                referee_result="风平浪静。",
                state_diff=RefereeStateDiff(),
            ),
            ReflectionOutput: lambda _m: ReflectionOutput(
                memory_summary="安然无事。",
                updated_worldview="稳健为上。",
                updated_goal="继续修炼。",
            ),
            AftermathSummaryOutput: lambda _m: AftermathSummaryOutput(
                summary="平静收场。"
            ),
            PublicRumorsOutput: lambda _m: PublicRumorsOutput(),
            DailyBriefOutput: lambda _m: DailyBriefOutput(brief="闭关修炼。"),
        },
    )
    del services

    async with client:
        sc_res = await client.post(
            "/api/scenes",
            json={
                "mode": "DUNGEON",
                "location": "荒野破庙",
                "participants": ["char_lin", "char_zhao"],
                "initial_conflict": "夜雨避雨。",
            },
        )
        assert sc_res.status_code == 201
        scene_id = sc_res.json()["scene_id"]
        assert (
            await client.post(
                f"/api/scenes/{scene_id}/next_turn",
                json={"forced_actor_id": "char_lin"},
            )
        ).status_code == 200
        assert (
            await client.post(f"/api/scenes/{scene_id}/settle", json={})
        ).status_code == 200
        assert (
            await client.post("/api/world/timeskip", json={"days": 2})
        ).status_code == 200

    lin_prompts = [
        "\n".join(m["content"] for m in c.messages)
        for c in gateway.calls
        if c.response_model
        in (CharacterActionOutput, ReflectionOutput, DailyBriefOutput)
        and c.kwargs.get("character_id") == "char_lin"
    ]
    assert len(lin_prompts) == 3
    for prompt in lin_prompts:
        assert "无名路人甲" not in prompt
        assert "char_stranger" not in prompt


@pytest.mark.asyncio
async def test_observer_security_scope_and_stress_budget(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data_dir = tmp_path / "stress_m18"
    generate_stress_world(data_dir)
    state = StateManager(data_dir)
    active_scene = state.load_scene("scene_0999")
    first_actor = active_scene.participants[0]
    partner_id = active_scene.participants[1]

    gateway = FakeGateway(
        {
            PickActorOutput: lambda _m: PickActorOutput(actor_id=first_actor),
            CharacterActionOutput: lambda _m: CharacterActionOutput(
                thought="保持警戒",
                action_intent="轻按剑柄扫视周围",
                speech="诸位切勿轻举妄动。",
            ),
            RefereeOutput: lambda _m: RefereeOutput(
                referee_result="场间气氛陡然绷紧。",
                state_diff=RefereeStateDiff(),
            ),
        }
    )
    services = build_services(state=state, gateway=gateway)

    # 1. 注入关联实体 Fact（同场角色持有物）、远方无关 Fact、以及 critical Fact
    held_item = Item(
        id="item_m18_ring",
        name="古朴黑戒",
        kind="artifact",
        unique=True,
        holder_character_id=first_actor,
        public_description="枚普通的旧黑戒",
    )
    far_loc = Location(
        id="loc_far_island",
        name="海外孤岛",
        kind="site",
        description="远离大陆的僻静孤岛",
    )
    fact_ring = Fact(
        id="fact_ring_soul",
        content="戒指内部寄宿着上古残魂",
        subject_ids=["item_m18_ring"],
        secrecy="secret",
        keywords=["古戒残魂"],
    )
    fact_far = Fact(
        id="fact_far_secret",
        content="极北冰原的隐秘通道位置",
        subject_ids=["loc_far_island"],
        secrecy="secret",
        keywords=["极北密道"],
        critical=False,
    )
    fact_crit = Fact(
        id="fact_crit_global",
        content="天外魔尊即将苏醒",
        subject_ids=["loc_far_island"],
        secrecy="secret",
        keywords=["魔尊苏醒"],
        critical=True,
    )
    state.commit(
        StateWrites(
            locations=[far_loc],
            items=[held_item],
            facts=[fact_ring, fact_far, fact_crit],
        )
    )

    char_partner = services.repo.get_character(partner_id)

    # 相关实体（同场角色持有物）禁词 & critical 全局禁词被拦截
    with pytest.raises(ContextIsolationError):
        services.knowledge.assert_observer_text_safe(
            "这古戒残魂气息怪异",
            char_partner,
            scene=active_scene,
            location="测试输出",
        )
    with pytest.raises(ContextIsolationError):
        services.knowledge.assert_observer_text_safe(
            "莫非魔尊苏醒将至",
            char_partner,
            scene=active_scene,
            location="测试输出",
        )
    # 远方非 critical、与本场实体无交集的秘密不误伤也不拖累无关角色
    services.knowledge.assert_observer_text_safe(
        "听说极北密道风光壮丽",
        char_partner,
        scene=active_scene,
        location="测试输出",
    )

    # 2. 推演热路径禁止全量扫盘（list_characters / list_scenes / list_facts）
    def fail_scan() -> Any:
        raise AssertionError("M18 推演热路径禁止全量读盘")

    monkeypatch.setattr(state, "list_characters", fail_scan)
    monkeypatch.setattr(state, "list_scenes", fail_scan)
    monkeypatch.setattr(state, "list_facts", fail_scan)

    start = time.perf_counter()
    events = [evt async for evt in services.stage.next_turn(active_scene.scene_id)]
    elapsed = time.perf_counter() - start
    print(f"\n[M18 Stress] next_turn={elapsed * 1000:.2f}ms")
    assert events[-1].name == "turn_done"
    assert elapsed <= 0.2, f"M18 单轮非 LLM 开销超预算：{elapsed * 1000:.1f}ms"


@pytest.mark.parametrize(
    "template_id",
    ["initial", "court_intrigue", "fog_manor"],
)
@pytest.mark.asyncio
async def test_v16_migration_personas_facts_and_inject_undo_rollback(
    tmp_path: Path,
    template_id: str,
) -> None:
    target = tmp_path / template_id
    shutil.copytree(FIXTURES_DIR / template_id, target)
    old_manifest = DataManifest(schema_version="1.6.0", app_version="1.6.0")
    StateManager._atomic_write_json(
        target / "manifest.json",
        old_manifest.model_dump(mode="json"),
    )

    state = StateManager(target)
    state.ensure_dirs()
    migrated = state.ensure_manifest()
    assert migrated.schema_version == SCHEMA_VERSION

    services, _gw, client = _services_and_client(state, {})
    char_ids = {c.id for c in services.repo.list_characters()}
    for char in services.repo.list_characters():
        assert len(char.personas) >= 1
        assert char.true_persona().display_name == char.immutable_core.name
        for other_id in char.relationships:
            if other_id in char_ids:
                assert other_id in char.acquaintances
                assert char.acquaintances[other_id].knows_true_identity is True

    scenes = services.repo.list_scenes()
    facts_by_id = {f.id: f for f in services.repo.list_facts()}
    for sc in scenes:
        if sc.hidden_truth or sc.secret_keywords:
            assert f"fact_{sc.scene_id}_truth" in facts_by_id

    # 测试 inject(reveal_fact_ids=...) -> undo_turn 精确回滚 Fact.secrecy 与 known_by
    async with client:
        active_or_new = next(
            (sc for sc in scenes if sc.status == "ACTIVE"),
            None,
        )
        if active_or_new is None:
            chars = services.repo.list_characters()[:2]
            sc_res = await client.post(
                "/api/scenes",
                json={
                    "mode": "DUNGEON",
                    "location": "密室",
                    "participants": [chars[0].id, chars[1].id],
                    "initial_conflict": "对峙开始。",
                    "hidden_truth": "墙壁后面是机关密道。",
                },
            )
            assert sc_res.status_code == 201
            scene_id = sc_res.json()["scene_id"]
        else:
            scene_id = active_or_new.scene_id

        scene_fact_id = f"fact_{scene_id}_truth"
        before_fact = services.repo.get_fact(scene_fact_id)
        if before_fact.secrecy != "secret":
            pytest.skip("场景真相已非 secret")

        inj_res = await client.post(
            f"/api/scenes/{scene_id}/inject",
            json={
                "event_text": "石壁震裂，露出后方暗槽——墙壁后面是机关密道。",
                "reveal_fact_ids": [scene_fact_id],
            },
        )
        assert inj_res.status_code == 200
        revealed_fact = services.repo.get_fact(scene_fact_id)
        assert revealed_fact.secrecy == "restricted"
        assert len(revealed_fact.known_by) >= 2

        undo_res = await client.post(f"/api/scenes/{scene_id}/undo_turn")
        assert undo_res.status_code == 200
        restored_fact = services.repo.get_fact(scene_fact_id)
        assert restored_fact.secrecy == before_fact.secrecy
        assert restored_fact.known_by == before_fact.known_by
