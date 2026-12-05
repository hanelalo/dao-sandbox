"""PATCH 深合并语义：空字典表示显式清空。"""

from __future__ import annotations

from app.schemas.api import CharacterPatch, WorldPatch
from app.schemas.character import Character
from app.schemas.world import World


def test_world_patch_empty_factions_clears_only_that_dict(
    world: World,
) -> None:
    patch = WorldPatch.model_validate(
        {"macro_state": {"factions": {}}}
    )

    updated = patch.apply(world)

    assert updated.macro_state.factions == {}
    assert (
        updated.macro_state.public_rumors
        == world.macro_state.public_rumors
    )
    assert updated.world_rules == world.world_rules
    assert updated.clock == world.clock


def test_world_patch_updates_world_rules_without_clearing_macro_state(
    world: World,
) -> None:
    patch = WorldPatch.model_validate({"world_rules": "新的世界硬规则。"})

    updated = patch.apply(world)

    assert updated.world_rules == "新的世界硬规则。"
    assert updated.macro_state == world.macro_state


def test_character_patch_empty_relationships_clears_only_that_field(
    characters: dict[str, Character],
) -> None:
    lin = characters["char_lin"]
    patch = CharacterPatch.model_validate({"relationships": {}})

    updated = patch.apply(lin)

    assert updated.relationships == {}
    assert updated.evolving_profile == lin.evolving_profile
    assert updated.progression == lin.progression


def test_character_patch_removes_only_named_relationship(
    characters: dict[str, Character],
) -> None:
    lin = characters["char_lin"]
    patch = CharacterPatch.model_validate(
        {"relationship_removals": ["char_su"]}
    )

    updated = patch.apply(lin)

    assert "char_su" not in updated.relationships
    assert updated.relationships["char_zhao"] == lin.relationships["char_zhao"]
    assert updated.private_memory == lin.private_memory
