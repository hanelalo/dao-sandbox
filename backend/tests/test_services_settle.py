"""SettleService：并发复盘、蜕变建议单、余波单与硬性校验。"""

from __future__ import annotations

from typing import Any

import pytest

from app.core.context_builder import ContextIsolationError
from app.core.state_manager import StateManager
from app.schemas.agent_io import (
    AftermathSummaryOutput,
    DailyBriefOutput,
    EvolutionProposal,
    PublicRumorsOutput,
    ReflectionOutput,
)
from app.schemas.scene import Scene, SceneEvent
from app.schemas.world import RumorItem
from app.services.errors import (
    InvalidOperationError,
    OperationConflictError,
)
from app.services.runtime import Services, build_services
from tests.fakes import FakeGateway


def _reflection(messages: list[dict[str, str]]) -> ReflectionOutput:
    text = messages[0]["content"]
    if "以下是你（林渊）" in text:
        return ReflectionOutput(
            memory_summary="我靠示弱活了下来，但赵无极更危险了。",
            updated_worldview="宗门弟子果然不可信。",
            updated_goal="先找出口，再图机缘。",
            relationship_updates={
                "char_zhao": {
                    "trust_delta": -20,
                    "impression": "更加危险的宗门走狗",
                }
            },
            bottleneck_unlocked=True,
        )
    if "以下是你（赵无极）" in text:
        return ReflectionOutput(
            memory_summary="两个蝼蚁暂时不足为惧。",
            updated_worldview="散修终究是垫脚石。",
            updated_goal="取丹并封死出口。",
            relationship_updates={
                "char_lin": {
                    "trust_delta": 10,
                    "impression": "暂时识相，稍后再处理",
                }
            },
            bottleneck_unlocked=False,
        )
    return ReflectionOutput(
        memory_summary="我继续装作柔弱。",
        updated_worldview="借刀杀人仍是唯一活路。",
        updated_goal="等他们两败俱伤。",
        relationship_updates={
            "char_lin": {
                "trust_delta": 5,
                "impression": "看起来还能再当一次刀",
            }
        },
        bottleneck_unlocked=False,
    )


def _evolution(messages: list[dict[str, str]]) -> EvolutionProposal:
    text = messages[0]["content"]
    name = "林渊" if "角色【林渊】" in text else "赵无极"
    return EvolutionProposal(
        identity=f"{name}·蜕变后身份",
        temperament="更冷、更决绝",
        abilities=["杀伐果断"],
        traits=["石室留下的阴影"],
        reason="本场生死对峙改变了处世方式。",
    )


def _summary(messages: list[dict[str, str]]) -> AftermathSummaryOutput:
    del messages
    return AftermathSummaryOutput(
        summary="石室内的对峙以暂时退让收场，毒瘴继续合拢。",
        character_notes=[
            {"character_id": "char_lin", "note": "左臂留下剑伤隐患。"}
        ],
    )


def _rumors(messages: list[dict[str, str]]) -> PublicRumorsOutput:
    del messages
    return PublicRumorsOutput(
        obsolete_rumor_ids=[],
        new_rumors=[
            {
                "content": "秘境石室传出剑意余波，散修与青云宗弟子对峙。",
                "ttl_days": 14,
            }
        ],
    )


def _handlers(
    *,
    summary: Any = None,
    rumors: Any = None,
) -> dict[type, Any]:
    return {
        ReflectionOutput: _reflection,
        EvolutionProposal: _evolution,
        AftermathSummaryOutput: summary or _summary,
        PublicRumorsOutput: rumors or _rumors,
    }


def _services(
    state: StateManager,
    handlers: dict[type, Any],
) -> tuple[Services, FakeGateway]:
    gateway = FakeGateway(handlers)  # type: ignore[arg-type]
    return build_services(state=state, gateway=gateway), gateway


def _save_scene(temp_state: StateManager, scene: Scene) -> Scene:
    temp_state.save_scene(scene)
    return scene


