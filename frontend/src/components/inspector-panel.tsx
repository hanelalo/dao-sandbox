import {
  Brain,
  Eye,
  Link2,
  Loader2,
  Save,
  ScrollText,
  ShieldAlert,
  Sparkles,
  Trash2,
  UserRound,
  X,
} from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { toast } from 'sonner'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Progress } from '@/components/ui/progress'
import { Separator } from '@/components/ui/separator'
import { Slider } from '@/components/ui/slider'
import { Switch } from '@/components/ui/switch'
import { Textarea } from '@/components/ui/textarea'
import { api } from '@/lib/api'
import { joinPhrases, splitPhrases } from '@/lib/utils'
import {
  selectSelectedCharacter,
  useSandboxStore,
} from '@/store/sandbox-store'
import type {
  Character,
  CharacterPatch,
  Relationship,
} from '@/types/api'

interface InspectorForm {
  name: string
  origin: string
  coreObsession: string
  location: string
  hp: string
  debuffs: string
  inventory: string
  identity: string
  temperament: string
  abilities: string
  traits: string
  tier: string
  expProgress: number
  bottleneckLocked: boolean
  bottleneckRequirement: string
  worldview: string
  goal: string
  relationships: Record<string, Relationship>
  revealedPhrases: string
  privateMemory: string
}

function toForm(character: Character): InspectorForm {
  return {
    name: character.immutable_core.name,
    origin: character.immutable_core.origin,
    coreObsession: character.immutable_core.core_obsession,
    location: character.location,
    hp: character.status.hp,
    debuffs: joinPhrases(character.status.debuffs),
    // 物品描述本身可能含逗号/顿号，必须换行分隔，避免保存时被拆碎。
    inventory: character.inventory.join('\n'),
    identity: character.evolving_profile.identity,
    temperament: character.evolving_profile.temperament,
    abilities: joinPhrases(character.evolving_profile.abilities),
    traits: joinPhrases(character.evolving_profile.traits),
    tier: character.progression.tier,
    expProgress: character.progression.exp_progress,
    bottleneckLocked: character.progression.bottleneck.locked,
    bottleneckRequirement: character.progression.bottleneck.requirement,
    worldview: character.cognitive_card.subjective_worldview,
    goal: character.cognitive_card.current_goal,
    relationships: structuredClone(character.relationships),
    revealedPhrases: joinPhrases(character.revealed_phrases),
    privateMemory: character.private_memory.join('\n'),
  }
}

function toPatch(form: InspectorForm, character: Character): CharacterPatch {
  const relationships: Record<string, Relationship> = {}
  const relationshipRemovals: string[] = []
  for (const [id, relation] of Object.entries(form.relationships)) {
    const impression = relation.impression.trim()
    if (impression.length === 0 && relation.trust === 0) {
      // 只删除原本存在的单个关系；不要误删其他标签页刚加入的关系。
      if (character.relationships[id]) relationshipRemovals.push(id)
      continue
    }
    relationships[id] = {
      trust: relation.trust,
      impression: impression || '（尚未形成清晰印象）',
    }
  }

  return {
    immutable_core: {
      name: form.name.trim(),
      origin: form.origin.trim(),
      core_obsession: form.coreObsession.trim(),
    },
    location: form.location.trim(),
    status: {
      hp: form.hp.trim(),
      alive: character.status.alive,
      debuffs: splitPhrases(form.debuffs),
    },
    inventory: form.inventory
      .split(/\r?\n/)
      .map((item) => item.trim())
      .filter(Boolean),
    evolving_profile: {
      identity: form.identity.trim(),
      temperament: form.temperament.trim(),
      abilities: splitPhrases(form.abilities),
      traits: splitPhrases(form.traits),
    },
    progression: {
      tier: form.tier.trim(),
      exp_progress: form.expProgress,
      bottleneck: {
        locked: form.bottleneckLocked,
        requirement: form.bottleneckRequirement.trim(),
      },
    },
    cognitive_card: {
      subjective_worldview: form.worldview.trim(),
      current_goal: form.goal.trim(),
    },
    relationships,
    relationship_removals: relationshipRemovals,
    revealed_phrases: splitPhrases(form.revealedPhrases),
    private_memory: form.privateMemory
      .split(/\r?\n/)
      .map((item) => item.trim())
      .filter(Boolean),
  }
}

