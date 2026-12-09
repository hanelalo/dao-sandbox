"""V2.0 M25 长线整卷试玩脚本：>=50 场次、>=20 次快进、>=3 路并行舞台与一致审计。"""

from __future__ import annotations

import asyncio
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.config import FIXTURES_DIR, Settings  # noqa: E402
from app.core.state_manager import StateManager, StateWrites  # noqa: E402
from app.schemas.agent_io import (  # noqa: E402
    AftermathSummaryOutput,
    CharacterActionOutput,
    PickActorOutput,
    PublicRumorsOutput,
    RefereeOutput,
    RefereeStateDiff,
    ReflectionOutput,
    StageSummaryOutput,
    WriterOutput,
)
from app.schemas.api import CreateSceneRequest, WriterRenderRequest  # noqa: E402
from app.schemas.sim import (  # noqa: E402
    CharacterSimBatchOutput,
    FactionSimBatchOutput,
    WorldSimTimeskipRequest,
)
from app.services.runtime import build_services  # noqa: E402
from scripts.audit_consistency import audit_archive  # noqa: E402
from tests.fakes import FakeGateway  # noqa: E402

_CHAR_ID_PATTERN = re.compile(r"char_gm_\d{3}")
_SCENE1_MARKER = "玄铁古尺初鸣炎城演武场"


def _build_offline_gateway() -> FakeGateway:
    turn_seq = [0]

    def pick_actor(messages: list[dict[str, Any]]) -> PickActorOutput:
        joined = "\n".join(m.get("content", "") for m in messages[-2:])
        found = _CHAR_ID_PATTERN.findall(joined)
        actor_id = found[0] if found else "char_gm_001"
        return PickActorOutput(actor_id=actor_id)

    def char_act(messages: list[dict[str, Any]]) -> CharacterActionOutput:
        turn_seq[0] += 1
        seq = turn_seq[0]
        joined = "\n".join(m.get("content", "") for m in messages)
        if _SCENE1_MARKER in joined:
            return CharacterActionOutput(
                thought=f"第{seq}手密思：此刻当稳住心神，牢记演武场起点。",
                action_intent=f"紧握重尺，正值{_SCENE1_MARKER}之际沉声应价",
                speech=f"今日{_SCENE1_MARKER}，这一场拍卖与较量我接下了。",
            )
        return CharacterActionOutput(
            thought=f"第{seq}手密思：顺势试探对方深浅，静观其变。",
            action_intent="拱手抱拳，暗运炎气戒备",
            speech="诸位道友请了，各凭本事吧。",
        )

    def referee(messages: list[dict[str, Any]]) -> RefereeOutput:
        joined = "\n".join(m.get("content", "") for m in messages)
        if _SCENE1_MARKER in joined:
            return RefereeOutput(
                referee_result=(
                    f"场间气机激荡，{_SCENE1_MARKER}，引得四方注目。"
                ),
                state_diff=RefereeStateDiff(),
            )
        return RefereeOutput(
            referee_result="双方气劲交锋一触即分，局势逐渐明朗。",
            state_diff=RefereeStateDiff(),
        )

    def aftermath(messages: list[dict[str, Any]]) -> AftermathSummaryOutput:
        joined = "\n".join(m.get("content", "") for m in messages)
        if _SCENE1_MARKER in joined:
            summary = f"{_SCENE1_MARKER}，萧烬于乌坦拍卖场立下历练之始。"
        else:
            summary = "本场风波暂歇，众人各自散去筹谋下一步行动。"
        return AftermathSummaryOutput(
            summary=summary,
            scene_beats=[summary],
            character_notes=[],
            fact_reveal_proposals=[],
            thread_suggestions=[],
        )

    def reflect(messages: list[dict[str, Any]]) -> ReflectionOutput:
        joined = "\n".join(m.get("content", "") for m in messages)
        if _SCENE1_MARKER in joined:
            note = f"{_SCENE1_MARKER}：乌坦立誓起点，须牢记今日之势。"
        else:
            note = "经历此战之后对各方势力虚实更有把握。"
        return ReflectionOutput(
            memory_summary=note,
            memory_note=note,
            importance=5 if _SCENE1_MARKER in joined else 3,
            updated_worldview="炎域弱肉强食，唯实力与守诺并行方能长久。",
            updated_goal="按部就班历练破境，稳步迎向三年之约。",
        )

    return FakeGateway(
        {
            PickActorOutput: pick_actor,
            CharacterActionOutput: char_act,
            RefereeOutput: referee,
            AftermathSummaryOutput: aftermath,
            PublicRumorsOutput: lambda _m: PublicRumorsOutput(
                obsolete_rumor_ids=[],
                new_rumors=[],
            ),
            ReflectionOutput: reflect,
            StageSummaryOutput: lambda _m: StageSummaryOutput(
                summary="过往历练风云尽化心中沉淀，少年气度日渐沉凝。",
            ),
            FactionSimBatchOutput: lambda _m: FactionSimBatchOutput(results=[]),
            CharacterSimBatchOutput: lambda _m: CharacterSimBatchOutput(
                results=[]
            ),
            WriterOutput: lambda _m: WriterOutput(
                title="第一卷·边城淬火合集",
                markdown=(
                    "# 第一卷·边城淬火\n\n"
                    "乌坦炎城风起云涌，纳兰璃自玄剑宗俯瞰东荒局势，"
                    "而炎域各地的试炼正暗流汹涌。"
                ),
            ),
        }
    )


