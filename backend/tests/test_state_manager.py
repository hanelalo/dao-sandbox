"""StateManager：原子落盘、快照与存档一致性。"""

from __future__ import annotations

import json
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from app.core.state_manager import StateError, StateManager, StateWrites
from app.schemas.character import Character, ImmutableCore
from app.schemas.scene import Scene
from app.schemas.timeline import Timeline, TimelineEntry
from app.schemas.world import World


def test_initial_data_loads_through_state_manager(data_dir: Path) -> None:
    manager = StateManager(data_dir)
    world = manager.load_world()
    characters = manager.list_characters()

    assert world.meta.title == "落日残碑"
    assert len(characters) == 3
    assert {character.id for character in characters} == {
        "char_lin",
        "char_zhao",
        "char_su",
    }


def _scene_for_transaction() -> Scene:
    return Scene(
        scene_id="scene_tx",
        mode="NORMAL",
        location="事务石室",
        participants=["char_lin", "char_zhao"],
        initial_conflict="两人同时踏入石室。",
    )


def test_commit_writes_multiple_files_as_one_transaction(
    tmp_path: Path,
    world: World,
    characters: dict[str, Character],
) -> None:
    manager = StateManager(tmp_path)
    manager.save_world(world)
    lin = characters["char_lin"]
    manager.save_character(lin)

    updated_world = world.model_copy(deep=True)
    updated_world.meta.title = "事务标题"
    updated_lin = lin.model_copy(deep=True)
    updated_lin.location = "事务地点"

    manager.commit(
        StateWrites(
            world=updated_world,
            characters=[updated_lin],
            scene=_scene_for_transaction(),
        )
    )

    assert manager.load_world().meta.title == "事务标题"
    assert manager.load_character("char_lin").location == "事务地点"
    assert manager.load_scene("scene_tx") == _scene_for_transaction()
    assert not manager.transactions_dir.exists()
    assert list(tmp_path.rglob("*.tmp")) == []


