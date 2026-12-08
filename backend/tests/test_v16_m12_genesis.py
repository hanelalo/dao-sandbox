"""V1.6 Milestone 12：自由创世、角色全生命周期、预设解耦与多内置剧本测试。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest

from app.core.state_manager import StateManager, StateWrites
from app.main import create_app
from app.schemas.agent_io import (
    CharacterActionOutput,
    PickActorOutput,
    RefereeOutput,
    RefereeStateDiff,
)
from app.schemas.api import (
    CreateCharacterRequest,
    CreateSceneRequest,
)
from app.schemas.character import (
    Bottleneck,
    CharacterStatus,
    CognitiveCard,
    EvolvingProfile,
    ImmutableCore,
    Progression,
    Relationship,
)
from app.schemas.scene import HiddenOpportunity, Scene
from app.schemas.world import TickingClock, World
from app.services.errors import InvalidOperationError, ReadOnlyTemplateError
from app.services.runtime import build_services
from tests.fakes import FakeGateway


def _new_world_payload(title: str = "霜城暗影") -> dict[str, Any]:
    return {
        "meta": {
            "title": title,
            "tone": "冷峻克制、现实主义",
            "theme": "围城之夜的背叛与自救",
        },
        "world_rules": "无超自然力量，凭线索、体力与权谋博弈。",
        "clock": {"current_day": 1, "time_desc": "第1天 亥时"},
        "macro_state": {
            "factions": {
                "守城府": "封锁城门并清查城内细作。",
                "商会同盟": "掌握粮仓钥匙，暗中观望局势。",
            },
            "public_rumors": [
                {
                    "id": "rumor_new_1",
                    "content": "城北粮仓今夜失火，守城府已全城戒严。",
                    "created_day": 1,
                    "expires_day": 15,
                }
            ],
        },
    }


def _new_character_payload(
    *,
    char_id: str | None = None,
    name: str = "谢无妄",
    relationships: dict[str, Any] | None = None,
    memory: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "id": char_id,
        "location": "城南旧茶肆",
        "status": {"hp": "健康", "alive": True, "debuffs": []},
        "inventory": ["铜制袖箭"],
        "immutable_core": {
            "name": name,
            "origin": "没落驿卒之子，熟悉边城暗巷与信使路线",
            "core_obsession": "绝不替任何大人物白白送命",
        },
        "evolving_profile": {
            "identity": "情报掮客",
            "temperament": "警惕多疑、擅长察言观色",
            "abilities": ["暗巷潜行", "笔迹辨伪"],
            "traits": [],
        },
        "progression": {
            "tier": "市井老手",
            "exp_progress": 30,
            "bottleneck": {"locked": False, "requirement": "拿下关键底牌"},
        },
        "cognitive_card": {
            "subjective_worldview": "消息比金子值钱，谁先漏底谁先死。",
            "current_goal": "在宵禁结束前脱手手中的密信抄本",
        },
        "relationships": relationships or {},
        "private_memory": memory if memory is not None else ["【第1天】夜雨封城。"],
    }


def _make_app(state: StateManager, gateway: FakeGateway | None = None) -> Any:
    services = build_services(
        state=state,
        gateway=gateway or FakeGateway({}),
    )
    app = create_app()
    app.state.services = services
    return app, services


# ------------------------------------------------------------------ 角色 CRUD
async def test_character_create_and_delete_lifecycle(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    app, services = _make_app(temp_state)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        # 1. 自动生成 ID 新建角色，并建立对已有角色的关系
        created = await client.post(
            "/api/characters",
            json=_new_character_payload(
                relationships={
                    "char_lin": {"trust": -20, "impression": "城府极深的散修"}
                }
            ),
        )
        assert created.status_code == 201
        char_data = created.json()
        new_id = char_data["id"]
        assert new_id.startswith("char_")

        # 2. 自定义 ID 重复返回 409
        dup = await client.post(
            "/api/characters",
            json=_new_character_payload(char_id="char_lin"),
        )
        assert dup.status_code == 409

        # 3. 关系指向不存在角色返回 422
        bad_rel = await client.post(
            "/api/characters",
            json=_new_character_payload(
                relationships={
                    "char_ghost": {"trust": 10, "impression": "不存在的人"}
                }
            ),
        )
        assert bad_rel.status_code == 422

        # 4. 让 char_lin 反向建立对新角色的关系，用于测试删除清理
        patch_resp = await client.patch(
            "/api/characters/char_lin",
            json={
                "relationships": {
                    new_id: {"trust": 15, "impression": "值得利用的情报贩子"}
                }
            },
        )
        assert patch_resp.status_code == 200
        assert new_id in services.state.load_character("char_lin").relationships

        # 5. 保存含秘密的场景：试图创建带秘密词或他人内心的角色必须被 422 拦截
        temp_state.save_scene(scene)
        leaked_secret = await client.post(
            "/api/characters",
            json=_new_character_payload(
                name="泄密者",
                memory=["我早就知道筑基丹涂了散功毒。"],
            ),
        )
        assert leaked_secret.status_code == 422

        leaked_thought = await client.post(
            "/api/characters",
            json=_new_character_payload(
                name="读心者",
                memory=["赵无极的秘密心里话：先稳住二人，再逐个除掉。"],
            ),
        )
        assert leaked_thought.status_code == 422

        # 6. 删除正在 ACTIVE 场景中的角色返回 409
        active_del = await client.delete("/api/characters/char_lin")
        assert active_del.status_code == 409

        # 7. 删除不存在的角色返回 404
        missing_del = await client.delete("/api/characters/char_missing")
        assert missing_del.status_code == 404

        # 8. 删除不在 ACTIVE 场景中的新角色：文件消失 + char_lin 关系同步清理
        deleted = await client.delete(f"/api/characters/{new_id}")
        assert deleted.status_code == 200
        body = deleted.json()
        assert body["deleted"] is True
        assert body["character_id"] == new_id
        assert not services.state.character_path(new_id).exists()
        assert (
            new_id not in services.state.load_character("char_lin").relationships
        )

        # 9. 时光机可回滚恢复被物理删除的角色
        commits = services.history.list_commits(10)
        delete_idx = next(
            idx
            for idx, item in enumerate(commits)
            if item.operation == "delete_character"
        )
        before_delete_sha = commits[delete_idx + 1].sha
        services.history.restore(before_delete_sha)
        assert services.state.character_path(new_id).exists()


def test_state_manager_transactional_delete_rollback(
    temp_state: StateManager,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """事务同时写角色与删角色时若中途失败，原角色文件必须自动回滚恢复。"""
    lin = temp_state.load_character("char_lin")
    su_path = temp_state.character_path("char_su")
    assert su_path.exists()
    original_lin_location = lin.location
    lin.location = "异常中断地点"

    original_write_manifest = temp_state._write_manifest
    call_count = 0

    def fail_on_commit_marker(tx_dir: Path, manifest: Any) -> None:
        nonlocal call_count
        call_count += 1
        if call_count == 2:
            raise OSError("模拟提交标记写入前崩溃")
        original_write_manifest(tx_dir, manifest)

    monkeypatch.setattr(temp_state, "_write_manifest", fail_on_commit_marker)

    with pytest.raises(OSError, match="模拟提交标记写入前崩溃"):
        temp_state.commit(
            StateWrites(
                characters=[lin],
                delete_character_ids=["char_su"],
            )
        )

    assert su_path.exists()
    assert temp_state.load_character("char_lin").location == original_lin_location


# ------------------------------------------------------------------ 重置世界
async def test_reset_world_guards_and_full_reset(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    app, services = _make_app(temp_state)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        # confirm=false 返回 422
        unconfirmed = await client.post(
            "/api/world/reset",
            json={"world": _new_world_payload(), "confirm": False},
        )
        assert unconfirmed.status_code == 422

        # 存在 ACTIVE 场景返回 409
        temp_state.save_scene(scene)
        blocked = await client.post(
            "/api/world/reset",
            json={"world": _new_world_payload(), "confirm": True},
        )
        assert blocked.status_code == 409

        # 结算后允许重置
        settled = scene.model_copy(update={"status": "SETTLED"})
        temp_state.save_scene(settled)
        ok = await client.post(
            "/api/world/reset",
            json={
                "world": _new_world_payload("霜城暗影"),
                "confirm": True,
                "clear_characters": True,
                "clear_lorebook": True,
                "clear_presets": True,
            },
        )
        assert ok.status_code == 200
        overview = ok.json()
        assert overview["world"]["meta"]["title"] == "霜城暗影"
        assert overview["characters"] == []
        assert overview["scenes"] == []
        assert overview["scene_presets"] == []
        assert any(
            path.name.startswith("reset_world_")
            for path in services.state.backups_dir.iterdir()
        )


# ------------------------------------------------------------------ AI 辅助创世
async def test_assist_character_strict_isolation_and_sanitization(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    """负向测试：assist_character Prompt 绝不含秘密/他人内心，输出强制清洗。"""
    temp_state.save_scene(scene)

    draft_char = CreateCharacterRequest(
        id="char_zhao",  # 与现存冲突，应被清洗为 None
        location="秘境入口",
        status=CharacterStatus(hp="健康", alive=False, debuffs=[]),
        inventory=["药囊"],
        immutable_core=ImmutableCore(
            name="陆沉",
            origin="边城猎户出身",
            core_obsession="活下去并替妹妹讨回公道",
        ),
        evolving_profile=EvolvingProfile(
            identity="雇佣斥候",
            temperament="沉默寡言、警觉敏锐",
            abilities=["追踪辨迹"],
            traits=[],
        ),
        progression=Progression(
            tier="炼气七层",
            exp_progress=20,
            bottleneck=Bottleneck(locked=False, requirement="寻得灵药"),
        ),
        cognitive_card=CognitiveCard(
            subjective_worldview="大宗门的话一句都不能信。",
            current_goal="找机会脱身",
        ),
        relationships={
            "char_lin": Relationship(trust=10, impression="同为底层散修"),
            "char_unknown": Relationship(trust=-50, impression="无效 ID"),
        },
        private_memory=["【第1天】听闻落日山脉异象频发。"],
        revealed_phrases=["养蛊场"],  # AI 草稿企图自我授权，必须被清空
    )

    gateway = FakeGateway({CreateCharacterRequest: draft_char})
    app, services = _make_app(temp_state, gateway)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        response = await client.post(
            "/api/assist/character",
            json={
                "concept": "熟悉山林追踪的散修斥候",
                "role_hint": "搅局者",
                "include_relationships": True,
            },
        )
        assert response.status_code == 200
        body = response.json()
        result_char = body["character"]
        # 冲突 ID 清洗为 None、alive 强制 True、未知关系剔除、revealed_phrases 清空
        assert result_char["id"] is None
        assert result_char["status"]["alive"] is True
        assert list(result_char["relationships"].keys()) == ["char_lin"]
        assert result_char["revealed_phrases"] == []
        assert body["usage"]["calls"] == 1

    # 断言发往 LLM 的 Prompt 绝不包含任何秘密、隐藏机缘或他人内心
    prompt_text = gateway.calls_for(CreateCharacterRequest)[0].joined
    for forbidden in (
        "养蛊场",
        "散功毒",
        "传送阵",
        "残缺剑意石碑",
        "赵无极的秘密心里话",
        "袖中蚀骨粉只剩最后一撮",
    ):
        assert forbidden not in prompt_text
    # 不会污染磁盘角色
    assert len(services.state.list_characters()) == 3


async def test_assist_scene_retries_on_secret_leak_and_normalizes(
    temp_state: StateManager,
) -> None:
    """AI 场景草稿若公开字段泄露自身秘密词，会自动重试一次；修正后通过。"""
    leaking_draft = CreateSceneRequest(
        mode="DUNGEON",
        location="暗阁",
        participants=["char_lin", "char_su"],
        initial_conflict="桌上的玉佩藏着血煞机关，二人同时伸手。",
        override_rules="出口已封锁。",
        hidden_truth="玉佩内部是血煞机关。",
        secret_keywords=["血煞机关"],
        local_state={"环境": "烛火微弱"},
        ticking_clocks=[
            TickingClock(id="clk_1", name="封阁", remaining_hours=12)
        ],
        hidden_opportunities=[
            HiddenOpportunity(
                id="opp_1",
                name="旧剑谱",
                trigger_condition="翻查暗格",
                reward="领悟剑招",
            )
        ],
    )
    safe_draft = leaking_draft.model_copy(
        update={
            "initial_conflict": "桌上的暗红玉佩泛着微光，二人同时伸手。",
        }
    )

    gateway = FakeGateway({CreateSceneRequest: [leaking_draft, safe_draft]})
    app, _ = _make_app(temp_state, gateway)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        response = await client.post(
            "/api/assist/scene",
            json={
                "concept": "争夺暗阁里的神秘玉佩",
                "mode": "DUNGEON",
                "participant_ids": ["char_lin", "char_su"],
            },
        )
        assert response.status_code == 200
        assert len(gateway.calls_for(CreateSceneRequest)) == 2
        assert "血煞机关" not in response.json()["scene"]["initial_conflict"]


async def test_end_to_end_scratch_genesis_flow(temp_state: StateManager) -> None:
    """M12 DoD 完整闭环：AI 创世界 → 重置 → AI 起草并新建 3 角色 → AI 企划并开演。"""
    world_draft = World.model_validate(_new_world_payload("白雾港"))
    char_drafts = [
        CreateCharacterRequest.model_validate(
            _new_character_payload(char_id="char_a", name="甲角色")
        ),
        CreateCharacterRequest.model_validate(
            _new_character_payload(char_id="char_b", name="乙角色")
        ),
        CreateCharacterRequest.model_validate(
            _new_character_payload(char_id="char_c", name="丙角色")
        ),
    ]
    scene_draft = CreateSceneRequest(
        mode="DUNGEON",
        location="旧灯塔顶层",
        participants=["char_a", "char_b", "char_c"],
        initial_conflict="风暴夜灯塔停电，三人同时盯上桌上上锁的铁盒。",
        override_rules="潮水涨满，退路中断。",
        hidden_truth="铁盒里是空的，真钥匙藏在油灯底座。",
        secret_keywords=["油灯底座"],
        local_state={"环境": "风雨拍打玻璃"},
        ticking_clocks=[
            TickingClock(id="clk_tide", name="涨潮封路", remaining_hours=8)
        ],
        hidden_opportunities=[
            HiddenOpportunity(
                id="opp_1",
                name="旧航海图",
                trigger_condition="拧开油灯底座检查",
                reward="找到隐藏退路",
            )
        ],
    )
    gateway = FakeGateway(
        {
            World: world_draft,
            CreateCharacterRequest: list(char_drafts),
            CreateSceneRequest: scene_draft,
            PickActorOutput: PickActorOutput(actor_id="char_a"),
            CharacterActionOutput: CharacterActionOutput(
                thought="先试探另外两人是否知道铁盒里有什么。",
                action_intent="缓步走到桌边打量铁盒锁孔",
                speech="铁盒上着锁，各位谁带了钥匙？",
            ),
            RefereeOutput: RefereeOutput(
                referee_result="甲角色走近桌边观察铁盒，锁孔锈迹斑斑。",
                state_diff=RefereeStateDiff(),
                triggered_opportunity_id=None,
            ),
        }
    )
    app, _ = _make_app(temp_state, gateway)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        # 1. AI 生成世界草稿并重置为全新世界
        w_resp = await client.post(
            "/api/assist/world",
            json={"premise": "大雾封锁的百年港口孤岛"},
        )
        assert w_resp.status_code == 200
        reset_resp = await client.post(
            "/api/world/reset",
            json={"world": w_resp.json()["world"], "confirm": True},
        )
        assert reset_resp.status_code == 200
        assert reset_resp.json()["characters"] == []

        # 2. AI 起草并逐个创建 3 名原创角色
        created_ids: list[str] = []
        for idx in range(3):
            c_draft = await client.post(
                "/api/assist/character",
                json={"concept": f"原创角色 {idx + 1}"},
            )
            assert c_draft.status_code == 200
            c_save = await client.post(
                "/api/characters",
                json=c_draft.json()["character"],
            )
            assert c_save.status_code == 201
            created_ids.append(c_save.json()["id"])
        assert created_ids == ["char_a", "char_b", "char_c"]

        # 3. AI 企划并开演原创副本
        s_draft = await client.post(
            "/api/assist/scene",
            json={
                "concept": "风暴夜争夺灯塔铁盒",
                "mode": "DUNGEON",
                "participant_ids": created_ids,
            },
        )
        assert s_draft.status_code == 200
        s_save = await client.post("/api/scenes", json=s_draft.json()["scene"])
        assert s_save.status_code == 201
        scene_id = s_save.json()["scene_id"]

        # 4. 推进 1 轮演戏
        turn_resp = await client.post(f"/api/scenes/{scene_id}/next_turn")
        assert turn_resp.status_code == 200
        assert turn_resp.json()["event"]["actor_id"] == "char_a"


# ------------------------------------------------------------ 预设与多内置剧本
async def test_all_builtin_templates_are_valid_readonly_and_activatable(
    temp_state: StateManager,
) -> None:
    app, services = _make_app(temp_state)
    summaries = services.templates.list_templates()
    ids = [item.id for item in summaries]
    assert ids[0] == "initial"
    assert {"initial", "court_intrigue", "fog_manor"}.issubset(set(ids))

    for builtin_id in ("initial", "court_intrigue", "fog_manor"):
        summary = next(item for item in summaries if item.id == builtin_id)
        assert summary.builtin is True
        assert summary.character_count >= 3
        with pytest.raises(ReadOnlyTemplateError):
            services.templates.delete(builtin_id)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        # 激活《雪夜金殿》与《雾港孤宅》，确认推荐预设随模板加载
        for tpl_id, expected_title in (
            ("court_intrigue", "雪夜金殿"),
            ("fog_manor", "雾港孤宅"),
            ("initial", "落日残碑"),
        ):
            activated = await client.post(
                f"/api/templates/{tpl_id}/activate",
                json={"confirm": True},
            )
            assert activated.status_code == 200
            overview = activated.json()
            assert overview["world"]["meta"]["title"] == expected_title
            assert len(overview["scene_presets"]) >= 1

        # PUT /api/scenes/presets 拦截泄露秘密词的预设
        bad_preset = {
            "presets": [
                {
                    "id": "preset_leak",
                    "name": "非法泄露预设",
                    "description": "",
                    "mode": "DUNGEON",
                    "location": "养蛊场入口",
                    "participant_ids": ["char_lin", "char_su"],
                    "initial_conflict": "二人相遇。",
                    "hidden_truth": "这里是养蛊场。",
                    "secret_keywords": ["养蛊场"],
                }
            ]
        }
        rejected = await client.put("/api/scenes/presets", json=bad_preset)
        assert rejected.status_code == 422


def test_assist_prompts_preview_and_forbid_secret_variables(
    temp_state: StateManager,
) -> None:
    _, services = _make_app(temp_state)
    for name in ("assist_world.j2", "assist_character.j2", "assist_scene.j2"):
        preview = services.prompts.preview(name)
        assert preview.warnings == []
        assert preview.rendered

    # assist_character.j2 禁止引用隐藏真相变量
    with pytest.raises(InvalidOperationError, match="隐藏变量"):
        services.prompts.validate(
            "assist_character.j2",
            "immutable_core evolving_profile cognitive_card {{ hidden_truth }}",
        )
