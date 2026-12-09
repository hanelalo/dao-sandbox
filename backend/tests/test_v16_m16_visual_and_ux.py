"""V1.6 Milestone 16（角色视觉辨识度、头像安全与交互契约）测试。"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from app.core.avatar_utils import AVATAR_MAX_BYTES
from app.core.state_manager import StateManager
from app.main import create_app
from app.schemas.api import CharacterPatch, CreateCharacterRequest
from app.schemas.character import Character, CharacterVisual
from app.schemas.scene import Scene
from app.services.errors import InvalidOperationError, TemplateError
from app.services.guards import validate_character_visible_fields
from app.services.runtime import build_services
from tests.fakes import FakeGateway

_PNG_HEADER = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDRfake_png_payload"
_JPEG_HEADER = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01fake_jpeg_payload"
_WEBP_HEADER = b"RIFF\x24\x00\x00\x00WEBPVP8 fake_webp_payload"


def _client_for(state: StateManager) -> httpx.AsyncClient:
    app = create_app()
    app.state.services = build_services(state=state, gateway=FakeGateway({}))
    transport = httpx.ASGITransport(app=app)
    return httpx.AsyncClient(transport=transport, base_url="http://test")


def test_visual_schema_validation_and_forge_prevention(
    characters: dict[str, Character],
) -> None:
    lin = characters["char_lin"]
    valid = Character.model_validate(
        {
            **lin.model_dump(mode="python"),
            "visual": {
                "accent_color": "jade",
                "seal_text": "渊",
                "avatar_file": "char_lin.png",
            },
        }
    )
    assert valid.visual is not None
    assert valid.visual.accent_color == "jade"
    assert valid.visual.seal_text == "渊"
    assert valid.visual.avatar_file == "char_lin.png"

    # 空白 seal_text 自动归一化为 None
    blank_seal = CharacterVisual(accent_color="gold", seal_text="   ")
    assert blank_seal.seal_text is None

    # 非法色标 / 超长印章 / 路径穿越 / SVG / 他人头像均被拒绝
    with pytest.raises(ValidationError):
        CharacterVisual(accent_color="neon_pink")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        CharacterVisual(seal_text="三个字")
    with pytest.raises(ValidationError):
        CharacterVisual(avatar_file="../char_lin.png")
    with pytest.raises(ValidationError):
        CharacterVisual(avatar_file="char_lin.svg")
    with pytest.raises(ValidationError):
        Character.model_validate(
            {
                **lin.model_dump(mode="python"),
                "visual": {"avatar_file": "char_zhao.png"},
            }
        )

    # CreateCharacterRequest / CharacterPatch 禁止提交 avatar_file（extra="forbid"）
    with pytest.raises(ValidationError):
        CreateCharacterRequest.model_validate(
            {
                "location": "青石镇",
                "immutable_core": lin.immutable_core.model_dump(),
                "evolving_profile": lin.evolving_profile.model_dump(),
                "cognitive_card": lin.cognitive_card.model_dump(),
                "visual": {
                    "accent_color": "gold",
                    "avatar_file": "char_lin.png",
                },
            }
        )
    with pytest.raises(ValidationError):
        CharacterPatch.model_validate(
            {"visual": {"avatar_file": "char_lin.png"}}
        )


def test_character_patch_preserves_avatar_file_on_visual_edit(
    characters: dict[str, Character],
) -> None:
    lin = characters["char_lin"].model_copy(
        update={
            "visual": CharacterVisual(
                accent_color="gold",
                seal_text="林",
                avatar_file="char_lin.png",
            )
        }
    )
    # 改色标与印章，保留 avatar_file
    updated = CharacterPatch.model_validate(
        {"visual": {"accent_color": "indigo", "seal_text": "剑"}}
    ).apply(lin)
    assert updated.visual is not None
    assert updated.visual.accent_color == "indigo"
    assert updated.visual.seal_text == "剑"
    assert updated.visual.avatar_file == "char_lin.png"

    # 清空色标为自动，仍保留 avatar_file
    reset_color = CharacterPatch.model_validate(
        {"visual": {"accent_color": None}}
    ).apply(updated)
    assert reset_color.visual is not None
    assert reset_color.visual.accent_color is None
    assert reset_color.visual.seal_text == "剑"
    assert reset_color.visual.avatar_file == "char_lin.png"


@pytest.mark.asyncio
async def test_avatar_upload_get_replace_delete_and_security_rejections(
    temp_state: StateManager,
) -> None:
    async with _client_for(temp_state) as client:
        # 未设置头像返回 404
        r_empty = await client.get("/api/characters/char_lin/avatar")
        assert r_empty.status_code == 404

        # 上传合法 PNG
        r_png = await client.post(
            "/api/characters/char_lin/avatar",
            files={"file": ("avatar.png", _PNG_HEADER, "image/png")},
        )
        assert r_png.status_code == 200, r_png.text
        char_png = r_png.json()
        assert char_png["visual"]["avatar_file"] == "char_lin.png"
        assert (temp_state.avatars_dir / "char_lin.png").is_file()

        r_get_png = await client.get("/api/characters/char_lin/avatar")
        assert r_get_png.status_code == 200
        assert r_get_png.headers["content-type"] == "image/png"
        assert r_get_png.headers["cache-control"] == "no-cache"
        assert r_get_png.content == _PNG_HEADER

        # PATCH visual 不丢失 avatar_file
        r_patch = await client.patch(
            "/api/characters/char_lin",
            json={"visual": {"accent_color": "cinnabar", "seal_text": "渊"}},
        )
        assert r_patch.status_code == 200, r_patch.text
        assert r_patch.json()["visual"] == {
            "accent_color": "cinnabar",
            "seal_text": "渊",
            "avatar_file": "char_lin.png",
        }

        # 改传 JPEG 原子替换旧 .png 文件
        r_jpg = await client.post(
            "/api/characters/char_lin/avatar",
            files={"file": ("photo.jpg", _JPEG_HEADER, "image/jpeg")},
        )
        assert r_jpg.status_code == 200
        assert r_jpg.json()["visual"]["avatar_file"] == "char_lin.jpg"
        assert not (temp_state.avatars_dir / "char_lin.png").exists()
        assert (temp_state.avatars_dir / "char_lin.jpg").is_file()
        r_get_jpg = await client.get("/api/characters/char_lin/avatar")
        assert r_get_jpg.headers["content-type"] == "image/jpeg"
        assert r_get_jpg.content == _JPEG_HEADER

        # 改传 WebP
        r_webp = await client.post(
            "/api/characters/char_lin/avatar",
            files={"file": ("portrait.webp", _WEBP_HEADER, "image/webp")},
        )
        assert r_webp.status_code == 200
        assert r_webp.json()["visual"]["avatar_file"] == "char_lin.webp"
        assert not (temp_state.avatars_dir / "char_lin.jpg").exists()
        r_get_webp = await client.get("/api/characters/char_lin/avatar")
        assert r_get_webp.headers["content-type"] == "image/webp"

        # 安全拦截：SVG / 伪装扩展名 / 超 512KB / 空文件 / 不存在角色
        r_svg = await client.post(
            "/api/characters/char_lin/avatar",
            files={
                "file": (
                    "evil.svg",
                    b'<svg xmlns="http://www.w3.org/2000/svg"></svg>',
                    "image/svg+xml",
                )
            },
        )
        assert r_svg.status_code == 422

        r_fake_png = await client.post(
            "/api/characters/char_lin/avatar",
            files={"file": ("fake.png", b"not_a_real_png", "image/png")},
        )
        assert r_fake_png.status_code == 422

        r_big = await client.post(
            "/api/characters/char_lin/avatar",
            files={
                "file": (
                    "huge.png",
                    _PNG_HEADER + b"x" * AVATAR_MAX_BYTES,
                    "image/png",
                )
            },
        )
        assert r_big.status_code == 422

        r_missing = await client.post(
            "/api/characters/char_missing/avatar",
            files={"file": ("a.png", _PNG_HEADER, "image/png")},
        )
        assert r_missing.status_code == 404

        # 删除头像保留色标与印章，清理磁盘文件
        r_del = await client.delete("/api/characters/char_lin/avatar")
        assert r_del.status_code == 200
        assert r_del.json()["visual"] == {
            "accent_color": "cinnabar",
            "seal_text": "渊",
            "avatar_file": None,
        }
        assert not (temp_state.avatars_dir / "char_lin.webp").exists()
        assert (await client.get("/api/characters/char_lin/avatar")).status_code == 404


@pytest.mark.asyncio
async def test_delete_character_removes_avatar_and_history_restore_recovers_it(
    temp_state: StateManager,
) -> None:
    services = build_services(state=temp_state, gateway=FakeGateway({}))
    services.history.ensure_repo()

    async with _client_for(temp_state) as client:
        r_up = await client.post(
            "/api/characters/char_su/avatar",
            files={"file": ("su.png", _PNG_HEADER, "image/png")},
        )
        assert r_up.status_code == 200
        avatar_path = temp_state.avatars_dir / "char_su.png"
        assert avatar_path.is_file()

        commits_before_delete = services.history.list_commits()
        assert commits_before_delete[0].operation == "update_avatar"
        restore_sha = commits_before_delete[0].sha

        r_del = await client.delete("/api/characters/char_su")
        assert r_del.status_code == 200
        assert not avatar_path.exists()

        # 时光机恢复到删角色前提交，角色 JSON 与本地头像同时还原
        services.history.restore(restore_sha)
        assert avatar_path.is_file()
        assert avatar_path.read_bytes() == _PNG_HEADER
        restored_su = temp_state.load_character("char_su")
        assert restored_su.visual is not None
        assert restored_su.visual.avatar_file == "char_su.png"


@pytest.mark.asyncio
async def test_template_roundtrip_and_zip_validation_with_avatars(
    temp_state: StateManager,
) -> None:
    services = build_services(state=temp_state, gateway=FakeGateway({}))
    services.history.ensure_repo()

    async with _client_for(temp_state) as client:
        r_up = await client.post(
            "/api/characters/char_lin/avatar",
            files={"file": ("lin.png", _PNG_HEADER, "image/png")},
        )
        assert r_up.status_code == 200

        r_save = await client.post(
            "/api/templates",
            json={
                "id": "with_avatar",
                "name": "含头像剧本",
                "description": "验证头像随模板导出导入激活",
                "include_history": False,
            },
        )
        assert r_save.status_code == 200, r_save.text

        r_export = await client.get("/api/templates/with_avatar/export")
        assert r_export.status_code == 200
        zip_bytes = r_export.content

        # 验证 zip 内包含头像文件
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as archive:
            names = set(archive.namelist())
            assert "with_avatar/assets/avatars/char_lin.png" in names

        # 清除当前头像后激活模板，应恢复头像
        await client.delete("/api/characters/char_lin/avatar")
        assert not (temp_state.avatars_dir / "char_lin.png").exists()
        r_act = await client.post(
            "/api/templates/with_avatar/activate",
            json={"confirm": True},
        )
        assert r_act.status_code == 200
        assert (temp_state.avatars_dir / "char_lin.png").is_file()
        assert (await client.get("/api/characters/char_lin/avatar")).status_code == 200

    # 恶意 zip：包含 SVG 或扩展名伪装必须被拦截
    buf_svg = io.BytesIO()
    with (
        zipfile.ZipFile(buf_svg, "w") as out,
        zipfile.ZipFile(io.BytesIO(zip_bytes)) as src,
    ):
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename.endswith("template.json"):
                data = data.replace(b'"with_avatar"', b'"bad_svg"')
            out.writestr(item.filename.replace("with_avatar/", "bad_svg/"), data)
        out.writestr("bad_svg/assets/avatars/char_lin.svg", b"<svg></svg>")
    with pytest.raises(TemplateError):
        services.templates.import_zip(buf_svg.getvalue())

    buf_disguised = io.BytesIO()
    with (
        zipfile.ZipFile(buf_disguised, "w") as out,
        zipfile.ZipFile(io.BytesIO(zip_bytes)) as src,
    ):
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename.endswith("template.json"):
                data = data.replace(b'"with_avatar"', b'"bad_magic"')
            if item.filename.endswith("char_lin.png"):
                data = _JPEG_HEADER
            out.writestr(item.filename.replace("with_avatar/", "bad_magic/"), data)
    with pytest.raises(TemplateError):
        services.templates.import_zip(buf_disguised.getvalue())


def test_seal_text_checked_by_secret_isolation_guard(
    temp_state: StateManager,
    scene: Scene,
    characters: dict[str, Character],
) -> None:
    services = build_services(state=temp_state, gateway=FakeGateway({}))
    scene.secret_keywords.append("蛊阵")
    temp_state.save_scene(scene)
    world = temp_state.load_world()
    lin = characters["char_lin"].model_copy(
        update={"visual": CharacterVisual(seal_text="蛊阵")}
    )
    with pytest.raises(InvalidOperationError):
        validate_character_visible_fields(
            services.context,
            temp_state,
            world,
            lin,
        )


def test_all_builtin_fixtures_load_without_visual_field() -> None:
    fixtures_root = Path(__file__).resolve().parents[1] / "fixtures"
    for template_dir in sorted(fixtures_root.iterdir()):
        if not template_dir.is_dir():
            continue
        char_dir = template_dir / "characters"
        assert char_dir.is_dir()
        for path in sorted(char_dir.glob("char_*.json")):
            char = Character.model_validate_json(path.read_text(encoding="utf-8"))
            assert char.visual is None or isinstance(char.visual, CharacterVisual)


def test_builtin_template_service_supports_empty_story_without_assets(
    temp_state: StateManager,
) -> None:
    tree: dict[str, Any] = temp_state.story_tree()
    assert "world.json" in tree
    assert not any(key.startswith("assets/") for key in tree)
