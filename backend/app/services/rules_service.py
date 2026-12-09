"""V1.7 M20 规则护栏与裁判增强服务：战力比较参考、diff 硬校验与可选命运骰。"""

from __future__ import annotations

import random
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from app.config import Settings, get_settings
from app.core.state_manager import StateManager
from app.schemas.agent_io import (
    CharacterStateUpdate,
    LocationMoveDiff,
    RealmChangeDiff,
    RefereeStateDiff,
)
from app.schemas.character import Character
from app.schemas.entities import Item, Location, PowerSystem
from app.schemas.rules import FateDiceRoll, FateDiceTier, RuleProposal
from app.schemas.scene import Scene

if TYPE_CHECKING:
    from app.core.world_repository import WorldRepository

MAX_POWER_BRIEF_PAIRS = 6
_HIGH_ITEM_KINDS = frozenset({"flame", "artifact", "treasure"})


@dataclass
class RulesValidationResult:
    """RulesService 对单轮 RefereeStateDiff 的校验与提案路由结果。"""

    sanitized_diff: RefereeStateDiff
    errors: list[str] = field(default_factory=list)
    proposals: list[RuleProposal] = field(default_factory=list)
    direct_location_moves: list[tuple[str, Location]] = field(
        default_factory=list
    )
    direct_stage_changes: list[tuple[str, int, str]] = field(
        default_factory=list
    )


