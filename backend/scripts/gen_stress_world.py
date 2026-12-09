"""确定性大规模压测存档生成器（V1.7 M17 DoD 验证用，零 LLM 调用）。"""

from __future__ import annotations

import argparse
import json
import random
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.config import APP_VERSION, SCHEMA_VERSION
from app.schemas.character import (
    Bottleneck,
    Character,
    CharacterStatus,
    CharacterTier,
    CognitiveCard,
    EvolvingProfile,
    ImmutableCore,
    Progression,
    Relationship,
)
from app.schemas.entities import (
    Faction,
    FactionMember,
    FactionStrength,
    Item,
    ItemKind,
    Location,
    LocationKind,
    PowerSystem,
    Realm,
    RealmStage,
)
from app.schemas.lore import Lorebook
from app.schemas.manifest import DataManifest
from app.schemas.preset import ScenePresetLibrary
from app.schemas.scene import (
    HiddenOpportunity,
    Scene,
    SceneEvent,
)
from app.schemas.timeline import Timeline
from app.schemas.world import (
    MacroState,
    RumorItem,
    TickingClock,
    World,
    WorldClock,
    WorldMeta,
)

_REALM_NAMES = [
    "淬体",
    "聚气",
    "筑元",
    "灵府",
    "金丹",
    "元婴",
    "化神",
    "炼虚",
    "合道",
    "渡劫",
]
_STAGE_NAMES = [f"{i}星" for i in range(1, 10)]
_ITEM_KINDS: tuple[ItemKind, ...] = (
    "flame",
    "technique",
    "skill",
    "pill",
    "artifact",
    "material",
    "treasure",
    "other",
)


def _dump_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )


