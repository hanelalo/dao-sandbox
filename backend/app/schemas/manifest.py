"""数据仓库版本清单（data/manifest.json）。"""

from __future__ import annotations

from datetime import UTC, datetime

from pydantic import Field, field_validator

from app.schemas.common import SCHEMA_VERSION_RE, StrictModel


class DataManifest(StrictModel):
    """故事数据的 schema / app 版本与创建更新时间。

    - `schema_version`：结构性数据契约版本；模板导入时不得高于当前版本。
    - `app_version`：写入该存档的应用版本，仅用于排查。
    """

    schema_version: str = Field(min_length=1)
    app_version: str = Field(min_length=1)
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC)
    )
    updated_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC)
    )
    revision: int = Field(default=1, ge=1)
    migration_notes: list[str] = Field(default_factory=list)

    @field_validator("schema_version")
    @classmethod
    def _schema_version_shape(cls, value: str) -> str:
        if not SCHEMA_VERSION_RE.fullmatch(value):
            raise ValueError("schema_version 必须形如 1.5.0")
        return value


def parse_version(value: str) -> tuple[int, int, int]:
    """把 `X.Y.Z` 解析为元组；非法格式抛 ValueError。"""
    if not SCHEMA_VERSION_RE.fullmatch(value):
        raise ValueError(f"非法版本号：{value!r}")
    major, minor, patch = value.split(".")
    return int(major), int(minor), int(patch)
