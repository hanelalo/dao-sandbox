"""V1.5 Prompt 热更新：元数据、校验、覆盖优先、历史与 API。"""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from app.core.context_builder import ContextBuilder
from app.core.state_manager import StateManager
from app.main import create_app
from app.schemas.character import EvolvingProfile, ImmutableCore
from app.services.errors import InvalidOperationError, ResourceNotFoundError
from app.services.prompt_service import PromptService
from app.services.runtime import build_services
from tests.fakes import FakeGateway


def _service(tmp_path: Path) -> tuple[PromptService, ContextBuilder, StateManager]:
    state = StateManager(tmp_path / "data")
    state.ensure_dirs()
    context = ContextBuilder(override_dir=state.prompts_dir)
    return PromptService(state=state, context=context), context, state


def test_metadata_covers_every_default_template() -> None:
    context = ContextBuilder()
    metadata = json.loads(
        (context.prompts_dir / "prompts.json").read_text(encoding="utf-8")
    )
    templates = {path.name for path in context.prompts_dir.glob("*.j2")}
    assert templates == set(metadata)
    for info in metadata.values():
        assert info["label"]
        assert isinstance(info["variables"], list)
        assert isinstance(info["forbidden_variables"], list)
        assert isinstance(info["required_tokens"], list)


def test_all_default_templates_pass_validation(tmp_path: Path) -> None:
    service, _context, _state = _service(tmp_path)
    for info in service.list_prompts():
        content = service.detail(info.name).default_text
        service.validate(info.name, content)


def test_override_takes_precedence_and_restore_default(tmp_path: Path) -> None:
    service, context, state = _service(tmp_path)
    detail = service.detail("character_system.j2")
    marker = "\n【热更新标记】\n"
    saved = service.save_override(
        "character_system.j2",
        detail.default_text + marker,
    )

    assert saved.is_override is True
    assert (state.prompts_dir / "character_system.j2").is_file()
    rendered = context.render(
        "character_system.j2",
        tone="冷峻",
        core=ImmutableCore(
            name="林渊",
            origin="散修",
            core_obsession="活下去",
        ),
        profile=EvolvingProfile(
            identity="游侠",
            temperament="谨慎",
            abilities=[],
            traits=[],
        ),
    )
    assert "热更新标记" in rendered

    restored = service.restore_default("character_system.j2")
    assert restored.is_override is False
    assert not (state.prompts_dir / "character_system.j2").exists()
    assert state.list_prompt_history("character_system.j2")


def test_invalid_overrides_are_rejected(tmp_path: Path) -> None:
    service, _context, _state = _service(tmp_path)
    default = service.detail("character_system.j2").default_text

    with pytest.raises(InvalidOperationError, match="语法错误"):
        service.save_override("character_system.j2", "{% if %}")
    with pytest.raises(InvalidOperationError, match="未在白名单"):
        service.save_override(
            "character_system.j2",
            default + "\n{{ unknown_variable }}\n",
        )
    with pytest.raises(InvalidOperationError, match="隐藏变量"):
        service.save_override(
            "character_system.j2",
            default + "\n{{ hidden_truth }}\n",
        )
    with pytest.raises(InvalidOperationError, match="必需字段"):
        service.save_override("character_system.j2", "只有文字，没有协议字段")

    with pytest.raises(ResourceNotFoundError):
        service.detail("not_a_template.j2")
    with pytest.raises(InvalidOperationError):
        service.save_override("bad-name", "x")


def test_preview_reports_warnings_for_unknown_variables(
    tmp_path: Path,
) -> None:
    service, _context, _state = _service(tmp_path)
    good = service.preview(
        "character_system.j2",
        service.detail("character_system.j2").default_text,
    )
    assert "林渊" not in good.rendered
    assert "示样角色" in good.rendered
    assert good.warnings == []

    invalid = service.preview("character_system.j2", "{% if %}")
    assert invalid.warnings
    assert invalid.rendered == ""

    extra = service.preview(
        "character_system.j2",
        "{{ tone }} {{ mystery_variable }}",
    )
    assert any("mystery_variable" in warning for warning in extra.warnings)


async def test_prompt_api(tmp_path: Path) -> None:
    state = StateManager(tmp_path / "data")
    services = build_services(state=state, gateway=FakeGateway({}))
    app = create_app()
    app.state.services = services

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        listing = await client.get("/api/prompts")
        assert listing.status_code == 200
        assert len(listing.json()) == 13

        detail = await client.get("/api/prompts/character_system.j2")
        assert detail.status_code == 200
        default_text = detail.json()["default_text"]

        saved = await client.put(
            "/api/prompts/character_system.j2",
            json={"content": default_text + "\n【API 覆盖】\n"},
        )
        assert saved.status_code == 200
        assert saved.json()["is_override"] is True

        preview = await client.post(
            "/api/prompts/character_system.j2/preview",
            json={"content": default_text + "\n{{ tone }}\n"},
        )
        assert preview.status_code == 200
        assert "冷峻写实" in preview.json()["rendered"]

        restored = await client.delete(
            "/api/prompts/character_system.j2"
        )
        assert restored.status_code == 200
        assert restored.json()["is_override"] is False

        bad = await client.put(
            "/api/prompts/character_system.j2",
            json={"content": "{% if %}"},
        )
        assert bad.status_code == 422
