"""V2.0 Milestone 21（分级世界模拟、提案队列与 L4 群演）端到端测试。"""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.config import FIXTURES_DIR, SCHEMA_VERSION, Settings
from app.core.state_manager import StateManager, StateWrites
from app.main import create_app
from app.schemas.agenda import Agenda, AgendaStep
from app.schemas.agent_io import (
    AftermathSummaryOutput,
    CharacterActionOutput,
    EvolutionProposal,
    EvolvingProfile,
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
    ImmutableCore,
    Progression,
    Relationship,
)
from app.schemas.entities import (
    Faction,
    FactionMember,
    FactionStrength,
    Item,
    Location,
    PowerSystem,
    Realm,
    RealmStage,
)
from app.schemas.events import EventChunk, MemoryRef, WorldEvent
from app.schemas.knowledge import Acquaintance, Fact, Persona
from app.schemas.manifest import DataManifest
from app.schemas.scene import Scene, SceneEvent
from app.schemas.sim import (
    CharacterSimBatchOutput,
    CharacterSimItemOutput,
    FactionMembershipProposalDraft,
    FactionRelationProposalDraft,
    FactionSimBatchOutput,
    FactionSimItemOutput,
    SimProposalDraft,
)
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


def _make_char(
    char_id: str,
    name: str,
    *,
    tier_level: str = "major",
    location_id: str | None = None,
    location_name: str = "黑岩城",
    alive: bool = True,
    hp: str = "健康",
    debuffs: list[str] | None = None,
    faction_ids: list[str] | None = None,
) -> Character:
    return Character(
        id=char_id,
        tier_level=tier_level,  # type: ignore[arg-type]
        location=location_name,
        location_id=location_id,
        faction_ids=faction_ids or [],
        status=CharacterStatus(
            hp=hp,
            alive=alive,
            debuffs=debuffs or [],
        ),
        inventory=[],
        immutable_core=ImmutableCore(
            name=name,
            origin=f"{location_name}出身",
            core_obsession="追寻大道",
        ),
        evolving_profile=EvolvingProfile(
            identity="修士",
            temperament="沉稳",
            abilities=["御剑"],
            traits=[],
        ),
        progression=Progression(
            tier="斗师·一星",
            exp_progress=20,
            bottleneck=Bottleneck(locked=False, requirement="临战突破"),
        ),
        cognitive_card=CognitiveCard(
            subjective_worldview="实力为尊。",
            current_goal="提升修为。",
        ),
    )


def _seed_power_system(state: StateManager) -> PowerSystem:
    ps = PowerSystem(
        name="斗气大陆",
        realms=[
            Realm(
                id="realm_dou_shi",
                name="斗师",
                order=0,
                stages=[RealmStage(name="一星"), RealmStage(name="二星")],
            ),
            Realm(
                id="realm_da_dou_shi",
                name="大斗师",
                order=1,
                stages=[RealmStage(name="一星")],
            ),
        ],
        cross_realm_rule="高阶压制低阶。",
    )
    state.commit(StateWrites(power_system=ps))
    return ps


