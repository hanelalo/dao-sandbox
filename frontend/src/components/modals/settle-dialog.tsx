import {
  ArrowRight,
  Check,
  FlaskConical,
  Loader2,
  Plus,
  ScrollText,
  Sparkles,
  Trash2,
  TrendingUp,
} from 'lucide-react'
import { useState } from 'react'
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
import { Progress } from '@/components/ui/progress'
import { Separator } from '@/components/ui/separator'
import { Switch } from '@/components/ui/switch'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Textarea } from '@/components/ui/textarea'
import { api } from '@/lib/api'
import { joinPhrases, splitPhrases } from '@/lib/utils'
import { useSandboxStore } from '@/store/sandbox-store'
import type {
  CharacterPatch,
  Progression,
  ProgressionProposal,
  RumorItem,
  SettlePayload,
} from '@/types/api'

interface RumorDraft {
  key: string
  content: string
  ttlDays: string
}

/** 蜕变编辑草稿：能力/特质保留原始输入，提交时再拆分，避免逗号被吃掉。 */
interface EvolutionDraft {
  identity: string
  temperament: string
  abilities: string
  traits: string
  reason: string
}

function newRumorKey(): string {
  return `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`
}

export function SettleDialog() {
  const settleData = useSandboxStore((state) => state.settleData)
  if (!settleData) return null
  return (
    <SettleDialogBody
      key={settleData.scene.scene_id}
      settleData={settleData}
    />
  )
}

