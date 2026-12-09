import {
  Brain,
  Link2,
  Loader2,
  Sparkles,
  UserPlus,
  UserRound,
} from 'lucide-react'
import { useEffect, useState } from 'react'
import { toast } from 'sonner'
import { ACCENT_COLOR_OPTIONS } from '@/components/character-avatar'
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
import { Slider } from '@/components/ui/slider'
import { Switch } from '@/components/ui/switch'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Textarea } from '@/components/ui/textarea'
import { api } from '@/lib/api'
import { formatUsageBrief } from '@/lib/format'
import { cn, splitPhrases } from '@/lib/utils'
import { useSandboxStore } from '@/store/sandbox-store'
import type {
  AccentColor,
  CreateCharacterRequest,
  Relationship,
  UsageSummary,
} from '@/types/api'

interface CharacterFormState {
  customId: string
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
  privateMemory: string
  relationships: Record<string, Relationship>
  accentColor: AccentColor | null
  sealText: string
}

function emptyForm(): CharacterFormState {
  return {
    customId: '',
    name: '',
    origin: '',
    coreObsession: '',
    location: '',
    hp: '健康',
    debuffs: '',
    inventory: '',
    identity: '',
    temperament: '',
    abilities: '',
    traits: '',
    tier: '初入局',
    expProgress: 0,
    bottleneckLocked: false,
    bottleneckRequirement: '经历一次关键抉择或重大突破',
    worldview: '',
    goal: '',
    privateMemory: '',
    relationships: {},
    accentColor: null,
    sealText: '',
  }
}

function fromDraft(draft: CreateCharacterRequest): CharacterFormState {
  return {
    customId: draft.id ?? '',
    name: draft.immutable_core.name,
    origin: draft.immutable_core.origin,
    coreObsession: draft.immutable_core.core_obsession,
    location: draft.location,
    hp: draft.status?.hp ?? '健康',
    debuffs: (draft.status?.debuffs ?? []).join('、'),
    inventory: (draft.inventory ?? []).join('\n'),
    identity: draft.evolving_profile.identity,
    temperament: draft.evolving_profile.temperament,
    abilities: (draft.evolving_profile.abilities ?? []).join('、'),
    traits: (draft.evolving_profile.traits ?? []).join('、'),
    tier: draft.progression?.tier ?? '初入局',
    expProgress: draft.progression?.exp_progress ?? 0,
    bottleneckLocked: draft.progression?.bottleneck.locked ?? false,
    bottleneckRequirement:
      draft.progression?.bottleneck.requirement ?? '经历一次关键抉择或重大突破',
    worldview: draft.cognitive_card.subjective_worldview,
    goal: draft.cognitive_card.current_goal,
    privateMemory: (draft.private_memory ?? []).join('\n'),
    relationships: structuredClone(draft.relationships ?? {}),
    accentColor: draft.visual?.accent_color ?? null,
    sealText: draft.visual?.seal_text ?? '',
  }
}

