"""信息隔离红线：hidden_truth、他人 private_thought、未参与事件绝不入上下文。"""

from __future__ import annotations

import pytest

from app.core.context_builder import ContextBuilder, ContextIsolationError
from app.schemas.character import Character
from app.schemas.scene import HiddenOpportunity, Scene, SceneEvent
from app.schemas.world import RumorItem, World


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
    assert scene.hidden_truth not in joined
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
    poisoned.private_memory.append(scene.hidden_truth)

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
    injured.inventory = ["半块干粮"]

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
    # 随身物品属于动态置底状态层，且只注入自己的物品。
    assert "半块干粮" in messages[-1]["content"]
    assert "青云宗护身玉佩" not in joined

    # 场景隐藏真相与局部布景之外的秘密绝不进入角色上下文。
    assert scene.hidden_truth not in joined
    assert "玉瓶（带毒筑基丹）" not in joined
    assert "藏在苏晚袖口暗袋中" not in joined
    assert "石台中央的玉瓶（筑基丹）" in joined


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


def test_referee_history_never_contains_private_thoughts(
    context_builder: ContextBuilder,
    scene: Scene,
) -> None:
    nobody_event = SceneEvent(
        turn=5,
        type="DIVINE_INJECT",
        referee_result="NOBODY-SECRET-EVENT",
        visible_to=[],
    )
    extended_scene = scene.model_copy(
        update={"events": [*scene.events, nobody_event]}
    )
    text = context_builder.format_referee_history(extended_scene)

    assert "赵无极修为碾压我" not in text
    assert "赵无极的秘密心里话" not in text
    assert "苏晚只对空气说的秘密" not in text
    assert "赵师兄先请" in text
    assert "石室顶部突然落下巨石" in text
    # 裁判全知：仅苏晚可见与无人可见的客观事件也应看到。
    assert "小女子只求活命" in text
    assert "NOBODY-SECRET-EVENT" in text


def test_pick_history_only_contains_broadcast_events(
    context_builder: ContextBuilder,
    scene: Scene,
) -> None:
    nobody_event = SceneEvent(
        turn=5,
        type="DIVINE_INJECT",
        referee_result="NOBODY-SECRET-EVENT",
        visible_to=[],
    )
    extended_scene = scene.model_copy(
        update={"events": [*scene.events, nobody_event]}
    )
    text = context_builder.format_pick_history(extended_scene)

    assert "赵师兄先请" in text
    assert "石室顶部突然落下巨石" in text
    assert "小女子只求活命" not in text
    assert "NOBODY-SECRET-EVENT" not in text
    assert "赵无极修为碾压我" not in text
    assert "赵无极的秘密心里话" not in text
    assert "苏晚只对空气说的秘密" not in text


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


def _alias_scene() -> Scene:
    return Scene(
        scene_id="scene_alias",
        mode="NORMAL",
        location="秘境石室",
        participants=["char_lin", "char_su"],
        initial_conflict="两人在石室相遇。",
        events=[
            SceneEvent(
                turn=1,
                type="CHARACTER_TURN",
                actor_id="char_su",
                actor_name="毒娘子",
                private_thought="不能让他知道我是毒娘子。",
                action_intent="低头整理袖口",
                speech="公子小心脚下。",
                referee_result="苏晚低头退到一旁。",
                visible_to=["char_su"],
            )
        ],
    )


def test_private_event_alias_is_not_leaked_to_other_character(
    context_builder: ContextBuilder,
    world: World,
    characters: dict[str, Character],
) -> None:
    alias_scene = _alias_scene()

    lin_messages = context_builder.build_character_messages(
        world, characters["char_lin"], alias_scene
    )
    lin_context = _joined(lin_messages)
    assert "毒娘子" not in lin_context
    assert "公子小心脚下" not in lin_context

    su_messages = context_builder.build_character_messages(
        world, characters["char_su"], alias_scene
    )
    assert "毒娘子（char_su）" in _joined(su_messages)


def test_private_event_alias_uses_authoritative_known_names(
    context_builder: ContextBuilder,
    world: World,
    characters: dict[str, Character],
) -> None:
    lin_messages = context_builder.build_character_messages(
        world,
        characters["char_lin"],
        _alias_scene(),
        known_names={"char_su": "苏晚"},
    )
    lin_context = _joined(lin_messages)

    assert "毒娘子" not in lin_context
    assert "苏晚（char_su）" in lin_context


def test_public_rumor_secret_keyword_is_not_implicitly_allowed(
    context_builder: ContextBuilder,
    world: World,
    characters: dict[str, Character],
    scene: Scene,
) -> None:
    poisoned_world = world.model_copy(deep=True)
    poisoned_world.macro_state.public_rumors.append(
        RumorItem(
            id="rumor_poison",
            content="石室其实是养蛊场。",
            created_day=1,
            expires_day=15,
        )
    )

    with pytest.raises(ContextIsolationError, match="场景设定"):
        context_builder.build_character_messages(
            poisoned_world,
            characters["char_lin"],
            scene,
        )


