import {
  Clock3,
  Landmark,
  Loader2,
  Plus,
  Save,
  ScrollText,
  Trash2,
} from 'lucide-react'
import { useEffect, useState } from 'react'
import { toast } from 'sonner'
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
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Textarea } from '@/components/ui/textarea'
import { api } from '@/lib/api'
import { useSandboxStore } from '@/store/sandbox-store'
import type { RumorItem, World } from '@/types/api'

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

  const [title, setTitle] = useState('')
  const [tone, setTone] = useState('')
  const [theme, setTheme] = useState('')
  const [worldRules, setWorldRules] = useState('')
  const [currentDay, setCurrentDay] = useState('1')
  const [timeDesc, setTimeDesc] = useState('')
  const [factions, setFactions] = useState<PairDraft[]>([])
  const [rumors, setRumors] = useState('')
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    if (!open) return
    const world = useSandboxStore.getState().world
    if (!world) return
    setTitle(world.meta.title)
    setTone(world.meta.tone)
    setTheme(world.meta.theme)
    setWorldRules(world.world_rules)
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
    setSaving(false)
  }, [open])

  const save = async () => {
    if (
      !title.trim() ||
      !tone.trim() ||
      !theme.trim() ||
      !worldRules.trim() ||
      !timeDesc.trim()
    ) {
      toast.error('标题、基调、主题、世界规则与时间描述不能为空')
      return
    }
    const day = Number.parseInt(currentDay, 10)
    if (!Number.isFinite(day) || day < 1) {
      toast.error('当前天数必须是大于等于 1 的整数')
      return
    }
    const factionsPayload = rowsToRecord(factions, '势力')
    if (!factionsPayload) return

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

    const payload: World = {
      meta: {
        title: title.trim(),
        tone: tone.trim(),
        theme: theme.trim(),
      },
      world_rules: worldRules.trim(),
      clock: {
        current_day: day,
        time_desc: timeDesc.trim(),
      },
      macro_state: {
        factions: factionsPayload,
        public_rumors: publicRumors,
      },
    }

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

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next && !saving) setOpen(false)
      }}
    >
      <DialogContent className="flex max-h-[90vh] max-w-4xl flex-col gap-3 overflow-hidden">
        <DialogHeader className="shrink-0">
          <DialogTitle className="flex items-center gap-2">
            <span className="seal size-7 text-[10px] leading-none">世</span>
            世界设定 · 天道面板
          </DialogTitle>
          <DialogDescription>
            整体覆写 `world.json`：基调、世界常识、宏观时钟、大势力格局与公开传闻。
            本场秘密、局部布景与副本倒计时属于场景，请在开台时填写。
          </DialogDescription>
        </DialogHeader>

        <div className="min-h-0 flex-1 overflow-y-auto pr-1">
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
          </Tabs>
        </div>

        <DialogFooter className="shrink-0 border-t border-border/60 pt-3">
          <Button
            variant="ghost"
            onClick={() => setOpen(false)}
            disabled={saving}
          >
            取消
          </Button>
          <Button variant="gold" onClick={() => void save()} disabled={saving}>
            {saving ? (
              <Loader2 className="size-3.5 animate-spin" />
            ) : (
              <Save className="size-3.5" />
            )}
            覆写世界设定
          </Button>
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