export function CreateCharacterDialog() {
  const open = useSandboxStore((state) => state.createCharOpen)
  const setOpen = useSandboxStore((state) => state.setCreateCharOpen)
  const characters = useSandboxStore((state) => state.characters)
  const addCharacter = useSandboxStore((state) => state.addCharacter)
  const selectCharacter = useSandboxStore((state) => state.selectCharacter)

  const [form, setForm] = useState<CharacterFormState>(emptyForm)
  const [concept, setConcept] = useState('')
  const [roleHint, setRoleHint] = useState('')
  const [includeRels, setIncludeRels] = useState(true)
  const [assisting, setAssisting] = useState(false)
  const [assistUsage, setAssistUsage] = useState<UsageSummary | null>(null)
  const [submitting, setSubmitting] = useState(false)

  useEffect(() => {
    if (!open) return
    setForm(emptyForm())
    setConcept('')
    setRoleHint('')
    setIncludeRels(true)
    setAssisting(false)
    setAssistUsage(null)
    setSubmitting(false)
  }, [open])

  const update = <K extends keyof CharacterFormState>(
    key: K,
    value: CharacterFormState[K],
  ) => {
    setForm((current) => ({ ...current, [key]: value }))
  }

  const updateRelationship = (
    otherId: string,
    patch: Partial<Relationship>,
  ) => {
    setForm((current) => {
      const existing = current.relationships[otherId] ?? {
        trust: 0,
        impression: '',
      }
      return {
        ...current,
        relationships: {
          ...current.relationships,
          [otherId]: { ...existing, ...patch },
        },
      }
    })
  }

  const generateDraft = async () => {
    const trimmed = concept.trim()
    if (!trimmed) {
      toast.error('请先输入一句话角色灵感')
      return
    }
    setAssisting(true)
    try {
      const response = await api.assistCharacter({
        concept: trimmed,
        role_hint: roleHint.trim() || null,
        include_relationships: includeRels && characters.length > 0,
      })
      setForm(fromDraft(response.character))
      setAssistUsage(response.usage ?? null)
      toast.success('AI 已生成角色草稿，审阅微调后点击创建即可落盘')
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'AI 起草角色失败')
    } finally {
      setAssisting(false)
    }
  }

  const submit = async () => {
    if (
      !form.name.trim() ||
      !form.origin.trim() ||
      !form.coreObsession.trim() ||
      !form.identity.trim() ||
      !form.temperament.trim() ||
      !form.location.trim() ||
      !form.worldview.trim() ||
      !form.goal.trim()
    ) {
      toast.error(
        '姓名、出身、执念、身份、性格、所在地点、主观世界观与当前目标均不能为空',
      )
      return
    }

    const customId = form.customId.trim()
    if (customId && !/^char_[A-Za-z0-9_]+$/.test(customId)) {
      toast.error('自定义 ID 必须以 char_ 开头，且只含英文、数字或下划线')
      return
    }

    const relationships: Record<string, Relationship> = {}
    for (const [id, rel] of Object.entries(form.relationships)) {
      const impression = rel.impression.trim()
      if (!impression && rel.trust === 0) continue
      relationships[id] = {
        trust: rel.trust,
        impression: impression || '（初识，尚未深交）',
      }
    }

    const payload: CreateCharacterRequest = {
      id: customId || null,
      location: form.location.trim(),
      status: {
        hp: form.hp.trim() || '健康',
        alive: true,
        debuffs: splitPhrases(form.debuffs),
      },
      inventory: form.inventory
        .split(/\r?\n/)
        .map((item) => item.trim())
        .filter(Boolean),
      immutable_core: {
        name: form.name.trim(),
        origin: form.origin.trim(),
        core_obsession: form.coreObsession.trim(),
      },
      evolving_profile: {
        identity: form.identity.trim(),
        temperament: form.temperament.trim(),
        abilities: splitPhrases(form.abilities),
        traits: splitPhrases(form.traits),
      },
      progression: {
        tier: form.tier.trim() || '初入局',
        exp_progress: form.expProgress,
        bottleneck: {
          locked: form.bottleneckLocked,
          requirement:
            form.bottleneckRequirement.trim() || '经历一次关键抉择或重大突破',
        },
      },
      cognitive_card: {
        subjective_worldview: form.worldview.trim(),
        current_goal: form.goal.trim(),
      },
      relationships,
      private_memory: form.privateMemory
        .split(/\r?\n/)
        .map((line) => line.trim())
        .filter(Boolean),
      visual:
        form.accentColor !== null || form.sealText.trim().length > 0
          ? {
              accent_color: form.accentColor,
              seal_text: form.sealText.trim() || null,
            }
          : null,
    }

    setSubmitting(true)
    try {
      const created = await api.createCharacter(payload)
      addCharacter(created)
      selectCharacter(created.id)
      setOpen(false)
      toast.success(`角色「${created.immutable_core.name}」已入局`)
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '创建角色失败')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next && !submitting && !assisting) setOpen(false)
      }}
    >
      <DialogContent className="flex max-h-[90vh] max-w-3xl flex-col gap-3 overflow-hidden">
        <DialogHeader className="shrink-0">
          <DialogTitle className="flex items-center gap-2">
            <span className="seal size-7 text-[10px] leading-none">角</span>
            新建原创角色
          </DialogTitle>
          <DialogDescription>
            支持手动填写或用 AI 灵感起草；落盘前将自动执行信息隔离安检，确保不包含任何未公开秘密。
          </DialogDescription>
        </DialogHeader>

        <div className="shrink-0 space-y-2 rounded-sm border border-gold/30 bg-gold/[0.04] p-3">
          <div className="flex items-center justify-between gap-2">
            <span className="flex items-center gap-1.5 text-[10.5px] uppercase tracking-[0.18em] text-gold/85">
              <Sparkles className="size-3.5" />
              AI 灵感起草（不直接落盘）
            </span>
            {assistUsage ? (
              <Badge variant="secondary" className="font-mono text-[9px]">
                {formatUsageBrief(assistUsage)}
              </Badge>
            ) : null}
          </div>
          <div className="grid gap-2 md:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
            <Input
              value={concept}
              onChange={(event) => setConcept(event.target.value)}
              disabled={assisting || submitting}
              placeholder="一句话角色灵感，例：被宗门逐出的冷面炼丹师，手握一张残缺古方……"
              className="h-8 text-[11.5px]"
            />
            <Input
              value={roleHint}
              onChange={(event) => setRoleHint(event.target.value)}
              disabled={assisting || submitting}
              placeholder="戏剧定位（可选，如：搅局者 / 伪君子）"
              className="h-8 text-[11.5px]"
            />
          </div>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <label className="flex items-center gap-2 text-[10.5px] text-muted-foreground/70">
              <Switch
                checked={includeRels}
                onCheckedChange={setIncludeRels}
                disabled={characters.length === 0 || assisting || submitting}
              />
              同时起草与现有 {characters.length} 名角色的初始关系
            </label>
            <Button
              variant="outline"
              size="sm"
              onClick={() => void generateDraft()}
              disabled={assisting || submitting || !concept.trim()}
              className="gap-1.5"
            >
              {assisting ? (
                <Loader2 className="size-3 animate-spin" />
              ) : (
                <Sparkles className="size-3" />
              )}
              {assisting ? '正在起草……' : 'AI 起草档案'}
            </Button>
          </div>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto pr-1">
          <Tabs defaultValue="core">
            <TabsList className="flex-wrap">
              <TabsTrigger value="core">
                <UserRound className="mr-1 size-3" />
                内核与表层
              </TabsTrigger>
              <TabsTrigger value="status">境界与状态</TabsTrigger>
              <TabsTrigger value="mind">
                <Brain className="mr-1 size-3" />
                认知与记忆
              </TabsTrigger>
              <TabsTrigger value="rels">
                <Link2 className="mr-1 size-3" />
                初始关系 ({characters.length})
              </TabsTrigger>
            </TabsList>

            <TabsContent value="core" className="space-y-3">
              <div className="grid gap-3 md:grid-cols-2">
                <div className="space-y-1">
                  <Label htmlFor="new-char-name">姓名 *</Label>
                  <Input
                    id="new-char-name"
                    value={form.name}
                    onChange={(event) => update('name', event.target.value)}
                    placeholder="例：谢无妄"
                  />
                </div>
                <div className="space-y-1">
                  <Label htmlFor="new-char-id">角色 ID（可选，留空自动生成）</Label>
                  <Input
                    id="new-char-id"
                    value={form.customId}
                    onChange={(event) => update('customId', event.target.value)}
                    placeholder="char_xie"
                    className="font-mono text-[11.5px]"
                  />
                </div>
              </div>
              <div className="grid gap-3 rounded-sm border border-border/60 bg-white/[0.015] p-2.5 md:grid-cols-[1fr_140px]">
                <div>
                  <div className="mb-1.5 flex items-center justify-between text-[10px] text-muted-foreground/75">
                    <span>主题色标（可选）</span>
                    <button
                      type="button"
                      onClick={() => update('accentColor', null)}
                      className={cn(
                        'rounded-[2px] px-1.5 py-0.5 text-[9.5px]',
                        form.accentColor === null
                          ? 'bg-gold/15 text-gold'
                          : 'text-muted-foreground/60 hover:text-foreground',
                      )}
                    >
                      自动分配
                    </button>
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {ACCENT_COLOR_OPTIONS.map((option) => {
                      const active = form.accentColor === option.id
                      return (
                        <button
                          key={option.id}
                          type="button"
                          onClick={() => update('accentColor', option.id)}
                          className={cn(
                            'flex items-center gap-1 rounded-sm border px-2 py-0.5 text-[10px] transition-colors',
                            active
                              ? cn(option.border, option.bg, option.text)
                              : 'border-border/60 text-muted-foreground/70 hover:border-border',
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
                <div className="space-y-1">
                  <Label htmlFor="new-char-seal">印章文字（1~2 字）</Label>
                  <Input
                    id="new-char-seal"
                    value={form.sealText}
                    maxLength={2}
                    onChange={(event) => update('sealText', event.target.value)}
                    placeholder={form.name.trim().slice(0, 1) || '取姓'}
                    className="h-8 text-[11.5px]"
                  />
                </div>
              </div>
              <div className="space-y-1">
                <Label htmlFor="new-char-origin">出身背景（不可变内核）*</Label>
                <Textarea
                  id="new-char-origin"
                  value={form.origin}
                  onChange={(event) => update('origin', event.target.value)}
                  placeholder="出生、师承或塑造其命运的关键过往"
                  className="min-h-[60px] text-[11.5px]"
                />
              </div>
              <div className="space-y-1">
                <Label htmlFor="new-char-obsession">核心执念（不可变内核）*</Label>
                <Textarea
                  id="new-char-obsession"
                  value={form.coreObsession}
                  onChange={(event) =>
                    update('coreObsession', event.target.value)
                  }
                  placeholder="驱动角色在绝境中做出一切抉择的底层执念"
                  className="min-h-[56px] text-[11.5px]"
                />
              </div>
              <div className="grid gap-3 md:grid-cols-2">
                <div className="space-y-1">
                  <Label htmlFor="new-char-identity">当前身份（可演化）*</Label>
                  <Input
                    id="new-char-identity"
                    value={form.identity}
                    onChange={(event) => update('identity', event.target.value)}
                    placeholder="例：落魄御史 / 散修药师"
                  />
                </div>
                <div className="space-y-1">
                  <Label htmlFor="new-char-location">所在地点 *</Label>
                  <Input
                    id="new-char-location"
                    value={form.location}
                    onChange={(event) => update('location', event.target.value)}
                    placeholder="例：客栈二楼 / 文华殿偏阁"
                  />
                </div>
              </div>
              <div className="space-y-1">
                <Label htmlFor="new-char-temperament">性格与行事风格 *</Label>
                <Textarea
                  id="new-char-temperament"
                  value={form.temperament}
                  onChange={(event) => update('temperament', event.target.value)}
                  placeholder="例：冷峻寡言、睚眦必报、擅长借力打力"
                  className="min-h-[52px] text-[11.5px]"
                />
              </div>
              <div className="grid gap-3 md:grid-cols-2">
                <div className="space-y-1">
                  <Label htmlFor="new-char-abilities">
                    核心能力（顿号或换行分隔）
                  </Label>
                  <Textarea
                    id="new-char-abilities"
                    value={form.abilities}
                    onChange={(event) => update('abilities', event.target.value)}
                    placeholder="公文核账、廷辩诘问"
                    className="min-h-[60px] text-[11.5px]"
                  />
                </div>
                <div className="space-y-1">
                  <Label htmlFor="new-char-traits">
                    特殊特质（可选，顿号或换行分隔）
                  </Label>
                  <Textarea
                    id="new-char-traits"
                    value={form.traits}
                    onChange={(event) => update('traits', event.target.value)}
                    placeholder="旧疾未愈、谨小慎微"
                    className="min-h-[60px] text-[11.5px]"
                  />
                </div>
              </div>
            </TabsContent>

            <TabsContent value="status" className="space-y-3">
              <div className="grid gap-3 md:grid-cols-2">
                <div className="space-y-1">
                  <Label htmlFor="new-char-tier">当前境界 / 职阶</Label>
                  <Input
                    id="new-char-tier"
                    value={form.tier}
                    onChange={(event) => update('tier', event.target.value)}
                    placeholder="例：炼气后期 / 正四品御史"
                  />
                </div>
                <div className="space-y-1">
                  <Label htmlFor="new-char-hp">健康状态</Label>
                  <Input
                    id="new-char-hp"
                    value={form.hp}
                    onChange={(event) => update('hp', event.target.value)}
                    placeholder="健康"
                  />
                </div>
              </div>
              <div className="space-y-2 rounded-sm border border-border/60 p-3">
                <div className="flex items-center justify-between text-[11px]">
                  <span>当前积累进度</span>
                  <span className="font-mono text-gold">
                    {form.expProgress}%
                  </span>
                </div>
                <Slider
                  value={[form.expProgress]}
                  min={0}
                  max={100}
                  step={5}
                  onValueChange={([value]) => update('expProgress', value ?? 0)}
                />
                <label className="flex items-center gap-2 pt-1 text-[11px] text-muted-foreground/75">
                  <Switch
                    checked={form.bottleneckLocked}
                    onCheckedChange={(checked) =>
                      update('bottleneckLocked', checked)
                    }
                  />
                  已触及硬瓶颈（需重大机缘/破境解锁）
                </label>
                <div className="space-y-1 pt-1">
                  <Label htmlFor="new-char-bottleneck">破境 / 蜕变条件</Label>
                  <Input
                    id="new-char-bottleneck"
                    value={form.bottleneckRequirement}
                    onChange={(event) =>
                      update('bottleneckRequirement', event.target.value)
                    }
                    className="text-[11.5px]"
                  />
                </div>
              </div>
              <div className="grid gap-3 md:grid-cols-2">
                <div className="space-y-1">
                  <Label htmlFor="new-char-debuffs">
                    负面状态（可选，顿号分隔）
                  </Label>
                  <Input
                    id="new-char-debuffs"
                    value={form.debuffs}
                    onChange={(event) => update('debuffs', event.target.value)}
                    placeholder="例：旧伤、资金拮据"
                  />
                </div>
                <div className="space-y-1">
                  <Label htmlFor="new-char-inventory">
                    随身物品 / 底牌（每行一件）
                  </Label>
                  <Textarea
                    id="new-char-inventory"
                    value={form.inventory}
                    onChange={(event) => update('inventory', event.target.value)}
                    placeholder={'黄铜手电筒\n袖中旧账抄本'}
                    className="min-h-[70px] text-[11.5px]"
                  />
                </div>
              </div>
            </TabsContent>

            <TabsContent value="mind" className="space-y-3">
              <div className="space-y-1">
                <Label htmlFor="new-char-worldview">主观世界观 *</Label>
                <Textarea
                  id="new-char-worldview"
                  value={form.worldview}
                  onChange={(event) => update('worldview', event.target.value)}
                  placeholder="角色看待世界的有色眼镜与偏见（允许不客观）"
                  className="min-h-[72px] text-[11.5px]"
                />
              </div>
              <div className="space-y-1">
                <Label htmlFor="new-char-goal">当前具体目标 *</Label>
                <Textarea
                  id="new-char-goal"
                  value={form.goal}
                  onChange={(event) => update('goal', event.target.value)}
                  placeholder="眼下最迫切想达成的事情"
                  className="min-h-[60px] text-[11.5px]"
                />
              </div>
              <div className="space-y-1">
                <Label htmlFor="new-char-memory">初始私有记忆（每行一条）</Label>
                <Textarea
                  id="new-char-memory"
                  value={form.privateMemory}
                  onChange={(event) =>
                    update('privateMemory', event.target.value)
                  }
                  placeholder="【第1天】我孤身抵达此地，只为查清三年前那桩旧案……"
                  className="min-h-[84px] text-[11.5px]"
                />
              </div>
            </TabsContent>

            <TabsContent value="rels" className="space-y-2.5">
              {characters.length === 0 ? (
                <p className="rounded-sm border border-dashed border-border/60 px-3 py-4 text-[11px] text-muted-foreground/50">
                  当前世界尚无其他角色，创建更多角色后可在 X 光面板中建立关系网。
                </p>
              ) : (
                characters.map((other) => {
                  const rel = form.relationships[other.id] ?? {
                    trust: 0,
                    impression: '',
                  }
                  return (
                    <div
                      key={other.id}
                      className="rounded-sm border border-border/60 p-2.5"
                    >
                      <div className="flex items-center justify-between text-[12px]">
                        <span>
                          {other.immutable_core.name}{' '}
                          <span className="text-[10px] text-muted-foreground/50">
                            · {other.evolving_profile.identity}
                          </span>
                        </span>
                        <span
                          className={
                            rel.trust >= 0
                              ? 'font-mono text-[11px] text-jade'
                              : 'font-mono text-[11px] text-cinnabar'
                          }
                        >
                          {rel.trust > 0 ? '+' : ''}
                          {rel.trust}
                        </span>
                      </div>
                      <Slider
                        className="mt-2"
                        value={[rel.trust]}
                        min={-100}
                        max={100}
                        step={5}
                        onValueChange={([value]) =>
                          updateRelationship(other.id, { trust: value ?? 0 })
                        }
                      />
                      <Input
                        className="mt-2 h-7 text-[11px]"
                        value={rel.impression}
                        placeholder="对该角色的初始印象（留空且信任为 0 则不建立关系）"
                        onChange={(event) =>
                          updateRelationship(other.id, {
                            impression: event.target.value,
                          })
                        }
                      />
                    </div>
                  )
                })
              )}
            </TabsContent>
          </Tabs>
        </div>

        <DialogFooter className="shrink-0 border-t border-border/60 pt-3">
          <Button
            variant="ghost"
            onClick={() => setOpen(false)}
            disabled={submitting || assisting}
          >
            取消
          </Button>
          <Button
            variant="gold"
            onClick={() => void submit()}
            disabled={submitting || assisting}
          >
            {submitting ? (
              <Loader2 className="size-3.5 animate-spin" />
            ) : (
              <UserPlus className="size-3.5" />
            )}
            创建角色
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
