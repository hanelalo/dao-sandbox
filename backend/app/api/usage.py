"""Token 与成本查询路由。"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import ServicesDep
from app.schemas.usage import (
    PricingModelInfo,
    PricingStatusResponse,
    UsageGroupBy,
    UsagePeriod,
    UsageRecord,
    UsageReport,
)

router = APIRouter(prefix="/api/usage", tags=["usage"])


@router.get("", response_model=UsageReport)
async def usage_report(
    services: ServicesDep,
    period: UsagePeriod = "all",
    group_by: UsageGroupBy = "day",
) -> UsageReport:
    return services.usage.report(period=period, group_by=group_by)


@router.get("/recent", response_model=list[UsageRecord])
async def usage_recent(
    services: ServicesDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[UsageRecord]:
    return services.usage.recent(limit)


@router.get("/pricing", response_model=PricingStatusResponse)
async def usage_pricing(services: ServicesDep) -> PricingStatusResponse:
    pricing = services.usage.pricing
    return PricingStatusResponse(
        configured=pricing.configured,
        currency=pricing.currency,
        models=[
            PricingModelInfo(
                name=name,
                input_per_1m=model.input_per_1m,
                cached_input_per_1m=model.cached_input_per_1m,
                output_per_1m=model.output_per_1m,
            )
            for name, model in sorted(pricing.models.items())
        ],
        path=str(pricing.path) if pricing.path is not None else "",
    )