function SettleDialogBody({ settleData }: { settleData: SettlePayload }) {
  const closeSettle = useSandboxStore((state) => state.closeSettle)
  const characters = useSandboxStore((state) => state.characters)
  const world = useSandboxStore((state) => state.world)
  const hydrate = useSandboxStore((state) => state.hydrate)
  const setActiveView = useSandboxStore((state) => state.setActiveView)
  const openCreateScene = useSandboxStore((state) => state.openCreateScene)

  const [rumors, setRumors] = useState<RumorDraft[]>(() =>
    settleData.aftermath.new_rumors.map((proposal) => ({
      key: newRumorKey(),
      content: proposal.content,
      ttlDays: String(proposal.ttl_days),
    })),
  )
  const obsoleteCandidates = (world?.macro_state.public_rumors ?? []).filter(
    (rumor) =>
      settleData.aftermath.obsolete_rumor_ids.includes(rumor.id),
  )
  const [obsoleteSelected, setObsoleteSelected] = useState<
    Record<string, boolean>
  >(() =>
    Object.fromEntries(
      obsoleteCandidates.map((rumor) => [rumor.id, true]),
    ),
  )
  const [evolutionEdits, setEvolutionEdits] = useState<
    Record<string, EvolutionDraft>
  >(() =>
    Object.fromEntries(
      Object.entries(settleData.evolution_proposals).map(([id, item]) => [
        id,
        {
          identity: item.identity,
          temperament: item.temperament,
          abilities: joinPhrases(item.abilities),
          traits: joinPhrases(item.traits),
          reason: item.reason,
        },
      ]),
    ),
  )
  const [evolutionApproved, setEvolutionApproved] = useState<
    Record<string, boolean>
  >(() =>
    Object.fromEntries(
      Object.keys(settleData.evolution_proposals).map((id) => [id, true]),
    ),
  )
  const [progressionEdits, setProgressionEdits] = useState<
    Record<string, Progression>
  >(() =>
    Object.fromEntries(
      Object.entries(settleData.progression_proposals).map(([id, item]) => [
        id,
        structuredClone(item.proposed),
      ]),
    ),
  )
  const [progressionApproved, setProgressionApproved] = useState<
    Record<string, boolean>
  >(() =>
    Object.fromEntries(
      Object.keys(settleData.progression_proposals).map((id) => [id, true]),
    ),
  )
  const [saving, setSaving] = useState(false)
  const [discardConfirm, setDiscardConfirm] = useState(false)

  const evolutionEntries = Object.entries(settleData.evolution_proposals)
  const progressionEntries = Object.entries(
    settleData.progression_proposals,
  )
  const threadSuggestions = settleData.thread_suggestions ?? []
  const [threadSelected, setThreadSelected] = useState<Record<number, boolean>>(
    () =>
      Object.fromEntries(threadSuggestions.map((_, index) => [index, true])),
  )

  const charName = (id: string) =>
    characters.find((item) => item.id === id)?.immutable_core.name ?? id

  const updateEvolution = (
    id: string,
    field: keyof Pick<
      EvolutionDraft,
      'identity' | 'temperament' | 'abilities' | 'traits'
    >,
    value: string,
  ) => {
    setEvolutionEdits((current) => ({
      ...current,
      [id]: {
        ...current[id],
        [field]: value,
      },
    }))
  }

  const updateProgression = (id: string, next: Progression) => {
    setProgressionEdits((current) => ({ ...current, [id]: next }))
  }

  const approve = async (next: 'macro' | 'stage') => {
    if (!world) {
      toast.error('世界状态尚未加载，请刷新后重试')
      return
    }
    const acceptedRumors = rumors
      .map((item) => ({
        content: item.content.trim(),
        ttlDays: Number.parseInt(item.ttlDays, 10),
      }))
      .filter((item) => item.content.length > 0)
    for (const rumor of acceptedRumors) {
      if (
        !Number.isFinite(rumor.ttlDays) ||
        rumor.ttlDays < 1 ||
        rumor.ttlDays > 365
      ) {
        toast.error('新增传闻的有效天数必须是 1~365 的整数')
        return
      }
    }

    const patches = new Map<string, CharacterPatch>()
    for (const [id, proposal] of Object.entries(evolutionEdits)) {
      if (!evolutionApproved[id]) continue
      if (
        !proposal.identity.trim() ||
        !proposal.temperament.trim()
      ) {
        toast.error(`${charName(id)} 的新身份与气场不能为空`)
        return
      }
      patches.set(id, {
        ...patches.get(id),
        evolving_profile: {
          identity: proposal.identity.trim(),
          temperament: proposal.temperament.trim(),
          abilities: splitPhrases(proposal.abilities),
          traits: splitPhrases(proposal.traits),
        },
      })
    }
    for (const [id, progression] of Object.entries(progressionEdits)) {
      if (!progressionApproved[id]) continue
      if (
        !progression.tier.trim() ||
        !progression.bottleneck.requirement.trim()
      ) {
        toast.error(`${charName(id)} 的破境境界与瓶颈条件不能为空`)
        return
      }
      const currentTier =
        settleData.progression_proposals[id]?.current.tier.trim() ?? ''
      if (progression.tier.trim() === currentTier) {
        toast.error(
          `${charName(id)} 的破境建议需要填写新的境界名（不能与当前相同）`,
        )
        return
      }
      patches.set(id, { ...patches.get(id), progression })
    }

    const existingRumors = world?.macro_state.public_rumors ?? []
    const currentDay = world?.clock.current_day ?? 1
    const keptRumors = existingRumors.filter(
      (rumor) => !obsoleteSelected[rumor.id],
    )
    const keptContents = new Set(keptRumors.map((rumor) => rumor.content))
    const newRumors: RumorItem[] = []
    acceptedRumors.forEach((proposal, index) => {
      if (keptContents.has(proposal.content)) return
      keptContents.add(proposal.content)
      newRumors.push({
        id: `rumor_${Date.now().toString(36)}_${index}_${Math.random()
          .toString(36)
          .slice(2, 6)}`,
        content: proposal.content,
        created_day: currentDay,
        expires_day: currentDay + proposal.ttlDays,
      })
    })
    const mergedRumors = [...keptRumors, ...newRumors]
    const shouldPatchWorld =
      newRumors.length > 0 || keptRumors.length !== existingRumors.length

    const tasks: Array<{ label: string; run: () => Promise<unknown> }> = [
      ...Array.from(patches.entries()).map(([id, patch]) => ({
        label: `角色 ${charName(id)}`,
        run: () => api.patchCharacter(id, patch),
      })),
      ...(shouldPatchWorld
        ? [
            {
              label: '世界公开传闻',
              run: () =>
                api.patchWorld({
                  macro_state: { public_rumors: mergedRumors },
                }),
            },
          ]
        : []),
      ...threadSuggestions.flatMap((suggestion, idx) =>
        threadSelected[idx]
          ? [
              {
                label: `伏笔「${suggestion.title}」`,
                run: () =>
                  api.applyThreadSuggestion({
                    scene_id: settleData.scene.scene_id,
                    action: suggestion.action,
                    thread_id: suggestion.thread_id ?? null,
                    title: suggestion.title,
                    reason: suggestion.reason,
                    arc_id: settleData.scene.arc_id ?? null,
                  }),
              },
            ]
          : [],
      ),
    ]

    setSaving(true)
    try {
      // 多项 PATCH 互不依赖；用 allSettled 汇总失败项，避免只看到单条错误。
      const results = await Promise.allSettled(
        tasks.map((task) => task.run()),
      )
      const failures = results.flatMap((result, index) => {
        if (result.status === 'fulfilled') return []
        const reason =
          result.reason instanceof Error
            ? result.reason.message
            : String(result.reason)
        return [`${tasks[index].label}：${reason}`]
      })

      if (failures.length > 0) {
        // 部分写入可能已经成功，刷新一次让界面反映真实存档，再让作者重试。
        try {
          hydrate(await api.getWorld())
        } catch {
          // 刷新失败不影响错误提示；用户可手动点击顶栏刷新。
        }
        toast.error(`部分审批未落盘：${failures.join('；')}`)
        return
      }

      const overview = await api.getWorld()
      hydrate(overview)
      closeSettle()

      if (next === 'macro') {
        setActiveView('MACRO')
        toast.success('审批已落盘，山河重归日常')
      } else {
        setActiveView('MICRO')
        openCreateScene({
          participants: settleData.scene.participants,
          location: settleData.scene.location,
          mode: 'NORMAL',
          minParticipants: 1,
          maxParticipants: 2,
          initial_conflict: `余韵小剧场：${settleData.aftermath.summary}`,
          reason: '承接上一场余波，允许 1~2 名角色在此重新交锋',
        })
        toast.success('审批已落盘，余韵小剧场已预填')
      }
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '审批保存失败')
    } finally {
      setSaving(false)
    }
  }

  const updated = settleData.updated_characters
  const worldDay = world?.clock.current_day ?? 1

  return (
    <Dialog open onOpenChange={(next) => !next && !saving && closeSettle()}>
      <DialogContent
        showClose={false}
        onEscapeKeyDown={(event) => event.preventDefault()}
        onInteractOutside={(event) => event.preventDefault()}
        className="flex max-h-[90vh] max-w-3xl flex-col gap-3 overflow-hidden"
      >
        <DialogHeader className="shrink-0">
          <DialogTitle className="flex items-center gap-2">
            <span className="seal size-7 text-[10px] leading-none">结</span>
            软着陆 · 结算与审批
          </DialogTitle>
          <DialogDescription>
            《{settleData.scene.location}》已落幕。请审阅战后余波，并逐项批准蜕变与破境建议；未批准的建议不会写回角色档案。
          </DialogDescription>
        </DialogHeader>

        <div className="min-h-0 flex-1 overflow-y-auto pr-1">
        <Tabs defaultValue="aftermath">
          <TabsList>
            <TabsTrigger value="aftermath">
              余波与传闻
              {rumors.length + obsoleteCandidates.length > 0 ? (
                <span className="ml-1 font-mono text-[9px] opacity-60">
                  {rumors.length + obsoleteCandidates.length}
                </span>
              ) : null}
            </TabsTrigger>
            <TabsTrigger value="evolution">
              质变蜕变
              <span className="ml-1 font-mono text-[9px] opacity-60">
                {evolutionEntries.length}
              </span>
            </TabsTrigger>
            <TabsTrigger value="progression">
              破境建议
              <span className="ml-1 font-mono text-[9px] opacity-60">
                {progressionEntries.length}
              </span>
            </TabsTrigger>
            <TabsTrigger value="threads">
              伏笔建议
              <span className="ml-1 font-mono text-[9px] opacity-60">
                {threadSuggestions.length}
              </span>
            </TabsTrigger>
            <TabsTrigger value="summary">复盘摘要</TabsTrigger>
          </TabsList>

          <TabsContent value="aftermath" className="space-y-4">
            <div className="rounded-sm border border-border/70 bg-white/[0.02] p-3">
              <div className="flex items-center gap-1.5 text-[9px] uppercase tracking-[0.22em] text-gold/60">
                <ScrollText className="size-3" />
                战后余波 · 作者综述
              </div>
              <p className="mt-1.5 text-[12px] leading-relaxed text-muted-foreground/80">
                {settleData.aftermath.summary}
              </p>
            </div>

            <div className="space-y-2">
              <Label>建议下架的旧传闻 · 默认勾选</Label>
              {obsoleteCandidates.length === 0 ? (
                <p className="rounded-sm border border-dashed border-border/60 px-3 py-2 text-[10.5px] text-muted-foreground/45">
                  本场没有需要下架的旧传闻。
                </p>
              ) : (
                obsoleteCandidates.map((rumor) => (
                  <div
                    key={rumor.id}
                    className="flex items-start gap-2.5 rounded-sm border border-border/60 px-3 py-2"
                  >
                    <Switch
                      checked={obsoleteSelected[rumor.id] ?? true}
                      onCheckedChange={(value) =>
                        setObsoleteSelected((current) => ({
                          ...current,
                          [rumor.id]: value,
                        }))
                      }
                    />
                    <div className="min-w-0 flex-1">
                      <p className="text-[11.5px] leading-relaxed text-muted-foreground/75">
                        {rumor.content}
                      </p>
                      <p className="mt-0.5 text-[9px] tracking-wide text-muted-foreground/40">
                        第 {rumor.created_day} 天发布 ·{' '}
                        {Math.max(0, rumor.expires_day - worldDay)} 天后自然过期
                      </p>
                    </div>
                    <Badge
                      variant="cinnabar"
                      className="shrink-0 normal-case tracking-normal"
                    >
                      建议下架
                    </Badge>
                  </div>
                ))
              )}
              <p className="text-[9px] leading-relaxed text-muted-foreground/40">
                勾选表示确认下架；取消勾选则继续保留在天下公告板。
              </p>
            </div>

            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <Label>新增江湖传闻（可删改）</Label>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() =>
                    setRumors((current) => [
                      ...current,
                      { key: newRumorKey(), content: '', ttlDays: '14' },
                    ])
                  }
                >
                  <Plus className="size-3" />
                  添加传闻
                </Button>
              </div>
              {rumors.length === 0 ? (
                <p className="rounded-sm border border-dashed border-border/60 px-3 py-3 text-[10.5px] text-muted-foreground/45">
                  本场没有可新增的传闻。可手动添加，或留空直接回到日常。
                </p>
              ) : (
                rumors.map((rumor) => (
                  <div key={rumor.key} className="flex items-center gap-1.5">
                    <Input
                      value={rumor.content}
                      onChange={(event) =>
                        setRumors((current) =>
                          current.map((item) =>
                            item.key === rumor.key
                              ? { ...item, content: event.target.value }
                              : item,
                          ),
                        )
                      }
                      placeholder="传闻正文……"
                      className="h-9 flex-1 text-[12px]"
                    />
                    <Input
                      value={rumor.ttlDays}
                      onChange={(event) =>
                        setRumors((current) =>
                          current.map((item) =>
                            item.key === rumor.key
                              ? { ...item, ttlDays: event.target.value }
                              : item,
                          ),
                        )
                      }
                      inputMode="numeric"
                      aria-label="传闻有效天数"
                      className="h-9 w-16 text-center font-mono text-[11px]"
                    />
                    <span className="text-[9px] text-muted-foreground/45">
                      天
                    </span>
                    <Button
                      variant="ghost"
                      size="icon-sm"
                      onClick={() =>
                        setRumors((current) =>
                          current.filter((item) => item.key !== rumor.key),
                        )
                      }
                    >
                      <Trash2 className="size-3 text-muted-foreground/60" />
                    </Button>
                  </div>
                ))
              )}
              <p className="text-[9px] leading-relaxed text-muted-foreground/40">
                确认后通过 PATCH /api/world 写入，并生成带 ID 与到期日的传闻。含世界真相/秘密关键词的传闻会被后端拒绝；合法揭示需走 inject.reveal_phrases。
              </p>
            </div>

            {settleData.aftermath.character_notes.length > 0 ? (
              <div className="space-y-2">
                <Label>角色代价备注 · 只读</Label>
                {settleData.aftermath.character_notes.map((note) => (
                  <div
                    key={note.character_id}
                    className="rounded-sm border border-border/60 px-3 py-2"
                  >
                    <span className="text-[11px] text-foreground/80">
                      {charName(note.character_id)}
                    </span>
                    <p className="mt-0.5 text-[10.5px] leading-relaxed text-muted-foreground/65">
                      {note.note}
                    </p>
                  </div>
                ))}
                <p className="text-[9px] leading-relaxed text-muted-foreground/40">
                  如需调整伤势或负面状态，请在右侧 X 光抽屉即时微调对应角色。
                </p>
              </div>
            ) : null}
          </TabsContent>

          <TabsContent value="evolution" className="space-y-3">
            {evolutionEntries.length === 0 ? (
              <EmptyProposal
                icon={Sparkles}
                title="本场没有触发质变蜕变"
                hint="若角色的身份/气场发生了不可逆转变，可下次喊卡时手动勾选该角色。"
              />
            ) : (
              evolutionEntries.map(([id, proposal]) => {
                const character = characters.find((item) => item.id === id)
                const edit = evolutionEdits[id] ?? proposal
                return (
                  <div
                    key={id}
                    className="rounded-sm border border-border/70 bg-white/[0.015] p-3"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <div>
                        <span className="font-display text-[14px] tracking-wide text-foreground/90">
                          {charName(id)}
                        </span>
                        <span className="ml-2 text-[9px] uppercase tracking-[0.18em] text-gold/50">
                          evolution proposal
                        </span>
                      </div>
                      <div className="flex items-center gap-2">
                        <span className="text-[9.5px] text-muted-foreground/50">
                          批准
                        </span>
                        <Switch
                          checked={evolutionApproved[id] ?? false}
                          onCheckedChange={(value) =>
                            setEvolutionApproved((current) => ({
                              ...current,
                              [id]: value,
                            }))
                          }
                        />
                      </div>
                    </div>
                    <p className="mt-1 rounded-sm border border-gold/20 bg-gold/[0.04] px-2 py-1.5 text-[10.5px] leading-relaxed text-gold/70">
                      {proposal.reason}
                    </p>

                    <div className="mt-2 grid gap-2 md:grid-cols-2">
                      <div className="rounded-sm border border-border/50 bg-ink-900/50 p-2">
                        <div className="text-[9px] uppercase tracking-[0.2em] text-muted-foreground/45">
                          旧 · 当前表层
                        </div>
                        <div className="mt-1 space-y-1 text-[10.5px] leading-relaxed text-muted-foreground/65">
                          <p>身份：{character?.evolving_profile.identity}</p>
                          <p>气场：{character?.evolving_profile.temperament}</p>
                          <p>
                            能力：
                            {joinPhrases(
                              character?.evolving_profile.abilities ?? [],
                            ) || '无'}
                          </p>
                          <p>
                            特质：
                            {joinPhrases(
                              character?.evolving_profile.traits ?? [],
                            ) || '无'}
                          </p>
                        </div>
                      </div>
                      <div className="space-y-1.5 rounded-sm border border-gold/25 bg-gold/[0.03] p-2">
                        <div className="text-[9px] uppercase tracking-[0.2em] text-gold/60">
                          新 · 待批准（可微调）
                        </div>
                        <Input
                          value={edit.identity}
                          onChange={(event) =>
                            updateEvolution(id, 'identity', event.target.value)
                          }
                          className="h-7 text-[11px]"
                          placeholder="新身份"
                        />
                        <Textarea
                          value={edit.temperament}
                          onChange={(event) =>
                            updateEvolution(
                              id,
                              'temperament',
                              event.target.value,
                            )
                          }
                          className="min-h-[44px] text-[11px]"
                          placeholder="新气场"
                        />
                        <Input
                          value={edit.abilities}
                          onChange={(event) =>
                            updateEvolution(id, 'abilities', event.target.value)
                          }
                          className="h-7 text-[11px]"
                          placeholder="能力（、分隔）"
                        />
                        <Input
                          value={edit.traits}
                          onChange={(event) =>
                            updateEvolution(id, 'traits', event.target.value)
                          }
                          className="h-7 text-[11px]"
                          placeholder="特质（、分隔）"
                        />
                      </div>
                    </div>
                  </div>
                )
              })
            )}
          </TabsContent>

          <TabsContent value="progression" className="space-y-3">
            {progressionEntries.length === 0 ? (
              <EmptyProposal
                icon={TrendingUp}
                title="本场没有触发破境"
                hint="当角色在场景中解锁硬瓶颈时，后端会自动生成破境建议单。"
              />
            ) : (
              progressionEntries.map(([id, proposal]) => {
                const edit = progressionEdits[id] ?? proposal.proposed
                return (
                  <ProgressionCard
                    key={id}
                    name={charName(id)}
                    proposal={proposal}
                    edit={edit}
                    approved={progressionApproved[id] ?? false}
                    onChange={(next) => updateProgression(id, next)}
                    onApprove={(value) =>
                      setProgressionApproved((current) => ({
                        ...current,
                        [id]: value,
                      }))
                    }
                  />
                )
              })
            )}
          </TabsContent>

          <TabsContent value="summary" className="space-y-2">
            {updated.map((character) => {
              const lastMemory = character.private_memory.at(-1)
              return (
                <div
                  key={character.id}
                  className="rounded-sm border border-border/60 bg-white/[0.015] p-3"
                >
                  <div className="flex items-center justify-between">
                    <span className="font-display text-[13px] tracking-wide text-foreground/85">
                      {character.immutable_core.name}
                    </span>
                    <Badge variant="secondary" className="normal-case">
                      {character.status.alive ? character.status.hp : '陨落'}
                    </Badge>
                  </div>
                  <div className="mt-1.5 space-y-1 text-[10.5px] leading-relaxed">
                    <p className="text-muted-foreground/70">
                      <span className="text-gold/55">世界观 · </span>
                      {character.cognitive_card.subjective_worldview}
                    </p>
                    <p className="text-muted-foreground/70">
                      <span className="text-gold/55">新目标 · </span>
                      {character.cognitive_card.current_goal}
                    </p>
                    {lastMemory ? (
                      <p className="text-muted-foreground/50">
                        <span className="text-gold/55">记忆 · </span>
                        {lastMemory}
                      </p>
                    ) : null}
                  </div>
                  <div className="mt-2 flex flex-wrap gap-1">
                    {Object.entries(character.relationships).map(
                      ([targetId, relation]) => (
                        <Badge
                          key={targetId}
                          variant={relation.trust >= 0 ? 'jade' : 'cinnabar'}
                          className="normal-case tracking-normal"
                        >
                          {charName(targetId)} {relation.trust > 0 ? '+' : ''}
                          {relation.trust}
                        </Badge>
                      ),
                    )}
                  </div>
                </div>
              )
            })}
          </TabsContent>

          <TabsContent value="threads" className="space-y-2.5">
            {threadSuggestions.length === 0 ? (
              <EmptyProposal
                icon={Sparkles}
                title="本场暂无伏笔变动建议"
                hint="你可在「叙事脉络」面板随时手动埋下、推进或回收伏笔。"
              />
            ) : (
              threadSuggestions.map((item, idx) => (
                <div
                  key={`${item.action}-${item.thread_id ?? item.title}-${idx}`}
                  className="flex items-start justify-between gap-3 rounded-sm border border-border/70 bg-white/[0.015] p-3"
                >
                  <div className="min-w-0 flex-1 space-y-1">
                    <div className="flex items-center gap-2">
                      <Badge variant="default" className="text-[10px]">
                        {item.action === 'plant'
                          ? '埋下新伏笔'
                          : item.action === 'hint'
                            ? '推进线索'
                            : '回收伏笔'}
                      </Badge>
                      <span className="text-[12.5px] font-medium text-foreground/90">
                        {item.title}
                      </span>
                    </div>
                    <p className="text-[11px] leading-relaxed text-muted-foreground/70">
                      {item.reason}
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="text-[10px] text-muted-foreground/60">
                      批准
                    </span>
                    <Switch
                      checked={threadSelected[idx] ?? false}
                      onCheckedChange={(value) =>
                        setThreadSelected((prev) => ({
                          ...prev,
                          [idx]: value,
                        }))
                      }
                    />
                  </div>
                </div>
              ))
            )}
          </TabsContent>
        </Tabs>
        </div>

        <DialogFooter className="shrink-0 border-t border-border/60 pt-3">
          {discardConfirm ? (
            <div className="flex flex-wrap items-center gap-2 sm:mr-auto">
              <span className="max-w-[240px] text-[10px] leading-relaxed text-[hsl(var(--cinnabar-bright))]">
                复盘与余波已落盘；未批准的蜕变/破境建议关闭后将无法找回。
              </span>
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setDiscardConfirm(false)}
                disabled={saving}
              >
                继续审阅
              </Button>
              <Button
                variant="destructive"
                size="sm"
                onClick={closeSettle}
                disabled={saving}
              >
                确认放弃
              </Button>
            </div>
          ) : (
            <Button
              variant="ghost"
              onClick={() => setDiscardConfirm(true)}
              disabled={saving}
              className="sm:mr-auto"
            >
              放弃本次建议
            </Button>
          )}
          <Button
            variant="outline"
            onClick={() => void approve('stage')}
            disabled={saving}
          >
            <FlaskConical className="size-3.5" />
            开一场余韵小剧场
          </Button>
          <Button
            variant="gold"
            onClick={() => void approve('macro')}
            disabled={saving}
          >
            {saving ? (
              <Loader2 className="size-3.5 animate-spin" />
            ) : (
              <Check className="size-3.5" />
            )}
            确认生效并回到日常
            <ArrowRight className="size-3.5" />
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function EmptyProposal({
  icon: Icon,
  title,
  hint,
}: {
  icon: typeof Sparkles
  title: string
  hint: string
}) {
  return (
    <div className="flex flex-col items-center justify-center rounded-sm border border-dashed border-border/60 px-4 py-10 text-center">
      <Icon className="size-6 text-muted-foreground/30" />
      <p className="mt-2 text-[12px] text-muted-foreground/60">{title}</p>
      <p className="mt-1 max-w-sm text-[10px] leading-relaxed text-muted-foreground/40">
        {hint}
      </p>
    </div>
  )
}

