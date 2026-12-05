"""统一 LLM 网关：强/快模型分级路由、结构化输出校验与带错误重试。"""

from __future__ import annotations

import asyncio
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
        prepared_messages = [
            {
                "role": str(message.get("role", "user")),
                "content": str(message["content"]),
            }
            for message in messages
        ]
        response_format = self._build_response_format(response_model)
        if self._settings.llm_structured_output_mode == "json_object":
            schema_instruction = self._schema_instruction(response_model)
            if prepared_messages and prepared_messages[0]["role"] == "system":
                # 合并进原 System，既保留人设在前，也避免部分兼容厂商
                # 只接受单条 System 的实现差异。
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
                validation_attempt=validation_attempt + 1,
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
                    validation_attempt + 1,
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

        raise LLMStructuredOutputError(
            f"{response_model.__name__} 结构化输出校验失败"
            f"（共尝试 {max_validation_retries + 1} 次）：{last_error}",
            attempts=max_validation_retries + 1,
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
