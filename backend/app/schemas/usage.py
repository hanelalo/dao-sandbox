"""Token / 成本遥测 Schema。"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from pydantic import Field

from app.schemas.common import NonEmptyStr, StrictModel

PricingStatus = Literal["configured", "partial", "unconfigured"]
UsagePeriod = Literal["today", "7d", "30d", "all"]
UsageGroupBy = Literal["day", "model", "operation", "scene"]


class PricingModel(StrictModel):
    input_per_1m: float = Field(ge=0)
    cached_input_per_1m: float = Field(ge=0)
    output_per_1m: float = Field(ge=0)


class PricingConfig(StrictModel):
    currency: str = "USD"
    models: dict[str, PricingModel] = Field(default_factory=dict)


class PricingModelInfo(StrictModel):
    name: str
    input_per_1m: float
    cached_input_per_1m: float
    output_per_1m: float


class PricingStatusResponse(StrictModel):
    configured: bool
    currency: str = "USD"
    models: list[PricingModelInfo] = Field(default_factory=list)
    path: str = ""


class UsageRecord(StrictModel):
    id: NonEmptyStr
    timestamp: datetime
    operation: NonEmptyStr
    tier: Literal["strong", "fast"]
    model: NonEmptyStr
    scene_id: str | None = None
    character_id: str | None = None
    call_index: int = Field(default=1, ge=1)
    validation_attempt: int = Field(default=1, ge=1)
    prompt_tokens: int = Field(default=0, ge=0)
    completion_tokens: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)
    cached_tokens: int = Field(default=0, ge=0)
    cache_hit_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    duration_ms: int = Field(default=0, ge=0)
    pricing_status: Literal["configured", "unconfigured"] = "unconfigured"
    cost_usd: float | None = Field(default=None, ge=0)
    usage_available: bool = True


class UsageBucket(StrictModel):
    """聚合桶；`last_active` 仅用于 by_scene 的 90 天裁剪。"""

    calls: int = Field(default=0, ge=0)
    prompt_tokens: int = Field(default=0, ge=0)
    completion_tokens: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)
    cached_tokens: int = Field(default=0, ge=0)
    cost_usd: float = Field(default=0.0, ge=0)
    last_active: datetime | None = None


class OperationUsage(StrictModel):
    calls: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)
    cost_usd: float = Field(default=0.0, ge=0)


class UsageTotals(StrictModel):
    calls: int = Field(default=0, ge=0)
    prompt_tokens: int = Field(default=0, ge=0)
    completion_tokens: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)
    cached_tokens: int = Field(default=0, ge=0)
    cost_usd: float = Field(default=0.0, ge=0)


class UsageSummary(StrictModel):
    calls: int = Field(default=0, ge=0)
    prompt_tokens: int = Field(default=0, ge=0)
    completion_tokens: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)
    cached_tokens: int = Field(default=0, ge=0)
    cache_hit_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    cost_usd: float = Field(default=0.0, ge=0)
    currency: str = "USD"
    pricing_status: PricingStatus = "configured"
    by_operation: dict[str, OperationUsage] = Field(default_factory=dict)


class UsageLedger(StrictModel):
    schema_version: int = 1
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    totals: UsageTotals = Field(default_factory=UsageTotals)
    by_day: dict[str, UsageBucket] = Field(default_factory=dict)
    by_model: dict[str, UsageBucket] = Field(default_factory=dict)
    by_operation: dict[str, UsageBucket] = Field(default_factory=dict)
    by_scene: dict[str, UsageBucket] = Field(default_factory=dict)
    recent: list[UsageRecord] = Field(default_factory=list)


class UsageReport(StrictModel):
    summary: UsageSummary
    period: UsagePeriod = "all"
    group_by: UsageGroupBy = "day"
    groups: dict[str, UsageBucket] = Field(default_factory=dict)


class UsageQuery(StrictModel):
    period: UsagePeriod = "all"
    group_by: UsageGroupBy = "day"
