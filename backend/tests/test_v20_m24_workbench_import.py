"""V2.0 Milestone 24（大世界工作台索引/图谱 + AI 设定批量导入 + 批量提案审批）测试。"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import httpx

from app.config import FIXTURES_DIR, Settings
from app.core.state_manager import StateManager, StateWrites
from app.main import create_app
from app.schemas.character import (
    Bottleneck,
    Character,
    CharacterStatus,
    CognitiveCard,
    EvolvingProfile,
    ImmutableCore,
    Progression,
)
from app.schemas.entities import Location
from app.schemas.events import EventChunk, WorldEvent
from app.schemas.knowledge import Persona
from app.schemas.lore_import import (
    ExtractedCharacterDraft,
    ExtractedFactionDraft,
    ExtractedFactionMemberDraft,
    ExtractedItemDraft,
    ExtractedLocationDraft,
    ExtractedRelationshipDraft,
    ExtractedSecretFactDraft,
    ImportChunkExtraction,
    ImportCommitRequest,
    ImportExtractRequest,
)
from app.schemas.narrative import Arc, Volume, VolumeLibrary
from app.schemas.proposals import Proposal
from app.schemas.timeline import ConflictHook, Timeline, TimelineEntry
from app.services.runtime import Services, build_services
from scripts.gen_stress_world import generate_stress_world
from tests.fakes import FakeGateway


def _seed_initial_data(target_dir: Path) -> StateManager:
    shutil.copytree(FIXTURES_DIR / "initial", target_dir)
    state = StateManager(target_dir)
    state.ensure_dirs()
    state.ensure_manifest()
    return state


def _make_base_world(tmp_path: Path) -> tuple[StateManager, Services]:
    state = _seed_initial_data(tmp_path / "data")
    # 预先写入一个已有地点与角色，用于验证去重复用逻辑
    existing_loc = Location(
        id="loc_exist",
        name="黑铁古镇",
        kind="city",
        danger_level=1,
        description="边陲矿石重镇。",
    )
    existing_char = Character(
        id="char_exist",
        tier_level="major",
        location="黑铁古镇",
        location_id="loc_exist",
        status=CharacterStatus(hp="健康", alive=True),
        immutable_core=ImmutableCore(
            name="石坚",
            origin="黑铁古镇铁匠",
            core_obsession="重铸祖传神兵",
        ),
        evolving_profile=EvolvingProfile(
            identity="铁匠铺主",
            temperament="沉稳寡言",
            abilities=["百炼锤法"],
            traits=[],
        ),
        progression=Progression(
            tier="斗者",
            exp_progress=20,
            bottleneck=Bottleneck(locked=False, requirement="心火淬体"),
        ),
        cognitive_card=CognitiveCard(
            subjective_worldview="稳扎稳打方能长久。",
            current_goal="寻找异矿打造长枪。",
        ),
        personas=[
            Persona(id="psn_exist", display_name="石坚", is_true_identity=True)
        ],
    )
    state.commit(
        StateWrites(
            locations=[existing_loc],
            characters=[existing_char],
        )
    )
    return state, build_services(
        state=state,
        gateway=FakeGateway({}),
        settings=Settings(import_max_calls=12, import_chunk_chars=600),
    )


def _chunk_extractions() -> list[ImportChunkExtraction]:
    # 构造覆盖 >=55 个实体、跨分块去重、复用意图与秘密 Fact 的 3 个分块响应
    chunk1 = ImportChunkExtraction(
        locations=[
            ExtractedLocationDraft(
                name="黑铁古镇",  # 与世界已有地点重名 -> reuse_existing
                kind="city",
                description="重复出现的古镇描述。",
            ),
            *[
                ExtractedLocationDraft(
                    name=f"赤炎分舵_{i}",
                    kind="site",
                    parent_name="黑铁古镇",
                    controlled_by_name="炎阳门" if i % 2 == 0 else "寒霜谷",
                    danger_level=(i % 4) + 1,
                    description=f"第 {i} 号炎域据点。",
                )
                for i in range(1, 10)
            ],
        ],
        factions=[
            ExtractedFactionDraft(
                name="炎阳门",
                description="主修火属功法的古老宗门。",
                hq_location_name="赤炎分舵_2",
                size_level=4,
                members=[
                    ExtractedFactionMemberDraft(character_name="石坚", rank="外门锻造"),
                    ExtractedFactionMemberDraft(character_name="林焰", rank="少主"),
                ],
                relations={"寒霜谷": "hostile"},
            ),
            ExtractedFactionDraft(
                name="寒霜谷",
                description="极北冰系势力。",
                hq_location_name="赤炎分舵_1",
                size_level=3,
                relations={"炎阳门": "hostile"},
            ),
            *[
                ExtractedFactionDraft(
                    name=f"商盟_{i}",
                    description=f"分盟 {i}",
                    size_level=2,
                )
                for i in range(1, 5)
            ],
        ],
        characters=[
            ExtractedCharacterDraft(
                name="石坚",  # 复用世界已有角色 -> reuse_existing
                location_name="黑铁古镇",
            ),
            ExtractedCharacterDraft(
                name="林焰",
                tier_level="protagonist",
                location_name="赤炎分舵_2",
                identity="炎阳门少主",
                relationships=[
                    ExtractedRelationshipDraft(
                        target_name="苏清雪",
                        trust=30,
                        impression="冰火相克却各有所图",
                    )
                ],
            ),
            *[
                ExtractedCharacterDraft(
                    name=f"宗门弟子_{i}",
                    tier_level="minor",
                    location_name="赤炎分舵_1",
                    identity=f"第 {i} 队巡山弟子",
                )
                for i in range(1, 14)
            ],
        ],
    )

    chunk2 = ImportChunkExtraction(
        # 跨分块重复人物：验证与 chunk1 中的林焰合并去重
        characters=[
            ExtractedCharacterDraft(
                name="林焰",
                location_name="赤炎分舵_2",
                abilities=["焚天掌"],
                traits=["重情重义"],
            ),
            ExtractedCharacterDraft(
                name="苏清雪",
                tier_level="major",
                location_name="赤炎分舵_1",
                identity="寒霜谷圣女",
            ),
            *[
                ExtractedCharacterDraft(
                    name=f"散修_{i}",
                    tier_level="extra",
                    location_name="赤炎分舵_3",
                    identity=f"江湖散修 {i}",
                )
                for i in range(1, 13)
            ],
        ],
        items=[
            ExtractedItemDraft(
                name="地心火莲",
                kind="material",
                unique=True,
                holder_name="林焰",
                public_description="千年一现的火系灵药。",
            ),
            *[
                ExtractedItemDraft(
                    name=f"玄铁重剑_{i}",
                    kind="artifact",
                    location_name="赤炎分舵_2",
                    public_description=f"制式玄铁兵刃 {i} 号。",
                )
                for i in range(1, 10)
            ],
        ],
    )

    chunk3 = ImportChunkExtraction(
        secret_facts=[
            ExtractedSecretFactDraft(
                content="林焰体内封印着灭世异火残魂",
                subject_names=["林焰"],
                known_by_names=["石坚"],
                keywords=["灭世异火残魂"],
                critical=True,
            ),
            ExtractedSecretFactDraft(
                content="寒霜谷地底压着上古冰龙骨",
                subject_names=["寒霜谷"],
                known_by_names=["苏清雪"],
                keywords=["上古冰龙骨"],
                critical=False,
            ),
            ExtractedSecretFactDraft(
                content="炎阳门太上长老十年前已陨落",
                subject_names=["炎阳门"],
                known_by_names=["林焰"],
                keywords=["太上长老陨落"],
                critical=True,
            ),
        ]
    )
    return [chunk1, chunk2, chunk3]


async def test_chunked_lore_import_budget_dedup_commit_and_rollback(
    tmp_path: Path,
) -> None:
    state, _ = _make_base_world(tmp_path)
    extractions = _chunk_extractions()
    call_idx = 0

    def handle_chunk(
        _messages: list[dict[str, Any]],
    ) -> ImportChunkExtraction:
        nonlocal call_idx
        out = extractions[min(call_idx, len(extractions) - 1)]
        call_idx += 1
        return out

    gateway = FakeGateway({ImportChunkExtraction: handle_chunk})
    services = build_services(
        state=state,
        gateway=gateway,
        settings=Settings(import_max_calls=12, import_chunk_chars=600),
    )
    services.history.ensure_repo()
    baseline_commits = services.history.list_commits()
    pre_sha = baseline_commits[0].sha

    # 构造刚好切为 3 块的设定长文本（每段 > 350 字符，chunk_size=600 时拆成 3 块）
    para_a = "第一卷炎域宗门地理。" + "炎阳门盘踞赤炎分舵与黑铁古镇。" * 25
    para_b = "第二卷玄冰秘宝与百态散修。" + "苏清雪镇守寒霜谷并与林焰相争。" * 25
    para_c = "第三卷宗门暗线秘辛。" + "林焰体内封印与炎阳门长老真相。" * 25
    raw_text = f"{para_a}\n\n{para_b}\n\n{para_c}"

    # 1. 受 max_calls=1 预算限制先抽 1 块
    partial = await services.importer.extract(
        ImportExtractRequest(
            raw_text=raw_text,
            chunk_size=600,
            max_calls=1,
        )
    )
    assert partial.total_chunks == 3
    assert partial.processed_chunks == 1
    assert partial.completed is False
    assert partial.next_chunk_index == 1

    # 2. 断点续抽剩余 2 块（沿用 existing_draft）
    resumed = await services.importer.extract(
        ImportExtractRequest(
            raw_text=raw_text,
            chunk_size=600,
            start_chunk_index=partial.next_chunk_index,
            max_calls=5,
            existing_draft=partial.draft,
        )
    )
    assert resumed.completed is True
    draft = resumed.draft

    # 验证既有实体复用与跨分块去重合并
    reused_loc = next(x for x in draft.locations if x.name == "黑铁古镇")
    assert reused_loc.action == "reuse_existing"
    assert reused_loc.existing_id == "loc_exist"

    reused_char = next(x for x in draft.characters if x.name == "石坚")
    assert reused_char.action == "reuse_existing"
    assert reused_char.existing_id == "char_exist"

    linyan_entries = [x for x in draft.characters if x.name == "林焰"]
    assert len(linyan_entries) == 1
    assert "焚天掌" in linyan_entries[0].abilities
    assert len(draft.characters) >= 26
    assert len(draft.locations) == 10
    assert len(draft.factions) == 6
    assert len(draft.items) == 10
    assert len(draft.facts) == 3

    # 3. 单事务原子入库 + 时光机一键回滚
    commit_res = await services.importer.commit(ImportCommitRequest(draft=draft))
    assert commit_res.created_locations == 9
    assert commit_res.created_factions == 6
    assert commit_res.created_items == 10
    assert commit_res.created_characters >= 25
    assert commit_res.created_facts == 3
    assert commit_res.reused_count == 2
    assert commit_res.commit_sha is not None

    # 秘密事实绝不进公开 Lorebook，且已知者正确解析
    lore = services.state.load_lorebook()
    lore_blob = " ".join(e.content for e in lore.entries)
    assert "灭世异火残魂" not in lore_blob
    assert "上古冰龙骨" not in lore_blob

    facts = services.state.list_facts()
    secret_lin = next(f for f in facts if "灭世异火残魂" in f.content)
    assert secret_lin.secrecy == "secret"
    assert "char_exist" in secret_lin.known_by

    # 验证单事务引用完整性全部通过（触发全量引用校验证明无悬空 ID）
    services.state._validate_referential_integrity_locked(
        StateWrites(characters=services.state.list_characters())
    )

    # 时光机一键回滚到导入前快照
    services.history.restore(pre_sha)
    assert len(services.state.list_facts()) == 0 or not any(
        "灭世异火残魂" in f.content for f in services.state.list_facts()
    )
    assert not any(
        c.immutable_core.name == "林焰"
        for c in services.state.list_characters()
    )


async def test_workbench_search_references_graphs_inbox_and_batch_proposals(
    tmp_path: Path,
) -> None:
    data_dir = tmp_path / "stress_data"
    generate_stress_world(
        data_dir,
        seed=7,
        character_count=300,
        location_count=30,
        faction_count=10,
        item_count=60,
        scene_count=40,
    )
    state = StateManager(data_dir)
    state.ensure_dirs()
    state.ensure_manifest()

    chars = state.list_characters()
    locs = state.list_locations()
    facs = state.list_factions()
    target_char = chars[0]
    target_loc = locs[0]
    target_fac = facs[0]

    # 补充一条叙事弧线 + 场景绑定 + 事件 + 冲突钩子 + 待审批提案用于全接口联调
    sc0 = state.list_scenes()[0].model_copy(update={"arc_id": "arc_01"})
    vol_lib = VolumeLibrary(
        volumes=[
            Volume(
                id="vol_01",
                title="第一卷",
                arcs=[
                    Arc(
                        id="arc_01",
                        title="风起青萍",
                        scene_ids=[sc0.scene_id],
                    )
                ],
            )
        ]
    )
    evt = WorldEvent(
        id="evt_wb_01",
        day=3,
        kind="sim_step",
        summary=f"{target_char.immutable_core.name} 在 {target_loc.name} 偶得奇物",
        participant_ids=[target_char.id],
        location_id=target_loc.id,
        fact_ids=[],
    )
    timeline = Timeline(
        entries=[
            TimelineEntry(
                id="timeline_01",
                start_day=1,
                end_day=4,
                days_elapsed=3,
                time_desc="三日风波",
                briefs=[],
                conflict_hooks=[
                    ConflictHook(
                        id="hook_01",
                        kind="commitment_due",
                        priority=5,
                        title="约定将届",
                        location_id=target_loc.id,
                        location_name=target_loc.name,
                        participant_ids=[target_char.id, chars[1].id],
                        initial_conflict="限期将近，各方齐聚山门讨要说法。",
                        arc_id="arc_01",
                        created_day=3,
                    )
                ],
            )
        ]
    )
    prop_ok = Proposal(
        id="prop_ok",
        kind="breakthrough",
        title=f"{target_char.immutable_core.name} 临阵破境",
        summary="积累深厚，申请破境。",
        source="world_sim",
        created_day=3,
        payload={"character_id": target_char.id, "new_tier": "炼神境"},
    )
    prop_rej = Proposal(
        id="prop_rej",
        kind="death",
        title="路人甲意外身亡",
        summary="暂缓。",
        source="world_sim",
        created_day=3,
        payload={"character_id": chars[2].id, "reason": "意外"},
    )
    state.commit(
        StateWrites(
            scenes=[sc0],
            volumes=vol_lib,
            timeline=timeline,
            event_chunks=[EventChunk(chunk_index=1, events=[evt])],
            proposals=[prop_ok, prop_rej],
        )
    )

    services = build_services(state=state, gateway=FakeGateway({}))
    app = create_app()
    app.state.services = services

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        # 1. 统一检索覆盖 character / location / faction / event
        search_res = await client.get(
            "/api/workbench/search",
            params={"q": target_char.immutable_core.name, "limit": 50},
        )
        assert search_res.status_code == 200
        hits = search_res.json()["hits"]
        assert any(
            h["kind"] == "character" and h["id"] == target_char.id for h in hits
        )
        assert any(h["kind"] == "event" and h["id"] == evt.id for h in hits)

        # 2. 双向引用详情
        ref_res = await client.get(
            f"/api/workbench/references/character/{target_char.id}"
        )
        assert ref_res.status_code == 200
        assert ref_res.json()["id"] == target_char.id
        assert len(ref_res.json()["references"]) >= 1

        # 3. 300 人关系子图默认上限截断 + 过滤收窄
        rel_full = await client.get(
            "/api/workbench/relations/graph",
            params={"limit": 80},
        )
        assert rel_full.status_code == 200
        rel_data = rel_full.json()
        assert rel_data["total_matching_characters"] == 300
        assert rel_data["truncated"] is True
        assert len(rel_data["nodes"]) <= 80

        rel_fac = await client.get(
            "/api/workbench/relations/graph",
            params={"faction_id": target_fac.id, "limit": 80},
        )
        assert rel_fac.status_code == 200
        assert all(
            target_fac.id in n["faction_ids"] for n in rel_fac.json()["nodes"]
        )

        rel_arc = await client.get(
            "/api/workbench/relations/graph",
            params={"arc_id": "arc_01", "limit": 80},
        )
        assert rel_arc.status_code == 200
        arc_node_ids = {n["id"] for n in rel_arc.json()["nodes"]}
        assert arc_node_ids == set(sc0.participants)

        # 4. 势力图谱、地点舆图、收件箱钩子
        fac_res = await client.get("/api/workbench/factions/graph")
        assert fac_res.status_code == 200
        assert len(fac_res.json()["nodes"]) == 10

        loc_res = await client.get("/api/workbench/locations/map")
        assert loc_res.status_code == 200
        assert len(loc_res.json()["locations"]) == 30

        inbox_res = await client.get("/api/workbench/inbox")
        assert inbox_res.status_code == 200
        inbox_data = inbox_res.json()
        assert len(inbox_data["pending_proposals"]) == 2
        assert inbox_data["hooks"][0]["hook"]["id"] == "hook_01"

        # 5. 批量提案审批（1 采纳 + 1 驳回 + 1 不存在错位隔离）
        batch_res = await client.post(
            "/api/proposals/batch-resolve",
            json={
                "items": [
                    {"proposal_id": "prop_ok", "decision": "accept"},
                    {"proposal_id": "prop_rej", "decision": "reject"},
                    {"proposal_id": "prop_missing", "decision": "accept"},
                ]
            },
        )
        assert batch_res.status_code == 200
        bdata = batch_res.json()
        assert set(bdata["resolved_ids"]) == {"prop_ok", "prop_rej"}
        assert len(bdata["failed"]) == 1
        assert bdata["failed"][0]["proposal_id"] == "prop_missing"

        # 确认突破已写入角色
        updated = services.state.load_character(target_char.id)
        assert updated.progression.tier == "炼神境"

        # 6. HTTP 导入端点空白文本校验（完整抽取出入库已在前一个异步用例验证）
        empty_http = await client.post(
            "/api/workbench/import/extract",
            json={"raw_text": "   "},
        )
        assert empty_http.status_code == 422
