"""V1.7 Milestone 17（世界底座实体化、仓储索引、迁移与规模压测）专项测试。"""

from __future__ import annotations

import shutil
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from app.config import FIXTURES_DIR, SCHEMA_VERSION
from app.core.state_manager import StateError, StateManager, StateWrites
from app.core.world_repository import WorldRepository
from app.main import create_app
from app.schemas.agent_io import (
    CharacterActionOutput,
    PickActorOutput,
    RefereeOutput,
    RefereeStateDiff,
)
from app.schemas.character import Character
from app.schemas.entities import Faction, Item, Location, PowerSystem, Realm
from app.schemas.manifest import DataManifest
from app.schemas.scene import Scene
from app.services.guards import validate_character_visible_fields
from app.services.runtime import build_services
from scripts.gen_stress_world import generate_stress_world
from tests.fakes import FakeGateway


def _client_for(state: StateManager) -> httpx.AsyncClient:
    app = create_app()
    app.state.services = build_services(state=state, gateway=FakeGateway({}))
    transport = httpx.ASGITransport(app=app)
    return httpx.AsyncClient(transport=transport, base_url="http://test")


def test_entity_schemas_enforce_strict_invariants() -> None:
    # 1. PowerSystem: duplicate ID / non-increasing order rejected
    with pytest.raises(ValidationError):
        PowerSystem(
            name="灵气",
            cross_realm_rule="高阶压制",
            realms=[
                Realm(id="realm_a", name="一境", order=1),
                Realm(id="realm_a", name="二境", order=2),
            ],
        )
    with pytest.raises(ValidationError):
        PowerSystem(
            name="灵气",
            cross_realm_rule="高阶压制",
            realms=[
                Realm(id="realm_a", name="一境", order=2),
                Realm(id="realm_b", name="二境", order=2),
            ],
        )

    # 2. Location: self-parent / self-adjacent / <=0 travel days rejected
    with pytest.raises(ValidationError):
        Location(
            id="loc_a",
            name="青城",
            parent_id="loc_a",
            description="城市",
        )
    with pytest.raises(ValidationError):
        Location(
            id="loc_a",
            name="青城",
            description="城市",
            adjacent={"loc_a": 1},
        )
    with pytest.raises(ValidationError):
        Location(
            id="loc_a",
            name="青城",
            description="城市",
            adjacent={"loc_b": 0},
        )

    # 3. Item: holder_character_id & location_id mutually exclusive
    with pytest.raises(ValidationError):
        Item(
            id="item_a",
            name="青莲火",
            holder_character_id="char_lin",
            location_id="loc_a",
            public_description="异火",
        )

    # 4. Faction: duplicate member / self-relation rejected
    with pytest.raises(ValidationError):
        Faction(
            id="fac_a",
            name="云宗",
            description="宗门",
            members=[
                {"character_id": "char_lin", "rank": "弟子"},  # type: ignore[list-item]
                {"character_id": "char_lin", "rank": "长老"},  # type: ignore[list-item]
            ],
        )
    with pytest.raises(ValidationError):
        Faction(
            id="fac_a",
            name="云宗",
            description="宗门",
            relations={"fac_a": "allied"},
        )


def test_state_commit_referential_integrity_and_rollback(
    temp_state: StateManager,
    characters: dict[str, Character],
) -> None:
    repo = WorldRepository(temp_state)
    temp_state.attach_repository(repo)

    loc_a = Location(id="loc_a", name="中州", kind="region", description="中州")
    loc_b = Location(
        id="loc_b",
        name="青石城",
        kind="city",
        parent_id="loc_a",
        description="青石城",
    )
    temp_state.commit(StateWrites(locations=[loc_a, loc_b]))
    assert repo.get_location("loc_b").parent_id == "loc_a"

    # 构造环路 A -> B -> A 必须拒绝且磁盘与仓储都不被污染
    cyclic_a = loc_a.model_copy(update={"parent_id": "loc_b"})
    with pytest.raises(StateError, match="环路"):
        temp_state.commit(StateWrites(locations=[cyclic_a]))
    assert temp_state.load_location("loc_a").parent_id is None
    assert repo.get_location("loc_a").parent_id is None

    # 引用不存在的 location_id 必须拒绝
    bad_char = characters["char_lin"].model_copy(
        update={"location_id": "loc_missing"}
    )
    with pytest.raises(StateError, match="location_id"):
        temp_state.commit(StateWrites(characters=[bad_char]))
    assert repo.get_character("char_lin").location_id is None

    # 删除仍被子地点引用的父地点必须拒绝
    with pytest.raises(StateError, match="父地点"):
        temp_state.commit(StateWrites(delete_location_ids=["loc_a"]))
    assert temp_state.load_location("loc_a").id == "loc_a"
    assert repo.get_location("loc_a").id == "loc_a"


