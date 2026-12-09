"""角色本地头像校验工具：魔数识别、大小限制与路径安全。"""

from __future__ import annotations

import re

AVATAR_MAX_BYTES = 512 * 1024
AVATAR_FILE_RE = re.compile(r"^char_[A-Za-z0-9_]+\.(png|jpg|webp)$")
AVATAR_EXT_TO_MEDIA: dict[str, str] = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "webp": "image/webp",
}


def detect_avatar_format(payload: bytes) -> tuple[str, str]:
    """仅凭文件头魔数识别 PNG / JPEG / WebP，拒绝空文件、超限及 SVG/HTML。"""
    if len(payload) == 0:
        raise ValueError("头像文件不能为空")
    if len(payload) > AVATAR_MAX_BYTES:
        raise ValueError("头像文件不能超过 512 KB")
    if payload.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png", AVATAR_EXT_TO_MEDIA["png"]
    if payload.startswith(b"\xff\xd8\xff"):
        return "jpg", AVATAR_EXT_TO_MEDIA["jpg"]
    if len(payload) >= 12 and payload[:4] == b"RIFF" and payload[8:12] == b"WEBP":
        return "webp", AVATAR_EXT_TO_MEDIA["webp"]
    raise ValueError("头像仅支持 PNG、JPEG、WebP 格式，禁止 SVG 或其他文件类型")


def validate_avatar_filename_and_bytes(
    filename: str,
    payload: bytes,
) -> tuple[str, str]:
    """校验头像文件名与真实魔数一致，防止伪造扩展名或路径穿越。"""
    if not AVATAR_FILE_RE.fullmatch(filename):
        raise ValueError(f"非法头像文件名：{filename!r}")
    ext, media_type = detect_avatar_format(payload)
    declared_ext = filename.rsplit(".", 1)[1]
    if declared_ext != ext:
        raise ValueError(
            f"头像文件扩展名与内容不符：声明 .{declared_ext}，实际为 .{ext}"
        )
    return ext, media_type
