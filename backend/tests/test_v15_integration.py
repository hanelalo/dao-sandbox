"""V1.5 端到端：usage → lorebook → prompt 覆盖 → 模板激活 → 时光机回滚。"""

from __future__ import annotations

from typing import Any

from app.core.state_manager import StateManager
from app.schemas.agent_io import (
    AftermathSummaryOutput,
    CharacterActionOutput,
    PublicRumorsOutput,
    RefereeOutput,
    RefereeStateDiff,
    ReflectionOutput,
)
from app.schemas.api import CreateSceneRequest
from app.schemas.lore import LoreEntryDraft
from app.schemas.scene import Scene
from app.schemas.template import TemplateCreateRequest
from app.services.runtime import build_services
from tests.fakes import FakeGateway


def _handlers() -> dict[type, Any]:
    return {
        CharacterActionOutput: CharacterActionOutput(
            thought="先观察局势。",
            action_intent="缓步向前",
            speech="这里不对劲。",
        ),
        RefereeOutput: RefereeOutput(
            referee_result="石室中传来轻微回响。",
            state_diff=RefereeStateDiff(),
        ),
        ReflectionOutput: ReflectionOutput(
            memory_summary="我活了下来。",
            updated_worldview="不能轻信他人。",
            updated_goal="寻找出口。",
            relationship_updates={},
            bottleneck_unlocked=False,
        ),
        AftermathSummaryOutput: AftermathSummaryOutput(
            summary="双方各有损耗。",
            character_notes=[],
        ),
        PublicRumorsOutput: PublicRumorsOutput(),
    }


async def test_v15_full_feature_chain(temp_state: StateManager) -> None:
    gateway = FakeGateway(_handlers())  # type: ignore[arg-type]
    services = build_services(state=temp_state, gateway=gateway)

    # 1) Lorebook 写入。
    lore = services.lore.create_entry(
        LoreEntryDraft(
            title="石室旧闻",
            keywords=["石室"],
            content="石室曾是剑修清修之地。",
        )
    )

    # 2) 微观推演 + usage。
    scene = services.stage.create_scene(
        CreateSceneRequest(
            scene_id="scene_chain",
            mode="DUNGEON",
            location="秘境石室",
            participants=["char_lin", "char_zhao", "char_su"],
            initial_conflict="三人同时盯上石台玉瓶。",
            hidden_truth="这是上古剑修设下的养蛊场。",
            secret_keywords=["养蛊场"],
        )
    )
    events = [
        event
        async for event in services.stage.next_turn(
            scene.scene_id,
            forced_actor_id="char_lin",
        )
    ]
    turn_payload = events[-1].data
    assert turn_payload["usage"]["calls"] == 2
    assert turn_payload["usage"]["total_tokens"] > 0

    # 3) 喊卡结算 + usage。
    settle = await services.settle.settle(scene.scene_id)
    assert settle.usage is not None
    assert settle.usage.calls == 5
    assert settle.scene.status == "SETTLED"
    assert any(
        "石室曾是剑修清修之地。" in call.joined
        for call in gateway.calls_for(CharacterActionOutput)
    )

    usage_ledger = temp_state.load_usage_ledger()
    assert usage_ledger is not None
    assert usage_ledger.totals.calls == 7
    assert (temp_state.data_dir / "usage.json").is_file()

    # 4) Prompt 覆盖只改 data/prompts，不污染默认模板。
    detail = services.prompts.detail("character_system.j2")
    services.prompts.save_override(
        "character_system.j2",
        detail.default_text + "\n【端到端覆盖】\n",
    )
    assert temp_state.read_prompt_override("character_system.j2")
    assert (
        services.context.render(
            "character_system.j2",
            tone="冷峻",
            core=services.state.load_character("char_lin").immutable_core,
            profile=services.state.load_character("char_lin").evolving_profile,
        )
        .count("端到端覆盖")
        == 1
    )

    # 5) 保存带历史模板 + 手动检查点（模板世界标题与激活前不同）。
    template_world = services.state.load_world()
    template_world.meta.title = "链路模板世界"
    services.state.save_world(template_world)
    summary = services.templates.save_current(
        TemplateCreateRequest(
            id="chain_template",
            name="链路模板",
            include_history=True,
        )
    )
    assert summary.id == "chain_template"
    checkpoint = services.history.manual_commit("功能链路检查点")
    assert checkpoint.operation == "manual"

    # 激活前故意改成另一个标题，并加入一个模板不包含的旧场景，
    # 证明激活确实用模板覆盖了当前故事树（而不是 no-op）。
    stale_world = services.state.load_world()
    stale_world.meta.title = "激活前临时标题"
    services.state.save_world(stale_world)
    temp_state.save_scene(
        Scene(
            scene_id="scene_stale",
            mode="NORMAL",
            status="SETTLED",
            location="激活前旧场景",
            participants=["char_lin"],
            initial_conflict="应被模板激活删除。",
        )
    )

    # 6) 激活模板（覆盖当前故事树）。
    services.templates.activate("chain_template", confirm=True)
    assert services.state.load_world().meta.title == "链路模板世界"
    scene_ids = {
        scene.scene_id for scene in services.state.list_scenes()
    }
    assert "scene_chain" in scene_ids
    assert "scene_stale" not in scene_ids

    # 7) 时光机回滚到检查点；Prompt 覆盖不受影响。
    result = services.history.restore(checkpoint.sha)
    assert result.restored_commit == checkpoint.sha
    assert services.state.load_world().meta.title == "链路模板世界"
    restored_scene_ids = {
        scene.scene_id for scene in services.state.list_scenes()
    }
    assert "scene_chain" in restored_scene_ids
    assert "scene_stale" not in restored_scene_ids
    assert temp_state.read_prompt_override("character_system.j2")
    assert services.state.load_lorebook().by_id(lore.id) is not None

    overview = services.history.overview()
    operations = [commit.operation for commit in overview.commits]
    assert "pre_activate" in operations
    assert "activate" in operations
    assert "restore" in operations
