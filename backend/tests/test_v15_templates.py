"""V1.5 模板：保存、导出、导入安全、内置只读与激活。"""

from __future__ import annotations

import io
import json
import os
import zipfile

import httpx
import pytest

from app.config import Settings
from app.core.state_manager import StateManager
from app.main import create_app
from app.schemas.lore import Lorebook, LoreEntry
from app.schemas.scene import HiddenOpportunity, Scene
from app.schemas.template import TemplateCreateRequest, TemplateManifest
from app.services.errors import (
    InvalidOperationError,
    OperationConflictError,
    ReadOnlyTemplateError,
    TemplateError,
)
from app.services.runtime import build_services
from tests.fakes import FakeGateway


def _services(state: StateManager):
    return build_services(state=state, gateway=FakeGateway({}))


def _settings(**overrides) -> Settings:
    return Settings(
        _env_file=None,
        openai_api_key="",
        openai_base_url="http://test.local/v1",
        strong_model="strong",
        fast_model="fast",
        **overrides,
    )


def _services_with(state: StateManager, **overrides):
    return build_services(
        state=state,
        gateway=FakeGateway({}),
        settings=_settings(**overrides),
    )


def _manifest(template_id: str, *, schema_version: str = "1.5.0") -> bytes:
    return json.dumps(
        TemplateManifest(
            id=template_id,
            name=f"模板 {template_id}",
            description="测试模板",
            schema_version=schema_version,
            source_app_version="1.5.0",
        ).model_dump(mode="json")
    ).encode("utf-8")


def _zip(files: dict[str, bytes], *, root: str | None = None) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path, payload in files.items():
            archive.writestr(f"{root}/{path}" if root else path, payload)
    return buffer.getvalue()


def _import_files(
    temp_state: StateManager,
    template_id: str,
    *,
    schema_version: str = "1.5.0",
) -> dict[str, bytes]:
    return {
        "template.json": _manifest(
            template_id,
            schema_version=schema_version,
        ),
        "world.json": temp_state.world_path.read_bytes(),
        "characters/char_lin.json": temp_state.character_path(
            "char_lin"
        ).read_bytes(),
    }


def test_list_and_detail_include_builtin(temp_state: StateManager) -> None:
    services = _services(temp_state)
    summaries = services.templates.list_templates()
    assert summaries[0].id == "initial"
    assert summaries[0].builtin is True

    detail = services.templates.detail("initial")
    assert detail.manifest.builtin is True
    assert detail.world_title == "落日残碑"
    assert detail.character_count == 3

    with pytest.raises(ReadOnlyTemplateError):
        services.templates.delete("initial")


def test_save_current_respects_include_history(
    temp_state: StateManager,
) -> None:
    services = _services(temp_state)
    temp_state.save_scene(
        Scene(
            scene_id="scene_tpl",
            mode="NORMAL",
            location="模板场景",
            participants=["char_lin"],
            initial_conflict="模板测试。",
        )
    )
    temp_state.save_chapter("chapter_tpl", "# 第一章\n")

    summary = services.templates.save_current(
        TemplateCreateRequest(
            id="my_world",
            name="我的世界",
            include_history=False,
        )
    )
    assert summary.id == "my_world"
    files = temp_state.read_template_tree("my_world")
    assert "world.json" in files
    assert "characters/char_lin.json" in files
    assert "scenes/scene_tpl.json" not in files
    assert "chapters/chapter_tpl.md" not in files

    services.templates.save_current(
        TemplateCreateRequest(
            id="my_history",
            name="带历史",
            include_history=True,
        )
    )
    history_files = temp_state.read_template_tree("my_history")
    assert "scenes/scene_tpl.json" in history_files
    assert "chapters/chapter_tpl.md" in history_files
    assert "timeline.json" in history_files

    with pytest.raises(OperationConflictError):
        services.templates.save_current(
            TemplateCreateRequest(id="my_world", name="重复")
        )


def test_export_and_import_roundtrip(temp_state: StateManager) -> None:
    services = _services(temp_state)
    services.templates.save_current(
        TemplateCreateRequest(id="roundtrip", name="往返")
    )
    exported = services.templates.export("roundtrip")
    assert exported.is_file()
    with zipfile.ZipFile(exported) as archive:
        names = archive.namelist()
        assert "roundtrip/template.json" in names

    payload = exported.read_bytes()
    summary = services.templates.import_zip(payload, overwrite=True)
    assert summary.id == "roundtrip"
    assert summary.builtin is False