def test_world_repository_indexes_immutability_and_cache_rebuild(
    temp_state: StateManager,
    characters: dict[str, Character],
) -> None:
    repo = WorldRepository(temp_state)
    temp_state.attach_repository(repo)

    loc_root = Location(
        id="loc_root",
        name="加玛帝国",
        kind="nation",
        description="帝国",
        tags=["empire"],
    )
    loc_city = Location(
        id="loc_city",
        name="乌坦城",
        kind="city",
        parent_id="loc_root",
        description="边陲小城",
        tags=["starter"],
    )
    fac = Faction(
        id="fac_yun",
        name="云岚宗",
        description="帝国大宗",
        hq_location_id="loc_root",
        members=[{"character_id": "char_lin", "rank": "外门弟子"}],  # type: ignore[list-item]
        tags=["sect"],
    )
    item = Item(
        id="item_ring",
        name="古朴黑戒",
        kind="artifact",
        unique=True,
        holder_character_id="char_lin",
        public_description="漆黑古戒",
    )
    lin_updated = characters["char_lin"].model_copy(
        update={
            "tier_level": "protagonist",
            "location_id": "loc_city",
            "location": "乌坦城",
            "faction_ids": ["fac_yun"],
            "item_ids": ["item_ring"],
        }
    )
    temp_state.commit(
        StateWrites(
            locations=[loc_root, loc_city],
            factions=[fac],
            items=[item],
            characters=[lin_updated],
        )
    )

    assert [c.id for c in repo.characters_at_location("loc_city")] == ["char_lin"]
    assert [c.id for c in repo.characters_in_faction("fac_yun")] == ["char_lin"]
    assert [c.id for c in repo.characters_with_tier("protagonist")] == ["char_lin"]
    assert [i.id for i in repo.items_held_by("char_lin")] == ["item_ring"]
    assert [loc.id for loc in repo.ancestor_locations("loc_city")] == ["loc_root"]
    assert "fac_yun" in repo.entities_with_tag("sect")
    assert "loc_city" in repo.find_entities_by_name("乌坦城")

    # 读接口返回深拷贝，就地修改不影响仓储内部
    fetched = repo.get_character("char_lin")
    fetched.location = "被外部篡改"
    assert repo.get_character("char_lin").location == "乌坦城"

    # 破坏 .cache/index.json 后冷启动必须静默重建
    assert repo.cache_path.is_file()
    repo.cache_path.write_text("{corrupt json", encoding="utf-8")
    reloaded = WorldRepository(temp_state)
    assert [c.id for c in reloaded.characters_at_location("loc_city")] == [
        "char_lin"
    ]
    assert [loc.id for loc in reloaded.ancestor_locations("loc_city")] == [
        "loc_root"
    ]


@pytest.mark.parametrize(
    "template_id",
    ["initial", "court_intrigue", "fog_manor"],
)
def test_v16_to_v17_migration_for_all_builtin_fixtures(
    tmp_path: Path,
    template_id: str,
) -> None:
    target = tmp_path / template_id
    shutil.copytree(FIXTURES_DIR / template_id, target)
    # 模拟 V1.6 存档清单
    old_manifest = DataManifest(schema_version="1.6.0", app_version="1.6.0")
    StateManager._atomic_write_json(
        target / "manifest.json",
        old_manifest.model_dump(mode="json"),
    )

    state = StateManager(target)
    state.ensure_dirs()
    migrated = state.ensure_manifest()
    assert migrated.schema_version == SCHEMA_VERSION
    assert migrated.migration_notes
    assert (
        state.backups_dir / f"migrate_1.6.0_to_{SCHEMA_VERSION}" / "manifest.json"
    ).is_file()
    assert any(
        (backup_dir / "world.json").is_file()
        for backup_dir in state.backups_dir.iterdir()
        if backup_dir.is_dir() and backup_dir.name.startswith("migrate_1_6_0_to_")
    )

    repo = WorldRepository(state)
    state.attach_repository(repo)
    ps = repo.get_power_system()
    assert ps is not None
    assert len(ps.realms) >= 1
    assert len(repo.list_locations()) >= 1
    assert len(repo.list_factions()) == len(repo.get_world().macro_state.factions)

    world = repo.get_world()
    services = build_services(state=state)
    for char in repo.list_characters():
        assert char.location_id is not None
        assert repo.get_location(char.location_id).name == char.location
        assert char.progression.realm_id is not None
        assert ps.realm_by_id(char.progression.realm_id) is not None
        # 迁移后原有隔离安检依然通过
        validate_character_visible_fields(
            services.context,
            state,
            world,
            char,
            repo=repo,
        )


