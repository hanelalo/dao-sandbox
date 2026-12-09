import {
  Check,
  Clock3,
  Loader2,
  Lock,
  Plus,
  SlidersHorizontal,
  Trash2,
} from 'lucide-react'
import { useEffect, useState } from 'react'
import { toast } from 'sonner'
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
import { Textarea } from '@/components/ui/textarea'
import { api } from '@/lib/api'
import { cn } from '@/lib/utils'
import {
  DEFAULT_SCENE_RUNTIME,
  isRuntimeBusy,
  selectCurrentScene,
  useSandboxStore,
} from '@/store/sandbox-store'
import type { HiddenOpportunity, TickingClock } from '@/types/api'

interface LocalStateRow {
  key: string
  name: string
  value: string
}

interface ClockRow {
  id: string
  name: string
  hours: string
  hoursPerTurn: string
  expiryHook: string
  expiredTriggered: boolean
}

interface OpportunityRow {
  id: string
  name: string
  trigger: string
  reward: string
  locked: boolean
}

const newLocalRow = (): LocalStateRow => ({
  key: `row_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`,
  name: '',
  value: '',
})

const newClockId = () => `clk_${Math.random().toString(36).slice(2, 10)}`
const newOppId = () => `opp_${Math.random().toString(36).slice(2, 8)}`

function splitLines(value: string): string[] {
  return Array.from(
    new Set(
      value
        .split(/\r?\n|、/)
        .map((item) => item.trim())
        .filter(Boolean),
    ),
  )
}