# ---------------------------------------------------------------------------
# 1. LOD 分级、预算裁剪、L2 合并与 usage 记账
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_timeskip_budget_preview_and_l1_degradation_and_l2_merge(
    temp_state: StateManager,
) -> None:
    loc = Location(
        id="loc_city",
        name="云岚城",
        kind="city",
        description="帝国繁华之都。",
    )
    factions = [
        Faction(
            id=f"fac_{i}",
            name=f"势力{i}",
            description=f"第{i}大势力",
            hq_location_id="loc_city",
            strength=FactionStrength(size_level=min(5, i)),
        )
        for i in range(1, 7)
    ]
    extra_chars: list[Character] = []
    for i in range(1, 9):
        tier = "protagonist" if i == 1 else ("major" if i <= 7 else "minor")
        c = _make_char(
            f"char_m{i}",
            f"测试侠{i}",
            tier_level=tier,
            location_id="loc_city",
            location_name="云岚城",
        )
        extra_chars.append(c)

    # 制造一次事件让 char_m7 近期活跃度高于 char_m2
    recent_evt = WorldEvent(
        id="evt_recent_m7",
        day=1,
        kind="sim_step",
        summary="测试侠7刚刚出关。",
        location_id="loc_city",
        participant_ids=["char_m7"],
        entity_tags=["char_m7"],
    )
    extra_chars[6].memories.append(
        MemoryRef(event_id="evt_recent_m7", note="刚刚出关")
    )
    chunk = temp_state.list_event_chunks()
    assert chunk == []

    temp_state.commit(
        StateWrites(
            locations=[loc],
            factions=factions[:3],
            characters=extra_chars,
            event_chunks=[EventChunk(chunk_index=1, events=[recent_evt])],
        )
    )

    def on_fac(messages: list[dict[str, str]]) -> FactionSimBatchOutput:
        text = messages[0]["content"]
        items = []
        for fac in factions[:3]:
            if fac.id in text:
                items.append(
                    FactionSimItemOutput(
                        faction_id=fac.id,
                        summary=f"{fac.name}整顿门规。",
                    )
                )
        return FactionSimBatchOutput(results=items)

    def on_char(messages: list[dict[str, str]]) -> CharacterSimBatchOutput:
        text = messages[0]["content"]
        items = []
        for c in extra_chars:
            if c.id in text:
                items.append(
                    CharacterSimItemOutput(
                        character_id=c.id,
                        brief=f"{c.immutable_core.name}专心吐纳修行。",
                    )
                )
        return CharacterSimBatchOutput(results=items)

    services, gateway, client = _services_and_client(
        temp_state,
        {
            FactionSimBatchOutput: on_fac,
            CharacterSimBatchOutput: on_char,
        },
    )
    del services

    async with client:
        # 共有 3 势力（1 批 L2）+ 初始 3 名 major + 7 名新建 L1（共 10 名 L1）。
        # max_calls=2 => L2 占 1 批，L1 最多 1 批（6 人），因此 4 名 L1 必须降级为 L3！
        preview_res = await client.post(
            "/api/world/sim/preview",
            json={"days": 30, "max_calls": 2},
        )
        assert preview_res.status_code == 200, preview_res.text
        preview = preview_res.json()
        assert preview["within_budget"] is True
        assert preview["estimated_calls"] == 2
        assert len(preview["l2_batches"]) == 1
        assert len(preview["l1_batches"]) == 1
        assert len(preview["l1_batches"][0]) == 6
        assert len(preview["degraded_character_ids"]) == 4
        # protagonist char_m1 和高活跃 char_m7 必须保留在 L1 批次
        assert "char_m1" in preview["l1_batches"][0]
        assert "char_m7" in preview["l1_batches"][0]

        sim_res = await client.post(
            "/api/world/sim/timeskip",
            json={"days": 30, "max_calls": 2},
        )
        assert sim_res.status_code == 200, sim_res.text
        sim_data = sim_res.json()
        assert sim_data["sim_stats"]["actual_calls"] == 2
        assert sim_data["sim_stats"]["budget_max_calls"] == 2
        assert len(sim_data["sim_stats"]["l1_simulated_ids"]) == 6
        assert len(sim_data["sim_stats"]["degraded_character_ids"]) == 4
        assert len(gateway.calls) == 2
        assert all(
            c.kwargs.get("operation") == "timeskip_sim" for c in gateway.calls
        )

        # 验证 usage 账本记录 operation="timeskip_sim"
        usage_res = await client.get("/api/usage?group_by=operation")
        assert usage_res.status_code == 200
        assert "timeskip_sim" in usage_res.json()["groups"]

        # 若新增到 6 个势力但预算仅 max_calls=1：全部 L1 降级，L2 合并为 1 批
        temp_state.commit(StateWrites(factions=factions[3:]))
        tight = await client.post(
            "/api/world/sim/preview",
            json={"days": 7, "max_calls": 1},
        )
        assert tight.status_code == 200
        tight_data = tight.json()
        assert tight_data["within_budget"] is True
        assert tight_data["estimated_calls"] == 1
        assert len(tight_data["l2_batches"]) == 1
        assert len(tight_data["l2_batches"][0]) == 6
        assert tight_data["l1_batches"] == []


