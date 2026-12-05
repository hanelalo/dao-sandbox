"""测试用脚本化 LLM 网关。"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any, TypeVar

from pydantic import BaseModel

TModel = TypeVar("TModel", bound=BaseModel)

Handler = Any  # BaseModel | dict | list[Any] | Callable[[list[dict[str, str]]], Any]


@dataclass(frozen=True)
class GatewayCall:
    response_model: type[BaseModel]
    tier: str
    messages: list[dict[str, str]]
    kwargs: dict[str, Any]

    @property
    def joined(self) -> str:
        return "\n".join(message["content"] for message in self.messages)


class FakeGateway:
    """按 response_model 返回预设对象/字典，或调用回调动态生成。"""

    def __init__(
        self,
        handlers: dict[type[BaseModel], Handler],
        *,
        usage_tracker: Any | None = None,
    ) -> None:
        self._handlers = handlers
        self.calls: list[GatewayCall] = []
        self.closed = False
        # build_services() 会注入真实 UsageTracker；也可由测试显式传入。
        self.usage_tracker = usage_tracker

    async def complete_structured(
        self,
        messages: Any,
        response_model: type[TModel],
        *,
        tier: str = "strong",
        **kwargs: Any,
    ) -> TModel:
        normalized_messages = [
            {
                "role": str(message.get("role", "user")),
                "content": str(message["content"]),
            }
            for message in messages
        ]
        self.calls.append(
            GatewayCall(
                response_model=response_model,
                tier=tier,
                messages=normalized_messages,
                kwargs=dict(kwargs),
            )
        )
        await asyncio.sleep(0)

        handler = self._handlers[response_model]
        if isinstance(handler, list):
            value = handler.pop(0)
        elif callable(handler):
            value = handler(normalized_messages)
        else:
            value = handler

        if self.usage_tracker is not None:
            scene_id = kwargs.get("scene_id")
            character_id = kwargs.get("character_id")
            self.usage_tracker.record(
                operation=str(kwargs.get("operation", "unknown")),
                tier=tier,  # type: ignore[arg-type]
                model=f"fake-{tier}",
                prompt_tokens=32,
                completion_tokens=8,
                cached_tokens=16,
                duration_ms=1,
                validation_attempt=1,
                usage_available=True,
                scene_id=scene_id if isinstance(scene_id, str) else None,
                character_id=(
                    character_id if isinstance(character_id, str) else None
                ),
            )

        if isinstance(value, response_model):
            return value
        return response_model.model_validate(value)

    async def aclose(self) -> None:
        self.closed = True

    def calls_for(self, response_model: type[BaseModel]) -> list[GatewayCall]:
        return [
            call
            for call in self.calls
            if call.response_model is response_model
        ]
