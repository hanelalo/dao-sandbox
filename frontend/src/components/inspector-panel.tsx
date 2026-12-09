import {
  Brain,
  Eye,
  ImagePlus,
  KeyRound,
  Link2,
  Loader2,
  Palette,
  Pin,
  PinOff,
  Plus,
  Save,
  ScrollText,
  ShieldAlert,
  Sparkles,
  Trash2,
  UserRound,
  X,
} from 'lucide-react'
import { useEffect, useRef, useState, type ChangeEvent } from 'react'
import { toast } from 'sonner'
import {
  ACCENT_COLOR_OPTIONS,
  CharacterAvatar,
} from '@/components/character-avatar'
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
import { cn, joinPhrases, splitPhrases } from '@/lib/utils'
import {
  selectSelectedCharacter,
  useSandboxStore,
} from '@/store/sandbox-store'
import type {
  AccentColor,
  Character,
  CharacterKnowledgeResponse,
  CharacterMemoriesResponse,
  CharacterPatch,
  CharacterTier,
  Persona,
  Relationship,
} from '@/types/api'

interface InspectorForm {
  name: string
  origin: string
  coreObsession: string
  tierLevel: CharacterTier
  location: string
  locationId: string
  hp: string
  debuffs: string
  inventory: string
  identity: string
  temperament: string
  abilities: string
  traits: string
  tier: string
  realmId: string
  stageIndex: string
  expProgress: number
  bottleneckLocked: boolean
  bottleneckRequirement: string
  worldview: string
  goal: string
  relationships: Record<string, Relationship>
  coreCommitments: string
  agendaGoal: string
  agendaLocationIntentId: string
  agendaStepsText: string
  revealedPhrases: string
  privateMemory: string
  accentColor: AccentColor | null
  sealText: string
}

