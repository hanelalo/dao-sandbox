"""只读使用手册接口：提供 docs/tutorial/ 下的教程文档与实机截图。"""

from __future__ import annotations

import mimetypes
import re
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from app.schemas.common import StrictModel

router = APIRouter(prefix="/api/tutorial", tags=["tutorial"])

TUTORIAL_DIR = Path(__file__).resolve().parents[3] / "docs" / "tutorial"
IMAGES_DIR = TUTORIAL_DIR / "images"

_DOC_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_IMAGE_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+\.(png|jpe?g|webp)$")
_H1_RE = re.compile(r"^#\s+(.+)$", re.MULTILINE)


class TutorialDocMeta(StrictModel):
    id: str
    filename: str
    title: str
    group: str
    order: int


class TutorialDocDetail(TutorialDocMeta):
    markdown: str
    prev_id: str | None = None
    next_id: str | None = None


def _group_for_doc(doc_id: str) -> str:
    if doc_id == "README":
        return "总览"
    if doc_id.startswith(("01", "02")):
        return "入门篇"
    if doc_id.startswith(("03", "04")):
        return "进阶篇"
    if doc_id.startswith(("05", "06")):
        return "精通篇"
    if doc_id.startswith("07"):
        return "专家篇"
    return "指南"


def _extract_title(markdown: str, fallback: str) -> str:
    match = _H1_RE.search(markdown)
    if match:
        return match.group(1).strip()
    return fallback


def _collect_docs() -> list[tuple[TutorialDocMeta, Path]]:
    if not TUTORIAL_DIR.is_dir():
        return []
    files = sorted(
        (p for p in TUTORIAL_DIR.iterdir() if p.is_file() and p.suffix == ".md"),
        key=lambda p: (0 if p.name == "README.md" else 1, p.name),
    )
    items: list[tuple[TutorialDocMeta, Path]] = []
    for idx, path in enumerate(files):
        doc_id = path.stem
        text = path.read_text(encoding="utf-8")
        meta = TutorialDocMeta(
            id=doc_id,
            filename=path.name,
            title=_extract_title(text, doc_id),
            group=_group_for_doc(doc_id),
            order=idx,
        )
        items.append((meta, path))
    return items


@router.get("/docs", response_model=list[TutorialDocMeta])
def list_tutorial_docs() -> list[TutorialDocMeta]:
    return [meta for meta, _ in _collect_docs()]


@router.get("/docs/{doc_id}", response_model=TutorialDocDetail)
def get_tutorial_doc(doc_id: str) -> TutorialDocDetail:
    normalized = doc_id[:-3] if doc_id.endswith(".md") else doc_id
    if not _DOC_ID_RE.fullmatch(normalized):
        raise HTTPException(status_code=400, detail="非法的教程文档 ID")

    docs = _collect_docs()
    for idx, (meta, path) in enumerate(docs):
        if meta.id != normalized:
            continue
        resolved_dir = TUTORIAL_DIR.resolve()
        resolved_path = path.resolve()
        if resolved_path.parent != resolved_dir or not resolved_path.is_file():
            raise HTTPException(status_code=400, detail="非法的教程文档路径")
        prev_id = docs[idx - 1][0].id if idx > 0 else None
        next_id = docs[idx + 1][0].id if idx + 1 < len(docs) else None
        return TutorialDocDetail(
            **meta.model_dump(),
            markdown=resolved_path.read_text(encoding="utf-8"),
            prev_id=prev_id,
            next_id=next_id,
        )

    raise HTTPException(status_code=404, detail=f"未找到教程文档：{normalized}")


@router.get("/images/{image_name}")
def get_tutorial_image(image_name: str) -> FileResponse:
    if (
        ".." in image_name
        or "/" in image_name
        or "\\" in image_name
        or not _IMAGE_NAME_RE.fullmatch(image_name)
    ):
        raise HTTPException(status_code=400, detail="非法的教程图片文件名")

    if not IMAGES_DIR.is_dir():
        raise HTTPException(status_code=404, detail="教程图片目录不存在")

    resolved_dir = IMAGES_DIR.resolve()
    target = (resolved_dir / image_name).resolve()
    if target.parent != resolved_dir or not target.is_file():
        raise HTTPException(status_code=404, detail=f"未找到教程图片：{image_name}")

    media_type, _ = mimetypes.guess_type(target.name)
    return FileResponse(
        path=target,
        media_type=media_type or "application/octet-stream",
        headers={"Cache-Control": "public, max-age=3600"},
    )
