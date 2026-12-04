import {
  Clock3,
  Loader2,
  MapPin,
  Package,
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
import type { TickingClock, World } from '@/types/api'

interface PairDraft {
  key: string
  name: string
  value: string
}

interface ClockDraft {
  id: string
  name: string
  hours: string
}

function newRowKey(prefix: string): string {
  return `${prefix}_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`
}

function newClockId(): string {
  return `clk_custom_${Math.random().toString(36).slice(2, 10)}`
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
    result.push({
      id: clock.id,
      name,
      remaining_hours: Number.isFinite(hours) ? Math.max(0, hours) : 0,
    })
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
  const [staticRules, setStaticRules] = useState('')
  const [hiddenTruth, setHiddenTruth] = useState('')
  const [secretKeywords, setSecretKeywords] = useState('')
  const [currentDay, setCurrentDay] = useState('1')
  const [timeDesc, setTimeDesc] = useState('')
  const [clocks, setClocks] = useState<ClockDraft[]>([])
  const [locations, setLocations] = useState<PairDraft[]>([])
  const [keyItems, setKeyItems] = useState<PairDraft[]>([])
  const [rumors, setRumors] = useState('')
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    if (!open) return
    const world = useSandboxStore.getState().world
    if (!world) return
    setTitle(world.meta.title)
    setTone(world.meta.tone)
    setTheme(world.meta.theme)
    setStaticRules(world.objective_world.static_rules)
    setHiddenTruth(world.objective_world.hidden_truth)
    setSecretKeywords(world.objective_world.secret_keywords.join('\n'))
    setCurrentDay(String(world.clock.current_day))
    setTimeDesc(world.clock.time_desc)
    setClocks(
      world.clock.ticking_clocks.map((clock) => ({
        id: clock.id,
        name: clock.name,
        hours: String(clock.remaining_hours),
      })),
    )
    setLocations(
      Object.entries(world.dynamic_state.locations).map(([name, value]) => ({
        key: newRowKey('loc'),
        name,
        value,
      })),
    )
    setKeyItems(
      Object.entries(world.dynamic_state.key_items).map(([name, value]) => ({
        key: newRowKey('item'),
        name,
        value,
      })),
    )
    setRumors(world.dynamic_state.public_rumors.join('\n'))
    setSaving(false)
  }, [open])

  const save = async () => {
    if (
      !title.trim() ||
      !tone.trim() ||
      !theme.trim() ||
      !staticRules.trim() ||
      !hiddenTruth.trim() ||
      !timeDesc.trim()
    ) {
      toast.error('标题、基调、主题、世界规则、隐藏真相与时间描述不能为空')
      return
    }
    const day = Number.parseInt(currentDay, 10)
    if (!Number.isFinite(day) || day < 1) {
      toast.error('当前天数必须是大于等于 1 的整数')
      return
    }
    const locationsPayload = rowsToRecord(locations, '地点')
    if (!locationsPayload) return
    const keyItemsPayload = rowsToRecord(keyItems, '关键物品')
    if (!keyItemsPayload) return
    const clocksPayload = clocksToPayload(clocks)
    if (!clocksPayload) return

    const payload: World = {
      meta: {
        title: title.trim(),
        tone: tone.trim(),
        theme: theme.trim(),
      },
      objective_world: {
        static_rules: staticRules.trim(),
        hidden_truth: hiddenTruth.trim(),
        secret_keywords: splitLines(secretKeywords),
      },
      clock: {
        current_day: day,
        time_desc: timeDesc.trim(),
        ticking_clocks: clocksPayload,
      },
      dynamic_state: {
        locations: locationsPayload,
        key_items: keyItemsPayload,
        public_rumors: splitLines(rumors),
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
            整体覆写 `world.json`：基调、真相、时钟、地点、关键物品与公开传闻。
            此面板仅天道可见，保存后立即生效。
          </DialogDescription>
        </DialogHeader>

        <div className="min-h-0 flex-1 overflow-y-auto pr-1">
          <Tabs defaultValue="meta">
            <TabsList className="flex-wrap">
              <TabsTrigger value="meta">
                <ScrollText className="mr-1 size-3" />
                基调与真相
              </TabsTrigger>
              <TabsTrigger value="clock">
                <Clock3 className="mr-1 size-3" />
                时钟
              </TabsTrigger>
              <TabsTrigger value="world">
                <MapPin className="mr-1 size-3" />
                动态山河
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
                <Label htmlFor="world-rules">客观静态规则</Label>
                <Textarea
                  id="world-rules"
                  value={staticRules}
                  onChange={(event) => setStaticRules(event.target.value)}
                  className="min-h-[90px] text-[12px]"
                  placeholder="低魔修仙界……"
                />
              </div>

              <div className="space-y-1.5 rounded-sm border border-cinnabar/25 bg-cinnabar/[0.035] p-3">
                <Label htmlFor="world-hidden" className="text-[hsl(var(--cinnabar-bright))]">
                  隐藏真相 · 仅裁判与天道可见
                </Label>
                <Textarea
                  id="world-hidden"
                  value={hiddenTruth}
                  onChange={(event) => setHiddenTruth(event.target.value)}
                  className="min-h-[110px] text-[12px]"
                  placeholder="世界底层的真实规则；绝不会注入角色上下文。"
                />
                <p className="text-[9px] leading-relaxed text-muted-foreground/45">
                  角色 Prompt 由 ContextBuilder 物理隔离，不会看到此段内容。
                </p>
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="world-secrets">秘密关键词（每行一个）</Label>
                <Textarea
                  id="world-secrets"
                  value={secretKeywords}
                  onChange={(event) => setSecretKeywords(event.target.value)}
                  className="min-h-[80px] text-[12px]"
                  placeholder="养蛊场&#10;散功毒&#10;传送阵"
                />
                <p className="text-[9px] leading-relaxed text-muted-foreground/45">
                  用于拦截模型复述的短片段；与隐藏真相一起构成输出侧安检禁词。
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

              <Separator className="bg-border/60" />

              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <Label>倒计时</Label>
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() =>
                      setClocks((current) => [
                        ...current,
                        { id: newClockId(), name: '', hours: '24' },
                      ])
                    }
                  >
                    <Plus className="size-3" />
                    添加倒计时
                  </Button>
                </div>
                {clocks.length === 0 ? (
                  <p className="rounded-sm border border-dashed border-border/60 px-3 py-3 text-[10.5px] text-muted-foreground/45">
                    暂无倒计时。添加后会显示在顶部全局栏与微观舞台。
                  </p>
                ) : (
                  clocks.map((clock, index) => (
                    <div
                      key={clock.id}
                      className="flex items-center gap-2 rounded-sm border border-border/60 p-2"
                    >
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
                        placeholder={`倒计时 ${index + 1} 名称`}
                        className="h-8 flex-1 text-[11.5px]"
                      />
                      <div className="flex items-center gap-1">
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
                          className="h-8 w-20 text-center font-mono text-[11.5px]"
                          aria-label="剩余小时"
                        />
                        <span className="text-[10px] text-muted-foreground/50">h</span>
                      </div>
                      <Button
                        variant="ghost"
                        size="icon-sm"
                        onClick={() =>
                          setClocks((current) =>
                            current.filter((item) => item.id !== clock.id),
                          )
                        }
                        title="删除倒计时"
                      >
                        <Trash2 className="size-3 text-muted-foreground/60" />
                      </Button>
                    </div>
                  ))
                )}
              </div>
            </TabsContent>

            <TabsContent value="world" className="space-y-5">
              <PairEditor
                icon={MapPin}
                label="地点"
                namePlaceholder="地点名称"
                valuePlaceholder="当前状态与描述"
                rows={locations}
                onChange={setLocations}
              />
              <Separator className="bg-border/60" />
              <PairEditor
                icon={Package}
                label="关键物品"
                namePlaceholder="物品名称"
                valuePlaceholder="所在位置 / 归属"
                rows={keyItems}
                onChange={setKeyItems}
              />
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
                保存时会去重。含隐藏真相或秘密关键词的传闻会被后端 422 拒绝；
                合法揭示请走 inject.reveal_phrases。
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
  icon: typeof MapPin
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