def test_commit_rolls_back_partial_multi_file_write(
    tmp_path: Path,
    world: World,
    characters: dict[str, Character],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manager = StateManager(tmp_path)
    manager.save_world(world)
    lin = characters["char_lin"]
    manager.save_character(lin)
    original_world = manager.world_path.read_text(encoding="utf-8")
    original_lin = manager.character_path("char_lin").read_text(encoding="utf-8")

    updated_world = world.model_copy(deep=True)
    updated_world.meta.title = "不应落盘"
    updated_lin = lin.model_copy(deep=True)
    updated_lin.location = "不应落盘"

    original_write = StateManager._atomic_write_json
    calls = {"count": 0}

    def flaky_write(path: Path, payload: object) -> None:
        calls["count"] += 1
        # 第 1 次是 PENDING manifest，第 2 次写 world，第 3 次写角色时失败。
        if calls["count"] == 3:
            raise OSError("simulated mid-commit failure")
        original_write(path, payload)  # type: ignore[arg-type]

    monkeypatch.setattr(
        StateManager,
        "_atomic_write_json",
        staticmethod(flaky_write),
    )

    with pytest.raises(OSError, match="mid-commit"):
        manager.commit(
            StateWrites(
                world=updated_world,
                characters=[updated_lin],
                scene=_scene_for_transaction(),
            )
        )

    assert manager.world_path.read_text(encoding="utf-8") == original_world
    assert (
        manager.character_path("char_lin").read_text(encoding="utf-8")
        == original_lin
    )
    assert not manager.scene_path("scene_tx").exists()
    assert not manager.transactions_dir.exists()
    assert list(tmp_path.rglob("*.tmp")) == []


def test_pending_journal_is_rolled_back_on_next_open(
    tmp_path: Path,
    world: World,
    characters: dict[str, Character],
) -> None:
    manager = StateManager(tmp_path)
    manager.save_world(world)
    lin = characters["char_lin"]
    manager.save_character(lin)
    original_world = manager.world_path.read_bytes()
    original_lin = manager.character_path("char_lin").read_bytes()

    tx_dir = manager.transactions_dir / "tx_crash"
    backup_dir = tx_dir / "backup"
    backup_dir.mkdir(parents=True)
    (backup_dir / "world.json").write_bytes(original_world)
    (backup_dir / "characters").mkdir()
    (backup_dir / "characters" / "char_lin.json").write_bytes(original_lin)
    manifest = {
        "state": "PENDING",
        "entries": [
            {
                "path": "world.json",
                "existed": True,
                "backup": ".transactions/tx_crash/backup/world.json",
            },
            {
                "path": "characters/char_lin.json",
                "existed": True,
                "backup": (
                    ".transactions/tx_crash/backup/characters/char_lin.json"
                ),
            },
            {
                "path": "scenes/scene_crash.json",
                "existed": False,
                "backup": None,
            },
        ],
    }
    (tx_dir / "manifest.json").write_text(
        json.dumps(manifest),
        encoding="utf-8",
    )

    # 模拟 apply 到一半：world 已改写、新场景文件已出现。
    partial_world = world.model_copy(deep=True)
    partial_world.meta.title = "半提交"
    manager.save_world(partial_world)
    scene = Scene(
        scene_id="scene_crash",
        mode="NORMAL",
        location="半提交",
        participants=["char_lin"],
        initial_conflict="半提交",
    )
    manager.scene_path("scene_crash").parent.mkdir(parents=True, exist_ok=True)
    manager.scene_path("scene_crash").write_text(
        json.dumps(scene.model_dump(mode="json")),
        encoding="utf-8",
    )

    recovered = StateManager(tmp_path)

    assert recovered.load_world().meta.title == world.meta.title
    assert recovered.load_character("char_lin") == lin
    assert not recovered.scene_path("scene_crash").exists()
    assert not recovered.transactions_dir.exists()


def test_committed_journal_is_cleaned_without_rollback(
    tmp_path: Path,
    world: World,
) -> None:
    manager = StateManager(tmp_path)
    manager.save_world(world)
    tx_dir = manager.transactions_dir / "tx_committed"
    tx_dir.mkdir(parents=True)
    (tx_dir / "manifest.json").write_text(
        json.dumps({"state": "COMMITTED", "entries": []}),
        encoding="utf-8",
    )

    StateManager(tmp_path)

    assert not tx_dir.exists()
    assert not manager.transactions_dir.exists()


def test_commit_rejects_immutable_core_change(
    tmp_path: Path,
    characters: dict[str, Character],
) -> None:
    manager = StateManager(tmp_path)
    lin = characters["char_lin"]
    manager.save_character(lin)
    changed = lin.model_copy(
        update={
            "immutable_core": ImmutableCore(
                name="林渊·改",
                origin=lin.immutable_core.origin,
                core_obsession=lin.immutable_core.core_obsession,
            )
        }
    )

    with pytest.raises(StateError, match="immutable_core"):
        manager.commit(StateWrites(characters=[changed]))

    assert manager.load_character("char_lin").immutable_core == lin.immutable_core


def test_world_roundtrip_without_tmp_residue(tmp_path: Path, world: World) -> None:
    manager = StateManager(tmp_path)
    manager.save_world(world)

    assert manager.world_path.is_file()
    assert manager.load_world() == world
    assert list(tmp_path.rglob("*.tmp")) == []


def test_replace_failure_keeps_original_and_cleans_tmp(
    tmp_path: Path,
    world: World,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manager = StateManager(tmp_path)
    manager.save_world(world)
    original = manager.world_path.read_text(encoding="utf-8")

    def fail_replace(src: str | Path, dst: str | Path) -> None:
        raise OSError("simulated os.replace failure")

    monkeypatch.setattr(os, "replace", fail_replace)
    with pytest.raises(OSError, match="simulated"):
        manager.save_world(world)

    assert manager.world_path.read_text(encoding="utf-8") == original
    assert list(tmp_path.rglob("*.tmp")) == []


def test_character_roundtrip_and_list(
    tmp_path: Path,
    characters: dict[str, Character],
) -> None:
    manager = StateManager(tmp_path)
    lin = characters["char_lin"]

    manager.save_character(lin)

    assert manager.load_character("char_lin") == lin
    assert manager.list_characters() == [lin]
    assert list(tmp_path.rglob("*.tmp")) == []


def test_character_filename_mismatch_is_rejected(
    tmp_path: Path,
    characters: dict[str, Character],
) -> None:
    manager = StateManager(tmp_path)
    manager.characters_dir.mkdir(parents=True)
    payload = characters["char_lin"].model_dump(mode="json")
    payload["id"] = "char_ghost"
    (manager.characters_dir / "char_lin.json").write_text(
        json.dumps(payload, ensure_ascii=False),
        encoding="utf-8",
    )

    with pytest.raises(StateError, match="ID 与文件名不一致"):
        manager.list_characters()


def test_path_traversal_character_id_is_rejected(tmp_path: Path) -> None:
    manager = StateManager(tmp_path)
    with pytest.raises(ValueError, match="非法角色 ID"):
        manager.load_character("../../world")
    with pytest.raises(ValueError, match="非法场景 ID"):
        manager.load_scene("../scene_001")


def test_missing_character_raises_file_not_found(tmp_path: Path) -> None:
    manager = StateManager(tmp_path)
    with pytest.raises(FileNotFoundError):
        manager.load_character("char_nobody")


def test_corrupt_world_json_raises_state_error(tmp_path: Path) -> None:
    (tmp_path / "world.json").write_text("{not json", encoding="utf-8")
    manager = StateManager(tmp_path)
    with pytest.raises(StateError, match="JSON 解析失败"):
        manager.load_world()


def test_create_scene_snapshots_before_first_write(
    tmp_path: Path,
    world: World,
    characters: dict[str, Character],
) -> None:
    manager = StateManager(tmp_path)
    manager.save_world(world)
    for character in characters.values():
        manager.save_character(character)

    scene = Scene(
        scene_id="scene_001",
        mode="NORMAL",
        location="秘境石室",
        participants=["char_lin", "char_zhao"],
        initial_conflict="两人在石室入口狭路相逢。",
    )
    path = manager.create_scene(scene)

    assert path == manager.scene_path("scene_001")
    assert manager.load_scene("scene_001") == scene

    snapshots = sorted(manager.snapshots_dir.iterdir())
    assert len(snapshots) == 1
    snapshot = snapshots[0]
    assert (snapshot / "world.json").read_text(encoding="utf-8") == (
        manager.world_path.read_text(encoding="utf-8")
    )
    assert (snapshot / "characters" / "char_lin.json").is_file()

    manifest = json.loads(
        (snapshot / "manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["reason"].startswith("before_scene_001")
    assert "world.json" in manifest["files"]
    assert "characters/char_lin.json" in manifest["files"]
    assert "scenes/scene_001.json" not in manifest["files"]

    with pytest.raises(FileExistsError, match="已存在"):
        manager.create_scene(scene)
    assert len(sorted(manager.snapshots_dir.iterdir())) == 1


def test_snapshot_failure_cleans_partial_directory(
    tmp_path: Path,
    world: World,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manager = StateManager(tmp_path)
    manager.save_world(world)

    def fail_copy(src: str | Path, dst: str | Path) -> None:
        raise OSError("simulated copy failure")

    monkeypatch.setattr("app.core.state_manager.shutil.copy2", fail_copy)
    with pytest.raises(OSError, match="simulated"):
        manager.snapshot("broken")

    assert list(manager.snapshots_dir.iterdir()) == []


def test_concurrent_writes_to_same_world_are_safe(
    tmp_path: Path,
    world: World,
) -> None:
    manager = StateManager(tmp_path)
    manager.save_world(world)
    workers = 64
    barrier = threading.Barrier(workers)

    def write_once(_: int) -> None:
        barrier.wait()
        manager.save_world(world)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(write_once, range(workers)))

    assert manager.load_world() == world
    assert list(tmp_path.rglob("*.tmp")) == []


def test_concurrent_create_scene_has_single_winner(
    tmp_path: Path,
) -> None:
    manager = StateManager(tmp_path)
    scene = Scene(
        scene_id="scene_race",
        mode="NORMAL",
        location="秘境石室",
        participants=["char_lin"],
        initial_conflict="并发创建探针。",
    )
    workers = 16
    barrier = threading.Barrier(workers)

    def create_once(_: int) -> str:
        barrier.wait()
        try:
            manager.create_scene(scene)
            return "created"
        except FileExistsError:
            return "exists"

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(create_once, range(workers)))

    assert results.count("created") == 1
    assert results.count("exists") == workers - 1
    assert manager.load_scene("scene_race") == scene
    assert len(list(manager.snapshots_dir.iterdir())) == 1


def test_immutable_core_change_requires_manual_opt_in(
    tmp_path: Path,
    characters: dict[str, Character],
) -> None:
    manager = StateManager(tmp_path)
    lin = characters["char_lin"].model_copy(deep=True)
    manager.save_character(lin)

    changed = lin.model_copy(
        update={
            "immutable_core": ImmutableCore(
                name="林渊·改",
                origin=lin.immutable_core.origin,
                core_obsession=lin.immutable_core.core_obsession,
            )
        }
    )
    with pytest.raises(StateError, match="immutable_core"):
        manager.save_character(changed)

    manager.save_character(changed, allow_immutable_core_change=True)
    assert manager.load_character("char_lin").immutable_core.name == "林渊·改"


def test_evolving_profile_change_is_allowed_by_normal_save(
    tmp_path: Path,
    characters: dict[str, Character],
) -> None:
    manager = StateManager(tmp_path)
    lin = characters["char_lin"].model_copy(deep=True)
    manager.save_character(lin)

    lin.evolving_profile.identity = "落日谷独行剑修"
    manager.save_character(lin)

    assert manager.load_character("char_lin").evolving_profile.identity == (
        "落日谷独行剑修"
    )


def test_scene_filename_mismatch_is_rejected(tmp_path: Path) -> None:
    manager = StateManager(tmp_path)
    manager.scenes_dir.mkdir(parents=True)
    scene = Scene(
        scene_id="scene_002",
        mode="NORMAL",
        location="秘境石室",
        participants=["char_lin"],
        initial_conflict="文件名不一致探针。",
    )
    (manager.scenes_dir / "scene_001.json").write_text(
        json.dumps(scene.model_dump(mode="json"), ensure_ascii=False),
        encoding="utf-8",
    )

    with pytest.raises(StateError, match="ID 与文件名不一致"):
        manager.list_scenes()


def test_timeline_defaults_empty_and_roundtrips(tmp_path: Path) -> None:
    manager = StateManager(tmp_path)
    assert manager.load_timeline() == Timeline()

    timeline = Timeline(
        entries=[
            TimelineEntry(
                id="timeline_001",
                start_day=1,
                end_day=31,
                days_elapsed=30,
                time_desc="第31天 戌时",
            )
        ]
    )
    manager.save_timeline(timeline)

    assert manager.load_timeline() == timeline
    assert list(tmp_path.rglob("*.tmp")) == []


def test_chapter_is_written_atomically(tmp_path: Path) -> None:
    manager = StateManager(tmp_path)

    path = manager.save_chapter("chapter_001", "# 第一章\n\n落日残碑。")

    assert path == manager.chapter_path("chapter_001")
    assert path.read_text(encoding="utf-8") == "# 第一章\n\n落日残碑。\n"
    assert list(tmp_path.rglob("*.tmp")) == []


def test_invalid_chapter_id_is_rejected(tmp_path: Path) -> None:
    manager = StateManager(tmp_path)
    with pytest.raises(ValueError, match="非法章节 ID"):
        manager.save_chapter("../chapter", "正文")


def test_snapshot_includes_chapters(
    tmp_path: Path,
    world: World,
) -> None:
    manager = StateManager(tmp_path)
    manager.save_world(world)
    manager.chapters_dir.mkdir(parents=True)
    (manager.chapters_dir / "chapter_001.md").write_text(
        "# 第一章\n\n落日残碑。",
        encoding="utf-8",
    )

    snapshot = manager.snapshot("with_chapters")

    copied = snapshot / "chapters" / "chapter_001.md"
    assert copied.read_text(encoding="utf-8") == "# 第一章\n\n落日残碑。"
    manifest = json.loads(
        (snapshot / "manifest.json").read_text(encoding="utf-8")
    )
    assert "chapters/chapter_001.md" in manifest["files"]