# ---------------------------------------------------------------------------
# 2. 确定性阶段：时钟、传闻过期、轻伤恢复（绝不复活死者）与多跳位移
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_timeskip_deterministic_stage_healing_travel_and_no_resurrection(
    temp_state: StateManager,
) -> None:
    loc_a = Location(
        id="loc_a",
        name="青山镇",
        kind="city",
        description="山脚小镇。",
        adjacent={"loc_b": 3},
    )
    loc_b = Location(
        id="loc_b",
        name="落日谷口",
        kind="site",
        description="山谷入口。",
        adjacent={"loc_c": 4},
    )
    loc_c = Location(
        id="loc_c",
        name="古修遗迹",
        kind="site",
        description="深处遗迹。",
    )
    lin = temp_state.load_character("char_lin").model_copy(
        update={
            "location": "青山镇",
            "location_id": "loc_a",
            "agenda": Agenda(
                long_term_goal="赶赴古修遗迹寻宝",
                current_plan=[AgendaStep(description="经落日谷口前往遗迹")],
                location_intent_id="loc_c",
            ),
        }
    )
    zhao = temp_state.load_character("char_zhao").model_copy(
        update={
            "location": "青山镇",
            "location_id": "loc_a",
            "status": CharacterStatus(
                hp="轻伤",
                alive=True,
                debuffs=["轻伤", "蚀骨余毒"],
            ),
        }
    )
    su = temp_state.load_character("char_su").model_copy(
        update={
            "location": "青山镇",
            "location_id": "loc_a",
            "status": CharacterStatus(hp="重伤", alive=True, debuffs=["断骨"]),
        }
    )
    dead = _make_char(
        "char_dead",
        "已逝前辈",
        tier_level="minor",
        location_id="loc_a",
        location_name="青山镇",
        alive=False,
        hp="陨落",
    )
    temp_state.commit(
        StateWrites(
            locations=[loc_a, loc_b, loc_c],
            characters=[lin, zhao, su, dead],
        )
    )

    services, _gw, client = _services_and_client(
        temp_state,
        {
            FactionSimBatchOutput: FactionSimBatchOutput(results=[]),
            CharacterSimBatchOutput: CharacterSimBatchOutput(results=[]),
        },
    )
    del services

    async with client:
        # 快进 4 天：loc_a->loc_b 需 3 天，剩余 1 天不足 loc_b->loc_c(4 天)
        r1 = await client.post("/api/world/sim/timeskip", json={"days": 4})
        assert r1.status_code == 200, r1.text

        lin_after_4 = temp_state.load_character("char_lin")
        assert lin_after_4.location_id == "loc_b"
        assert lin_after_4.location == "落日谷口"
        assert lin_after_4.agenda is not None
        assert lin_after_4.agenda.location_intent_id == "loc_c"
        assert lin_after_4.agenda.travel_days_progress == 1

        # 轻伤恢复，保留非轻伤 debuff；重伤不自动恢复；死者不复活且不参与简报
        zhao_after = temp_state.load_character("char_zhao")
        assert zhao_after.status.hp == "健康"
        assert zhao_after.status.debuffs == ["蚀骨余毒"]

        su_after = temp_state.load_character("char_su")
        assert su_after.status.hp == "重伤"

        dead_after = temp_state.load_character("char_dead")
        assert dead_after.status.alive is False
        assert dead_after.status.hp == "陨落"
        assert all(
            b["character_id"] != "char_dead"
            for b in r1.json()["timeline_entry"]["briefs"]
        )

        # 再快进 3 天：累计 1+3=4 天，抵达 loc_c 并清空移动意图
        r2 = await client.post("/api/world/sim/timeskip", json={"days": 3})
        assert r2.status_code == 200, r2.text
        lin_after_7 = temp_state.load_character("char_lin")
        assert lin_after_7.location_id == "loc_c"
        assert lin_after_7.location == "古修遗迹"
        assert lin_after_7.agenda is not None
        assert lin_after_7.agenda.location_intent_id is None
        assert lin_after_7.agenda.travel_days_progress == 0


# ---------------------------------------------------------------------------
# 3. 确定性冲突检测与一键开台
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_conflict_detection_generates_actionable_hooks_and_one_click_scene(
    temp_state: StateManager,
) -> None:
    loc = Location(
        id="loc_valley",
        name="陨落古谷",
        kind="site",
        description="异宝出世之地。",
        danger_level=4,
    )
    fac_a = Faction(
        id="fac_yun",
        name="云岚宗",
        description="帝国名门",
        hq_location_id="loc_valley",
        members=[FactionMember(character_id="char_lin", rank="少宗主")],
        relations={"fac_sha": "hostile"},
    )
    fac_b = Faction(
        id="fac_sha",
        name="血煞门",
        description="西北邪派",
        hq_location_id="loc_valley",
        members=[FactionMember(character_id="char_zhao", rank="执事")],
        relations={"fac_yun": "hostile"},
    )
    flame = Item(
        id="item_flame",
        name="青莲地心火",
        kind="flame",
        unique=True,
        location_id="loc_valley",
        public_description="天地异火之一。",
    )
    lin = temp_state.load_character("char_lin").model_copy(
        update={
            "location": "陨落古谷",
            "location_id": "loc_valley",
            "faction_ids": ["fac_yun"],
            "relationships": {
                "char_zhao": Relationship(trust=-50, impression="死敌")
            },
        }
    )
    zhao = temp_state.load_character("char_zhao").model_copy(
        update={
            "location": "陨落古谷",
            "location_id": "loc_valley",
            "faction_ids": ["fac_sha"],
        }
    )
    temp_state.commit(
        StateWrites(
            locations=[loc],
            factions=[fac_a, fac_b],
            items=[flame],
            characters=[lin, zhao],
        )
    )

    services, _gw, client = _services_and_client(
        temp_state,
        {
            FactionSimBatchOutput: FactionSimBatchOutput(results=[]),
            CharacterSimBatchOutput: CharacterSimBatchOutput(
                results=[
                    CharacterSimItemOutput(
                        character_id="char_lin",
                        brief="暗中追踪青莲地心火波动。",
                        target_item_id="item_flame",
                    ),
                    CharacterSimItemOutput(
                        character_id="char_zhao",
                        brief="封锁谷口搜寻青莲地心火。",
                        target_item_id="item_flame",
                    ),
                ]
            ),
        },
    )
    del services

    async with client:
        res = await client.post("/api/world/sim/timeskip", json={"days": 7})
        assert res.status_code == 200, res.text
        hooks = res.json()["conflict_hooks"]
        kinds = {h["kind"] for h in hooks}
        assert kinds == {
            "unique_item_contest",
            "hostile_factions",
            "co_location",
        }

        top_hook = hooks[0]
        assert top_hook["kind"] == "unique_item_contest"
        # 用钩子一键开台验证可直接创建场景
        scene_res = await client.post(
            "/api/scenes",
            json={
                "mode": "DUNGEON",
                "location": top_hook["location_name"],
                "location_id": top_hook["location_id"],
                "participants": top_hook["participant_ids"],
                "initial_conflict": top_hook["initial_conflict"],
                "hidden_truth": top_hook["suggested_hidden_truth"],
            },
        )
        assert scene_res.status_code == 201, scene_res.text


