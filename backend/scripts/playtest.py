"""M4「落日残碑」完整试玩：日常快进 → 秘境摊牌 → 破境蜕变 → 导出第一章。

流程与服务层完全一致（不含前端 UI）：
1. 宏观日常快进 N 天；
2. 创建秘境石室副本，并让三角色轮流行动；
3. 天道注入一次突发事件；
4. 喊卡结算，打印余波单、蜕变建议与破境建议，并模拟审批落盘；
5. 离线作家室以上帝视角渲染第一章 Markdown；
6. 校验全部 JSON 可解析、无 ``.tmp`` 残留。

默认调用 ``backend/.env`` 中配置的真实 STRONG_MODEL / FAST_MODEL；加
``--offline`` 可改用确定性离线桩（不调用模型、不消耗 Token）。真实试玩
建议显式传入 ``--data-dir`` 以保留存档：

    cd backend
    .venv/bin/python -m scripts.playtest --data-dir /tmp/dao_playtest
    .venv/bin/python -m scripts.playtest --offline --data-dir /tmp/dao_playtest_offline
"""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

from app.core.state_manager import StateManager
from app.schemas.agent_io import WriterOutput
from app.schemas.api import CreateSceneRequest, WriterRenderRequest
from app.schemas.scene import HiddenOpportunity
from app.schemas.world import TickingClock
from app.services.runtime import Services, build_services
from scripts.demo_flow import IGNORE, SEED_DATA_DIR, MockGateway

SCENE_ID = "scene_playtest"
PARTICIPANTS = ["char_lin", "char_zhao", "char_su"]
EVOLUTION_TARGETS = ["char_lin"]
DIVINE_EVENT = (
    "石室北侧通道轰然坍塌，气浪掀落西北角落残碑上的积灰，"
    "碑面浮出半幅模糊剑痕；南侧毒瘴推进骤然加快。"
)


class PlaytestGateway(MockGateway):
    """在 M2 Mock 基础上补齐作家室输出。"""

    async def complete_structured(
        self,
        messages: Any,
        response_model: Any,
        *,
        tier: str = "strong",
        **kwargs: Any,
    ) -> Any:
        if response_model is WriterOutput:
            return WriterOutput(
                title="第一章 落日残碑",
                markdown=(
                    "石室里没有风。\n\n"
                    "林渊按住剑柄，听见毒瘴在门外合拢。三道人影隔着玉瓶对峙，"
                    "谁都没有先动。"
                ),
            )
        return await super().complete_structured(
            messages,
            response_model,
            tier=tier,
            **kwargs,
        )


def _print_header(title: str) -> None:
    print(f"\n=== {title} ===")


def _print_event(event_name: str, data: dict[str, Any]) -> None:
    if event_name == "actor_picked":
        print(f"  [选角] 第 {data['turn']} 轮：{data['actor_name']}")
    elif event_name == "char_acted":
        print(f"  [内心] {data['thought']}")
        print(f"  [意图] {data['action_intent']}")
        if data["speech"]:
            print(f"  [台词] {data['speech']}")
    elif event_name == "turn_done":
        event = data["event"]
        print(f"  [裁判] {event['referee_result']}")
        diff = event.get("state_diff") or {}
        if diff.get("character_updates"):
            statuses = json.dumps(
                diff["character_updates"],
                ensure_ascii=False,
            )
            print(f"  [状态] {statuses}")
        if diff.get("scene_local_state"):
            items = json.dumps(diff["scene_local_state"], ensure_ascii=False)
            print(f"  [物品] {items}")
        if event.get("triggered_opportunity_id"):
            print(f"  [机缘] 触发 {event['triggered_opportunity_id']}")


def _prepare_data_dir(
    data_dir: Path | None,
) -> tuple[Path, tempfile.TemporaryDirectory[str] | None]:
    temporary: tempfile.TemporaryDirectory[str] | None = None
    if data_dir is None:
        temporary = tempfile.TemporaryDirectory(prefix="dao_playtest_")
        target = Path(temporary.name) / "data"
    else:
        target = data_dir.expanduser().resolve()
        if target.exists() and any(target.iterdir()):
            raise SystemExit(f"数据目录非空，拒绝覆盖：{target}")
    target.mkdir(parents=True, exist_ok=True)
    shutil.copytree(SEED_DATA_DIR, target, dirs_exist_ok=True, ignore=IGNORE)
    return target, temporary


