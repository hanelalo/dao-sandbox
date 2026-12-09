import {
  AlertTriangle,
  Clock3,
  Gem,
  Landmark,
  Loader2,
  MapPin,
  Plus,
  RotateCcw,
  Save,
  ScrollText,
  Sparkles,
  Swords,
  Trash2,
} from 'lucide-react'
import { useEffect, useState } from 'react'
import { toast } from 'sonner'
import {
  FactionsEntityTab,
  FactsTab,
  ItemsTab,
  LocationsTab,
  PowerSystemTab,
} from '@/components/modals/world-entities-tabs'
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
import { Separator } from '@/components/ui/separator'
import { Switch } from '@/components/ui/switch'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Textarea } from '@/components/ui/textarea'
import { api } from '@/lib/api'
import { formatUsageBrief } from '@/lib/format'
import { useSandboxStore } from '@/store/sandbox-store'
import type { RumorItem, UsageSummary, World } from '@/types/api'

interface PairDraft {
  key: string
  name: string
  value: string
}

function newRowKey(prefix: string): string {
  return `${prefix}_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`
}

function splitLines(value: string): string[] {
  return Array.from(
    new Set(
      value
        .split(/\r?\n/)
        .map((item) => item.trim())
        .filter(Boolean),
    ),
  )
}

/**
 * 把「名称 → 内容」行转换成后端需要的字典。
 * 空行忽略；只填一半、或名称重复时返回 null 并提示。
 */
function rowsToRecord(
  rows: PairDraft[],
  label: string,
): Record<string, string> | null {
  const result: Record<string, string> = {}
  for (const row of rows) {
    const name = row.name.trim()
    const value = row.value.trim()
    if (!name && !value) continue
    if (!name || !value) {
      toast.error(`${label}的名称与内容都不能为空`)
      return null
    }
    if (name in result) {
      toast.error(`${label}存在重复名称：${name}`)
      return null
    }
    result[name] = value
  }
  return result
}

