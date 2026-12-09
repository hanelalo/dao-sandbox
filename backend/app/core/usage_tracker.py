"""Token / 成本遥测：记录每次 LLM 响应、聚合并有界落盘。"""

from __future__ import annotations

import asyncio
import contextvars
import logging
import uuid
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Literal

from app.core.pricing_table import PricingTable
from app.core.state_manager import StateManager
from app.schemas.usage import (
    OperationUsage,
    UsageBucket,
    UsageGroupBy,
    UsageLedger,
    UsagePeriod,
    UsageRecord,
    UsageReport,
    UsageSummary,
)

logger = logging.getLogger(__name__)

RECENT_LIMIT = 200
BY_DAY_LIMIT_DAYS = 365
BY_SCENE_LIMIT_DAYS = 90
BY_SCENE_LIMIT_COUNT = 100

Tier = Literal["strong", "fast"]
_CURRENT_OPERATION: contextvars.ContextVar[OperationHandle | None] = (
    contextvars.ContextVar("usage_current_operation", default=None)
)


@dataclass
class OperationHandle:
    """一次业务操作（下一轮 / 结算 / 快进 / 成文）内的调用句柄。"""

    operation: str
    scene_id: str | None = None
    records: list[UsageRecord] = field(default_factory=list)
    started_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    context_token: contextvars.Token[OperationHandle | None] | None = field(
        default=None, repr=False, compare=False
    )

    def to_summary(self, pricing: PricingTable) -> UsageSummary:
        return _summarize(self.records, pricing.currency)