async def test_settle_applies_reflection_and_generates_proposals(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    _save_scene(temp_state, scene)
    lin_before = temp_state.load_character("char_lin")
    zhao_before = temp_state.load_character("char_zhao")
    su_before = temp_state.load_character("char_su")
    rumors_before = list(temp_state.load_world().macro_state.public_rumors)
    services, gateway = _services(temp_state, _handlers())

    result = await services.settle.settle(
        scene.scene_id,
        trigger_evolution_ids=["char_zhao"],
    )

    assert result.scene.status == "SETTLED"
    assert result.scene.override_rules is None
    assert result.scene.aftermath is not None
    assert [proposal.content for proposal in result.aftermath.new_rumors] == [
        "秘境石室传出剑意余波，散修与青云宗弟子对峙。"
    ]
    assert result.aftermath.obsolete_rumor_ids == []
    assert set(result.evolution_proposals) == {"char_lin", "char_zhao"}
    assert set(result.progression_proposals) == {"char_lin"}
    proposal = result.progression_proposals["char_lin"]
    assert proposal.current.bottleneck.locked is True
    assert proposal.proposed.bottleneck.locked is False
    assert proposal.proposed.exp_progress == 0

    lin = temp_state.load_character("char_lin")
    assert lin.private_memory[-1] == "我靠示弱活了下来，但赵无极更危险了。"
    assert lin.cognitive_card.subjective_worldview == "宗门弟子果然不可信。"
    assert lin.relationships["char_zhao"].trust == -60
    assert lin.relationships["char_zhao"].impression == "更加危险的宗门走狗"
    # 普通结算不得直接修改 progression，只返回待审批建议。
    assert lin.progression == lin_before.progression
    assert lin.evolving_profile == lin_before.evolving_profile

    zhao = temp_state.load_character("char_zhao")
    assert zhao.relationships["char_lin"].trust == -40
    assert zhao.evolving_profile == zhao_before.evolving_profile
    su = temp_state.load_character("char_su")
    assert su.evolving_profile == su_before.evolving_profile

    # 余波传闻等待用户确认后 PATCH /api/world，settle 不直接广播。
    assert temp_state.load_world().macro_state.public_rumors == rumors_before

    assert all(call.tier == "fast" for call in gateway.calls_for(ReflectionOutput))
    assert all(
        call.tier == "strong" for call in gateway.calls_for(EvolutionProposal)
    )
    assert all(
        call.tier == "strong"
        for call in gateway.calls_for(AftermathSummaryOutput)
    )
    assert all(
        call.tier == "strong"
        for call in gateway.calls_for(PublicRumorsOutput)
    )
    for model in (ReflectionOutput, EvolutionProposal):
        assert all(
            "养蛊场" not in call.joined for call in gateway.calls_for(model)
        )

    # 公开传闻 Prompt 只能看到广播事件，私密事件不得进入。
    rumor_prompt = gateway.calls_for(PublicRumorsOutput)[0].joined
    assert "小女子只求活命" not in rumor_prompt
    assert "苏晚只对空气说的秘密" not in rumor_prompt
    assert "养蛊场" not in rumor_prompt
    # 作者侧综述允许私密事件，但不得包含世界真相。
    summary_prompt = gateway.calls_for(AftermathSummaryOutput)[0].joined
    assert "小女子只求活命" in summary_prompt
    assert "养蛊场" not in summary_prompt

    assert list(temp_state.data_dir.rglob("*.tmp")) == []


async def test_settle_skips_dead_participants(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    _save_scene(temp_state, scene)
    su = temp_state.load_character("char_su")
    su.status.alive = False
    temp_state.save_character(su)
    services, gateway = _services(temp_state, _handlers())

    await services.settle.settle(scene.scene_id)

    assert len(gateway.calls_for(ReflectionOutput)) == 2
    reflected_prompts = [
        call.joined for call in gateway.calls_for(ReflectionOutput)
    ]
    assert all(
        "以下是你（苏晚）" not in prompt for prompt in reflected_prompts
    )


async def test_reflection_cannot_update_self_relationship(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    _save_scene(temp_state, scene)
    original_memory = temp_state.load_character("char_lin").private_memory.copy()

    def bad_reflection(messages: list[dict[str, str]]) -> ReflectionOutput:
        result = _reflection(messages)
        result.relationship_updates = {
            "char_lin": {"trust_delta": 10, "impression": "自恋"}
        }
        return result

    services, _ = _services(
        temp_state,
        {
            **_handlers(),
            ReflectionOutput: bad_reflection,
        },
    )

    with pytest.raises(InvalidOperationError, match="自身"):
        await services.settle.settle(scene.scene_id)

    assert temp_state.load_scene(scene.scene_id).status == "ACTIVE"
    assert temp_state.load_character("char_lin").private_memory == original_memory


async def test_reflection_cannot_update_non_participant(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    _save_scene(temp_state, scene)

    def bad_reflection(messages: list[dict[str, str]]) -> ReflectionOutput:
        result = _reflection(messages)
        result.relationship_updates = {
            "char_ghost": {"trust_delta": 10, "impression": "幽灵"}
        }
        return result

    services, _ = _services(
        temp_state,
        {
            **_handlers(),
            ReflectionOutput: bad_reflection,
        },
    )

    with pytest.raises(InvalidOperationError, match="非在场角色"):
        await services.settle.settle(scene.scene_id)
    assert temp_state.load_scene(scene.scene_id).status == "ACTIVE"


async def test_evolution_target_must_be_present_and_alive(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    _save_scene(temp_state, scene)
    services, gateway = _services(temp_state, _handlers())

    with pytest.raises(InvalidOperationError, match="不在场景"):
        await services.settle.settle(
            scene.scene_id,
            trigger_evolution_ids=["char_ghost"],
        )
    assert gateway.calls == []

    su = temp_state.load_character("char_su")
    su.status.alive = False
    temp_state.save_character(su)
    with pytest.raises(InvalidOperationError, match="已死亡"):
        await services.settle.settle(
            scene.scene_id,
            trigger_evolution_ids=["char_su"],
        )


async def test_aftermath_cannot_mention_non_participant(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    _save_scene(temp_state, scene)
    bad_summary = AftermathSummaryOutput(
        summary="余波。",
        character_notes=[{"character_id": "char_ghost", "note": "不该出现"}],
    )
    services, _ = _services(
        temp_state,
        _handlers(summary=bad_summary),
    )

    with pytest.raises(InvalidOperationError, match="非在场角色"):
        await services.settle.settle(scene.scene_id)
    assert temp_state.load_scene(scene.scene_id).status == "ACTIVE"


async def test_public_rumor_cannot_leak_hidden_truth(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    _save_scene(temp_state, scene)
    leaked = PublicRumorsOutput(
        new_rumors=[
            {"content": "石室其实是上古剑修设下的养蛊场。", "ttl_days": 14}
        ]
    )
    services, _ = _services(
        temp_state,
        _handlers(rumors=leaked),
    )

    with pytest.raises(ContextIsolationError, match="余波公开传闻"):
        await services.settle.settle(scene.scene_id)
    assert temp_state.load_scene(scene.scene_id).status == "ACTIVE"


async def test_reflection_prompt_blocks_leaked_secret(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    scene.events.append(
        SceneEvent(
            turn=5,
            type="DIVINE_INJECT",
            referee_result="这里其实是养蛊场。",
        )
    )
    _save_scene(temp_state, scene)
    services, gateway = _services(temp_state, _handlers())

    with pytest.raises(ContextIsolationError, match="复盘 Prompt"):
        await services.settle.settle(scene.scene_id)

    assert gateway.calls_for(ReflectionOutput) == []
    assert temp_state.load_scene(scene.scene_id).status == "ACTIVE"


async def test_daily_output_blocks_secret(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    temp_state.save_scene(scene)
    services, gateway = _services(
        temp_state,
        {
            DailyBriefOutput: lambda messages: DailyBriefOutput(
                brief="我听说这里其实是养蛊场。"
            )
        },
    )
    memory_before = temp_state.load_character("char_lin").private_memory.copy()

    with pytest.raises(ContextIsolationError, match="日常简报输出"):
        await services.daily.timeskip(1)

    assert len(gateway.calls_for(DailyBriefOutput)) == 3
    assert temp_state.load_character("char_lin").private_memory == memory_before


async def test_public_rumor_cannot_repeat_private_event(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    _save_scene(temp_state, scene)
    leaked = PublicRumorsOutput(
        new_rumors=[{"content": "小女子只求活命", "ttl_days": 14}]
    )
    services, _ = _services(
        temp_state,
        _handlers(rumors=leaked),
    )

    with pytest.raises(ContextIsolationError, match="余波公开传闻"):
        await services.settle.settle(scene.scene_id)
    assert temp_state.load_scene(scene.scene_id).status == "ACTIVE"


async def test_progression_prompt_is_fed_to_reflection(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    _save_scene(temp_state, scene)
    services, gateway = _services(temp_state, _handlers())

    await services.settle.settle(scene.scene_id)

    lin_prompt = next(
        call.joined
        for call in gateway.calls_for(ReflectionOutput)
        if "以下是你（林渊）" in call.joined
    )
    assert "获得筑基丹，或经历一次生死边缘的剑意顿悟" in lin_prompt
    assert "100/100" in lin_prompt


async def test_settle_after_revealed_inject(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    scene.events.append(
        SceneEvent(
            turn=5,
            type="DIVINE_INJECT",
            referee_result="这里其实是养蛊场。",
            revealed_phrases=["养蛊场"],
        )
    )
    _save_scene(temp_state, scene)
    services, _ = _services(temp_state, _handlers())

    result = await services.settle.settle(scene.scene_id)

    assert result.scene.status == "SETTLED"


async def test_settle_allows_globally_public_opportunity_name(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    world = temp_state.load_world()
    world.macro_state.public_rumors.append(
        RumorItem(
            id="rumor_opportunity",
            content="有人看见残缺剑意石碑。",
            created_day=1,
            expires_day=30,
        )
    )
    temp_state.save_world(world)
    _save_scene(temp_state, scene)
    services, _ = _services(temp_state, _handlers())

    result = await services.settle.settle(scene.scene_id)

    assert result.scene.status == "SETTLED"


async def test_reflection_output_leaking_opportunity_is_not_persisted(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    _save_scene(temp_state, scene)
    memory_before = temp_state.load_character("char_lin").private_memory.copy()

    def bad_reflection(messages: list[dict[str, str]]) -> ReflectionOutput:
        result = _reflection(messages)
        if "以下是你（林渊）" in messages[0]["content"]:
            result.memory_summary = "我总觉得残缺剑意石碑很关键。"
        return result

    services, _ = _services(
        temp_state,
        {**_handlers(), ReflectionOutput: bad_reflection},
    )

    with pytest.raises(
        ContextIsolationError,
        match="复盘输出 memory_summary",
    ):
        await services.settle.settle(scene.scene_id)

    assert temp_state.load_scene(scene.scene_id).status == "ACTIVE"
    assert temp_state.load_character("char_lin").private_memory == memory_before


async def test_evolution_output_leaking_secret_is_not_persisted(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    _save_scene(temp_state, scene)

    def bad_evolution(messages: list[dict[str, str]]) -> EvolutionProposal:
        result = _evolution(messages)
        result.reason = "这里其实是养蛊场。"
        return result

    services, _ = _services(
        temp_state,
        {**_handlers(), EvolutionProposal: bad_evolution},
    )

    with pytest.raises(ContextIsolationError, match="蜕变输出 reason"):
        await services.settle.settle(scene.scene_id)

    assert temp_state.load_scene(scene.scene_id).status == "ACTIVE"


async def test_aftermath_character_note_blocks_secret(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    _save_scene(temp_state, scene)
    bad_summary = AftermathSummaryOutput(
        summary="余波。",
        character_notes=[
            {
                "character_id": "char_lin",
                "note": "他其实是养蛊场的人。",
            }
        ],
    )
    services, _ = _services(
        temp_state,
        _handlers(summary=bad_summary),
    )

    with pytest.raises(ContextIsolationError, match="余波角色备注"):
        await services.settle.settle(scene.scene_id)
    assert temp_state.load_scene(scene.scene_id).status == "ACTIVE"


async def test_aftermath_filters_duplicate_rumors(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    _save_scene(temp_state, scene)
    existing = "秘境石室传出剑意余波，散修与青云宗弟子对峙。"
    world = temp_state.load_world()
    world.macro_state.public_rumors.append(
        RumorItem(
            id="rumor_existing",
            content=existing,
            created_day=1,
            expires_day=30,
        )
    )
    temp_state.save_world(world)
    services, _ = _services(temp_state, _handlers())

    result = await services.settle.settle(scene.scene_id)

    assert result.aftermath.new_rumors == []


async def test_settle_suggests_obsolete_and_new_rumors(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    _save_scene(temp_state, scene)

    def lifecycle_rumors(messages: list[dict[str, str]]) -> PublicRumorsOutput:
        prompt = messages[0]["content"]
        assert "rumor_001｜三日前落日山脉剑气冲霄" in prompt
        assert "rumor_002｜青云宗已派内门精英封锁落日谷" in prompt
        return PublicRumorsOutput(
            obsolete_rumor_ids=["rumor_001", "rumor_ghost"],
            new_rumors=[
                {"content": "秘境崩塌，只有两人逃出落日谷。", "ttl_days": 7},
                {
                    "content": "青云宗已派内门精英封锁落日谷，严禁散修靠近。",
                    "ttl_days": 14,
                },
            ],
        )

    services, _ = _services(
        temp_state,
        _handlers(rumors=lifecycle_rumors),
    )

    result = await services.settle.settle(scene.scene_id)

    # 模型编造的旧 ID 被丢弃；与现存传闻重复的新传闻也不会重复上架。
    assert result.aftermath.obsolete_rumor_ids == ["rumor_001"]
    assert [
        (proposal.content, proposal.ttl_days)
        for proposal in result.aftermath.new_rumors
    ] == [("秘境崩塌，只有两人逃出落日谷。", 7)]
    # settle 仍不直接改世界，等待作者在前端确认。
    assert [
        rumor.id
        for rumor in temp_state.load_world().macro_state.public_rumors
    ] == ["rumor_001", "rumor_002"]


async def test_settled_scene_cannot_settle_again(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    _save_scene(temp_state, scene)
    services, _ = _services(temp_state, _handlers())
    await services.settle.settle(scene.scene_id)

    with pytest.raises(OperationConflictError, match="已结算"):
        await services.settle.settle(scene.scene_id)


async def test_reflection_prompt_lists_present_others_whitelist(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    # 只让 char_lin 与 char_zhao 参演，char_su 作为场外人物不应进入可评价白名单。
    kept_events = [
        ev.model_copy(update={"turn": idx, "visible_to": None})
        for idx, ev in enumerate(
            (ev for ev in scene.events if ev.actor_id != "char_su"),
            start=1,
        )
    ]
    two_person_scene = scene.model_copy(
        update={
            "participants": ["char_lin", "char_zhao"],
            "events": kept_events,
        }
    )
    _save_scene(temp_state, two_person_scene)
    captured: list[str] = []

    def inspect_reflection(messages: list[dict[str, str]]) -> ReflectionOutput:
        captured.append(messages[0]["content"])
        return _reflection(messages)

    services, _ = _services(
        temp_state,
        {**_handlers(), ReflectionOutput: inspect_reflection},
    )
    await services.settle.settle(two_person_scene.scene_id)

    assert len(captured) == 2
    lin_prompt = next(p for p in captured if "以下是你（林渊）" in p)
    assert "本场在场可评价角色" in lin_prompt
    whitelist_section = (
        lin_prompt.split("本场在场可评价角色", 1)[1]
        .split("请以该角色的主观立场完成复盘", 1)[0]
    )
    assert "赵无极（char_zhao）" in whitelist_section
    assert "char_su" not in whitelist_section
    assert "char_lin" not in whitelist_section


async def test_reflection_retries_when_returning_non_participant(
    temp_state: StateManager,
    scene: Scene,
) -> None:
    kept_events = [
        ev.model_copy(update={"turn": idx, "visible_to": None})
        for idx, ev in enumerate(
            (ev for ev in scene.events if ev.actor_id != "char_su"),
            start=1,
        )
    ]
    two_person_scene = scene.model_copy(
        update={
            "participants": ["char_lin", "char_zhao"],
            "events": kept_events,
        }
    )
    _save_scene(temp_state, two_person_scene)
    lin_attempts = 0
    retry_prompts: list[str] = []

    def flaky_reflection(messages: list[dict[str, str]]) -> ReflectionOutput:
        nonlocal lin_attempts
        first_prompt = messages[0]["content"]
        if "以下是你（林渊）" not in first_prompt:
            return _reflection(messages)
        lin_attempts += 1
        if lin_attempts == 1:
            return ReflectionOutput(
                memory_summary="我惦记着场外的苏晚。",
                updated_worldview="宗门弟子果然不可信。",
                updated_goal="先找出口。",
                relationship_updates={
                    "char_su": {"trust_delta": -5, "impression": "场外疑云"}
                },
                bottleneck_unlocked=False,
            )
        retry_prompts.append(messages[-1]["content"])
        return _reflection(messages)

    services, _ = _services(
        temp_state,
        {**_handlers(), ReflectionOutput: flaky_reflection},
    )
    result = await services.settle.settle(two_person_scene.scene_id)

    assert result.scene.status == "SETTLED"
    assert lin_attempts == 2
    assert len(retry_prompts) == 1
    assert "非在场角色：char_su" in retry_prompts[0]
    assert "char_zhao" in retry_prompts[0]
