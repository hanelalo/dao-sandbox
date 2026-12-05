"""剧本 / 世界观模板 Schema。"""

from __future__ import annotations

from datetime import UTC, datetime

from pydantic import Field

from app.schemas.common import NonEmptyStr, StrictModel, TemplateId


class TemplateManifest(StrictModel):
    id: TemplateId
    name: NonEmptyStr = Field(max_length=80)
    description: str = Field(default="", max_length=500)
    schema_version: NonEmptyStr
    source_app_version: NonEmptyStr
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC)
    )
    tags: list[NonEmptyStr] = Field(default_factory=list, max_length=10)
    builtin: bool = False


class TemplateSummary(StrictModel):
    id: TemplateId
    name: NonEmptyStr
    description: str = ""
    schema_version: NonEmptyStr
    source_app_version: NonEmptyStr
    created_at: datetime
    tags: list[NonEmptyStr] = Field(default_factory=list)
    builtin: bool = False
    character_count: int = 0
    scene_count: int = 0


class TemplateDetail(StrictModel):
    manifest: TemplateManifest
    world_title: str = ""
    world_tone: str = ""
    character_count: int = 0
    scene_count: int = 0
    has_timeline: bool = False
    has_lorebook: bool = False


class TemplateCreateRequest(StrictModel):
    id: TemplateId
    name: NonEmptyStr = Field(max_length=80)
    description: str = Field(default="", max_length=500)
    include_history: bool = False
    overwrite: bool = False
    tags: list[NonEmptyStr] = Field(default_factory=list, max_length=10)


class TemplateActivateRequest(StrictModel):
    confirm: bool = False