async def _run_turns(
    services: Services,
    state: StateManager,
    turns: int,
    inject_after: int,
) -> None:
    _print_header(f"秘境摊牌：{turns} 轮推演")
    for index in range(turns):
        if index == inject_after:
            _print_header("天道干预")
            injected = await services.stage.inject(SCENE_ID, DIVINE_EVENT)
            print(f"  turn={injected.turn}：{injected.referee_result}")

        # 前三轮强制轮换，保证每个角色都开口；之后交给自动选角。
        forced = PARTICIPANTS[index % len(PARTICIPANTS)] if index < 3 else None
        print(f"\n--- 第 {index + 1} 轮 ---")
        async for event in services.stage.next_turn(
            SCENE_ID,
            forced_actor_id=forced,
        ):
            _print_event(event.name, event.data)

    scene = state.load_scene(SCENE_ID)
    print(f"\n本场累计事件：{len(scene.events)}")


async def _settle_and_approve(
    services: Services,
    state: StateManager,
) -> tuple[dict[str, Any], dict[str, Any]]:
    _print_header("喊卡软着陆与建议单")
    settlement = await services.settle.settle(
        SCENE_ID,
        trigger_evolution_ids=EVOLUTION_TARGETS,
    )
    print(f"[余波综述] {settlement.aftermath.summary}")
    for note in settlement.aftermath.character_notes:
        print(f"  - {note.character_id}：{note.note}")
    print("[公开传闻建议]")
    for rumor_id in settlement.aftermath.obsolete_rumor_ids:
        print(f"  下架：{rumor_id}")
    for proposal in settlement.aftermath.new_rumors:
        print(f"  新增（{proposal.ttl_days} 天）：{proposal.content}")

    print("[蜕变建议]")
    for character_id, proposal in settlement.evolution_proposals.items():
        print(
            f"  - {character_id}：{proposal.identity}｜{proposal.temperament}\n"
            f"    理由：{proposal.reason}"
        )
    print("[破境建议]")
    if not settlement.progression_proposals:
        print(
            "  （本场未满足角色硬瓶颈条件：需获得筑基丹，"
            "或经历一次生死边缘的剑意顿悟）"
        )
    for character_id, proposal in settlement.progression_proposals.items():
        print(
            f"  - {character_id}：{proposal.current.tier} "
            f"({proposal.current.exp_progress}/100) -> "
            f"破境后境界（由作者填写，"
            f"{proposal.proposed.exp_progress}/100）"
        )

    # 模拟前端审批：作者确认后通过 PATCH 落盘。这里直接在服务层保存。
    for character_id, proposal in settlement.evolution_proposals.items():
        character = state.load_character(character_id)
        character.evolving_profile = proposal.to_evolving_profile()
        state.save_character(character)
    for character_id, proposal in settlement.progression_proposals.items():
        character = state.load_character(character_id)
        # 模拟前端审批：破境必须由作者填写新的境界名，不能沿用旧 tier。
        proposed = proposal.proposed.model_copy(deep=True)
        proposed.tier = f"{proposed.tier}·破境"
        character.progression = proposed
        state.save_character(character)

    return (
        {
            character_id: proposal.model_dump(mode="json")
            for character_id, proposal in settlement.evolution_proposals.items()
        },
        {
            character_id: proposal.model_dump(mode="json")
            for character_id, proposal in settlement.progression_proposals.items()
        },
    )


def _verify(data_dir: Path, chapter_path: Path) -> None:
    for path in data_dir.rglob("*.json"):
        json.loads(path.read_text(encoding="utf-8"))
    assert not list(data_dir.rglob("*.tmp")), list(data_dir.rglob("*.tmp"))
    assert chapter_path.is_file(), chapter_path
    markdown = chapter_path.read_text(encoding="utf-8")
    assert markdown.startswith("# "), markdown[:40]
    scene = json.loads(
        (data_dir / "scenes" / f"{SCENE_ID}.json").read_text(encoding="utf-8")
    )
    assert scene["status"] == "SETTLED", scene["status"]
    assert scene["aftermath"] is not None
    assert any(
        event["type"] == "DIVINE_INJECT" for event in scene["events"]
    )