function toForm(character: Character): InspectorForm {
  return {
    name: character.immutable_core.name,
    origin: character.immutable_core.origin,
    coreObsession: character.immutable_core.core_obsession,
    tierLevel: character.tier_level ?? 'major',
    location: character.location,
    locationId: character.location_id ?? '',
    hp: character.status.hp,
    debuffs: joinPhrases(character.status.debuffs),
    // 物品描述本身可能含逗号/顿号，必须换行分隔，避免保存时被拆碎。
    inventory: character.inventory.join('\n'),
    identity: character.evolving_profile.identity,
    temperament: character.evolving_profile.temperament,
    abilities: joinPhrases(character.evolving_profile.abilities),
    traits: joinPhrases(character.evolving_profile.traits),
    tier: character.progression.tier,
    realmId: character.progression.realm_id ?? '',
    stageIndex:
      character.progression.stage_index !== null &&
      character.progression.stage_index !== undefined
        ? String(character.progression.stage_index)
        : '',
    expProgress: character.progression.exp_progress,
    bottleneckLocked: character.progression.bottleneck.locked,
    bottleneckRequirement: character.progression.bottleneck.requirement,
    worldview: character.cognitive_card.subjective_worldview,
    goal: character.cognitive_card.current_goal,
    relationships: structuredClone(character.relationships),
    coreCommitments: (character.core_commitments ?? []).join('\n'),
    agendaGoal: character.agenda?.long_term_goal ?? '',
    agendaLocationIntentId: character.agenda?.location_intent_id ?? '',
    agendaStepsText: (character.agenda?.current_plan ?? [])
      .map((step) => step.description)
      .join('\n'),
    revealedPhrases: joinPhrases(character.revealed_phrases),
    privateMemory: character.private_memory.join('\n'),
    accentColor: character.visual?.accent_color ?? null,
    sealText: character.visual?.seal_text ?? '',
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
    tier_level: form.tierLevel,
    immutable_core: {
      name: form.name.trim(),
      origin: form.origin.trim(),
      core_obsession: form.coreObsession.trim(),
    },
    location: form.location.trim(),
    location_id: form.locationId || null,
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
      realm_id: form.realmId || null,
      stage_index:
        form.stageIndex !== '' ? Number.parseInt(form.stageIndex, 10) : null,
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
    core_commitments: form.coreCommitments
      .split(/\r?\n/)
      .map((item) => item.trim())
      .filter(Boolean)
      .slice(0, 5),
    agenda: form.agendaGoal.trim()
      ? {
          long_term_goal: form.agendaGoal.trim(),
          location_intent_id: form.agendaLocationIntentId || null,
          current_plan: form.agendaStepsText
            .split(/\r?\n/)
            .map((line) => line.trim())
            .filter(Boolean)
            .slice(0, 5)
            .map((description) => ({
              description,
              status: 'pending' as const,
            })),
          travel_days_progress: character.agenda?.travel_days_progress ?? 0,
        }
      : null,
    clear_agenda: !form.agendaGoal.trim(),
    revealed_phrases: splitPhrases(form.revealedPhrases),
    private_memory: form.privateMemory
      .split(/\r?\n/)
      .map((item) => item.trim())
      .filter(Boolean),
    visual: {
      accent_color: form.accentColor,
      seal_text: form.sealText.trim() || null,
    },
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
    a.tierLevel === b.tierLevel &&
    a.location === b.location &&
    a.locationId === b.locationId &&
    a.hp === b.hp &&
    a.debuffs === b.debuffs &&
    a.inventory === b.inventory &&
    a.identity === b.identity &&
    a.temperament === b.temperament &&
    a.abilities === b.abilities &&
    a.traits === b.traits &&
    a.tier === b.tier &&
    a.realmId === b.realmId &&
    a.stageIndex === b.stageIndex &&
    a.expProgress === b.expProgress &&
    a.bottleneckLocked === b.bottleneckLocked &&
    a.bottleneckRequirement === b.bottleneckRequirement &&
    a.worldview === b.worldview &&
    a.goal === b.goal &&
    a.coreCommitments === b.coreCommitments &&
    a.agendaGoal === b.agendaGoal &&
    a.agendaLocationIntentId === b.agendaLocationIntentId &&
    a.agendaStepsText === b.agendaStepsText &&
    a.revealedPhrases === b.revealedPhrases &&
    a.privateMemory === b.privateMemory &&
    a.accentColor === b.accentColor &&
    a.sealText === b.sealText &&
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
    tierLevel: pick('tierLevel'),
    location: pick('location'),
    locationId: pick('locationId'),
    hp: pick('hp'),
    debuffs: pick('debuffs'),
    inventory: pick('inventory'),
    identity: pick('identity'),
    temperament: pick('temperament'),
    abilities: pick('abilities'),
    traits: pick('traits'),
    tier: pick('tier'),
    realmId: pick('realmId'),
    stageIndex: pick('stageIndex'),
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
    coreCommitments: pick('coreCommitments'),
    agendaGoal: pick('agendaGoal'),
    agendaLocationIntentId: pick('agendaLocationIntentId'),
    agendaStepsText: pick('agendaStepsText'),
    privateMemory: pick('privateMemory'),
    accentColor: pick('accentColor'),
    sealText: pick('sealText'),
  }
}

