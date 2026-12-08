"""V1.5 StateManager：manifest、lorebook、usage、Prompt/模板目录与故事树事务。"""

from __future__ import annotations

import json
import os
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.config import SCHEMA_VERSION
from app.core.state_manager import StateError, StateManager
from app.schemas.character import Character
from app.schemas.lore import Lorebook, LoreEntry
from app.schemas.scene import Scene
from app.schemas.world import World


def test_ensure_manifest_creates_current_version(tmp_path: Path) -> None:
    manager = StateManager(tmp_path)
    manifest = manager.ensure_manifest()

    assert manifest.schema_version == SCHEMA_VERSION
    assert manager.manifest_path.is_file()
    assert manager.load_manifest().schema_version == SCHEMA_VERSION


def test_lower_schema_version_is_migrated_with_backup(tmp_path: Path) -> None:
    manager = StateManager(tmp_path)
    manager.manifest_path.write_text(
        json.dumps(
            {
                "schema_version": "1.0.0",
                "app_version": "1.0.0",
                "created_at": "2026-01-01T00:00:00Z",
                "updated_at": "2026-01-01T00:00:00Z",
            }
        ),
        encoding="utf-8",
    )

    manifest = manager.ensure_manifest()

    assert manifest.schema_version == SCHEMA_VERSION
    backup = manager.backups_dir / f"migrate_1.0.0_to_{SCHEMA_VERSION}"
    assert (backup / "manifest.json").is_file()


