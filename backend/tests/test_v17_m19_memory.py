"""V1.7 Milestone 19（全局事件库、四路记忆召回、分层摘要与预算器）增量测试。"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.config import FIXTURES_DIR, SCHEMA_VERSION, Settings
from app.core.context_builder import ContextIsolationError
from app.core.state_manager import StateManager, StateWrites
from app.core.world_repository import WorldRepository
from app.main import create_app
from app.schemas.agent_io import (
    AftermathSummaryOutput,
    CharacterActionOutput,
    DailyBriefOutput,
    HistoryFoldOutput,
    PickActorOutput,
    PublicRumorsOutput,
    RefereeOutput,
    RefereeStateDiff,
    ReflectionOutput,
    StageSummaryOutput,
    WorldRulesSummaryOutput,
)
from app.schemas.character import FactionId
from app.schemas.entities import Faction, FactionMember, Item, Location
from app.schemas.events import MemoryRef, WorldEvent
from app.schemas.knowledge import Fact
from app.schemas.manifest import DataManifest
from app.schemas.scene import Scene, SceneEvent
from app.services.memory_service import estimate_tokens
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


def test_event_chunk_rollover_and_atomic_persistence(
    temp_state: StateManager,
) -> None:
    """超过 200 条事件时自动滚入 chunk_000002.json，且倒排索引与缓存重建一致。"""
    services = build_services(state=temp_state, gateway=FakeGateway({}))
    loc_a = Location(
        id="loc_peak",
        name="云岚山巅",
        kind="site",
        description="宗门演武台。",
    )
    loc_b = Location(
        id="loc_market",
        name="乌坦坊市",
        kind="city",
        description="散修交易之地。",
    )
    temp_state.commit(StateWrites(locations=[loc_a, loc_b]))

    events: list[WorldEvent] = []
    for idx in range(1, 251):
        is_special = idx in (1, 120, 245)
        loc_id = "loc_peak" if idx % 2 == 1 else "loc_market"
        tags = [loc_id, "char_lin"]
        if is_special:
            tags.append("char_su")
        events.append(
            WorldEvent(
                id=f"evt_bulk_{idx:03d}",
                day=idx,
                kind="daily",
                summary=f"第{idx}日历练事件。",
                location_id=loc_id,
                participant_ids=["char_lin", "char_su"]
                if is_special
                else ["char_lin"],
                entity_tags=tags,
                importance=5 if idx == 1 else 2,
                visible_to=["char_lin", "char_su"]
                if is_special
                else ["char_lin"],
            )
        )

    chunks = services.memory.prepare_append_events(events)
    assert [c.chunk_index for c in chunks] == [1, 2]
    assert len(chunks[0].events) == 200
    assert len(chunks[1].events) == 50
    temp_state.commit(StateWrites(event_chunks=chunks))

    assert list(temp_state.events_dir.glob("*.tmp")) == []
    assert temp_state.event_chunk_path(1).is_file()
    assert temp_state.event_chunk_path(2).is_file()

    # 破坏缓存并重载，验证索引完全恢复
    services.repo.cache_path.write_text("{corrupt", encoding="utf-8")
    reloaded = WorldRepository(temp_state)
    assert len(reloaded.list_events()) == 250
    assert len(reloaded.events_by_participant["char_su"]) == 3
    assert len(reloaded.events_by_location["loc_peak"]) == 125
    assert "evt_bulk_001" in reloaded.events_by_day[1]
    assert "evt_bulk_250" in reloaded.events_by_day[250]


@pytest.mark.asyncio
async def test_300_scene_recall_retrieves_scene_1_core_event(
    temp_state: StateManager,
) -> None:
    """第 300 场涉及第 1 场关键实体时，四路召回仍取回第 1 场且场内前缀稳定。"""
    loc_ring = Location(
        id="loc_ring_ruin",
        name="古碑遗迹",
        kind="site",
        description="残存太古剑印之地。",
    )
    loc_other = Location(
        id="loc_outer",
        name="外门青石坪",
        kind="site",
        description="外门弟子练剑之处。",
    )
    ring_item = Item(
        id="item_ancient_ring",
        name="玄铁残戒",
        kind="artifact",
        unique=True,
        holder_character_id="char_lin",
        location_id=None,
        public_description="一枚刻有古篆的暗沉铁戒。",
        effects=["护主微光"],
    )

    events: list[WorldEvent] = [
        WorldEvent(
            id="evt_scene_001",
            day=1,
            kind="scene_summary",
            summary="第1场遗迹中，林渊以玄铁残戒险胜神秘黑影，立下重誓。",
            location_id="loc_ring_ruin",
            participant_ids=["char_lin", "char_zhao"],
            entity_tags=["item_ancient_ring", "loc_ring_ruin", "char_lin"],
            importance=5,
            visible_to=None,
            source_scene_id="scene_hist_001",
        )
    ]
    for idx in range(2, 300):
        events.append(
            WorldEvent(
                id=f"evt_scene_{idx:03d}",
                day=idx,
                kind="scene_summary",
                summary=f"第{idx}场外门常规比斗，双方点到为止。",
                location_id="loc_outer",
                participant_ids=["char_lin"],
                entity_tags=["loc_outer", "char_lin"],
                importance=2,
                visible_to=["char_lin"],
            )
        )

    lin = temp_state.load_character("char_lin").model_copy(
        update={
            "location_id": "loc_ring_ruin",
            "location": "古碑遗迹",
            "item_ids": ["item_ancient_ring"],
            "core_commitments": ["查清玄铁残戒的真正来历"],
            "memories": [
                MemoryRef(
                    event_id="evt_scene_001",
                    note="第1场古碑激战：玄铁残戒替我挡下致命一击，此事终身难忘。",
                    importance=5,
                    pinned=False,
                ),
                *[
                    MemoryRef(
                        event_id=f"evt_scene_{idx:03d}",
                        note=f"第{idx}场外门常规比斗，双方点到为止。",
                        importance=4,
                        pinned=False,
                    )
                    for idx in range(285, 299)
                ],
                MemoryRef(
                    event_id="evt_scene_299",
                    note="第299场外门例行演武，赵师兄似有所图。",
                    importance=3,
                    pinned=False,
                ),
            ],
        }
    )
    scene_300 = Scene(
        scene_id="scene_300",
        mode="DUNGEON",
        location="古碑遗迹",
        location_id="loc_ring_ruin",
        participants=["char_lin", "char_zhao"],
        initial_conflict="三人再度于古碑遗迹碰面，玄铁残戒微微发烫。",
    )
    world = temp_state.load_world().model_copy(
        update={
            "clock": temp_state.load_world().clock.model_copy(
                update={"current_day": 300}
            )
        }
    )
    captured_char_messages: list[list[dict[str, str]]] = []

    def on_char_act(messages: list[dict[str, str]]) -> CharacterActionOutput:
        captured_char_messages.append(messages)
        return CharacterActionOutput(
            thought="玄铁残戒当年救我一命，绝不能交出去。",
            action_intent="握紧掌心戒环后退警戒",
            speech="这里的一砖一瓦我都记得，少装蒜。",
        )

    services, _gw, _client = _services_and_client(
        temp_state,
        {
            PickActorOutput: PickActorOutput(actor_id="char_lin"),
            CharacterActionOutput: on_char_act,
            RefereeOutput: RefereeOutput(
                referee_result="林渊按住戒指退后半步，局势瞬间紧绷。",
                state_diff=RefereeStateDiff(),
            ),
        },
    )
    chunks = services.memory.prepare_append_events(events)
    temp_state.commit(
        StateWrites(
            world=world,
            locations=[loc_ring, loc_other],
            items=[ring_item],
            characters=[lin],
            event_chunks=chunks,
            scene=scene_300,
        )
    )

    for _ in range(2):
        async for _ev in services.stage.next_turn(
            "scene_300", forced_actor_id="char_lin"
        ):
            pass

    assert len(captured_char_messages) == 2
    user0_turn1 = captured_char_messages[0][1]["content"]
    user0_turn2 = captured_char_messages[1][1]["content"]
    assert user0_turn1 == user0_turn2  # 场内前缀字节级稳定，利于命中缓存
    assert "查清玄铁残戒的真正来历" in user0_turn1
    assert "第1场古碑激战：玄铁残戒替我挡下致命一击" in user0_turn1
    assert "第299场外门例行演武" in user0_turn1
    # 顺序校验：① 核心承诺与铭记 -> ② 相关往事召回 -> ③ 近期记忆，且同一事件不重复出现
    pos_commit = user0_turn1.index("【核心承诺与铭记】")
    pos_entity = user0_turn1.index("【相关往事召回】")
    pos_recent = user0_turn1.index("【近期记忆】")
    assert pos_commit < pos_entity < pos_recent
    assert user0_turn1.count("第1场古碑激战：玄铁残戒替我挡下致命一击") == 1


@pytest.mark.asyncio
async def test_context_budget_and_long_history_folding(
    temp_state: StateManager,
) -> None:
    """超过预算时调用快模型折叠本场前情，守住总预算且不得泄露隐藏真相或他人内心。"""
    long_events = [
        SceneEvent(
            turn=idx,
            type="CHARACTER_TURN",
            actor_id="char_lin" if idx % 2 == 1 else "char_zhao",
            actor_name="林渊" if idx % 2 == 1 else "赵无极",
            private_thought=(
                f"绝对机密内心第{idx}条。" if idx % 2 == 0 else "小心试探。"
            ),
            action_intent=f"第{idx}轮试探出招。",
            speech=f"第{idx}句试探交锋，" + "剑气在石室内不断回荡。" * 4,
            referee_result=f"第{idx}轮互有攻防，石屑飞溅。" * 3,
        )
        for idx in range(1, 17)
    ]
    scene = Scene(
        scene_id="scene_long",
        mode="DUNGEON",
        location="秘境石室",
        participants=["char_lin", "char_zhao"],
        initial_conflict="两人已经激斗十余回合。",
        hidden_truth="石室底下埋着上古噬魂阵核心。",
        secret_keywords=["噬魂阵核心"],
        events=long_events,
    )
    temp_state.commit(StateWrites(scene=scene))

    tight_settings = Settings(
        strong_model="strong-test",
        fast_model="fast-test",
        data_dir=temp_state.data_dir,
        pricing_file=FIXTURES_DIR.parent / "pricing.json",
        character_context_budget=1400,
    )
    services, gateway, _client = _services_and_client(
        temp_state,
        {
            HistoryFoldOutput: HistoryFoldOutput(
                folded_summary="前十几轮两人围绕石台剑气交锋，互有试探并各留余力。"
            ),
            CharacterActionOutput: CharacterActionOutput(
                thought="气息已紊乱，寻机退走。",
                action_intent="虚晃一剑退向门口",
                speech="算了，先停手。",
            ),
            RefereeOutput: RefereeOutput(
                referee_result="林渊虚晃一剑后退三步，双方暂时拉开距离。",
                state_diff=RefereeStateDiff(),
            ),
        },
        settings=tight_settings,
    )

    async for _ev in services.stage.next_turn(
        "scene_long", forced_actor_id="char_lin"
    ):
        pass

    fold_calls = gateway.calls_for(HistoryFoldOutput)
    assert len(fold_calls) == 1
    assert fold_calls[0].tier == "fast"
    assert "绝对机密内心" not in fold_calls[0].joined

    char_calls = gateway.calls_for(CharacterActionOutput)
    assert len(char_calls) == 1
    history_msg = char_calls[0].messages[2]["content"]
    assert "【本场前情摘要】" in history_msg
    total_tokens = sum(
        estimate_tokens(msg["content"]) for msg in char_calls[0].messages
    )
    assert total_tokens <= 1400

    # 若快模型在折叠摘要里意外泄露了 hidden_truth，必须当场被观察者安检拦截
    bad_services, _bad_gw, _bad_client = _services_and_client(
        temp_state,
        {
            HistoryFoldOutput: HistoryFoldOutput(
                folded_summary="两人在噬魂阵核心上方激斗了十余回合。"
            ),
        },
        settings=tight_settings,
    )
    with pytest.raises(ContextIsolationError):
        async for _ev in bad_services.stage.next_turn(
            "scene_long", forced_actor_id="char_lin"
        ):
            pass


@pytest.mark.asyncio
async def test_stage_summarization_over_30_memories_and_observer_security(
    temp_state: StateManager,
) -> None:
    """未覆盖记忆 > 30 条时自动压缩最旧 20 条为阶段摘要，不删除原指针且通过安检。"""
    init_events = [
        WorldEvent(
            id=f"evt_m_{idx:03d}",
            day=idx,
            kind="daily",
            summary=f"第{idx}日修行记录。",
            participant_ids=["char_lin"],
            entity_tags=["char_lin"],
            importance=2,
            visible_to=["char_lin"],
        )
        for idx in range(1, 33)
    ]
    lin = temp_state.load_character("char_lin").model_copy(
        update={
            "memories": [
                MemoryRef(
                    event_id=f"evt_m_{idx:03d}",
                    note=f"第{idx}日修炼剑诀心得。",
                    importance=2,
                    pinned=False,
                )
                for idx in range(1, 33)
            ]
        }
    )
    scene = Scene(
        scene_id="scene_sum",
        mode="DUNGEON",
        location="秘境石室",
        participants=["char_lin", "char_su"],
        initial_conflict="两人检查石室残留痕迹。",
        hidden_truth="密道尽头封存着魔宗禁器血魂幡。",
        secret_keywords=["血魂幡"],
        events=[
            SceneEvent(
                turn=1,
                type="CHARACTER_TURN",
                actor_id="char_lin",
                actor_name="林渊",
                private_thought="暗中记住石壁方位。",
                action_intent="检查石壁",
                speech="这里似乎并无异状。",
                referee_result="林渊拍了拍石壁，只落下一层浮灰。",
            )
        ],
    )

    services, gateway, _client = _services_and_client(
        temp_state,
        {
            ReflectionOutput: ReflectionOutput(
                memory_summary="本场石室并无大碍，仍需提防同行者。",
                importance=3,
                updated_worldview="人心难测，各自怀揣心思。",
                updated_goal="继续稳步破境。",
            ),
            AftermathSummaryOutput: AftermathSummaryOutput(
                summary="两人短暂搜查石室后各自离去。",
                scene_beats=["林渊试探性拍击石壁未触发机关。"],
            ),
            PublicRumorsOutput: PublicRumorsOutput(),
            StageSummaryOutput: StageSummaryOutput(
                summary="前期二十日闭关炼剑与外门修行令根基渐稳。"
            ),
        },
    )
    chunks = services.memory.prepare_append_events(init_events)
    temp_state.commit(
        StateWrites(
            characters=[lin],
            event_chunks=chunks,
            scene=scene,
        )
    )

    await services.settle.settle("scene_sum")
    sum_calls = gateway.calls_for(StageSummaryOutput)
    assert len(sum_calls) == 1
    assert sum_calls[0].tier == "fast"

    reloaded_lin = temp_state.load_character("char_lin")
    # 原 32 条 + 本场结算 1 条 = 33 条，均保留不删除
    assert len(reloaded_lin.memories) == 33
    summaries = services.repo.list_summaries("char_lin")
    assert len(summaries) == 1
    assert summaries[0].covered_event_ids == [
        f"evt_m_{idx:03d}" for idx in range(1, 21)
    ]
    assert summaries[0].event_id is not None
    # 验证阶段摘要优先进入召回，且已被摘要覆盖的 evt_m_001 不再占据近期记忆槽位
    recall_res = services.memory.recall(
        reloaded_lin,
        scene,
        current_day=50,
    )
    assert "阶段脉络摘要" in recall_res.text
    assert "第1日修炼剑诀心得" not in recall_res.text

    # 负向校验：若快模型在阶段摘要里泄露秘密，必须在写盘前拦截
    scene2 = Scene(
        scene_id="scene_sum_leak",
        mode="DUNGEON",
        location="秘境石室",
        participants=["char_lin", "char_su"],
        initial_conflict="再次探查石室。",
        hidden_truth="血魂幡藏在北壁暗格中。",
        secret_keywords=["血魂幡"],
    )
    temp_state.commit(StateWrites(scene=scene2))
    leak_services, _leak_gw, _leak_client = _services_and_client(
        temp_state,
        {
            StageSummaryOutput: StageSummaryOutput(
                summary="我在前二十日隐约探听到了血魂幡的秘密。"
            ),
        },
    )
    with pytest.raises(ContextIsolationError):
        await leak_services.memory.maybe_summarize_character(
            temp_state.load_world(),
            reloaded_lin,
            scene=scene2,
            threshold=5,
            batch_size=10,
        )
    assert len(temp_state.list_summaries()) == 1  # 未写入泄漏摘要


@pytest.mark.asyncio
async def test_lifecycle_events_settle_daily_breakthrough_death_transfer_faction(
    temp_state: StateManager,
) -> None:
    """结算/快进/破境/死亡/易主/势力变动均写入事件库，且记忆/承诺 API 正常工作。"""
    scene = Scene(
        scene_id="scene_life",
        mode="DUNGEON",
        location="青石山门",
        participants=["char_lin", "char_su"],
        initial_conflict="两人在山门前短兵相接。",
    )
    item = Item(
        id="item_jade_sword",
        name="青霜剑",
        kind="artifact",
        unique=True,
        holder_character_id="char_lin",
        public_description="清冷灵剑。",
    )
    faction = Faction(
        id=FactionId("fac_qingyun"),
        name="青云宗",
        description="守正剑修宗门。",
        members=[
            FactionMember(
                character_id="char_lin",
                rank="外门弟子",
                public=True,
            )
        ],
    )
    temp_state.commit(
        StateWrites(
            scene=scene,
            items=[item],
            factions=[faction],
        )
    )
    services, _gw, client = _services_and_client(
        temp_state,
        {
            ReflectionOutput: ReflectionOutput(
                memory_summary="青石山门恶战是我一生转折点。",
                importance=5,
                updated_worldview="唯有剑道真意可依仗。",
                updated_goal="冲击炼气巅峰。",
            ),
            AftermathSummaryOutput: AftermathSummaryOutput(
                summary="青石山门一战惊动山腰守卫。",
                scene_beats=["林渊亮出青霜剑逼退强敌。", "双方约定三日后再战。"],
            ),
            PublicRumorsOutput: PublicRumorsOutput(),
            DailyBriefOutput: DailyBriefOutput(brief="闭门温养剑意。"),
            StageSummaryOutput: StageSummaryOutput(summary="最近经历阶段汇总。"),
        },
    )

    async with client:
        # 1. settle 写 1 scene_summary + 2 scene_beat + importance=5 自动钉住
        settle_res = await client.post("/api/scenes/scene_life/settle", json={})
        assert settle_res.status_code == 200
        evts = (await client.get("/api/events")).json()["events"]
        kinds = {evt["kind"] for evt in evts}
        assert "scene_summary" in kinds
        assert "scene_beat" in kinds

        mems_res = await client.get("/api/characters/char_lin/memories")
        assert mems_res.status_code == 200
        mems_body = mems_res.json()
        assert mems_body["pinned_count"] == 1
        assert mems_body["memories"][0]["importance"] == 5

        # 2. timeskip 写入 daily 事件
        skip_res = await client.post("/api/world/timeskip", json={"days": 3})
        assert skip_res.status_code == 200

        # 3. 破境与死亡写事件
        brk_res = await client.patch(
            "/api/characters/char_lin",
            json={
                "progression": {
                    "tier": "筑基初期",
                    "exp_progress": 0,
                    "bottleneck": {"locked": False, "requirement": "稳固道心"},
                }
            },
        )
        assert brk_res.status_code == 200

        die_res = await client.patch(
            "/api/characters/char_zhao",
            json={"status": {"hp": "陨落", "alive": False, "debuffs": []}},
        )
        assert die_res.status_code == 200

        # 4. 易主与势力变动写事件
        itm_res = await client.patch(
            "/api/items/item_jade_sword",
            json={"holder_character_id": "char_su", "confirm_transfer": True},
        )
        assert itm_res.status_code == 200

        fac_res = await client.patch(
            "/api/factions/fac_qingyun",
            json={
                "members": [
                    {"character_id": "char_lin", "rank": "内门弟子", "public": True},
                    {"character_id": "char_su", "rank": "客卿", "public": True},
                ]
            },
        )
        assert fac_res.status_code == 200

        all_events = (await client.get("/api/events?limit=200")).json()["events"]
        all_kinds = {evt["kind"] for evt in all_events}
        assert {
            "scene_summary",
            "scene_beat",
            "daily",
            "breakthrough",
            "death",
            "item_transfer",
            "faction_change",
        }.issubset(all_kinds)

        filtered = (
            await client.get("/api/events?entity_id=item_jade_sword")
        ).json()["events"]
        assert any(evt["kind"] == "item_transfer" for evt in filtered)

        # 5. 核心承诺（最多 5 条）& 记忆钉住上限（12 条）
        commit_res = await client.put(
            "/api/characters/char_lin/commitments",
            json={"core_commitments": ["守住宗门山门", "查清师父失踪之谜"]},
        )
        assert commit_res.status_code == 200
        too_many_commitments = await client.put(
            "/api/characters/char_lin/commitments",
            json={"core_commitments": [f"承诺{i}" for i in range(6)]},
        )
        assert too_many_commitments.status_code == 422

        # 再制造足够多记忆测试第 13 条钉住拦截
        extra_events = [
            WorldEvent(
                id=f"evt_pin_{i:02d}",
                day=10 + i,
                kind="daily",
                summary=f"可钉住记忆{i}",
                participant_ids=["char_lin"],
                entity_tags=["char_lin"],
                importance=3,
                visible_to=["char_lin"],
            )
            for i in range(15)
        ]
        lin_char = temp_state.load_character("char_lin")
        for idx, evt in enumerate(extra_events):
            lin_char.memories.append(
                MemoryRef(
                    event_id=evt.id,
                    note=evt.summary,
                    importance=3,
                    pinned=idx < 10,  # 加上原 settled + breakthrough(2) 共 12 条已钉住
                )
            )
        extra_chunks = services.memory.prepare_append_events(extra_events)
        temp_state.commit(
            StateWrites(characters=[lin_char], event_chunks=extra_chunks)
        )
        thirteenth = await client.patch(
            "/api/characters/char_lin/memories/evt_pin_12",
            json={"pinned": True},
        )
        assert thirteenth.status_code == 422


@pytest.mark.asyncio
async def test_world_rules_character_summary_injected_and_isolated(
    temp_state: StateManager,
) -> None:
    """角色可知世界常识摘要通过安检后进入角色 System Prompt，含禁词则被拦截。"""
    scene = Scene(
        scene_id="scene_rules",
        mode="DUNGEON",
        location="秘境石室",
        participants=["char_lin", "char_su"],
        initial_conflict="二人同时踏入石室。",
        hidden_truth="地底镇压着噬心魔尊。",
        secret_keywords=["噬心魔尊"],
    )
    temp_state.commit(StateWrites(scene=scene))

    captured: list[list[dict[str, str]]] = []

    def on_act(messages: list[dict[str, str]]) -> CharacterActionOutput:
        captured.append(messages)
        return CharacterActionOutput(
            thought="按修真铁律行事，绝不贸然出手。",
            action_intent="收敛气息观望",
            speech="先看清楚情况再说。",
        )

    services, _gw, client = _services_and_client(
        temp_state,
        {
            PickActorOutput: PickActorOutput(actor_id="char_lin"),
            CharacterActionOutput: on_act,
            RefereeOutput: RefereeOutput(
                referee_result="林渊收敛气息，稳住阵脚。",
                state_diff=RefereeStateDiff(),
            ),
            WorldRulesSummaryOutput: [
                WorldRulesSummaryOutput(
                    character_rules_summary="大境界压制小境界，越阶而战代价极大。"
                ),
                WorldRulesSummaryOutput(
                    character_rules_summary="世人皆知地底镇压着噬心魔尊。"
                ),
            ],
        },
    )

    async with client:
        draft_ok = await client.post("/api/world/rules-summary")
        assert draft_ok.status_code == 200
        summary_text = draft_ok.json()["character_rules_summary"]
        assert "大境界压制小境界" in summary_text

        draft_leak = await client.post("/api/world/rules-summary")
        assert draft_leak.status_code == 422

        save_leak = await client.patch(
            "/api/world",
            json={"character_rules_summary": "不可提及噬心魔尊的禁忌。"},
        )
        assert save_leak.status_code == 422

        save_ok = await client.patch(
            "/api/world",
            json={"character_rules_summary": summary_text},
        )
        assert save_ok.status_code == 200

    async for _ev in services.stage.next_turn(
        "scene_rules", forced_actor_id="char_lin"
    ):
        pass

    assert len(captured) == 1
    assert summary_text in captured[0][0]["content"]


@pytest.mark.parametrize("template_id", ["initial", "court_intrigue", "fog_manor"])
def test_migration_1_6_to_1_7_migrates_private_memory_to_events(
    tmp_path: Path,
    template_id: str,
) -> None:
    """三套内置剧本从 1.6 迁至 1.7 时，private_memory 无损转为事件库与 MemoryRef。"""
    source = FIXTURES_DIR / template_id
    target = tmp_path / template_id
    shutil.copytree(source, target)

    manifest = DataManifest(
        schema_version="1.6.0",
        app_version="1.6.0",
    )
    (target / "manifest.json").write_text(
        manifest.model_dump_json(indent=2) + "\n",
        encoding="utf-8",
    )

    state = StateManager(target)
    upgraded = state.ensure_manifest()
    assert upgraded.schema_version == SCHEMA_VERSION

    repo = WorldRepository(state)
    events = repo.list_events()
    assert events
    assert all(evt.kind == "legacy_memory" for evt in events)
    for char in repo.list_characters():
        assert len(char.memories) == len(char.private_memory)
        for mem, raw_text in zip(
            char.memories, char.private_memory, strict=True
        ):
            assert mem.note == raw_text
            loaded_evt = repo.get_event(mem.event_id)
            assert loaded_evt.visible_to == [char.id]
    # 也校验 Facts 与实体完整可读
    facts = repo.list_facts()
    assert all(isinstance(fact, Fact) for fact in facts)