# ---------------------------------------------------------------------------
# 4. 全部 7 类高影响提案入队、审批落盘、驳回与模板导出过滤
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_high_impact_outputs_only_create_proposals_and_resolve_lifecycle(
    temp_state: StateManager,
) -> None:
    _seed_power_system(temp_state)
    loc = Location(
        id="loc_market",
        name="黑岩坊市",
        kind="city",
        description="三教九流聚集的交易地。",
    )
    fac_a = Faction(
        id="fac_qing",
        name="青云门",
        description="正道大派",
        hq_location_id="loc_market",
        members=[FactionMember(character_id="char_lin", rank="外门弟子")],
    )
    fac_b = Faction(
        id="fac_mo",
        name="幽冥教",
        description="隐秘教派",
        hq_location_id="loc_market",
    )
    sword = Item(
        id="item_sword",
        name="玄铁重剑",
        kind="artifact",
        unique=True,
        holder_character_id="char_zhao",
        public_description="沉重非凡的古剑。",
    )
    secret_fact = Fact(
        id="fact_ruin",
        content="黑岩坊市地下埋着远古剑冢。",
        subject_ids=["loc_market"],
        secrecy="secret",
        known_by=[],
    )
    lin = temp_state.load_character("char_lin").model_copy(
        update={
            "location": "黑岩坊市",
            "location_id": "loc_market",
            "faction_ids": ["fac_qing"],
            "progression": Progression(
                tier="斗师·一星",
                realm_id="realm_dou_shi",
                stage_index=0,
                exp_progress=95,
                bottleneck=Bottleneck(locked=False, requirement="临阵破境"),
            ),
        }
    )
    zhao = temp_state.load_character("char_zhao").model_copy(
        update={
            "location": "黑岩坊市",
            "location_id": "loc_market",
            "item_ids": ["item_sword"],
        }
    )
    su = temp_state.load_character("char_su").model_copy(
        update={"location": "黑岩坊市", "location_id": "loc_market"}
    )
    temp_state.commit(
        StateWrites(
            locations=[loc],
            factions=[fac_a, fac_b],
            items=[sword],
            facts=[secret_fact],
            characters=[lin, zhao, su],
        )
    )

    def on_fac(messages: list[dict[str, str]]) -> FactionSimBatchOutput:
        text = messages[0]["content"]
        if "fac_qing" not in text:
            return FactionSimBatchOutput(results=[])
        return FactionSimBatchOutput(
            results=[
                FactionSimItemOutput(
                    faction_id="fac_qing",
                    summary="青云门与幽冥教摩擦升级，拟招揽苏晚入宗。",
                    relation_proposals=[
                        FactionRelationProposalDraft(
                            target_faction_id="fac_mo",
                            new_relation="hostile",
                            symmetric=True,
                            reason="争夺灵脉",
                        )
                    ],
                    membership_proposals=[
                        FactionMembershipProposalDraft(
                            action="join",
                            character_id="char_su",
                            rank="客卿",
                            public=True,
                            reason="苏晚精通医毒，可助宗门",
                        )
                    ],
                )
            ]
        )

    def on_char(_messages: list[dict[str, str]]) -> CharacterSimBatchOutput:
        return CharacterSimBatchOutput(
            results=[
                CharacterSimItemOutput(
                    character_id="char_lin",
                    brief="林渊连日苦修，与人交手险些夺得玄铁重剑。",
                    proposals=[
                        SimProposalDraft(
                            kind="item_transfer",
                            title="夺取玄铁重剑",
                            summary="林渊夺得玄铁重剑",
                            item_id="item_sword",
                            from_character_id="char_zhao",
                            to_character_id="char_lin",
                        ),
                        SimProposalDraft(
                            kind="breakthrough",
                            title="突破至大斗师",
                            summary="林渊积蓄圆满拟突破",
                            target_character_id="char_lin",
                            target_realm_id="realm_da_dou_shi",
                            target_stage_index=0,
                        ),
                        SimProposalDraft(
                            kind="publicize_fact",
                            title="公开剑冢秘闻",
                            summary="坊市剑冢异象人尽皆知",
                            fact_id="fact_ruin",
                        ),
                        SimProposalDraft(
                            kind="evolution",
                            title="林渊蜕变",
                            summary="心志如铁",
                            target_character_id="char_lin",
                            evolving_profile=EvolvingProfile(
                                identity="黑岩剑修",
                                temperament="冷冽果决",
                                abilities=["玄铁重剑诀"],
                                traits=["剑心通明"],
                            ),
                        ),
                    ],
                ),
                CharacterSimItemOutput(
                    character_id="char_zhao",
                    brief="赵无极在冲突中遭重创险些陨落。",
                    proposals=[
                        SimProposalDraft(
                            kind="death",
                            title="赵无极陨落",
                            summary="赵无极重伤不治",
                            reason="死斗力竭",
                            target_character_id="char_zhao",
                        )
                    ],
                ),
            ]
        )

    services, _gw, client = _services_and_client(
        temp_state,
        {
            FactionSimBatchOutput: on_fac,
            CharacterSimBatchOutput: on_char,
        },
    )
    del services

    async with client:
        sim_res = await client.post("/api/world/sim/timeskip", json={"days": 7})
        assert sim_res.status_code == 200, sim_res.text
        proposals = sim_res.json()["proposals"]
        kinds = {p["kind"] for p in proposals}
        assert kinds == {
            "faction_relation",
            "faction_membership",
            "item_transfer",
            "breakthrough",
            "publicize_fact",
            "evolution",
            "death",
        }

        # 快进刚结束时高影响变更绝对未自动落盘
        assert temp_state.load_character("char_zhao").status.alive is True
        assert temp_state.load_item("item_sword").holder_character_id == "char_zhao"
        assert (
            temp_state.load_character("char_lin").progression.realm_id
            == "realm_dou_shi"
        )
        assert temp_state.load_faction("fac_qing").relations == {}
        assert temp_state.load_fact("fact_ruin").secrecy == "secret"

        # 审批前模板导出包含 pending 提案
        pre_exp = await client.get("/api/templates/current/export")
        assert pre_exp.status_code == 200
        with zipfile.ZipFile(io.BytesIO(pre_exp.content)) as zf:
            assert any(
                "proposals/prop_" in n for n in zf.namelist()
            )

        # 逐一审批（除 death 驳回外，其余全部采纳）
        by_kind = {p["kind"]: p for p in proposals}
        for kind in (
            "faction_relation",
            "faction_membership",
            "item_transfer",
            "breakthrough",
            "publicize_fact",
            "evolution",
        ):
            r = await client.post(
                f"/api/proposals/{by_kind[kind]['id']}/resolve",
                json={"decision": "accept"},
            )
            assert r.status_code == 200, (kind, r.text)
            assert r.json()["proposal"]["status"] == "accepted"

        rej = await client.post(
            f"/api/proposals/{by_kind['death']['id']}/resolve",
            json={"decision": "reject", "resolution_note": "留作后续伏笔"},
        )
        assert rej.status_code == 200
        assert rej.json()["proposal"]["status"] == "rejected"

        # 重复审批必须 409
        dup = await client.post(
            f"/api/proposals/{by_kind['death']['id']}/resolve",
            json={"decision": "accept"},
        )
        assert dup.status_code == 409

        # 验证全部变更生效且派生缓存一致
        lin_now = temp_state.load_character("char_lin")
        zhao_now = temp_state.load_character("char_zhao")
        su_now = temp_state.load_character("char_su")
        assert zhao_now.status.alive is True
        assert temp_state.load_item("item_sword").holder_character_id == "char_lin"
        assert "item_sword" in lin_now.item_ids
        assert "item_sword" not in zhao_now.item_ids
        assert lin_now.progression.realm_id == "realm_da_dou_shi"
        assert lin_now.progression.tier == "大斗师·一星"
        assert lin_now.evolving_profile.identity == "黑岩剑修"
        assert "fac_qing" in su_now.faction_ids
        assert temp_state.load_faction("fac_qing").relations["fac_mo"] == "hostile"
        assert temp_state.load_faction("fac_mo").relations["fac_qing"] == "hostile"
        assert temp_state.load_fact("fact_ruin").secrecy == "public"

        # 验证模板导出不包含已处理（accepted / rejected）提案（docs/07 §5.1）
        exp = await client.get("/api/templates/current/export")
        assert exp.status_code == 200
        with zipfile.ZipFile(io.BytesIO(exp.content)) as zf:
            names = zf.namelist()
            assert not any("proposals/" in n for n in names), names