async def run_volume_playtest(work_dir: Path | None = None) -> dict[str, Any]:
    """在独立沙盒目录中执行一整卷（50 场景 / 20 次快进 / 3 路并行）推演并审计。"""
    if work_dir is None:
        with tempfile.TemporaryDirectory(prefix="dao_playtest_vol_") as tmp:
            return await _run_volume_impl(Path(tmp) / "data")
    return await _run_volume_impl(work_dir)


async def _run_volume_impl(data_dir: Path) -> dict[str, Any]:
    if data_dir.exists():
        shutil.rmtree(data_dir)
    shutil.copytree(FIXTURES_DIR / "grand_martial", data_dir)

    state = StateManager(data_dir)
    state.ensure_dirs()
    state.ensure_manifest()
    services = build_services(
        state=state,
        gateway=_build_offline_gateway(),
        settings=Settings(timeskip_max_calls=8),
    )

    assert services.repo is not None
    # 构建轮换演员组（排除有未公开化名互动的特殊搭配以避免触发隔离干扰）
    roster_pairs = [
        ("char_gm_001", "char_gm_006", "loc_site_03", "乌坦拍卖场"),
        ("char_gm_001", "char_gm_007", "loc_city_yao", "百草药都"),
        ("char_gm_001", "char_gm_009", "loc_city_sha", "赤沙哨城"),
        ("char_gm_001", "char_gm_010", "loc_site_23", "天焚总舵"),
        ("char_gm_002", "char_gm_005", "loc_city_jian", "云岚剑都"),
        ("char_gm_001", "char_gm_011", "loc_site_10", "天工锻炉"),
        ("char_gm_001", "char_gm_014", "loc_city_di", "炎京帝城"),
    ]

    settled_count = 0
    timeskip_count = 0
    commitment_hooks_fired = 0
    max_concurrent_active = 1
    arc_plan = [("arc_01", 18), ("arc_02", 17), ("arc_03", 15)]

    # 1. 第 1 场（Scene 1）：植入核心标记并钉住，后续第 50 场验证长程召回
    sc1 = services.stage.create_scene(
        CreateSceneRequest(
            mode="NORMAL",
            arc_id="arc_01",
            location="乌坦拍卖场",
            location_id="loc_site_03",
            participants=["char_gm_001", "char_gm_006"],
            initial_conflict=(
                f"{_SCENE1_MARKER}，少年手按重尺在拍卖行竞价立威。"
            ),
        )
    )
    async for _ev in services.stage.next_turn(sc1.scene_id):
        pass
    await services.settle.settle(sc1.scene_id)
    settled_count += 1

    # 将 Scene 1 总结事件标记为萧烬的 pinned 记忆指针，验证经过 >30 场压缩后仍能召回
    ch1 = services.state.load_character("char_gm_001")
    matched_ref = next(
        (ref for ref in ch1.memories if _SCENE1_MARKER in ref.note),
        None,
    )
    assert matched_ref is not None, "第 1 场结算未能生成核心记忆指针"
    if not matched_ref.pinned:
        matched_ref.pinned = True
        matched_ref.importance = 5
        services.state.commit(StateWrites(characters=[ch1]))

    # 2. 多舞台 3 路并行实测（同时激活 3 个参与者完全不重叠的场景并并发推进）
    parallel_defs = [
        ("char_gm_001", "char_gm_006", "loc_site_03", "乌坦拍卖场", "arc_01"),
        ("char_gm_002", "char_gm_005", "loc_city_jian", "云岚剑都", "arc_01"),
        ("char_gm_009", "char_gm_010", "loc_city_sha", "赤沙哨城", "arc_01"),
    ]
    parallel_scenes = [
        services.stage.create_scene(
            CreateSceneRequest(
                mode="NORMAL",
                arc_id=arc_id,
                location=loc_name,
                location_id=loc_id,
                participants=[p1, p2],
                initial_conflict=f"三线并行风波：{loc_name}各方同时起势。",
            )
        )
        for p1, p2, loc_id, loc_name, arc_id in parallel_defs
    ]
    active_now = [
        sc for sc in services.repo.list_scenes() if sc.status == "ACTIVE"
    ]
    max_concurrent_active = max(max_concurrent_active, len(active_now))

    async def _run_one_turn(scene_id: str) -> None:
        async for _ev in services.stage.next_turn(scene_id):
            pass

    await asyncio.gather(*[_run_one_turn(sc.scene_id) for sc in parallel_scenes])
    for sc in parallel_scenes:
        await services.settle.settle(sc.scene_id)
        settled_count += 1

    # 3. 继续推进整卷余下 46 场戏（累计 >= 50 场）并穿插 >= 20 次宏观快进
    remaining_by_arc = [
        ("arc_01", 14),  # 1 + 3 + 14 = 18
        ("arc_02", 17),
        ("arc_03", 15),
    ]
    scene1_recalled_at_scene50 = False
    scene_seq = 4  # 已完成 1 + 3 = 4 场

    for arc_id, count in remaining_by_arc:
        for _ in range(count):
            scene_seq += 1
            if scene_seq == 50:
                p1, p2, lid, lname = (
                    "char_gm_001",
                    "char_gm_002",
                    "loc_site_06",
                    "青云演武殿",
                )
            else:
                p1, p2, lid, lname = roster_pairs[scene_seq % len(roster_pairs)]

            sc = services.stage.create_scene(
                CreateSceneRequest(
                    mode="NORMAL",
                    arc_id=arc_id,
                    location=lname,
                    location_id=lid,
                    participants=[p1, p2],
                    initial_conflict=f"第 {scene_seq} 场历练交锋于{lname}。",
                )
            )
            async for _ev in services.stage.next_turn(sc.scene_id):
                pass

            if scene_seq == 50:
                world_now = services.repo.get_world()
                xiao_jin = services.repo.get_character("char_gm_001")
                recalled = services.memory.recall(
                    xiao_jin,
                    services.repo.get_scene(sc.scene_id),
                    current_day=world_now.clock.current_day,
                )
                messages = services.context.build_character_messages(
                    world_now,
                    xiao_jin,
                    services.repo.get_scene(sc.scene_id),
                    memory_block_override=recalled.text,
                )
                full_prompt = "\n".join(m["content"] for m in messages)
                scene1_recalled_at_scene50 = _SCENE1_MARKER in full_prompt

            await services.settle.settle(sc.scene_id)
            settled_count += 1

            # 在场景间隙穿插 20+ 次宏观快进（每次 5 天 -> 总跨度 > 100 天触发约定钩子）
            if timeskip_count < 21 and scene_seq % 2 == 0:
                ts_payload = await services.world_sim.timeskip(
                    WorldSimTimeskipRequest(days=5)
                )
                timeskip_count += 1
                commitment_hooks_fired += sum(
                    1
                    for hk in ts_payload.conflict_hooks
                    if hk.kind == "commitment_due"
                )

    while timeskip_count < 21:
        ts_payload = await services.world_sim.timeskip(
            WorldSimTimeskipRequest(days=5)
        )
        timeskip_count += 1
        commitment_hooks_fired += sum(
            1
            for hk in ts_payload.conflict_hooks
            if hk.kind == "commitment_due"
        )

    # 4. 按弧线以限知视角成书（纳兰璃 POV，不得泄露秘密 Fact）
    writer_res = await services.writer.render(
        WriterRenderRequest(
            arc_id="arc_01",
            pov_char_id="char_gm_002",
            word_count=1000,
        )
    )

    # 5. 全盘一致性审计
    report = audit_archive(data_dir)
    final_world = services.repo.get_world()

    return {
        "data_dir": str(data_dir),
        "scenes_settled": settled_count,
        "timeskips": timeskip_count,
        "final_day": final_world.clock.current_day,
        "max_concurrent_active_scenes": max_concurrent_active,
        "commitment_hooks_fired": commitment_hooks_fired,
        "scene1_recalled_at_scene50": scene1_recalled_at_scene50,
        "chapter_id": writer_res.chapter.chapter_id,
        "chapter_word_count": writer_res.chapter.word_count,
        "audit_ok": report.ok,
        "audit_hard_errors": len(report.hard_errors),
        "events_total": report.stats.get("events", 0),
        "arcs_planned": len(arc_plan),
    }


def main() -> int:
    summary = asyncio.run(run_volume_playtest())
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    assert summary["scenes_settled"] >= 50
    assert summary["timeskips"] >= 20
    assert summary["max_concurrent_active_scenes"] >= 3
    assert summary["scene1_recalled_at_scene50"] is True
    assert summary["audit_ok"] is True
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
