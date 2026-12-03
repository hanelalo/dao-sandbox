"""信息隔离红线：hidden_truth、他人 private_thought、未参与事件绝不入上下文。"""

from __future__ import annotations

import pytest

from app.core.context_builder import ContextBuilder, ContextIsolationError
from app.schemas.character import Character
from app.schemas.scene import Scene
from app.schemas.world import World


def _joined(messages: list[dict[str, str]]) -> str:
    return "\n".join(message["content"] for message in messages)


def test_message_order_is_prompt_caching_friendly(
    context_builder: ContextBuilder,
    world: World,
    characters: dict[str, Character],
    scene: Scene,
) -> None:
    messages = context_builder.build_character_messages(
        world, characters["char_lin"], scene
    )

    assert [message["role"] for message in messages] == [
        "system",
        "user",
        "user",
        "user",
    ]
    assert "扮演角色【林渊】" in messages[0]["content"]
    assert "过往记忆" in messages[1]["content"]
    assert "本场已发生" in messages[2]["content"]
    assert "当前目标" in messages[3]["content"]
    # 静态 System 在最前，逐轮变化的认知卡在最后。
    assert (
        characters["char_lin"].cognitive_card.current_goal
        not in messages[0]["content"]
    )


def test_lin_cannot_see_hidden_truth_or_others_thoughts(
    context_builder: ContextBuilder,
    world: World,
    characters: dict[str, Character],
    scene: Scene,
) -> None:
    messages = context_builder.build_character_messages(
        world, characters["char_lin"], scene
    )
    joined = _joined(messages)

    assert "养蛊场" not in joined
    assert world.objective_world.hidden_truth not in joined
    assert "赵无极的秘密心里话" not in joined
    assert "苏晚只对空气说的秘密" not in joined

    # 林渊自己的内心可以看到。
    assert "赵无极修为碾压我" in joined
    # 公开事件与裁判结果可以看到。
    assert "赵师兄先请" in joined
    assert "林渊退后半步" in joined
    assert "石室顶部突然落下巨石" in joined


def test_lin_cannot_see_event_from_private_subset(
    context_builder: ContextBuilder,
    world: World,
    characters: dict[str, Character],
    scene: Scene,
) -> None:
    """turn 4 只对苏晚可见，林渊上下文中不得出现其台词或结果。"""
    messages = context_builder.build_character_messages(
        world, characters["char_lin"], scene
    )
    joined = _joined(messages)

    assert "小女子只求活命" not in joined
    assert "苏晚退到角落" not in joined


def test_other_action_intent_is_not_leaked(
    context_builder: ContextBuilder,
    world: World,
    characters: dict[str, Character],
    scene: Scene,
) -> None:
    messages = context_builder.build_character_messages(
        world, characters["char_lin"], scene
    )
    joined = _joined(messages)

    # 他人 action_intent 不进入公开历史，只保留台词与裁判结果。
    assert "用左手暗暗掐诀" not in joined
    assert "算你识相。苏姑娘，你也想要这丹药？" in joined


def test_su_sees_own_private_turn_but_not_lin_thought(
    context_builder: ContextBuilder,
    world: World,
    characters: dict[str, Character],
    scene: Scene,
) -> None:
    messages = context_builder.build_character_messages(
        world, characters["char_su"], scene
    )
    joined = _joined(messages)

    assert "赵无极修为碾压我" not in joined
    assert "赵无极的秘密心里话" not in joined
    assert "苏晚只对空气说的秘密" in joined
    assert "苏晚退到角落" in joined
    assert "养蛊场" not in joined


def test_non_participant_is_rejected(
    context_builder: ContextBuilder,
    world: World,
    characters: dict[str, Character],
) -> None:
    other_scene = Scene(
        scene_id="scene_002",
        mode="NORMAL",
        location="落日谷外围",
        participants=["char_lin", "char_zhao"],
        initial_conflict="封锁谷口。",
    )
    with pytest.raises(ValueError, match="不在场景"):
        context_builder.build_character_messages(
            world, characters["char_su"], other_scene
        )


