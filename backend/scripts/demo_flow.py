"""M2 端到端演示：3 轮演戏 + 1 次天道注入 + 1 次喊卡结算 + 1 次 30 天快进。

默认使用确定性的 Mock LLM（无需 API Key），所有写入落在临时目录；
配置 backend/.env 后可用 ``--real`` 走真实 STRONG_MODEL / FAST_MODEL。

运行：
    cd backend
    .venv/bin/python -m scripts.demo_flow
    .venv/bin/python -m scripts.demo_flow --real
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
from app.schemas.agent_io import (
    AftermathSummaryOutput,
    CharacterActionOutput,
    CharacterStateUpdate,
    DailyBriefOutput,
    EvolutionProposal,
    PickActorOutput,
    PublicRumorsOutput,
    RefereeOutput,
    RefereeStateDiff,
    ReflectionOutput,
)
from app.schemas.api import CreateSceneRequest
from app.schemas.scene import HiddenOpportunity
from app.schemas.world import TickingClock
from app.services.runtime import build_services

BACKEND_DIR = Path(__file__).resolve().parents[1]
# 使用固定的初始剧本基线，避免真实游玩改写 backend/data/ 后，
# 离线 demo / playtest 从非初始局面开始。
SEED_DATA_DIR = BACKEND_DIR / "fixtures" / "initial"
IGNORE = shutil.ignore_patterns(
    "snapshots",
    "scenes",
    "chapters",
    "timeline.json",
)
NAMES = {"林渊": "char_lin", "赵无极": "char_zhao", "苏晚": "char_su"}


class MockGateway:
    """确定性的本地假模型，仅用于不配置 API Key 时的端到端验证。"""

    def __init__(self) -> None:
        self.referee_calls = 0
        self.calls: list[str] = []

    async def complete_structured(
        self,
        messages: Any,
        response_model: Any,
        *,
        tier: str = "strong",
        **kwargs: Any,
    ) -> Any:
        del kwargs
        text = "\n".join(str(message["content"]) for message in messages)
        self.calls.append(f"{tier}:{response_model.__name__}")

        if response_model is PickActorOutput:
            return PickActorOutput(actor_id="char_lin")
        if response_model is CharacterActionOutput:
            return self._action(text)
        if response_model is RefereeOutput:
            return self._referee()
        if response_model is ReflectionOutput:
            return self._reflection(text)
        if response_model is EvolutionProposal:
            return self._evolution(text)
        if response_model is AftermathSummaryOutput:
            return self._aftermath_summary()
        if response_model is PublicRumorsOutput:
            return self._public_rumors()
        if response_model is DailyBriefOutput:
            name = self._name(text) or "某角色"
            return DailyBriefOutput(
                brief=f"{name}这些天闭门修炼，偶尔外出打探秘境传闻。"
            )
        raise AssertionError(f"MockGateway 未覆盖：{response_model.__name__}")

    async def aclose(self) -> None:
        return None

    @staticmethod
    def _name(text: str) -> str | None:
        for name in NAMES:
            if f"请以角色【{name}】" in text:
                return name
        return None

    @staticmethod
    def _action(text: str) -> CharacterActionOutput:
        if "你正在扮演角色【林渊】" in text:
            return CharacterActionOutput(
                thought="赵无极修为碾压我，先示弱，盯住角落那块焦黑石碑。",
                action_intent="后退半步，手按剑柄，余光扫向西北角",
                speech="赵师兄先请，这丹药我无福消受。",
            )
        if "你正在扮演角色【赵无极】" in text:
            return CharacterActionOutput(
                thought="两个蝼蚁，先让他们互相试探，再一并处理。",
                action_intent="按住剑柄，灵识扫过石室角落",
                speech="算你识相。苏姑娘，你也想要这丹药？",
            )
        return CharacterActionOutput(
            thought="让他们先争，我只需在最乱的瞬间出手。",
            action_intent="低头整理袖口，指尖捻住最后一撮毒粉",
            speech="小女子只求活命，不敢与二位争。",
        )

    def _referee(self) -> RefereeOutput:
        self.referee_calls += 1
        if self.referee_calls == 1:
            return RefereeOutput(
                referee_result="林渊后退半步，赵无极冷笑一声，并未立刻动手。",
                state_diff=RefereeStateDiff(),
            )
        if self.referee_calls == 2:
            return RefereeOutput(
                referee_result=(
                    "赵无极按住剑柄，灵识掠过西北角；焦黑石碑表面浮起一道"
                    "极淡的剑痕，林渊恰好看见了。"
                ),
                state_diff=RefereeStateDiff(
                    scene_local_state={
                        "焦黑残碑": "表面浮起一道极淡剑痕",
                    },
                    character_updates={
                        "char_lin": CharacterStateUpdate(
                            hp="轻伤",
                            debuffs=["左臂剑伤"],
                        )
                    },
                ),
                triggered_opportunity_id="opp_1",
            )
        updates = {
            "char_zhao": CharacterStateUpdate(
                hp="轻伤",
                debuffs=["蚀骨粉潜伏"],
            )
        }
        if self.referee_calls == 3:
            # 毒粉只有一撮：只在本轮消耗，重复调用不应再次移除。
            updates["char_su"] = CharacterStateUpdate(
                inventory_remove=[
                    "蚀骨粉（无色无味，接触伤口发作）"
                ]
            )
        return RefereeOutput(
            referee_result="苏晚指尖的毒粉无声散开，赵无极袖口沾上一点。",
            state_diff=RefereeStateDiff(
                scene_local_state={"石门": "毒瘴已渗入半尺"},
                character_updates=updates,
            ),
        )

    @staticmethod
    def _reflection(text: str) -> ReflectionOutput:
        if "以下是你（林渊）" in text:
            return ReflectionOutput(
                memory_summary="我看见了焦黑石碑上的剑痕，也确认赵无极暂时不会先杀我。",
                updated_worldview="宗门弟子依旧危险，但秘境里的机缘未必只有丹药。",
                updated_goal="活下去，找机会参悟那块石碑。",
                relationship_updates={
                    "char_zhao": {
                        "trust_delta": -10,
                        "impression": "更强、更危险，但暂时需要我活着",
                    }
                },
                bottleneck_unlocked=True,
            )
        if "以下是你（赵无极）" in text:
            return ReflectionOutput(
                memory_summary="两个蝼蚁都不老实，苏晚的袖口很可疑。",
                updated_worldview="散修与采药女都可能在暗中下毒。",
                updated_goal="取丹之前先废掉苏晚。",
                relationship_updates={
                    "char_su": {
                        "trust_delta": -35,
                        "impression": "袖口藏毒，不能留",
                    }
                },
                bottleneck_unlocked=False,
            )
        return ReflectionOutput(
            memory_summary="毒粉已沾上赵无极袖口，接下来只看他何时发现。",
            updated_worldview="借毒与借势仍是我唯一的路。",
            updated_goal="等赵无极毒发，再取丹离开。",
            relationship_updates={
                "char_zhao": {
                    "trust_delta": -20,
                    "impression": "已中招但尚未察觉",
                }
            },
            bottleneck_unlocked=False,
        )

    @staticmethod
    def _evolution(text: str) -> EvolutionProposal:
        name = "林渊" if "角色【林渊】" in text else "赵无极"
        return EvolutionProposal(
            identity=f"{name}·秘境幸存者",
            temperament="更冷静、更擅长把恐惧藏进示弱里",
            abilities=["从剑痕中窥见一丝剑意"],
            traits=["石室中留下的警觉与阴影"],
            reason="亲眼见到焦黑石碑剑痕，并意识到机缘不止一种。",
        )

    @staticmethod
    def _aftermath_summary() -> AftermathSummaryOutput:
        return AftermathSummaryOutput(
            summary="石室三方的试探以毒粉暗流收场，毒瘴仍在合拢。",
            character_notes=[
                {"character_id": "char_lin", "note": "左臂剑伤，已看见石碑剑痕。"},
                {"character_id": "char_zhao", "note": "袖口沾染蚀骨粉，尚未察觉。"},
                {"character_id": "char_su", "note": "最后一撮蚀骨粉已经用出。"},
            ],
        )

    @staticmethod
    def _public_rumors() -> PublicRumorsOutput:
        return PublicRumorsOutput(
            obsolete_rumor_ids=[],
            new_rumors=[
                {
                    "content": "落日秘境石室传出剑意微光，三名修士先后进入。",
                    "ttl_days": 14,
                },
                {
                    "content": "有人看见青云宗弟子袖口沾上不明药粉。",
                    "ttl_days": 7,
                },
            ],
        )


async def run_demo(*, data_dir: Path, real: bool) -> int:
    if data_dir.exists() and any(data_dir.iterdir()):
        print(f"数据目录非空，拒绝覆盖：{data_dir}", file=sys.stderr)
        return 2
    shutil.copytree(SEED_DATA_DIR, data_dir, dirs_exist_ok=True, ignore=IGNORE)

    state = StateManager(data_dir)
    if real:
        try:
            services = build_services(state=state)
        except Exception as exc:
            print(f"真实模型初始化失败：{exc}", file=sys.stderr)
            return 2
    else:
        services = build_services(state=state, gateway=MockGateway())

    try:
        scene = services.stage.create_scene(
            CreateSceneRequest(
                scene_id="scene_demo",
                mode="DUNGEON",
                location="秘境石室",
                participants=["char_lin", "char_zhao", "char_su"],
                initial_conflict=(
                    "石室中央玉瓶里是筑基丹，三人同时抵达，门口毒瘴正在合拢。"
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
        print(f"[1/4] 创建场景 {scene.scene_id}")

        for turn, actor_id in enumerate(
            ("char_lin", "char_zhao", "char_su"),
            start=1,
        ):
            names: list[str] = []
            async for event in services.stage.next_turn(
                scene.scene_id,
                forced_actor_id=actor_id,
            ):
                names.append(event.name)
            print(f"[2/4] 第 {turn} 轮：{' -> '.join(names)}")

        injected = await services.stage.inject(
            scene.scene_id,
            "石室北侧通道轰然坍塌，只剩南侧毒瘴出口。",
        )
        print(f"[3/4] 天道注入 turn={injected.turn}")

        settlement = await services.settle.settle(
            scene.scene_id,
            trigger_evolution_ids=["char_zhao"],
        )
        print(
            "[4/4] 喊卡结算："
            f"evolution={sorted(settlement.evolution_proposals)}，"
            f"progression={sorted(settlement.progression_proposals)}，"
            f"rumors={len(settlement.aftermath.new_rumors)}"
        )

        timeskip = await services.daily.timeskip(30)
        print(
            "     30 天快进："
            f"day={timeskip.world.clock.current_day}，"
            f"briefs={len(timeskip.timeline_entry.briefs)}"
        )

        _verify(state, scene.scene_id)
        print(f"\nOK：本地存档校验通过，目录：{data_dir}")
        return 0
    finally:
        await services.gateway.aclose()


def _verify(state: StateManager, scene_id: str) -> None:
    scene = state.load_scene(scene_id)
    assert scene.status == "SETTLED", scene.status
    assert scene.aftermath is not None
    assert len(scene.events) == 4, len(scene.events)
    assert sum(1 for event in scene.events if event.type == "DIVINE_INJECT") == 1
    assert any(
        event.triggered_opportunity_id == "opp_1" for event in scene.events
    )

    timeline = state.load_timeline()
    assert len(timeline.entries) == 1
    assert timeline.entries[0].end_day == 31

    world = state.load_world()
    assert world.clock.current_day == 31
    # 余波传闻需等待用户确认后通过 PATCH /api/world 写入。
    assert scene.aftermath.new_rumors[0].content not in {
        rumor.content for rumor in world.macro_state.public_rumors
    }

    for path in state.data_dir.rglob("*.json"):
        json.loads(path.read_text(encoding="utf-8"))
    assert list(state.data_dir.rglob("*.tmp")) == []
    print("\n状态检查：")
    print(f"  scene.status      = {scene.status}")
    print(f"  scene.events      = {len(scene.events)}（含 1 次天道注入）")
    print(f"  timeline.entries  = {len(timeline.entries)}（第 1 → 31 天）")
    print(f"  world.clock.day   = {world.clock.current_day}")
    print("  tmp 残留          = 0")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="演示存档目录，默认使用系统临时目录",
    )
    parser.add_argument(
        "--real",
        action="store_true",
        help="使用 backend/.env 中配置的真实 LLM；默认使用 Mock",
    )
    args = parser.parse_args()

    data_dir = args.data_dir
    if data_dir is None:
        data_dir = Path(tempfile.mkdtemp(prefix="dao_sandbox_demo_")) / "data"
    data_dir = data_dir.expanduser().resolve()
    return asyncio.run(run_demo(data_dir=data_dir, real=args.real))


if __name__ == "__main__":
    raise SystemExit(main())