export function InspectorPanel() {
  const character = useSandboxStore(selectSelectedCharacter)
  const selectCharacter = useSandboxStore((state) => state.selectCharacter)

  if (!character) {
    return (
      <aside className="hidden w-11 shrink-0 flex-col items-center border-l border-border/80 bg-ink-900/60 py-4 lg:flex">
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
  const powerSystem = useSandboxStore((state) => state.powerSystem)
  const locationEntities = useSandboxStore((state) => state.locations)
  const factionEntities = useSandboxStore((state) => state.factions)
  const itemEntities = useSandboxStore((state) => state.items)
  const setCharacter = useSandboxStore((state) => state.setCharacter)
  const setCharacters = useSandboxStore((state) => state.setCharacters)
  const bumpAvatarVersion = useSandboxStore((state) => state.bumpAvatarVersion)
  const isGenerating = useSandboxStore((state) => state.isGenerating)
  const isSettling = useSandboxStore((state) => state.isSettling)
  const isInjecting = useSandboxStore((state) => state.isInjecting)
  const isTimeskipping = useSandboxStore((state) => state.isTimeskipping)
  const busy =
    isGenerating || isSettling || isInjecting || isTimeskipping
  const [form, setForm] = useState<InspectorForm>(() => toForm(character))
  const [saving, setSaving] = useState(false)
  const [avatarBusy, setAvatarBusy] = useState(false)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const avatarInputRef = useRef<HTMLInputElement>(null)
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

  const handleAvatarUpload = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0]
    event.target.value = ''
    if (!file) return
    if (file.size > 512 * 1024) {
      toast.error('头像图片不能超过 512 KB')
      return
    }
    setAvatarBusy(true)
    try {
      const updated = await api.uploadCharacterAvatar(character.id, file)
      setCharacter(updated)
      bumpAvatarVersion(character.id)
      toast.success('角色头像已更新')
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '上传头像失败')
    } finally {
      setAvatarBusy(false)
    }
  }

  const handleAvatarDelete = async () => {
    setAvatarBusy(true)
    try {
      const updated = await api.deleteCharacterAvatar(character.id)
      setCharacter(updated)
      bumpAvatarVersion(character.id)
      toast.success('已清除本地头像，回退为汉字印章')
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '清除头像失败')
    } finally {
      setAvatarBusy(false)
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
    <>
      <div
        className="fixed inset-0 z-40 bg-black/60 backdrop-blur-xs lg:hidden"
        onClick={onClose}
        aria-hidden="true"
      />
      <aside className="fixed inset-y-0 right-0 z-50 flex w-[340px] max-w-[92vw] shrink-0 flex-col border-l border-border/80 bg-ink-900/95 shadow-[-20px_0_60px_-40px_rgba(0,0,0,0.9)] backdrop-blur-xl lg:static lg:z-auto lg:bg-ink-900/70">
        <div className="flex h-16 shrink-0 items-center justify-between border-b border-border/60 px-4">
          <div className="flex min-w-0 items-center gap-2.5">
            <CharacterAvatar character={character} size="md" />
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
          <section className="mb-4 rounded-sm border border-border/70 bg-white/[0.02] p-3">
            <div className="mb-2 flex items-center gap-1.5 text-[10px] uppercase tracking-[0.22em] text-gold/75">
              <Palette className="size-3" />
              视觉辨识度 · 色标 / 印章 / 头像
            </div>
            <div className="space-y-2.5">
              <div>
                <div className="mb-1.5 flex items-center justify-between text-[10px] text-muted-foreground/70">
                  <span>主题色标</span>
                  <button
                    type="button"
                    onClick={() => update('accentColor', null)}
                    className={cn(
                      'rounded-[2px] px-1.5 py-0.5 text-[9.5px] transition-colors',
                      form.accentColor === null
                        ? 'bg-gold/15 text-gold'
                        : 'text-muted-foreground/60 hover:text-foreground',
                    )}
                  >
                    自动哈希
                  </button>
                </div>
                <div className="grid grid-cols-4 gap-1.5">
                  {ACCENT_COLOR_OPTIONS.map((option) => {
                    const active = form.accentColor === option.id
                    return (
                      <button
                        key={option.id}
                        type="button"
                        onClick={() => update('accentColor', option.id)}
                        className={cn(
                          'flex items-center gap-1.5 rounded-sm border px-2 py-1 text-[10px] transition-colors',
                          active
                            ? cn(option.border, option.bg, option.text)
                            : 'border-border/60 text-muted-foreground/70 hover:border-border hover:text-foreground',
                        )}
                      >
                        <span
                          className={cn('size-2 rounded-full', option.swatch)}
                        />
                        {option.label}
                      </button>
                    )
                  })}
                </div>
              </div>

              <div className="grid grid-cols-[1fr_auto] items-end gap-2">
                <div className="space-y-1">
                  <Label htmlFor="visual-seal">印章文字（1~2 字，留空取姓）</Label>
                  <Input
                    id="visual-seal"
                    value={form.sealText}
                    maxLength={2}
                    placeholder={character.immutable_core.name.slice(0, 1)}
                    onChange={(event) => update('sealText', event.target.value)}
                    className="h-8 text-[12px]"
                  />
                </div>
                <div className="flex items-center gap-1">
                  <input
                    ref={avatarInputRef}
                    type="file"
                    accept="image/png,image/jpeg,image/webp"
                    onChange={(event) => void handleAvatarUpload(event)}
                    className="hidden"
                  />
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    disabled={busy || avatarBusy || saving}
                    onClick={() => avatarInputRef.current?.click()}
                    className="h-8 gap-1 px-2 text-[10.5px]"
                    title="上传本地 PNG / JPEG / WebP（<= 512 KB）"
                  >
                    {avatarBusy ? (
                      <Loader2 className="size-3 animate-spin" />
                    ) : (
                      <ImagePlus className="size-3" />
                    )}
                    头像
                  </Button>
                  {character.visual?.avatar_file ? (
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      disabled={busy || avatarBusy || saving}
                      onClick={() => void handleAvatarDelete()}
                      className="h-8 px-2 text-[10.5px] text-muted-foreground/70 hover:text-cinnabar"
                      title="清除本地头像"
                    >
                      清除
                    </Button>
                  ) : null}
                </div>
              </div>
            </div>
          </section>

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
              <div className="flex items-center justify-between gap-2">
                <Label htmlFor="tier-level">角色分级</Label>
                {character.tier_level === 'extra' ||
                character.tier_level === 'minor' ? (
                  <button
                    type="button"
                    disabled={busy || saving}
                    onClick={async () => {
                      const nextTier =
                        character.tier_level === 'extra' ? 'minor' : 'major'
                      try {
                        const promoted = await api.promoteCharacter(
                          character.id,
                          { target_tier_level: nextTier },
                        )
                        setCharacter(promoted)
                        toast.success(
                          `${promoted.immutable_core.name} 已晋升为 ${nextTier}`,
                        )
                      } catch (error) {
                        toast.error(
                          error instanceof Error ? error.message : '晋升失败',
                        )
                      }
                    }}
                    className="text-[10px] text-gold hover:underline disabled:opacity-50"
                  >
                    晋升为 {character.tier_level === 'extra' ? 'minor' : 'major'}
                  </button>
                ) : null}
              </div>
              <select
                id="tier-level"
                value={form.tierLevel}
                onChange={(event) =>
                  update('tierLevel', event.target.value as CharacterTier)
                }
                className="h-9 w-full rounded-sm border border-input bg-ink-800 px-2 text-[11.5px]"
              >
                <option value="protagonist">protagonist（主角）</option>
                <option value="major">major（主要）</option>
                <option value="minor">minor（次要）</option>
                <option value="extra">extra（群演）</option>
              </select>
            </div>
            <div className="w-20 space-y-1.5">
              <Label htmlFor="hp">伤势</Label>
              <Input
                id="hp"
                value={form.hp}
                onChange={(event) => update('hp', event.target.value)}
              />
            </div>
          </div>
          {powerSystem ? (
            <div className="grid grid-cols-2 gap-2">
              <div className="space-y-1">
                <Label htmlFor="realm-id">实体境界</Label>
                <select
                  id="realm-id"
                  value={form.realmId}
                  onChange={(event) => {
                    const nextRealmId = event.target.value
                    const realm = powerSystem.realms.find(
                      (r) => r.id === nextRealmId,
                    )
                    update('realmId', nextRealmId)
                    update('stageIndex', '')
                    if (realm) update('tier', realm.name)
                  }}
                  className="h-8 w-full rounded-sm border border-input bg-ink-800 px-2 text-[11px]"
                >
                  <option value="">自由文本境界</option>
                  {powerSystem.realms.map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.name}
                    </option>
                  ))}
                </select>
              </div>
              <div className="space-y-1">
                <Label htmlFor="stage-index">细分星级</Label>
                <select
                  id="stage-index"
                  value={form.stageIndex}
                  disabled={!form.realmId}
                  onChange={(event) => {
                    const idxText = event.target.value
                    update('stageIndex', idxText)
                    const realm = powerSystem.realms.find(
                      (r) => r.id === form.realmId,
                    )
                    if (realm) {
                      const idx = Number.parseInt(idxText, 10)
                      const stage = Number.isFinite(idx)
                        ? realm.stages[idx]
                        : undefined
                      update(
                        'tier',
                        stage ? `${realm.name}·${stage.name}` : realm.name,
                      )
                    }
                  }}
                  className="h-8 w-full rounded-sm border border-input bg-ink-800 px-2 text-[11px] disabled:opacity-40"
                >
                  <option value="">无星级</option>
                  {(
                    powerSystem.realms.find((r) => r.id === form.realmId)
                      ?.stages ?? []
                  ).map((st, idx) => (
                    <option key={st.name} value={String(idx)}>
                      {st.name}
                    </option>
                  ))}
                </select>
              </div>
            </div>
          ) : null}
          <div className="space-y-1.5">
            <Label htmlFor="tier">境界展示名</Label>
            <Input
              id="tier"
              value={form.tier}
              onChange={(event) => update('tier', event.target.value)}
            />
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
            {locationEntities.length > 0 ? (
              <select
                value={form.locationId}
                onChange={(event) => {
                  const nextId = event.target.value
                  update('locationId', nextId)
                  const loc = locationEntities.find((l) => l.id === nextId)
                  if (loc) update('location', loc.name)
                }}
                className="mb-1 h-8 w-full rounded-sm border border-input bg-ink-800 px-2 text-[11px]"
              >
                <option value="">自由填写地点</option>
                {locationEntities.map((loc) => (
                  <option key={loc.id} value={loc.id}>
                    {loc.name}
                  </option>
                ))}
              </select>
            ) : null}
            <Input
              id="location"
              value={form.location}
              onChange={(event) => update('location', event.target.value)}
            />
          </div>
          <div className="space-y-1.5 rounded-sm border border-border/60 bg-white/[0.015] p-2">
            <div className="text-[10px] text-muted-foreground/70">
              所属势力与关键物品（单一事实来源，在世界设定中编辑）
            </div>
            <div className="flex flex-wrap gap-1">
              {(character.faction_ids ?? []).map((fid) => {
                const fac = factionEntities.find((f) => f.id === fid)
                return (
                  <Badge key={fid} variant="secondary" className="text-[9.5px]">
                    {fac?.name ?? fid}
                  </Badge>
                )
              })}
              {(character.item_ids ?? []).map((iid) => {
                const item = itemEntities.find((i) => i.id === iid)
                return (
                  <Badge key={iid} variant="default" className="text-[9.5px]">
                    {item?.name ?? iid}
                  </Badge>
                )
              })}
              {(character.faction_ids ?? []).length === 0 &&
              (character.item_ids ?? []).length === 0 ? (
                <span className="text-[10px] text-muted-foreground/45">
                  暂无绑定势力或关键物品
                </span>
              ) : null}
            </div>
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

        <section className="space-y-2.5">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-1.5 text-[10px] uppercase tracking-[0.22em] text-gold/70">
              <ScrollText className="size-3" />
              角色议程 · 天道视角
            </div>
            <span className="text-[9px] text-muted-foreground/45">
              绝不注入他人上下文
            </span>
          </div>
          <div className="space-y-1">
            <Label htmlFor="agenda-goal">长期议程目标</Label>
            <Input
              id="agenda-goal"
              value={form.agendaGoal}
              onChange={(event) => update('agendaGoal', event.target.value)}
              placeholder="留空表示无独立议程；例：潜入加玛帝都夺取异火"
              className="h-8 text-[11px]"
            />
          </div>
          {locationEntities.length > 0 ? (
            <div className="space-y-1">
              <Label htmlFor="agenda-loc">前往意图地点</Label>
              <select
                id="agenda-loc"
                value={form.agendaLocationIntentId}
                onChange={(event) =>
                  update('agendaLocationIntentId', event.target.value)
                }
                className="h-8 w-full rounded-sm border border-input bg-ink-800 px-2 text-[11px]"
              >
                <option value="">暂不移动</option>
                {locationEntities.map((loc) => (
                  <option key={loc.id} value={loc.id}>
                    前往：{loc.name}
                  </option>
                ))}
              </select>
            </div>
          ) : null}
          <div className="space-y-1">
            <Label htmlFor="agenda-steps">行动计划（每行一步，最多 5 步）</Label>
            <Textarea
              id="agenda-steps"
              value={form.agendaStepsText}
              onChange={(event) => update('agendaStepsText', event.target.value)}
              placeholder="每行一步具体计划……"
              className="min-h-[54px] text-[11px]"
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

        <CharacterKnowledgeSection character={character} busy={busy} />

        <Separator className="my-4 bg-border/60" />

        <section className="space-y-2">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-1.5 text-[10px] uppercase tracking-[0.22em] text-gold/70">
              <Pin className="size-3" />
              核心承诺（最多 5 条）
            </div>
            <span className="text-[9px] text-muted-foreground/45">
              每行一条 · 永驻上下文
            </span>
          </div>
          <Textarea
            value={form.coreCommitments}
            onChange={(event) => update('coreCommitments', event.target.value)}
            placeholder="例如：三年之后必上云岚宗"
            className="min-h-[60px] text-[11px]"
          />
        </section>

        <Separator className="my-4 bg-border/60" />

        <CharacterMemoriesSection character={character} busy={busy} />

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
    </>
  )
}