async def run(
    *,
    data_dir: Path | None,
    real: bool,
    days: int,
    turns: int,
    word_count: int,
    inject_after: int | None,
) -> int:
    if days < 1:
        print("--days 必须至少为 1", file=sys.stderr)
        return 2
    if turns < 1:
        print("--turns 必须至少为 1", file=sys.stderr)
        return 2
    if not 200 <= word_count <= 20000:
        print("--word-count 必须在 200~20000 之间", file=sys.stderr)
        return 2

    target, temporary = _prepare_data_dir(data_dir)
    state = StateManager(target)
    services = (
        build_services(state=state)
        if real
        else build_services(state=state, gateway=PlaytestGateway())
    )

    try:
        _print_header("宏观日常快进")
        daily = await services.daily.timeskip(days)
        print(
            f"第 {daily.timeline_entry.start_day} 天 → "
            f"第 {daily.timeline_entry.end_day} 天"
        )
        for brief in daily.timeline_entry.briefs:
            print(
                f"  - {brief.name}（经验 {brief.exp_progress}/100"
                f"{'，已锁瓶颈' if brief.bottleneck_locked else ''}）："
                f"{brief.brief}"
            )

        scene = services.stage.create_scene(
            CreateSceneRequest(
                scene_id=SCENE_ID,
                mode="DUNGEON",
                location="秘境石室",
                participants=PARTICIPANTS,
                initial_conflict=(
                    "石室中央石台上放着一只玉瓶，三人同时抵达；"
                    "西北角落立着一块落满灰尘的焦黑残碑。"
                ),
                override_rules="秘境内空间紊乱，所有传音符彻底失效；灵力消耗速度加倍。",
                hidden_truth=(
                    "落日秘境是上古剑修设下的养蛊场："
                    "筑基丹涂有慢性散功毒；出口传送阵只能承受两人；"
                    "真正的机缘藏在焦黑残碑里。"
                ),
                secret_keywords=["养蛊场", "散功毒", "传送阵"],
                local_state={
                    "环境": "毒瘴正从门缝渗入石室。",
                    "场上物件": ["石台中央的玉瓶", "西北角落的焦黑残碑"],
                },
                ticking_clocks=[
                    TickingClock(
                        id="clk_realm_collapse",
                        name="落日秘境毒瘴合拢、彻底崩塌",
                        remaining_hours=72,
                    )
                ],
                hidden_opportunities=[
                    HiddenOpportunity(
                        id="opp_1",
                        name="残缺剑意石碑",
                        trigger_condition="放弃争夺丹药并观察角落焦黑石碑",
                        reward="领悟剑意，解锁筑基瓶颈",
                    )
                ],
            )
        )
        _print_header(f"创建副本 {scene.scene_id}")

        resolved_inject_after = (
            max(1, turns // 2) if inject_after is None else inject_after
        )
        await _run_turns(
            services,
            state,
            turns,
            min(max(resolved_inject_after, 0), max(turns - 1, 0)),
        )

        evolution, progression = await _settle_and_approve(services, state)

        _print_header("离线作家室")
        chapter = await services.writer.render(
            WriterRenderRequest(
                scene_ids=[SCENE_ID],
                pov_char_id="omniscient",
                word_count=word_count,
            )
        )
        print(f"  {chapter.title} -> {chapter.path}")
        print("  " + chapter.markdown.strip().splitlines()[0])
        print("  ...")

        _verify(target, Path(chapter.path))

        print("\n=== 试玩摘要 ===")
        print(f"  存档目录：{target}")
        print(f"  角色蜕变建议：{sorted(evolution) or '无'}")
        print(f"  破境建议：{sorted(progression) or '无'}")
        print(f"  章节文件：{chapter.path}")
        print("  校验：全部 JSON 可解析，无 .tmp 残留")
        return 0
    except Exception as exc:  # noqa: BLE001 - CLI 需要打印真实失败原因
        print(f"\n试玩失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    finally:
        await services.gateway.aclose()
        if temporary is not None:
            temporary.cleanup()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="存档目录；省略时使用临时目录并在结束后清理",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="使用确定性离线桩，不调用模型、不消耗 Token",
    )
    parser.add_argument("--days", type=int, default=1, help="日常快进天数")
    parser.add_argument("--turns", type=int, default=4, help="秘境推演轮数")
    parser.add_argument(
        "--inject-after",
        type=int,
        default=None,
        help="在第几轮之后投放天道事件；默认在总轮数的一半处",
    )
    parser.add_argument(
        "--word-count",
        type=int,
        default=800,
        help="作家室目标字数",
    )
    args = parser.parse_args()
    return asyncio.run(
        run(
            data_dir=args.data_dir,
            real=not args.offline,
            days=args.days,
            turns=args.turns,
            word_count=args.word_count,
            inject_after=args.inject_after,
        )
    )


if __name__ == "__main__":
    raise SystemExit(main())
