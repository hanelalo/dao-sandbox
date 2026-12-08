"""统一 LLM 网关：强/快模型分级路由、结构化输出校验与带错误重试。"""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any, Literal, TypeVar

from openai import (
    APIConnectionError,
    APIError,
    APIStatusError,
    APITimeoutError,
    AsyncOpenAI,
)
from pydantic import BaseModel, ValidationError

from app.config import Settings, get_settings
from app.core.streaming_json import StreamingJsonFieldExtractor
from app.core.usage_tracker import UsageTracker

logger = logging.getLogger(__name__)

TModel = TypeVar("TModel", bound=BaseModel)
ModelTier = Literal["strong", "fast"]


class LLMStructuredOutputError(RuntimeError):
    """模型多次输出仍无法通过 Pydantic 校验。"""

    def __init__(
        self,
        message: str,
        *,
        attempts: int,
        last_output: str = "",
        last_error: Exception | None = None,
    ) -> None:
        super().__init__(message)
        self.attempts = attempts
        self.last_output = last_output
        self.last_error = last_error


class LLMGateway:
    """屏蔽厂商差异；调用方只提供 Messages 与目标 Pydantic 模型。"""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        client: Any | None = None,
        sleep: Callable[[float], Awaitable[None]] | None = None,
        usage_tracker: UsageTracker | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._sleep = sleep or asyncio.sleep
        self._owns_client = client is None
        self._client = client
        self.usage_tracker = usage_tracker

    async def _ensure_client(self) -> Any:
        """首次 LLM 调用时再校验 API Key 并创建客户端。

        这样即使尚未配置 `backend/.env`，FastAPI 仍可启动并提供
        `GET /api/world`、`PATCH /api/characters` 等非 LLM 接口；
        真正的 LLM 调用会得到明确的配置错误。
        """
        if self._client is not None:
            return self._client
        if not self._settings.openai_api_key:
            raise ValueError(
                "OPENAI_API_KEY 未配置；请复制 backend/.env.example "
                "为 backend/.env 并填写兼容 OpenAI 协议的密钥。"
            )
        self._client = AsyncOpenAI(
            api_key=self._settings.openai_api_key,
            base_url=self._settings.openai_base_url or None,
            timeout=self._settings.request_timeout_seconds,
            # 由本网关独占重试策略，避免与 SDK 默认重试叠加。
            max_retries=0,
        )
        return self._client

    async def aclose(self) -> None:
        """释放网关自己创建的 AsyncOpenAI 客户端（FastAPI lifespan 调用）。"""
        if not self._owns_client or self._client is None:
            return
        close = getattr(self._client, "aclose", None)
        if close is not None:
            await close()
        self._client = None

    async def complete_structured(
        self,
        messages: Sequence[Mapping[str, str]],
        response_model: type[TModel],
        *,
        tier: ModelTier = "strong",
        temperature: float | None = 0.7,
        max_tokens: int | None = None,
        max_validation_retries: int = 2,
        operation: str = "unknown",
        scene_id: str | None = None,
        character_id: str | None = None,
    ) -> TModel:
        """调用模型并强制返回 `response_model` 实例。

        网络瞬时错误按配置做指数退避；JSON/Pydantic 校验失败最多重试
        `max_validation_retries` 次（默认 2 次），每次把具体报错反馈给模型。
        """
        if not messages:
            raise ValueError("messages 不能为空")
        if max_validation_retries < 0:
            raise ValueError("max_validation_retries 不能为负数")

        client = await self._ensure_client()
        model = self._select_model(tier)
        prepared_messages = self._prepare_messages(messages, response_model)
        response_format = self._build_response_format(response_model)

        api_attempt = 0
        while True:
            try:
                return await self._complete_with_validation(
                    client=client,
                    messages=prepared_messages,
                    response_model=response_model,
                    model=model,
                    response_format=response_format,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    max_validation_retries=max_validation_retries,
                    tier=tier,
                    operation=operation,
                    scene_id=scene_id,
                    character_id=character_id,
                )
            except APIError as exc:
                if (
                    not self._is_transient(exc)
                    or api_attempt >= self._settings.llm_api_max_retries
                ):
                    raise
                delay = self._settings.llm_backoff_seconds * (2**api_attempt)
                api_attempt += 1
                logger.warning(
                    "LLM 网络瞬时错误，第 %s 次退避重试（%.2fs）：%s",
                    api_attempt,
                    delay,
                    type(exc).__name__,
                )
                if delay > 0:
                    await self._sleep(delay)

    async def stream_structured(
        self,
        messages: Sequence[Mapping[str, str]],
        response_model: type[TModel],
        *,
        tier: ModelTier = "strong",
        temperature: float | None = 0.7,
        max_tokens: int | None = None,
        max_validation_retries: int = 2,
        operation: str = "unknown",
        scene_id: str | None = None,
        character_id: str | None = None,
        stream_fields: Sequence[str] = (),
        on_field_delta: Callable[[str, str], Awaitable[None] | None] | None = None,
    ) -> TModel:
        """首轮流式接收并实时产出指定字符串字段增量；校验失败时回退非流式重试。

        - 若兼容厂商在携带 `stream_options` 时返回 HTTP 400，自动去掉
          `stream_options` 重试一次；
        - 若流式响应未提供 `usage`，按 V1.5 规则记为 `usage_available=False`；
        - 流式增量仅用于前端实时预览，最终始终以通过 Pydantic 校验的对象为准。
        """
        if not messages:
            raise ValueError("messages 不能为空")
        if max_validation_retries < 0:
            raise ValueError("max_validation_retries 不能为负数")

        client = await self._ensure_client()
        model = self._select_model(tier)
        prepared_messages = self._prepare_messages(messages, response_model)
        response_format = self._build_response_format(response_model)

        api_attempt = 0
        while True:
            try:
                return await self._stream_then_validate(
                    client=client,
                    messages=prepared_messages,
                    response_model=response_model,
                    model=model,
                    response_format=response_format,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    max_validation_retries=max_validation_retries,
                    tier=tier,
                    operation=operation,
                    scene_id=scene_id,
                    character_id=character_id,
                    stream_fields=stream_fields,
                    on_field_delta=on_field_delta,
                )
            except APIError as exc:
                if (
                    not self._is_transient(exc)
                    or api_attempt >= self._settings.llm_api_max_retries
                ):
                    raise
                delay = self._settings.llm_backoff_seconds * (2**api_attempt)
                api_attempt += 1
                logger.warning(
                    "LLM 流式网络瞬时错误，第 %s 次退避重试（%.2fs）：%s",
                    api_attempt,
                    delay,
                    type(exc).__name__,
                )
                if delay > 0:
                    await self._sleep(delay)

    def _prepare_messages(
        self,
        messages: Sequence[Mapping[str, str]],
        response_model: type[BaseModel],
    ) -> list[dict[str, str]]:
        prepared_messages = [
            {
                "role": str(message.get("role", "user")),
                "content": str(message["content"]),
            }
            for message in messages
        ]
        if self._settings.llm_structured_output_mode == "json_object":
            schema_instruction = self._schema_instruction(response_model)
            if prepared_messages and prepared_messages[0]["role"] == "system":
                prepared_messages[0] = {
                    "role": "system",
                    "content": (
                        f"{prepared_messages[0]['content'].rstrip()}\n\n"
                        f"{schema_instruction}"
                    ),
                }
            else:
                prepared_messages = [
                    {"role": "system", "content": schema_instruction},
                    *prepared_messages,
                ]
        return prepared_messages

    async def _stream_then_validate(
        self,
        *,
        client: Any,
        messages: list[dict[str, str]],
        response_model: type[TModel],
        model: str,
        response_format: dict[str, Any],
        temperature: float | None,
        max_tokens: int | None,
        max_validation_retries: int,
        tier: ModelTier,
        operation: str,
        scene_id: str | None,
        character_id: str | None,
        stream_fields: Sequence[str],
        on_field_delta: Callable[[str, str], Awaitable[None] | None] | None,
    ) -> TModel:
        request: dict[str, Any] = {
            "model": model,
            "messages": list(messages),
            "response_format": response_format,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if temperature is not None:
            request["temperature"] = temperature
        if max_tokens is not None:
            request["max_tokens"] = max_tokens

        started = time.perf_counter()
        try:
            stream = await client.chat.completions.create(**request)
        except APIStatusError as exc:
            if exc.status_code == 400 and "stream_options" in request:
                logger.info(
                    "LLM 厂商不支持 stream_options，自动降级为无 usage 流式请求"
                )
                request.pop("stream_options", None)
                stream = await client.chat.completions.create(**request)
            else:
                raise

        extractor = (
            StreamingJsonFieldExtractor(stream_fields)
            if stream_fields and on_field_delta is not None
            else None
        )
        chunks: list[str] = []
        usage_holder: dict[str, Any] = {}
        async for chunk in stream:
            chunk_usage = self._response_usage(chunk)
            if chunk_usage is not None:
                usage_holder["usage"] = chunk_usage
            delta_text = self._extract_stream_delta(chunk)
            if not delta_text:
                continue
            chunks.append(delta_text)
            if extractor is not None and on_field_delta is not None:
                for field_name, piece in extractor.feed(delta_text):
                    if not piece:
                        continue
                    maybe = on_field_delta(field_name, piece)
                    if inspect.isawaitable(maybe):
                        await maybe

        duration_ms = int((time.perf_counter() - started) * 1000)
        self._record_usage(
            usage_holder,
            tier=tier,
            model=model,
            operation=operation,
            scene_id=scene_id,
            character_id=character_id,
            validation_attempt=1,
            duration_ms=duration_ms,
        )
        last_output = "".join(chunks)

        try:
            payload = json.loads(self._strip_code_fence(last_output))
            return response_model.model_validate(payload)
        except (json.JSONDecodeError, ValidationError) as exc:
            if max_validation_retries <= 0:
                raise LLMStructuredOutputError(
                    f"{response_model.__name__} 结构化输出校验失败"
                    f"（共尝试 1 次）：{exc}",
                    attempts=1,
                    last_output=last_output,
                    last_error=exc,
                ) from exc
            logger.warning(
                "LLM 流式输出未通过 %s 校验，回退非流式修正重试：%s",
                response_model.__name__,
                type(exc).__name__,
            )
            conversation = list(messages)
            if last_output.strip():
                conversation.append({"role": "assistant", "content": last_output})
            conversation.append(
                {
                    "role": "user",
                    "content": self._retry_instruction(response_model, exc),
                }
            )
            return await self._complete_with_validation(
                client=client,
                messages=conversation,
                response_model=response_model,
                model=model,
                response_format=response_format,
                temperature=temperature,
                max_tokens=max_tokens,
                max_validation_retries=max_validation_retries - 1,
                tier=tier,
                operation=operation,
                scene_id=scene_id,
                character_id=character_id,
                attempt_offset=1,
            )

    async def _complete_with_validation(
        self,
        *,
        client: Any,
        messages: list[dict[str, str]],
        response_model: type[TModel],
        model: str,
        response_format: dict[str, Any],
        temperature: float | None,
        max_tokens: int | None,
        max_validation_retries: int,
        tier: ModelTier,
        operation: str,
        scene_id: str | None,
        character_id: str | None,
        attempt_offset: int = 0,
    ) -> TModel:
        conversation = list(messages)
        last_error: Exception | None = None
        last_output = ""

        for validation_attempt in range(max_validation_retries + 1):
            request: dict[str, Any] = {
                "model": model,
                "messages": conversation,
                "response_format": response_format,
            }
            if temperature is not None:
                request["temperature"] = temperature
            if max_tokens is not None:
                request["max_tokens"] = max_tokens

            started = time.perf_counter()
            response = await client.chat.completions.create(**request)
            duration_ms = int((time.perf_counter() - started) * 1000)
            self._record_usage(
                response,
                tier=tier,
                model=model,
                operation=operation,
                scene_id=scene_id,
                character_id=character_id,
                validation_attempt=attempt_offset + validation_attempt + 1,
                duration_ms=duration_ms,
            )
            last_output = self._extract_content(response)

            try:
                payload = json.loads(self._strip_code_fence(last_output))
                return response_model.model_validate(payload)
            except (json.JSONDecodeError, ValidationError) as exc:
                last_error = exc
                if validation_attempt >= max_validation_retries:
                    break
                logger.warning(
                    "LLM 输出未通过 %s 校验，第 %s 次修正重试：%s",
                    response_model.__name__,
                    attempt_offset + validation_attempt + 1,
                    type(exc).__name__,
                )
                if last_output.strip():
                    conversation.append({"role": "assistant", "content": last_output})
                conversation.append(
                    {
                        "role": "user",
                        "content": self._retry_instruction(response_model, exc),
                    }
                )

        total_attempts = attempt_offset + max_validation_retries + 1
        raise LLMStructuredOutputError(
            f"{response_model.__name__} 结构化输出校验失败"
            f"（共尝试 {total_attempts} 次）：{last_error}",
            attempts=total_attempts,
            last_output=last_output,
            last_error=last_error,
        ) from last_error

    def _record_usage(
        self,
        response: Any,
        *,
        tier: ModelTier,
        model: str,
        operation: str,
        scene_id: str | None,
        character_id: str | None,
        validation_attempt: int,
        duration_ms: int,
    ) -> None:
        tracker = self.usage_tracker
        if tracker is None:
            return
        usage = self._response_usage(response)
        available = usage is not None
        prompt_tokens = self._usage_int(usage, "prompt_tokens")
        completion_tokens = self._usage_int(usage, "completion_tokens")
        cached_tokens = self._cached_tokens(usage)
        tracker.record(
            operation=operation,
            tier=tier,
            model=model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            cached_tokens=cached_tokens,
            duration_ms=duration_ms,
            validation_attempt=validation_attempt,
            usage_available=available,
            scene_id=scene_id,
            character_id=character_id,
        )

    @staticmethod
    def _response_usage(response: Any) -> Any | None:
        if isinstance(response, Mapping):
            return response.get("usage")
        return getattr(response, "usage", None)

    @classmethod
    def _usage_int(cls, usage: Any, name: str) -> int:
        if usage is None:
            return 0
        if isinstance(usage, Mapping):
            value = usage.get(name)
        else:
            value = getattr(usage, name, None)
        return value if isinstance(value, int) and value > 0 else 0

    @classmethod
    def _cached_tokens(cls, usage: Any) -> int:
        if usage is None:
            return 0
        if isinstance(usage, Mapping):
            details = usage.get("prompt_tokens_details")
        else:
            details = getattr(usage, "prompt_tokens_details", None)
        cached = cls._usage_int(details, "cached_tokens")
        if cached:
            return cached
        # 兼容部分厂商使用的 cache_read_input_tokens 命名。
        return cls._usage_int(usage, "cache_read_input_tokens")

    def _select_model(self, tier: ModelTier) -> str:
        if tier == "strong":
            model = self._settings.strong_model
        elif tier == "fast":
            model = self._settings.fast_model
        else:
            raise ValueError(f"未知模型分级：{tier!r}")
        if not model.strip():
            raise ValueError(f"{tier} 模型未配置")
        return model

    def _build_response_format(self, response_model: type[TModel]) -> dict[str, Any]:
        if self._settings.llm_structured_output_mode == "json_object":
            return {"type": "json_object"}
        # 注意：Pydantic 的 dict[str, ...] 字段无法满足 OpenAI strict 模式
        # 对 additionalProperties=false 的要求，因此这里使用 strict=False；
        # 结构仍由本地 Pydantic 校验 + 带错误重试兜底。默认 json_object
        # 模式兼容性更好，json_schema 仅作为支持厂商的可选项。
        return {
            "type": "json_schema",
            "json_schema": {
                "name": response_model.__name__,
                "strict": False,
                "schema": response_model.model_json_schema(),
            },
        }

    @staticmethod
    def _extract_stream_delta(chunk: Any) -> str:
        try:
            choices = chunk.choices
        except AttributeError:
            choices = chunk.get("choices") if isinstance(chunk, Mapping) else None
        if not choices:
            return ""
        first = choices[0]
        delta = (
            first.get("delta")
            if isinstance(first, Mapping)
            else getattr(first, "delta", None)
        )
        if delta is None:
            return ""
        content = (
            delta.get("content")
            if isinstance(delta, Mapping)
            else getattr(delta, "content", None)
        )
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts: list[str] = []
            for part in content:
                if isinstance(part, Mapping) and isinstance(part.get("text"), str):
                    parts.append(part["text"])
                elif isinstance(part, str):
                    parts.append(part)
            return "".join(parts)
        return ""

    @staticmethod
    def _extract_content(response: Any) -> str:
        try:
            content = response.choices[0].message.content
        except (AttributeError, IndexError):
            # 空 choices / 缺少 message 视为一次可重试的空输出。
            return ""
        if content is None:
            return ""
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts: list[str] = []
            for part in content:
                if isinstance(part, dict) and isinstance(part.get("text"), str):
                    parts.append(part["text"])
                else:
                    parts.append(str(part))
            return "".join(parts)
        return str(content)

    @staticmethod
    def _strip_code_fence(content: str) -> str:
        text = content.strip()
        if not text.startswith("```"):
            return text
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        return "\n".join(lines).strip()

    @staticmethod
    def _is_transient(exc: APIError) -> bool:
        if isinstance(exc, (APIConnectionError, APITimeoutError)):
            return True
        if isinstance(exc, APIStatusError):
            return exc.status_code in (408, 429) or exc.status_code >= 500
        return False

    @classmethod
    def _schema_instruction(cls, response_model: type[BaseModel]) -> str:
        return (
            "你正在以程序接口模式工作。你必须只输出一个合法的 JSON 对象，"
            "不得输出 Markdown 代码块、前后缀说明或任何额外文本。\n"
            f"输出必须严格符合以下 JSON Schema（{response_model.__name__}）：\n"
            f"{cls._schema_json(response_model)}"
        )

    @classmethod
    def _retry_instruction(
        cls, response_model: type[BaseModel], error: Exception
    ) -> str:
        return (
            "你上一次的输出未通过 JSON Schema / 类型校验。\n"
            f"校验错误：{error}\n"
            "请修正后只重新输出一个合法 JSON 对象，不要 Markdown 代码块，"
            "不要任何解释。\n"
            f"必须符合的 JSON Schema：\n{cls._schema_json(response_model)}"
        )

    @staticmethod
    def _schema_json(response_model: type[BaseModel]) -> str:
        return json.dumps(
            response_model.model_json_schema(),
            ensure_ascii=False,
            indent=2,
        )
