"""配置边界：模型名必填、数据目录解析。"""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from app.config import BACKEND_DIR, Settings


def test_model_names_are_required(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("STRONG_MODEL", raising=False)
    monkeypatch.delenv("FAST_MODEL", raising=False)

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_model_names_are_read_from_settings() -> None:
    settings = Settings(
        _env_file=None,
        strong_model="strong-model",
        fast_model="fast-model",
    )
    assert settings.strong_model == "strong-model"
    assert settings.fast_model == "fast-model"


def test_relative_data_dir_resolves_against_backend() -> None:
    settings = Settings(
        _env_file=None,
        strong_model="strong-model",
        fast_model="fast-model",
        data_dir=Path("data"),
    )
    assert settings.data_dir == (BACKEND_DIR / "data").resolve()