# ---------------------------------------------------------------------------
# 5. ADR-V17-05 观察者二次安检（批量输出防交叉泄密 + 议程不入他人演戏上下文）
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_batch_output_observer_secondary_security_blocks_cross_character_leak(
    temp_state: StateManager,
) -> None:
    loc = Location(
        id="loc_town",
        name="乌坦城",
        kind="city",
        description="边陲小城。",
    )
    xiao = Character(
        id="char_xiao",
        tier_level="major",
        location="乌坦城",
        location_id="loc_town",
        status=CharacterStatus(hp="健康", alive=True, debuffs=[]),
        immutable_core=ImmutableCore(
            name="萧炎",
            origin="萧家少爷",
            core_obsession="洗刷退婚之辱",
        ),
        evolving_profile=EvolvingProfile(
            identity="药师",
            temperament="冷静",
        ),
        progression=Progression(
            tier="斗师·一星",
            exp_progress=30,
            bottleneck=Bottleneck(locked=False, requirement="磨砺"),
        ),
        cognitive_card=CognitiveCard(
            subjective_worldview="隐姓埋名。",
            current_goal="寻找异火。",
        ),
        personas=[
            Persona(
                id="psn_xiao_true",
                display_name="萧炎",
                is_true_identity=True,
            ),
            Persona(
                id="psn_xiao_yan",
                display_name="岩枭",
                is_true_identity=False,
            ),
        ],
    )
    lin = temp_state.load_character("char_lin").model_copy(
        update={
            "location": "乌坦城",
            "location_id": "loc_town",
            "acquaintances": {
                "char_xiao": Acquaintance(
                    persona_id="psn_xiao_yan",
                    knows_true_identity=False,
                )
            },
        }
    )
    zhao = temp_state.load_character("char_zhao").model_copy(
        update={
            "location": "乌坦城",
            "location_id": "loc_town",
            "agenda": Agenda(
                long_term_goal="夜袭黑岩寺地窖夺取秘卷",
                current_plan=[AgendaStep(description="联络密探暗杀长老")],
            ),
        }
    )
    minor_char = _make_char(
        "char_minor1",
        "城门守卫",
        tier_level="minor",
        location_id="loc_town",
        location_name="乌坦城",
    )
    secret_fact = Fact(
        id="fact_hidden_traitor",
        content="落日宗大长老其实是血煞门暗桩",
        subject_ids=["char_zhao"],
        secrecy="secret",
        known_by=["char_zhao"],
        keywords=["血煞门暗桩"],
    )
    prior_scene = Scene(
        scene_id="scene_prior",
        mode="DUNGEON",
        status="SETTLED",
        location="乌坦城",
        location_id="loc_town",
        participants=["char_zhao", "char_su"],
        initial_conflict="密谈",
        events=[
            SceneEvent(
                turn=1,
                type="CHARACTER_TURN",
                actor_id="char_zhao",
                actor_name="赵无极",
                private_thought="我把绝密传国玉玺藏在城西枯井里。",
                action_intent="拱手",
                speech="各自散去吧。",
                referee_result="众人散去。",
            )
        ],
    )

    temp_state.commit(
        StateWrites(
            locations=[loc],
            characters=[lin, xiao, zhao, minor_char],
            facts=[secret_fact],
            scene=prior_scene,
        )
    )

    # 故意让批量模型在 char_lin 与 minor_char1 的输出里掺杂 4 种未授权信息
    def on_char(_m: list[dict[str, str]]) -> CharacterSimBatchOutput:
        return CharacterSimBatchOutput(
            results=[
                CharacterSimItemOutput(
                    character_id="char_lin",
                    brief="林渊听闻落日宗大长老其实是血煞门暗桩。",
                    memory_note="我记下岩枭的真名其实是萧炎。",
                    updated_goal="抢在赵无极前面去城西枯井取出传国玉玺，并破坏他夜袭黑岩寺地窖夺取秘卷。",
                    minor_character_notes={
                        "char_minor1": "城门守卫偷听到我把绝密传国玉玺藏在城西枯井里。"
                    },
                ),
                CharacterSimItemOutput(
                    character_id="char_xiao",
                    brief="岩枭低调炼药。",
                ),
                CharacterSimItemOutput(
                    character_id="char_zhao",
                    brief="赵无极暗中调兵。",
                ),
            ]
        )

    services, gw, client = _services_and_client(
        temp_state,
        {
            FactionSimBatchOutput: FactionSimBatchOutput(results=[]),
            CharacterSimBatchOutput: on_char,
            PickActorOutput: PickActorOutput(actor_id="char_lin"),
            CharacterActionOutput: CharacterActionOutput(
                thought="正常试探。",
                action_intent="拔剑戒备",
                speech="请赐教。",
            ),
            RefereeOutput: RefereeOutput(
                referee_result="双方对峙。",
                state_diff=RefereeStateDiff(),
            ),
        },
    )
    del services

    async with client:
        res = await client.post("/api/world/sim/timeskip", json={"days": 5})
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["sim_stats"]["filtered_output_count"] >= 4
        assert len(data["filtered_warnings"]) >= 4

        # 验证目标角色存档与可见事件中绝无泄露
        lin_after = temp_state.load_character("char_lin")
        lin_blob = json.dumps(
            {
                "memories": [m.model_dump() for m in lin_after.memories],
                "private_memory": lin_after.private_memory,
                "goal": lin_after.cognitive_card.current_goal,
            },
            ensure_ascii=False,
        )
        assert "血煞门暗桩" not in lin_blob
        assert "萧炎" not in lin_blob
        assert "城西枯井" not in lin_blob
        assert "黑岩寺地窖" not in lin_blob

        minor_after = temp_state.load_character("char_minor1")
        assert "城西枯井" not in "\n".join(minor_after.private_memory)

        # 命中秘密 Fact 时自动生成一条 publicize_fact 提案提醒作者
        pub_props = [
            p for p in data["proposals"] if p["kind"] == "publicize_fact"
        ]
        assert any(
            p["payload"].get("fact_id") == "fact_hidden_traitor"
            for p in pub_props
        )

        # 验证 Character.agenda（天道视角）绝不进入他人微观舞台演戏 Prompt
        sc_res = await client.post(
            "/api/scenes",
            json={
                "mode": "DUNGEON",
                "location": "乌坦城",
                "location_id": "loc_town",
                "participants": ["char_lin", "char_zhao"],
                "initial_conflict": "街头狭路相逢。",
            },
        )
        assert sc_res.status_code == 201
        scene_id = sc_res.json()["scene_id"]
        turn_res = await client.post(
            f"/api/scenes/{scene_id}/next_turn",
            json={"forced_actor_id": "char_lin"},
        )
        assert turn_res.status_code == 200
        act_call = gw.calls_for(CharacterActionOutput)[0]
        assert "夜袭黑岩寺地窖夺取秘卷" not in act_call.joined
        assert "联络密探暗杀长老" not in act_call.joined