def test_hidden_truth_guard_blocks_poisoned_private_memory(
    context_builder: ContextBuilder,
    world: World,
    characters: dict[str, Character],
    scene: Scene,
) -> None:
    poisoned = characters["char_lin"].model_copy(deep=True)
    poisoned.private_memory.append(world.objective_world.hidden_truth)

    with pytest.raises(ContextIsolationError, match="hidden_truth"):
        context_builder.build_character_messages(world, poisoned, scene)


def test_memory_window_keeps_only_latest_fifteen(
    context_builder: ContextBuilder,
    world: World,
    characters: dict[str, Character],
    scene: Scene,
) -> None:
    character = characters["char_lin"].model_copy(deep=True)
    character.private_memory = [f"记忆编号{index:02d}" for index in range(20)]

    messages = context_builder.build_character_messages(world, character, scene)
    joined = _joined(messages)

    assert "记忆编号04" not in joined
    assert "记忆编号05" in joined
    assert "记忆编号19" in joined


def test_empty_scene_history_has_explicit_placeholder(
    context_builder: ContextBuilder,
    world: World,
    characters: dict[str, Character],
) -> None:
    empty_scene = Scene(
        scene_id="scene_003",
        mode="NORMAL",
        location="秘境石室",
        participants=["char_lin"],
        initial_conflict="独自醒来。",
    )
    messages = context_builder.build_character_messages(
        world, characters["char_lin"], empty_scene
    )
    assert "本场尚无公开事件" in _joined(messages)


def test_explicit_empty_visible_to_is_not_broadcast(
    context_builder: ContextBuilder,
    world: World,
    characters: dict[str, Character],
    scene: Scene,
) -> None:
    hidden_event = scene.events[0].model_copy(
        update={
            "turn": 5,
            "type": "DIVINE_INJECT",
            "actor_id": None,
            "actor_name": None,
            "private_thought": None,
            "action_intent": None,
            "speech": None,
            "referee_result": "只有天道自己知道的暗流：北侧石壁后还有一条密道。",
            "visible_to": [],
        }
    )
    private_scene = scene.model_copy(update={"events": [*scene.events, hidden_event]})

    for character_id in ("char_lin", "char_su"):
        messages = context_builder.build_character_messages(
            world, characters[character_id], private_scene
        )
        assert "北侧石壁后还有一条密道" not in _joined(messages)


def test_omitted_visible_to_is_broadcast(
    context_builder: ContextBuilder,
    world: World,
    characters: dict[str, Character],
    scene: Scene,
) -> None:
    broadcast_event = scene.events[0].model_copy(
        update={
            "turn": 6,
            "type": "DIVINE_INJECT",
            "actor_id": None,
            "actor_name": None,
            "private_thought": None,
            "action_intent": None,
            "speech": None,
            "referee_result": "整座石室响起一声沉闷的钟鸣。",
            "visible_to": None,
        }
    )
    broadcast_scene = scene.model_copy(
        update={"events": [*scene.events, broadcast_event]}
    )

    messages = context_builder.build_character_messages(
        world, characters["char_lin"], broadcast_scene
    )
    assert "整座石室响起一声沉闷的钟鸣" in _joined(messages)


