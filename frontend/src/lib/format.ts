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
