import {
  AlertTriangle,
  Check,
  FastForward,
  Loader2,
  ShieldCheck,
  Users,
} from 'lucide-react'
import { useEffect, useState } from 'react'
import { toast } from 'sonner'
import { CharacterAvatar } from '@/components/character-avatar'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { api } from '@/lib/api'
import { cn } from '@/lib/utils'
import { useSandboxStore } from '@/store/sandbox-store'
import type {
  TimeskipPreviewResponse,
  WorldSimTimeskipRequest,
} from '@/types/api'

interface TimeskipDialogProps {
  onConfirm: (request: WorldSimTimeskipRequest) => Promise<boolean>
}

export function TimeskipDialog({ onConfirm }: TimeskipDialogProps) {
  const open = useSandboxStore((state) => state.timeskipDialogOpen)
  const initialDays = useSandboxStore((state) => state.timeskipDialogDays)
  const close = useSandboxStore((state) => state.closeTimeskipDialog)
  const characters = useSandboxStore((state) => state.characters)
  const isTimeskipping = useSandboxStore((state) => state.isTimeskipping)

  const [daysInput, setDaysInput] = useState(String(initialDays))
  const [maxCallsInput, setMaxCallsInput] = useState('24')
  const [includeIds, setIncludeIds] = useState<string[]>([])
  const [excludeIds, setExcludeIds] = useState<string[]>([])
  const [preview, setPreview] = useState<TimeskipPreviewResponse | null>(null)
  const [loadingPreview, setLoadingPreview] = useState(false)

  useEffect(() => {
    if (!open) return
    setDaysInput(String(initialDays))
    setIncludeIds([])
    setExcludeIds([])
  }, [open, initialDays])

  const parsedDays = Math.min(
    365,
    Math.max(1, Number.parseInt(daysInput, 10) || 1),
  )
  const parsedMaxCalls = Number.parseInt(maxCallsInput, 10)
  const effectiveMaxCalls =
    Number.isFinite(parsedMaxCalls) && parsedMaxCalls >= 1
      ? Math.min(200, parsedMaxCalls)
      : 24

  useEffect(() => {
    if (!open) return
    let cancelled = false
    setLoadingPreview(true)
    api
      .previewTimeskip({
        days: parsedDays,
        include_character_ids: includeIds,
        exclude_character_ids: excludeIds,
        max_calls: effectiveMaxCalls,
      })
      .then((res) => {
        if (!cancelled) setPreview(res)
      })
      .catch((error: unknown) => {
        if (!cancelled) {
          toast.error(
            error instanceof Error ? error.message : '获取快进预估失败',
          )
        }
      })
      .finally(() => {
        if (!cancelled) setLoadingPreview(false)
      })
    return () => {
      cancelled = true
    }
  }, [open, parsedDays, includeIds, excludeIds, effectiveMaxCalls])

  const aliveChars = characters.filter((c) => c.status.alive)
  const l0Set = new Set(preview?.l0_character_ids ?? [])
  const degradedSet = new Set(preview?.degraded_character_ids ?? [])
  const l1ActiveSet = new Set(
    (preview?.l1_character_ids ?? []).filter((id) => !degradedSet.has(id)),
  )

  const toggleCharacterL1 = (charId: string, defaultIsL1: boolean) => {
    if (l0Set.has(charId)) return
    const currentlyIncluded =
      includeIds.includes(charId) ||
      (defaultIsL1 && !excludeIds.includes(charId))
    if (currentlyIncluded) {
      setIncludeIds((prev) => prev.filter((id) => id !== charId))
      if (defaultIsL1) {
        setExcludeIds((prev) =>
          prev.includes(charId) ? prev : [...prev, charId],
        )
      }
    } else {
      setExcludeIds((prev) => prev.filter((id) => id !== charId))
      if (!defaultIsL1) {
        setIncludeIds((prev) =>
          prev.includes(charId) ? prev : [...prev, charId],
        )
      }
    }
  }

  const handleSubmit = async () => {
    const ok = await onConfirm({
      days: parsedDays,
      include_character_ids: includeIds,
      exclude_character_ids: excludeIds,
      max_calls: effectiveMaxCalls,
    })
    if (ok) close()
  }

  return (
    <Dialog open={open} onOpenChange={(next) => (!next ? close() : undefined)}>
      <DialogContent className="flex max-h-[88vh] max-w-2xl flex-col overflow-hidden">
        <DialogHeader className="shrink-0">
          <DialogTitle className="flex items-center gap-2">
            <FastForward className="size-4 text-gold" />
            分级世界模拟 · 快进预算确认
          </DialogTitle>
          <DialogDescription>
            系统按 LOD 分级推演镜头外世界（L2 势力意志 + L1 主要角色议程 +
            确定性冲突检测），写入角色前均经观察者二次安检。
          </DialogDescription>
        </DialogHeader>

        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto pr-1">
          <div className="grid grid-cols-2 gap-3">
            <div className="space-y-1.5">
              <Label htmlFor="sim-days">快进天数（1–365）</Label>
              <Input
                id="sim-days"
                value={daysInput}
                onChange={(e) => setDaysInput(e.target.value)}
                inputMode="numeric"
                className="h-8 font-mono"
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="sim-budget">调用预算上限（TIMESKIP_MAX_CALLS）</Label>
              <Input
                id="sim-budget"
                value={maxCallsInput}
                onChange={(e) => setMaxCallsInput(e.target.value)}
                inputMode="numeric"
                className="h-8 font-mono"
              />
            </div>
          </div>

          {preview?.blocked_reason ? (
            <div className="flex items-start gap-2 rounded-sm border border-cinnabar/45 bg-cinnabar/10 p-3 text-[12px] text-[hsl(var(--cinnabar-bright))]">
              <AlertTriangle className="mt-0.5 size-4 shrink-0" />
              <div>
                <div className="font-medium">当前不可执行世界模拟快进</div>
                <p className="mt-0.5 text-[11px] opacity-90">
                  {preview.blocked_reason}
                </p>
              </div>
            </div>
          ) : null}

          {preview &&
          preview.suspended_scene_ids &&
          preview.suspended_scene_ids.length > 0 ? (
            <div className="flex items-start gap-2 rounded-sm border border-amber-600/35 bg-amber-500/10 p-2.5 text-[11px] text-amber-800 dark:border-amber-500/35 dark:text-amber-200">
              <ShieldCheck className="mt-0.5 size-3.5 shrink-0" />
              <div>
                存在 {preview.suspended_scene_ids.length} 个已挂起舞台（
                {preview.suspended_scene_ids.join('、')}
                ）：其参与者（已归入 L0 冻结）与副本倒计时将在快进期间保持冻结。
              </div>
            </div>
          ) : null}

          <div className="grid grid-cols-3 gap-2 rounded-sm border border-border/70 bg-surface p-3">
            <div>
              <div className="text-[9.5px] uppercase tracking-[0.18em] text-muted-foreground">
                预估 LLM 调用
              </div>
              <div className="mt-0.5 font-mono text-lg text-gold">
                {loadingPreview ? '…' : (preview?.estimated_calls ?? 0)}
                <span className="text-[11px] text-muted-foreground">
                  {' '}
                  / {preview?.max_calls ?? effectiveMaxCalls}
                </span>
              </div>
            </div>
            <div>
              <div className="text-[9.5px] uppercase tracking-[0.18em] text-muted-foreground">
                L2 势力批次
              </div>
              <div className="mt-0.5 font-mono text-[13px] text-foreground/85">
                {preview?.l2_faction_ids.length ?? 0} 势力（
                {preview?.l2_batches.length ?? 0} 批）
              </div>
            </div>
            <div>
              <div className="text-[9.5px] uppercase tracking-[0.18em] text-muted-foreground">
                L1 / L3 角色分布
              </div>
              <div className="mt-0.5 font-mono text-[13px] text-foreground/85">
                L1 {l1ActiveSet.size} · L3 {preview?.l3_character_ids.length ?? 0}
              </div>
            </div>
          </div>

          {preview && preview.degraded_character_ids.length > 0 ? (
            <div className="rounded-sm border border-amber-600/35 bg-amber-500/10 p-2.5 text-[11px] text-amber-800 dark:border-amber-500/35 dark:text-amber-200">
              <div className="font-medium">
                预算降级名单（{preview.degraded_character_ids.length} 名降为 L3
                附带描述，不额外消耗调用）：
              </div>
              <div className="mt-1 flex flex-wrap gap-1">
                {preview.degraded_character_ids.map((cid) => {
                  const char = characters.find((c) => c.id === cid)
                  return (
                    <Badge key={cid} variant="secondary" className="text-[10px]">
                      {char?.immutable_core.name ?? cid}
                    </Badge>
                  )
                })}
              </div>
            </div>
          ) : null}

          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <span className="flex items-center gap-1.5 text-[10px] uppercase tracking-[0.2em] text-gold/75">
                <Users className="size-3" />
                手动调整本次 L1 参演角色（{aliveChars.length} 名存活）
              </span>
              <span className="text-[9.5px] text-muted-foreground/85">
                未勾选者按 L3 附带描述处理
              </span>
            </div>
            <div className="grid max-h-[220px] grid-cols-1 gap-1.5 overflow-y-auto sm:grid-cols-2">
              {aliveChars.map((char) => {
                const isL0 = l0Set.has(char.id)
                const defaultL1 =
                  char.tier_level === 'protagonist' ||
                  char.tier_level === 'major' ||
                  !char.tier_level
                const selected =
                  !isL0 &&
                  (includeIds.includes(char.id) ||
                    (defaultL1 && !excludeIds.includes(char.id)))
                const isDegraded = degradedSet.has(char.id)

                return (
                  <button
                    key={char.id}
                    type="button"
                    disabled={isL0 || isTimeskipping}
                    onClick={() => toggleCharacterL1(char.id, defaultL1)}
                    className={cn(
                      'flex items-center gap-2 rounded-sm border px-2.5 py-1.5 text-left transition-colors',
                      selected
                        ? 'border-gold/45 bg-gold/[0.06]'
                        : 'border-border/60 hover:border-border',
                      isL0 && 'cursor-not-allowed opacity-45',
                    )}
                  >
                    <span
                      className={cn(
                        'flex size-3.5 shrink-0 items-center justify-center rounded-[2px] border',
                        selected
                          ? 'border-gold bg-gold text-primary-foreground'
                          : 'border-border',
                      )}
                    >
                      {selected ? <Check className="size-2.5" /> : null}
                    </span>
                    <CharacterAvatar character={char} size="xs" />
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-1.5">
                        <span className="truncate text-[11.5px] text-foreground/90">
                          {char.immutable_core.name}
                        </span>
                        <Badge variant="secondary" className="text-[8.5px]">
                          {char.tier_level ?? 'major'}
                        </Badge>
                        {isL0 ? (
                          <Badge variant="cinnabar" className="text-[8.5px]">
                            L0在台
                          </Badge>
                        ) : isDegraded ? (
                          <Badge variant="default" className="text-[8.5px]">
                            降级L3
                          </Badge>
                        ) : null}
                      </div>
                      <div className="truncate text-[9.5px] text-muted-foreground/85">
                        {char.location} · {char.progression.tier}
                      </div>
                    </div>
                  </button>
                )
              })}
            </div>
          </div>

          <div className="flex items-center gap-1.5 text-[10px] text-muted-foreground/85">
            <ShieldCheck className="size-3.5 text-jade" />
            死亡、易主、破境、势力变动与秘密公开化只进入提案队列，不会自动改写存档。
          </div>
        </div>

        <DialogFooter className="shrink-0 border-t border-border/60 pt-3">
          <Button
            variant="ghost"
            onClick={close}
            disabled={isTimeskipping}
          >
            取消
          </Button>
          <Button
            variant="gold"
            disabled={
              isTimeskipping ||
              loadingPreview ||
              Boolean(preview?.blocked_reason)
            }
            onClick={() => void handleSubmit()}
          >
            {isTimeskipping ? (
              <Loader2 className="size-3.5 animate-spin" />
            ) : (
              <FastForward className="size-3.5" />
            )}
            {isTimeskipping ? '模拟推演中…' : `推进 ${parsedDays} 天`}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
