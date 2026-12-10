"""Jinja2 Prompt 模板渲染检查。"""

from __future__ import annotations

from app.core.context_builder import ContextBuilder
from app.schemas.character import Character
from app.schemas.scene import HiddenOpportunity
from app.schemas.world import World

TEMPLATE_NAMES = [
    "character_system.j2",
    "character_tail.j2",
    "referee_resolve.j2",
    "reflection.j2",
    "evolution.j2",
    "pick_actor.j2",
    "daily_brief.j2",
    "aftermath_summary.j2",
    "aftermath_rumors.j2",
    "writer_render.j2",
]


def test_all_prompt_templates_exist(context_builder: ContextBuilder) -> None:
    for name in TEMPLATE_NAMES:
        assert (context_builder.prompts_dir / name).is_file(), name


def test_character_system_renders_core_profile_and_json_protocol(
    context_builder: ContextBuilder,
    world: World,
    characters: dict[str, Character],
) -> None:
    lin = characters["char_lin"]
    text = context_builder.render(
        "character_system.j2",
        tone=world.meta.tone,
        core=lin.immutable_core,
        profile=lin.evolving_profile,
    )

    assert "林渊" in text
    assert lin.immutable_core.core_obsession in text
    assert "底层散修" in text
    assert "thought" in text
    assert "action_intent" in text
    assert "speech" in text
    assert "只输出一个合法 JSON 对象" in text
    assert "养蛊场" not in text


def test_character_tail_renders_cognition_relationships_and_progression(
    context_builder: ContextBuilder,
    characters: dict[str, Character],
) -> None:
    lin = characters["char_lin"]
    text = context_builder.render(
        "character_tail.j2",
        cognitive=lin.cognitive_card,
        rels=lin.relationships,
        prog=lin.progression,
        status=lin.status,
        inventory=lin.inventory,
        local_state_text="- 环境：毒瘴渗入",
        ticking_clocks=[
            {"name": "秘境崩塌", "remaining_hours": 72},
        ],
        known_names={"char_zhao": "赵无极"},
    )

    assert "subjective_worldview" not in text
    assert "毒瘴渗入" in text
    assert "秘境崩塌（剩余 72 小时）" in text
    assert "宗门弟子都是吃人不吐骨头的伪君子" in text
    assert "赵无极（char_zhao）" in text
    assert "信任度 -40" in text
    assert "生命：健康" in text
    assert "炼气后期（九层）" in text
    assert "已锁定" in text


def test_referee_prompt_sees_hidden_truth_and_opportunities(
    context_builder: ContextBuilder,
    world: World,
) -> None:
    opportunity = HiddenOpportunity(
        id="opp_1",
        name="残缺剑意石碑",
        trigger_condition="放弃争夺丹药并观察角落焦黑石碑",
        reward="领悟剑意，解锁筑基瓶颈",
    )
    text = context_builder.render(
        "referee_resolve.j2",
        world_rules=world.world_rules,
        hidden_truth="落日秘境是上古剑修设下的养蛊场。",
        local_state={"玉瓶": "石台中央"},
        ticking_clocks=[
            {
                "id": "clk_realm_collapse",
                "name": "秘境崩塌",
                "remaining_hours": 72,
            }
        ],
        hidden_opportunities=[opportunity.model_dump(mode="json")],
        triggered_opportunity_ids=["opp_0"],
        override_rules="秘境内空间紊乱，所有传音符彻底失效；灵力消耗速度加倍。",
        visible_history="林渊后退半步。",
        character_states={
            "char_lin": {
                "status": {
                    "hp": "轻伤",
                    "alive": True,
                    "debuffs": ["左臂剑伤"],
                },
                "inventory": ["护身玉佩"],
            }
        },
        actor_name="赵无极",
        actor_id="char_zhao",
        action_intent="拔剑斩向林渊",
    )

    assert "养蛊场" in text
    assert "triggered_opportunity_id" in text
    assert "opp_1" in text
    assert "赵无极" in text
    assert "拔剑斩向林渊" in text
    assert '"inventory": [' in text
    assert "左臂剑伤" in text
    assert "护身玉佩" in text
    assert "玉瓶" in text
    assert "clk_realm_collapse" in text
    assert "秘境内空间紊乱" in text
    assert "本场已触发的机缘 ID" in text
    assert "opp_0" in text
    assert "不得再次触发" in text


