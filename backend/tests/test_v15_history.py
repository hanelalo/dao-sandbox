"""V1.5 时光机：仓库自检、提交、恢复、分支与安全边界。"""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from app.config import SCHEMA_VERSION, Settings
from app.core.state_manager import StateManager
from app.main import create_app
from app.schemas.api import CreateSceneRequest
from app.schemas.lore import Lorebook, LoreEntry
from app.schemas.scene import HiddenOpportunity, Scene
from app.services.errors import (
    HistoryUnavailableError,
    InvalidOperationError,
    OperationConflictError,
)
from app.services.history_service import HistoryService
from app.services.runtime import build_services
from tests.fakes import FakeGateway


def _settings(*, git_enabled: bool = True) -> Settings:
    return Settings(
        _env_file=None,
        openai_api_key="",
        openai_base_url="http://test.local/v1",
        strong_model="strong",
        fast_model="fast",
        data_git_enabled=git_enabled,
    )


def _history(state: StateManager, *, git_enabled: bool = True) -> HistoryService:
    return HistoryService(state=state, settings=_settings(git_enabled=git_enabled))


def test_ensure_repo_initializes_gitignore_and_initial_commit(
    temp_state: StateManager,
) -> None:
    history = _history(temp_state)

    assert history.ensure_repo() is True
    assert (temp_state.data_dir / ".git").is_dir()
    gitignore = (temp_state.data_dir / ".gitignore").read_text(encoding="utf-8")
    for ignored in (
        "usage.json",
        "prompts/",
        "templates/",
        "exports/",
        "backups/",
        "snapshots/",
        ".transactions/",
        "imports/",
    ):
        assert ignored in gitignore

    overview = history.overview()
    assert overview.git_available is True
    assert overview.current_branch == "main"
    assert overview.commits
    assert overview.commits[-1].operation == "initial"
    assert overview.commits[-1].prompt_rev


def test_manual_commit_parses_metadata(temp_state: StateManager) -> None:
    history = _history(temp_state)
    history.ensure_repo()
    world = temp_state.load_world()
    world.meta.title = "新标题"
    temp_state.save_world(world)

    commit = history.manual_commit("检查点甲")

    assert commit.operation == "manual"
    assert commit.summary == "检查点甲"
    assert commit.schema_version == SCHEMA_VERSION
    assert commit.day == world.clock.current_day
    assert commit.prompt_rev
    latest = history.list_commits(5)[0]
    assert latest.sha == commit.sha
    diff = history.diff_summary(commit.sha)
    assert any(item.path == "world.json" for item in diff.files)


def test_create_scene_creates_history_commit(
    temp_state: StateManager,
) -> None:
    services = build_services(
        state=temp_state,
        gateway=FakeGateway({}),
    )

    services.stage.create_scene(
        CreateSceneRequest(
            scene_id="scene_hist",
            mode="NORMAL",
            location="历史石室",
            participants=["char_lin"],
            initial_conflict="测试历史提交。",
        )
    )

    overview = services.history.overview()
    assert overview.commits[0].operation == "create_scene"
    assert overview.commits[0].scene_id == "scene_hist"


def test_restore_writes_tree_without_checkout(
    temp_state: StateManager,
) -> None:
    history = _history(temp_state)
    history.ensure_repo()
    first = history.overview().commits[-1]
    world = temp_state.load_world()
    original_title = world.meta.title
    world.meta.title = "被回滚的标题"
    temp_state.save_world(world)
    changed = history.manual_commit("修改标题")

    temp_state.write_prompt_override("probe.j2", "不得被回滚")
    result = history.restore(first.sha)

    assert result.restored_commit == first.sha
    assert result.new_commit is not None
    assert temp_state.load_world().meta.title == original_title
    assert (
        temp_state.read_prompt_override("probe.j2") or ""
    ).strip() == "不得被回滚"
    assert changed.sha != result.new_commit


def test_restore_rejects_invalid_schema_and_keeps_data(
    temp_state: StateManager,
) -> None:
    history = _history(temp_state)
    history.ensure_repo()
    good = history.manual_commit("good snapshot")
    temp_state.world_path.write_text("{not valid json", encoding="utf-8")
    broken = history.manual_commit("broken world")
    good_world = temp_state.load_world  # 当前工作区已坏，不能读

    del good_world
    # 先恢复到 good，得到合法工作区。
    history.restore(good.sha)
    valid_title = temp_state.load_world().meta.title

    with pytest.raises(InvalidOperationError, match="校验失败"):
        history.restore(broken.sha)

    assert temp_state.load_world().meta.title == valid_title


def test_branch_create_switch_and_delete(temp_state: StateManager) -> None:
    history = _history(temp_state)
    history.ensure_repo()
    base = history.manual_commit("base")
    history.create_branch("alt", base.sha)

    history.switch_branch("alt")
    assert history.current_branch() == "alt"
    world = temp_state.load_world()
    base_title = world.meta.title
    world.meta.title = "alt 分支"
    temp_state.save_world(world)
    history.manual_commit("alt change")

    history.switch_branch("main")
    assert history.current_branch() == "main"
    assert temp_state.load_world().meta.title == base_title

    history.delete_branch("alt", force=True)
    with pytest.raises(OperationConflictError):
        history.delete_branch("main")
    with pytest.raises(InvalidOperationError):
        history.switch_branch("missing")


def test_restore_with_existing_branch_conflicts(
    temp_state: StateManager,
) -> None:
    history = _history(temp_state)
    history.ensure_repo()
    first = history.overview().commits[-1]
    history.create_branch("taken", first.sha)
    with pytest.raises(OperationConflictError):
        history.restore(first.sha, branch_name="taken")
    assert temp_state.load_world().meta.title