# ---------------------------------------------------------------------------
# 6. 进行中场景阻塞快进（ADR-V20-01）
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_world_sim_blocks_when_active_scene_exists(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    temp_state.save_scene(scene)
    services, gw, client = _services_and_client(temp_state, {})
    del services

    async with client:
        prev = await client.post("/api/world/sim/preview", json={"days": 7})
        assert prev.status_code == 200
        assert prev.json()["blocked_reason"] is not None
        assert scene.scene_id in prev.json()["active_scene_ids"]
        assert set(prev.json()["l0_character_ids"]) == {
            "char_lin",
            "char_zhao",
            "char_su",
        }

        run = await client.post("/api/world/sim/timeskip", json={"days": 7})
        assert run.status_code == 409
        assert gw.calls == []


# ---------------------------------------------------------------------------
# 7. L4 群演按需生成与晋升生命周期
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_l4_extra_spawn_with_faction_and_promote_lifecycle(
    temp_state: StateManager,
) -> None:
    _seed_power_system(temp_state)
    loc = Location(
        id="loc_tavern",
        name="醉仙居",
        kind="building",
        description="人声鼎沸的酒楼。",
    )
    fac = Faction(
        id="fac_guild",
        name="万宝商会",
        description="遍布各城的商行",
        hq_location_id="loc_tavern",
    )
    temp_state.commit(StateWrites(locations=[loc], factions=[fac]))

    services, _gw, client = _services_and_client(temp_state, {})
    del services

    async with client:
        spawn_res = await client.post(
            "/api/characters/extras/spawn",
            json={
                "location_id": "loc_tavern",
                "faction_id": "fac_guild",
                "role_hint": "酒楼掌柜",
                "count": 2,
            },
        )
        assert spawn_res.status_code == 201, spawn_res.text
        spawned = spawn_res.json()["characters"]
        assert len(spawned) == 2
        assert all(c["tier_level"] == "extra" for c in spawned)
        assert all(c["faction_ids"] == ["fac_guild"] for c in spawned)
        fac_now = temp_state.load_faction("fac_guild")
        assert {m.character_id for m in fac_now.members} == {
            c["id"] for c in spawned
        }

        extra_id = spawned[0]["id"]
        # 晋升为 minor
        p1 = await client.post(
            f"/api/characters/{extra_id}/promote",
            json={"target_tier_level": "minor"},
        )
        assert p1.status_code == 200
        assert p1.json()["tier_level"] == "minor"

        # 晋升为 major 并补充执念
        p2 = await client.post(
            f"/api/characters/{extra_id}/promote",
            json={
                "target_tier_level": "major",
                "core_obsession": "查明商队失踪真相",
            },
        )
        assert p2.status_code == 200
        assert p2.json()["tier_level"] == "major"
        assert p2.json()["immutable_core"]["core_obsession"] == "查明商队失踪真相"

        # 拒绝降级或平级重复晋升
        bad = await client.post(
            f"/api/characters/{extra_id}/promote",
            json={"target_tier_level": "minor"},
        )
        assert bad.status_code == 422


# ---------------------------------------------------------------------------
# 8. V1.7 → V2.0 升级、议程引用完整性与删地点清理
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_v17_to_v20_upgrade_agenda_and_location_delete_cleanup(
    tmp_path: Path,
) -> None:
    import shutil

    data_dir = tmp_path / "data"
    shutil.copytree(FIXTURES_DIR / "initial", data_dir)
    # 模拟 V1.7.0 存档 + 旧字符串 Faction.agenda
    manifest = DataManifest(schema_version="1.7.0", app_version="1.7.0")
    (data_dir / "manifest.json").write_text(
        manifest.model_dump_json(indent=2), encoding="utf-8"
    )
    fac_dir = data_dir / "factions"
    fac_dir.mkdir(exist_ok=True)
    (fac_dir / "fac_old.json").write_text(
        json.dumps(
            {
                "id": "fac_old",
                "name": "旧宗门",
                "description": "遗留势力",
                "agenda": "称霸西北",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    state = StateManager(data_dir)
    upgraded = state.ensure_manifest()
    assert upgraded.schema_version == SCHEMA_VERSION
    assert (
        state.backups_dir / f"migrate_1.7.0_to_{SCHEMA_VERSION}" / "manifest.json"
    ).is_file()
    loaded_fac = state.load_faction("fac_old")
    assert loaded_fac.agenda is not None
    assert loaded_fac.agenda.long_term_goal == "称霸西北"

    loc_keep = Location(
        id="loc_keep", name="主城", kind="city", description="主城"
    )
    loc_temp = Location(
        id="loc_temp", name="临时驿站", kind="site", description="驿站"
    )
    state.commit(StateWrites(locations=[loc_keep, loc_temp]))

    services, _gw, client = _services_and_client(state, {})
    del services

    async with client:
        # 引用不存在的 agenda.location_intent_id 必须被 422 拦截
        bad_patch = await client.patch(
            "/api/characters/char_lin",
            json={
                "agenda": {
                    "long_term_goal": "去往不存在之地",
                    "location_intent_id": "loc_missing",
                }
            },
        )
        assert bad_patch.status_code == 422

        # 绑定到 loc_temp 后删除 loc_temp（无 resident 引用）：自动清理议程引用
        ok_patch = await client.patch(
            "/api/characters/char_lin",
            json={
                "agenda": {
                    "long_term_goal": "赶往临时驿站",
                    "location_intent_id": "loc_temp",
                }
            },
        )
        assert ok_patch.status_code == 200
        assert ok_patch.json()["agenda"]["location_intent_id"] == "loc_temp"

        del_res = await client.delete("/api/locations/loc_temp")
        assert del_res.status_code == 200, del_res.text
        lin_after = state.load_character("char_lin")
        assert lin_after.agenda is not None
        assert lin_after.agenda.location_intent_id is None


# ---------------------------------------------------------------------------
# 9. 结算统一入队：SettleService 保留旧返回结构并同步写入 proposals/
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_settle_syncs_proposals_to_unified_queue_and_preserves_legacy_payload(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    temp_state.save_scene(scene)
    services, _gw, client = _services_and_client(
        temp_state,
        {
            ReflectionOutput: ReflectionOutput(
                memory_summary="本场死里逃生，心境彻底蜕变。",
                updated_worldview="宗门亦不可靠。",
                updated_goal="尽快破境筑基。",
                bottleneck_unlocked=True,
            ),
            EvolutionProposal: EvolutionProposal(
                identity="黑夜孤剑",
                temperament="冷峻坚毅",
                abilities=["孤绝剑意"],
                traits=["伤疤"],
                reason="生死边缘顿悟",
            ),
            AftermathSummaryOutput: AftermathSummaryOutput(
                summary="石室风波暂歇。"
            ),
            PublicRumorsOutput: PublicRumorsOutput(),
        },
    )
    del services

    async with client:
        res = await client.post(
            f"/api/scenes/{scene.scene_id}/settle",
            json={"trigger_evolution_ids": ["char_lin"]},
        )
        assert res.status_code == 200, res.text
        body = res.json()
        assert "char_lin" in body["evolution_proposals"]
        assert "char_lin" in body["progression_proposals"]

        queued = await client.get(
            f"/api/proposals?source_scene_id={scene.scene_id}"
        )
        assert queued.status_code == 200
        kinds = {item["kind"] for item in queued.json()}
        assert {"evolution", "breakthrough"} <= kinds

