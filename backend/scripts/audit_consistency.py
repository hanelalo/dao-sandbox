"""V2.0 M25 存档一致性与信息隔离全盘审计脚本（纯确定性本地校验）。"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.config import Settings  # noqa: E402
from app.core.secret_text import normalize_secret_text  # noqa: E402
from app.core.state_manager import StateError, StateManager, StateWrites  # noqa: E402
from app.schemas.character import Character  # noqa: E402
from app.schemas.entities import Faction, Item, PowerSystem  # noqa: E402
from app.schemas.events import WorldEvent  # noqa: E402
from app.schemas.knowledge import Fact  # noqa: E402
from app.schemas.lore import Lorebook  # noqa: E402
from app.schemas.scene import Scene  # noqa: E402
from app.schemas.world import World  # noqa: E402
from app.services.knowledge_service import split_fact_clauses  # noqa: E402


@dataclass(frozen=True)
class AuditIssue:
    code: str
    message: str
    entity_id: str | None = None


@dataclass
class AuditReport:
    data_dir: str
    hard_errors: list[AuditIssue] = field(default_factory=list)
    warnings: list[AuditIssue] = field(default_factory=list)
    stats: dict[str, int] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return len(self.hard_errors) == 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "data_dir": self.data_dir,
            "ok": self.ok,
            "hard_error_count": len(self.hard_errors),
            "warning_count": len(self.warnings),
            "hard_errors": [asdict(item) for item in self.hard_errors],
            "warnings": [asdict(item) for item in self.warnings],
            "stats": dict(self.stats),
        }


def _check_referential_integrity(
    state: StateManager,
    *,
    chars: list[Character],
    factions: list[Faction],
    items: list[Item],
    facts: list[Fact],
    scenes: list[Scene],
    report: AuditReport,
) -> None:
    try:
        state._validate_referential_integrity_locked(  # noqa: SLF001
            StateWrites(
                volumes=state.load_volumes(),
                characters=chars,
                factions=factions,
                locations=state.list_locations(),
                items=items,
                facts=facts,
                scenes=scenes,
                commitments=state.list_commitments(),
                threads=state.list_threads(),
                event_chunks=state.list_event_chunks(),
            )
        )
    except (StateError, ValueError) as exc:
        report.hard_errors.append(
            AuditIssue(
                code="referential_integrity",
                message=str(exc),
            )
        )


def _check_unique_items(
    chars: list[Character],
    items: list[Item],
    report: AuditReport,
) -> None:
    item_by_id = {item.id: item for item in items}
    seen_unique_names: dict[str, str] = {}
    inventory_owners: dict[str, list[str]] = defaultdict(list)

    for char in chars:
        for iid in char.item_ids:
            inventory_owners[iid].append(char.id)

    for item in items:
        if item.unique:
            norm_name = normalize_secret_text(item.name)
            prev_id = seen_unique_names.get(norm_name)
            if prev_id is not None and prev_id != item.id:
                report.hard_errors.append(
                    AuditIssue(
                        code="unique_item_conflict",
                        message=(
                            f"唯一物品「{item.name}」出现重复定义："
                            f"{prev_id} 与 {item.id}"
                        ),
                        entity_id=item.id,
                    )
                )
            else:
                seen_unique_names[norm_name] = item.id

            owners = inventory_owners.get(item.id, [])
            if len(owners) > 1:
                report.hard_errors.append(
                    AuditIssue(
                        code="unique_item_conflict",
                        message=(
                            f"唯一物品 {item.id}（{item.name}）同时出现在多名"
                            f"角色 item_ids 中：{owners}"
                        ),
                        entity_id=item.id,
                    )
                )
            if (
                item.holder_character_id is not None
                and item.location_id is not None
            ):
                report.hard_errors.append(
                    AuditIssue(
                        code="unique_item_conflict",
                        message=(
                            f"唯一物品 {item.id}（{item.name}）同时声明了持有者"
                            f" {item.holder_character_id} 与落地地点 {item.location_id}"
                        ),
                        entity_id=item.id,
                    )
                )
            if item.holder_character_id is not None and (
                item.holder_character_id not in {c.id for c in chars}
            ):
                report.hard_errors.append(
                    AuditIssue(
                        code="unique_item_conflict",
                        message=(
                            f"唯一物品 {item.id} 指向不存在的持有者："
                            f"{item.holder_character_id}"
                        ),
                        entity_id=item.id,
                    )
                )

    for char in chars:
        for iid in char.item_ids:
            item_obj = item_by_id.get(iid)
            if item_obj is None:
                continue
            if item_obj.holder_character_id != char.id:
                report.hard_errors.append(
                    AuditIssue(
                        code="unique_item_conflict",
                        message=(
                            f"角色 {char.id} 的 item_ids 包含 {iid}，但物品"
                            f" holder_character_id 为 {item_obj.holder_character_id}"
                        ),
                        entity_id=iid,
                    )
                )


def _check_dead_character_actions(
    chars: list[Character],
    scenes: list[Scene],
    world_events: list[WorldEvent],
    report: AuditReport,
) -> None:
    dead_ids = {c.id for c in chars if not c.status.alive}

    for sc in scenes:
        if sc.status == "ACTIVE":
            for pid in sc.participants:
                if pid in dead_ids:
                    report.hard_errors.append(
                        AuditIssue(
                            code="dead_character_action",
                            message=(
                                f"已故角色 {pid} 仍处于 ACTIVE 场景"
                                f" {sc.scene_id} 参与者名单中"
                            ),
                            entity_id=pid,
                        )
                    )

        dead_in_scene: set[str] = set()
        for ev in sc.events:
            if ev.type == "CHARACTER_TURN" and ev.actor_id in dead_in_scene:
                report.hard_errors.append(
                    AuditIssue(
                        code="dead_character_action",
                        message=(
                            f"角色 {ev.actor_id} 在场景 {sc.scene_id} 死亡后"
                            f"仍于 turn={ev.turn} 执行行动"
                        ),
                        entity_id=ev.actor_id,
                    )
                )
            for cid, upd in ev.state_diff.character_updates.items():
                if upd.alive is False:
                    dead_in_scene.add(cid)
            for death in ev.state_diff.deaths:
                dead_in_scene.add(death.character_id)

    death_day_by_char: dict[str, int] = {}
    for we in world_events:
        if we.kind == "death":
            for pid in we.participant_ids:
                prev = death_day_by_char.get(pid)
                if prev is None or we.day < prev:
                    death_day_by_char[pid] = we.day

    for we in world_events:
        if we.kind in {"death", "summary", "legacy_memory"}:
            continue
        for pid in we.participant_ids:
            d_day = death_day_by_char.get(pid)
            if d_day is not None and we.day > d_day:
                report.hard_errors.append(
                    AuditIssue(
                        code="dead_character_action",
                        message=(
                            f"已故角色 {pid} 在第 {d_day} 天死亡后，"
                            f"仍于第 {we.day} 天出现在事件 {we.id} 中"
                        ),
                        entity_id=pid,
                    )
                )


def _check_realm_progression(
    power_system: PowerSystem | None,
    scenes: list[Scene],
    world_events: list[WorldEvent],
    *,
    max_stage_gain: int,
    report: AuditReport,
) -> None:
    realm_stage_counts: list[int] = []
    realm_idx: dict[str, int] = {}
    if power_system is not None:
        for i, realm in enumerate(power_system.realms):
            realm_idx[realm.id] = i
            realm_stage_counts.append(max(1, len(realm.stages)))

    for sc in scenes:
        stage_gains: dict[str, int] = defaultdict(int)
        cross_realm_jumps: dict[str, int] = defaultdict(int)
        for ev in sc.events:
            for rc in ev.state_diff.realm_changes:
                if rc.stage_delta > 0:
                    stage_gains[rc.character_id] += rc.stage_delta
                if rc.new_realm_id is not None:
                    cross_realm_jumps[rc.character_id] += 1
        for cid, gain in stage_gains.items():
            if gain > max_stage_gain:
                report.hard_errors.append(
                    AuditIssue(
                        code="excessive_realm_jump",
                        message=(
                            f"场景 {sc.scene_id} 中角色 {cid} 单场累计境界增幅"
                            f" {gain} 超过上限 {max_stage_gain}"
                        ),
                        entity_id=cid,
                    )
                )
        for cid, jumps in cross_realm_jumps.items():
            if jumps > 1:
                report.hard_errors.append(
                    AuditIssue(
                        code="excessive_realm_jump",
                        message=(
                            f"场景 {sc.scene_id} 中角色 {cid} 单场连续跨大境界"
                            f"突破 {jumps} 次"
                        ),
                        entity_id=cid,
                    )
                )

    bt_by_scene_char: dict[tuple[str, str], int] = defaultdict(int)
    for we in world_events:
        if we.kind == "breakthrough" and we.source_scene_id:
            for pid in we.participant_ids:
                bt_by_scene_char[(we.source_scene_id, pid)] += 1
    for (sid, cid), count in bt_by_scene_char.items():
        if count > max(1, max_stage_gain):
            report.hard_errors.append(
                AuditIssue(
                    code="excessive_realm_jump",
                    message=(
                        f"场景 {sid} 关联的突破事件过多（{cid}: {count} 次）"
                    ),
                    entity_id=cid,
                )
            )


def _check_disguise_true_name_leaks(
    chars: list[Character],
    facts: list[Fact],
    scenes: list[Scene],
    report: AuditReport,
) -> None:
    char_by_id = {c.id: c for c in chars}
    identity_facts_by_target: dict[str, set[str]] = defaultdict(set)
    for fact in facts:
        if fact.identity_target_character_id:
            identity_facts_by_target[fact.identity_target_character_id].update(
                fact.known_by
            )

    targets_with_disguise = [
        c
        for c in chars
        if any(not p.is_true_identity for p in c.personas)
    ]
    for target in targets_with_disguise:
        true_name = normalize_secret_text(target.immutable_core.name)
        if not true_name:
            continue
        true_persona_ids = {
            p.id for p in target.personas if p.is_true_identity
        }
        fact_knowers = identity_facts_by_target.get(target.id, set())

        for viewer in chars:
            if viewer.id == target.id or viewer.id in fact_knowers:
                continue
            acq = viewer.acquaintances.get(target.id)
            if acq is None or acq.knows_true_identity:
                continue

            viewer_surfaces: list[tuple[str, str]] = [
                (
                    "cognitive_card.worldview",
                    viewer.cognitive_card.subjective_worldview,
                ),
                (
                    "cognitive_card.current_goal",
                    viewer.cognitive_card.current_goal,
                ),
                *[
                    (f"private_memory[{idx}]", mem)
                    for idx, mem in enumerate(viewer.private_memory)
                ],
                *[
                    (f"memories[{idx}].note", ref.note)
                    for idx, ref in enumerate(viewer.memories)
                ],
            ]
            rel = viewer.relationships.get(target.id)
            if rel is not None:
                viewer_surfaces.append(("relationship.impression", rel.impression))

            for surface_name, text in viewer_surfaces:
                if true_name in normalize_secret_text(text):
                    report.hard_errors.append(
                        AuditIssue(
                            code="persona_true_name_leak",
                            message=(
                                f"未识破真身的角色 {viewer.id} 的 {surface_name}"
                                f" 泄露了 {target.id} 真名"
                                f"「{target.immutable_core.name}」"
                            ),
                            entity_id=viewer.id,
                        )
                    )

        # 检查使用非真身面具参演的场景事件对未识破者是否泄露真名
        for sc in scenes:
            opt = sc.participant_options.get(target.id)
            if opt is None:
                continue
            is_disguised = opt.hidden_presence or (
                opt.persona_id is not None
                and opt.persona_id not in true_persona_ids
            )
            if not is_disguised:
                continue
            for ev in sc.events:
                if ev.actor_id == target.id:
                    continue
                for recipient_id in sc.participants:
                    if recipient_id == target.id or recipient_id in fact_knowers:
                        continue
                    rec = char_by_id.get(recipient_id)
                    if rec is None:
                        continue
                    acq = rec.acquaintances.get(target.id)
                    if acq is not None and acq.knows_true_identity:
                        continue
                    if ev.visible_to is not None and recipient_id not in ev.visible_to:
                        continue
                    text_blob = normalize_secret_text(
                        f"{ev.speech or ''} {ev.referee_result or ''}"
                    )
                    if true_name in text_blob:
                        report.hard_errors.append(
                            AuditIssue(
                                code="persona_true_name_leak",
                                message=(
                                    f"化名场景 {sc.scene_id} turn={ev.turn} 对未识破"
                                    f"观察者 {recipient_id} 泄露了 {target.id} 真名"
                                ),
                                entity_id=sc.scene_id,
                            )
                        )


def _check_secret_fact_isolation(
    world: World,
    lorebook: Lorebook,
    chars: list[Character],
    factions: list[Faction],
    items: list[Item],
    facts: list[Fact],
    report: AuditReport,
) -> None:
    faction_members_map: dict[str, set[str]] = {
        fac.id: {m.character_id for m in fac.members}
        for fac in factions
    }
    public_surfaces: list[tuple[str, str]] = [
        ("world.world_rules", world.world_rules),
        ("world.character_rules_summary", world.character_rules_summary or ""),
        *[
            (f"public_rumor:{r.id}", r.content)
            for r in world.macro_state.public_rumors
        ],
        *[
            (f"lorebook:{entry.id}", f"{entry.title} {entry.content}")
            for entry in lorebook.entries
            if entry.visibility == "public"
        ],
        *[
            (f"item:{item.id}.public_description", item.public_description)
            for item in items
        ],
    ]
    normalized_public = [
        (label, normalize_secret_text(text)) for label, text in public_surfaces
    ]

    for fact in facts:
        if fact.secrecy == "public":
            continue
        phrases: list[str] = []
        for kw in fact.keywords:
            norm = normalize_secret_text(kw)
            if len(norm) >= 2:
                phrases.append(norm)
        for clause in split_fact_clauses(fact.content):
            norm = normalize_secret_text(clause)
            if len(norm) >= 4:
                phrases.append(norm)
        if not phrases:
            continue

        for label, pub_text in normalized_public:
            for phrase in phrases:
                if phrase in pub_text:
                    report.hard_errors.append(
                        AuditIssue(
                            code="secret_fact_leak",
                            message=(
                                f"保密事实 {fact.id} 关键词/子句「{phrase}」"
                                f"泄露至公开面 {label}"
                            ),
                            entity_id=fact.id,
                        )
                    )
                    break

        knowers = set(fact.known_by)
        for fid in fact.known_by_factions:
            knowers.update(faction_members_map.get(fid, set()))

        for char in chars:
            if char.id in knowers:
                continue
            char_blob = normalize_secret_text(
                " ".join(
                    [
                        char.cognitive_card.subjective_worldview,
                        char.cognitive_card.current_goal,
                        *char.private_memory,
                        *char.revealed_phrases,
                        *(ref.note for ref in char.memories),
                        *(rel.impression for rel in char.relationships.values()),
                    ]
                )
            )
            for phrase in phrases:
                if phrase in char_blob:
                    report.hard_errors.append(
                        AuditIssue(
                            code="secret_fact_leak",
                            message=(
                                f"保密事实 {fact.id}（{phrase}）泄露至未授权角色"
                                f" {char.id}"
                            ),
                            entity_id=char.id,
                        )
                    )
                    break


def audit_archive(
    data_dir: Path,
    *,
    max_stage_gain_per_scene: int | None = None,
) -> AuditReport:
    """对目标存档目录执行 6 项全盘一致性与信息隔离审计。"""
    resolved = data_dir.expanduser().resolve()
    state = StateManager(resolved)
    report = AuditReport(data_dir=str(resolved))

    world = state.load_world()
    power_system = state.load_power_system()
    lorebook = state.load_lorebook()
    chars = state.list_characters()
    factions = state.list_factions()
    locations = state.list_locations()
    items = state.list_items()
    facts = state.list_facts()
    scenes = state.list_scenes()
    world_events = state.list_events()

    report.stats = {
        "locations": len(locations),
        "factions": len(factions),
        "characters": len(chars),
        "items": len(items),
        "facts": len(facts),
        "scenes": len(scenes),
        "events": len(world_events),
    }

    _check_referential_integrity(
        state,
        chars=chars,
        factions=factions,
        items=items,
        facts=facts,
        scenes=scenes,
        report=report,
    )
    _check_unique_items(chars, items, report)
    _check_dead_character_actions(chars, scenes, world_events, report)

    stage_limit = (
        max_stage_gain_per_scene
        if max_stage_gain_per_scene is not None
        else Settings().max_stage_gain_per_scene
    )
    _check_realm_progression(
        power_system,
        scenes,
        world_events,
        max_stage_gain=stage_limit,
        report=report,
    )
    _check_disguise_true_name_leaks(chars, facts, scenes, report)
    _check_secret_fact_isolation(
        world,
        lorebook,
        chars,
        factions,
        items,
        facts,
        report,
    )
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="天道沙盒 V2.0 存档一致性审计工具")
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=BACKEND_ROOT / "fixtures" / "grand_martial",
        help="待审计的存档目录路径（默认 fixtures/grand_martial）",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="以 JSON 格式输出完整审计报告",
    )
    args = parser.parse_args()

    report = audit_archive(args.data_dir)
    if args.json:
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    else:
        print(
            f"[AUDIT] {report.data_dir} | ok={report.ok} | "
            f"hard_errors={len(report.hard_errors)} | "
            f"stats={report.stats}"
        )
        for err in report.hard_errors:
            print(f"  - [{err.code}] ({err.entity_id or '-'}) {err.message}")
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
