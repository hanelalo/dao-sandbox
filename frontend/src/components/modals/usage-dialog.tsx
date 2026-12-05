import {
  Activity,
  AlertTriangle,
  Coins,
  Gauge,
  RefreshCw,
} from 'lucide-react'
import { useEffect, useState } from 'react'
import { Badge } from '@/components/ui/badge'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { api } from '@/lib/api'
import {
  formatCost,
  formatDate,
  formatDuration,
  formatPercent,
  formatTokens,
} from '@/lib/format'
import { cn } from '@/lib/utils'
import { useSandboxStore } from '@/store/sandbox-store'
import type {
  PricingStatusResponse,
  UsageGroupBy,
  UsagePeriod,
  UsageRecord,
  UsageReport,
} from '@/types/api'

const PERIODS: Array<{ value: UsagePeriod; label: string }> = [
  { value: 'today', label: '今日' },
  { value: '7d', label: '7 天' },
  { value: '30d', label: '30 天' },
  { value: 'all', label: '全部' },
]

const GROUPS: Array<{ value: UsageGroupBy; label: string }> = [
  { value: 'day', label: '按天' },
  { value: 'operation', label: '按操作' },
  { value: 'model', label: '按模型' },
  { value: 'scene', label: '按场景' },
]

const OPERATION_LABELS: Record<string, string> = {
  pick_actor: '选角',
  char_act: '角色演戏',
  referee: '物理裁判',
  reflect: '复盘',
  evolution: '蜕变',
  aftermath_summary: '余波综述',
  aftermath_rumors: '余波传闻',
  daily_brief: '日常简报',
  writer: '离线成文',
  next_turn: '本轮推演',
  settle: '喊卡结算',
  timeskip: '宏观快进',
  manual_probe: '手动探针',
  unknown: '未标注',
}

function operationLabel(operation: string): string {
  return OPERATION_LABELS[operation] ?? operation
}