class RulesService:
    """统一提供纯确定性的战力比较、state_diff 硬校验与命运骰掷骰。"""

    def __init__(
        self,
        *,
        state: StateManager,
        repo: WorldRepository | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._state = state
        self._repo = repo
        self._settings = settings or get_settings()

    # -------------------------------------------------------------- 数据快读
    def _power_system(self) -> PowerSystem | None:
        if self._repo is not None:
            return self._repo.get_power_system()
        return self._state.load_power_system()

    def _items_map(self) -> dict[str, Item]:
        items = (
            self._repo.list_items()
            if self._repo is not None
            else self._state.list_items()
        )
        return {item.id: item for item in items}

    def _locations_map(self) -> dict[str, Location]:
        locs = (
            self._repo.list_locations()
            if self._repo is not None
            else self._state.list_locations()
        )
        return {loc.id: loc for loc in locs}

    def _held_items_for(
        self,
        character_id: str,
        items_map: Mapping[str, Item],
    ) -> list[Item]:
        if self._repo is not None:
            return self._repo.items_held_by(character_id)
        return [
            item
            for item in items_map.values()
            if item.holder_character_id == character_id
        ]

    @staticmethod
    def _realm_rank(
        character: Character,
        power_system: PowerSystem | None,
    ) -> tuple[int, int, str]:
        if power_system is None:
            return (0, 0, character.progression.tier)
        realm = None
        if character.progression.realm_id is not None:
            realm = power_system.realm_by_id(character.progression.realm_id)
        if realm is None:
            for item in power_system.realms:
                if character.progression.tier.startswith(item.name):
                    realm = item
                    break
        if realm is None:
            return (0, 0, character.progression.tier)
        stage_idx = character.progression.stage_index or 0
        label = power_system.format_realm_label(
            realm.id, character.progression.stage_index
        )
        return (realm.order, stage_idx, label)

    # -------------------------------------------------------------- 1. 战力对比参考
    def power_brief(
        self,
        scene: Scene,
        characters: Mapping[str, Character],
    ) -> str:
        """为裁判生成至多 6 对在场角色的确定性战力参考；绝不注入角色上下文。"""
        power_system = self._power_system()
        items_map = self._items_map()
        active_alive = [
            characters[cid]
            for cid in scene.active_participants()
            if cid in characters and characters[cid].status.alive
        ]
        if len(active_alive) < 2:
            return ""
        has_any_items = any(
            self._held_items_for(char.id, items_map) for char in active_alive
        )
        if power_system is None and not has_any_items:
            return ""

        scored_pairs: list[tuple[int, str]] = []
        for idx, left in enumerate(active_alive):
            for right in active_alive[idx + 1 :]:
                left_order, left_stage, left_label = self._realm_rank(
                    left, power_system
                )
                right_order, right_stage, right_label = self._realm_rank(
                    right, power_system
                )
                left_items = self._held_items_for(left.id, items_map)
                right_items = self._held_items_for(right.id, items_map)
                # 若左侧境界较低，把弱方放前面，便于描述“低 N 阶 + 持有异宝可否一搏”
                if (left_order, left_stage) > (right_order, right_stage):
                    first, second = right, left
                    f_ord, f_stg, f_lbl, f_items = (
                        right_order,
                        right_stage,
                        right_label,
                        right_items,
                    )
                    s_ord, s_stg, s_lbl, s_items = (
                        left_order,
                        left_stage,
                        left_label,
                        left_items,
                    )
                else:
                    first, second = left, right
                    f_ord, f_stg, f_lbl, f_items = (
                        left_order,
                        left_stage,
                        left_label,
                        left_items,
                    )
                    s_ord, s_stg, s_lbl, s_items = (
                        right_order,
                        right_stage,
                        right_label,
                        right_items,
                    )

                realm_gap = abs(s_ord - f_ord)
                stage_gap = abs(s_stg - f_stg)
                item_notes: list[str] = []
                weight = realm_gap * 3 + stage_gap
                for owner, owner_items in (
                    (first, f_items),
                    (second, s_items),
                ):
                    notable = [
                        it
                        for it in owner_items
                        if it.kind in _HIGH_ITEM_KINDS or it.effects
                    ]
                    if notable:
                        weight += len(notable) * 2
                        desc = "、".join(
                            f"「{it.name}」({it.kind})" for it in notable[:2]
                        )
                        item_notes.append(
                            f"{owner.immutable_core.name}持有{desc}"
                        )

                if realm_gap > 0:
                    gap_desc = f"低 {realm_gap} 阶"
                elif stage_gap > 0:
                    gap_desc = f"同阶低 {stage_gap} 级"
                else:
                    gap_desc = "境界相近"

                rule_hint = ""
                if realm_gap > 0 and f_items and power_system is not None:
                    rule_hint = (
                        f"；参照越阶规则（{power_system.cross_realm_rule}）"
                        "可勉强周旋但代价高"
                    )
                elif realm_gap > 0 and power_system is not None:
                    rule_hint = f"；正面硬撼极难胜（{power_system.cross_realm_rule}）"

                items_clause = (
                    "；" + "，".join(item_notes) if item_notes else ""
                )
                line = (
                    f"- {first.immutable_core.name}（{f_lbl}）对 "
                    f"{second.immutable_core.name}（{s_lbl}）："
                    f"{gap_desc}{items_clause}{rule_hint}。"
                )
                scored_pairs.append((weight, line))

        scored_pairs.sort(key=lambda item: item[0], reverse=True)
        top_lines = [line for _, line in scored_pairs[:MAX_POWER_BRIEF_PAIRS]]
        if not top_lines:
            return ""
        return (
            "【战力参考（由规则计算，非剧情事实）】\n"
            + "\n".join(top_lines)
        )

    # -------------------------------------------------------------- 2. 可选命运骰
    def roll_fate_dice(
        self,
        actor: Character,
        scene: Scene,
        characters: Mapping[str, Character],
        *,
        seed: int | None = None,
    ) -> FateDiceRoll:
        resolved_seed = (
            seed
            if seed is not None
            else random.SystemRandom().randint(1, 2**31 - 1)
        )
        raw_roll = random.Random(resolved_seed).randint(1, 100)

        power_system = self._power_system()
        items_map = self._items_map()
        actor_order, actor_stage, _ = self._realm_rank(actor, power_system)
        opponents = [
            characters[cid]
            for cid in scene.active_participants()
            if cid != actor.id
            and cid in characters
            and characters[cid].status.alive
        ]
        modifier = 0
        if opponents:
            strongest_opp = max(
                opponents,
                key=lambda ch: self._realm_rank(ch, power_system)[:2],
            )
            opp_order, opp_stage, _ = self._realm_rank(
                strongest_opp, power_system
            )
            order_diff = actor_order - opp_order
            stage_diff = actor_stage - opp_stage if order_diff == 0 else 0
            modifier += max(-24, min(24, order_diff * 8 + stage_diff * 2))

            actor_has_high = any(
                it.kind in _HIGH_ITEM_KINDS
                for it in self._held_items_for(actor.id, items_map)
            )
            opp_has_high = any(
                it.kind in _HIGH_ITEM_KINDS
                for it in self._held_items_for(strongest_opp.id, items_map)
            )
            if actor_has_high:
                modifier += 5
            if opp_has_high:
                modifier -= 5
        modifier = max(-25, min(25, modifier))
        effective = max(1, min(100, raw_roll + modifier))
        tier = self._dice_tier(effective)
        sign = f"+{modifier}" if modifier >= 0 else str(modifier)
        summary = (
            f"命运骰判定：【{tier}】（原始掷值 {raw_roll}，境界与异宝修正 {sign}，"
            f"最终值 {effective}；种子 {resolved_seed}）。"
            f"请将成功档位【{tier}】作为客观结果的硬约束，"
            "大成功/成功不免代价，失败/大失败须留下实质反噬。"
        )
        return FateDiceRoll(
            seed=resolved_seed,
            raw_roll=raw_roll,
            modifier=modifier,
            effective_roll=effective,
            tier=tier,
            summary=summary,
        )

    @staticmethod
    def roll_divine_fate_dice(*, seed: int | None = None) -> FateDiceRoll:
        resolved_seed = (
            seed
            if seed is not None
            else random.SystemRandom().randint(1, 2**31 - 1)
        )
        raw_roll = random.Random(resolved_seed).randint(1, 100)
        tier = RulesService._dice_tier(raw_roll)
        summary = (
            f"天道命运骰：【{tier}】（掷值 {raw_roll}；种子 {resolved_seed}）。"
        )
        return FateDiceRoll(
            seed=resolved_seed,
            raw_roll=raw_roll,
            modifier=0,
            effective_roll=raw_roll,
            tier=tier,
            summary=summary,
        )

    @staticmethod
    def _dice_tier(score: int) -> FateDiceTier:
        if score >= 90:
            return "大成功"
        if score >= 60:
            return "成功"
        if score >= 35:
            return "勉强"
        if score >= 12:
            return "失败"
        return "大失败"

    # -------------------------------------------------------- 3. state_diff 硬校验
    def validate_state_diff(
        self,
        diff: RefereeStateDiff,
        scene: Scene,
        characters: Mapping[str, Character],
        *,
        turn: int,
    ) -> RulesValidationResult:
        """执行硬规则校验并将高影响结果（死亡/易主/跨阶）转入提案队列。"""
        items_map = self._items_map()
        locations_map = self._locations_map()
        power_system = self._power_system()
        active_set = set(scene.active_participants())

        errors: list[str] = []
        proposals: list[RuleProposal] = []
        direct_location_moves: list[tuple[str, Location]] = []
        direct_stage_changes: list[tuple[str, int, str]] = []

        # 深拷贝一份 character_updates，安全清洗后再重组 sanitized_diff
        cleaned_char_updates: dict[str, CharacterStateUpdate] = {}
        proposed_death_ids: set[str] = set()

        items_by_name: dict[str, Item] = {
            item.name: item for item in items_map.values()
        }

        for cid, change in diff.character_updates.items():
            char = characters.get(cid)
            if char is None or cid not in active_set:
                # 保留给 apply_referee_state_diff（或后续拦截），仅在确认死者再行动时拦
                cleaned_char_updates[cid] = change.model_copy(deep=True)
                continue

            if not char.status.alive and change.alive is not True:
                errors.append(
                    f"已死亡角色 {char.immutable_core.name}（{cid}）"
                    "不能发生伤势、状态或物品变化"
                )
                continue

            next_change = change.model_copy(deep=True)
            # 存活角色在 character_updates 中标记 alive=False：不直接落盘杀死，
            # 转为死亡提案
            if char.status.alive and next_change.alive is False:
                next_change = next_change.model_copy(update={"alive": None})
                proposed_death_ids.add(cid)
                proposals.append(
                    RuleProposal(
                        id=f"prop_{uuid.uuid4().hex[:8]}",
                        kind="death",
                        character_id=cid,
                        summary=f"{char.immutable_core.name}在本轮裁决中濒死/陨落",
                        reason=next_change.hp or "致命伤势",
                        turn=turn,
                    )
                )

            # 检查 unique 实体物品重复授予冲突
            safe_adds: list[str] = []
            for item_name in next_change.inventory_add:
                entity_item = items_by_name.get(item_name)
                if (
                    entity_item is not None
                    and entity_item.unique
                    and entity_item.holder_character_id not in (None, cid)
                ):
                    errors.append(
                        f"unique 物品「{entity_item.name}」当前正由 "
                        f"{entity_item.holder_character_id} 持有，"
                        f"同一时刻不能再授予 {cid}"
                    )
                    continue
                safe_adds.append(item_name)
            next_change = next_change.model_copy(
                update={"inventory_add": safe_adds}
            )
            cleaned_char_updates[cid] = next_change

        # 显式 deaths 校验 -> 全部路由到提案队列
        for death in diff.deaths:
            cid = death.character_id
            char = characters.get(cid)
            if char is None or cid not in active_set:
                errors.append(f"deaths 包含非本场在场角色：{cid}")
                continue
            if not char.status.alive:
                errors.append(
                    f"角色 {char.immutable_core.name}（{cid}）已死亡，"
                    "不能再次触发死亡"
                )
                continue
            if cid not in proposed_death_ids:
                proposed_death_ids.add(cid)
                proposals.append(
                    RuleProposal(
                        id=f"prop_{uuid.uuid4().hex[:8]}",
                        kind="death",
                        character_id=cid,
                        summary=f"{char.immutable_core.name}在本轮裁决中死亡",
                        reason=death.reason or "战斗或机关致死",
                        turn=turn,
                    )
                )

        # item_transfers 硬校验 + 易主全部转入提案队列
        seen_unique_transfers: dict[str, str | None] = {}
        for transfer in diff.item_transfers:
            item = items_map.get(transfer.item_id)
            if item is None:
                errors.append(f"物品不存在：{transfer.item_id}")
                continue
            if transfer.from_character_id is not None:
                from_char = characters.get(transfer.from_character_id)
                if (
                    from_char is not None
                    and not from_char.status.alive
                ):
                    errors.append(
                        f"死者 {from_char.immutable_core.name} 无法主动交出"
                        f"或使用物品「{item.name}」"
                    )
                    continue
            if item.holder_character_id != transfer.from_character_id:
                actual = item.holder_character_id or "无主状态"
                actor_ref = transfer.from_character_id or "无"
                errors.append(
                    f"物品「{item.name}」（{item.id}）当前持有者为 {actual}，"
                    f"角色 {actor_ref} 未持有该物品，禁止动用或转移"
                )
                continue
            if (
                transfer.to_character_id is not None
                and transfer.to_location_id is not None
            ):
                errors.append(
                    f"物品「{item.name}」不能同时转移给角色与地点"
                )
                continue
            if (
                transfer.to_character_id is None
                and transfer.to_location_id is None
            ):
                errors.append(
                    f"物品「{item.name}」易主必须指定新持有者或遗落地点"
                )
                continue
            if transfer.to_character_id is not None:
                to_char = characters.get(transfer.to_character_id)
                if to_char is None or transfer.to_character_id not in active_set:
                    errors.append(
                        f"物品「{item.name}」的新持有者不在本场：{transfer.to_character_id}"
                    )
                    continue
                if not to_char.status.alive:
                    errors.append(
                        f"无法将物品「{item.name}」转移给已死亡角色 "
                        f"{to_char.immutable_core.name}"
                    )
                    continue
            if (
                transfer.to_location_id is not None
                and transfer.to_location_id not in locations_map
            ):
                errors.append(
                    f"物品「{item.name}」转移目标地点不存在：{transfer.to_location_id}"
                )
                continue
            if item.unique:
                target_key = transfer.to_character_id or transfer.to_location_id
                if (
                    item.id in seen_unique_transfers
                    and seen_unique_transfers[item.id] != target_key
                ):
                    errors.append(
                        f"unique 物品「{item.name}」同一时刻只能有一个持有者或归属地"
                    )
                    continue
                seen_unique_transfers[item.id] = target_key

            target_label = (
                characters[transfer.to_character_id].immutable_core.name
                if transfer.to_character_id is not None
                else locations_map[transfer.to_location_id].name  # type: ignore[index]
            )
            proposals.append(
                RuleProposal(
                    id=f"prop_{uuid.uuid4().hex[:8]}",
                    kind="item_transfer",
                    item_id=item.id,
                    from_character_id=transfer.from_character_id,
                    to_character_id=transfer.to_character_id,
                    to_location_id=transfer.to_location_id,
                    summary=f"关键物品「{item.name}」拟易主/归属至 {target_label}",
                    reason=transfer.reason,
                    turn=turn,
                )
            )

        # location_moves 硬校验（目标地点必须存在，死者不可移动）
        cleaned_moves: list[LocationMoveDiff] = []
        for move in diff.location_moves:
            char = characters.get(move.character_id)
            if char is None or move.character_id not in active_set:
                errors.append(f"location_moves 包含非本场角色：{move.character_id}")
                continue
            if not char.status.alive:
                errors.append(
                    f"死者 {char.immutable_core.name}（{move.character_id}）"
                    "不能移动地点"
                )
                continue
            loc = locations_map.get(move.to_location_id)
            if loc is None:
                errors.append(f"目标地点不存在：{move.to_location_id}")
                continue
            cleaned_moves.append(move)
            direct_location_moves.append((move.character_id, loc))

        # realm_changes 硬校验（单场最多 MAX_STAGE_GAIN_PER_SCENE；
        # 跨阶仅允许 +1 阶并走提案）
        max_stage_gain = self._settings.max_stage_gain_per_scene
        cleaned_realm_changes: list[RealmChangeDiff] = []
        for rc in diff.realm_changes:
            cid = rc.character_id
            char = characters.get(cid)
            if char is None or cid not in active_set:
                errors.append(f"realm_changes 包含非本场角色：{cid}")
                continue
            if not char.status.alive:
                errors.append(
                    f"死者 {char.immutable_core.name}（{cid}）无法境界突破"
                )
                continue
            if power_system is None:
                errors.append("尚未配置境界体系，无法执行 realm_changes")
                continue

            cur_realm_id = char.progression.realm_id
            cur_realm = (
                power_system.realm_by_id(cur_realm_id)
                if cur_realm_id is not None
                else None
            )
            if (
                rc.new_realm_id is not None
                and rc.new_realm_id != cur_realm_id
            ):
                target_realm = power_system.realm_by_id(rc.new_realm_id)
                if target_realm is None:
                    errors.append(f"目标境界不存在：{rc.new_realm_id}")
                    continue
                if cur_realm is None or target_realm.order != cur_realm.order + 1:
                    errors.append(
                        f"角色 {char.immutable_core.name} 跨境界跳变非法"
                        "（单场仅允许顺阶破境，禁止连跳多阶或逆阶）"
                    )
                    continue
                target_stage = 0 if target_realm.stages else None
                realm_label = power_system.format_realm_label(
                    target_realm.id, target_stage
                )
                proposals.append(
                    RuleProposal(
                        id=f"prop_{uuid.uuid4().hex[:8]}",
                        kind="breakthrough",
                        character_id=cid,
                        target_realm_id=target_realm.id,
                        target_stage_index=target_stage,
                        summary=(
                            f"{char.immutable_core.name}拟跨阶破境至"
                            f"「{realm_label}」"
                        ),
                        reason=rc.reason or "本场契机破境",
                        turn=turn,
                    )
                )
                continue

            # 同境界星级变化
            if rc.stage_delta == 0:
                continue
            if cur_realm is None:
                errors.append(
                    f"角色 {char.immutable_core.name} 尚未绑定 realm_id，无法调整星级"
                )
                continue
            prior_gain = sum(
                max(0, prev_rc.stage_delta)
                for prev_evt in scene.events
                for prev_rc in prev_evt.state_diff.realm_changes
                if prev_rc.character_id == cid and prev_rc.new_realm_id is None
            )
            if rc.stage_delta > 0 and (prior_gain + rc.stage_delta) > max_stage_gain:
                total_gain = prior_gain + rc.stage_delta
                errors.append(
                    f"角色 {char.immutable_core.name} 单场境界提升超出上限"
                    f"（单场最多 +{max_stage_gain} 星，累计将达到 +{total_gain}）"
                )
                continue
            cur_idx = char.progression.stage_index or 0
            next_idx = cur_idx + rc.stage_delta
            if cur_realm.stages and not (0 <= next_idx < len(cur_realm.stages)):
                errors.append(
                    f"角色 {char.immutable_core.name} 调整后星级 {next_idx} "
                    f"超出境界「{cur_realm.name}」范围（需改走跨阶破境）"
                )
                continue
            label = power_system.format_realm_label(cur_realm.id, next_idx)
            cleaned_realm_changes.append(rc)
            direct_stage_changes.append((cid, next_idx, label))

        sanitized = RefereeStateDiff(
            scene_local_state=dict(diff.scene_local_state),
            ticking_clocks=dict(diff.ticking_clocks),
            character_updates=cleaned_char_updates,
            new_public_rumors=list(diff.new_public_rumors),
            # 易主与死亡一律进入提案，不写入即时落盘的 sanitized_diff
            item_transfers=[],
            location_moves=cleaned_moves,
            realm_changes=cleaned_realm_changes,
            deaths=[],
        )
        return RulesValidationResult(
            sanitized_diff=sanitized,
            errors=errors,
            proposals=proposals,
            direct_location_moves=direct_location_moves,
            direct_stage_changes=direct_stage_changes,
        )