def test_import_rejects_unsafe_zips(temp_state: StateManager) -> None:
    services = _services(temp_state)
    files = _import_files(temp_state, "unsafe")

    traversal = _zip({**files, "../evil.json": b"{}"})
    with pytest.raises(TemplateError, match="路径穿越"):
        services.templates.import_zip(traversal)

    wrong_type = _zip({**files, "evil.sh": b"echo"})
    with pytest.raises(TemplateError, match="不允许的文件类型"):
        services.templates.import_zip(wrong_type)

    missing_manifest = _zip(
        {"world.json": temp_state.world_path.read_bytes()}
    )
    with pytest.raises(TemplateError):
        services.templates.import_zip(missing_manifest)

    higher = _zip(
        _import_files(temp_state, "future", schema_version="9.9.9")
    )
    with pytest.raises(TemplateError, match="高于当前"):
        services.templates.import_zip(higher)

    invalid_world = _zip(
        {
            **_import_files(temp_state, "broken"),
            "world.json": b"{not json",
        }
    )
    with pytest.raises(TemplateError, match="校验失败"):
        services.templates.import_zip(invalid_world)

    with pytest.raises(TemplateError, match="内置模板"):
        services.templates.import_zip(
            _zip(_import_files(temp_state, "initial"))
        )


def test_import_overwrite_conflict(temp_state: StateManager) -> None:
    services = _services(temp_state)
    payload = _zip(_import_files(temp_state, "conflict"))
    services.templates.import_zip(payload)
    with pytest.raises(OperationConflictError):
        services.templates.import_zip(payload)
    services.templates.import_zip(payload, overwrite=True)


def test_activate_requires_confirm_and_no_active_scene(
    temp_state: StateManager,
) -> None:
    services = _services(temp_state)
    with pytest.raises(InvalidOperationError, match="confirm"):
        services.templates.activate("initial", confirm=False)

    temp_state.save_scene(
        Scene(
            scene_id="scene_active",
            mode="NORMAL",
            location="进行中",
            participants=["char_lin"],
            initial_conflict="尚未喊卡。",
        )
    )
    with pytest.raises(OperationConflictError):
        services.templates.activate("initial", confirm=True)


def test_activate_replaces_story_tree_backs_up_and_commits(
    temp_state: StateManager,
) -> None:
    services = _services(temp_state)
    temp_state.save_scene(
        Scene(
            scene_id="scene_old",
            mode="NORMAL",
            status="SETTLED",
            location="旧场景",
            participants=["char_lin"],
            initial_conflict="应被模板删除。",
        )
    )
    temp_state.save_chapter("chapter_old", "# 旧章节\n")
    temp_state.ensure_dirs()
    temp_state.write_prompt_override("keep.j2", "保留")

    services.templates.activate("initial", confirm=True)

    assert temp_state.list_scenes() == []
    assert not temp_state.chapter_path("chapter_old").exists()
    assert temp_state.load_world().meta.title == "落日残碑"
    # Prompt 覆盖不属于故事树，激活不得删除。
    assert (
        temp_state.read_prompt_override("keep.j2") or ""
    ).strip() == "保留"

    backups = [
        path
        for path in temp_state.backups_dir.iterdir()
        if path.is_dir() and path.name.startswith("activate_")
    ]
    assert backups

    overview = services.history.overview()
    operations = [commit.operation for commit in overview.commits]
    assert "pre_activate" in operations
    assert "activate" in operations


async def test_template_api(temp_state: StateManager) -> None:
    services = _services(temp_state)
    app = create_app()
    app.state.services = services

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        listing = await client.get("/api/templates")
        assert listing.status_code == 200
        assert listing.json()[0]["id"] == "initial"

        detail = await client.get("/api/templates/initial")
        assert detail.status_code == 200
        assert detail.json()["manifest"]["builtin"] is True

        saved = await client.post(
            "/api/templates",
            json={"id": "api_world", "name": "API 世界"},
        )
        assert saved.status_code == 200

        exported = await client.get("/api/templates/api_world/export")
        assert exported.status_code == 200
        assert exported.content.startswith(b"PK")

        current = await client.get("/api/templates/current/export")
        assert current.status_code == 200

        forbidden = await client.delete("/api/templates/initial")
        assert forbidden.status_code == 403

        payload = _zip(_import_files(temp_state, "imported_api"))
        imported = await client.post(
            "/api/templates/import",
            files={"file": ("imported.zip", payload, "application/zip")},
            data={"overwrite": "true"},
        )
        assert imported.status_code == 200
        assert imported.json()["id"] == "imported_api"

        activated = await client.post(
            "/api/templates/initial/activate",
            json={"confirm": True},
        )
        assert activated.status_code == 200
        assert activated.json()["world"]["meta"]["title"] == "落日残碑"
        assert activated.json()["lorebook"]["entries"] == []

        bad_id = await client.get("/api/templates/Bad_ID")
        assert bad_id.status_code == 422

        reserved = await client.post(
            "/api/templates",
            json={"id": "current", "name": "保留 ID"},
        )
        assert reserved.status_code == 422

        deleted = await client.delete("/api/templates/api_world")
        assert deleted.status_code == 200