def test_public_rumor_opportunity_name_is_allowed(
    context_builder: ContextBuilder,
    world: World,
    characters: dict[str, Character],
    scene: Scene,
) -> None:
    public_world = world.model_copy(deep=True)
    public_world.macro_state.public_rumors.append(
        RumorItem(
            id="rumor_opportunity",
            content="有人看见残缺剑意石碑。",
            created_day=1,
            expires_day=15,
        )
    )

    messages = context_builder.build_character_messages(
        public_world,
        characters["char_lin"],
        scene,
    )
    assert "有人看见残缺剑意石碑" in _joined(messages)


def test_expired_public_rumor_is_not_injected_into_character_context(
    context_builder: ContextBuilder,
    world: World,
    characters: dict[str, Character],
    scene: Scene,
) -> None:
    later_world = world.model_copy(deep=True)
    later_world.clock.current_day = 20

    messages = context_builder.build_character_messages(
        later_world,
        characters["char_lin"],
        scene,
    )
    joined = _joined(messages)

    # rumor_001 第 15 天到期，rumor_002 第 30 天到期。
    assert "三日前落日山脉剑气冲霄" not in joined
    assert "青云宗已派内门精英封锁落日谷" in joined


def test_unrevealed_opportunity_name_in_history_is_blocked(
    context_builder: ContextBuilder,
    world: World,
    characters: dict[str, Character],
    scene: Scene,
) -> None:
    leaky_scene = scene.model_copy(deep=True)
    leaky_scene.events.append(
        SceneEvent(
            turn=5,
            type="DIVINE_INJECT",
            referee_result="林渊看见了残缺剑意石碑。",
        )
    )

    with pytest.raises(ContextIsolationError, match="隐藏机缘"):
        context_builder.build_character_messages(
            world,
            characters["char_lin"],
            leaky_scene,
        )


def test_trigger_condition_in_system_prompt_is_allowed(
    context_builder: ContextBuilder,
    world: World,
    characters: dict[str, Character],
    scene: Scene,
) -> None:
    trigger = scene.hidden_opportunities[0].trigger_condition
    custom = characters["char_lin"].model_copy(deep=True)
    custom.evolving_profile.temperament = trigger

    messages = context_builder.build_character_messages(world, custom, scene)

    assert trigger in messages[0]["content"]


def test_opportunity_name_in_private_memory_requires_revealed_phrases(
    context_builder: ContextBuilder,
    world: World,
    characters: dict[str, Character],
    scene: Scene,
) -> None:
    custom = characters["char_lin"].model_copy(deep=True)
    custom.private_memory.append("我总觉得残缺剑意石碑很关键。")

    with pytest.raises(ContextIsolationError, match="隐藏机缘"):
        context_builder.build_character_messages(world, custom, scene)

    custom.revealed_phrases.append("残缺剑意石碑")
    messages = context_builder.build_character_messages(world, custom, scene)
    assert "残缺剑意石碑" in _joined(messages)


def test_opportunity_name_in_own_progression_is_allowed(
    context_builder: ContextBuilder,
    world: World,
    characters: dict[str, Character],
    scene: Scene,
) -> None:
    custom = characters["char_lin"].model_copy(deep=True)
    custom.progression.bottleneck.requirement = "观察残缺剑意石碑"

    messages = context_builder.build_character_messages(world, custom, scene)

    assert "观察残缺剑意石碑" in messages[-1]["content"]


def test_allowlist_does_not_globally_allow_secret_keyword_substrings(
    context_builder: ContextBuilder,
    world: World,
) -> None:
    custom_scene = Scene(
        scene_id="scene_secret",
        mode="NORMAL",
        location="秘境石室",
        participants=["char_lin"],
        initial_conflict="角落有一座古怪的阵法。",
        secret_keywords=["传送阵"],
        hidden_opportunities=[
            HiddenOpportunity(
                id="opp_1",
                name="秘境传送阵",
                trigger_condition="找到阵眼",
                reward="开启传送阵离开",
            )
        ],
        events=[
            SceneEvent(
                turn=1,
                type="CHARACTER_TURN",
                actor_id="char_lin",
                actor_name="林渊",
                private_thought="这阵眼不简单。",
                action_intent="检查阵眼",
                speech="",
                referee_result="林渊发现了秘境传送阵。",
                triggered_opportunity_id="opp_1",
            )
        ],
    )
    allowed = ["开启传送阵离开"]

    with pytest.raises(ContextIsolationError, match="传送阵"):
        context_builder.assert_text_safe(
            "传送阵",
            world,
            custom_scene,
            allowed_phrases=allowed,
        )

    context_builder.assert_text_safe(
        "开启传送阵离开",
        world,
        custom_scene,
        allowed_phrases=allowed,
    )


def test_hidden_opportunity_in_scene_intro_is_blocked(
    context_builder: ContextBuilder,
    world: World,
    characters: dict[str, Character],
    scene: Scene,
) -> None:
    leaky_scene = scene.model_copy(
        update={"initial_conflict": "角落里的残缺剑意石碑似乎有古怪。"}
    )

    with pytest.raises(ContextIsolationError, match="场景设定"):
        context_builder.build_character_messages(
            world, characters["char_lin"], leaky_scene
        )
