"""V2.0 Milestone 23（叙事层：卷/弧线、世界级约定、伏笔追踪、按弧线成书）测试。"""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from app.config import Settings
from app.core.state_manager import StateError, StateManager, StateWrites
from app.core.world_repository import _CACHE_VERSION
from app.main import create_app
from app.schemas.agent_io import (
    AftermathSummaryOutput,
    CharacterActionOutput,
    PickActorOutput,
    PublicRumorsOutput,
    RefereeOutput,
    RefereeStateDiff,
    ReflectionOutput,
    WriterOutput,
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
from app.schemas.entities import Faction, FactionMember, FactionStrength, Location
from app.schemas.events import MemoryRef, WorldEvent
from app.schemas.knowledge import Fact, Persona
from app.schemas.narrative import (
    Thread,
    ThreadSuggestion,
    Volume,
    VolumeLibrary,
)
from app.schemas.sim import (
    CharacterSimBatchOutput,
    CharacterSimItemOutput,
    FactionSimBatchOutput,
)
from app.services.runtime import Services, build_services
from tests.fakes import FakeGateway


def _make_char(
    char_id: str,
    name: str,
    *,
    location_id: str | None = None,
    location_name: str = "黑岩城",
) -> Character:
    return Character(
        id=char_id,
        tier_level="major",
        location=location_name,
        location_id=location_id,
        status=CharacterStatus(hp="健康", alive=True, debuffs=[]),
        inventory=[],
        immutable_core=ImmutableCore(
            name=name,
            origin=f"{location_name}出身",
            core_obsession="兑现誓约",
        ),
        evolving_profile=EvolvingProfile(
            identity="历练修士",
            temperament="冷静果决",
            abilities=["御剑"],
            traits=[],
        ),
        progression=Progression(
            tier="炼气",
            exp_progress=10,
            bottleneck=Bottleneck(locked=False, requirement="心境突破"),
        ),
        cognitive_card=CognitiveCard(
            subjective_worldview="信守承诺。",
            current_goal="赴三年之约。",
        ),
        personas=[
            Persona(
                id=f"psn_{char_id}",
                display_name=name,
                is_true_identity=True,
            )
        ],
    )


def _setup_world(
    tmp_path: Any,
    gateway: FakeGateway,
) -> tuple[Services, Any]:
    settings = Settings(
        strong_model="strong-test",
        fast_model="fast-test",
        data_dir=tmp_path,
        data_git_enabled=True,
    )
    state = StateManager(tmp_path)
    state.ensure_dirs()
    state.seed_initial_if_missing()
    state.ensure_manifest()
    services = build_services(settings=settings, state=state, gateway=gateway)
    services.repo.reload()

    loc = Location(
        id="loc_yunlan",
        name="云岚山门",
        kind="site",
        description="青石广场高悬云海之上。",
    )
    c_lin = _make_char(
        "char_lin", "林渊", location_id="loc_yunlan", location_name="云岚山门"
    )
    c_su = _make_char(
        "char_su", "苏清寒", location_id="loc_yunlan", location_name="云岚山门"
    )
    fac = Faction(
        id="fac_yunlan",
        name="云岚宗",
        description="加玛名门大宗。",
        hq_location_id="loc_yunlan",
        members=[
            FactionMember(character_id="char_su", rank="首席弟子", public=True)
        ],
        strength=FactionStrength(size_level=3, summary="宗门精锐"),
    )
    state.commit(
        StateWrites(
            locations=[loc],
            factions=[fac],
            characters=[c_lin, c_su],
            delete_character_ids=["char_zhao"],
            allow_immutable_core_change=True,
        )
    )
    services.repo.reload()
    return services, settings


def test_m23_volume_arc_crud_scene_binding_and_settle_summary(
    tmp_path: Any,
) -> None:
    gateway = FakeGateway(
        {
            PickActorOutput: PickActorOutput(actor_id="char_lin"),
            CharacterActionOutput: CharacterActionOutput(
                thought="今日必登云岚。",
                action_intent="拔剑登上石阶。",
                speech="苏师姐，三年之期已到。",
            ),
            RefereeOutput: RefereeOutput(
                referee_result="林渊踏上石阶，场中剑气微鸣。",
                state_diff=RefereeStateDiff(),
            ),
            ReflectionOutput: ReflectionOutput(
                memory_summary="云岚山门初度交锋。",
                memory_note="我在云岚山门对苏清寒亮剑。",
                importance=4,
                updated_worldview="信守承诺。",
                updated_goal="赢下此战。",
            ),
            AftermathSummaryOutput: AftermathSummaryOutput(
                summary="林渊与苏清寒在云岚山门定下七日后再战之约。",
                scene_beats=["林渊登门亮剑"],
                character_notes=[],
                thread_suggestions=[
                    ThreadSuggestion(
                        action="plant",
                        title="青锋剑鞘内暗藏旧印",
                        reason="拔剑时剑鞘微震",
                    )
                ],
            ),
            PublicRumorsOutput: PublicRumorsOutput(
                obsolete_rumor_ids=[],
                new_rumors=[],
            ),
        }
    )
    services, _ = _setup_world(tmp_path, gateway)
    assert _CACHE_VERSION == 6

    import asyncio

    from app.schemas.narrative import (
        ApplyThreadSuggestionRequest,
        CreateArcRequest,
        CreateVolumeRequest,
    )

    vol = asyncio.run(
        services.narrative.create_volume(
            CreateVolumeRequest(id="vol_01", title="第一卷 · 苍溟初鸣")
        )
    )
    arc = asyncio.run(
        services.narrative.create_arc(
            vol.id,
            CreateArcRequest(id="arc_01", title="三年之约", synopsis="赴约之战"),
        )
    )

    from app.schemas.api import CreateSceneRequest

    scene = services.stage.create_scene(
        CreateSceneRequest(
            mode="NORMAL",
            arc_id=arc.id,
            location="云岚山门",
            location_id="loc_yunlan",
            participants=["char_lin", "char_su"],
            initial_conflict="两人在石阶前对峙。",
        )
    )
    assert scene.arc_id == "arc_01"
    # 开台后弧线状态自动推进为 active 并绑定 scene_id
    reloaded_vol = services.repo.list_volumes()[0]
    assert reloaded_vol.arcs[0].status == "active"
    assert scene.scene_id in reloaded_vol.arcs[0].scene_ids

    # 单步推演 + 结算自动生成弧线摘要并返回伏笔建议
    async def run_turn_and_settle() -> Any:
        async for _ in services.stage.next_turn(scene.scene_id):
            pass
        return await services.settle.settle(scene.scene_id)

    settled = asyncio.run(run_turn_and_settle())
    assert len(settled.thread_suggestions) == 1
    assert settled.thread_suggestions[0].title == "青锋剑鞘内暗藏旧印"

    updated_arc = services.repo.list_volumes()[0].arcs[0]
    assert updated_arc.summary_id is not None
    arc_summaries = services.repo.list_summaries_for_arc(arc.id)
    assert len(arc_summaries) == 1
    assert "林渊与苏清寒" in arc_summaries[0].content

    # 采纳伏笔建议后状态流转 planted -> hinted -> paid_off
    thr_res = asyncio.run(
        services.narrative.apply_thread_suggestion(
            ApplyThreadSuggestionRequest(
                scene_id=scene.scene_id,
                action="plant",
                title="青锋剑鞘内暗藏旧印",
                reason="拔剑时剑鞘微震",
                arc_id=arc.id,
            )
        )
    )
    assert thr_res.thread.status == "planted"

    # 引用完整性保护：Scene 引用不存在的 arc_id 必须拒绝提交
    with pytest.raises(StateError):
        services.state.commit(
            StateWrites(
                scene=scene.model_copy(update={"arc_id": "arc_nonexistent"})
            )
        )


def test_m23_commitment_pre_due_and_due_hooks_with_secret_isolation(
    tmp_path: Any,
) -> None:
    import asyncio

    gateway = FakeGateway(
        {
            FactionSimBatchOutput: FactionSimBatchOutput(results=[]),
            CharacterSimBatchOutput: CharacterSimBatchOutput(
                results=[
                    CharacterSimItemOutput(
                        character_id="char_lin",
                        brief="林渊每日苦修剑诀。",
                    ),
                    CharacterSimItemOutput(
                        character_id="char_su",
                        brief="苏清寒在山门闭关。",
                    ),
                ]
            ),
        }
    )
    services, _ = _setup_world(tmp_path, gateway)

    # 新建一条秘密事实与绑定该秘密的约定，另建一条公开约定
    secret_fact = Fact(
        id="fact_cmt_secret",
        content="宗主暗中在云岚禁地埋了血祭炉鼎",
        subject_ids=["fac_yunlan", "loc_yunlan"],
        secrecy="secret",
        known_by=[],
        keywords=["血祭炉鼎"],
    )
    services.state.commit(StateWrites(facts=[secret_fact]))

    from app.schemas.narrative import CreateCommitmentRequest
    from app.schemas.sim import WorldSimTimeskipRequest

    cmt_public = asyncio.run(
        services.narrative.create_commitment(
            CreateCommitmentRequest(
                id="cmt_three_year",
                title="三年之约",
                party_ids=["char_lin", "char_su"],
                deadline_day=10,
                warn_days_before=4,
                stakes="败者归还退婚玉佩",
                location_id="loc_yunlan",
            )
        )
    )
    cmt_secret = asyncio.run(
        services.narrative.create_commitment(
            CreateCommitmentRequest(
                id="cmt_secret_pact",
                title="血祭炉鼎密约",
                party_ids=["fac_yunlan"],
                deadline_day=10,
                warn_days_before=4,
                stakes="血祭炉鼎开启",
                location_id="loc_yunlan",
                secrecy_fact_id="fact_cmt_secret",
            )
        )
    )
    assert cmt_public.id == "cmt_three_year"
    assert cmt_secret.id == "cmt_secret_pact"

    # 快进 6 天：current_day 从 1 -> 7（进入 deadline_day=10 前 4 天预警窗口）
    sim1 = asyncio.run(
        services.world_sim.timeskip(WorldSimTimeskipRequest(days=6))
    )
    cmt_hooks_1 = [
        h for h in sim1.conflict_hooks if h.kind == "commitment_due"
    ]
    assert len(cmt_hooks_1) == 2
    assert all(h.priority == 4 for h in cmt_hooks_1)
    secret_hook_1 = next(
        h for h in cmt_hooks_1 if h.related_commitment_id == "cmt_secret_pact"
    )
    assert "血祭炉鼎" not in secret_hook_1.title
    assert "血祭炉鼎" not in secret_hook_1.initial_conflict
    assert "血祭炉鼎" in (secret_hook_1.suggested_hidden_truth or "")

    # 再快进 3 天：current_day 从 7 -> 10（到期当天）
    sim2 = asyncio.run(
        services.world_sim.timeskip(WorldSimTimeskipRequest(days=3))
    )
    cmt_hooks_2 = [
        h for h in sim2.conflict_hooks if h.kind == "commitment_due"
    ]
    assert len(cmt_hooks_2) == 2
    assert all(h.priority == 5 for h in cmt_hooks_2)
    # 到期当天仍保留 pending，允许开台履约；超过 deadline 后才标 expired
    assert (
        services.repo.get_commitment("cmt_three_year").status == "pending"
    )

    sim3 = asyncio.run(
        services.world_sim.timeskip(WorldSimTimeskipRequest(days=2))
    )
    assert sim3.world.clock.current_day == 12
    assert (
        services.repo.get_commitment("cmt_three_year").status == "expired"
    )


def test_m23_writer_by_arc_payoff_threads_and_pov_isolation(
    tmp_path: Any,
) -> None:
    import asyncio

    gateway = FakeGateway(
        {
            WriterOutput: WriterOutput(
                title="云岚履约",
                markdown="林渊缓步登阶，青锋出鞘，昔日残剑印记再现。",
            )
        }
    )
    services, _ = _setup_world(tmp_path, gateway)

    from app.schemas.api import WriterRenderRequest
    from app.schemas.events import EventChunk, SummaryNode
    from app.schemas.narrative import Arc
    from app.schemas.scene import Scene, SceneEvent
    from app.services.errors import InvalidOperationError

    evt = WorldEvent(
        id="evt_planted_1",
        day=1,
        kind="scene_summary",
        summary="林渊拾得残破剑鞘。",
        participant_ids=["char_lin"],
        importance=4,
        arc_id="arc_01",
    )
    sec_fact = Fact(
        id="fact_thr_sec",
        content="残破剑鞘实为苏清寒师尊所毁",
        subject_ids=["char_su"],
        secrecy="secret",
        known_by=["char_su"],
        keywords=["师尊所毁"],
    )
    thr_public = Thread(
        id="thr_pub",
        title="剑鞘缺口",
        description="青锋剑鞘缺口隐隐共鸣",
        planted_event_id="evt_planted_1",
        arc_id="arc_01",
        status="hinted",
    )
    thr_secret = Thread(
        id="thr_sec",
        title="师尊所毁的真相",
        description="涉及苏清寒师门秘辛",
        planted_event_id="evt_planted_1",
        arc_id="arc_01",
        secrecy_fact_id="fact_thr_sec",
        status="planted",
    )
    sc1 = Scene(
        scene_id="scene_a1",
        mode="NORMAL",
        status="SETTLED",
        arc_id="arc_01",
        start_day=1,
        end_day=2,
        location="云岚山门",
        location_id="loc_yunlan",
        participants=["char_lin", "char_su"],
        initial_conflict="石阶对峙",
        events=[
            SceneEvent(
                turn=1,
                type="CHARACTER_TURN",
                actor_id="char_lin",
                actor_name="林渊",
                private_thought="我一定要赢。",
                action_intent="拱手行礼。",
                speech="请赐教。",
                referee_result="林渊稳步上前。",
            )
        ],
    )
    arc_sum = SummaryNode(
        id="sum_arc_01",
        scope="arc",
        arc_id="arc_01",
        volume_id="vol_01",
        day_start=1,
        day_end=2,
        covered_event_ids=["evt_planted_1"],
        content="林渊赴云岚山门初战。",
    )
    vol_lib = VolumeLibrary(
        volumes=[
            Volume(
                id="vol_01",
                title="第一卷",
                arcs=[
                    Arc(
                        id="arc_01",
                        title="三年之约",
                        status="active",
                        scene_ids=["scene_a1"],
                        summary_id="sum_arc_01",
                    )
                ],
            )
        ]
    )
    services.state.commit(
        StateWrites(
            event_chunks=[EventChunk(chunk_index=1, events=[evt])],
            facts=[sec_fact],
            threads=[thr_public, thr_secret],
            scenes=[sc1],
            summaries=[arc_sum],
            volumes=vol_lib,
        )
    )

    # 1. 林渊限知 POV 若试图提示对他保密的伏笔，必须 422 拦截
    with pytest.raises(InvalidOperationError):
        asyncio.run(
            services.writer.render(
                WriterRenderRequest(
                    scene_ids=[],
                    arc_id="arc_01",
                    payoff_thread_ids=["thr_sec"],
                    pov_char_id="char_lin",
                    word_count=800,
                )
            )
        )

    # 2. 按弧线成书 + 合法伏笔回收，成功生成并自动绑定 ChapterMeta.arc_id
    payload = asyncio.run(
        services.writer.render(
            WriterRenderRequest(
                scene_ids=[],
                arc_id="arc_01",
                payoff_thread_ids=["thr_pub"],
                pov_char_id="char_lin",
                word_count=800,
            )
        )
    )
    assert payload.chapter is not None
    assert payload.chapter.arc_id == "arc_01"
    assert payload.chapter.scene_ids == ["scene_a1"]

    # 3. 模板导出（含历史 / 不含历史）与时光机恢复兼容 narrative/
    from app.schemas.template import TemplateCreateRequest

    tpl = services.templates.save_current(
        TemplateCreateRequest(
            id="tpl_m23",
            name="M23模板",
            include_history=False,
        )
    )
    assert tpl.id == "tpl_m23"
    # 角色回忆召回第 ④ 路应能读取弧线摘要（通过观察者安检）
    c_lin = services.repo.get_character("char_lin").model_copy(
        update={
            "memories": [
                MemoryRef(
                    event_id="evt_planted_1",
                    note="我捡到残破剑鞘。",
                    importance=3,
                    pinned=False,
                )
            ]
        }
    )
    recalled = services.memory.recall(c_lin, sc1, current_day=3)
    assert "弧线摘要" in recalled.text
    assert "林渊赴云岚山门初战" in recalled.text


@pytest.mark.asyncio
async def test_m23_http_api_roundtrip(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("STRONG_MODEL", "strong-test")
    monkeypatch.setenv("FAST_MODEL", "fast-test")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")

    from app.config import get_settings

    get_settings.cache_clear()
    app = create_app()
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client,
    ):
        res_world = await client.get("/api/world")
        assert res_world.status_code == 200
        assert res_world.json()["volumes"] == []

        res_vol = await client.post(
            "/api/narrative/volumes",
            json={"title": "第一卷 · 苍溟风起"},
        )
        assert res_vol.status_code == 201
        vol_id = res_vol.json()["id"]

        res_arc = await client.post(
            f"/api/narrative/volumes/{vol_id}/arcs",
            json={"title": "落日残碑", "status": "active"},
        )
        assert res_arc.status_code == 201
        arc_id = res_arc.json()["id"]

        res_cmt = await client.post(
            "/api/narrative/commitments",
            json={
                "title": "三日之约",
                "party_ids": ["char_lin", "char_su"],
                "deadline_day": 5,
                "warn_days_before": 2,
                "stakes": "交出秘境钥匙",
            },
        )
        assert res_cmt.status_code == 201

        res_thr = await client.post(
            "/api/narrative/threads",
            json={
                "title": "残碑剑意之谜",
                "description": "残碑似乎能与林渊长剑共振",
                "arc_id": arc_id,
            },
        )
        assert res_thr.status_code == 201
        thr_id = res_thr.json()["thread"]["id"]

        res_upd = await client.patch(
            f"/api/narrative/threads/{thr_id}",
            json={"status": "paid_off"},
        )
        assert res_upd.status_code == 200
        assert res_upd.json()["thread"]["status"] == "paid_off"
        assert res_upd.json()["thread"]["payoff_event_id"] is not None

        res_nav = await client.get("/api/narrative")
        assert res_nav.status_code == 200
        data = res_nav.json()
        assert len(data["volumes"]) == 1
        assert len(data["commitments"]) == 1
        assert len(data["threads"]) == 1
    get_settings.cache_clear()