class UsageTracker:
    """单一事件循环内的遥测累加器；flush 不跨 LLM await 持有锁。"""

    def __init__(
        self,
        *,
        state: StateManager,
        pricing: PricingTable,
    ) -> None:
        self._state = state
        self._pricing = pricing
        self._ledger = state.load_usage_ledger() or UsageLedger()
        self._active: list[OperationHandle] = []
        self._flush_lock = asyncio.Lock()
        self._dirty = False

    @property
    def pricing(self) -> PricingTable:
        return self._pricing

    @property
    def ledger(self) -> UsageLedger:
        return self._ledger

    def start_operation(
        self,
        operation: str,
        *,
        scene_id: str | None = None,
    ) -> OperationHandle:
        handle = OperationHandle(operation=operation, scene_id=scene_id)
        handle.context_token = _CURRENT_OPERATION.set(handle)
        self._active.append(handle)
        return handle

    def _resolve_active_handle(
        self, scene_id: str | None
    ) -> OperationHandle | None:
        if scene_id:
            for item in reversed(self._active):
                if item.scene_id == scene_id:
                    return item
        ctx_handle = _CURRENT_OPERATION.get()
        if ctx_handle is not None and ctx_handle in self._active:
            return ctx_handle
        return self._active[-1] if self._active else None

    def record(
        self,
        *,
        operation: str,
        tier: Tier,
        model: str,
        prompt_tokens: int,
        completion_tokens: int,
        cached_tokens: int,
        duration_ms: int,
        validation_attempt: int,
        usage_available: bool,
        scene_id: str | None = None,
        character_id: str | None = None,
    ) -> UsageRecord:
        now = datetime.now(UTC)
        prompt = max(0, prompt_tokens)
        completion = max(0, completion_tokens)
        total = prompt + completion
        cached = max(0, min(cached_tokens, prompt))
        hit_rate = (cached / prompt) if prompt > 0 else 0.0
        if usage_available:
            pricing_status, cost = self._pricing.cost(
                model=model,
                prompt_tokens=prompt,
                cached_tokens=cached,
                completion_tokens=completion,
            )
        else:
            # 厂商未返回 usage：不估算 Token 或费用。
            pricing_status, cost = "unconfigured", None
        handle = self._resolve_active_handle(scene_id)
        call_index = (len(handle.records) + 1) if handle is not None else 1
        record = UsageRecord(
            id=(
                f"usage_{now.strftime('%Y%m%dT%H%M%SZ')}_"
                f"{uuid.uuid4().hex[:8]}"
            ),
            timestamp=now,
            operation=operation,
            tier=tier,
            model=model,
            scene_id=scene_id or (handle.scene_id if handle else None),
            character_id=character_id,
            call_index=call_index,
            validation_attempt=validation_attempt,
            prompt_tokens=prompt,
            completion_tokens=completion,
            total_tokens=total,
            cached_tokens=cached,
            cache_hit_rate=round(hit_rate, 4),
            duration_ms=max(0, duration_ms),
            pricing_status=(
                "configured" if pricing_status == "configured" else "unconfigured"
            ),
            cost_usd=cost,
            usage_available=usage_available,
        )
        if handle is not None:
            handle.records.append(record)
        else:
            # 没有任何 begin/finish 包装的调用也不能丢：直接并入账本，
            # 等待下一次 flush 落盘。
            self._merge_records([record])
        return record

    async def finish_operation(
        self,
        handle: OperationHandle,
    ) -> UsageSummary:
        if handle.context_token is not None and _CURRENT_OPERATION.get() is handle:
            with suppress(ValueError):
                _CURRENT_OPERATION.reset(handle.context_token)
            handle.context_token = None
        if handle in self._active:
            self._active.remove(handle)
        if handle.records:
            self._merge_records(handle.records)
        await self.flush()
        return handle.to_summary(self._pricing)

    async def flush(self) -> bool:
        """原子写 usage.json；失败只记 warning，不影响主业务。"""
        if not self._dirty:
            return True
        async with self._flush_lock:
            if not self._dirty:
                return True
            try:
                self._ledger.generated_at = datetime.now(UTC)
                self._state.save_usage_ledger(self._ledger)
            except OSError as exc:
                logger.warning("usage.json 写入失败，稍后重试：%s", exc)
                return False
            self._dirty = False
            return True

    def summary_for(self, handle: OperationHandle) -> UsageSummary:
        return handle.to_summary(self._pricing)

    def report(
        self,
        *,
        period: UsagePeriod = "all",
        group_by: UsageGroupBy = "day",
    ) -> UsageReport:
        cutoff = _period_cutoff(period)
        if period == "all":
            summary = _summarize_from_ledger(
                self._ledger,
                self._pricing,
            )
            groups = self._groups(group_by)
        else:
            records = [
                record
                for record in self._ledger.recent
                if cutoff is None or record.timestamp >= cutoff
            ]
            summary = _summarize(records, self._pricing.currency)
            groups = self._groups_from_records(group_by, records)
        return UsageReport(
            summary=summary,
            period=period,
            group_by=group_by,
            groups=groups,
        )

    def recent(self, limit: int = 50) -> list[UsageRecord]:
        return list(self._ledger.recent[: max(0, min(limit, RECENT_LIMIT))])

    # ------------------------------------------------------------------ 内部
    def _groups(self, group_by: UsageGroupBy) -> dict[str, UsageBucket]:
        if group_by == "day":
            return dict(self._ledger.by_day)
        if group_by == "model":
            return dict(self._ledger.by_model)
        if group_by == "operation":
            return dict(self._ledger.by_operation)
        return dict(self._ledger.by_scene)

    def _groups_from_records(
        self,
        group_by: UsageGroupBy,
        records: list[UsageRecord],
    ) -> dict[str, UsageBucket]:
        groups: dict[str, UsageBucket] = {}
        for record in records:
            if group_by == "day":
                key = record.timestamp.date().isoformat()
            elif group_by == "model":
                key = record.model
            elif group_by == "operation":
                key = record.operation
            else:
                key = record.scene_id or "unassigned"
            _accumulate_bucket(groups, key, record)
        return groups

    def _merge_records(self, records: list[UsageRecord]) -> None:
        for record in records:
            _accumulate_bucket(
                self._ledger.by_day,
                record.timestamp.date().isoformat(),
                record,
            )
            _accumulate_bucket(self._ledger.by_model, record.model, record)
            _accumulate_bucket(
                self._ledger.by_operation, record.operation, record
            )
            if record.scene_id:
                bucket = _accumulate_bucket(
                    self._ledger.by_scene, record.scene_id, record
                )
                bucket.last_active = record.timestamp
            totals = self._ledger.totals
            totals.calls += 1
            totals.prompt_tokens += record.prompt_tokens
            totals.completion_tokens += record.completion_tokens
            totals.total_tokens += record.total_tokens
            totals.cached_tokens += record.cached_tokens
            totals.cost_usd = round(
                totals.cost_usd + (record.cost_usd or 0.0), 8
            )
            self._ledger.recent.insert(0, record)
        self._trim()
        self._dirty = True

    def _trim(self) -> None:
        now = datetime.now(UTC)
        day_cutoff = (now - timedelta(days=BY_DAY_LIMIT_DAYS)).date().isoformat()
        self._ledger.by_day = {
            key: value
            for key, value in self._ledger.by_day.items()
            if key >= day_cutoff
        }
        scene_cutoff = now - timedelta(days=BY_SCENE_LIMIT_DAYS)
        kept = [
            (key, value)
            for key, value in self._ledger.by_scene.items()
            if value.last_active is None or value.last_active >= scene_cutoff
        ]
        kept.sort(
            key=lambda item: (
                item[1].last_active is not None,
                item[1].last_active or datetime.min.replace(tzinfo=UTC),
            ),
            reverse=True,
        )
        self._ledger.by_scene = dict(kept[:BY_SCENE_LIMIT_COUNT])
        self._ledger.recent = self._ledger.recent[:RECENT_LIMIT]


