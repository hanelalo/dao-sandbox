"""Schema 与初始剧本数据校验。"""

from __future__ import annotations

import copy
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.schemas.agent_io import (
    AftermathOutput,
    CharacterActionOutput,
    EvolutionProposal,
    PickActorOutput,
    PublicRumorsOutput,
    RefereeOutput,
    ReflectionOutput,
)
from app.schemas.character import Character
from app.schemas.scene import Scene
from app.schemas.world import World

SAMPLE_SCENE = {
    "scene_id": "scene_001",
    "mode": "DUNGEON",
    "status": "ACTIVE",
    "location": "秘境石室",
    "participants": ["char_lin", "char_zhao"],
    "initial_conflict": "石室中央有一瓶筑基丹，两人同时抵达，门口开始出现毒瘴",
    "override_rules": "秘境内传音符失效；灵力消耗加倍",
    "hidden_opportunities": [
        {
            "id": "opp_1",
            "name": "残缺剑意石碑",
            "trigger_condition": "放弃争夺丹药并观察角落焦黑石碑",
            "reward": "领悟剑意，直接解锁筑基瓶颈",
        }
    ],
    "events": [
        {
            "turn": 1,
            "type": "CHARACTER_TURN",
            "actor_id": "char_lin",
            "private_thought": "赵无极修为比我高，硬抢丹药必死，我得先示弱拖延。",
            "action_intent": "后退半步，手按剑柄但微微低头，余光扫视石室四周退路",
            "speech": "赵师兄先请，这丹药我无福消受。",
            "referee_result": (
                "林渊后退半步，赵无极冷笑一声并未立刻动手，"
                "林渊余光瞥见角落有一块焦黑的石碑。"
            ),
            "visible_to": ["char_lin", "char_zhao"],
        }
    ],
}


def test_initial_world_json_is_valid(data_dir: Path) -> None:
    world = World.model_validate_json(
        (data_dir / "world.json").read_text(encoding="utf-8")
    )
    assert world.meta.title == "落日残碑"
    assert world.objective_world.hidden_truth
    assert world.clock.current_day == 1
    assert [clock.id for clock in world.clock.ticking_clocks] == ["clk_realm_collapse"]


def test_initial_four_json_files_are_valid(
    data_dir: Path,
    world: World,
    characters: dict[str, Character],
) -> None:
    assert (data_dir / "world.json").is_file()
    assert set(characters) == {"char_lin", "char_zhao", "char_su"}
    assert world.meta.title == "落日残碑"

    for character in characters.values():
        assert character.immutable_core.name
        assert character.evolving_profile.identity
        assert 0 <= character.progression.exp_progress <= 100
        assert character.status.alive is True
        assert character.private_memory


def test_sample_scene_from_design_document_is_valid() -> None:
    scene = Scene.model_validate(SAMPLE_SCENE)
    event = scene.events[0]
    assert scene.mode == "DUNGEON"
    assert event.type == "CHARACTER_TURN"
    assert event.visible_to == ["char_lin", "char_zhao"]
    assert scene.opportunity("opp_1") is not None


def test_omitted_visible_to_means_broadcast() -> None:
    payload = copy.deepcopy(SAMPLE_SCENE)
    payload["events"][0].pop("visible_to")
    scene = Scene.model_validate(payload)
    assert scene.events[0].visible_to is None


def test_explicit_empty_visible_to_is_not_broadcast() -> None:
    payload = copy.deepcopy(SAMPLE_SCENE)
    payload["events"] = [
        {
            "turn": 1,
            "type": "DIVINE_INJECT",
            "referee_result": "只有天道自己知道的秘密事件。",
            "visible_to": [],
        }
    ]
    scene = Scene.model_validate(payload)
    assert scene.events[0].visible_to == []


def test_character_turn_cannot_be_invisible_to_itself() -> None:
    payload = copy.deepcopy(SAMPLE_SCENE)
    payload["events"][0]["visible_to"] = []
    with pytest.raises(ValidationError, match="本人可见"):
        Scene.model_validate(payload)