@pytest.mark.asyncio
async def test_entity_crud_apis_pagination_and_secret_guards(
    temp_state: StateManager,
) -> None:
    # 放入一个含秘密的场景用于校验实体公开字段安检
    secret_scene = Scene(
        scene_id="scene_secret",
        mode="DUNGEON",
        location="荒谷",
        participants=["char_lin", "char_zhao"],
        initial_conflict="谷底对峙",
        hidden_truth="地底埋着上古魔胎",
        secret_keywords=["魔胎"],
    )
    temp_state.save_scene(secret_scene)

    async with _client_for(temp_state) as client:
        # PowerSystem CRUD
        r_ps = await client.put(
            "/api/power_system",
            json={
                "name": "玄修九境",
                "cross_realm_rule": "越阶极大代价",
                "realms": [
                    {
                        "id": "realm_lianqi",
                        "name": "炼气",
                        "order": 0,
                        "stages": [{"name": "前期"}, {"name": "后期"}],
                    },
                    {"id": "realm_zhuji", "name": "筑基", "order": 1},
                ],
            },
        )
        assert r_ps.status_code == 200, r_ps.text

        # Location CRUD + 秘密安检 + 迁移删除
        r_loc_bad = await client.post(
            "/api/locations",
            json={
                "id": "loc_bad",
                "name": "魔胎禁地",
                "kind": "site",
                "description": "危险地",
            },
        )
        assert r_loc_bad.status_code == 422

        r_loc1 = await client.post(
            "/api/locations",
            json={
                "id": "loc_qingyun",
                "name": "青云山",
                "kind": "region",
                "description": "云雾缭绕的剑修山门",
            },
        )
        assert r_loc1.status_code == 201
        r_loc2 = await client.post(
            "/api/locations",
            json={
                "id": "loc_hall",
                "name": "剑意大殿",
                "kind": "building",
                "parent_id": "loc_qingyun",
                "description": "宗门议事大殿",
            },
        )
        assert r_loc2.status_code == 201

        # 绑定角色到 loc_hall 与 realm_lianqi
        r_char_patch = await client.patch(
            "/api/characters/char_lin",
            json={
                "tier_level": "protagonist",
                "location_id": "loc_hall",
                "progression": {
                    "tier": "炼气",
                    "realm_id": "realm_lianqi",
                    "stage_index": 1,
                    "exp_progress": 90,
                    "bottleneck": {"locked": True, "requirement": "破境"},
                },
            },
        )
        assert r_char_patch.status_code == 200
        assert r_char_patch.json()["location"] == "剑意大殿"
        assert r_char_patch.json()["progression"]["tier"] == "炼气·后期"

        # 未提供 migrate_to 删除被引用地点返回 409
        assert (await client.delete("/api/locations/loc_hall")).status_code == 409
        # 带 migrate_to 删除并迁移角色
        r_del_loc = await client.delete(
            "/api/locations/loc_hall?migrate_to=loc_qingyun"
        )
        assert r_del_loc.status_code == 200
        assert (
            await client.get("/api/characters?tier=protagonist")
        ).json()["items"][0]["location_id"] == "loc_qingyun"

        # Faction CRUD & 成员单一事实来源同步
        r_fac = await client.post(
            "/api/factions",
            json={
                "id": "fac_sword",
                "name": "青云剑阁",
                "description": "天下正道剑宗",
                "hq_location_id": "loc_qingyun",
                "members": [{"character_id": "char_lin", "rank": "真传"}],
            },
        )
        assert r_fac.status_code == 201

        # Item CRUD & 易主二次确认
        r_item = await client.post(
            "/api/items",
            json={
                "id": "item_jade_sword",
                "name": "青霜剑",
                "kind": "artifact",
                "unique": True,
                "holder_character_id": "char_lin",
                "public_description": "寒气逼人的古剑",
            },
        )
        assert r_item.status_code == 201
        r_transfer_no_confirm = await client.patch(
            "/api/items/item_jade_sword",
            json={"holder_character_id": "char_su"},
        )
        assert r_transfer_no_confirm.status_code == 422
        r_transfer_ok = await client.patch(
            "/api/items/item_jade_sword",
            json={"holder_character_id": "char_su", "confirm_transfer": True},
        )
        assert r_transfer_ok.status_code == 200

        # 分页接口验证（filter + cursor）
        p1 = (await client.get("/api/characters?limit=2")).json()
        assert p1["total"] == 3
        assert len(p1["items"]) == 2
        assert p1["next_cursor"] is not None
        p2 = (
            await client.get(
                f"/api/characters?limit=2&cursor={p1['next_cursor']}"
            )
        ).json()
        assert len(p2["items"]) == 1
        assert p2["next_cursor"] is None
        assert (
            await client.get("/api/characters?faction_id=fac_sword")
        ).json()["total"] == 1

        # 删除角色联动清理势力成员、关系与持有物品（先删掉非进行中场景即可）
        r_del_su = await client.delete("/api/characters/char_su")
        assert r_del_su.status_code == 200
        item_after = (await client.get("/api/items/item_jade_sword")).json()
        assert item_after["holder_character_id"] is None