def generate_stress_world(
    output_dir: Path,
    *,
    seed: int = 42,
    character_count: int = 300,
    location_count: int = 60,
    faction_count: int = 20,
    item_count: int = 200,
    scene_count: int = 1000,
    event_count: int = 0,
) -> dict[str, int]:
    """确定性生成符合 V1.7 Schema 的大规模合成存档（不进内置模板）。"""
    rng = random.Random(seed)
    output_dir = output_dir.expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    # 1. PowerSystem
    realms = [
        Realm(
            id=f"realm_{idx:02d}",
            name=name,
            order=idx,
            stages=[RealmStage(name=stage) for stage in _STAGE_NAMES],
            breakthrough_rule=f"积累灵枢圆满并承受{name}之劫。",
        )
        for idx, name in enumerate(_REALM_NAMES)
    ]
    power_system = PowerSystem(
        name="九霄玄脉体系",
        realms=realms,
        cross_realm_rule="通常差一阶难以抗衡，持有异火或古宝可短暂越阶，代价极高。",
    )
    _dump_json(
        output_dir / "power_system.json",
        power_system.model_dump(mode="json"),
    )

    # 2. Locations (层次树：1 大陆 -> 5 域 -> 14 城 -> 其余据点)
    locations: list[Location] = []
    for idx in range(location_count):
        loc_id = f"loc_{idx:03d}"
        kind: LocationKind
        parent_id: str | None
        if idx == 0:
            kind = "continent"
            parent_id = None
        elif idx <= 5:
            kind = "region"
            parent_id = "loc_000"
        elif idx <= 19:
            kind = "city"
            parent_id = f"loc_{((idx - 6) % 5) + 1:03d}"
        else:
            kind = "site"
            parent_id = f"loc_{((idx - 20) % 14) + 6:03d}"
        locations.append(
            Location(
                id=loc_id,
                name=f"苍溟第{idx:03d}域",
                kind=kind,
                parent_id=parent_id,
                description=f"第{idx:03d}号地理节点，山川灵脉交错。",
                danger_level=rng.randint(0, 5),
                tags=[kind, f"zone_{idx % 5}"],
            )
        )
    # 补充相邻路程（无自环）
    if location_count > 1:
        for idx in range(location_count):
            nxt = f"loc_{(idx + 1) % location_count:03d}"
            locations[idx] = locations[idx].model_copy(
                update={"adjacent": {nxt: rng.randint(1, 7)}}
            )

    # 3. 预分配角色归属势力，以 Faction.members 为唯一事实来源
    char_factions: dict[str, list[str]] = {
        f"char_{idx:03d}": [] for idx in range(character_count)
    }
    faction_members: dict[str, list[FactionMember]] = {
        f"fac_{idx:02d}": [] for idx in range(faction_count)
    }
    ranks = ("宗主", "大长老", "执事", "内门弟子", "外门弟子")
    for idx in range(character_count):
        if faction_count == 0:
            continue
        fac_id = f"fac_{idx % faction_count:02d}"
        char_id = f"char_{idx:03d}"
        char_factions[char_id].append(fac_id)
        faction_members[fac_id].append(
            FactionMember(
                character_id=char_id,
                rank=ranks[min(idx // faction_count, len(ranks) - 1)],
                public=(idx % 7 != 0),
            )
        )

    factions: list[Faction] = []
    macro_factions: dict[str, str] = {}
    for idx in range(faction_count):
        fac_id = f"fac_{idx:02d}"
        fac_name = f"玄门第{idx:02d}宗"
        desc = f"盘踞一方的第{idx:02d}大宗门。"
        relations = {}
        if faction_count > 1:
            rival_id = f"fac_{(idx + 1) % faction_count:02d}"
            relations[rival_id] = "rival" if idx % 2 == 0 else "friendly"
        hq_id = (
            f"loc_{idx % location_count:03d}" if location_count > 0 else None
        )
        fac = Faction(
            id=fac_id,
            name=fac_name,
            description=desc,
            hq_location_id=hq_id,
            members=faction_members[fac_id],
            strength=FactionStrength(
                top_realm_id=realms[-1 - (idx % 3)].id,
                size_level=rng.randint(1, 5),
                summary=f"综合实力 {rng.randint(1, 5)} 级",
            ),
            relations=relations,
            tags=[f"sect_{idx % 4}"],
        )
        factions.append(fac)
        macro_factions[fac_name] = desc
        _dump_json(
            output_dir / "factions" / f"{fac_id}.json",
            fac.model_dump(mode="json"),
        )

    # 把地点控制势力写盘
    for idx, loc in enumerate(locations):
        controlled = f"fac_{idx % faction_count:02d}" if faction_count > 0 else None
        final_loc = loc.model_copy(update={"controlled_by": controlled})
        locations[idx] = final_loc
        _dump_json(
            output_dir / "locations" / f"{final_loc.id}.json",
            final_loc.model_dump(mode="json"),
        )

    # 4. Items (200 件)
    char_items: dict[str, list[str]] = {
        f"char_{idx:03d}": [] for idx in range(character_count)
    }
    for idx in range(item_count):
        item_id = f"item_{idx:03d}"
        held = idx < int(item_count * 0.7) and character_count > 0
        holder_id = f"char_{idx % character_count:03d}" if held else None
        loc_id = (
            None
            if held
            else (
                f"loc_{idx % location_count:03d}"
                if location_count > 0
                else None
            )
        )
        if holder_id is not None:
            char_items[holder_id].append(item_id)
        item = Item(
            id=item_id,
            name=f"玄器第{idx:03d}号",
            kind=_ITEM_KINDS[idx % len(_ITEM_KINDS)],
            grade="地阶" if idx % 3 == 0 else "玄阶",
            unique=(idx < 25),
            holder_character_id=holder_id,
            location_id=loc_id,
            public_description=f"编号 {idx:03d} 的修炼器物。",
            effects=[f"增幅灵力第{idx % 10}重"],
        )
        _dump_json(
            output_dir / "items" / f"{item_id}.json",
            item.model_dump(mode="json"),
        )

    # 5. Characters (300 人)
    for idx in range(character_count):
        char_id = f"char_{idx:03d}"
        tier_level: CharacterTier
        if idx < 2:
            tier_level = "protagonist"
        elif idx < 40:
            tier_level = "major"
        elif idx < 140:
            tier_level = "minor"
        else:
            tier_level = "extra"

        loc = locations[idx % location_count] if locations else None
        realm = realms[idx % len(realms)]
        stage_idx = idx % len(realm.stages)
        rels: dict[str, Relationship] = {}
        if character_count > 1:
            peer = f"char_{(idx + 1) % character_count:03d}"
            rels[peer] = Relationship(
                trust=rng.randint(-40, 60),
                impression="同辈修士，彼此戒备。",
            )
        char = Character(
            id=char_id,
            tier_level=tier_level,
            location=loc.name if loc else "荒野",
            location_id=loc.id if loc else None,
            faction_ids=char_factions[char_id],
            item_ids=char_items[char_id],
            status=CharacterStatus(hp="健康", alive=True, debuffs=[]),
            inventory=["行囊干粮", "制式护符"],
            immutable_core=ImmutableCore(
                name=f"修士{idx:03d}",
                origin=f"出自苍溟第{idx % 10}州。",
                core_obsession="问道长生，守住底线。",
            ),
            evolving_profile=EvolvingProfile(
                identity="外门弟子" if tier_level == "extra" else "宗门俊彦",
                temperament="沉稳克制，行事果决。",
                abilities=["基础御剑", "吐纳法"],
                traits=["警觉"],
            ),
            progression=Progression(
                tier=power_system.format_realm_label(realm.id, stage_idx),
                realm_id=realm.id,
                stage_index=stage_idx,
                exp_progress=(idx * 17) % 100,
                bottleneck=Bottleneck(
                    locked=False,
                    requirement="经历一次关键实战突破。",
                ),
            ),
            cognitive_card=CognitiveCard(
                subjective_worldview="实力为尊，步步为营。",
                current_goal="稳固修为，探查灵脉动静。",
            ),
            relationships=rels,
            private_memory=[f"第{k}日完成例行吐纳。" for k in range(1, 5)],
        )
        _dump_json(
            output_dir / "characters" / f"{char_id}.json",
            char.model_dump(mode="json"),
        )

    # 6. World, Manifest, Timeline, Lorebook, Presets
    world = World(
        meta=WorldMeta(
            title="九霄苍溟录（压测世界）",
            tone="冷峻修真写实",
            theme="大道争锋，弱肉强食",
        ),
        world_rules="1. 高阶境界压制低阶；2. 禁地灵压不稳定；3. 宗门法度森严。",
        clock=WorldClock(current_day=120, time_desc="苍溟历三年冬"),
        macro_state=MacroState(
            factions=macro_factions,
            public_rumors=[
                RumorItem(
                    id="rumor_stress01",
                    content="苍溟中州近日灵气潮汐异常波动。",
                    created_day=115,
                    expires_day=145,
                )
            ],
        ),
    )
    _dump_json(output_dir / "world.json", world.model_dump(mode="json"))
    _dump_json(
        output_dir / "manifest.json",
        DataManifest(
            schema_version=SCHEMA_VERSION,
            app_version=APP_VERSION,
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
            revision=1,
        ).model_dump(mode="json"),
    )
    _dump_json(output_dir / "timeline.json", Timeline().model_dump(mode="json"))
    _dump_json(output_dir / "lorebook.json", Lorebook().model_dump(mode="json"))
    _dump_json(
        output_dir / "scene_presets.json",
        ScenePresetLibrary().model_dump(mode="json"),
    )

    # 7. Scenes (999 SETTLED + 1 ACTIVE)
    for idx in range(scene_count):
        is_last = idx == scene_count - 1
        sc_id = f"scene_{idx:04d}"
        loc = locations[idx % location_count] if locations else None
        p_ids = (
            [
                f"char_{(idx * 3) % character_count:03d}",
                f"char_{(idx * 3 + 1) % character_count:03d}",
                f"char_{(idx * 3 + 2) % character_count:03d}",
            ]
            if character_count >= 3
            else [f"char_{k:03d}" for k in range(character_count)]
        )
        events: list[SceneEvent] = []
        if not is_last:
            events = [
                SceneEvent(
                    turn=1,
                    type="CHARACTER_TURN",
                    actor_id=p_ids[0],
                    actor_name=f"修士{(idx * 3) % character_count:03d}",
                    private_thought=f"第{idx}场暗思：暂且观望局势。",
                    action_intent="按剑静立，观察四周灵气变化。",
                    speech="诸位且慢动手，此地禁制未明。",
                    referee_result="场中气氛一滞，众人暂且停手试探。",
                    visible_to=list(p_ids),
                )
            ]
        scene = Scene(
            scene_id=sc_id,
            mode="DUNGEON",
            status="ACTIVE" if is_last else "SETTLED",
            location=loc.name if loc else "石室",
            location_id=loc.id if loc else None,
            participants=p_ids,
            initial_conflict="古修洞府开启，各方修士于石台前对峙。",
            hidden_truth=f"第{idx}号密室真实暗藏血祭阵眼，触之即发。",
            secret_keywords=[f"暗阵编号{idx}"],
            local_state={"氛围": "灵压沉重"},
            ticking_clocks=[
                TickingClock(
                    id="clk_collapse",
                    name="灵脉潮汐合拢",
                    remaining_hours=48,
                    hours_per_turn=1,
                )
            ],
            hidden_opportunities=[
                HiddenOpportunity(
                    id="opp_1",
                    name=f"残卷秘录{idx}",
                    trigger_condition="查探角落石碑",
                    reward="领悟古修残法",
                )
            ],
            events=events,
        )
        _dump_json(
            output_dir / "scenes" / f"{sc_id}.json",
            scene.model_dump(mode="json"),
        )

    if event_count > 0:
        _populate_events_facts_and_narrative(
            output_dir,
            rng=rng,
            character_count=character_count,
            location_count=location_count,
            event_count=event_count,
        )

    result = {
        "characters": character_count,
        "locations": location_count,
        "factions": faction_count,
        "items": item_count,
        "scenes": scene_count,
    }
    if event_count > 0:
        result["events"] = event_count
    return result


def _populate_events_facts_and_narrative(
    output_dir: Path,
    *,
    rng: random.Random,
    character_count: int,
    location_count: int,
    event_count: int,
) -> None:
    from app.schemas.character import Character
    from app.schemas.events import (
        MAX_EVENTS_PER_CHUNK,
        EventChunk,
        MemoryRef,
        WorldEvent,
    )
    from app.schemas.knowledge import Fact
    from app.schemas.narrative import Arc, Volume, VolumeLibrary

    char_ids = [f"char_{i:03d}" for i in range(character_count)]
    loc_ids = [f"loc_{i:03d}" for i in range(max(1, location_count))]
    mem_refs_by_char: dict[str, list[MemoryRef]] = {cid: [] for cid in char_ids}

    chunk_events: list[WorldEvent] = []
    chunk_index = 1
    for idx in range(event_count):
        c1 = char_ids[idx % character_count]
        c2 = char_ids[(idx * 7 + 3) % character_count]
        participants = [c1] if c1 == c2 else [c1, c2]
        loc_id = loc_ids[idx % len(loc_ids)]
        evt_id = f"evt_{idx + 1:06d}"
        day = 1 + (idx // 40)
        evt = WorldEvent(
            id=evt_id,
            day=day,
            kind="sim_step" if idx % 3 else "scene_summary",
            summary=(
                f"第{day}天 {c1} 与 {c2} 在 {loc_id} 交汇历练"
                f"（历史事件 #{idx + 1}）。"
            ),
            location_id=loc_id,
            participant_ids=participants,
            entity_tags=[loc_id],
            importance=5 if idx < 100 else (1 + (idx % 4)),
            fact_ids=[],
        )
        chunk_events.append(evt)
        for cid in participants:
            refs = mem_refs_by_char[cid]
            if len(refs) < 24:
                refs.append(
                    MemoryRef(
                        event_id=evt_id,
                        note=f"经历过 {loc_id} 事件 #{idx + 1} 的余波。",
                        importance=evt.importance,
                        pinned=len(refs) < 3,
                    )
                )
        if len(chunk_events) == MAX_EVENTS_PER_CHUNK:
            chunk = EventChunk(chunk_index=chunk_index, events=chunk_events)
            _dump_json(
                output_dir / "events" / f"chunk_{chunk_index:06d}.json",
                chunk.model_dump(mode="json"),
            )
            chunk_events = []
            chunk_index += 1
    if chunk_events:
        chunk = EventChunk(chunk_index=chunk_index, events=chunk_events)
        _dump_json(
            output_dir / "events" / f"chunk_{chunk_index:06d}.json",
            chunk.model_dump(mode="json"),
        )

    for cid, refs in mem_refs_by_char.items():
        if not refs:
            continue
        cpath = output_dir / "characters" / f"{cid}.json"
        if not cpath.exists():
            continue
        char = Character.model_validate_json(cpath.read_bytes())
        char.memories = refs
        _dump_json(cpath, char.model_dump(mode="json"))

    for idx in range(20):
        fid = f"fact_{idx + 1:04d}"
        knower = char_ids[idx % character_count]
        subject = char_ids[(idx + 5) % character_count]
        fact = Fact(
            id=fid,
            secrecy="secret",
            content=f"秘密秘闻_{idx + 1:04d}：涉及 {subject} 的隐秘往事",
            subject_ids=[subject],
            known_by=[knower],
            keywords=[f"绝密暗语_{idx + 1:04d}"],
            critical=idx < 5,
        )
        _dump_json(output_dir / "facts" / f"{fid}.json", fact.model_dump(mode="json"))

    volumes = VolumeLibrary(
        volumes=[
            Volume(
                id="vol_stress_01",
                title="压力测试第一卷",
                arcs=[
                    Arc(id="arc_stress_01", title="第一弧线"),
                    Arc(id="arc_stress_02", title="第二弧线"),
                    Arc(id="arc_stress_03", title="第三弧线"),
                ],
            )
        ]
    )
    _dump_json(
        output_dir / "narrative" / "volumes.json",
        volumes.model_dump(mode="json"),
    )


async def run_scale_benchmark(data_dir: Path) -> dict[str, float]:
    """测量 300 角色 / 1000 场景 / 20k 事件下的冷启动、上下文召回与单轮开销。"""
    import asyncio
    import time

    from app.core.state_manager import StateManager
    from app.schemas.agent_io import (
        CharacterActionOutput,
        PickActorOutput,
        RefereeOutput,
        RefereeStateDiff,
    )
    from app.services.runtime import build_services
    from tests.fakes import FakeGateway

    # 清除派生缓存确保测量真实冷启动
    cache_dir = data_dir / ".cache"
    if cache_dir.exists():
        import shutil

        shutil.rmtree(cache_dir)

    picked_actor = ["char_000"]
    t0 = time.perf_counter()
    state = StateManager(data_dir)
    state.ensure_dirs()
    state.ensure_manifest()
    gateway = FakeGateway(
        {
            PickActorOutput: lambda _m: PickActorOutput(
                actor_id=picked_actor[0],
            ),
            CharacterActionOutput: lambda _m: CharacterActionOutput(
                thought="先稳住阵脚观察局势。",
                action_intent="微微颔首戒备四周",
                speech="诸位且慢，此事仍需从长计议。",
            ),
            RefereeOutput: lambda _m: RefereeOutput(
                referee_result="场中气机微沉，众人暂且按兵不动。",
                state_diff=RefereeStateDiff(),
            ),
        }
    )
    services = build_services(state=state, gateway=gateway)
    cold_start_s = time.perf_counter() - t0

    assert services.repo is not None
    scenes = services.repo.list_scenes()
    active_scene = next(sc for sc in scenes if sc.status == "ACTIVE")
    target_cid = active_scene.participants[0]
    picked_actor[0] = target_cid
    world = services.repo.get_world()
    target_char = services.repo.get_character(target_cid)

    # 测量单个角色召回 + 上下文拼装耗时（每次清空场景级回忆缓存测真成本）
    t_ctx0 = time.perf_counter()
    for _ in range(5):
        services.memory.invalidate_scene_cache(active_scene.scene_id)
        recalled = services.memory.recall(
            target_char,
            active_scene,
            current_day=world.clock.current_day,
        )
        services.context.build_character_messages(
            world,
            target_char,
            active_scene,
            memory_block_override=recalled.text,
        )
    context_build_ms = ((time.perf_counter() - t_ctx0) / 5.0) * 1000.0

    # 测量单轮 next_turn 非 LLM 综合耗时（使用 FakeGateway）
    await asyncio.sleep(0)
    t_turn0 = time.perf_counter()
    async for _ev in services.stage.next_turn(active_scene.scene_id):
        pass
    next_turn_ms = (time.perf_counter() - t_turn0) * 1000.0

    return {
        "cold_start_s": round(cold_start_s, 4),
        "context_build_ms": round(context_build_ms, 2),
        "next_turn_ms": round(next_turn_ms, 2),
    }


def main() -> None:
    import asyncio
    import tempfile

    parser = argparse.ArgumentParser(description="生成 V1.7 / V2.0 规模压测存档")
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="输出目录（搭配 --benchmark 省略时自动用临时目录）",
    )
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--characters", type=int, default=300)
    parser.add_argument("--locations", type=int, default=60)
    parser.add_argument("--factions", type=int, default=20)
    parser.add_argument("--items", type=int, default=200)
    parser.add_argument("--scenes", type=int, default=1000)
    parser.add_argument("--events", type=int, default=20000)
    parser.add_argument("--benchmark", action="store_true")
    args = parser.parse_args()

    if args.output is None and not args.benchmark:
        parser.error("未传 --benchmark 时必须指定 --output")

    if args.output is None:
        with tempfile.TemporaryDirectory(prefix="dao_bench_") as tmp:
            out_dir = Path(tmp) / "data"
            stats = generate_stress_world(
                out_dir,
                seed=args.seed,
                character_count=args.characters,
                location_count=args.locations,
                faction_count=args.factions,
                item_count=args.items,
                scene_count=args.scenes,
                event_count=args.events,
            )
            metrics = asyncio.run(run_scale_benchmark(out_dir))
            print(f"基准统计 stats={stats} metrics={metrics}")
        return

    stats = generate_stress_world(
        args.output,
        seed=args.seed,
        character_count=args.characters,
        location_count=args.locations,
        faction_count=args.factions,
        item_count=args.items,
        scene_count=args.scenes,
        event_count=args.events,
    )
    print(f"已生成压测存档：{args.output} -> {stats}")
    if args.benchmark:
        metrics = asyncio.run(run_scale_benchmark(args.output))
        print(f"基准耗时：{metrics}")


if __name__ == "__main__":
    main()