function ProgressionCard({
  name,
  proposal,
  edit,
  approved,
  onChange,
  onApprove,
}: {
  name: string
  proposal: ProgressionProposal
  edit: Progression
  approved: boolean
  onChange: (next: Progression) => void
  onApprove: (value: boolean) => void
}) {
  return (
    <div className="rounded-sm border border-border/70 bg-white/[0.015] p-3">
      <div className="flex items-center justify-between">
        <span className="font-display text-[14px] tracking-wide text-foreground/90">
          {name}
        </span>
        <div className="flex items-center gap-2">
          <span className="text-[9.5px] text-muted-foreground/50">批准破境</span>
          <Switch checked={approved} onCheckedChange={onApprove} />
        </div>
      </div>
      <p className="mt-1 rounded-sm border border-gold/20 bg-gold/[0.04] px-2 py-1.5 text-[10.5px] leading-relaxed text-gold/70">
        {proposal.reason}
      </p>

      <div className="mt-2 grid gap-2 md:grid-cols-2">
        <div className="rounded-sm border border-border/50 bg-ink-900/50 p-2">
          <div className="text-[9px] uppercase tracking-[0.2em] text-muted-foreground/45">
            当前
          </div>
          <div className="mt-1 text-[10.5px] leading-relaxed text-muted-foreground/65">
            <p>境界：{proposal.current.tier}</p>
            <p>进度：{proposal.current.exp_progress}%</p>
            <p>
              瓶颈：{proposal.current.bottleneck.locked ? '锁定' : '已开'} ·{' '}
              {proposal.current.bottleneck.requirement}
            </p>
          </div>
          <Progress
            value={proposal.current.exp_progress}
            className="mt-2 h-1"
          />
        </div>
        <div className="space-y-1.5 rounded-sm border border-gold/25 bg-gold/[0.03] p-2">
          <div className="text-[9px] uppercase tracking-[0.2em] text-gold/60">
            破境后 · 待批准
          </div>
          <p className="text-[9px] leading-relaxed text-muted-foreground/45">
            必须填写与当前不同的新境界名，不能沿用旧境界。
          </p>
          <Input
            value={edit.tier}
            onChange={(event) =>
              onChange({ ...edit, tier: event.target.value })
            }
            className="h-7 text-[11px]"
            placeholder="新境界"
          />
          <div className="flex items-center gap-2">
            <span className="text-[9.5px] text-muted-foreground/50">
              经验 {edit.exp_progress}%
            </span>
            <input
              type="range"
              min={0}
              max={100}
              value={edit.exp_progress}
              onChange={(event) =>
                onChange({
                  ...edit,
                  exp_progress: Number(event.target.value),
                })
              }
              className="h-1 flex-1 accent-[hsl(var(--gold))]"
            />
          </div>
          <div className="flex items-center gap-2">
            <Switch
              checked={edit.bottleneck.locked}
              onCheckedChange={(value) =>
                onChange({
                  ...edit,
                  bottleneck: { ...edit.bottleneck, locked: value },
                })
              }
            />
            <span className="text-[9.5px] text-muted-foreground/50">
              瓶颈锁定
            </span>
          </div>
          <Textarea
            value={edit.bottleneck.requirement}
            onChange={(event) =>
              onChange({
                ...edit,
                bottleneck: {
                  ...edit.bottleneck,
                  requirement: event.target.value,
                },
              })
            }
            className="min-h-[42px] text-[11px]"
            placeholder="下一阶段瓶颈条件"
          />
        </div>
      </div>
      <Separator className="mt-2 bg-border/40" />
      <p className="mt-1.5 text-[9px] tracking-wide text-muted-foreground/40">
        批准后仅写入该角色的 progression 字段；不会修改不可变内核。
      </p>
    </div>
  )
}
