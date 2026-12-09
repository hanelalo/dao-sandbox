"""V2.0 Milestone 25（大世界剧本、一致性审计、20k 压测与整卷试玩）验收测试。"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from app.config import FIXTURES_DIR
from app.core.state_manager import StateManager, StateWrites
from app.schemas.agent_io import DeathDiff, RealmChangeDiff, RefereeStateDiff
from app.schemas.entities import Item
from app.schemas.lore import LoreEntry
from app.schemas.scene import Scene, SceneEvent
from app.services.errors import ReadOnlyTemplateError
from app.services.runtime import build_services
from scripts.audit_consistency import audit_archive
from scripts.gen_stress_world import generate_stress_world, run_scale_benchmark
from scripts.playtest_volume import run_volume_playtest
from tests.fakes import FakeGateway


def _fresh_grand_copy(tmp_path: Path, name: str) -> Path:
    dest = tmp_path / name
    shutil.copytree(FIXTURES_DIR / "grand_martial", dest)
    return dest


def test_grand_martial_fixture_scale_activation_and_audit(tmp_path: Path) -> None:
    fixture_dir = FIXTURES_DIR / "grand_martial"
    state = StateManager(fixture_dir)
    power = state.load_power_system()
    locs = state.list_locations()
    factions = state.list_factions()
    chars = state.list_characters()
    items = state.list_items()
    facts = state.list_facts()
    volumes = state.load_volumes()
    commitments = state.list_commitments()
    threads = state.list_threads()

    assert power is not None
    assert len(power.realms) >= 10
    assert all(len(r.stages) == 9 for r in power.realms)
    assert len(locs) >= 40
    assert len(factions) >= 12
    assert len(chars) >= 60
    assert sum(1 for c in chars if c.tier_level == "major") >= 12
    assert sum(1 for c in chars if c.tier_level == "protagonist") >= 2
    assert len(items) >= 30
    assert len(facts) >= 20
    assert len(volumes.volumes) >= 1
    assert len(volumes.volumes[0].arcs) >= 3
    assert len(commitments) >= 2
    assert len(threads) >= 3

    # 通过 TemplateService 发现、只读校验并激活至临时目录
    target_state = StateManager(tmp_path / "active_world")
    target_state.ensure_dirs()
    target_state.ensure_manifest()
    services = build_services(state=target_state, gateway=FakeGateway({}))
    summaries = services.templates.list_templates()
    gm_tpl = next(item for item in summaries if item.id == "grand_martial")
    assert gm_tpl.builtin is True
    assert gm_tpl.character_count == len(chars)

    with pytest.raises(ReadOnlyTemplateError):
        services.templates.delete("grand_martial")

    services.templates.activate("grand_martial", confirm=True)
    report = audit_archive(tmp_path / "active_world")
    assert report.ok is True
    assert report.hard_errors == []


def test_audit_consistency_catches_all_six_fault_classes(tmp_path: Path) -> None:
    # 1. 引用完整性损坏
    d1 = _fresh_grand_copy(tmp_path, "fault_ref")
    loc_file = d1 / "locations" / "loc_site_01.json"
    loc_payload = json.loads(loc_file.read_text(encoding="utf-8"))
    loc_payload["parent_id"] = "loc_does_not_exist"
    loc_file.write_text(
        json.dumps(loc_payload, ensure_ascii=False), encoding="utf-8"
    )
    r1 = audit_archive(d1)
    assert any(err.code == "referential_integrity" for err in r1.hard_errors)

    # 2. 唯一物品冲突（同名 unique 重复）
    d2 = _fresh_grand_copy(tmp_path, "fault_unique_item")
    s2 = StateManager(d2)
    dup_item = Item(
        id="item_gm_dup",
        name="青莲地心炎火种",
        kind="flame",
        unique=True,
        location_id="loc_site_16",
        public_description="重复生成的青莲火种。",
    )
    s2.commit(StateWrites(items=[dup_item]))
    r2 = audit_archive(d2)
    assert any(err.code == "unique_item_conflict" for err in r2.hard_errors)

    # 3. 死者行动（ACTIVE 场景保留死者 + 死亡后继续 CHARACTER_TURN）
    d3 = _fresh_grand_copy(tmp_path, "fault_dead_actor")
    s3 = StateManager(d3)
    dead_char = s3.load_character("char_gm_015")
    dead_char.status.alive = False
    sc_dead = Scene(
        scene_id="scene_dead_test",
        mode="NORMAL",
        location="乌坦拍卖场",
        location_id="loc_site_03",
        participants=["char_gm_015", "char_gm_006"],
        initial_conflict="冲突检验",
        events=[
            SceneEvent(
                turn=1,
                type="CHARACTER_TURN",
                actor_id="char_gm_015",
                private_thought="死亡事件标记",
                action_intent="退场",
                speech="……",
                referee_result="其当场陨落。",
                state_diff=RefereeStateDiff(),
            ),
            SceneEvent(
                turn=2,
                type="CHARACTER_TURN",
                actor_id="char_gm_015",
                private_thought="死后再度出手",
                action_intent="继续出招",
                speech="我又回来了",
                referee_result="违规行动。",
                state_diff=RefereeStateDiff(),
            ),
        ],
    )
    # 给 turn=1 补上死亡 diff
    sc_dead.events[0].state_diff.deaths.append(
        DeathDiff(character_id="char_gm_015", reason="重伤身亡")
    )
    s3.commit(StateWrites(characters=[dead_char], scene=sc_dead))
    r3 = audit_archive(d3)
    assert any(err.code == "dead_character_action" for err in r3.hard_errors)

    # 4. 单场境界跳变超限
    d4 = _fresh_grand_copy(tmp_path, "fault_realm_jump")
    s4 = StateManager(d4)
    sc_jump = Scene(
        scene_id="scene_jump_test",
        status="SETTLED",
        mode="NORMAL",
        location="乌坦拍卖场",
        location_id="loc_site_03",
        participants=["char_gm_001", "char_gm_006"],
        initial_conflict="突兀连破数阶",
        events=[
            SceneEvent(
                turn=1,
                type="CHARACTER_TURN",
                actor_id="char_gm_001",
                private_thought="强行冲关",
                action_intent="连破三阶",
                speech="破！",
                referee_result="修为异常暴涨三阶。",
                state_diff=RefereeStateDiff(
                    realm_changes=[
                        RealmChangeDiff(
                            character_id="char_gm_001",
                            stage_delta=3,
                            reason="超限连破",
                        )
                    ]
                ),
            )
        ],
    )
    s4.commit(StateWrites(scene=sc_jump))
    r4 = audit_archive(d4, max_stage_gain_per_scene=1)
    assert any(err.code == "excessive_realm_jump" for err in r4.hard_errors)

    # 5. 化名真名泄露
    d5 = _fresh_grand_copy(tmp_path, "fault_persona_leak")
    s5 = StateManager(d5)
    viewer = s5.load_character("char_gm_002")
    viewer.private_memory.append("昨晚偶遇的黑袍药师竟然叫药尘子。")
    s5.commit(StateWrites(characters=[viewer]))
    r5 = audit_archive(d5)
    assert any(err.code == "persona_true_name_leak" for err in r5.hard_errors)

    # 6. 秘密 Fact 泄露至公开面
    d6 = _fresh_grand_copy(tmp_path, "fault_secret_leak")
    s6 = StateManager(d6)
    lore = s6.load_lorebook()
    lore.entries.append(
        LoreEntry(
            id="lore_bad_leak",
            title="街头异闻",
            keywords=["焚诀噬火"],
            content="大街小巷都在议论焚诀噬火的奥秘。",
            visibility="public",
        )
    )
    (d6 / "lorebook.json").write_text(
        json.dumps(lore.model_dump(mode="json"), ensure_ascii=False),
        encoding="utf-8",
    )
    r6 = audit_archive(d6)
    assert any(err.code == "secret_fact_leak" for err in r6.hard_errors)


async def test_scale_benchmark_300_chars_1000_scenes_20000_events(
    tmp_path: Path,
) -> None:
    stress_dir = tmp_path / "stress_20k"
    stats = generate_stress_world(
        stress_dir,
        seed=42,
        character_count=300,
        location_count=60,
        faction_count=20,
        item_count=200,
        scene_count=1000,
        event_count=20000,
    )
    assert stats["events"] == 20000
    metrics = await run_scale_benchmark(stress_dir)
    assert metrics["cold_start_s"] <= 3.0
    assert metrics["context_build_ms"] <= 50.0
    assert metrics["next_turn_ms"] <= 200.0


async def test_volume_playtest_50_scenes_20_timeskips_parallel_stages_and_audit(
    tmp_path: Path,
) -> None:
    summary = await run_volume_playtest(tmp_path / "vol_playtest")
    assert summary["scenes_settled"] >= 50
    assert summary["timeskips"] >= 20
    assert summary["max_concurrent_active_scenes"] >= 3
    assert summary["commitment_hooks_fired"] >= 1
    assert summary["scene1_recalled_at_scene50"] is True
    assert summary["chapter_word_count"] > 0
    assert summary["audit_ok"] is True
    assert summary["audit_hard_errors"] == 0