export function WorldConfigDialog() {
  const open = useSandboxStore((state) => state.worldConfigOpen)
  const setOpen = useSandboxStore((state) => state.setWorldConfigOpen)
  const setWorld = useSandboxStore((state) => state.setWorld)
  const hydrate = useSandboxStore((state) => state.hydrate)
  const scenes = useSandboxStore((state) => state.scenes)
  const migrationNotes = useSandboxStore((state) => state.migrationNotes)
  const dismissMigrationNotes = useSandboxStore(
    (state) => state.dismissMigrationNotes,
  )

  const [title, setTitle] = useState('')
  const [tone, setTone] = useState('')
  const [theme, setTheme] = useState('')
  const [worldRules, setWorldRules] = useState('')
  const [characterRulesSummary, setCharacterRulesSummary] = useState('')
  const [draftingRulesSummary, setDraftingRulesSummary] = useState(false)
  const [currentDay, setCurrentDay] = useState('1')
  const [timeDesc, setTimeDesc] = useState('')
  const [factions, setFactions] = useState<PairDraft[]>([])
  const [rumors, setRumors] = useState('')
  const [saving, setSaving] = useState(false)

  const [premise, setPremise] = useState('')
  const [genre, setGenre] = useState('')
  const [assisting, setAssisting] = useState(false)
  const [assistUsage, setAssistUsage] = useState<UsageSummary | null>(null)

  const [confirmReset, setConfirmReset] = useState(false)
  const [clearCharacters, setClearCharacters] = useState(true)
  const [clearLorebook, setClearLorebook] = useState(true)
  const [clearPresets, setClearPresets] = useState(true)
  const [resetting, setResetting] = useState(false)

  const hasActiveScene = scenes.some(
    (scene) => scene.status === 'ACTIVE' || scene.status === 'SUSPENDED',
  )

  const fillFromWorld = (world: World) => {
    setTitle(world.meta.title)
    setTone(world.meta.tone)
    setTheme(world.meta.theme)
    setWorldRules(world.world_rules)
    setCharacterRulesSummary(world.character_rules_summary ?? '')
    setCurrentDay(String(world.clock.current_day))
    setTimeDesc(world.clock.time_desc)
    setFactions(
      Object.entries(world.macro_state.factions).map(([name, value]) => ({
        key: newRowKey('faction'),
        name,
        value,
      })),
    )
    setRumors(
      world.macro_state.public_rumors
        .map((rumor) => rumor.content)
        .join('\n'),
    )
  }

  useEffect(() => {
    if (!open) return
    const world = useSandboxStore.getState().world
    if (world) fillFromWorld(world)
    setPremise('')
    setGenre('')
    setAssistUsage(null)
    setConfirmReset(false)
    setClearCharacters(true)
    setClearLorebook(true)
    setClearPresets(true)
    setSaving(false)
    setAssisting(false)
    setDraftingRulesSummary(false)
    setResetting(false)
  }, [open])

  const generateRulesSummaryDraft = async () => {
    setDraftingRulesSummary(true)
    try {
      const result = await api.draftWorldRulesSummary()
      setCharacterRulesSummary(result.character_rules_summary)
      toast.success('已提炼角色可知世界常识摘要草案，审阅后点击保存即可生效')
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '提炼常识摘要失败')
    } finally {
      setDraftingRulesSummary(false)
    }
  }

  const generateWorldDraft = async () => {
    const trimmed = premise.trim()
    if (!trimmed) {
      toast.error('请先输入一句话世界灵感')
      return
    }
    setAssisting(true)
    try {
      const result = await api.assistWorld({
        premise: trimmed,
        genre: genre.trim() || null,
        faction_count: 3,
      })
      fillFromWorld(result.world)
      setAssistUsage(result.usage ?? null)
      toast.success('AI 已起草世界设定，审阅修改后可覆写当前或创建全新世界')
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'AI 创世起草失败')
    } finally {
      setAssisting(false)
    }
  }

  const buildWorldPayload = (): World | null => {
    if (
      !title.trim() ||
      !tone.trim() ||
      !theme.trim() ||
      !worldRules.trim() ||
      !timeDesc.trim()
    ) {
      toast.error('标题、基调、主题、世界规则与时间描述不能为空')
      return null
    }
    const day = Number.parseInt(currentDay, 10)
    if (!Number.isFinite(day) || day < 1) {
      toast.error('当前天数必须是大于等于 1 的整数')
      return null
    }
    const factionsPayload = rowsToRecord(factions, '势力')
    if (!factionsPayload) return null

    const currentWorld = useSandboxStore.getState().world
    const existingByContent = new Map(
      (currentWorld?.macro_state.public_rumors ?? []).map((rumor) => [
        rumor.content,
        rumor,
      ]),
    )
    // 世界编辑器按正文维护传闻：已有条目保留原 id 与生命周期，
    // 新条目以当前天数为起点给 14 天默认保质期。
    const publicRumors: RumorItem[] = splitLines(rumors).map(
      (content, index) =>
        existingByContent.get(content) ?? {
          id: `rumor_${Date.now().toString(36)}_${index}_${Math.random()
            .toString(36)
            .slice(2, 6)}`,
          content,
          created_day: day,
          expires_day: day + 14,
        },
    )

    return {
      meta: {
        title: title.trim(),
        tone: tone.trim(),
        theme: theme.trim(),
      },
      world_rules: worldRules.trim(),
      character_rules_summary: characterRulesSummary.trim() || null,
      clock: {
        current_day: day,
        time_desc: timeDesc.trim(),
      },
      macro_state: {
        factions: factionsPayload,
        public_rumors: publicRumors,
      },
    }
  }

  const save = async () => {
    const payload = buildWorldPayload()
    if (!payload) return
    setSaving(true)
    try {
      const updated = await api.replaceWorld(payload)
      setWorld(updated)
      setOpen(false)
      toast.success('世界设定已整体覆写')
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '世界设定保存失败')
    } finally {
      setSaving(false)
    }
  }

  const resetToNewWorld = async () => {
    const payload = buildWorldPayload()
    if (!payload) return
    setResetting(true)
    try {
      const overview = await api.resetWorld({
        world: payload,
        confirm: true,
        clear_characters: clearCharacters,
        clear_lorebook: clearLorebook,
        clear_presets: clearPresets,
      })
      hydrate(overview)
      setOpen(false)
      toast.success(
        `新世界《${overview.world.meta.title}》已创立（旧存档已自动备份并提交时光机）`,
      )
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '重置新世界失败')
    } finally {
      setResetting(false)
      setConfirmReset(false)
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next && !saving && !assisting && !resetting) setOpen(false)
      }}
    >
      <DialogContent className="flex max-h-[90vh] max-w-4xl flex-col gap-3 overflow-hidden">
        <DialogHeader className="shrink-0">
          <DialogTitle className="flex items-center gap-2">
            <span className="seal size-7 text-[10px] leading-none">世</span>
            世界设定 · 创世与天道面板
          </DialogTitle>
          <DialogDescription>
            可直接编辑覆写当前世界，或用 AI 一句话灵感起草后「创立全新世界」（系统将先自动备份并提交时光机）。
          </DialogDescription>
        </DialogHeader>

        <div className="shrink-0 space-y-2 rounded-sm border border-gold/30 bg-gold/[0.04] p-3">
          <div className="flex items-center justify-between gap-2">
            <span className="flex items-center gap-1.5 text-[10.5px] uppercase tracking-[0.18em] text-gold/85">
              <Sparkles className="size-3.5" />
              AI 创世起草（不直接落盘）
            </span>
            {assistUsage ? (
              <Badge variant="secondary" className="font-mono text-[9px]">
                {formatUsageBrief(assistUsage)}
              </Badge>
            ) : null}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Input
              value={premise}
              onChange={(event) => setPremise(event.target.value)}
              disabled={assisting || saving || resetting}
              placeholder="输入一句话世界观灵感，例：大雪封城的晚唐孤城，三方暗探争夺一份失踪的兵符……"
              className="h-8 min-w-[240px] flex-1 text-[11.5px]"
            />
            <Input
              value={genre}
              onChange={(event) => setGenre(event.target.value)}
              disabled={assisting || saving || resetting}
              placeholder="题材（可选，如：权谋 / 赛博悬疑）"
              className="h-8 w-44 text-[11.5px]"
            />
            <Button
              variant="outline"
              size="sm"
              onClick={() => void generateWorldDraft()}
              disabled={assisting || saving || resetting || !premise.trim()}
              className="gap-1.5"
            >
              {assisting ? (
                <Loader2 className="size-3 animate-spin" />
              ) : (
                <Sparkles className="size-3" />
              )}
              {assisting ? '正在起草……' : 'AI 起草世界'}
            </Button>
          </div>
        </div>

        {confirmReset ? (
          <div className="shrink-0 rounded-sm border border-cinnabar/40 bg-cinnabar/[0.07] p-3">
            <div className="flex items-center gap-1.5 text-[12px] text-[hsl(var(--cinnabar-bright))]">
              <RotateCcw className="size-3.5" />
              以当前表单设定创立全新世界《{title.trim() || '未命名'}》？
            </div>
            <p className="mt-1 text-[10.5px] leading-relaxed text-muted-foreground/70">
              会清空旧的场景、时间轴与章节，并按下方选项决定是否清空角色/词条/预设；系统将先自动备份到 backups 并提交时光机。
            </p>
            <div className="mt-2 flex flex-wrap items-center gap-4 text-[10.5px] text-muted-foreground/75">
              <label className="flex items-center gap-1.5">
                <Switch
                  checked={clearCharacters}
                  onCheckedChange={setClearCharacters}
                />
                清空旧角色池
              </label>
              <label className="flex items-center gap-1.5">
                <Switch
                  checked={clearLorebook}
                  onCheckedChange={setClearLorebook}
                />
                清空旧 Lorebook
              </label>
              <label className="flex items-center gap-1.5">
                <Switch
                  checked={clearPresets}
                  onCheckedChange={setClearPresets}
                />
                清空旧推荐预设
              </label>
            </div>
            <div className="mt-2.5 flex gap-2">
              <Button
                variant="destructive"
                size="sm"
                onClick={() => void resetToNewWorld()}
                disabled={resetting || hasActiveScene}
              >
                {resetting ? (
                  <Loader2 className="size-3 animate-spin" />
                ) : (
                  <RotateCcw className="size-3" />
                )}
                确认创立新世界
              </Button>
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setConfirmReset(false)}
                disabled={resetting}
              >
                取消
              </Button>
            </div>
          </div>
        ) : null}

        <div className="min-h-0 flex-1 overflow-y-auto pr-1">
          {migrationNotes.length > 0 ? (
            <div className="mb-3 flex items-start justify-between gap-2 rounded-sm border border-gold/40 bg-gold/[0.07] px-3 py-2 text-[11px] text-gold">
              <div className="flex items-start gap-2">
                <AlertTriangle className="mt-0.5 size-3.5 shrink-0" />
                <div>{migrationNotes.join('；')}</div>
              </div>
              <button
                type="button"
                onClick={dismissMigrationNotes}
                className="shrink-0 text-[10px] underline"
              >
                已知晓
              </button>
            </div>
          ) : null}
          <Tabs defaultValue="meta">
            <TabsList className="flex-wrap">
              <TabsTrigger value="meta">
                <ScrollText className="mr-1 size-3" />
                基调与规则
              </TabsTrigger>
              <TabsTrigger value="clock">
                <Clock3 className="mr-1 size-3" />
                宏观时钟
              </TabsTrigger>
              <TabsTrigger value="factions">
                <Landmark className="mr-1 size-3" />
                势力格局
              </TabsTrigger>
              <TabsTrigger value="rumors">公开传闻</TabsTrigger>
              <TabsTrigger value="power_system">
                <Swords className="mr-1 size-3" />
                境界体系
              </TabsTrigger>
              <TabsTrigger value="locations">
                <MapPin className="mr-1 size-3" />
                地点树
              </TabsTrigger>
              <TabsTrigger value="factions_entity">势力实体</TabsTrigger>
              <TabsTrigger value="items">
                <Gem className="mr-1 size-3" />
                关键物品
              </TabsTrigger>
              <TabsTrigger value="facts">事实账本</TabsTrigger>
            </TabsList>

            <TabsContent value="meta" className="space-y-4">
              <div className="grid gap-3 md:grid-cols-3">
                <div className="space-y-1.5">
                  <Label htmlFor="world-title">标题</Label>
                  <Input
                    id="world-title"
                    value={title}
                    onChange={(event) => setTitle(event.target.value)}
                    placeholder="落日残碑"
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="world-tone">基调</Label>
                  <Input
                    id="world-tone"
                    value={tone}
                    onChange={(event) => setTone(event.target.value)}
                    placeholder="冷峻写实、悬疑压抑"
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="world-theme">主题</Label>
                  <Input
                    id="world-theme"
                    value={theme}
                    onChange={(event) => setTheme(event.target.value)}
                    placeholder="资源稀缺下的信任崩塌"
                  />
                </div>
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="world-rules">世界常识与硬规则</Label>
                <Textarea
                  id="world-rules"
                  value={worldRules}
                  onChange={(event) => setWorldRules(event.target.value)}
                  className="min-h-[150px] text-[12px]"
                  placeholder="低魔修仙界……"
                />
                <p className="text-[9px] leading-relaxed text-muted-foreground/45">
                  贯穿全作的慢变量，交给裁判作为物理与规则裁决依据；
                  本场隐藏真相不写在这里。
                </p>
              </div>

              <div className="space-y-1.5">
                <div className="flex items-center justify-between gap-2">
                  <Label htmlFor="character-rules-summary">
                    角色可知世界常识摘要
                  </Label>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() => void generateRulesSummaryDraft()}
                    disabled={draftingRulesSummary || saving || resetting}
                    className="h-7 px-2 text-[10.5px]"
                  >
                    {draftingRulesSummary ? (
                      <Loader2 className="mr-1 size-3 animate-spin" />
                    ) : (
                      <Sparkles className="mr-1 size-3" />
                    )}
                    AI 提炼常识
                  </Button>
                </div>
                <Textarea
                  id="character-rules-summary"
                  value={characterRulesSummary}
                  onChange={(event) =>
                    setCharacterRulesSummary(event.target.value)
                  }
                  className="min-h-[90px] text-[12px]"
                  placeholder="提炼给所有角色的常识（如修炼境界划分、通用禁忌等；严禁写入任何秘密）"
                />
                <p className="text-[9px] leading-relaxed text-muted-foreground/45">
                  会注入角色 System Prompt，确保角色掌握基本世界观常识，同时经过观察者信息隔离安检。
                </p>
              </div>
            </TabsContent>

            <TabsContent value="clock" className="space-y-4">
              <div className="grid gap-3 md:grid-cols-2">
                <div className="space-y-1.5">
                  <Label htmlFor="world-day">当前天数</Label>
                  <Input
                    id="world-day"
                    inputMode="numeric"
                    value={currentDay}
                    onChange={(event) => setCurrentDay(event.target.value)}
                    className="font-mono"
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="world-time">时间描述</Label>
                  <Input
                    id="world-time"
                    value={timeDesc}
                    onChange={(event) => setTimeDesc(event.target.value)}
                    placeholder="第1天 戌时"
                  />
                </div>
              </div>
              <p className="rounded-sm border border-dashed border-border/60 px-3 py-3 text-[10.5px] leading-relaxed text-muted-foreground/45">
                副本倒计时不再属于世界时钟。请在「开启新场景 / 副本」时填写
                ticking_clocks，它们只在本场生效，喊卡结算后随场景封存。
              </p>
            </TabsContent>

            <TabsContent value="factions" className="space-y-5">
              <PairEditor
                icon={Landmark}
                label="大势力"
                namePlaceholder="势力名称"
                valuePlaceholder="格局、立场或当前动向"
                rows={factions}
                onChange={setFactions}
              />
              <Separator className="bg-border/60" />
              <p className="text-[9px] leading-relaxed text-muted-foreground/45">
                势力格局只在天道面板展示，不会自动注入角色 Prompt；
                需要让角色知道的公开消息请写入「公开传闻」。
              </p>
            </TabsContent>

            <TabsContent value="rumors" className="space-y-2">
              <Label htmlFor="world-rumors">公开传闻（每行一条）</Label>
              <Textarea
                id="world-rumors"
                value={rumors}
                onChange={(event) => setRumors(event.target.value)}
                className="min-h-[220px] text-[12px]"
                placeholder="三日前，落日山脉异象频发……"
              />
              <p className="text-[9px] leading-relaxed text-muted-foreground/45">
                每行一条；已有传闻保留原 id 与剩余天数，新增行默认有效 14 天。
                含场景隐藏真相、未公开机缘或他人内心的传闻会被后端 422 拒绝；
                合法揭示请走 inject.reveal_phrases。逐条管理请用左侧「市井传闻」面板。
              </p>
            </TabsContent>

            <PowerSystemTab />
            <LocationsTab />
            <FactionsEntityTab />
            <ItemsTab />
            <FactsTab />
          </Tabs>
        </div>

        <DialogFooter className="shrink-0 flex-wrap justify-between gap-2 border-t border-border/60 pt-3">
          <Button
            variant="outline"
            size="sm"
            onClick={() => setConfirmReset((value) => !value)}
            disabled={saving || assisting || resetting || hasActiveScene}
            title={
              hasActiveScene
                ? '存在进行中的场景，请先喊卡结算后再创立新世界'
                : '备份当前存档并以本表单设定开启全新原创世界'
            }
            className="gap-1.5 border-cinnabar/35 text-[hsl(var(--cinnabar-bright))] hover:bg-cinnabar/10"
          >
            <RotateCcw className="size-3.5" />
            创立全新世界…
          </Button>
          <div className="flex items-center gap-2">
            <Button
              variant="ghost"
              onClick={() => setOpen(false)}
              disabled={saving || assisting || resetting}
            >
              取消
            </Button>
            <Button
              variant="gold"
              onClick={() => void save()}
              disabled={saving || assisting || resetting}
            >
              {saving ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : (
                <Save className="size-3.5" />
              )}
              覆写当前世界
            </Button>
          </div>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function PairEditor({
  icon: Icon,
  label,
  namePlaceholder,
  valuePlaceholder,
  rows,
  onChange,
}: {
  icon: typeof Landmark
  label: string
  namePlaceholder: string
  valuePlaceholder: string
  rows: PairDraft[]
  onChange: (next: PairDraft[]) => void
}) {
  return (
    <section className="space-y-2">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-1.5 text-[10px] uppercase tracking-[0.2em] text-gold/70">
          <Icon className="size-3" />
          {label}
        </div>
        <Button
          variant="ghost"
          size="sm"
          onClick={() =>
            onChange([...rows, { key: newRowKey('row'), name: '', value: '' }])
          }
        >
          <Plus className="size-3" />
          添加
        </Button>
      </div>
      {rows.length === 0 ? (
        <p className="rounded-sm border border-dashed border-border/60 px-3 py-3 text-[10.5px] text-muted-foreground/45">
          暂无记录。
        </p>
      ) : (
        rows.map((row) => (
          <div
            key={row.key}
            className="grid gap-1.5 rounded-sm border border-border/60 p-2 md:grid-cols-[minmax(0,1fr)_minmax(0,1.5fr)_auto]"
          >
            <Input
              value={row.name}
              onChange={(event) =>
                onChange(
                  rows.map((item) =>
                    item.key === row.key
                      ? { ...item, name: event.target.value }
                      : item,
                  ),
                )
              }
              placeholder={namePlaceholder}
              className="h-8 text-[11.5px]"
            />
            <Input
              value={row.value}
              onChange={(event) =>
                onChange(
                  rows.map((item) =>
                    item.key === row.key
                      ? { ...item, value: event.target.value }
                      : item,
                  ),
                )
              }
              placeholder={valuePlaceholder}
              className="h-8 text-[11.5px]"
            />
            <Button
              variant="ghost"
              size="icon-sm"
              onClick={() => onChange(rows.filter((item) => item.key !== row.key))}
              title={`删除${label}`}
            >
              <Trash2 className="size-3 text-muted-foreground/60" />
            </Button>
          </div>
        ))
      )}
    </section>
  )
}