export function UsageDialog() {
  const open = useSandboxStore((state) => state.usageOpen)
  const setOpen = useSandboxStore((state) => state.setUsageOpen)
  const [period, setPeriod] = useState<UsagePeriod>('today')
  const [groupBy, setGroupBy] = useState<UsageGroupBy>('operation')
  const [report, setReport] = useState<UsageReport | null>(null)
  const [recent, setRecent] = useState<UsageRecord[]>([])
  const [pricing, setPricing] = useState<PricingStatusResponse | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!open) return
    let cancelled = false
    setLoading(true)
    setError(null)
    Promise.all([
      api.usage(period, groupBy),
      api.usageRecent(80),
      api.usagePricing(),
    ])
      .then(([nextReport, nextRecent, nextPricing]) => {
        if (cancelled) return
        setReport(nextReport)
        setRecent(nextRecent)
        setPricing(nextPricing)
      })
      .catch((reason: unknown) => {
        if (cancelled) return
        setError(reason instanceof Error ? reason.message : '读取消耗失败')
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [open, period, groupBy])

  const summary = report?.summary
  const groupEntries = Object.entries(report?.groups ?? {}).sort(
    (a, b) =>
      b[1].cost_usd - a[1].cost_usd ||
      b[1].total_tokens - a[1].total_tokens ||
      a[0].localeCompare(b[0]),
  )

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent className="max-h-[88vh] max-w-5xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <span className="seal size-7 text-[10px] leading-none">耗</span>
            消耗与成本
          </DialogTitle>
          <DialogDescription>
            只记录 Token、缓存命中、模型、操作与耗时；不记录 Prompt 正文、模型输出或 API Key。
          </DialogDescription>
        </DialogHeader>

        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center rounded-sm border border-border bg-ink-900/60 p-0.5">
            {PERIODS.map((item) => (
              <button
                key={item.value}
                type="button"
                onClick={() => setPeriod(item.value)}
                className={cn(
                  'h-7 rounded-[2px] px-2.5 text-[11px] tracking-wide transition-colors',
                  period === item.value
                    ? 'bg-gold/10 text-gold'
                    : 'text-muted-foreground hover:text-foreground',
                )}
              >
                {item.label}
              </button>
            ))}
          </div>
          <div className="flex items-center rounded-sm border border-border bg-ink-900/60 p-0.5">
            {GROUPS.map((item) => (
              <button
                key={item.value}
                type="button"
                onClick={() => setGroupBy(item.value)}
                className={cn(
                  'h-7 rounded-[2px] px-2.5 text-[11px] tracking-wide transition-colors',
                  groupBy === item.value
                    ? 'bg-gold/10 text-gold'
                    : 'text-muted-foreground hover:text-foreground',
                )}
              >
                {item.label}
              </button>
            ))}
          </div>
          {loading ? (
            <span className="flex items-center gap-1 text-[10px] text-muted-foreground/50">
              <RefreshCw className="size-3 animate-spin" />
              统计中
            </span>
          ) : null}
          {pricing && !pricing.configured ? (
            <Badge variant="cinnabar" className="normal-case tracking-normal">
              <AlertTriangle className="size-2.5" />
              价格未配置
            </Badge>
          ) : null}
        </div>

        {error ? (
          <div className="rounded-sm border border-cinnabar/40 bg-cinnabar/[0.07] px-3 py-2 text-[11px] text-[hsl(var(--cinnabar-bright))]">
            {error}
          </div>
        ) : null}

        <div className="grid gap-2 md:grid-cols-4">
          <Metric
            icon={Activity}
            label="调用次数"
            value={summary ? formatTokens(summary.calls) : '—'}
            hint={`${formatTokens(summary?.prompt_tokens ?? 0)} prompt`}
          />
          <Metric
            icon={Gauge}
            label="总 Token"
            value={summary ? formatTokens(summary.total_tokens) : '—'}
            hint={`${formatTokens(summary?.completion_tokens ?? 0)} completion`}
          />
          <Metric
            icon={Gauge}
            label="缓存命中"
            value={summary ? formatPercent(summary.cache_hit_rate) : '—'}
            hint={`${formatTokens(summary?.cached_tokens ?? 0)} cached`}
          />
          <Metric
            icon={Coins}
            label="预估费用"
            value={
              summary ? formatCost(summary.cost_usd, summary.currency) : '—'
            }
            hint={
              summary?.pricing_status === 'configured'
                ? 'PricingTable 已配置'
                : '部分模型未配置'
            }
          />
        </div>

        <section className="space-y-2">
          <div className="flex items-center justify-between">
            <h3 className="font-display text-[13px] tracking-[0.12em] text-foreground/80">
              分组明细
            </h3>
            <span className="text-[9px] uppercase tracking-[0.22em] text-muted-foreground/40">
              {GROUPS.find((item) => item.value === groupBy)?.label}
            </span>
          </div>
          {groupEntries.length === 0 ? (
            <p className="rounded-sm border border-dashed border-border/60 px-3 py-4 text-[11px] text-muted-foreground/50">
              该时间段内还没有调用记录。
            </p>
          ) : (
            <div className="overflow-hidden rounded-sm border border-border/70">
              <div className="grid grid-cols-[1fr_70px_100px_100px_90px] gap-2 border-b border-border/60 bg-ink-900/50 px-3 py-1.5 text-[9px] uppercase tracking-[0.18em] text-muted-foreground/45">
                <span>键</span>
                <span className="text-right">调用</span>
                <span className="text-right">Token</span>
                <span className="text-right">缓存</span>
                <span className="text-right">费用</span>
              </div>
              <div className="max-h-56 overflow-y-auto">
                {groupEntries.map(([key, bucket]) => (
                  <div
                    key={key}
                    className="grid grid-cols-[1fr_70px_100px_100px_90px] gap-2 border-b border-border/40 px-3 py-1.5 text-[11px] last:border-b-0"
                  >
                    <span className="truncate text-foreground/80">
                      {groupBy === 'operation' ? operationLabel(key) : key}
                    </span>
                    <span className="text-right font-mono text-muted-foreground/70">
                      {formatTokens(bucket.calls)}
                    </span>
                    <span className="text-right font-mono text-muted-foreground/70">
                      {formatTokens(bucket.total_tokens)}
                    </span>
                    <span className="text-right font-mono text-muted-foreground/60">
                      {formatPercent(
                        bucket.prompt_tokens > 0
                          ? bucket.cached_tokens / bucket.prompt_tokens
                          : 0,
                      )}
                    </span>
                    <span className="text-right font-mono text-gold/80">
                      {formatCost(bucket.cost_usd, summary?.currency)}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </section>

        <section className="space-y-2">
          <div className="flex items-center justify-between">
            <h3 className="font-display text-[13px] tracking-[0.12em] text-foreground/80">
              最近调用
            </h3>
            <span className="text-[9px] text-muted-foreground/40">
              最多保留 200 条
            </span>
          </div>
          {recent.length === 0 ? (
            <p className="rounded-sm border border-dashed border-border/60 px-3 py-4 text-[11px] text-muted-foreground/50">
              尚无最近调用。
            </p>
          ) : (
            <div className="max-h-64 overflow-y-auto rounded-sm border border-border/70">
              {recent.map((record) => (
                <div
                  key={record.id}
                  className="grid grid-cols-[110px_1fr_110px_90px_80px] items-center gap-2 border-b border-border/40 px-3 py-1.5 text-[10.5px] last:border-b-0"
                >
                  <span className="font-mono text-muted-foreground/45">
                    {formatDate(record.timestamp)}
                  </span>
                  <span className="min-w-0 truncate">
                    <span className="text-foreground/80">
                      {operationLabel(record.operation)}
                    </span>
                    <span className="ml-1.5 text-muted-foreground/45">
                      {record.model}
                    </span>
                  </span>
                  <span className="text-right font-mono text-muted-foreground/65">
                    {record.usage_available
                      ? `${formatTokens(record.total_tokens)} tok`
                      : 'usage 不可用'}
                  </span>
                  <span className="text-right font-mono text-muted-foreground/55">
                    {record.usage_available
                      ? `缓存 ${formatPercent(record.cache_hit_rate)}`
                      : formatDuration(record.duration_ms)}
                  </span>
                  <span className="text-right font-mono text-gold/75">
                    {record.pricing_status === 'configured'
                      ? formatCost(record.cost_usd, summary?.currency)
                      : '未配置'}
                  </span>
                </div>
              ))}
            </div>
          )}
        </section>

        {pricing ? (
          <section className="rounded-sm border border-border/60 bg-ink-900/40 px-3 py-2.5 text-[10px] leading-relaxed text-muted-foreground/55">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-[9px] uppercase tracking-[0.2em] text-gold/60">
                pricing.json
              </span>
              <span className="font-mono text-muted-foreground/45">
                {pricing.path || '未指定'}
              </span>
              <Badge
                variant={pricing.configured ? 'jade' : 'cinnabar'}
                className="normal-case tracking-normal"
              >
                {pricing.configured ? '已配置' : '未配置'}
              </Badge>
            </div>
            {pricing.models.length > 0 ? (
              <div className="mt-1.5 flex flex-wrap gap-1.5">
                {pricing.models.map((model) => (
                  <span
                    key={model.name}
                    className="rounded-sm border border-border/70 px-1.5 py-0.5 font-mono text-[9.5px] text-muted-foreground/60"
                  >
                    {model.name} · in {model.input_per_1m}/ cached{' '}
                    {model.cached_input_per_1m}/ out {model.output_per_1m} /
                    1m
                  </span>
                ))}
              </div>
            ) : (
              <p className="mt-1.5">
                未知模型只显示 Token，不估算费用。可在根目录编辑
                `backend/pricing.json` 后刷新。
              </p>
            )}
          </section>
        ) : null}
      </DialogContent>
    </Dialog>
  )
}

function Metric({
  icon: Icon,
  label,
  value,
  hint,
}: {
  icon: typeof Activity
  label: string
  value: string
  hint: string
}) {
  return (
    <div className="rounded-sm border border-border/70 panel-surface p-3">
      <div className="flex items-center gap-1.5 text-[9px] uppercase tracking-[0.2em] text-muted-foreground/45">
        <Icon className="size-3 text-gold/60" />
        {label}
      </div>
      <div className="mt-1.5 font-mono text-xl tabular-nums text-foreground/90">
        {value}
      </div>
      <div className="mt-0.5 text-[9.5px] text-muted-foreground/45">
        {hint}
      </div>
    </div>
  )
}
