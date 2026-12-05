"""V1.5 Usage：网关捕获、定价、聚合、裁剪与 API。"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from app.config import Settings
from app.core.llm_gateway import LLMGateway
from app.core.pricing_table import PricingTable
from app.core.state_manager import StateManager
from app.core.usage_tracker import UsageTracker
from app.main import create_app
from app.schemas.agent_io import CharacterActionOutput
from app.schemas.usage import UsageBucket
from app.services.runtime import build_services
from tests.fakes import FakeGateway

VALID_ACTION = (
    '{"thought": "先示弱。", "action_intent": "后退半步", '
    '"speech": "赵师兄先请。"}'
)
INVALID_ACTION = '{"thought": "", "action_intent": "后退", "speech": ""}'


class FakeCompletions:
    def __init__(self, responses: list[Any]) -> None:
        self.responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        return self.responses.pop(0)


class FakeClient:
    def __init__(self, responses: list[Any]) -> None:
        self.chat = SimpleNamespace(completions=FakeCompletions(responses))


def _response(content: str, *, tokens: int = 1000, cached: int = 400) -> Any:
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))],
        usage=SimpleNamespace(
            prompt_tokens=tokens,
            completion_tokens=100,
            total_tokens=tokens + 100,
            prompt_tokens_details=SimpleNamespace(cached_tokens=cached),
        ),
    )


def _settings() -> Settings:
    return Settings(
        _env_file=None,
        openai_api_key="test-key",
        openai_base_url="http://test.local/v1",
        strong_model="gpt-4o",
        fast_model="gpt-4o-mini",
    )


def _pricing_file(tmp_path: Path) -> Path:
    path = tmp_path / "pricing.json"
    path.write_text(
        json.dumps(
            {
                "currency": "USD",
                "models": {
                    "gpt-4o": {
                        "input_per_1m": 2.5,
                        "cached_input_per_1m": 1.25,
                        "output_per_1m": 10.0,
                    },
                    "gpt-4o-mini": {
                        "input_per_1m": 0.15,
                        "cached_input_per_1m": 0.075,
                        "output_per_1m": 0.6,
                    },
                },
            }
        ),
        encoding="utf-8",
    )
    return path


def _tracker(tmp_path: Path, pricing_file: Path | None = None) -> UsageTracker:
    state = StateManager(tmp_path / "data")
    pricing = PricingTable(pricing_file or _pricing_file(tmp_path))
    return UsageTracker(state=state, pricing=pricing)


def test_pricing_exact_prefix_and_unknown(tmp_path: Path) -> None:
    table = PricingTable(_pricing_file(tmp_path))

    assert table.resolve("gpt-4o") is not None
    assert table.resolve("gpt-4o-2024-08-06") is not None
    assert table.resolve("unknown-model") is None
    status, cost = table.cost(
        model="gpt-4o",
        prompt_tokens=1000,
        cached_tokens=400,
        completion_tokens=100,
    )
    assert status == "configured"
    assert cost == pytest.approx(0.003)
    assert table.cost(
        model="unknown-model",
        prompt_tokens=10,
        cached_tokens=0,
        completion_tokens=1,
    ) == ("unconfigured", None)


async def test_gateway_records_usage_with_cache_and_cost(tmp_path: Path) -> None:
    tracker = _tracker(tmp_path)
    client = FakeClient([_response(VALID_ACTION)])
    gateway = LLMGateway(
        settings=_settings(),
        client=client,
        usage_tracker=tracker,
    )
    handle = tracker.start_operation("char_act", scene_id="scene_x")
    await gateway.complete_structured(
        [{"role": "user", "content": "行动。"}],
        CharacterActionOutput,
        operation="char_act",
        scene_id="scene_x",
        character_id="char_lin",
    )
    summary = await tracker.finish_operation(handle)

    assert summary.calls == 1
    assert summary.prompt_tokens == 1000
    assert summary.completion_tokens == 100
    assert summary.total_tokens == 1100
    assert summary.cached_tokens == 400
    assert summary.cache_hit_rate == pytest.approx(0.4)
    assert summary.cost_usd == pytest.approx(0.003)
    assert summary.by_operation["char_act"].calls == 1
    assert tracker.ledger.recent[0].scene_id == "scene_x"
    assert tracker.ledger.recent[0].character_id == "char_lin"
    assert tracker.ledger.recent[0].pricing_status == "configured"
    assert (tmp_path / "data" / "usage.json").is_file()


async def test_validation_retries_are_recorded_individually(
    tmp_path: Path,
) -> None:
    tracker = _tracker(tmp_path)
    client = FakeClient(
        [_response(INVALID_ACTION), _response(VALID_ACTION, cached=0)]
    )
    gateway = LLMGateway(
        settings=_settings(),
        client=client,
        usage_tracker=tracker,
    )
    handle = tracker.start_operation("char_act", scene_id="scene_x")
    await gateway.complete_structured(
        [{"role": "user", "content": "行动。"}],
        CharacterActionOutput,
        operation="char_act",
    )
    await tracker.finish_operation(handle)

    assert tracker.ledger.totals.calls == 2
    recent = list(reversed(tracker.ledger.recent))
    assert [record.validation_attempt for record in recent] == [1, 2]
    assert [record.call_index for record in recent] == [1, 2]


async def test_missing_usage_is_not_estimated(tmp_path: Path) -> None:
    tracker = _tracker(tmp_path)
    response = SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(content=VALID_ACTION)
            )
        ]
    )
    gateway = LLMGateway(
        settings=_settings(),
        client=FakeClient([response]),
        usage_tracker=tracker,
    )
    handle = tracker.start_operation("char_act")
    await gateway.complete_structured(
        [{"role": "user", "content": "行动。"}],
        CharacterActionOutput,
        operation="char_act",
    )
    summary = await tracker.finish_operation(handle)

    record = tracker.ledger.recent[0]
    assert summary.calls == 1
    assert record.usage_available is False
    assert record.prompt_tokens == 0
    assert record.cost_usd is None
    assert record.pricing_status == "unconfigured"
    assert summary.pricing_status == "unconfigured"
    assert summary.cost_usd == 0.0


async def test_ledger_is_bounded(tmp_path: Path) -> None:
    tracker = _tracker(tmp_path)
    handle = tracker.start_operation("probe")
    old_day = (datetime.now(UTC) - timedelta(days=400)).date().isoformat()
    tracker.ledger.by_day[old_day] = UsageBucket(calls=1)
    tracker.ledger.by_scene["scene_old"] = UsageBucket(
        calls=1,
        last_active=datetime.now(UTC) - timedelta(days=120),
    )
    for _ in range(205):
        tracker.record(
            operation="probe",
            tier="fast",
            model="gpt-4o-mini",
            prompt_tokens=10,
            completion_tokens=2,
            cached_tokens=5,
            duration_ms=1,
            validation_attempt=1,
            usage_available=True,
            scene_id="scene_new",
        )
    await tracker.finish_operation(handle)

    assert old_day not in tracker.ledger.by_day
    assert "scene_old" not in tracker.ledger.by_scene
    assert len(tracker.ledger.recent) == 200
    assert tracker.ledger.totals.calls == 205


async def test_usage_api_and_payload(
    tmp_path: Path,
    data_dir: Path,
) -> None:
    import shutil

    target = tmp_path / "data"
    shutil.copytree(data_dir, target)
    state = StateManager(target)
    gateway = FakeGateway({})
    services = build_services(state=state, gateway=gateway)

    handle = services.usage.start_operation("manual_probe")
    services.usage.record(
        operation="manual_probe",
        tier="fast",
        model="gpt-4o-mini",
        prompt_tokens=100,
        completion_tokens=20,
        cached_tokens=50,
        duration_ms=12,
        validation_attempt=1,
        usage_available=True,
        scene_id="scene_api",
    )
    await services.usage.finish_operation(handle)

    app = create_app()
    app.state.services = services
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        report = await client.get("/api/usage?period=all&group_by=operation")
        recent = await client.get("/api/usage/recent?limit=5")
        pricing = await client.get("/api/usage/pricing")

    assert report.status_code == 200
    body = report.json()
    assert body["summary"]["calls"] == 1
    assert body["groups"]["manual_probe"]["calls"] == 1
    assert recent.status_code == 200
    assert recent.json()[0]["operation"] == "manual_probe"
    assert pricing.status_code == 200
    assert pricing.json()["configured"] is True
