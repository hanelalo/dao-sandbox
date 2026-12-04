"""LLMGateway：结构化输出校验、带错误反馈重试与模型分级路由。"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from openai import APIConnectionError, APIStatusError

from app.config import Settings
from app.core.llm_gateway import LLMGateway, LLMStructuredOutputError
from app.schemas.agent_io import CharacterActionOutput, ReflectionOutput

VALID_ACTION = (
    '{"thought": "先示弱，摸清赵无极的底牌。", '
    '"action_intent": "后退半步，手按剑柄", '
    '"speech": "赵师兄先请。"}'
)


class FakeCompletions:
    def __init__(self, responses: list[str | Exception]) -> None:
        self.responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        if isinstance(item, SimpleNamespace):
            return item
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=item))]
        )


class FakeClient:
    def __init__(self, responses: list[str | Exception]) -> None:
        self.chat = SimpleNamespace(completions=FakeCompletions(responses))


async def _no_sleep(seconds: float) -> None:
    return None


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "_env_file": None,
        "openai_api_key": "test-key",
        "openai_base_url": "http://test.local/v1",
        "strong_model": "strong-test-model",
        "fast_model": "fast-test-model",
    }
    values.update(overrides)
    return Settings(**values)


def _gateway(
    responses: list[Any],
    *,
    sleep: Any = _no_sleep,
    **overrides: Any,
) -> tuple[LLMGateway, FakeClient]:
    client = FakeClient(responses)
    gateway = LLMGateway(
        settings=_settings(**overrides),
        client=client,
        sleep=sleep,
    )
    return gateway, client


async def test_valid_output_is_parsed_and_strong_model_is_used() -> None:
    gateway, client = _gateway([VALID_ACTION])

    result = await gateway.complete_structured(
        [{"role": "user", "content": "轮到你了。"}],
        CharacterActionOutput,
    )

    assert isinstance(result, CharacterActionOutput)
    assert result.speech == "赵师兄先请。"
    assert len(client.chat.completions.calls) == 1

    call = client.chat.completions.calls[0]
    assert call["model"] == "strong-test-model"
    assert call["response_format"] == {"type": "json_object"}
    assert call["temperature"] == 0.7
    assert call["messages"][0]["role"] == "system"
    assert "JSON Schema" in call["messages"][0]["content"]
    assert "thought" in call["messages"][0]["content"]
    assert call["messages"][-1] == {"role": "user", "content": "轮到你了。"}


async def test_fast_tier_routes_to_fast_model() -> None:
    gateway, client = _gateway([VALID_ACTION])

    await gateway.complete_structured(
        [{"role": "user", "content": "行动。"}],
        CharacterActionOutput,
        tier="fast",
    )

    assert client.chat.completions.calls[0]["model"] == "fast-test-model"


async def test_validation_failure_is_retried_with_error_feedback() -> None:
    invalid = '{"thought": "", "action_intent": "后退", "speech": ""}'
    gateway, client = _gateway([invalid, VALID_ACTION])

    result = await gateway.complete_structured(
        [{"role": "user", "content": "行动。"}],
        CharacterActionOutput,
    )

    assert result.thought
    calls = client.chat.completions.calls
    assert len(calls) == 2

    retry_messages = calls[1]["messages"]
    assert retry_messages[-2]["role"] == "assistant"
    assert retry_messages[-2]["content"] == invalid
    assert retry_messages[-1]["role"] == "user"
    assert "校验" in retry_messages[-1]["content"]
    assert "thought" in retry_messages[-1]["content"]


async def test_two_validation_retries_then_raises() -> None:
    gateway, client = _gateway(["{}", "{}", "{}"])

    with pytest.raises(LLMStructuredOutputError) as exc_info:
        await gateway.complete_structured(
            [{"role": "user", "content": "行动。"}],
            CharacterActionOutput,
        )

    assert exc_info.value.attempts == 3
    assert exc_info.value.last_output == "{}"
    assert len(client.chat.completions.calls) == 3


async def test_markdown_fence_is_tolerated() -> None:
    fenced = f"```json\n{VALID_ACTION}\n```"
    gateway, _ = _gateway([fenced])

    result = await gateway.complete_structured(
        [{"role": "user", "content": "行动。"}],
        CharacterActionOutput,
    )

    assert result.action_intent == "后退半步，手按剑柄"


async def test_json_schema_mode_uses_native_response_format() -> None:
    gateway, client = _gateway(
        [VALID_ACTION],
        llm_structured_output_mode="json_schema",
    )

    await gateway.complete_structured(
        [{"role": "user", "content": "行动。"}],
        CharacterActionOutput,
    )

    call = client.chat.completions.calls[0]
    response_format = call["response_format"]
    assert response_format["type"] == "json_schema"
    assert response_format["json_schema"]["name"] == "CharacterActionOutput"
    assert "properties" in response_format["json_schema"]["schema"]
    assert call["messages"] == [{"role": "user", "content": "行动。"}]


async def test_reflection_output_is_supported() -> None:
    payload = (
        '{"memory_summary": "我活了下来。", '
        '"updated_worldview": "不能相信任何人。", '
        '"updated_goal": "先找出口。", '
        '"relationship_updates": {"char_zhao": '
        '{"trust_delta": -10, "impression": "危险"}}, '
        '"bottleneck_unlocked": false}'
    )
    gateway, _ = _gateway([payload])

    result = await gateway.complete_structured(
        [{"role": "user", "content": "复盘。"}],
        ReflectionOutput,
        tier="fast",
    )

    assert result.memory_summary == "我活了下来。"
    assert result.relationship_updates["char_zhao"].trust_delta == -10


async def test_empty_messages_are_rejected() -> None:
    gateway, _ = _gateway([VALID_ACTION])
    with pytest.raises(ValueError, match="messages"):
        await gateway.complete_structured([], CharacterActionOutput)


async def test_missing_api_key_raises_on_first_call_not_construction() -> None:
    gateway = LLMGateway(settings=_settings(openai_api_key=""))

    with pytest.raises(ValueError, match="OPENAI_API_KEY"):
        await gateway.complete_structured(
            [{"role": "user", "content": "行动。"}],
            CharacterActionOutput,
        )


def test_missing_api_key_does_not_block_construction() -> None:
    gateway = LLMGateway(settings=_settings(openai_api_key=""))
    assert gateway is not None


def test_unknown_tier_is_rejected() -> None:
    gateway, _ = _gateway([VALID_ACTION])
    with pytest.raises(ValueError, match="未知模型分级"):
        gateway._select_model("medium")  # type: ignore[arg-type]


async def test_schema_instruction_is_merged_into_existing_system_message() -> None:
    gateway, client = _gateway([VALID_ACTION])

    await gateway.complete_structured(
        [
            {"role": "system", "content": "你是林渊，谨慎多疑。"},
            {"role": "user", "content": "行动。"},
        ],
        CharacterActionOutput,
    )

    messages = client.chat.completions.calls[0]["messages"]
    system_messages = [message for message in messages if message["role"] == "system"]
    assert len(system_messages) == 1
    assert messages[0]["content"].startswith("你是林渊，谨慎多疑。")
    assert "JSON Schema" in messages[0]["content"]


async def test_empty_choices_are_retried() -> None:
    gateway, client = _gateway(
        [SimpleNamespace(choices=[]), VALID_ACTION],
    )

    result = await gateway.complete_structured(
        [{"role": "user", "content": "行动。"}],
        CharacterActionOutput,
    )

    assert result.thought
    assert len(client.chat.completions.calls) == 2


async def test_transient_api_error_uses_exponential_backoff() -> None:
    request = httpx.Request("POST", "http://test.local/v1/chat/completions")
    sleeps: list[float] = []

    async def record_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    gateway, client = _gateway(
        [APIConnectionError(request=request), VALID_ACTION],
        sleep=record_sleep,
        llm_backoff_seconds=0.5,
    )

    result = await gateway.complete_structured(
        [{"role": "user", "content": "行动。"}],
        CharacterActionOutput,
    )

    assert result.thought
    assert len(client.chat.completions.calls) == 2
    assert sleeps == [0.5]


def test_408_and_5xx_are_transient() -> None:
    request = httpx.Request("POST", "http://test.local/v1/chat/completions")
    for status_code in (408, 429, 500, 503):
        error = APIStatusError(
            "transient",
            response=httpx.Response(status_code, request=request),
            body=None,
        )
        assert LLMGateway._is_transient(error) is True

    client_error = APIStatusError(
        "bad request",
        response=httpx.Response(400, request=request),
        body=None,
    )
    assert LLMGateway._is_transient(client_error) is False


async def test_aclose_closes_owned_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    closed: list[bool] = []

    class DummyClient:
        async def aclose(self) -> None:
            closed.append(True)

    def fake_async_openai(**kwargs: Any) -> DummyClient:
        del kwargs
        return DummyClient()

    monkeypatch.setattr("app.core.llm_gateway.AsyncOpenAI", fake_async_openai)

    gateway = LLMGateway(settings=_settings())
    await gateway._ensure_client()  # type: ignore[attr-defined]
    await gateway.aclose()

    assert closed == [True]


async def test_sdk_retries_are_disabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    class DummyClient:
        pass

    def fake_async_openai(**kwargs: Any) -> DummyClient:
        captured.update(kwargs)
        return DummyClient()

    monkeypatch.setattr("app.core.llm_gateway.AsyncOpenAI", fake_async_openai)

    gateway = LLMGateway(settings=_settings())
    await gateway._ensure_client()  # type: ignore[attr-defined]

    assert captured["max_retries"] == 0
