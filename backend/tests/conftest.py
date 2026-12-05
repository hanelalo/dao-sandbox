"""共享测试夹具：初始存档、角色与一个符合设计文档的秘境场景。"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from app.core.context_builder import ContextBuilder
from app.core.state_manager import StateManager
from app.schemas.character import Character
from app.schemas.scene import HiddenOpportunity, Scene, SceneEvent
from app.schemas.world import TickingClock, World

BACKEND_DIR = Path(__file__).resolve().parents[1]
# 测试与离线脚本使用固定的初始剧本基线，绝不读取运行时的 backend/data/。
# 这样正常游玩、快进或结算后，测试结果仍然稳定。
DATA_DIR = BACKEND_DIR / "fixtures" / "initial"


@pytest.fixture(scope="session")
def data_dir() -> Path:
    return DATA_DIR


@pytest.fixture(scope="session")
def world(data_dir: Path) -> World:
    return World.model_validate_json(
        (data_dir / "world.json").read_text(encoding="utf-8")
    )


@pytest.fixture(scope="session")
def characters(data_dir: Path) -> dict[str, Character]:
    result: dict[str, Character] = {}
    for path in sorted((data_dir / "characters").glob("char_*.json")):
        character = Character.model_validate_json(path.read_text(encoding="utf-8"))
        result[character.id] = character
    return result


@pytest.fixture
def context_builder() -> ContextBuilder:
    return ContextBuilder()


@pytest.fixture
def temp_state(tmp_path: Path, data_dir: Path) -> StateManager:
    """把固定初始基线复制到 tmp_path，测试绝不触碰 backend/data。"""
    target = tmp_path / "data"
    shutil.copytree(
        data_dir,
        target,
        ignore=shutil.ignore_patterns(
            "snapshots",
            "scenes",
            "chapters",
            "timeline.json",
        ),
    )
    return StateManager(target)


@pytest.fixture
def scene() -> Scene:
    return Scene(
        scene_id="scene_001",
        mode="DUNGEON",
        location="秘境石室",
        participants=["char_lin", "char_zhao", "char_su"],
        initial_conflict=(
            "石室中央石台上放着一只玉瓶，三人同时抵达，门口正在缓慢渗入毒瘴。"
        ),
        override_rules="秘境内空间紊乱，所有传音符彻底失效；灵力消耗速度加倍。",
        hidden_truth=(
            "落日秘境并非善意传承，而是上古剑修设下的养蛊场："
            "1. 石室中央的【筑基丹】表面涂有无色慢性散功毒，服用后会灵力紊乱；"
            "2. 秘境出口的传送阵最多只能承受两人重量，第三人强行踏入会导致阵法崩毁；"
            "3. 真正的无害机缘藏在石室角落那块不起眼的焦黑石碑里。"
        ),
        secret_keywords=["养蛊场", "散功毒", "传送阵"],
        local_state={
            "环境": "石室大门正在缓慢渗入毒瘴，北侧通道已被落石封死。",
            "场上物件": ["石台中央的玉瓶（筑基丹）", "西北角落的焦黑残碑"],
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
        events=[
            SceneEvent(
                turn=1,
                type="CHARACTER_TURN",
                actor_id="char_lin",
                actor_name="林渊",
                private_thought="赵无极修为碾压我，硬抢必死，先示弱拖延。",
                action_intent="后退半步，手按剑柄但微微低头",
                speech="赵师兄先请，这丹药我无福消受。",
                referee_result="林渊退后半步，赵无极冷笑，没有立刻动手。",
                visible_to=["char_lin", "char_zhao", "char_su"],
            ),
            SceneEvent(
                turn=2,
                type="CHARACTER_TURN",
                actor_id="char_zhao",
                actor_name="赵无极",
                private_thought="赵无极的秘密心里话：先稳住二人，再逐个除掉。",
                action_intent="用左手暗暗掐诀试探石室禁制",
                speech="算你识相。苏姑娘，你也想要这丹药？",
                referee_result="赵无极按住剑柄，石室西北角传来一声轻响。",
                visible_to=["char_lin", "char_zhao", "char_su"],
            ),
            SceneEvent(
                turn=3,
                type="DIVINE_INJECT",
                referee_result="石室顶部突然落下巨石，封死了北侧通道。",
                visible_to=["char_lin", "char_zhao", "char_su"],
            ),
            SceneEvent(
                turn=4,
                type="CHARACTER_TURN",
                actor_id="char_su",
                actor_name="苏晚",
                private_thought="苏晚只对空气说的秘密：袖中蚀骨粉只剩最后一撮。",
                action_intent="低头整理袖口",
                speech="小女子只求活命，不敢与二位争。",
                referee_result="苏晚退到角落，指尖无声地捻了捻袖口。",
                visible_to=["char_su"],
            ),
        ],
    )
