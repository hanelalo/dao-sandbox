export function urgencyLevel(hours: number): 'calm' | 'tense' | 'critical' {
  if (hours <= 12) return 'critical'
  if (hours <= 48) return 'tense'
  return 'calm'
}

export function formatDate(iso: string): string {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  return new Intl.DateTimeFormat('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  }).format(date)
}

export function sceneModeLabel(mode: 'NORMAL' | 'DUNGEON'): string {
  return mode === 'DUNGEON' ? '秘境副本' : '常规场景'
}

export function shortId(id: string): string {
  const parts = id.split('_')
  return parts.length > 1 ? (parts.at(-1) ?? id) : id
}

/* ------------------------------- V1.5 usage ------------------------------ */

export function formatTokens(value: number): string {
  return new Intl.NumberFormat('en-US').format(Math.max(0, value))
}

export function formatCost(
  value: number | null | undefined,
  currency = 'USD',
): string {
  if (value === null || value === undefined || Number.isNaN(value)) {
    return '未配置价格'
  }
  const symbol = currency === 'USD' ? '$' : `${currency} `
  return `${symbol}${value.toFixed(4)}`
}

export function formatPercent(rate: number): string {
  if (!Number.isFinite(rate)) return '0.0%'
  return `${(Math.max(0, Math.min(1, rate)) * 100).toFixed(1)}%`
}

export function formatDuration(ms: number): string {
  if (ms >= 1000) return `${(ms / 1000).toFixed(1)}s`
  return `${Math.round(ms)}ms`
}

export interface UsageLike {
  calls: number
  total_tokens: number
  cached_tokens: number
  cache_hit_rate: number
  cost_usd: number
  pricing_status: 'configured' | 'partial' | 'unconfigured'
}

export function formatUsageBrief(usage: UsageLike): string {
  if (usage.calls === 0) return '本轮未调用模型'
  const cost =
    usage.pricing_status === 'unconfigured'
      ? '费用未配置'
      : `≈ ${formatCost(usage.cost_usd)}`
  return `${cost} · ${formatTokens(usage.total_tokens)} tokens · 缓存 ${formatPercent(
    usage.cache_hit_rate,
  )}`
}