const SOURCE_BADGE: Record<'public' | 'direct' | 'faction', { label: string; variant: 'jade' | 'default' | 'secondary' }> = {
  public: { label: '公开', variant: 'jade' },
  direct: { label: '直知', variant: 'default' },
  faction: { label: '势力', variant: 'secondary' },
}

function CharacterKnowledgeSection({
  character,
  busy,
}: {
  character: Character
  busy: boolean
}) {
  const facts = useSandboxStore((state) => state.facts)
  const setCharacter = useSandboxStore((state) => state.setCharacter)

  const [knowledge, setKnowledge] = useState<CharacterKnowledgeResponse | null>(
    null,
  )
  const [loadingKnowledge, setLoadingKnowledge] = useState(false)
  const [newAlias, setNewAlias] = useState('')
  const [newAppearance, setNewAppearance] = useState('')
  const [savingPersona, setSavingPersona] = useState(false)

  useEffect(() => {
    let active = true
    setLoadingKnowledge(true)
    api
      .getCharacterKnowledge(character.id)
      .then((res) => {
        if (active) setKnowledge(res)
      })
      .catch(() => {
        if (active) setKnowledge(null)
      })
      .finally(() => {
        if (active) setLoadingKnowledge(false)
      })
    return () => {
      active = false
    }
  }, [character.id, character.acquaintances, facts])

  const personas: Persona[] = character.personas ?? []

  const addPersona = async () => {
    const displayName = newAlias.trim()
    if (!displayName) {
      toast.error('化名不能为空')
      return
    }
    setSavingPersona(true)
    try {
      const nextPersona: Persona = {
        id: `psn_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 6)}`,
        display_name: displayName,
        appearance: newAppearance.trim() || null,
        cover_story: null,
        is_true_identity: false,
      }
      const basePersonas =
        personas.length > 0
          ? personas
          : [
              {
                id: `psn_${character.id}_true`,
                display_name: character.immutable_core.name,
                is_true_identity: true,
              },
            ]
      const updated = await api.patchCharacter(character.id, {
        personas: [...basePersonas, nextPersona],
      })
      setCharacter(updated)
      setNewAlias('')
      setNewAppearance('')
      toast.success(`已添加化名面具「${displayName}」`)
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '保存面具失败')
    } finally {
      setSavingPersona(false)
    }
  }

  const removePersona = async (personaId: string) => {
    const next = personas.filter((p) => p.id !== personaId)
    setSavingPersona(true)
    try {
      const updated = await api.patchCharacter(character.id, {
        personas: next,
      })
      setCharacter(updated)
      toast.success('已移除化名面具')
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '移除面具失败')
    } finally {
      setSavingPersona(false)
    }
  }

  return (
    <section className="space-y-3">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-1.5 text-[10px] uppercase tracking-[0.22em] text-gold/70">
          <KeyRound className="size-3" />
          身份面具 & 他知道什么
        </div>
        {loadingKnowledge ? (
          <Loader2 className="size-3 animate-spin text-muted-foreground/60" />
        ) : null}
      </div>

      <div className="space-y-1.5 rounded-sm border border-border/60 bg-white/[0.015] p-2.5">
        <p className="text-[10px] font-medium text-muted-foreground/75">
          身份面具（Personas）
        </p>
        <div className="space-y-1">
          {personas.map((persona) => (
            <div
              key={persona.id}
              className="flex items-center justify-between gap-2 rounded-sm border border-border/50 px-2 py-1 text-[11px]"
            >
              <div className="min-w-0 flex-1 truncate">
                <span className="font-medium text-foreground/90">
                  {persona.display_name}
                </span>
                {persona.is_true_identity ? (
                  <Badge variant="default" className="ml-1.5 text-[9px]">
                    真身
                  </Badge>
                ) : (
                  <Badge variant="secondary" className="ml-1.5 text-[9px]">
                    化名
                  </Badge>
                )}
                {persona.appearance ? (
                  <span className="ml-1.5 text-[10px] text-muted-foreground/60">
                    {persona.appearance}
                  </span>
                ) : null}
              </div>
              {!persona.is_true_identity ? (
                <Button
                  variant="ghost"
                  size="icon-sm"
                  disabled={savingPersona || busy}
                  onClick={() => void removePersona(persona.id)}
                  title="移除此化名"
                >
                  <Trash2 className="size-3 text-muted-foreground/60 hover:text-cinnabar" />
                </Button>
              ) : null}
            </div>
          ))}
        </div>
        <div className="flex items-center gap-1.5 pt-1">
          <Input
            value={newAlias}
            onChange={(e) => setNewAlias(e.target.value)}
            placeholder="新增化名（如：岩枭）"
            className="h-7 flex-1 text-[11px]"
          />
          <Input
            value={newAppearance}
            onChange={(e) => setNewAppearance(e.target.value)}
            placeholder="外观特征（可选）"
            className="h-7 flex-1 text-[11px]"
          />
          <Button
            variant="outline"
            size="sm"
            disabled={savingPersona || busy}
            onClick={() => void addPersona()}
            className="h-7 px-2 text-[10.5px]"
          >
            <Plus className="size-3" />
            添加
          </Button>
        </div>
      </div>

      {knowledge ? (
        <div className="space-y-2 rounded-sm border border-border/60 bg-white/[0.015] p-2.5">
          <p className="text-[10px] font-medium text-muted-foreground/75">
            已知事实（{knowledge.known_facts.length}）
          </p>
          {knowledge.known_facts.length === 0 ? (
            <p className="text-[10.5px] text-muted-foreground/50">
              尚未获知任何已登记事实。
            </p>
          ) : (
            <div className="space-y-1">
              {knowledge.known_facts.map((item) => {
                const badge = SOURCE_BADGE[item.source]
                return (
                  <div
                    key={item.fact.id}
                    className="flex items-start gap-1.5 text-[10.5px]"
                  >
                    <Badge variant={badge.variant} className="shrink-0 text-[9px]">
                      {badge.label}
                    </Badge>
                    <span className="text-foreground/85">{item.fact.content}</span>
                  </div>
                )
              })}
            </div>
          )}

          <p className="pt-1 text-[10px] font-medium text-muted-foreground/75">
            相识面具（{knowledge.acquaintances.length}）
          </p>
          {knowledge.acquaintances.length === 0 ? (
            <p className="text-[10.5px] text-muted-foreground/50">
              暂无相识记录。
            </p>
          ) : (
            <div className="flex flex-wrap gap-1.5">
              {knowledge.acquaintances.map((acq) => (
                <Badge
                  key={acq.character_id}
                  variant={acq.knows_true_identity ? 'jade' : 'secondary'}
                  className="text-[10px]"
                >
                  <Eye className="mr-1 size-2.5" />
                  {acq.perceived_name}
                  {acq.knows_true_identity ? '（知真身）' : '（未知真身）'}
                </Badge>
              ))}
            </div>
          )}
        </div>
      ) : null}
    </section>
  )
}

