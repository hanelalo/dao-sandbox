import {
  Check,
  Clock3,
  Flame,
  Loader2,
  Plus,
  ScrollText,
  Sparkles,
  Trash2,
  Wand2,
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
import { formatUsageBrief } from '@/lib/format'
import { cn } from '@/lib/utils'
import { useSandboxStore } from '@/store/sandbox-store'
import type {
  CreateSceneRequest,
  HiddenOpportunity,
  ParticipantOption,
  SceneMode,
  ScenePreset,
  TickingClock,
  UsageSummary,
} from '@/types/api'

interface OpportunityDraft {
  key: string
  name: string
  trigger: string
  reward: string
}

interface LocalStateDraft {
  key: string
  name: string
  value: string
}

interface ClockDraft {
  id: string
  name: string
  hours: string
  hoursPerTurn: string
  expiryHook: string
}

const EMPTY_OPPORTUNITY = (): OpportunityDraft => ({
  key: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
  name: '',
  trigger: '',
  reward: '',
})

const newLocalRow = (): LocalStateDraft => ({
  key: `state_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`,
  name: '',
  value: '',
})

const newClockId = (): string =>
  `clk_custom_${Math.random().toString(36).slice(2, 10)}`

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

function localStateToRecord(
  rows: LocalStateDraft[],
): Record<string, string> | null {
  const result: Record<string, string> = {}
  for (const row of rows) {
    const name = row.name.trim()
    const value = row.value.trim()
    if (!name && !value) continue
    if (!name || !value) {
      toast.error('局部环境 / 场上物件的名称与内容都不能为空')
      return null
    }
    if (name in result) {
      toast.error(`局部布景存在重复名称：${name}`)
      return null
    }
    result[name] = value
  }
  return result
}

function clocksToPayload(clocks: ClockDraft[]): TickingClock[] | null {
  const result: TickingClock[] = []
  const ids = new Set<string>()
  for (const clock of clocks) {
    const name = clock.name.trim()
    if (!name) continue
    if (ids.has(clock.id)) {
      toast.error('倒计时 ID 重复，请重新添加')
      return null
    }
    ids.add(clock.id)
    const hours = Number.parseInt(clock.hours, 10)
    const perTurn = Number.parseInt(clock.hoursPerTurn, 10)
    result.push({
      id: clock.id,
      name,
      remaining_hours: Number.isFinite(hours) ? Math.max(0, hours) : 0,
      hours_per_turn: Number.isFinite(perTurn)
        ? Math.max(0, Math.min(24, perTurn))
        : 0,
      expiry_hook: clock.expiryHook.trim() || null,
    })
  }
  return result
}

export function CreateSceneDialog() {
  const open = useSandboxStore((state) => state.createSceneOpen)
  const prefill = useSandboxStore((state) => state.createScenePrefill)
  const closeCreateScene = useSandboxStore((state) => state.closeCreateScene)
  const characters = useSandboxStore((state) => state.characters)
  const scenes = useSandboxStore((state) => state.scenes)
  const locations = useSandboxStore((state) => state.locations)
  const volumes = useSandboxStore((state) => state.volumes)
  const addCharacter = useSandboxStore((state) => state.addCharacter)
  const scenePresets = useSandboxStore((state) => state.scenePresets)
  const addScene = useSandboxStore((state) => state.addScene)
  const selectScene = useSandboxStore((state) => state.selectScene)

  const [mode, setMode] = useState<SceneMode>('DUNGEON')
  const [arcId, setArcId] = useState<string | null>(null)
  const [location, setLocation] = useState('')
  const [locationId, setLocationId] = useState<string | null>(null)
  const [participants, setParticipants] = useState<string[]>([])
  const [conflict, setConflict] = useState('')
  const [rules, setRules] = useState('')
  const [hiddenTruth, setHiddenTruth] = useState('')
  const [spawningExtra, setSpawningExtra] = useState(false)
  const [extraRoleHint, setExtraRoleHint] = useState('')
  const [secretKeywords, setSecretKeywords] = useState('')
  const [localState, setLocalState] = useState<LocalStateDraft[]>([])
  const [clocks, setClocks] = useState<ClockDraft[]>([])
  const [opportunities, setOpportunities] = useState<OpportunityDraft[]>([])
  const [submitting, setSubmitting] = useState(false)
  const [assistConcept, setAssistConcept] = useState('')
  const [assisting, setAssisting] = useState(false)
  const [assistUsage, setAssistUsage] = useState<UsageSummary | null>(null)
  const [participantOptions, setParticipantOptions] = useState<
    Record<string, ParticipantOption>
  >({})
  const [minParticipants, setMinParticipants] = useState(2)
  const [maxParticipants, setMaxParticipants] = useState(8)

  // 余韵小剧场（NORMAL + prefill 1~2 人）按 PRD 4.4 收窄；
  // 副本仍按 docs/04 要求至少 2 人；V1.6 支持最多 8 人同台。
  const requiredParticipants =
    mode === 'DUNGEON' ? Math.max(2, minParticipants) : minParticipants
  const participantLimit = Math.max(
    requiredParticipants,
    Math.min(8, maxParticipants),
  )

  // M22：统计所有未结算场景（ACTIVE / SUSPENDED）占用的角色，不可重复入台。
  const occupiedByChar = new Map<string, (typeof scenes)[number]>()
  for (const sc of scenes) {
    if (sc.status !== 'ACTIVE' && sc.status !== 'SUSPENDED') continue
    for (const pid of sc.participants) {
      occupiedByChar.set(pid, sc)
    }
  }

  useEffect(() => {
    if (!open) return
    const snapshot = useSandboxStore.getState()
    const roster = snapshot.characters
    const occupiedIds = new Set(
      snapshot.scenes
        .filter((sc) => sc.status === 'ACTIVE' || sc.status === 'SUSPENDED')
        .flatMap((sc) => sc.participants),
    )
    const fallbackLocation = prefill?.location || ''
    const aliveIds = prefill?.participants?.filter(
      (id) =>
        !occupiedIds.has(id) &&
        roster.some((char) => char.id === id && char.status.alive),
    )
    const nextMin = Math.min(8, Math.max(1, prefill?.minParticipants ?? 2))
    const nextMax = Math.max(
      nextMin,
      Math.min(8, prefill?.maxParticipants ?? 8),
    )
    setMode(prefill?.mode ?? 'DUNGEON')
    setArcId(prefill?.arc_id ?? null)
    setLocation(fallbackLocation)
    setLocationId(prefill?.location_id ?? null)
    setParticipants(
      aliveIds && aliveIds.length > 0 ? aliveIds.slice(0, nextMax) : [],
    )
    setConflict(prefill?.initial_conflict ?? '')
    setRules(prefill?.override_rules ?? '')
    setHiddenTruth(prefill?.hidden_truth ?? '')
    setExtraRoleHint('')
    setSecretKeywords('')
    setLocalState([])
    setClocks([])
    setOpportunities(
      prefill?.mode === 'NORMAL' ? [] : [EMPTY_OPPORTUNITY()],
    )
    setMinParticipants(nextMin)
    setMaxParticipants(nextMax)
    setAssistConcept('')
    setAssisting(false)
    setAssistUsage(null)
    setParticipantOptions({})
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

  const fillFromScenePayload = (
    draft: Pick<
      CreateSceneRequest,
      | 'mode'
      | 'location'
      | 'initial_conflict'
      | 'override_rules'
      | 'hidden_truth'
      | 'secret_keywords'
      | 'local_state'
      | 'ticking_clocks'
      | 'hidden_opportunities'
    >,
    preferredParticipants?: string[],
  ) => {
    setMode(draft.mode)
    setLocation(draft.location)
    setConflict(draft.initial_conflict)
    setRules(draft.override_rules ?? '')
    setHiddenTruth(draft.hidden_truth ?? '')
    setSecretKeywords((draft.secret_keywords ?? []).join('\n'))
    setLocalState(
      Object.entries(draft.local_state ?? {}).map(([name, value]) => ({
        ...newLocalRow(),
        name,
        value: typeof value === 'string' ? value : JSON.stringify(value),
      })),
    )
    setClocks(
      (draft.ticking_clocks ?? []).map((clock) => ({
        id: clock.id,
        name: clock.name,
        hours: String(clock.remaining_hours),
        hoursPerTurn: String(clock.hours_per_turn ?? 0),
        expiryHook: clock.expiry_hook ?? '',
      })),
    )
    setOpportunities(
      (draft.hidden_opportunities ?? []).map((opp) => ({
        ...EMPTY_OPPORTUNITY(),
        name: opp.name,
        trigger: opp.trigger_condition,
        reward: opp.reward,
      })),
    )
    if (preferredParticipants && preferredParticipants.length > 0) {
      const aliveValid = preferredParticipants.filter((id) =>
        characters.some((char) => char.id === id && char.status.alive),
      )
      if (aliveValid.length > 0) {
        setParticipants(aliveValid.slice(0, participantLimit))
      }
    }
  }

  const applyPreset = (preset: ScenePreset) => {
    fillFromScenePayload(preset, preset.participant_ids)
    toast.success(`已填入剧本预设「${preset.name}」`)
  }

  const generateSceneDraft = async () => {
    if (participants.length < requiredParticipants) {
      toast.error(`请先勾选至少 ${requiredParticipants} 名参与角色`)
      return
    }
    const trimmed = assistConcept.trim()
    if (!trimmed) {
      toast.error('请先输入一句话场景冲突灵感')
      return
    }
    setAssisting(true)
    try {
      const result = await api.assistScene({
        concept: trimmed,
        mode,
        participant_ids: participants,
      })
      fillFromScenePayload(result.scene)
      setAssistUsage(result.usage ?? null)
      toast.success('AI 已生成本场企划草稿，请审阅微调后再开台')
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'AI 企划场景失败')
    } finally {
      setAssisting(false)
    }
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
      toast.error(
        `至少选择 ${requiredParticipants} 名在场角色（最多 ${participantLimit} 人）`,
      )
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

    const localStatePayload =
      mode === 'DUNGEON' ? localStateToRecord(localState) : {}
    if (!localStatePayload) return
    const clocksPayload =
      mode === 'DUNGEON' ? clocksToPayload(clocks) : []
    if (!clocksPayload) return

    setSubmitting(true)
    const cleanedOptions: Record<string, ParticipantOption> = {}
    for (const cid of participants) {
      const opt = participantOptions[cid]
      if (!opt) continue
      if (opt.persona_id || opt.hidden_presence) {
        cleanedOptions[cid] = {
          persona_id: opt.persona_id ?? null,
          hidden_presence: opt.hidden_presence,
          aware_character_ids: opt.hidden_presence
            ? opt.aware_character_ids.filter(
                (aid) => aid !== cid && participants.includes(aid),
              )
            : [],
        }
      }
    }
    try {
      const scene = await api.createScene({
        mode,
        arc_id: arcId,
        location: location.trim(),
        location_id: locationId,
        participants,
        participant_options: cleanedOptions,
        initial_conflict: conflict.trim(),
        override_rules:
          mode === 'DUNGEON' ? rules.trim() || null : null,
        hidden_truth:
          mode === 'DUNGEON' ? hiddenTruth.trim() || null : null,
        secret_keywords:
          mode === 'DUNGEON' ? splitLines(secretKeywords) : [],
        local_state: localStatePayload,
        ticking_clocks: clocksPayload,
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

          {scenePresets.length > 0 ? (
            <div className="space-y-1.5 rounded-sm border border-gold/30 bg-gold/[0.04] p-3">
              <div className="flex items-center gap-1.5 text-[10px] uppercase tracking-[0.18em] text-gold/80">
                <Wand2 className="size-3" />
                本剧本推荐预设
              </div>
              <div className="space-y-1.5">
                {scenePresets.map((preset) => (
                  <div
                    key={preset.id}
                    className="flex items-center justify-between gap-3 rounded-sm border border-border/50 bg-ink-900/40 px-2.5 py-1.5"
                  >
                    <div className="min-w-0">
                      <div className="truncate text-[11.5px] text-foreground/85">
                        {preset.name}
                      </div>
                      {preset.description ? (
                        <div className="truncate text-[9.5px] text-muted-foreground/55">
                          {preset.description}
                        </div>
                      ) : null}
                    </div>
                    <Button
                      variant="outline"
                      size="sm"
                      className="shrink-0 gap-1"
                      disabled={submitting || assisting}
                      onClick={() => applyPreset(preset)}
                    >
                      <Wand2 className="size-3" />
                      填入
                    </Button>
                  </div>
                ))}
              </div>
            </div>
          ) : null}

          <div className="space-y-1.5">
            <Label htmlFor="scene-arc">所属故事弧线（M23 可选）</Label>
            <select
              id="scene-arc"
              value={arcId ?? ''}
              onChange={(event) => setArcId(event.target.value || null)}
              className="h-8 w-full rounded-sm border border-input bg-ink-800 px-2 text-[11px]"
            >
              <option value="">不归属特定弧线</option>
              {volumes.flatMap((vol) =>
                vol.arcs.map((arc) => (
                  <option key={arc.id} value={arc.id}>
                    {vol.title} › {arc.title}（{arc.status}）
                  </option>
                )),
              )}
            </select>
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="scene-location">地点</Label>
            {locations.length > 0 ? (
              <select
                value={locationId ?? ''}
                onChange={(event) => {
                  const nextId = event.target.value || null
                  setLocationId(nextId)
                  const loc = locations.find((item) => item.id === nextId)
                  if (loc) setLocation(loc.name)
                }}
                className="mb-1 h-8 w-full rounded-sm border border-input bg-ink-800 px-2 text-[11px]"
              >
                <option value="">自由填写地点</option>
                {locations.map((loc) => (
                  <option key={loc.id} value={loc.id}>
                    {loc.name}
                  </option>
                ))}
              </select>
            ) : null}
            <Input
              id="scene-location"
              value={location}
              onChange={(event) => {
                setLocation(event.target.value)
                setLocationId(null)
              }}
              placeholder="例：封闭石室 / 文华殿偏阁 / 停电主餐厅"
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
                const occupiedScene = occupiedByChar.get(character.id)
                const occupied = Boolean(occupiedScene)
                const disabled = dead || occupied
                return (
                  <button
                    key={character.id}
                    type="button"
                    disabled={disabled}
                    onClick={() => toggleParticipant(character.id)}
                    className={cn(
                      'flex items-center gap-2 rounded-sm border px-2.5 py-1.5 text-left transition-colors',
                      active
                        ? 'border-gold/45 bg-gold/[0.07]'
                        : 'border-border/60 hover:border-border',
                      disabled && 'cursor-not-allowed opacity-40',
                    )}
                    title={
                      occupiedScene
                        ? `已在舞台「${occupiedScene.location}」（${occupiedScene.status === 'ACTIVE' ? '进行中' : '已挂起'}）`
                        : undefined
                    }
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
                        {occupiedScene ? (
                          <Badge
                            variant="outline"
                            className="shrink-0 px-1 py-0 text-[8.5px]"
                          >
                            {occupiedScene.status === 'ACTIVE'
                              ? `已在舞台·${occupiedScene.location}`
                              : `挂起中·${occupiedScene.location}`}
                          </Badge>
                        ) : null}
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
                : `至少 ${requiredParticipants} 人、最多 ${participantLimit} 人；勾选参与角色后可使用下方 AI 企划本场。`}
            </p>
            {locations.length > 0 ? (
              <div className="flex flex-wrap items-center gap-1.5 rounded-sm border border-border/50 bg-white/[0.015] p-2">
                <Input
                  value={extraRoleHint}
                  onChange={(e) => setExtraRoleHint(e.target.value)}
                  placeholder="L4 群演身份（可选，如：茶肆掌柜）"
                  className="h-7 min-w-[160px] flex-1 text-[10.5px]"
                />
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  className="h-7 text-[10.5px]"
                  disabled={spawningExtra || submitting}
                  onClick={async () => {
                    const targetLocId = locationId ?? locations[0]?.id
                    if (!targetLocId) return
                    setSpawningExtra(true)
                    try {
                      const res = await api.spawnExtras({
                        location_id: targetLocId,
                        role_hint: extraRoleHint.trim() || null,
                        count: 1,
                      })
                      for (const extraChar of res.characters) {
                        addCharacter(extraChar)
                        setParticipants((prev) =>
                          prev.includes(extraChar.id) ||
                          prev.length >= participantLimit
                            ? prev
                            : [...prev, extraChar.id],
                        )
                      }
                      setExtraRoleHint('')
                      toast.success(
                        `已召唤 L4 群演「${res.characters[0]?.immutable_core.name ?? ''}」并加入本场`,
                      )
                    } catch (error) {
                      toast.error(
                        error instanceof Error ? error.message : '召唤群演失败',
                      )
                    } finally {
                      setSpawningExtra(false)
                    }
                  }}
                >
                  {spawningExtra ? (
                    <Loader2 className="size-3 animate-spin" />
                  ) : (
                    <Plus className="size-3" />
                  )}
                  召唤路人 (L4)
                </Button>
              </div>
            ) : null}
            {participants.length > 0 ? (
              <div className="space-y-1.5 rounded-sm border border-border/60 bg-white/[0.015] p-2.5">
                <p className="text-[10px] font-medium text-muted-foreground/75">
                  出场面具与隐匿存在（M18 可选）
                </p>
                {participants.map((cid) => {
                  const char = characters.find((c) => c.id === cid)
                  if (!char) return null
                  const personas = char.personas ?? []
                  const opt = participantOptions[cid] ?? {
                    persona_id: null,
                    hidden_presence: false,
                    aware_character_ids: [],
                  }
                  return (
                    <div
                      key={cid}
                      className="space-y-1 rounded-sm border border-border/50 px-2 py-1.5 text-[11px]"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="font-medium text-foreground/85">
                          {char.immutable_core.name}
                        </span>
                        <div className="flex items-center gap-2">
                          {personas.length > 1 ? (
                            <select
                              value={opt.persona_id ?? ''}
                              onChange={(e) =>
                                setParticipantOptions((prev) => ({
                                  ...prev,
                                  [cid]: {
                                    ...opt,
                                    persona_id: e.target.value || null,
                                  },
                                }))
                              }
                              className="h-6 rounded-sm border border-input bg-ink-800 px-1.5 text-[10px]"
                            >
                              <option value="">默认真身</option>
                              {personas.map((p) => (
                                <option key={p.id} value={p.id}>
                                  {p.display_name}
                                  {p.is_true_identity ? '（真身）' : '（化名）'}
                                </option>
                              ))}
                            </select>
                          ) : null}
                          <label className="flex items-center gap-1 text-[10px] text-muted-foreground">
                            <input
                              type="checkbox"
                              checked={opt.hidden_presence}
                              onChange={(e) =>
                                setParticipantOptions((prev) => ({
                                  ...prev,
                                  [cid]: {
                                    ...opt,
                                    hidden_presence: e.target.checked,
                                  },
                                }))
                              }
                            />
                            隐匿在场
                          </label>
                        </div>
                      </div>
                      {opt.hidden_presence && participants.length > 1 ? (
                        <div className="flex flex-wrap items-center gap-2 pt-0.5 text-[10px] text-muted-foreground/80">
                          <span>知情者：</span>
                          {participants
                            .filter((otherId) => otherId !== cid)
                            .map((otherId) => {
                              const otherName =
                                characters.find((c) => c.id === otherId)
                                  ?.immutable_core.name ?? otherId
                              const checked =
                                opt.aware_character_ids.includes(otherId)
                              return (
                                <label
                                  key={otherId}
                                  className="flex items-center gap-1"
                                >
                                  <input
                                    type="checkbox"
                                    checked={checked}
                                    onChange={(e) => {
                                      const nextAware = e.target.checked
                                        ? [...opt.aware_character_ids, otherId]
                                        : opt.aware_character_ids.filter(
                                            (id) => id !== otherId,
                                          )
                                      setParticipantOptions((prev) => ({
                                        ...prev,
                                        [cid]: {
                                          ...opt,
                                          aware_character_ids: nextAware,
                                        },
                                      }))
                                    }}
                                  />
                                  {otherName}
                                </label>
                              )
                            })}
                        </div>
                      ) : null}
                    </div>
                  )
                })}
              </div>
            ) : null}
          </div>

          <div className="space-y-1.5 rounded-sm border border-border/70 bg-white/[0.02] p-3">
            <div className="flex items-center justify-between gap-2">
              <span className="flex items-center gap-1.5 text-[10px] uppercase tracking-[0.18em] text-gold/80">
                <Sparkles className="size-3" />
                AI 企划本场（草稿审阅后再开台）
              </span>
              {assistUsage ? (
                <Badge variant="secondary" className="font-mono text-[9px]">
                  {formatUsageBrief(assistUsage)}
                </Badge>
              ) : null}
            </div>
            <div className="flex items-center gap-2">
              <Input
                value={assistConcept}
                onChange={(event) => setAssistConcept(event.target.value)}
                disabled={assisting || submitting}
                placeholder="一句话灵感，例：众人被困停电阁楼，桌上摆着一封真假难辨的遗嘱……"
                className="h-8 flex-1 text-[11.5px]"
              />
              <Button
                variant="outline"
                size="sm"
                onClick={() => void generateSceneDraft()}
                disabled={
                  assisting ||
                  submitting ||
                  !assistConcept.trim() ||
                  participants.length < requiredParticipants
                }
                className="shrink-0 gap-1"
              >
                {assisting ? (
                  <Loader2 className="size-3 animate-spin" />
                ) : (
                  <Sparkles className="size-3" />
                )}
                {assisting ? '企划中…' : 'AI 企划'}
              </Button>
            </div>
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="scene-conflict">初始冲突</Label>
            <Textarea
              id="scene-conflict"
              value={conflict}
              onChange={(event) => setConflict(event.target.value)}
              placeholder="描述众人登场时面对的紧迫局势与可见物件（切勿提前泄露隐藏真相）。"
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
                  placeholder="本场特殊环境限制、封锁规则或代价加倍（喊卡结算后自动卸载）。"
                  className="min-h-[52px]"
                />
              </div>

              <div className="space-y-1.5 rounded-sm border border-cinnabar/25 bg-cinnabar/[0.035] p-3">
                <Label
                  htmlFor="scene-hidden-truth"
                  className="text-[hsl(var(--cinnabar-bright))]"
                >
                  本场隐藏真相 · 仅裁判与天道可见
                </Label>
                <Textarea
                  id="scene-hidden-truth"
                  value={hiddenTruth}
                  onChange={(event) => setHiddenTruth(event.target.value)}
                  placeholder="本场 / 副本专属真相；绝不注入角色上下文。"
                  className="min-h-[96px] text-[11.5px]"
                />
                <div className="space-y-1.5 pt-1">
                  <Label htmlFor="scene-secret-keywords">
                    秘密关键词（每行一个，仅用于隔离安检）
                  </Label>
                  <Textarea
                    id="scene-secret-keywords"
                    value={secretKeywords}
                    onChange={(event) => setSecretKeywords(event.target.value)}
                    placeholder={'养蛊场\n散功毒\n传送阵'}
                    className="min-h-[56px] text-[11.5px]"
                  />
                </div>
              </div>

              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <Label>局部环境与场上无主物件</Label>
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() =>
                      setLocalState((current) => [...current, newLocalRow()])
                    }
                  >
                    <Plus className="size-3" />
                    添加
                  </Button>
                </div>
                {localState.length === 0 ? (
                  <p className="rounded-sm border border-dashed border-border/60 px-3 py-2 text-[10.5px] text-muted-foreground/45">
                    角色可见的场上布景；随场景封存，不写回大世界。
                  </p>
                ) : (
                  localState.map((row) => (
                    <div
                      key={row.key}
                      className="space-y-1.5 rounded-sm border border-border/60 p-2"
                    >
                      <div className="flex items-center gap-1.5">
                        <Input
                          value={row.name}
                          onChange={(event) =>
                            setLocalState((current) =>
                              current.map((item) =>
                                item.key === row.key
                                  ? { ...item, name: event.target.value }
                                  : item,
                              ),
                            )
                          }
                          placeholder="名称（如：环境 / 场上物件）"
                          className="h-8 flex-1 text-[11.5px]"
                        />
                        <Button
                          variant="ghost"
                          size="icon-sm"
                          onClick={() =>
                            setLocalState((current) =>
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
                          setLocalState((current) =>
                            current.map((item) =>
                              item.key === row.key
                                ? { ...item, value: event.target.value }
                                : item,
                            ),
                          )
                        }
                        placeholder="内容（如：石台中央的玉瓶）"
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
                    本场倒计时
                  </Label>
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() =>
                      setClocks((current) => [
                        ...current,
                        {
                          id: newClockId(),
                          name: '',
                          hours: '24',
                          hoursPerTurn: '2',
                          expiryHook: '',
                        },
                      ])
                    }
                  >
                    <Plus className="size-3" />
                    添加倒计时
                  </Button>
                </div>
                {clocks.length === 0 ? (
                  <p className="rounded-sm border border-dashed border-border/60 px-3 py-2 text-[10.5px] text-muted-foreground/45">
                    仅在当前场景生效；喊卡结算后随场景封存。
                  </p>
                ) : (
                  clocks.map((clock) => (
                    <div
                      key={clock.id}
                      className="space-y-1.5 rounded-sm border border-border/60 p-2"
                    >
                      <div className="flex items-center gap-1.5">
                        <Input
                          value={clock.name}
                          onChange={(event) =>
                            setClocks((current) =>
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
                            setClocks((current) =>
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
                            setClocks((current) =>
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
                            setClocks((current) =>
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
                          setClocks((current) =>
                            current.map((item) =>
                              item.id === clock.id
                                ? { ...item, expiryHook: event.target.value }
                                : item,
                            ),
                          )
                        }
                        placeholder="归零危机钩子（可选，归零时自动注入天道危机事件）"
                        className="h-8 text-[11px]"
                      />
                    </div>
                  ))
                )}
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
                隐藏真相、秘密关键词、局部布景与倒计时只属于本场；角色上下文由
                ContextBuilder 物理隔离，绝不会看到其中的秘密字段。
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
