"""服务层硬性校验：参与者、死者、关系网、隐藏机缘与裁判状态 Diff。"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING

from app.core.context_builder import ContextBuilder, ContextIsolationError
from app.core.state_manager import StateManager
from app.schemas.agent_io import RefereeStateDiff, RelationshipUpdate
from app.schemas.character import Character
from app.schemas.scene import Scene
from app.schemas.world import DEFAULT_RUMOR_TTL_DAYS, RumorItem, World
from app.services.errors import (
    InvalidOperationError,
    OperationConflictError,
    ResourceNotFoundError,
)

if TYPE_CHECKING:
    from app.core.world_repository import WorldRepository
    from app.services.knowledge_service import KnowledgeService


def load_scene_or_404(state: StateManager, scene_id: str) -> Scene:
    try:
        return state.load_scene(scene_id)
    except FileNotFoundError as exc:
        raise ResourceNotFoundError(f"场景不存在：{scene_id}") from exc
    except ValueError as exc:
        raise InvalidOperationError(str(exc)) from exc


def load_character_or_404(state: StateManager, character_id: str) -> Character:
    try:
        return state.load_character(character_id)
    except FileNotFoundError as exc:
        raise ResourceNotFoundError(f"角色不存在：{character_id}") from exc
    except ValueError as exc:
        raise InvalidOperationError(str(exc)) from exc


def ensure_scene_active(scene: Scene) -> None:
    if scene.status == "SUSPENDED":
        raise OperationConflictError(
            f"场景 {scene.scene_id} 已挂起，请先恢复后再继续推演"
        )
    if scene.status != "ACTIVE":
        raise OperationConflictError(f"场景 {scene.scene_id} 已结算，无法继续推演")


def ensure_scene_open(scene: Scene) -> None:
    if scene.status not in {"ACTIVE", "SUSPENDED"}:
        raise OperationConflictError(f"场景 {scene.scene_id} 已结算，无法执行此操作")


def ensure_participant(scene: Scene, character_id: str, *, label: str) -> None:
    if character_id not in scene.participants:
        raise InvalidOperationError(
            f"{label} {character_id} 不在场景 {scene.scene_id} 的参与者中"
        )


def ensure_active_participant(
    scene: Scene,
    character_id: str,
    *,
    label: str,
) -> None:
    if character_id not in scene.participants:
        raise InvalidOperationError(
            f"{label} {character_id} 不在场景 {scene.scene_id} 的参与者中"
        )
    if character_id in scene.exited_participants:
        raise InvalidOperationError(
            f"{label} {character_id} 已退场，当前不在场景 {scene.scene_id} 的舞台上"
        )


def ensure_alive(character: Character, *, label: str) -> None:
    if not character.status.alive:
        raise InvalidOperationError(f"{label} {character.id} 已死亡，不能参与行动")


def select_actor(
    scene: Scene,
    characters: Mapping[str, Character],
    *,
    character_id: str,
    label: str,
    active_only: bool = True,
) -> Character:
    """校验被指定/被选中的角色在场且存活。"""
    if active_only:
        ensure_active_participant(scene, character_id, label=label)
    else:
        ensure_participant(scene, character_id, label=label)
    character = characters[character_id]
    ensure_alive(character, label=label)
    return character


def validate_relationship_updates(
    actor_id: str,
    scene: Scene,
    updates: Mapping[str, RelationshipUpdate],
) -> None:
    """复盘关系更新只能指向本场其他在场角色。"""
    for other_id in updates:
        if other_id == actor_id:
            raise InvalidOperationError("relationship_updates 不允许包含角色自身")
        if other_id not in scene.participants:
            raise InvalidOperationError(
                f"relationship_updates 包含非在场角色：{other_id}"
            )


def validate_triggered_opportunity(
    scene: Scene,
    opportunity_id: str | None,
) -> None:
    if opportunity_id is None:
        return
    if scene.opportunity(opportunity_id) is None:
        raise InvalidOperationError(
            f"triggered_opportunity_id {opportunity_id} 不属于本场隐藏机缘"
        )
    if any(
        event.triggered_opportunity_id == opportunity_id
        for event in scene.events
    ):
        raise InvalidOperationError(
            f"隐藏机缘 {opportunity_id} 已在场景中触发过，不能重复触发"
        )


def validate_visible_to(
    scene: Scene,
    visible_to: Sequence[str] | None,
    *,
    active_only: bool = True,
) -> None:
    if visible_to is None:
        return
    if len(visible_to) != len(set(visible_to)):
        raise InvalidOperationError("visible_to 中存在重复角色")
    allowed = set(
        scene.active_participants() if active_only else scene.participants
    )
    unknown = set(visible_to) - allowed
    if unknown:
        raise InvalidOperationError(
            f"visible_to 包含非在场角色（含已退场）：{sorted(unknown)}"
        )


def validate_evolution_targets(
    scene: Scene,
    characters: Mapping[str, Character],
    character_ids: Sequence[str],
) -> list[str]:
    """去重并校验手动触发蜕变的角色：必须曾参演本场且存活（含中途退场者）。"""
    result: list[str] = []
    for character_id in character_ids:
        if character_id in result:
            continue
        select_actor(
            scene,
            characters,
            character_id=character_id,
            label="蜕变目标",
            active_only=False,
        )
        result.append(character_id)
    return result


def _hidden_names(scenes: Sequence[Scene]) -> list[str]:
    result: list[str] = []
    for scene in scenes:
        for opportunity in scene.hidden_opportunities:
            cleaned = opportunity.name.strip()
            if cleaned and cleaned not in result:
                result.append(cleaned)
    return result


def _hidden_truth_phrases(
    context: ContextBuilder,
    scenes: Sequence[Scene],
) -> list[str]:
    result: list[str] = []
    for scene in scenes:
        for phrase in context.scene_hidden_truth_phrases(scene):
            if phrase not in result:
                result.append(phrase)
    return result


def _all_scene_secret_phrases(
    context: ContextBuilder,
    scenes: Sequence[Scene],
) -> list[str]:
    result: list[str] = []
    for scene in scenes:
        for phrase in context.scene_secret_phrases(scene):
            if phrase not in result:
                result.append(phrase)
    return result


def _private_thoughts(
    context: ContextBuilder,
    scenes: Sequence[Scene],
    *,
    exclude_character_id: str | None = None,
) -> list[str]:
    result: list[str] = []
    for scene in scenes:
        for thought in context.other_private_thoughts(
            scene,
            exclude_character_id=exclude_character_id,
        ):
            cleaned = thought.strip()
            if cleaned and cleaned not in result:
                result.append(cleaned)
    return result


def validate_scene_setup(
    context: ContextBuilder,
    state: StateManager,
    world: World,
    scene: Scene,
    *,
    exclude_scene_id: str | None = None,
    repo: WorldRepository | None = None,
    knowledge: KnowledgeService | None = None,
) -> None:
    """建场或改场时拒绝会进入角色上下文的秘密或他人内心。

    `exclude_scene_id` 用于 `PATCH /api/scenes/{id}`：排除本场景落盘前的旧版本
    秘密，防止作者修改/清除旧秘密后被旧版本自身拦截；但本场景已有事件的
    `private_thought` 仍必须纳入禁止列表，防止改局把角色内心写进布景。
    """
    existing = repo.list_scenes() if repo is not None else state.list_scenes()
    other_scenes = (
        [item for item in existing if item.scene_id != exclude_scene_id]
        if exclude_scene_id is not None
        else existing
    )
    thought_scenes = (
        [*other_scenes, scene] if exclude_scene_id is not None else existing
    )
    public_facts = (
        knowledge.public_fact_phrases() if knowledge is not None else []
    )
    try:
        context.assert_scene_setup_safe(
            world,
            scene,
            forbidden_private_thoughts=_private_thoughts(context, thought_scenes),
            extra_secret_phrases=_all_scene_secret_phrases(context, other_scenes),
            allowed_truth_phrases=public_facts,
        )
        if knowledge is not None:
            setup_texts = [
                scene.location,
                scene.initial_conflict,
                scene.override_rules or "",
                *(str(k) for k in scene.local_state),
                *(str(v) for v in scene.local_state.values()),
                *(clock.name for clock in scene.ticking_clocks),
                *(clock.expiry_hook or "" for clock in scene.ticking_clocks),
            ]
            combined = "\n".join(part for part in setup_texts if part)
            if combined:
                knowledge.assert_observer_text_safe(
                    combined,
                    None,
                    scene=scene,
                    allowed_phrases=public_facts,
                    location="场景公开设定",
                )
    except ContextIsolationError as exc:
        raise InvalidOperationError(str(exc)) from exc


def validate_world_visible_fields(
    context: ContextBuilder,
    state: StateManager,
    world: World,
    *,
    prior_public_rumors: Sequence[str] = (),
    repo: WorldRepository | None = None,
    knowledge: KnowledgeService | None = None,
) -> None:
    """世界 PATCH / PUT 时拒绝会进入角色上下文的秘密或他人内心。

    `prior_public_rumors` 必须是**写入前**的公开传闻；不能用候选传闻
    自身充当 allowlist，否则未公开机缘名会自我授权。
    """
    scenes = repo.list_scenes() if repo is not None else state.list_scenes()
    public_facts = (
        knowledge.public_fact_phrases() if knowledge is not None else []
    )
    try:
        context.assert_world_visible_fields_safe(
            world,
            hidden_names=_hidden_names(scenes),
            hidden_truth_phrases=_hidden_truth_phrases(context, scenes),
            allowed_public_names=context.public_rumor_allowlist(
                scenes,
                prior_public_rumors,
            ),
            allowed_truth_phrases=public_facts,
            forbidden_private_thoughts=_private_thoughts(context, scenes),
        )
        if knowledge is not None:
            world_texts = [
                ("世界基调", world.meta.tone),
                ("时间描述", world.clock.time_desc),
                *(
                    [("世界常识摘要", world.character_rules_summary)]
                    if world.character_rules_summary
                    else []
                ),
                *[
                    (f"公开传闻[{index}]", rumor.content)
                    for index, rumor in enumerate(world.macro_state.public_rumors)
                ],
            ]
            for label, text in world_texts:
                knowledge.assert_observer_text_safe(
                    text,
                    None,
                    allowed_phrases=public_facts,
                    include_all_non_public=True,
                    location=label,
                )
    except ContextIsolationError as exc:
        raise InvalidOperationError(str(exc)) from exc


def validate_character_visible_fields(
    context: ContextBuilder,
    state: StateManager,
    world: World,
    character: Character,
    *,
    repo: WorldRepository | None = None,
    knowledge: KnowledgeService | None = None,
) -> None:
    """X 光保存时拒绝会进入该角色上下文的秘密或他人内心。"""
    scenes = repo.list_scenes() if repo is not None else state.list_scenes()
    spec = (
        knowledge.security_spec_for(character) if knowledge is not None else None
    )
    try:
        context.assert_character_visible_fields_safe(
            world,
            character,
            hidden_names=_hidden_names(scenes),
            hidden_truth_phrases=_hidden_truth_phrases(context, scenes),
            extra_allowed_phrases=spec.allowed_phrases if spec is not None else (),
            forbidden_private_thoughts=_private_thoughts(
                context,
                scenes,
                exclude_character_id=character.id,
            ),
        )
        if knowledge is not None:
            fields_to_check = [
                character.evolving_profile.identity,
                character.evolving_profile.temperament,
                *character.evolving_profile.abilities,
                *character.evolving_profile.traits,
                character.cognitive_card.subjective_worldview,
                character.cognitive_card.current_goal,
                character.location,
                character.status.hp,
                *character.status.debuffs,
                *character.inventory,
                *(rel.impression for rel in character.relationships.values()),
                *character.private_memory,
                *(mem.note for mem in character.memories),
                *character.core_commitments,
            ]
            combined = "\n".join(item for item in fields_to_check if item)
            if combined:
                knowledge.assert_observer_text_safe(
                    combined,
                    character,
                    allowed_phrases=character.revealed_phrases,
                    location=f"{character.immutable_core.name} 的档案字段",
                )
    except ContextIsolationError as exc:
        raise InvalidOperationError(str(exc)) from exc


def apply_referee_state_diff(
    world: World,
    characters: Mapping[str, Character],
    scene: Scene,
    diff: RefereeStateDiff,
) -> tuple[World, dict[str, Character], Scene]:
    """在深拷贝上校验并应用裁判 Diff，任何非法字段都会中止整轮。

    - `character_updates` 只能修改本场参与者，且禁止复活死者；
    - `inventory_add` 会去重追加，`inventory_remove` 必须真实持有；
    - `ticking_clocks` 只能调整本场已有倒计时的剩余小时数；
    - `scene_local_state` 浅合并进当前场景；
    - `new_public_rumors` 转为带默认保质期的 `RumorItem` 写入天下公告板。
    """
    participant_set = set(scene.active_participants())
    updated_world = world.model_copy(deep=True)
    updated_scene = scene.model_copy(deep=True)
    updated_characters = {
        character_id: character.model_copy(deep=True)
        for character_id, character in characters.items()
    }

    for character_id, change in diff.character_updates.items():
        if character_id not in participant_set:
            raise InvalidOperationError(
                f"state_diff.character_updates 包含非在场角色：{character_id}"
            )
        character = updated_characters[character_id]
        if change.alive is True and not character.status.alive:
            raise InvalidOperationError(
                f"state_diff 试图复活已死亡角色：{character_id}"
            )
        if change.hp is not None:
            character.status.hp = change.hp
        if change.alive is not None:
            character.status.alive = change.alive
        if change.debuffs is not None:
            character.status.debuffs = change.debuffs
        for item in change.inventory_add:
            if item not in character.inventory:
                character.inventory.append(item)
        for item in change.inventory_remove:
            if item not in character.inventory:
                raise InvalidOperationError(
                    f"state_diff 试图移除角色 {character_id} 未持有的物品：{item}"
                )
            character.inventory.remove(item)

    updated_scene.local_state.update(diff.scene_local_state)

    clocks = {clock.id: clock for clock in updated_scene.ticking_clocks}
    for clock_id, remaining_hours in diff.ticking_clocks.items():
        clock = clocks.get(clock_id)
        if clock is None:
            raise InvalidOperationError(
                f"state_diff.ticking_clocks 包含本场不存在的倒计时：{clock_id}"
            )
        clock.remaining_hours = remaining_hours

    existing_contents = {
        rumor.content for rumor in updated_world.macro_state.public_rumors
    }
    current_day = updated_world.clock.current_day
    for content in diff.new_public_rumors:
        if content in existing_contents:
            continue
        updated_world.macro_state.public_rumors.append(
            RumorItem(
                id=f"rumor_{uuid.uuid4().hex[:8]}",
                content=content,
                created_day=current_day,
                expires_day=current_day + DEFAULT_RUMOR_TTL_DAYS,
            )
        )
        existing_contents.add(content)

    return updated_world, updated_characters, updated_scene
