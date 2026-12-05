"""可配置价格表：精确模型 → 最长前缀 → `*` 兜底。"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Literal

from pydantic import ValidationError

from app.schemas.usage import PricingConfig, PricingModel

logger = logging.getLogger(__name__)

PricingStatus = Literal["configured", "unconfigured"]


class PricingTable:
    """读取 `pricing.json`；解析失败时不阻塞启动，全部视为未配置。"""

    def __init__(
        self,
        path: Path | None,
        *,
        currency: str = "USD",
    ) -> None:
        self.path = path
        self._config = PricingConfig(currency=currency)
        self._configured = False
        if path is not None:
            self._load(path)

    @property
    def configured(self) -> bool:
        return self._configured

    @property
    def currency(self) -> str:
        return self._config.currency

    @property
    def models(self) -> dict[str, PricingModel]:
        return dict(self._config.models)

    def _load(self, path: Path) -> None:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            self._config = PricingConfig.model_validate(payload)
        except (OSError, json.JSONDecodeError, ValidationError) as exc:
            logger.warning(
                "价格表解析失败，费用将显示为未配置：%s（%s）",
                path,
                exc,
            )
            self._config = PricingConfig()
            self._configured = False
            return
        self._configured = bool(self._config.models)

    def resolve(self, model: str) -> PricingModel | None:
        if model in self._config.models:
            return self._config.models[model]
        prefixes = [
            (name, pricing)
            for name, pricing in self._config.models.items()
            if name != "*" and model.startswith(name)
        ]
        if prefixes:
            return max(prefixes, key=lambda item: len(item[0]))[1]
        return self._config.models.get("*")

    def cost(
        self,
        *,
        model: str,
        prompt_tokens: int,
        cached_tokens: int,
        completion_tokens: int,
    ) -> tuple[PricingStatus, float | None]:
        pricing = self.resolve(model)
        if pricing is None:
            return "unconfigured", None
        cached = max(0, min(cached_tokens, prompt_tokens))
        uncached = max(0, prompt_tokens - cached)
        total = (
            uncached / 1_000_000 * pricing.input_per_1m
            + cached / 1_000_000 * pricing.cached_input_per_1m
            + completion_tokens / 1_000_000 * pricing.output_per_1m
        )
        return "configured", round(total, 8)