def _secret_scene() -> Scene:
    return Scene(
        scene_id="scene_secret",
        mode="DUNGEON",
        location="石台秘室",
        participants=["char_lin"],
        initial_conflict="石台上有一块焦黑石碑。",
        hidden_truth="这是上古剑修设下的养蛊场。",
        hidden_opportunities=[
            HiddenOpportunity(
                id="opp_secret",
                name="残缺剑意石碑",
                trigger_condition="观察石台角落",
                reward="领悟剑意，解锁筑基瓶颈",
            )
        ],
    )


def _tainted_files(
    temp_state: StateManager,
    template_id: str,
    *,
    content: str,
) -> dict[str, bytes]:
    files = _import_files(temp_state, template_id)
    files["scenes/scene_secret.json"] = (
        _secret_scene().model_dump_json().encode()
    )
    files["lorebook.json"] = Lorebook(
        entries=[
            LoreEntry(
                id="lore_leak",
                title="石台机关",
                keywords=["石台"],
                content=content,
            )
        ]
    ).model_dump_json().encode()
    return files


def test_import_rejects_lorebook_bypassing_write_validation(
    temp_state: StateManager,
) -> None:
    """M1：导入的 public 词条不得携带模板内场景的秘密。"""
    services = _services(temp_state)
    for content in (
        "这是上古剑修设下的养蛊场。",
        "观察石台角落",
        "领悟剑意，解锁筑基瓶颈",
    ):
        with pytest.raises(TemplateError, match="信息隔离"):
            services.templates.import_zip(
                _zip(_tainted_files(temp_state, "tainted", content=content))
            )


def test_activate_rejects_lorebook_bypassing_write_validation(
    temp_state: StateManager,
) -> None:
    """M1：激活前必须对目标场景重跑词条安检，且不得先备份/改盘。"""
    temp_state.ensure_dirs()
    services = _services(temp_state)
    files = _tainted_files(
        temp_state,
        "tainted_activation",
        content="领悟剑意，解锁筑基瓶颈",
    )
    temp_state.save_template_tree("tainted_activation", files)
    original_title = temp_state.load_world().meta.title

    with pytest.raises(TemplateError, match="信息隔离"):
        services.templates.activate("tainted_activation", confirm=True)

    assert temp_state.load_world().meta.title == original_title
    assert not [
        path
        for path in temp_state.backups_dir.iterdir()
        if path.name.startswith("activate_")
    ]


def test_activate_succeeds_when_git_unavailable(
    temp_state: StateManager,
) -> None:
    """M5：Git 不可用只禁用时光机，不应阻止模板激活（备份仍执行）。"""
    services = _services_with(temp_state, data_git_enabled=False)
    assert services.history.ensure_repo() is False

    services.templates.activate("initial", confirm=True)

    assert temp_state.load_world().meta.title == "落日残碑"
    assert [
        path
        for path in temp_state.backups_dir.iterdir()
        if path.name.startswith("activate_")
    ]


def test_current_template_id_is_reserved(temp_state: StateManager) -> None:
    """M6：用户模板不得占用 `current`，避免导出路由冲突。"""
    services = _services(temp_state)
    with pytest.raises(InvalidOperationError, match="保留"):
        services.templates.save_current(
            TemplateCreateRequest(id="current", name="当前存档")
        )
    with pytest.raises(TemplateError, match="保留"):
        services.templates.import_zip(
            _zip(_import_files(temp_state, "current"))
        )


