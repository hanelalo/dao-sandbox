"""Prompt 热更新面板 Schema。"""

from __future__ import annotations

from datetime import datetime

from pydantic import Field

from app.schemas.common import NonEmptyStr, StrictModel


class PromptInfo(StrictModel):
    name: NonEmptyStr
    label: NonEmptyStr
    description: str = ""
    is_override: bool = False
    updated_at: datetime | None = None


class PromptDetail(StrictModel):
    name: NonEmptyStr
    label: NonEmptyStr
    description: str = ""
    default_text: str
    override_text: str | None = None
    effective_text: str
    variables: list[str] = Field(default_factory=list)
    forbidden_variables: list[str] = Field(default_factory=list)
    required_tokens: list[str] = Field(default_factory=list)
    is_override: bool = False
    updated_at: datetime | None = None
    warnings: list[str] = Field(default_factory=list)


class PromptSaveRequest(StrictModel):
    content: NonEmptyStr


class PromptPreviewRequest(StrictModel):
    content: str | None = None


class PromptPreviewResult(StrictModel):
    rendered: str
    warnings: list[str] = Field(default_factory=list)
    variables: list[str] = Field(default_factory=list)