function sameRelationships(
  a: Record<string, Relationship>,
  b: Record<string, Relationship>,
): boolean {
  const aIds = Object.keys(a)
  const bIds = Object.keys(b)
  if (aIds.length !== bIds.length) return false
  return aIds.every((id) => {
    const left = a[id]
    const right = b[id]
    return (
      right !== undefined &&
      left.trust === right.trust &&
      left.impression === right.impression
    )
  })
}

function isSameForm(a: InspectorForm, b: InspectorForm): boolean {
  return (
    a.name === b.name &&
    a.origin === b.origin &&
    a.coreObsession === b.coreObsession &&
    a.location === b.location &&
    a.hp === b.hp &&
    a.debuffs === b.debuffs &&
    a.inventory === b.inventory &&
    a.identity === b.identity &&
    a.temperament === b.temperament &&
    a.abilities === b.abilities &&
    a.traits === b.traits &&
    a.tier === b.tier &&
    a.expProgress === b.expProgress &&
    a.bottleneckLocked === b.bottleneckLocked &&
    a.bottleneckRequirement === b.bottleneckRequirement &&
    a.worldview === b.worldview &&
    a.goal === b.goal &&
    a.revealedPhrases === b.revealedPhrases &&
    a.privateMemory === b.privateMemory &&
    sameRelationships(a.relationships, b.relationships)
  )
}

/**
 * 外部推演/结算更新到达时，只保留用户实际改过的字段，
 * 其余字段吸收最新值，避免后续保存把新状态覆盖回旧快照。
 */
function mergeRelationships(
  next: Record<string, Relationship>,
  current: Record<string, Relationship>,
  baseline: Record<string, Relationship>,
): Record<string, Relationship> {
  const merged: Record<string, Relationship> = {}
  const ids = new Set([
    ...Object.keys(next),
    ...Object.keys(current),
    ...Object.keys(baseline),
  ])
  for (const id of ids) {
    const incoming = next[id]
    const edited = current[id]
    if (!edited) {
      if (incoming) merged[id] = incoming
      continue
    }
    const base = baseline[id] ?? { trust: 0, impression: '' }
    const untouched =
      edited.trust === base.trust && edited.impression === base.impression
    // 外部已删除该关系且用户没动过：跟随删除。
    if (!incoming && untouched) continue
    merged[id] = {
      trust:
        edited.trust === base.trust
          ? (incoming?.trust ?? edited.trust)
          : edited.trust,
      impression:
        edited.impression === base.impression
          ? (incoming?.impression ?? edited.impression)
          : edited.impression,
    }
  }
  return merged
}

function mergeExternal(
  next: InspectorForm,
  current: InspectorForm,
  baseline: InspectorForm,
): InspectorForm {
  const pick = <K extends Exclude<keyof InspectorForm, 'relationships'>>(
    key: K,
  ): InspectorForm[K] =>
    current[key] === baseline[key] ? next[key] : current[key]
  return {
    name: pick('name'),
    origin: pick('origin'),
    coreObsession: pick('coreObsession'),
    location: pick('location'),
    hp: pick('hp'),
    debuffs: pick('debuffs'),
    inventory: pick('inventory'),
    identity: pick('identity'),
    temperament: pick('temperament'),
    abilities: pick('abilities'),
    traits: pick('traits'),
    tier: pick('tier'),
    expProgress: pick('expProgress'),
    bottleneckLocked: pick('bottleneckLocked'),
    bottleneckRequirement: pick('bottleneckRequirement'),
    worldview: pick('worldview'),
    goal: pick('goal'),
    relationships: mergeRelationships(
      next.relationships,
      current.relationships,
      baseline.relationships,
    ),
    revealedPhrases: pick('revealedPhrases'),
    privateMemory: pick('privateMemory'),
  }
}

export function InspectorPanel() {
  const character = useSandboxStore(selectSelectedCharacter)
  const selectCharacter = useSandboxStore((state) => state.selectCharacter)

  if (!character) {
    return (
      <aside className="flex w-11 shrink-0 flex-col items-center border-l border-border/80 bg-ink-900/60 py-4">
        <Eye className="size-3.5 text-gold/50" />
        <span
          className="mt-3 font-display text-[10px] tracking-[0.3em] text-muted-foreground/50"
          style={{ writingMode: 'vertical-rl' }}
        >
          X 光透视
        </span>
        <div className="mt-auto flex flex-col items-center gap-1.5">
          <span className="size-1 rounded-full bg-border" />
          <span className="size-1 rounded-full bg-border" />
          <span className="size-1 rounded-full bg-border" />
        </div>
      </aside>
    )
  }

  return (
    <InspectorBody
      key={character.id}
      character={character}
      onClose={() => selectCharacter(null)}
    />
  )
}