def test_status_clock_rumors_participants_and_names_are_injected(
    context_builder: ContextBuilder,
    world: World,
    characters: dict[str, Character],
    scene: Scene,
) -> None:
    injured = characters["char_lin"].model_copy(deep=True)
    injured.status.hp = "轻伤"
    injured.status.debuffs = ["左臂剑伤"]

    messages = context_builder.build_character_messages(
        world,
        injured,
        scene,
        known_names={"char_zhao": "赵无极", "char_su": "苏晚"},
    )
    joined = _joined(messages)

    assert world.clock.time_desc in joined
    assert "落日秘境毒瘴合拢、彻底崩塌" in joined
    assert "三日前落日山脉剑气冲霄" in joined
    assert "林渊（char_lin）" in joined
    assert "赵无极（char_zhao）" in joined
    assert "轻伤" in messages[-1]["content"]
    assert "左臂剑伤" in messages[-1]["content"]

    # 明确只注入公开字段：key_items 中的秘密描述不得进入角色 Prompt。
    assert "玉瓶（带毒筑基丹）" not in joined
    assert "青云宗护身玉佩" not in joined
    assert "藏在苏晚袖口暗袋中" not in joined


def test_hidden_truth_subclause_in_system_is_blocked(
    context_builder: ContextBuilder,
    world: World,
    characters: dict[str, Character],
    scene: Scene,
) -> None:
    poisoned = characters["char_lin"].model_copy(deep=True)
    poisoned.evolving_profile.temperament = (
        "石室中央的【筑基丹】表面涂有无色慢性散功毒"
    )

    with pytest.raises(ContextIsolationError, match="系统人设"):
        context_builder.build_character_messages(world, poisoned, scene)


def test_hidden_opportunity_in_system_is_blocked(
    context_builder: ContextBuilder,
    world: World,
    characters: dict[str, Character],
    scene: Scene,
) -> None:
    poisoned = characters["char_lin"].model_copy(deep=True)
    poisoned.evolving_profile.temperament = "残缺剑意石碑"

    with pytest.raises(ContextIsolationError, match="系统人设"):
        context_builder.build_character_messages(world, poisoned, scene)


def test_scene_intro_leaking_hidden_truth_clause_is_blocked(
    context_builder: ContextBuilder,
    world: World,
    characters: dict[str, Character],
    scene: Scene,
) -> None:
    leaky_scene = scene.model_copy(
        update={"initial_conflict": "石室中央的【筑基丹】表面涂有无色慢性散功毒"}
    )

    with pytest.raises(ContextIsolationError, match="场景设定"):
        context_builder.build_character_messages(
            world, characters["char_lin"], leaky_scene
        )


def test_other_private_thought_in_memory_is_blocked(
    context_builder: ContextBuilder,
    world: World,
    characters: dict[str, Character],
    scene: Scene,
) -> None:
    poisoned = characters["char_lin"].model_copy(deep=True)
    poisoned.private_memory.append("赵无极的秘密心里话：先稳住二人，再逐个除掉。")

    with pytest.raises(ContextIsolationError, match="private_thought"):
        context_builder.build_character_messages(world, poisoned, scene)


def test_public_history_never_contains_private_thoughts(
    context_builder: ContextBuilder,
    scene: Scene,
) -> None:
    text = context_builder.format_public_history(scene)

    assert "赵无极修为碾压我" not in text
    assert "赵无极的秘密心里话" not in text
    assert "苏晚只对空气说的秘密" not in text
    assert "赵师兄先请" in text
    assert "石室顶部突然落下巨石" in text
    assert "小女子只求活命" in text


def test_relationship_falls_back_to_id_without_known_names(
    context_builder: ContextBuilder,
    world: World,
    characters: dict[str, Character],
) -> None:
    empty_scene = Scene(
        scene_id="scene_004",
        mode="NORMAL",
        location="秘境石室",
        participants=["char_lin"],
        initial_conflict="独自醒来。",
    )
    messages = context_builder.build_character_messages(
        world, characters["char_lin"], empty_scene
    )
    tail = messages[-1]["content"]

    assert "char_zhao" in tail
    assert "赵无极（char_zhao）" not in tail


def test_pick_actor_participants_only_expose_id_and_name(
    context_builder: ContextBuilder,
    characters: dict[str, Character],
) -> None:
    participants = context_builder.pick_actor_participants(characters.values())

    assert {participant.id for participant in participants} == set(characters)
    for participant in participants:
        assert set(participant.model_dump()) == {"id", "name"}