def test_invalid_branch_names_and_shas(temp_state: StateManager) -> None:
    history = _history(temp_state)
    history.ensure_repo()
    sha = history.overview().commits[-1].sha
    for bad in (
        "../bad",
        "-bad",
        "a..b",
        "bad/",
        # 正则允许但 Git 拒绝的名字：必须在写盘前 422。
        "a.",
        "a//b",
    ):
        with pytest.raises(InvalidOperationError):
            history.create_branch(bad, sha)
    with pytest.raises(InvalidOperationError):
        history.restore("not-a-sha")
    with pytest.raises(InvalidOperationError):
        history.restore("deadbeef")


def test_commit_metadata_is_sanitized(temp_state: StateManager) -> None:
    """M4：换行/控制字符不得伪造提交字段或破坏记录分隔。"""
    history = _history(temp_state)
    history.ensure_repo()

    history.manual_commit(
        "检查\n点\r伪造\x1e记录\x1foperation=evil\x00尾"
    )
    latest = history.list_commits(1)[0]
    assert latest.operation == "manual"
    for control in ("\n", "\r", "\x00", "\x1e", "\x1f"):
        assert control not in latest.summary

    injected = history.commit(
        "manual",
        summary="正常摘要",
        extra={"note": "第一行\noperation=evil\x1e伪造"},
        allow_empty=True,
    )
    assert injected is not None
    parsed = history.list_commits(1)[0]
    assert parsed.operation == "manual"
    assert parsed.extra.get("note") == "第一行 operation=evil 伪造"
    assert parsed.extra.get("operation") != "evil"


def test_restore_rejects_tainted_lorebook(
    temp_state: StateManager,
) -> None:
    """M1：恢复提交中的 Lorebook 同样要经过隔离安检。"""
    history = _history(temp_state)
    history.ensure_repo()
    clean = history.overview().commits[-1]

    scene = Scene(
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
    temp_state.save_scene(scene)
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
    tainted = history.manual_commit("tainted")
    assert tainted is not None

    history.restore(clean.sha)
    with pytest.raises(InvalidOperationError, match="信息隔离"):
        history.restore(tainted.sha)
    assert temp_state.list_scenes() == []
    assert temp_state.load_lorebook().entries == []


def test_restore_survives_manifest_touch_failure(
    temp_state: StateManager,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """F4：树已提交后 manifest 刷新失败，不得删分支或报恢复失败。"""
    history = _history(temp_state)
    history.ensure_repo()
    original_title = temp_state.load_world().meta.title
    base = history.overview().commits[-1]

    world = temp_state.load_world()
    world.meta.title = "被回滚的标题"
    temp_state.save_world(world)
    history.manual_commit("changed")

    def boom() -> None:
        raise OSError("simulated manifest failure")

    monkeypatch.setattr(temp_state, "touch_manifest", boom)
    result = history.restore(base.sha, branch_name="feature/keep")

    assert result.branch == "feature/keep"
    assert history.current_branch() == "feature/keep"
    assert temp_state.load_world().meta.title == original_title
    assert any(
        branch.name == "feature/keep"
        for branch in history.list_branches()
    )


def test_restore_removes_precreated_branch_on_failure(
    temp_state: StateManager,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """M7：先建分支再写树；写树失败时应清理新分支。"""
    history = _history(temp_state)
    history.ensure_repo()
    base = history.overview().commits[-1]

    def boom(*_args: object, **_kwargs: object) -> None:
        raise OSError("simulated tree failure")

    monkeypatch.setattr(temp_state, "replace_story_tree", boom)
    with pytest.raises(OSError, match="simulated"):
        history.restore(base.sha, branch_name="feature/fail")
    assert all(
        branch.name != "feature/fail" for branch in history.list_branches()
    )


async def test_branch_api_supports_slash_names(
    temp_state: StateManager,
) -> None:
    """B4：含 `/` 的分支必须能通过 switch / delete 路由操作。"""
    services = build_services(
        state=temp_state,
        gateway=FakeGateway({}),
    )
    services.history.ensure_repo()
    base = services.history.overview().commits[-1]
    app = create_app()
    app.state.services = services

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        created = await client.post(
            "/api/history/branches",
            json={"name": "feature/x", "from_commit": base.sha},
        )
        assert created.status_code == 200, created.text

        switched = await client.post(
            "/api/history/branches/feature/x/switch"
        )
        assert switched.status_code == 200, switched.text
        assert switched.json()["branch"] == "feature/x"

        back = await client.post("/api/history/branches/main/switch")
        assert back.status_code == 200, back.text

        deleted = await client.request(
            "DELETE",
            "/api/history/branches/feature/x",
            json={"force": True},
        )
        assert deleted.status_code == 200, deleted.text
        overview = (await client.get("/api/history")).json()
        assert "feature/x" not in {
            branch["name"] for branch in overview["branches"]
        }

        invalid = await client.post(
            "/api/history/branches",
            json={"name": "a.", "from_commit": base.sha},
        )
        assert invalid.status_code == 422, invalid.text


def test_git_unavailable_degrades(tmp_path: Path) -> None:
    state = StateManager(tmp_path / "data")
    state.ensure_dirs()
    history = _history(state, git_enabled=False)

    assert history.ensure_repo() is False
    assert history.overview().git_available is False
    with pytest.raises(HistoryUnavailableError):
        history.manual_commit("nope")
