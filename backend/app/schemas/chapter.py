"""章节库元数据、正文与字数统计。"""

from __future__ import annotations

import re
from datetime import UTC, datetime

from pydantic import Field, model_validator

from app.schemas.common import (
    ArcId,
    ChapterId,
    NonEmptyStr,
    PovId,
    SceneId,
    StrictModel,
)

_FENCED_CODE_RE = re.compile(r"^```[^\n]*$|^~~~[^\n]*$", re.MULTILINE)
_LINK_RE = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_INLINE_CODE_RE = re.compile(r"`([^`]*)`")
_HEADING_PREFIX_RE = re.compile(r"^[ \t]{0,3}#{1,6}[ \t]+", re.MULTILINE)
_BLOCKQUOTE_RE = re.compile(r"^[ \t]{0,3}>[ \t]?", re.MULTILINE)
_HR_RE = re.compile(r"^[ \t]*(?:[-*_][ \t]*){3,}$", re.MULTILINE)
_LIST_MARKER_RE = re.compile(
    r"^[ \t]{0,3}(?:[-*+]|\d+[.)])[ \t]+",
    re.MULTILINE,
)
_DECORATION_RE = re.compile(r"[*_~]+")
_CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf]")
_LATIN_WORD_RE = re.compile(r"[A-Za-z0-9]+(?:['’-][A-Za-z0-9]+)*")


def count_chapter_words(markdown: str) -> int:
    """确定性字数统计：汉字按字计 + 连续拉丁/数字词按词计，忽略 Markdown 标记。"""
    if not markdown.strip():
        return 0
    cleaned = _FENCED_CODE_RE.sub("", markdown)
    cleaned = _LINK_RE.sub(r"\1", cleaned)
    cleaned = _INLINE_CODE_RE.sub(r"\1", cleaned)
    cleaned = _HR_RE.sub("", cleaned)
    cleaned = _HEADING_PREFIX_RE.sub("", cleaned)
    cleaned = _BLOCKQUOTE_RE.sub("", cleaned)
    cleaned = _LIST_MARKER_RE.sub("", cleaned)
    cleaned = _DECORATION_RE.sub("", cleaned)
    cjk_count = len(_CJK_CHAR_RE.findall(cleaned))
    latin_count = len(_LATIN_WORD_RE.findall(cleaned))
    return cjk_count + latin_count


def extract_chapter_title(markdown: str, fallback: str) -> str:
    """从章节首段提取一级标题；缺失时回退到给定默认值。"""
    for raw_line in markdown.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("#"):
            title = line.lstrip("#").strip()
            if title:
                return title[:120]
        break
    return fallback[:120] if fallback else "未命名章节"


class ChapterMeta(StrictModel):
    """持久化章节元数据条目。"""

    chapter_id: ChapterId
    title: NonEmptyStr = Field(max_length=120)
    scene_ids: list[SceneId] = Field(default_factory=list)
    arc_id: ArcId | None = None
    pov_char_id: PovId = "omniscient"
    style_instruction: str = Field(default="", max_length=500)
    previous_chapter_id: ChapterId | None = None
    word_count: int = Field(default=0, ge=0)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ChapterDetail(ChapterMeta):
    """单章详情（含 Markdown 正文）。"""

    markdown: str


class ChapterIndex(StrictModel):
    """`chapters/index.json` 元数据索引。"""

    chapters: list[ChapterMeta] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_unique_ids(self) -> ChapterIndex:
        ids = [item.chapter_id for item in self.chapters]
        if len(ids) != len(set(ids)):
            raise ValueError("chapters/index.json 中存在重复的 chapter_id")
        return self


class ChapterPatch(StrictModel):
    """在线精修章节标题或正文。"""

    title: NonEmptyStr | None = Field(default=None, max_length=120)
    markdown: str | None = None


class DeleteChapterResponse(StrictModel):
    deleted: bool = True
    chapter_id: ChapterId