def test_zip_file_count_and_declared_size_limits(
    temp_state: StateManager,
) -> None:
    """M2：文件数与声明解压大小必须在读取前拒绝。"""
    files = _import_files(temp_state, "too_many")
    files["characters/char_zhao.json"] = temp_state.character_path(
        "char_zhao"
    ).read_bytes()
    services = _services_with(temp_state, template_zip_max_files=2)
    with pytest.raises(TemplateError, match="文件数"):
        services.templates.import_zip(_zip(files))

    base = _import_files(temp_state, "too_big")
    declared_limit = (
        len(base["template.json"])
        + len(base["world.json"])
        + len(base["characters/char_lin.json"])
        + 1000
    )
    base["chapters/chapter_big.md"] = os.urandom(100_000)
    services = _services_with(
        temp_state,
        template_zip_max_uncompressed_bytes=declared_limit,
    )
    with pytest.raises(TemplateError, match="解压后体积"):
        services.templates.import_zip(_zip(base))


def test_zip_compression_ratio_limit(temp_state: StateManager) -> None:
    """M2：高压缩比条目按 zip 炸弹拒绝。"""
    files = _import_files(temp_state, "ratio_bomb")
    files["chapters/chapter_zeros.md"] = b"\0" * 2_000_000
    services = _services_with(
        temp_state,
        template_zip_max_uncompressed_bytes=50 * 1024 * 1024,
    )
    with pytest.raises(TemplateError, match="压缩比"):
        services.templates.import_zip(_zip(files))


def test_zip_entry_read_is_bounded_by_actual_bytes(
    temp_state: StateManager,
) -> None:
    """M2：声明大小可信但实际解压更大时，仍有界读取并拒绝。"""

    class FakeInfo:
        filename = "template.json"
        file_size = 10
        compress_size = 10
        external_attr = 0

        @staticmethod
        def is_dir() -> bool:
            return False

    class FakeArchive:
        @staticmethod
        def infolist() -> list[FakeInfo]:
            return [FakeInfo()]

        @staticmethod
        def open(info: FakeInfo) -> io.BytesIO:
            del info
            return io.BytesIO(b"x" * 2000)

    services = _services_with(
        temp_state,
        template_zip_max_uncompressed_bytes=1024,
    )
    with pytest.raises(TemplateError, match="实际解压体积"):
        services.templates._read_zip(FakeArchive())  # type: ignore[arg-type]  # noqa: SLF001


def test_zip_entry_rejects_negative_declared_size(
    temp_state: StateManager,
) -> None:
    class FakeInfo:
        filename = "template.json"
        file_size = -1
        compress_size = 10
        external_attr = 0

        @staticmethod
        def is_dir() -> bool:
            return False

    class FakeArchive:
        @staticmethod
        def infolist() -> list[FakeInfo]:
            return [FakeInfo()]

        @staticmethod
        def open(info: FakeInfo) -> io.BytesIO:
            del info
            return io.BytesIO(b"{}")

    services = _services_with(temp_state)
    with pytest.raises(TemplateError, match="大小非法"):
        services.templates._read_zip(FakeArchive())  # type: ignore[arg-type]  # noqa: SLF001


def test_save_current_rejects_tainted_lorebook(
    temp_state: StateManager,
) -> None:
    """F7：保存当前存档为模板时也必须走 LoreService 隔离安检。"""
    services = _services(temp_state)
    temp_state.save_scene(_secret_scene())
    temp_state.save_lorebook(
        Lorebook(
            entries=[
                LoreEntry(
                    id="lore_leak",
                    title="石台机关",
                    keywords=["石台"],
                    content="领悟剑意，解锁筑基瓶颈",
                )
            ]
        )
    )

    for suffix, include_history in (("off", False), ("on", True)):
        with pytest.raises(TemplateError, match="信息隔离"):
            services.templates.save_current(
                TemplateCreateRequest(
                    id=f"tainted_save_{suffix}",
                    name="污染存档",
                    include_history=include_history,
                )
            )
        assert not temp_state.template_exists(f"tainted_save_{suffix}")


def test_import_does_not_write_directly_under_imports(
    temp_state: StateManager,
) -> None:
    """M3：导入只经 StateManager 暂存，不向 data/imports/ 直写。"""
    services = _services(temp_state)
    services.templates.import_zip(_zip(_import_files(temp_state, "staged")))
    assert temp_state.template_exists("staged")
    assert not temp_state.imports_dir.exists() or not any(
        temp_state.imports_dir.iterdir()
    )