def test_reflection_prompt_demands_cognitive_update_not_profile(
    context_builder: ContextBuilder,
    characters: dict[str, Character],
) -> None:
    lin = characters["char_lin"]
    text = context_builder.render(
        "reflection.j2",
        core=lin.immutable_core,
        visible_log="林渊后退半步，赵无极冷笑。",
        cognitive=lin.cognitive_card,
        progression=lin.progression,
        status=lin.status,
        inventory=lin.inventory,
        rels=lin.relationships,
        known_names={"char_zhao": "赵无极"},
    )

    assert "memory_summary" in text
    assert "updated_worldview" in text
    assert "updated_goal" in text
    assert "relationship_updates" in text
    assert "bottleneck_unlocked" in text
    assert "不得输出任何 evolving_profile 字段" in text
    assert lin.progression.bottleneck.requirement in text
    assert "赵无极（char_zhao）" in text


def test_evolution_prompt_requires_reason_and_forbids_core_change(
    context_builder: ContextBuilder,
    characters: dict[str, Character],
) -> None:
    lin = characters["char_lin"]
    text = context_builder.render(
        "evolution.j2",
        core=lin.immutable_core,
        profile=lin.evolving_profile.model_dump(mode="json"),
        visible_log="林渊在石室角落参悟了残缺剑意。",
    )

    assert "identity" in text
    assert "temperament" in text
    assert "abilities" in text
    assert "traits" in text
    assert "reason" in text
    assert "不得改变 immutable_core" in text


def test_pick_actor_prompt_only_renders_id_and_name(
    context_builder: ContextBuilder,
) -> None:
    text = context_builder.render(
        "pick_actor.j2",
        participants=[
            {
                "id": "char_lin",
                "name": "林渊",
                "private_memory": ["SECRET-MEMORY"],
                "cognitive_card": {"current_goal": "SECRET-GOAL"},
            },
            {"id": "char_zhao", "name": "赵无极"},
        ],
        visible_history="林渊后退半步。",
        forced_actor_id=None,
    )

    assert "char_lin｜林渊" in text
    assert "char_zhao｜赵无极" in text
    assert "天道优先指定" in text
    assert '"actor_id"' in text
    assert "SECRET-MEMORY" not in text
    assert "SECRET-GOAL" not in text


def test_character_system_and_referee_prompts_respect_scene_mode(
    context_builder: ContextBuilder,
    world: World,
    characters: dict[str, Character],
) -> None:
    lin = characters["char_lin"]
    normal_char = context_builder.render(
        "character_system.j2",
        tone=world.meta.tone,
        core=lin.immutable_core,
        profile=lin.evolving_profile,
        scene_mode="NORMAL",
    )
    dungeon_char = context_builder.render(
        "character_system.j2",
        tone=world.meta.tone,
        core=lin.immutable_core,
        profile=lin.evolving_profile,
        scene_mode="DUNGEON",
    )
    assert "严禁把日常交锋强行演成草木皆兵的谍战算计" in normal_char
    assert "当前为高压冲突舞台" in dungeon_char

    ref_normal = context_builder.render(
        "referee_resolve.j2",
        world_rules=world.world_rules,
        hidden_truth="无",
        local_state={},
        ticking_clocks=[],
        hidden_opportunities=[],
        triggered_opportunity_ids=[],
        override_rules="无",
        visible_history="无",
        character_states={},
        actor_name="林渊",
        actor_id="char_lin",
        action_intent="迈步走开",
        scene_mode="NORMAL",
        other_participants=["赵无极", "苏晚"],
    )
    assert "其他在场可控角色（严禁代其发言或代做决策）】赵无极、苏晚" in ref_normal
    assert "当前为常规叙事场（NORMAL）" in ref_normal
    assert "社交八卦写入 debuffs" in ref_normal

    refl = context_builder.render(
        "reflection.j2",
        core=lin.immutable_core,
        visible_log="林渊与赵无极对视。",
        cognitive=lin.cognitive_card,
        progression=lin.progression,
        status=lin.status,
        inventory=lin.inventory,
        rels=lin.relationships,
        known_names={"char_zhao": "赵无极"},
        present_others=[{"id": "char_zhao", "name": "赵无极"}],
    )
    assert "本场在场可评价角色" in refl
    assert "赵无极（char_zhao）" in refl