def test_character_turn_requires_actor_id() -> None:
    payload = copy.deepcopy(SAMPLE_SCENE)
    payload["events"][0].pop("actor_id")
    with pytest.raises(ValidationError, match="actor_id"):
        Scene.model_validate(payload)


def test_divine_inject_cannot_carry_private_thought() -> None:
    payload = copy.deepcopy(SAMPLE_SCENE)
    payload["events"] = [
        {
            "turn": 1,
            "type": "DIVINE_INJECT",
            "private_thought": "天道不应该有内心戏",
            "referee_result": "秘境出口坍塌。",
            "visible_to": ["char_lin", "char_zhao"],
        }
    ]
    with pytest.raises(ValidationError, match="DIVINE_INJECT"):
        Scene.model_validate(payload)


def test_event_visible_to_unknown_character_is_rejected() -> None:
    payload = copy.deepcopy(SAMPLE_SCENE)
    payload["events"][0]["visible_to"] = ["char_lin", "char_ghost"]
    with pytest.raises(ValidationError, match="非在场角色"):
        Scene.model_validate(payload)


def test_scene_rejects_duplicate_participants() -> None:
    payload = copy.deepcopy(SAMPLE_SCENE)
    payload["participants"] = ["char_lin", "char_lin"]
    payload["events"] = []
    with pytest.raises(ValidationError, match="重复角色"):
        Scene.model_validate(payload)


def test_scene_rejects_unknown_fields() -> None:
    payload = copy.deepcopy(SAMPLE_SCENE)
    payload["god_mode"] = True
    with pytest.raises(ValidationError):
        Scene.model_validate(payload)


def test_character_action_output_allows_silent_speech() -> None:
    output = CharacterActionOutput.model_validate(
        {"thought": "先观察。", "action_intent": "贴着墙壁缓慢移动", "speech": ""}
    )
    assert output.speech == ""
    assert output.thought == "先观察。"


def test_character_action_output_rejects_blank_thought() -> None:
    with pytest.raises(ValidationError):
        CharacterActionOutput.model_validate(
            {"thought": "   ", "action_intent": "后退", "speech": ""}
        )


def test_referee_output_validates_state_diff() -> None:
    output = RefereeOutput.model_validate(
        {
            "referee_result": "林渊的左臂被剑气划开一道口子。",
            "state_diff": {
                "key_items": {"玉瓶（带毒筑基丹）": "滚落到石室门槛边"},
                "character_status": {
                    "char_lin": {"hp": "轻伤", "debuffs": ["左臂剑伤"]}
                },
            },
            "triggered_opportunity_id": None,
        }
    )
    assert output.state_diff.character_status["char_lin"].hp == "轻伤"
    assert output.state_diff.key_items


def test_referee_output_rejects_unknown_character_key() -> None:
    with pytest.raises(ValidationError, match="character_status"):
        RefereeOutput.model_validate(
            {
                "referee_result": "无人受伤。",
                "state_diff": {
                    "character_status": {"nobody": {"hp": "健康"}},
                },
                "triggered_opportunity_id": None,
            }
        )


def test_reflection_output_roundtrip() -> None:
    output = ReflectionOutput.model_validate(
        {
            "memory_summary": "我示弱骗过了赵无极，但苏晚比看上去危险。",
            "updated_worldview": "宗门弟子不全是蠢货，但都不可信。",
            "updated_goal": "先找机会看清石碑，再考虑丹药。",
            "relationship_updates": {
                "char_zhao": {"trust_delta": -5, "impression": "傲慢，但暂时没动手"},
                "char_su": {"trust_delta": -10, "impression": "示弱得太熟练了"},
            },
            "bottleneck_unlocked": False,
        }
    )
    assert output.relationship_updates["char_su"].trust_delta == -10
    assert output.bottleneck_unlocked is False


