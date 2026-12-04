import { Check, Flame, Loader2, Plus, ScrollText, Trash2 } from 'lucide-react'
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
import { useSandboxStore } from '@/store/sandbox-store'
import type { HiddenOpportunity, SceneMode } from '@/types/api'

interface OpportunityDraft {
  key: string
  name: string
  trigger: string
  reward: string
}

const EMPTY_OPPORTUNITY = (): OpportunityDraft => ({
  key: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
  name: '',
  trigger: '',
  reward: '',
})

export function CreateSceneDialog() {
  const open = useSandboxStore((state) => state.createSceneOpen)
  const prefill = useSandboxStore((state) => state.createScenePrefill)
  const closeCreateScene = useSandboxStore((state) => state.closeCreateScene)
  const characters = useSandboxStore((state) => state.characters)
  const addScene = useSandboxStore((state) => state.addScene)
  const selectScene = useSandboxStore((state) => state.selectScene)

  const [mode, setMode] = useState<SceneMode>('DUNGEON')
  const [location, setLocation] = useState('')
  const [participants, setParticipants] = useState<string[]>([])
  const [conflict, setConflict] = useState('')
  const [rules, setRules] = useState('')
  const [opportunities, setOpportunities] = useState<OpportunityDraft[]>([])
  const [submitting, setSubmitting] = useState(false)
  const [minParticipants, setMinParticipants] = useState(2)
  const [maxParticipants, setMaxParticipants] = useState(5)

  // 余韵小剧场（NORMAL + prefill 1~2 人）按 PRD 4.4 收窄；
  // 副本仍按 docs/04 要求至少 2 人。
  const requiredParticipants =
    mode === 'DUNGEON' ? Math.max(2, minParticipants) : minParticipants
  const participantLimit = Math.max(
    requiredParticipants,
    Math.min(5, maxParticipants),
  )

  useEffect(() => {
    if (!open) return
    const snapshot = useSandboxStore.getState()
    const roster = snapshot.characters
    const fallbackLocation =
      prefill?.location ||
      Object.keys(snapshot.world?.dynamic_state.locations ?? {})[0] ||
      '秘境石室'
    const aliveIds = prefill?.participants?.filter((id) =>
      roster.some((char) => char.id === id && char.status.alive),
    )
    const nextMin = Math.min(5, Math.max(1, prefill?.minParticipants ?? 2))
    const nextMax = Math.max(
      nextMin,
      Math.min(5, prefill?.maxParticipants ?? 5),
    )
    setMode(prefill?.mode ?? 'DUNGEON')
    setLocation(fallbackLocation)
    setParticipants(
      aliveIds && aliveIds.length > 0 ? aliveIds.slice(0, nextMax) : [],
    )
    setConflict(prefill?.initial_conflict ?? '')
    setRules(prefill?.override_rules ?? '')
    setOpportunities(
      prefill?.mode === 'NORMAL' ? [] : [EMPTY_OPPORTUNITY()],
    )
    setMinParticipants(nextMin)
    setMaxParticipants(nextMax)
    setSubmitting(false)
  }, [open, prefill])

  const toggleParticipant = (id: string) => {
    setParticipants((current) => {
      if (current.includes(id)) {
        return current.filter((item) => item !== id)
      }
      if (current.length >= participantLimit) {
        toast.error(`本场最多 ${participantLimit} 名参与者`)
        return current
      }
      return [...current, id]
    })
  }

  const updateOpportunity = (
    key: string,
    field: 'name' | 'trigger' | 'reward',
    value: string,
  ) => {
    setOpportunities((current) =>
      current.map((item) =>
        item.key === key ? { ...item, [field]: value } : item,
      ),
    )
  }

  const submit = async () => {
    if (participants.length < requiredParticipants) {
      toast.error(`至少选择 ${requiredParticipants} 名在场角色（最多 5 人）`)
      return
    }
    if (!location.trim() || !conflict.trim()) {
      toast.error('地点与初始冲突不能为空')
      return
    }

    let hidden: HiddenOpportunity[] = []
    if (mode === 'DUNGEON') {
      const activeDrafts = opportunities.filter(
        (item) =>
          item.name.trim() || item.trigger.trim() || item.reward.trim(),
      )
      for (const draft of activeDrafts) {
        if (!draft.name.trim() || !draft.trigger.trim() || !draft.reward.trim()) {
          toast.error('隐藏机缘的名称、触发条件与奖励均不能为空')
          return
        }
      }
      hidden = activeDrafts.map((draft, index) => ({
        id: `opp_${index + 1}`,
        name: draft.name.trim(),
        trigger_condition: draft.trigger.trim(),
        reward: draft.reward.trim(),
      }))
    }

    setSubmitting(true)
    try {
      const scene = await api.createScene({
        mode,
        location: location.trim(),
        participants,
        initial_conflict: conflict.trim(),
        override_rules:
          mode === 'DUNGEON' ? rules.trim() || null : null,
        hidden_opportunities: hidden,
      })
      addScene(scene)
      selectScene(scene.scene_id)
      closeCreateScene()
      toast.success(`《${scene.location}》已开台`)
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '创建场景失败')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next) closeCreateScene()
      }}
    >
      <DialogContent className="flex max-h-[90vh] max-w-xl flex-col gap-0 overflow-hidden p-0">
        <DialogHeader className="shrink-0 px-6 pb-3 pt-5">
          <DialogTitle className="flex items-center gap-2">
            <span className="seal size-7 text-[10px] leading-none">幕</span>
            开启新场景 / 副本
          </DialogTitle>
          <DialogDescription>
            {prefill?.reason
              ? prefill.reason
              : '拉人入戏，设定初始冲突；副本模式可覆写临时规则并埋下仅裁判可见的隐藏机缘。'}
          </DialogDescription>
        </DialogHeader>

        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-6 py-3">
          <div className="grid grid-cols-2 gap-1.5">
            {(
              [
                {
                  value: 'NORMAL',
                  label: '常规场景',
                  icon: ScrollText,
                  hint: '日常交锋 / 对话',
                },
                {
                  value: 'DUNGEON',
                  label: '秘境副本',
                  icon: Flame,
                  hint: '覆写规则 / 隐藏机缘',
                },
              ] as const
            ).map((option) => {
              const Icon = option.icon
              const active = mode === option.value
              return (
                <button
                  key={option.value}
                  type="button"
                  onClick={() => setMode(option.value)}
                  className={cn(
                    'rounded-sm border px-3 py-2 text-left transition-colors',
                    active
                      ? 'border-gold/45 bg-gold/[0.07]'
                      : 'border-border/70 hover:border-border',
                  )}
                >
                  <div className="flex items-center gap-1.5 text-[12px] text-foreground/85">
                    <Icon className="size-3.5 text-gold/60" />
                    {option.label}
                    {active ? (
                      <Check className="ml-auto size-3.5 text-gold" />
                    ) : null}
                  </div>
                  <div className="mt-0.5 text-[9.5px] tracking-wide text-muted-foreground/45">
                    {option.hint}
                  </div>
                </button>
              )
            })}
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="scene-location">地点</Label>
            <Input
              id="scene-location"
              value={location}
              onChange={(event) => setLocation(event.target.value)}
              placeholder="例：秘境石室"
            />
          </div>

          <div className="space-y-1.5">
            <div className="flex items-center justify-between">
              <Label>参与角色</Label>
              <span className="text-[9px] tracking-[0.16em] text-muted-foreground/45">
                {participants.length} / {participantLimit}
              </span>
            </div>
            <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
              {characters.map((character) => {
                const active = participants.includes(character.id)
                const dead = !character.status.alive
                return (
                  <button
                    key={character.id}
                    type="button"
                    disabled={dead}
                    onClick={() => toggleParticipant(character.id)}
                    className={cn(
                      'flex items-center gap-2 rounded-sm border px-2.5 py-1.5 text-left transition-colors',
                      active
                        ? 'border-gold/45 bg-gold/[0.07]'
                        : 'border-border/60 hover:border-border',
                      dead && 'cursor-not-allowed opacity-40',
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
                    <span className="min-w-0">
                      <span className="block truncate text-[12px] text-foreground/85">
                        {character.immutable_core.name}
                      </span>
                      <span className="block text-[9px] tracking-wide text-muted-foreground/50">
                        {character.progression.tier} ·{' '}
                        {character.status.hp}
                      </span>
                    </span>
                  </button>
                )
              })}
            </div>
            <p className="text-[9px] leading-relaxed text-muted-foreground/40">
              {requiredParticipants === 1
                ? `余韵小剧场允许 1~${participantLimit} 人开演。`
                : `至少 ${requiredParticipants} 人、最多 ${participantLimit} 人；从时间轴“拉入舞台”只会预填 1 人，请再勾选至少 1 名对手/同伴。`}
            </p>
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="scene-conflict">初始冲突</Label>
            <Textarea
              id="scene-conflict"
              value={conflict}
              onChange={(event) => setConflict(event.target.value)}
              placeholder="例：石室中央有一瓶筑基丹，两人同时抵达，门口开始出现毒瘴。"
              className="min-h-[70px]"
            />
          </div>

          {mode === 'DUNGEON' ? (
            <>
              <div className="space-y-1.5">
                <Label htmlFor="scene-rules">临时规则覆写</Label>
                <Textarea
                  id="scene-rules"
                  value={rules}
                  onChange={(event) => setRules(event.target.value)}
                  placeholder="例：秘境内传音符失效；灵力消耗加倍。"
                  className="min-h-[52px]"
                />
              </div>

              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <Label>隐藏机缘 · 仅裁判可见</Label>
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() =>
                      setOpportunities((current) => [
                        ...current,
                        EMPTY_OPPORTUNITY(),
                      ])
                    }
                  >
                    <Plus className="size-3" />
                    添加
                  </Button>
                </div>
                {opportunities.length === 0 ? (
                  <p className="rounded-sm border border-dashed border-border/60 px-3 py-2 text-[10.5px] text-muted-foreground/45">
                    本场未布置隐藏机缘。角色 Prompt 不会看到此处的任何文字。
                  </p>
                ) : (
                  opportunities.map((draft, index) => (
                    <div
                      key={draft.key}
                      className="rounded-sm border border-border/60 bg-white/[0.015] p-2.5"
                    >
                      <div className="mb-1.5 flex items-center justify-between">
                        <Badge variant="secondary" className="normal-case">
                          机缘 {index + 1}
                        </Badge>
                        <Button
                          variant="ghost"
                          size="icon-sm"
                          onClick={() =>
                            setOpportunities((current) =>
                              current.filter((item) => item.key !== draft.key),
                            )
                          }
                        >
                          <Trash2 className="size-3 text-muted-foreground/60" />
                        </Button>
                      </div>
                      <div className="space-y-1.5">
                        <Input
                          value={draft.name}
                          onChange={(event) =>
                            updateOpportunity(
                              draft.key,
                              'name',
                              event.target.value,
                            )
                          }
                          placeholder="机缘名称（如：残缺剑意石碑）"
                          className="h-8 text-[11.5px]"
                        />
                        <Input
                          value={draft.trigger}
                          onChange={(event) =>
                            updateOpportunity(
                              draft.key,
                              'trigger',
                              event.target.value,
                            )
                          }
                          placeholder="触发条件（如：放弃争夺丹药并观察角落焦黑石碑）"
                          className="h-8 text-[11.5px]"
                        />
                        <Input
                          value={draft.reward}
                          onChange={(event) =>
                            updateOpportunity(
                              draft.key,
                              'reward',
                              event.target.value,
                            )
                          }
                          placeholder="奖励（如：领悟剑意，直接解锁筑基瓶颈）"
                          className="h-8 text-[11.5px]"
                        />
                      </div>
                    </div>
                  ))
                )}
              </div>
              <p className="text-[9px] leading-relaxed text-muted-foreground/40">
                V1 副本倒计时复用顶部世界时钟 ticking_clocks，不单独新增场景字段。
              </p>
            </>
          ) : null}
        </div>

        <DialogFooter className="shrink-0 border-t border-border/60 bg-card px-6 py-3">
          <Button
            variant="ghost"
            onClick={closeCreateScene}
            disabled={submitting}
          >
            取消
          </Button>
          <Button variant="gold" onClick={submit} disabled={submitting}>
            {submitting ? (
              <Loader2 className="size-3.5 animate-spin" />
            ) : (
              <Flame className="size-3.5" />
            )}
            开台
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