function InspectorBody({
  character,
  onClose,
}: {
  character: Character
  onClose: () => void
}) {
  const characters = useSandboxStore((state) => state.characters)
  const scenes = useSandboxStore((state) => state.scenes)
  const setCharacter = useSandboxStore((state) => state.setCharacter)
  const setCharacters = useSandboxStore((state) => state.setCharacters)
  const isGenerating = useSandboxStore((state) => state.isGenerating)
  const isSettling = useSandboxStore((state) => state.isSettling)
  const isInjecting = useSandboxStore((state) => state.isInjecting)
  const isTimeskipping = useSandboxStore((state) => state.isTimeskipping)
  const busy =
    isGenerating || isSettling || isInjecting || isTimeskipping
  const [form, setForm] = useState<InspectorForm>(() => toForm(character))
  const [saving, setSaving] = useState(false)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const formRef = useRef(form)
  formRef.current = form
  const syncedRef = useRef(toForm(character))

  useEffect(() => {
    const baseline = syncedRef.current
    const next = toForm(character)
    if (isSameForm(formRef.current, baseline)) {
      syncedRef.current = next
      setForm(next)
      return
    }
    // 用户有未保存修改：吸收外部更新中未被用户改动的字段，保留用户的编辑。
    const merged = mergeExternal(next, formRef.current, baseline)
    syncedRef.current = next
    if (!isSameForm(formRef.current, merged)) setForm(merged)
  }, [character])

  const update = <K extends keyof InspectorForm>(
    key: K,
    value: InspectorForm[K],
  ) => {
    setForm((current) => ({ ...current, [key]: value }))
  }

  const updateRelationship = (
    id: string,
    patch: Partial<Relationship>,
  ) => {
    setForm((current) => {
      const existing = current.relationships[id] ?? {
        trust: 0,
        impression: '',
      }
      return {
        ...current,
        relationships: {
          ...current.relationships,
          [id]: { ...existing, ...patch },
        },
      }
    })
  }

  const otherCharacters = characters.filter((item) => item.id !== character.id)
  const dirty = !isSameForm(form, syncedRef.current)
  const inActiveScene = scenes.some(
    (scene) =>
      scene.status === 'ACTIVE' && scene.participants.includes(character.id),
  )

  const handleDelete = async () => {
    setDeleting(true)
    try {
      const result = await api.deleteCharacter(character.id)
      setCharacters(result.updated_characters)
      onClose()
      toast.success(
        `已删除角色「${character.immutable_core.name}」并清理关联关系（可通过时光机恢复）`,
      )
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '删除角色失败')
    } finally {
      setDeleting(false)
      setConfirmDelete(false)
    }
  }

  const save = async () => {
    // 用实时 store 判断，避免渲染快照在长请求开始/结束时过期。
    const live = useSandboxStore.getState()
    if (
      live.isGenerating ||
      live.isSettling ||
      live.isInjecting ||
      live.isTimeskipping
    ) {
      toast.info('推演 / 结算进行中，请等待本轮落盘后再保存')
      return
    }
    const submitted = form
    if (
      !submitted.name.trim() ||
      !submitted.origin.trim() ||
      !submitted.coreObsession.trim() ||
      !submitted.identity.trim() ||
      !submitted.temperament.trim() ||
      !submitted.tier.trim() ||
      !submitted.hp.trim() ||
      !submitted.bottleneckRequirement.trim() ||
      !submitted.worldview.trim() ||
      !submitted.goal.trim() ||
      !submitted.location.trim()
    ) {
      toast.error('姓名、出身、执念、身份、气场、境界与认知卡字段不能为空')
      return
    }

    setSaving(true)
    try {
      const liveCharacter =
        live.characters.find((item) => item.id === character.id) ?? character
      const updated = await api.patchCharacter(
        character.id,
        toPatch(submitted, liveCharacter),
      )
      setCharacter(updated)
      const next = toForm(updated)
      // 保存期间用户可能继续编辑；以提交时的快照为基线，保留这段时间的新编辑。
      const merged = mergeExternal(next, formRef.current, submitted)
      syncedRef.current = next
      setForm(merged)
      toast.success(`${updated.immutable_core.name} 的命格已改写`)
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '保存失败')
    } finally {
      setSaving(false)
    }
  }

  return (
    <aside className="flex w-[340px] shrink-0 flex-col border-l border-border/80 bg-ink-900/70 shadow-[-20px_0_60px_-40px_rgba(0,0,0,0.9)]">
      <div className="flex h-14 shrink-0 items-start justify-between border-b border-border/60 px-4 pt-3">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <Eye className="size-3.5 text-gold/70" />
            <span className="text-[10px] uppercase tracking-[0.26em] text-muted-foreground/60">
              X-Ray
            </span>
          </div>
          <h2 className="mt-0.5 truncate font-display text-lg tracking-[0.1em] text-foreground">
            {character.immutable_core.name}
          </h2>
        </div>
        <div className="flex items-center gap-1">
          <Badge variant={character.status.alive ? 'jade' : 'cinnabar'}>
            {character.status.alive ? '存世' : '陨落'}
          </Badge>
          <Button variant="ghost" size="icon-sm" onClick={onClose}>
            <X className="size-3.5" />
          </Button>
        </div>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4">
        <section className="rounded-sm border border-cinnabar/25 bg-cinnabar/[0.035] p-3">
          <div className="mb-2 flex items-center gap-1.5 text-[10px] uppercase tracking-[0.22em] text-[hsl(var(--cinnabar-bright))]">
            <UserRound className="size-3" />
            不可变内核 · 天道特权编辑
          </div>
          <div className="space-y-2">
            <div className="space-y-1">
              <Label htmlFor="core-name">姓名</Label>
              <Input
                id="core-name"
                value={form.name}
                onChange={(event) => update('name', event.target.value)}
              />
            </div>
            <div className="space-y-1">
              <Label htmlFor="core-origin">出身</Label>
              <Textarea
                id="core-origin"
                value={form.origin}
                onChange={(event) => update('origin', event.target.value)}
                className="min-h-[58px] text-[11.5px]"
              />
            </div>
            <div className="space-y-1">
              <Label htmlFor="core-obsession">底层执念</Label>
              <Textarea
                id="core-obsession"
                value={form.coreObsession}
                onChange={(event) =>
                  update('coreObsession', event.target.value)
                }
                className="min-h-[58px] text-[11.5px]"
              />
            </div>
          </div>
          <p className="mt-2 text-[9px] leading-relaxed text-muted-foreground/45">
            修改会覆写角色底层设定，属于天道特权；普通结算与 Agent 路径不会触碰此区。
          </p>
        </section>

        <section className="mt-4 space-y-3">
          <div className="flex items-center gap-1.5 text-[10px] uppercase tracking-[0.22em] text-gold/70">
            <Sparkles className="size-3" />
            可演化表层
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="identity">身份</Label>
            <Input
              id="identity"
              value={form.identity}
              onChange={(event) => update('identity', event.target.value)}
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="temperament">气场 / 性格</Label>
            <Textarea
              id="temperament"
              value={form.temperament}
              onChange={(event) => update('temperament', event.target.value)}
              className="min-h-[56px]"
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="abilities">能力（、分隔）</Label>
            <Textarea
              id="abilities"
              value={form.abilities}
              onChange={(event) => update('abilities', event.target.value)}
              className="min-h-[56px]"
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="traits">特质 / 伤疤（、分隔）</Label>
            <Input
              id="traits"
              value={form.traits}
              onChange={(event) => update('traits', event.target.value)}
              placeholder="暂无"
            />
          </div>
        </section>

        <Separator className="my-4 bg-border/60" />

        <section className="space-y-3">
          <div className="flex items-center gap-1.5 text-[10px] uppercase tracking-[0.22em] text-gold/70">
            <ShieldAlert className="size-3" />
            修为与瓶颈
          </div>
          <div className="flex items-end gap-2">
            <div className="flex-1 space-y-1.5">
              <Label htmlFor="tier">境界</Label>
              <Input
                id="tier"
                value={form.tier}
                onChange={(event) => update('tier', event.target.value)}
              />
            </div>
            <div className="w-16 space-y-1.5">
              <Label htmlFor="hp">伤势</Label>
              <Input
                id="hp"
                value={form.hp}
                onChange={(event) => update('hp', event.target.value)}
              />
            </div>
          </div>
          <div className="space-y-2 rounded-sm border border-border/60 p-2.5">
            <div className="flex items-center justify-between text-[11px]">
              <span className="text-muted-foreground/70">修为进度</span>
              <span className="font-mono text-gold">
                {form.expProgress}%
              </span>
            </div>
            <Slider
              value={[form.expProgress]}
              min={0}
              max={100}
              step={1}
              onValueChange={([value]) => update('expProgress', value ?? 0)}
            />
            <div className="flex items-center justify-between pt-1">
              <div className="flex items-center gap-2">
                <Switch
                  checked={form.bottleneckLocked}
                  onCheckedChange={(value) =>
                    update('bottleneckLocked', value)
                  }
                />
                <span className="text-[11px] text-muted-foreground/70">
                  瓶颈锁定
                </span>
              </div>
              {form.bottleneckLocked && form.expProgress >= 100 ? (
                <span className="text-[9.5px] tracking-wide text-cinnabar">
                  急需机缘突破
                </span>
              ) : null}
            </div>
            <Progress value={form.expProgress} className="h-1" />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="bottleneck">破境条件</Label>
            <Textarea
              id="bottleneck"
              value={form.bottleneckRequirement}
              onChange={(event) =>
                update('bottleneckRequirement', event.target.value)
              }
              className="min-h-[48px]"
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="debuffs">负面状态（、分隔）</Label>
            <Input
              id="debuffs"
              value={form.debuffs}
              onChange={(event) => update('debuffs', event.target.value)}
              placeholder="暂无"
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="inventory">随身底牌 / 物品（每行一条）</Label>
            <Textarea
              id="inventory"
              value={form.inventory}
              onChange={(event) => update('inventory', event.target.value)}
              placeholder="例：青云宗护身玉佩（可抵挡一次致命物理攻击）"
              className="min-h-[56px]"
            />
            <p className="text-[9px] leading-relaxed text-muted-foreground/45">
              随角色移动的底牌；场内容易消耗或易主，裁判每轮可通过
              inventory_add / inventory_remove 增删。
            </p>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="location">当前所在</Label>
            <Input
              id="location"
              value={form.location}
              onChange={(event) => update('location', event.target.value)}
            />
          </div>
        </section>

        <Separator className="my-4 bg-border/60" />

        <section className="space-y-3">
          <div className="flex items-center gap-1.5 text-[10px] uppercase tracking-[0.22em] text-gold/70">
            <Brain className="size-3" />
            认知卡
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="worldview">主观世界观</Label>
            <Textarea
              id="worldview"
              value={form.worldview}
              onChange={(event) => update('worldview', event.target.value)}
              className="min-h-[72px]"
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="goal">当前目标</Label>
            <Textarea
              id="goal"
              value={form.goal}
              onChange={(event) => update('goal', event.target.value)}
              className="min-h-[56px]"
            />
          </div>
        </section>

        <Separator className="my-4 bg-border/60" />

        <section className="space-y-3">
          <div className="flex items-center gap-1.5 text-[10px] uppercase tracking-[0.22em] text-gold/70">
            <Link2 className="size-3" />
            关系网
          </div>
          <p className="text-[9px] leading-relaxed text-muted-foreground/40">
            信任归零且印象留空，保存时会删除该条关系。
          </p>
          {otherCharacters.map((other) => {
            const relation = form.relationships[other.id] ?? {
              trust: 0,
              impression: '',
            }
            return (
              <div
                key={other.id}
                className="rounded-sm border border-border/60 p-2.5"
              >
                <div className="flex items-center justify-between">
                  <span className="text-[12px] text-foreground/85">
                    {other.immutable_core.name}
                  </span>
                  <span
                    className={
                      relation.trust >= 0
                        ? 'font-mono text-[11px] text-jade'
                        : 'font-mono text-[11px] text-cinnabar'
                    }
                  >
                    {relation.trust > 0 ? '+' : ''}
                    {relation.trust}
                  </span>
                </div>
                <Slider
                  className="mt-2"
                  value={[relation.trust]}
                  min={-100}
                  max={100}
                  step={1}
                  onValueChange={([value]) =>
                    updateRelationship(other.id, { trust: value ?? 0 })
                  }
                />
                <Input
                  className="mt-2 h-7 text-[11px]"
                  value={relation.impression}
                  placeholder="印象"
                  onChange={(event) =>
                    updateRelationship(other.id, {
                      impression: event.target.value,
                    })
                  }
                />
              </div>
            )
          })}
        </section>

        <Separator className="my-4 bg-border/60" />

        <section className="space-y-2">
          <div className="flex items-center gap-1.5 text-[10px] uppercase tracking-[0.22em] text-gold/70">
            <Sparkles className="size-3" />
            已合法揭示的短语
          </div>
          <Textarea
            value={form.revealedPhrases}
            onChange={(event) => update('revealedPhrases', event.target.value)}
            placeholder="由 inject.reveal_phrases 持久化的授权短语"
            className="min-h-[48px] text-[11.5px]"
          />
        </section>

        <Separator className="my-4 bg-border/60" />

        <section>
          <div className="mb-2 flex items-center justify-between">
            <div className="flex items-center gap-1.5 text-[10px] uppercase tracking-[0.22em] text-gold/70">
              <ScrollText className="size-3" />
              私有记忆
            </div>
            <span className="text-[9px] uppercase tracking-[0.16em] text-muted-foreground/40">
              每行一条
            </span>
          </div>
          <Textarea
            value={form.privateMemory}
            onChange={(event) => update('privateMemory', event.target.value)}
            placeholder="每行一条私有记忆……"
            className="min-h-[150px] text-[11px]"
          />
          <p className="mt-1 text-[9px] leading-relaxed text-muted-foreground/45">
            仅该角色自己可见；复盘、日常快进与 inject.reveal_phrases 会追加新内容。
          </p>
        </section>
      </div>

      <div className="shrink-0 border-t border-border/70 bg-ink-900/80 p-3">
        {confirmDelete ? (
          <div className="mb-2.5 rounded-sm border border-cinnabar/40 bg-cinnabar/[0.08] p-2.5">
            <p className="text-[11px] font-medium text-[hsl(var(--cinnabar-bright))]">
              永久删除「{character.immutable_core.name}」？
            </p>
            <p className="mt-1 text-[9.5px] leading-relaxed text-muted-foreground/70">
              将删除该角色档案并清理其他角色指向其的关系网；历史已结算场景保持原貌，误删可在时光机中回滚恢复。
            </p>
            <div className="mt-2 flex items-center gap-1.5">
              <Button
                variant="destructive"
                size="sm"
                onClick={() => void handleDelete()}
                disabled={deleting || busy}
              >
                {deleting ? (
                  <Loader2 className="size-3 animate-spin" />
                ) : (
                  <Trash2 className="size-3" />
                )}
                确认删除
              </Button>
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setConfirmDelete(false)}
                disabled={deleting}
              >
                取消
              </Button>
            </div>
          </div>
        ) : null}

        <div className="flex items-center gap-2">
          <Button
            variant="gold"
            className="flex-1"
            onClick={save}
            disabled={saving || deleting || !dirty || busy}
            title={
              busy
                ? '推演 / 结算进行中，保存会覆盖新状态，请等待本轮落盘'
                : undefined
            }
          >
            {saving ? (
              <Loader2 className="size-3.5 animate-spin" />
            ) : (
              <Save className="size-3.5" />
            )}
            {busy ? '等待本轮落盘' : dirty ? '保存改写' : '已同步'}
          </Button>
          <Button
            variant="ghost"
            size="icon"
            onClick={() => {
              const next = toForm(character)
              syncedRef.current = next
              setForm(next)
            }}
            disabled={!dirty || saving || deleting}
            title="还原未保存修改"
          >
            <X className="size-3.5" />
          </Button>
          <Button
            variant="ghost"
            size="icon"
            onClick={() => setConfirmDelete((value) => !value)}
            disabled={busy || saving || deleting || inActiveScene}
            title={
              inActiveScene
                ? '该角色正在进行中的场景中，请先喊卡结算后再删除'
                : '删除该角色（误删可通过时光机恢复）'
            }
            className="text-muted-foreground/60 hover:bg-cinnabar/10 hover:text-cinnabar"
          >
            <Trash2 className="size-3.5" />
          </Button>
        </div>
        <p className="mt-1.5 text-center text-[9px] tracking-wide text-muted-foreground/40">
          {busy
            ? '推演 / 结算进行中：未编辑字段自动合并最新状态，本轮落盘后可保存'
            : '保存后下一轮推演立即生效 · 直接写回本地 JSON'}
        </p>
      </div>
    </aside>
  )
}
