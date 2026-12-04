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

    def __init__(self, handlers: dict[type[BaseModel], Handler]) -> None:
        self._handlers = handlers
        self.calls: list[GatewayCall] = []
        self.closed = False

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
