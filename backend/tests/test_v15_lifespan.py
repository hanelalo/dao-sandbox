"""V1.5 启动自检：lifespan 必须创建目录、manifest 与数据 Git 仓库。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app.config import APP_VERSION
from app.core.state_manager import StateManager
from app.services.runtime import build_services
from tests.fakes import FakeGateway


def test_lifespan_bootstraps_runtime_state(
    temp_state: StateManager,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    services = build_services(
        state=temp_state,
        gateway=FakeGateway({}),
    )
    monkeypatch.setattr(main_module, "build_services", lambda: services)

    app = main_module.create_app()
    with TestClient(app) as client:
        response = client.get("/api/health")
        assert response.status_code == 200
        assert response.json()["version"] == APP_VERSION

    assert temp_state.characters_dir.is_dir()
    assert temp_state.prompts_dir.is_dir()
    assert temp_state.manifest_path.is_file()
    assert (temp_state.data_dir / ".git").is_dir()
    assert services.gateway.closed is True


def test_lifespan_seeds_truly_empty_data_dir(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """F5：全新空目录启动时必须从 fixtures/initial 播种。"""
    fresh = StateManager(tmp_path / "fresh")
    services = build_services(
        state=fresh,
        gateway=FakeGateway({}),
    )
    monkeypatch.setattr(main_module, "build_services", lambda: services)

    app = main_module.create_app()
    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200

    assert fresh.world_path.is_file()
    assert fresh.character_path("char_lin").is_file()
    assert fresh.manifest_path.is_file()
    assert (fresh.data_dir / ".git").is_dir()
    assert services.gateway.closed is True