@pytest.mark.asyncio
async def test_stress_world_cold_start_and_turn_performance_budget(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """M17 DoD 规模压测：300 角色 / 60 地点 / 20 势力 / 200 物品 / 1000 场景。

    - 冷启动加载 <= 3.0s；
    - 单个角色上下文装配 <= 50ms；
    - 单轮 next_turn 非 LLM 开销 <= 200ms，且热路径零 list_characters/list_scenes 扫盘。
    """
    stress_dir = tmp_path / "stress_data"
    stats = generate_stress_world(
        stress_dir,
        seed=42,
        character_count=300,
        location_count=60,
        faction_count=20,
        item_count=200,
        scene_count=1000,
    )
    assert stats == {
        "characters": 300,
        "locations": 60,
        "factions": 20,
        "items": 200,
        "scenes": 1000,
    }

    t0 = time.perf_counter()
    state = StateManager(stress_dir)
    active_scene_preview = state.load_scene("scene_0999")
    first_actor = active_scene_preview.participants[0]
    gateway = FakeGateway(
        {
            PickActorOutput: [PickActorOutput(actor_id=first_actor)],
            CharacterActionOutput: [
                CharacterActionOutput(
                    thought="先试探另外两人的底细。",
                    action_intent="抱拳试探开口。",
                    speech="二位道友，这石台上的阵纹颇为古怪，不如先看看？",
                )
            ],
            RefereeOutput: [
                RefereeOutput(
                    referee_result="众人目光落向石台，暂时按兵不动。",
                    state_diff=RefereeStateDiff(),
                )
            ],
        }
    )
    services = build_services(state=state, gateway=gateway)
    cold_start_elapsed = time.perf_counter() - t0
    assert cold_start_elapsed <= 3.0, f"冷启动超预算：{cold_start_elapsed:.3f}s"

    # 1. 上下文装配性能（<= 50ms）
    world = services.repo.get_world()
    actor_char = services.repo.get_character(first_actor)
    t_ctx = time.perf_counter()
    messages = services.context.build_character_messages(
        world,
        actor_char,
        active_scene_preview,
        known_names=services.repo.character_names(),
        all_scenes=[active_scene_preview],
    )
    ctx_elapsed = time.perf_counter() - t_ctx
    assert messages
    assert ctx_elapsed <= 0.05, f"单角色上下文装配超预算：{ctx_elapsed * 1000:.1f}ms"

    # 2. 热路径零全量扫盘断言 + next_turn <= 200ms
    def _forbid_scan(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("推演热路径禁止调用 StateManager 全量扫盘方法")

    monkeypatch.setattr(state, "list_characters", _forbid_scan)
    monkeypatch.setattr(state, "list_scenes", _forbid_scan)

    t_turn = time.perf_counter()
    events = [
        ev
        async for ev in services.stage.next_turn("scene_0999")
    ]
    turn_elapsed = time.perf_counter() - t_turn
    print(
        f"\n[M17 Stress] cold_start={cold_start_elapsed:.3f}s, "
        f"context={ctx_elapsed * 1000:.2f}ms, "
        f"next_turn={turn_elapsed * 1000:.2f}ms"
    )
    assert events[-1].name == "turn_done"
    assert (
        turn_elapsed <= 0.2
    ), f"单轮推演非 LLM 开销超预算：{turn_elapsed * 1000:.1f}ms"
