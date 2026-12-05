import {
  Download,
  FileArchive,
  Loader2,
  Play,
  Save,
  Trash2,
  Upload,
} from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { toast } from 'sonner'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Separator } from '@/components/ui/separator'
import { Switch } from '@/components/ui/switch'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Textarea } from '@/components/ui/textarea'
import { api, downloadBlob } from '@/lib/api'
import { formatDate } from '@/lib/format'
import { cn } from '@/lib/utils'
import { useSandboxStore } from '@/store/sandbox-store'
import type { TemplateSummary } from '@/types/api'

type ConfirmState =
  | { kind: 'activate'; template: TemplateSummary }
  | { kind: 'delete'; template: TemplateSummary }

export function TemplateDialog() {
  const open = useSandboxStore((state) => state.templateOpen)
  const setOpen = useSandboxStore((state) => state.setTemplateOpen)
  const hydrate = useSandboxStore((state) => state.hydrate)
  const world = useSandboxStore((state) => state.world)
  const characters = useSandboxStore((state) => state.characters)
  const scenes = useSandboxStore((state) => state.scenes)
  const isGenerating = useSandboxStore((state) => state.isGenerating)
  const isSettling = useSandboxStore((state) => state.isSettling)
  const isInjecting = useSandboxStore((state) => state.isInjecting)
  const isTimeskipping = useSandboxStore((state) => state.isTimeskipping)
  const busy = isGenerating || isSettling || isInjecting || isTimeskipping

  const [templates, setTemplates] = useState<TemplateSummary[]>([])
  const [loading, setLoading] = useState(false)
  const [working, setWorking] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [confirm, setConfirm] = useState<ConfirmState | null>(null)

  const [saveId, setSaveId] = useState('')
  const [saveName, setSaveName] = useState('')
  const [saveDescription, setSaveDescription] = useState('')
  const [includeHistory, setIncludeHistory] = useState(false)
  const [overwrite, setOverwrite] = useState(false)

  const [importFile, setImportFile] = useState<File | null>(null)
  const [importOverwrite, setImportOverwrite] = useState(false)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      setTemplates(await api.getTemplates())
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : '读取模板失败')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    if (!open) return
    setConfirm(null)
    setError(null)
    setImportFile(null)
    setImportOverwrite(false)
    void load()
  }, [open, load])

  const run = async (task: () => Promise<void>, success: string) => {
    if (busy) {
      toast.info('推演 / 结算 / 注入 / 快进进行中，暂不能执行模板操作')
      return
    }
    setWorking(true)
    setError(null)
    try {
      await task()
      await load()
      toast.success(success)
      setConfirm(null)
    } catch (reason) {
      const message = reason instanceof Error ? reason.message : '模板操作失败'
      setError(message)
      toast.error(message)
    } finally {
      setWorking(false)
    }
  }

  const activate = async (template: TemplateSummary) => {
    await run(async () => {
      const overview = await api.activateTemplate(template.id)
      hydrate(overview)
    }, `已激活模板《${template.name}》`)
  }

  const saveCurrent = async () => {
    const id = saveId.trim()
    const name = saveName.trim()
    if (!id || !name) {
      toast.error('模板 ID 与名称不能为空')
      return
    }
    if (!/^[a-z0-9][a-z0-9_-]{0,63}$/.test(id)) {
      toast.error('模板 ID 只能使用小写字母、数字、下划线或连字符')
      return
    }
    await run(async () => {
      await api.saveTemplate({
        id,
        name,
        description: saveDescription.trim(),
        include_history: includeHistory,
        overwrite,
      })
      setSaveId('')
      setSaveName('')
      setSaveDescription('')
    }, '已保存当前世界为模板')
  }

  const exportTemplate = async (template: TemplateSummary) => {
    setWorking(true)
    try {
      const blob = await api.exportTemplate(template.id)
      downloadBlob(blob, `${template.id}.zip`)
      toast.success('模板 zip 已导出')
    } catch (reason) {
      toast.error(reason instanceof Error ? reason.message : '导出失败')
    } finally {
      setWorking(false)
    }
  }

  const exportCurrent = async () => {
    setWorking(true)
    try {
      const blob = await api.exportCurrent()
      downloadBlob(blob, 'current.zip')
      toast.success('当前存档已导出')
    } catch (reason) {
      toast.error(reason instanceof Error ? reason.message : '导出失败')
    } finally {
      setWorking(false)
    }
  }

  const importZip = async () => {
    if (!importFile) {
      toast.error('请选择 zip 文件')
      return
    }
    await run(async () => {
      await api.importTemplate(importFile, importOverwrite)
      setImportFile(null)
    }, '模板已导入')
  }

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent className="flex max-h-[90vh] max-w-4xl flex-col gap-3 overflow-hidden">
        <DialogHeader className="shrink-0">
          <DialogTitle className="flex items-center gap-2">
            <span className="seal size-7 text-[10px] leading-none">本</span>
            剧本管理
          </DialogTitle>
          <DialogDescription>
            模板只包含故事状态与世界观，不包含 API Key、usage、快照、事务或 Prompt 覆盖。激活模板会覆盖当前存档，系统会先备份并提交 Git。
          </DialogDescription>
        </DialogHeader>

        {error ? (
          <div className="rounded-sm border border-cinnabar/40 bg-cinnabar/[0.07] px-3 py-2 text-[11px] text-[hsl(var(--cinnabar-bright))]">
            {error}
          </div>
        ) : null}

        {confirm ? (
          <div className="rounded-sm border border-cinnabar/40 bg-cinnabar/[0.06] px-3 py-2.5">
            <div className="flex items-center gap-1.5 text-[12px] text-[hsl(var(--cinnabar-bright))]">
              {confirm.kind === 'activate' ? (
                <Play className="size-3.5" />
              ) : (
                <Trash2 className="size-3.5" />
              )}
              {confirm.kind === 'activate'
                ? `激活模板《${confirm.template.name}》？`
                : `删除模板《${confirm.template.name}》？`}
            </div>
            <p className="mt-1 text-[10.5px] leading-relaxed text-muted-foreground/65">
              {confirm.kind === 'activate'
                ? '会覆盖当前世界、角色、场景、时间轴与 Lorebook；系统会先自动备份并提交 Git，可通过时光机恢复。若存在进行中的场景，必须先喊卡。'
                : '只删除模板目录，不影响当前故事状态；该操作不可撤销。'}
            </p>
            <div className="mt-2 flex gap-2">
              <Button
                variant={confirm.kind === 'delete' ? 'destructive' : 'gold'}
                size="sm"
                disabled={working || busy}
                onClick={() => {
                  if (confirm.kind === 'activate') {
                    void activate(confirm.template)
                  } else {
                    void run(async () => {
                      await api.deleteTemplate(confirm.template.id)
                    }, '模板已删除')
                  }
                }}
              >
                {working ? (
                  <Loader2 className="size-3 animate-spin" />
                ) : confirm.kind === 'activate' ? (
                  <Play className="size-3" />
                ) : (
                  <Trash2 className="size-3" />
                )}
                确认执行
              </Button>
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setConfirm(null)}
                disabled={working}
              >
                取消
              </Button>
            </div>
          </div>
        ) : null}

        <Tabs defaultValue="current" className="min-h-0 flex-1">
          <TabsList>
            <TabsTrigger value="current">当前存档</TabsTrigger>
            <TabsTrigger value="mine">我的模板</TabsTrigger>
            <TabsTrigger value="import">导入</TabsTrigger>
          </TabsList>

          <TabsContent
            value="current"
            className="min-h-0 space-y-3 overflow-y-auto pr-1"
          >
            <div className="grid gap-2 md:grid-cols-4">
              <SummaryTile label="世界" value={world?.meta.title ?? '—'} />
              <SummaryTile
                label="当前天数"
                value={world ? `第 ${world.clock.current_day} 天` : '—'}
              />
              <SummaryTile label="角色" value={String(characters.length)} />
              <SummaryTile label="场景" value={String(scenes.length)} />
            </div>

            <div className="flex flex-wrap gap-2">
              <Button
                variant="outline"
                size="sm"
                onClick={() => void exportCurrent()}
                disabled={working}
              >
                <Download className="size-3" />
                导出当前存档
              </Button>
              <span className="text-[10px] text-muted-foreground/45">
                导出 zip 会写入 `backend/data/exports/current.zip`。
              </span>
            </div>

            <Separator className="bg-border/50" />

            <section className="space-y-2">
              <div className="flex items-center gap-1.5 text-[10px] uppercase tracking-[0.2em] text-gold/65">
                <Save className="size-3" />
                保存当前世界为模板
              </div>
              <div className="grid gap-2 md:grid-cols-2">
                <div className="space-y-1">
                  <Label htmlFor="tpl-id">模板 ID</Label>
                  <Input
                    id="tpl-id"
                    value={saveId}
                    onChange={(event) => setSaveId(event.target.value)}
                    placeholder="my_world"
                    className="h-8 font-mono text-[11px]"
                  />
                </div>
                <div className="space-y-1">
                  <Label htmlFor="tpl-name">名称</Label>
                  <Input
                    id="tpl-name"
                    value={saveName}
                    onChange={(event) => setSaveName(event.target.value)}
                    placeholder="雾隐武林"
                    className="h-8 text-[11.5px]"
                  />
                </div>
              </div>
              <div className="space-y-1">
                <Label htmlFor="tpl-desc">描述</Label>
                <Textarea
                  id="tpl-desc"
                  value={saveDescription}
                  onChange={(event) => setSaveDescription(event.target.value)}
                  className="min-h-[54px] text-[11px]"
                  placeholder="低武江湖，门派倾轧与旧案追索。"
                />
              </div>
              <div className="flex flex-wrap items-center gap-5">
                <label className="flex items-center gap-2 text-[10.5px] text-muted-foreground/65">
                  <Switch
                    checked={includeHistory}
                    onCheckedChange={setIncludeHistory}
                  />
                  包含时间轴 / 场景 / 章节
                </label>
                <label className="flex items-center gap-2 text-[10.5px] text-muted-foreground/65">
                  <Switch
                    checked={overwrite}
                    onCheckedChange={setOverwrite}
                  />
                  覆盖同名模板
                </label>
                <Button
                  variant="gold"
                  size="sm"
                  onClick={() => void saveCurrent()}
                  disabled={working || busy}
                >
                  {working ? (
                    <Loader2 className="size-3 animate-spin" />
                  ) : (
                    <Save className="size-3" />
                  )}
                  保存为模板
                </Button>
              </div>
            </section>
          </TabsContent>

          <TabsContent
            value="mine"
            className="min-h-0 space-y-2 overflow-y-auto pr-1"
          >
            {loading ? (
              <div className="flex items-center gap-1.5 px-2 py-4 text-[10px] text-muted-foreground/50">
                <Loader2 className="size-3 animate-spin" />
                读取模板
              </div>
            ) : templates.length === 0 ? (
              <p className="rounded-sm border border-dashed border-border/60 px-3 py-5 text-[11px] text-muted-foreground/45">
                暂无模板。
              </p>
            ) : (
              templates.map((template) => (
                <div
                  key={template.id}
                  className="rounded-sm border border-border/70 panel-surface p-3"
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-display text-[14px] tracking-wide text-foreground/90">
                      {template.name}
                    </span>
                    <span className="font-mono text-[9px] text-muted-foreground/40">
                      {template.id}
                    </span>
                    {template.builtin ? (
                      <Badge variant="jade" className="normal-case">
                        内置只读
                      </Badge>
                    ) : null}
                    <span className="ml-auto text-[9px] text-muted-foreground/35">
                      {formatDate(template.created_at)}
                    </span>
                  </div>
                  <p className="mt-1 text-[10.5px] leading-relaxed text-muted-foreground/55">
                    {template.description || '（无描述）'}
                  </p>
                  <div className="mt-1.5 flex flex-wrap items-center gap-2 text-[9px] text-muted-foreground/40">
                    <span>{template.character_count} 角色</span>
                    <span>·</span>
                    <span>{template.scene_count} 场景</span>
                    <span>·</span>
                    <span>schema {template.schema_version}</span>
                    {template.tags.map((tag) => (
                      <span
                        key={tag}
                        className="rounded-sm bg-white/[0.04] px-1 py-0 text-[8.5px]"
                      >
                        {tag}
                      </span>
                    ))}
                  </div>
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    <Button
                      variant="gold"
                      size="sm"
                      onClick={() =>
                        setConfirm({ kind: 'activate', template })
                      }
                      disabled={working || busy}
                    >
                      <Play className="size-3" />
                      开始新游戏
                    </Button>
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => void exportTemplate(template)}
                      disabled={working}
                    >
                      <Download className="size-3" />
                      导出
                    </Button>
                    {!template.builtin ? (
                      <Button
                        variant="destructive"
                        size="sm"
                        onClick={() =>
                          setConfirm({ kind: 'delete', template })
                        }
                        disabled={working || busy}
                      >
                        <Trash2 className="size-3" />
                        删除
                      </Button>
                    ) : null}
                  </div>
                </div>
              ))
            )}
          </TabsContent>

          <TabsContent
            value="import"
            className="min-h-0 space-y-3 overflow-y-auto pr-1"
          >
            <div className="rounded-sm border border-dashed border-border/60 px-4 py-5">
              <div className="flex items-center gap-2 text-[11px] text-muted-foreground/65">
                <FileArchive className="size-4 text-gold/55" />
                选择模板 zip（≤ 50MB；仅 .json / .md；最多 500 个文件）
              </div>
              <input
                type="file"
                accept=".zip,application/zip"
                onChange={(event) =>
                  setImportFile(event.target.files?.[0] ?? null)
                }
                className="mt-3 block w-full text-[11px] text-muted-foreground/60 file:mr-2 file:rounded-sm file:border file:border-border file:bg-ink-900/60 file:px-2.5 file:py-1 file:text-[10.5px] file:text-foreground/70"
              />
              <label className="mt-3 flex items-center gap-2 text-[10.5px] text-muted-foreground/65">
                <Switch
                  checked={importOverwrite}
                  onCheckedChange={setImportOverwrite}
                />
                覆盖同名模板
              </label>
              <Button
                variant="gold"
                size="sm"
                className="mt-3"
                onClick={() => void importZip()}
                disabled={working || busy || !importFile}
              >
                {working ? (
                  <Loader2 className="size-3 animate-spin" />
                ) : (
                  <Upload className="size-3" />
                )}
                校验并导入
              </Button>
            </div>
            <p className="text-[9.5px] leading-relaxed text-muted-foreground/40">
              导入会拒绝路径穿越、绝对路径、符号链接、非 json/md 文件与高于当前 schema 的版本；全部校验通过后才写入 `data/templates/`。
            </p>
          </TabsContent>
        </Tabs>

        {busy ? (
          <div className="flex items-center gap-1.5 text-[10px] text-muted-foreground/50">
            <Loader2 className="size-3 animate-spin" />
            推演 / 结算 / 注入 / 快进进行中，模板写操作已暂停
          </div>
        ) : null}
      </DialogContent>
    </Dialog>
  )
}

function SummaryTile({ label, value }: { label: string; value: string }) {
  return (
    <div
      className={cn(
        'rounded-sm border border-border/70 bg-ink-900/40 px-3 py-2',
      )}
    >
      <div className="text-[9px] uppercase tracking-[0.18em] text-muted-foreground/40">
        {label}
      </div>
      <div className="mt-0.5 truncate font-display text-[13px] tracking-wide text-foreground/85">
        {value}
      </div>
    </div>
  )
}
