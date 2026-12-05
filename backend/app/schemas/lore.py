"""轻量级 Lorebook：关键词触发的世界观词条。"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, model_validator

from app.schemas.common import LoreId, NonEmptyStr, StrictModel

LoreVisibility = Literal["public", "referee_only"]

LoreContent = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=4000),
]


class LoreEntry(StrictModel):
    """一条世界观词条。

    `public` 词条可进入角色上下文（写入时走公开传闻同级安检）；
    `referee_only` 只进入裁判 / 作者侧 Prompt，绝不进入角色上下文。
    """

    id: LoreId
    title: NonEmptyStr
    keywords: list[NonEmptyStr] = Field(min_length=1, max_length=20)
    content: LoreContent
    priority: int = Field(default=0, ge=-100, le=100)
    enabled: bool = True
    visibility: LoreVisibility = "public"
    tags: list[NonEmptyStr] = Field(default_factory=list, max_length=20)
    created_day: int | None = Field(default=None, ge=1)
    updated_at: datetime | None = None

    @model_validator(mode="after")
    def _unique_keywords(self) -> LoreEntry:
        lowered = [keyword.casefold() for keyword in self.keywords]
        if len(lowered) != len(set(lowered)):
            raise ValueError("keywords 中存在重复关键词（忽略大小写）")
        return self


class Lorebook(StrictModel):
    entries: list[LoreEntry] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique_ids(self) -> Lorebook:
        ids = [entry.id for entry in self.entries]
        if len(ids) != len(set(ids)):
            raise ValueError("lorebook 中存在重复 id")
        return self

    def by_id(self, entry_id: str) -> LoreEntry | None:
        for entry in self.entries:
            if entry.id == entry_id:
                return entry
        return None


class LoreEntryDraft(StrictModel):
    """新建/更新词条的请求体；新建时允许省略 id 由服务端生成。"""

    id: LoreId | None = None
    title: NonEmptyStr
    keywords: list[NonEmptyStr] = Field(min_length=1, max_length=20)
    content: LoreContent
    priority: int = Field(default=0, ge=-100, le=100)
    enabled: bool = True
    visibility: LoreVisibility = "public"
    tags: list[NonEmptyStr] = Field(default_factory=list, max_length=20)
    created_day: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _unique_keywords(self) -> LoreEntryDraft:
        lowered = [keyword.casefold() for keyword in self.keywords]
        if len(lowered) != len(set(lowered)):
            raise ValueError("keywords 中存在重复关键词（忽略大小写）")
        return self


class LorePreviewRequest(StrictModel):
    corpus: str | None = None
    scene_id: str | None = None
    character_id: str | None = None
    allow_referee_only: bool = False


class LorePreviewResult(StrictModel):
    entries: list[LoreEntry] = Field(default_factory=list)
    total_chars: int = 0
    truncated: bool = False
    corpus_chars: int = 0