export function EditSceneDialog() {
  const open = useSandboxStore((state) => state.editSceneOpen)
  const setOpen = useSandboxStore((state) => state.setEditSceneOpen)
  const scene = useSandboxStore(selectCurrentScene)
  const scenes = useSandboxStore((state) => state.scenes)
  const sceneStates = useSandboxStore((state) => state.sceneStates)
  const characters = useSandboxStore((state) => state.characters)
  const updateScene = useSandboxStore((state) => state.updateScene)
  const isTimeskipping = useSandboxStore((state) => state.isTimeskipping)
  const currentRt = scene
    ? (sceneStates[scene.scene_id] ?? DEFAULT_SCENE_RUNTIME)
    : DEFAULT_SCENE_RUNTIME
  const busy = isTimeskipping || isRuntimeBusy(currentRt)

  const [location, setLocation] = useState('')
  const [activeIds, setActiveIds] = useState<string[]>([])
  const [overrideRules, setOverrideRules] = useState('')
  const [hiddenTruth, setHiddenTruth] = useState('')
  const [secretKeywords, setSecretKeywords] = useState('')
  const [localRows, setLocalRows] = useState<LocalStateRow[]>([])
  const [clockRows, setClockRows] = useState<ClockRow[]>([])
  const [oppRows, setOppRows] = useState<OpportunityRow[]>([])
  const [submitting, setSubmitting] = useState(false)

  useEffect(() => {
    if (!open || !scene) return
    const exitedSet = new Set(scene.exited_participants ?? [])
    const triggeredSet = new Set(
      scene.events
        .map((event) => event.triggered_opportunity_id)
        .filter((id): id is string => Boolean(id)),
    )
    setLocation(scene.location)
    setActiveIds(scene.participants.filter((id) => !exitedSet.has(id)))
    setOverrideRules(scene.override_rules ?? '')
    setHiddenTruth(scene.hidden_truth ?? '')
    setSecretKeywords(scene.secret_keywords.join('\n'))
    setLocalRows(
      Object.entries(scene.local_state).map(([name, value]) => ({
        ...newLocalRow(),
        name,
        value: typeof value === 'string' ? value : JSON.stringify(value),
      })),
    )
    setClockRows(
      scene.ticking_clocks.map((clock) => ({
        id: clock.id,
        name: clock.name,
        hours: String(clock.remaining_hours),
        hoursPerTurn: String(clock.hours_per_turn ?? 0),
        expiryHook: clock.expiry_hook ?? '',
        expiredTriggered: Boolean(clock.expired_triggered),
      })),
    )
    setOppRows(
      scene.hidden_opportunities.map((opp) => ({
        id: opp.id,
        name: opp.name,
        trigger: opp.trigger_condition,
        reward: opp.reward,
        locked: triggeredSet.has(opp.id),
      })),
    )
    setSubmitting(false)
  }, [open, scene])

  if (!scene) return null

  const exitedSet = new Set(scene.exited_participants ?? [])
  const currentActive = scene.participants.filter((id) => !exitedSet.has(id))
  const occupiedOtherByChar = new Map<string, (typeof scenes)[number]>()
  for (const sc of scenes) {
    if (sc.scene_id === scene.scene_id) continue
    if (sc.status !== 'ACTIVE' && sc.status !== 'SUSPENDED') continue
    for (const pid of sc.participants) {
      occupiedOtherByChar.set(pid, sc)
    }
  }

  const toggleCharacter = (id: string) => {
    setActiveIds((current) => {
      if (current.includes(id)) {
        if (current.length <= 1) {
          toast.error('舞台上至少保留 1 名角色')
          return current
        }
        return current.filter((item) => item !== id)
      }
      if (current.length >= 8) {
        toast.error('单场最多同时在场 8 名角色')
        return current
      }
      return [...current, id]
    })
  }

  const submit = async () => {
    if (!location.trim()) {
      toast.error('地点不能为空')
      return
    }
    const aliveSelected = activeIds.filter((id) => {
      const char = characters.find((item) => item.id === id)
      return char?.status.alive !== false
    })
    if (aliveSelected.length === 0) {
      toast.error('改局后必须至少保留 1 名存活角色在场')
      return
    }

    const localStatePayload: Record<string, string> = {}
    for (const row of localRows) {
      const name = row.name.trim()
      const value = row.value.trim()
      if (!name && !value) continue
      if (!name || !value) {
        toast.error('局部布景的名称与内容均不能为空')
        return
      }
      if (name in localStatePayload) {
        toast.error(`局部布景存在重复名称：${name}`)
        return
      }
      localStatePayload[name] = value
    }

    const clocksPayload: TickingClock[] = []
    for (const row of clockRows) {
      const name = row.name.trim()
      if (!name) continue
      const hours = Number.parseInt(row.hours, 10)
      const perTurn = Number.parseInt(row.hoursPerTurn, 10)
      clocksPayload.push({
        id: row.id,
        name,
        remaining_hours: Number.isFinite(hours) ? Math.max(0, hours) : 0,
        hours_per_turn: Number.isFinite(perTurn)
          ? Math.max(0, Math.min(24, perTurn))
          : 0,
        expiry_hook: row.expiryHook.trim() || null,
        expired_triggered:
          Number.isFinite(hours) && hours > 0 ? false : row.expiredTriggered,
      })
    }

    const opportunitiesPayload: HiddenOpportunity[] = []
    for (const row of oppRows) {
      if (!row.name.trim() && !row.trigger.trim() && !row.reward.trim()) {
        if (row.locked) {
          toast.error('已触发的隐藏机缘不可删除')
          return
        }
        continue
      }
      if (!row.name.trim() || !row.trigger.trim() || !row.reward.trim()) {
        toast.error('隐藏机缘的名称、触发条件与奖励均不能为空')
        return
      }
      opportunitiesPayload.push({
        id: row.id,
        name: row.name.trim(),
        trigger_condition: row.trigger.trim(),
        reward: row.reward.trim(),
      })
    }

    const addParticipants = activeIds.filter((id) => !currentActive.includes(id))
    const removeParticipants = currentActive.filter(
      (id) => !activeIds.includes(id),
    )

    setSubmitting(true)
    try {
      const updated = await api.patchScene(scene.scene_id, {
        location: location.trim(),
        override_rules: overrideRules.trim() || null,
        clear_override_rules: overrideRules.trim().length === 0,
        hidden_truth: hiddenTruth.trim() || null,
        clear_hidden_truth: hiddenTruth.trim().length === 0,
        secret_keywords: splitLines(secretKeywords),
        local_state: localStatePayload,
        ticking_clocks: clocksPayload,
        hidden_opportunities: opportunitiesPayload,
        add_participants: addParticipants,
        remove_participants: removeParticipants,
      })
      updateScene(updated)
      setOpen(false)
      toast.success('场内改局已生效')
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '场内改局失败')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent className="flex max-h-[90vh] max-w-xl flex-col gap-0 overflow-hidden p-0">
        <DialogHeader className="shrink-0 px-6 pb-3 pt-5">
          <DialogTitle className="flex items-center gap-2">
            <SlidersHorizontal className="size-4 text-gold" />
            场内改局 · 增减角色
          </DialogTitle>
          <DialogDescription>
            随时拉入新角色进场、让角色中途退场，或动态调整局部布景、倒计时与隐藏机缘。进退场会自动固化事件可见范围，严格守住物理信息隔离。
          </DialogDescription>
        </DialogHeader>

        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-6 py-3">
          <div className="space-y-1.5">
            <div className="flex items-center justify-between">
              <Label>当前在场角色（勾选为在场，取消为退场）</Label>
              <span className="font-mono text-[10px] text-muted-foreground/50">
                {activeIds.length} / 8
              </span>
            </div>
            <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
              {characters.map((character) => {
                const active = activeIds.includes(character.id)
                const wasInScene = scene.participants.includes(character.id)
                const wasExited = exitedSet.has(character.id)
                const dead = !character.status.alive
                const otherScene = occupiedOtherByChar.get(character.id)
                // 死亡角色若已在场可勾选退场，但不可新拉入；已在其他未结算舞台的角色不可拉入。
                const disabled = (dead && !active) || Boolean(otherScene && !active)
                return (
                  <button
                    key={character.id}
                    type="button"
                    disabled={disabled}
                    onClick={() => toggleCharacter(character.id)}
                    className={cn(
                      'flex items-center gap-2 rounded-sm border px-2.5 py-1.5 text-left transition-colors',
                      active
                        ? 'border-gold/45 bg-gold/[0.07]'
                        : 'border-border/60 hover:border-border',
                      disabled && 'cursor-not-allowed opacity-40',
                    )}
                  >
                    <span
                      className={cn(
                        'flex size-3.5 items-center justify-center rounded-[2px] border',
                        active
                          ? 'border-gold bg-gold text-ink-900'
                          : 'border-border',
                      )}
                    >
                      {active ? <Check className="size-2.5" /> : null}
                    </span>
                    <span className="min-w-0 flex-1">
                      <span className="flex items-center gap-1.5 text-[12px] text-foreground/85">
                        <span className="truncate">
                          {character.immutable_core.name}
                        </span>
                        {otherScene ? (
                          <Badge
                            variant="outline"
                            className="px-1 py-0 text-[8.5px]"
                          >
                            已在·{otherScene.location}
                          </Badge>
                        ) : wasExited && !active ? (
                          <Badge
                            variant="outline"
                            className="px-1 py-0 text-[8.5px]"
                          >
                            已退场
                          </Badge>
                        ) : !wasInScene && active ? (
                          <Badge
                            variant="jade"
                            className="px-1 py-0 text-[8.5px]"
                          >
                            新进场
                          </Badge>
                        ) : null}
                      </span>
                      <span className="block text-[9px] tracking-wide text-muted-foreground/50">
                        {character.progression.tier} · {character.status.hp}
                      </span>
                    </span>
                  </button>
                )
              })}
            </div>
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="edit-scene-location">地点</Label>
            <Input
              id="edit-scene-location"
              value={location}
              onChange={(event) => setLocation(event.target.value)}
            />
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="edit-scene-rules">临时规则覆写</Label>
            <Textarea
              id="edit-scene-rules"
              value={overrideRules}
              onChange={(event) => setOverrideRules(event.target.value)}
              placeholder="留空则清除临时规则"
              className="min-h-[52px]"
            />
          </div>

          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <Label>局部环境与场上物件</Label>
              <Button
                variant="ghost"
                size="sm"
                onClick={() =>
                  setLocalRows((current) => [...current, newLocalRow()])
                }
              >
                <Plus className="size-3" />
                添加
              </Button>
            </div>
            {localRows.length === 0 ? (
              <p className="rounded-sm border border-dashed border-border/60 px-3 py-2 text-[10.5px] text-muted-foreground/45">
                暂无局部布景
              </p>
            ) : (
              localRows.map((row) => (
                <div
                  key={row.key}
                  className="space-y-1.5 rounded-sm border border-border/60 p-2"
                >
                  <div className="flex items-center gap-1.5">
                    <Input
                      value={row.name}
                      onChange={(event) =>
                        setLocalRows((current) =>
                          current.map((item) =>
                            item.key === row.key
                              ? { ...item, name: event.target.value }
                              : item,
                          ),
                        )
                      }
                      placeholder="名称"
                      className="h-8 flex-1 text-[11.5px]"
                    />
                    <Button
                      variant="ghost"
                      size="icon-sm"
                      onClick={() =>
                        setLocalRows((current) =>
                          current.filter((item) => item.key !== row.key),
                        )
                      }
                    >
                      <Trash2 className="size-3 text-muted-foreground/60" />
                    </Button>
                  </div>
                  <Input
                    value={row.value}
                    onChange={(event) =>
                      setLocalRows((current) =>
                        current.map((item) =>
                          item.key === row.key
                            ? { ...item, value: event.target.value }
                            : item,
                        ),
                      )
                    }
                    placeholder="内容"
                    className="h-8 text-[11.5px]"
                  />
                </div>
              ))
            )}
          </div>

          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <Label>
                <Clock3 className="mr-1 inline size-3" />
                本场倒计时（支持逐轮流逝与归零危机钩子）
              </Label>
              <Button
                variant="ghost"
                size="sm"
                onClick={() =>
                  setClockRows((current) => [
                    ...current,
                    {
                      id: newClockId(),
                      name: '',
                      hours: '12',
                      hoursPerTurn: '2',
                      expiryHook: '',
                      expiredTriggered: false,
                    },
                  ])
                }
              >
                <Plus className="size-3" />
                添加倒计时
              </Button>
            </div>
            {clockRows.length === 0 ? (
              <p className="rounded-sm border border-dashed border-border/60 px-3 py-2 text-[10.5px] text-muted-foreground/45">
                本场暂无倒计时
              </p>
            ) : (
              clockRows.map((clock) => (
                <div
                  key={clock.id}
                  className="space-y-1.5 rounded-sm border border-border/60 p-2"
                >
                  <div className="flex items-center gap-1.5">
                    <Input
                      value={clock.name}
                      onChange={(event) =>
                        setClockRows((current) =>
                          current.map((item) =>
                            item.id === clock.id
                              ? { ...item, name: event.target.value }
                              : item,
                          ),
                        )
                      }
                      placeholder="倒计时名称"
                      className="h-8 flex-1 text-[11.5px]"
                    />
                    <Input
                      value={clock.hours}
                      onChange={(event) =>
                        setClockRows((current) =>
                          current.map((item) =>
                            item.id === clock.id
                              ? { ...item, hours: event.target.value }
                              : item,
                          ),
                        )
                      }
                      inputMode="numeric"
                      aria-label="剩余小时"
                      title="剩余小时"
                      className="h-8 w-14 text-center font-mono text-[11px]"
                    />
                    <span className="text-[10px] text-muted-foreground/50">
                      h
                    </span>
                    <Input
                      value={clock.hoursPerTurn}
                      onChange={(event) =>
                        setClockRows((current) =>
                          current.map((item) =>
                            item.id === clock.id
                              ? { ...item, hoursPerTurn: event.target.value }
                              : item,
                          ),
                        )
                      }
                      inputMode="numeric"
                      aria-label="每轮扣减小时"
                      title="每轮自动扣减小时（0 表示仅快进或裁判扣减）"
                      className="h-8 w-14 text-center font-mono text-[11px]"
                    />
                    <span className="text-[10px] text-muted-foreground/50">
                      h/轮
                    </span>
                    <Button
                      variant="ghost"
                      size="icon-sm"
                      onClick={() =>
                        setClockRows((current) =>
                          current.filter((item) => item.id !== clock.id),
                        )
                      }
                    >
                      <Trash2 className="size-3 text-muted-foreground/60" />
                    </Button>
                  </div>
                  <Input
                    value={clock.expiryHook}
                    onChange={(event) =>
                      setClockRows((current) =>
                        current.map((item) =>
                          item.id === clock.id
                            ? { ...item, expiryHook: event.target.value }
                            : item,
                        ),
                      )
                    }
                    placeholder="归零危机钩子（可选，归零时自动注入天道危机事件，不得含未公开秘密）"
                    className="h-8 text-[11px]"
                  />
                </div>
              ))
            )}
          </div>

          <div className="space-y-1.5 rounded-sm border border-cinnabar/25 bg-cinnabar/[0.035] p-3">
            <Label
              htmlFor="edit-hidden-truth"
              className="text-[hsl(var(--cinnabar-bright))]"
            >
              本场隐藏真相 · 仅裁判与天道可见
            </Label>
            <Textarea
              id="edit-hidden-truth"
              value={hiddenTruth}
              onChange={(event) => setHiddenTruth(event.target.value)}
              className="min-h-[72px] text-[11.5px]"
            />
            <Label htmlFor="edit-secret-keywords">秘密关键词（每行一个）</Label>
            <Textarea
              id="edit-secret-keywords"
              value={secretKeywords}
              onChange={(event) => setSecretKeywords(event.target.value)}
              className="min-h-[48px] text-[11.5px]"
            />
          </div>

          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <Label>隐藏机缘 · 仅裁判可见</Label>
              <Button
                variant="ghost"
                size="sm"
                onClick={() =>
                  setOppRows((current) => [
                    ...current,
                    {
                      id: newOppId(),
                      name: '',
                      trigger: '',
                      reward: '',
                      locked: false,
                    },
                  ])
                }
              >
                <Plus className="size-3" />
                添加机缘
              </Button>
            </div>
            {oppRows.map((row) => (
              <div
                key={row.id}
                className="space-y-1.5 rounded-sm border border-border/60 bg-white/[0.015] p-2.5"
              >
                <div className="flex items-center justify-between">
                  <Badge
                    variant={row.locked ? 'jade' : 'secondary'}
                    className="normal-case"
                  >
                    {row.locked ? <Lock className="size-2.5" /> : null}
                    {row.id} {row.locked ? '（已触发，不可修改）' : ''}
                  </Badge>
                  {!row.locked ? (
                    <Button
                      variant="ghost"
                      size="icon-sm"
                      onClick={() =>
                        setOppRows((current) =>
                          current.filter((item) => item.id !== row.id),
                        )
                      }
                    >
                      <Trash2 className="size-3 text-muted-foreground/60" />
                    </Button>
                  ) : null}
                </div>
                <Input
                  value={row.name}
                  disabled={row.locked}
                  onChange={(event) =>
                    setOppRows((current) =>
                      current.map((item) =>
                        item.id === row.id
                          ? { ...item, name: event.target.value }
                          : item,
                      ),
                    )
                  }
                  placeholder="机缘名称"
                  className="h-8 text-[11.5px]"
                />
                <Input
                  value={row.trigger}
                  disabled={row.locked}
                  onChange={(event) =>
                    setOppRows((current) =>
                      current.map((item) =>
                        item.id === row.id
                          ? { ...item, trigger: event.target.value }
                          : item,
                      ),
                    )
                  }
                  placeholder="触发条件"
                  className="h-8 text-[11.5px]"
                />
                <Input
                  value={row.reward}
                  disabled={row.locked}
                  onChange={(event) =>
                    setOppRows((current) =>
                      current.map((item) =>
                        item.id === row.id
                          ? { ...item, reward: event.target.value }
                          : item,
                      ),
                    )
                  }
                  placeholder="奖励"
                  className="h-8 text-[11.5px]"
                />
              </div>
            ))}
          </div>
        </div>

        <DialogFooter className="shrink-0 border-t border-border/60 bg-card px-6 py-3">
          <Button
            variant="ghost"
            onClick={() => setOpen(false)}
            disabled={submitting}
          >
            取消
          </Button>
          <Button
            variant="gold"
            onClick={() => void submit()}
            disabled={submitting || busy}
          >
            {submitting ? (
              <Loader2 className="size-3.5 animate-spin" />
            ) : (
              <SlidersHorizontal className="size-3.5" />
            )}
            保存改局
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