def _period_cutoff(period: UsagePeriod) -> datetime | None:
    now = datetime.now(UTC)
    if period == "today":
        return datetime(now.year, now.month, now.day, tzinfo=UTC)
    if period == "7d":
        return now - timedelta(days=7)
    if period == "30d":
        return now - timedelta(days=30)
    return None


def _accumulate_bucket(
    groups: dict[str, UsageBucket],
    key: str,
    record: UsageRecord,
) -> UsageBucket:
    bucket = groups.get(key)
    if bucket is None:
        bucket = UsageBucket()
        groups[key] = bucket
    bucket.calls += 1
    bucket.prompt_tokens += record.prompt_tokens
    bucket.completion_tokens += record.completion_tokens
    bucket.total_tokens += record.total_tokens
    bucket.cached_tokens += record.cached_tokens
    bucket.cost_usd = round(bucket.cost_usd + (record.cost_usd or 0.0), 8)
    return bucket


def _summarize(records: list[UsageRecord], currency: str) -> UsageSummary:
    calls = len(records)
    prompt = sum(record.prompt_tokens for record in records)
    completion = sum(record.completion_tokens for record in records)
    total = sum(record.total_tokens for record in records)
    cached = sum(record.cached_tokens for record in records)
    known = [record for record in records if record.cost_usd is not None]
    cost = round(sum(record.cost_usd or 0.0 for record in records), 8)
    by_operation: dict[str, OperationUsage] = {}
    for record in records:
        entry = by_operation.setdefault(record.operation, OperationUsage())
        entry.calls += 1
        entry.total_tokens += record.total_tokens
        entry.cost_usd = round(entry.cost_usd + (record.cost_usd or 0.0), 8)
    if calls == 0:
        status: Literal["configured", "partial", "unconfigured"] = "configured"
    elif len(known) == calls:
        status = "configured"
    elif known:
        status = "partial"
    else:
        status = "unconfigured"
    return UsageSummary(
        calls=calls,
        prompt_tokens=prompt,
        completion_tokens=completion,
        total_tokens=total,
        cached_tokens=cached,
        cache_hit_rate=round(cached / prompt, 4) if prompt > 0 else 0.0,
        cost_usd=cost,
        currency=currency,
        pricing_status=status,
        by_operation=by_operation,
    )


def _summarize_from_ledger(
    ledger: UsageLedger,
    pricing: PricingTable,
) -> UsageSummary:
    totals = ledger.totals
    tracked_models = [
        model for model, bucket in ledger.by_model.items() if bucket.calls > 0
    ]
    configured_models = [
        model for model in tracked_models if pricing.resolve(model) is not None
    ]
    if not tracked_models or len(configured_models) == len(tracked_models):
        pricing_status: Literal["configured", "partial", "unconfigured"] = (
            "configured"
        )
    elif configured_models:
        pricing_status = "partial"
    else:
        pricing_status = "unconfigured"
    by_operation: dict[str, OperationUsage] = {}
    for key, bucket in ledger.by_operation.items():
        by_operation[key] = OperationUsage(
            calls=bucket.calls,
            total_tokens=bucket.total_tokens,
            cost_usd=bucket.cost_usd,
        )
    return UsageSummary(
        calls=totals.calls,
        prompt_tokens=totals.prompt_tokens,
        completion_tokens=totals.completion_tokens,
        total_tokens=totals.total_tokens,
        cached_tokens=totals.cached_tokens,
        cache_hit_rate=(
            round(totals.cached_tokens / totals.prompt_tokens, 4)
            if totals.prompt_tokens > 0
            else 0.0
        ),
        cost_usd=totals.cost_usd,
        currency=pricing.currency,
        pricing_status=pricing_status,
        by_operation=by_operation,
    )