def test_higher_schema_version_refuses_start(tmp_path: Path) -> None:
    manager = StateManager(tmp_path)
    manager.manifest_path.write_text(
        json.dumps(
            {
                "schema_version": "9.9.9",
                "app_version": "9.9.9",
                "created_at": "2026-01-01T00:00:00Z",
                "updated_at": "2026-01-01T00:00:00Z",
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(StateError, match="高于当前应用版本"):
        manager.ensure_manifest()


def test_lorebook_roundtrip_and_snapshot_includes_it(tmp_path: Path) -> None:
    manager = StateManager(tmp_path)
    book = Lorebook(
        entries=[
            LoreEntry(
                id="lore_demo",
                title="落日山脉",
                keywords=["落日"],
                content="山脉终年笼罩在赤色雾霭中。",
            )
        ]
    )
    manager.save_lorebook(book)

    assert manager.load_lorebook() == book
    snapshot = manager.snapshot("with_lore")
    assert (snapshot / "lorebook.json").is_file()


def test_usage_ledger_corruption_is_ignored(tmp_path: Path) -> None:
    manager = StateManager(tmp_path)
    manager.usage_path.write_text("{not json", encoding="utf-8")
    assert manager.load_usage_ledger() is None


def test_prompt_override_history_and_prune(tmp_path: Path) -> None:
    manager = StateManager(tmp_path)
    manager.ensure_dirs()
    manager.write_prompt_override("character_system.j2", "第一版")
    assert (
        manager.read_prompt_override("character_system.j2") or ""
    ).strip() == "第一版"
    assert "character_system.j2" in manager.list_prompt_overrides()

    for index in range(3):
        manager.archive_prompt_override(
            "character_system.j2",
            f"历史{index}",
        )
    assert len(manager.list_prompt_history("character_system.j2")) == 3
    manager.prune_prompt_history("character_system.j2", keep=2)
    assert len(manager.list_prompt_history("character_system.j2")) == 2

    assert manager.delete_prompt_override("character_system.j2") is True
    assert manager.read_prompt_override("character_system.j2") is None

    with pytest.raises(ValueError, match="非法 Prompt 名称"):
        manager.write_prompt_override("../secret.j2", "x")


def test_template_tree_save_read_and_delete(tmp_path: Path) -> None:
    manager = StateManager(tmp_path)
    files = {
        "template.json": b'{"id":"demo"}',
        "world.json": b'{"meta":{}}',
        "characters/char_a.json": b"{}",
    }
    path = manager.save_template_tree("demo", files)

    assert path == manager.template_path("demo")
    assert manager.template_exists("demo")
    assert manager.read_template_tree("demo") == files
    with pytest.raises(FileExistsError):
        manager.save_template_tree("demo", files)
    manager.save_template_tree("demo", files, overwrite=True)
    manager.delete_template_tree("demo")
    assert not manager.template_exists("demo")


def test_template_overwrite_failure_restores_old_tree(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """B2：os.replace(staging, target) 失败时不得删除旧模板。"""
    manager = StateManager(tmp_path)
    original = {
        "template.json": (
            b'{"id":"demo","name":"old","schema_version":"1.5.0",'
            b'"source_app_version":"1.5.0"}'
        ),
        "world.json": b'{"old":true}',
    }
    manager.save_template_tree("demo", original)
    real_replace = os.replace

    def flaky_replace(src: object, dst: object) -> None:
        if Path(src).name.startswith(".staging_"):
            raise OSError("simulated staging replace failure")
        real_replace(src, dst)  # type: ignore[arg-type]

    monkeypatch.setattr(os, "replace", flaky_replace)

    with pytest.raises(OSError, match="simulated"):
        manager.save_template_tree(
            "demo",
            {"template.json": b"new"},
            overwrite=True,
        )

    assert manager.read_template_tree("demo") == original
    leftovers = [
        path.name
        for path in manager.templates_dir.iterdir()
        if path.name.startswith((".staging_", ".trash_"))
    ]
    assert leftovers == []


def test_manifest_updated_at_advances_on_story_writes(
    tmp_path: Path,
    world: World,
) -> None:
    """N1：touch_manifest 应真实推进 updated_at。"""
    manager = StateManager(tmp_path)
    manager.ensure_manifest()
    before = manager.load_manifest().updated_at
    time.sleep(0.01)
    manager.save_world(world)
    after = manager.load_manifest().updated_at
    assert after > before


def test_prune_snapshots_uses_configured_max_age(tmp_path: Path) -> None:
    """N1：max_age_days 参数应替代硬编码 30 天。"""
    manager = StateManager(tmp_path)
    manager.ensure_dirs()
    fresh = manager.snapshots_dir / "snap_fresh"
    fresh.mkdir()
    stale = manager.snapshots_dir / "snap_stale"
    stale.mkdir()
    stale_time = (datetime.now(UTC) - timedelta(days=5)).timestamp()
    os.utime(stale, (stale_time, stale_time))

    manager.prune_snapshots(keep=10, max_age_days=2)

    assert fresh.exists()
    assert not stale.exists()


def test_story_write_survives_manifest_touch_failure(
    tmp_path: Path,
    world: World,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """F4：manifest.updated_at 刷新失败不得让故事写入失败。"""
    manager = StateManager(tmp_path)
    manager.ensure_manifest()

    def boom() -> None:
        raise OSError("simulated manifest failure")

    monkeypatch.setattr(manager, "touch_manifest", boom)
    manager.save_world(world)
    assert manager.load_world().meta.title == world.meta.title


def test_seed_initial_if_missing_is_idempotent(
    tmp_path: Path,
    data_dir: Path,
) -> None:
    """N3：fresh data 目录可自动引导固定初始剧本，且从不覆盖。"""
    manager = StateManager(tmp_path / "data")
    manager.ensure_dirs()

    assert manager.seed_initial_if_missing(data_dir) is True
    assert manager.world_path.is_file()
    assert manager.character_path("char_lin").is_file()
    assert not (manager.data_dir / "README.md").exists()

    seeded = manager.load_world()
    seeded.meta.title = "玩家已修改"
    manager.save_world(seeded)

    assert manager.seed_initial_if_missing(data_dir) is False
    assert manager.load_world().meta.title == "玩家已修改"


def test_seed_initial_skips_partial_story_tree(
    tmp_path: Path,
    data_dir: Path,
) -> None:
    manager = StateManager(tmp_path / "data")
    manager.ensure_dirs()
    character = data_dir / "characters" / "char_lin.json"
    manager.character_path("char_lin").write_bytes(character.read_bytes())

    assert manager.seed_initial_if_missing(data_dir) is False
    assert not manager.world_path.exists()


def test_replace_story_tree_writes_and_deletes_only_story_files(
    tmp_path: Path,
    world: World,
    characters: dict[str, Character],
) -> None:
    manager = StateManager(tmp_path)
    manager.save_world(world)
    manager.save_character(characters["char_lin"])
    manager.save_scene(
        Scene(
            scene_id="scene_extra",
            mode="NORMAL",
            location="旧场景",
            participants=["char_lin"],
            initial_conflict="待删除。",
        )
    )
    manager.ensure_dirs()
    manager.write_prompt_override("character_system.j2", "不得被回滚")

    manager.replace_story_tree(
        {
            "manifest.json": json.dumps(
                {
                    "schema_version": SCHEMA_VERSION,
                    "app_version": "1.5.0",
                    "created_at": "2026-01-01T00:00:00Z",
                    "updated_at": "2026-01-01T00:00:00Z",
                }
            ).encode(),
            "world.json": world.model_dump_json().encode(),
            "characters/char_su.json": characters[
                "char_su"
            ].model_dump_json().encode(),
        },
        delete_missing=True,
        reason="test_replace",
    )

    assert not manager.scene_path("scene_extra").exists()
    assert not manager.character_path("char_lin").exists()
    assert manager.character_path("char_su").is_file()
    # 非故事文件永远不被删除。
    assert (
        manager.read_prompt_override("character_system.j2") or ""
    ).strip() == "不得被回滚"


def test_replace_story_tree_rejects_non_story_paths(tmp_path: Path) -> None:
    manager = StateManager(tmp_path)
    with pytest.raises(StateError, match="不允许的故事文件路径"):
        manager.replace_story_tree(
            {"prompts/character_system.j2": "x"},
            delete_missing=False,
            reason="bad",
        )
    with pytest.raises(StateError, match="路径越界"):
        manager.replace_story_tree(
            {"../world.json": "{}"},
            delete_missing=False,
            reason="bad",
        )


def test_replace_story_tree_rolls_back_on_failure(
    tmp_path: Path,
    world: World,
    characters: dict[str, Character],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manager = StateManager(tmp_path)
    manager.save_world(world)
    manager.save_character(characters["char_lin"])
    original_world = manager.world_path.read_text(encoding="utf-8")
    original_lin = manager.character_path("char_lin").read_text(
        encoding="utf-8"
    )

    original_write = StateManager._atomic_write_bytes
    state = {"failed": False}

    def flaky(path: Path, payload: bytes) -> None:
        if path == manager.world_path and not state["failed"]:
            state["failed"] = True
            raise OSError("simulated tree failure")
        original_write(path, payload)

    monkeypatch.setattr(
        StateManager,
        "_atomic_write_bytes",
        staticmethod(flaky),
    )

    with pytest.raises(OSError, match="simulated"):
        manager.replace_story_tree(
            {
                "characters/char_lin.json": characters[
                    "char_lin"
                ].model_dump_json().encode(),
                "world.json": world.model_dump_json().encode(),
            },
            delete_missing=False,
            reason="rollback",
        )

    assert manager.world_path.read_text(encoding="utf-8") == original_world
    assert (
        manager.character_path("char_lin").read_text(encoding="utf-8")
        == original_lin
    )
    assert not manager.transactions_dir.exists()


def test_snapshot_and_backup_retention(tmp_path: Path) -> None:
    manager = StateManager(tmp_path)
    manager.ensure_dirs()
    for index in range(3):
        directory = manager.snapshots_dir / f"snap_{index}"
        directory.mkdir()
        os.utime(directory, None)

    old = manager.snapshots_dir / "snap_old"
    old.mkdir()
    old_time = (datetime.now(UTC) - timedelta(days=40)).timestamp()
    os.utime(old, (old_time, old_time))
    manager.prune_snapshots(keep=10)
    assert not old.exists()
    assert len(list(manager.snapshots_dir.iterdir())) == 3

    manager.prune_snapshots(keep=2)
    assert len(list(manager.snapshots_dir.iterdir())) == 2

    for index in range(4):
        (manager.backups_dir / f"backup_{index}").mkdir()
    manager.prune_backups(keep=2)
    assert len(list(manager.backups_dir.iterdir())) == 2