def test_evolution_proposal_converts_to_evolving_profile() -> None:
    proposal = EvolutionProposal.model_validate(
        {
            "identity": "落日谷新晋筑基散修",
            "temperament": "沉静、寡言，不再轻易示弱",
            "abilities": ["基础剑术", "残缺剑意"],
            "traits": ["左臂旧伤"],
            "reason": "在弥留之际参悟了残碑剑意，完成筑基。",
        }
    )
    profile = proposal.to_evolving_profile()
    assert profile.identity == "落日谷新晋筑基散修"
    assert profile.traits == ["左臂旧伤"]
    assert "reason" not in profile.model_dump()


def test_pick_actor_output_rejects_invalid_id() -> None:
    with pytest.raises(ValidationError):
        PickActorOutput.model_validate({"actor_id": "林渊"})


def test_empty_private_thought_and_action_intent_are_rejected() -> None:
    payload = copy.deepcopy(SAMPLE_SCENE)
    payload["events"][0]["private_thought"] = "   "
    with pytest.raises(ValidationError):
        Scene.model_validate(payload)

    payload = copy.deepcopy(SAMPLE_SCENE)
    payload["events"][0]["action_intent"] = ""
    with pytest.raises(ValidationError):
        Scene.model_validate(payload)


def test_empty_status_change_hp_is_rejected() -> None:
    with pytest.raises(ValidationError):
        RefereeOutput.model_validate(
            {
                "referee_result": "林渊被震退。",
                "state_diff": {"character_status": {"char_lin": {"hp": "  "}}},
                "triggered_opportunity_id": None,
            }
        )


def test_scene_event_state_diff_rejects_arbitrary_shape() -> None:
    payload = copy.deepcopy(SAMPLE_SCENE)
    payload["events"][0]["state_diff"] = {"arbitrary": {"nested": True}}
    with pytest.raises(ValidationError):
        Scene.model_validate(payload)


def test_world_and_character_reject_unknown_fields(
    world: World,
    characters: dict[str, Character],
) -> None:
    world_payload = world.model_dump(mode="json")
    world_payload["god_mode"] = True
    with pytest.raises(ValidationError):
        World.model_validate(world_payload)

    character_payload = characters["char_lin"].model_dump(mode="json")
    character_payload["hidden_flag"] = True
    with pytest.raises(ValidationError):
        Character.model_validate(character_payload)


def test_immutable_core_field_mutation_is_rejected(
    characters: dict[str, Character],
) -> None:
    lin = characters["char_lin"]
    with pytest.raises(ValidationError):
        lin.immutable_core.name = "改名"  # type: ignore[misc]
    assert lin.immutable_core.name == "林渊"


def test_scene_rejects_non_monotonic_or_duplicate_turns() -> None:
    payload = copy.deepcopy(SAMPLE_SCENE)
    payload["events"] = [
        {**SAMPLE_SCENE["events"][0], "turn": 2},
        {**SAMPLE_SCENE["events"][0], "turn": 1},
    ]
    with pytest.raises(ValidationError, match="events.turn"):
        Scene.model_validate(payload)

    payload["events"] = [
        {**SAMPLE_SCENE["events"][0], "turn": 1},
        {**SAMPLE_SCENE["events"][0], "turn": 1},
    ]
    with pytest.raises(ValidationError, match="events.turn"):
        Scene.model_validate(payload)


def test_scene_rejects_duplicate_triggered_opportunity() -> None:
    payload = copy.deepcopy(SAMPLE_SCENE)
    first = {
        **SAMPLE_SCENE["events"][0],
        "turn": 1,
        "triggered_opportunity_id": "opp_1",
    }
    second = {**first, "turn": 2}
    payload["events"] = [first, second]

    with pytest.raises(ValidationError, match="重复触发"):
        Scene.model_validate(payload)


def test_aftermath_outputs_reject_duplicate_rumors() -> None:
    with pytest.raises(ValidationError, match="public_rumors"):
        AftermathOutput(summary="余波。", public_rumors=["传闻", "传闻"])

    with pytest.raises(ValidationError, match="public_rumors"):
        PublicRumorsOutput(public_rumors=["传闻", "传闻"])