function CharacterMemoriesSection({
  character,
  busy,
}: {
  character: Character
  busy: boolean
}) {
  const setCharacter = useSandboxStore((state) => state.setCharacter)
  const [data, setData] = useState<CharacterMemoriesResponse | null>(null)
  const [loading, setLoading] = useState(false)
  const [togglingId, setTogglingId] = useState<string | null>(null)
  const [summarizing, setSummarizing] = useState(false)

  const refresh = () => {
    setLoading(true)
    api
      .getCharacterMemories(character.id)
      .then((res) => setData(res))
      .catch(() => setData(null))
      .finally(() => setLoading(false))
  }

  useEffect(() => {
    refresh()
  }, [character.id, character.memories])

  const togglePin = async (eventId: string, currentPinned: boolean) => {
    setTogglingId(eventId)
    try {
      const updated = await api.patchCharacterMemory(character.id, eventId, {
        pinned: !currentPinned,
      })
      setData(updated)
      const nextRefs = updated.memories
        .slice()
        .reverse()
        .map((m) => ({
          event_id: m.event_id,
          note: m.note,
          importance: m.importance,
          pinned: m.pinned,
        }))
      setCharacter({ ...character, memories: nextRefs })
      toast.success(!currentPinned ? '已钉住该记忆' : '已取消钉住')
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '更新记忆状态失败')
    } finally {
      setTogglingId(null)
    }
  }

  const triggerSummarize = async () => {
    setSummarizing(true)
    try {
      const updated = await api.summarizeCharacterMemories(character.id)
      setData(updated)
      toast.success('已完成阶段记忆摘要压缩')
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '阶段摘要生成失败')
    } finally {
      setSummarizing(false)
    }
  }

  return (
    <section className="space-y-3">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-1.5 text-[10px] uppercase tracking-[0.22em] text-gold/70">
          <Brain className="size-3" />
          事件记忆指针 & 阶段摘要
        </div>
        <div className="flex items-center gap-1.5">
          {data ? (
            <Badge variant="outline" className="text-[9px]">
              钉住 {data.pinned_count}/{data.max_pinned}
            </Badge>
          ) : null}
          {loading ? (
            <Loader2 className="size-3 animate-spin text-muted-foreground/60" />
          ) : null}
        </div>
      </div>

      <div className="space-y-2 rounded-sm border border-border/60 bg-white/[0.015] p-2.5">
        <div className="flex items-center justify-between gap-2">
          <p className="text-[10px] font-medium text-muted-foreground/75">
            主观记忆指针（{data?.memories.length ?? 0}）
          </p>
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={busy || summarizing || !data || data.memories.length === 0}
            onClick={() => void triggerSummarize()}
            className="h-6 px-2 text-[10px]"
          >
            {summarizing ? (
              <Loader2 className="mr-1 size-2.5 animate-spin" />
            ) : (
              <Sparkles className="mr-1 size-2.5" />
            )}
            压缩阶段摘要
          </Button>
        </div>

        {!data || data.memories.length === 0 ? (
          <p className="text-[10.5px] text-muted-foreground/50">
            尚无事件库记忆指针（结算、快进或易主/破境后自动生成）。
          </p>
        ) : (
          <div className="max-h-56 space-y-1.5 overflow-y-auto pr-1">
            {data.memories.slice(0, 30).map((mem) => (
              <div
                key={mem.event_id}
                className="flex items-start justify-between gap-2 rounded-sm border border-border/50 px-2 py-1.5 text-[10.5px]"
              >
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="flex flex-wrap items-center gap-1">
                    {mem.day ? (
                      <Badge variant="outline" className="text-[9px]">
                        第{mem.day}天
                      </Badge>
                    ) : null}
                    <Badge
                      variant={mem.importance >= 5 ? 'default' : 'secondary'}
                      className="text-[9px]"
                    >
                      重要度 {mem.importance}
                    </Badge>
                    {mem.covered_by_summary_id ? (
                      <Badge variant="ghost" className="text-[9px]">
                        已压缩
                      </Badge>
                    ) : null}
                  </div>
                  <p className="leading-relaxed text-foreground/85">
                    {mem.note}
                  </p>
                </div>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon-sm"
                  disabled={busy || togglingId === mem.event_id}
                  onClick={() => void togglePin(mem.event_id, mem.pinned)}
                  title={mem.pinned ? '取消钉住' : '钉住进上下文'}
                >
                  {mem.pinned ? (
                    <Pin className="size-3 text-gold" />
                  ) : (
                    <PinOff className="size-3 text-muted-foreground/50" />
                  )}
                </Button>
              </div>
            ))}
          </div>
        )}

        {data && data.summaries.length > 0 ? (
          <div className="space-y-1 border-t border-border/50 pt-2">
            <p className="text-[10px] font-medium text-muted-foreground/75">
              阶段脉络摘要（{data.summaries.length}）
            </p>
            {data.summaries.map((node) => (
              <div
                key={node.id}
                className="rounded-sm border border-border/40 bg-ink-900/40 px-2 py-1 text-[10.5px]"
              >
                <div className="mb-0.5 flex items-center gap-1.5">
                  <Badge variant="jade" className="text-[9px]">
                    第{node.day_start}~{node.day_end}天
                  </Badge>
                  <span className="text-[9.5px] text-muted-foreground/60">
                    覆盖 {node.covered_event_ids.length} 条记忆
                  </span>
                </div>
                <p className="text-foreground/80">{node.content}</p>
              </div>
            ))}
          </div>
        ) : null}
      </div>
    </section>
  )
}
