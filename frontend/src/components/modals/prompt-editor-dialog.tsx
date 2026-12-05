import {
  AlertTriangle,
  Eye,
  FileCode2,
  Loader2,
  RotateCcw,
  Save,
} from 'lucide-react'
import { useEffect, useState } from 'react'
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
import { Separator } from '@/components/ui/separator'
import { Textarea } from '@/components/ui/textarea'
import { api } from '@/lib/api'
import { cn } from '@/lib/utils'
import { useSandboxStore } from '@/store/sandbox-store'
import type {
  PromptDetail,
  PromptInfo,
  PromptPreviewResult,
} from '@/types/api'

export function PromptEditorDialog() {
  const open = useSandboxStore((state) => state.promptEditorOpen)
  const setOpen = useSandboxStore((state) => state.setPromptEditorOpen)
  const isGenerating = useSandboxStore((state) => state.isGenerating)
  const isSettling = useSandboxStore((state) => state.isSettling)
  const isInjecting = useSandboxStore((state) => state.isInjecting)
  const isTimeskipping = useSandboxStore((state) => state.isTimeskipping)
  const busy = isGenerating || isSettling || isInjecting || isTimeskipping

  const [prompts, setPrompts] = useState<PromptInfo[]>([])
  const [selected, setSelected] = useState<string | null>(null)
  const [detail, setDetail] = useState<PromptDetail | null>(null)
  const [content, setContent] = useState('')
  const [preview, setPreview] = useState<PromptPreviewResult | null>(null)
  const [loading, setLoading] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [confirmRestore, setConfirmRestore] = useState(false)

  useEffect(() => {
    if (!open) return
    let cancelled = false
    setLoading(true)
    setError(null)
    api
      .getPrompts()
      .then((items) => {
        if (cancelled) return
        setPrompts(items)
        setSelected((current) => current ?? items[0]?.name ?? null)
      })
      .catch((reason: unknown) => {
        if (cancelled) return
        setError(reason instanceof Error ? reason.message : '读取模板失败')
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [open])

  useEffect(() => {
    if (!open || !selected) return
    let cancelled = false
    setPreview(null)
    setConfirmRestore(false)
    setError(null)
    api
      .getPrompt(selected)
      .then((next) => {
        if (cancelled) return
        setDetail(next)
        setContent(next.effective_text)
      })
      .catch((reason: unknown) => {
        if (cancelled) return
        setError(reason instanceof Error ? reason.message : '读取模板失败')
      })
    return () => {
      cancelled = true
    }
  }, [open, selected])

  const save = async () => {
    if (!selected) return
    if (busy) {
      toast.info('推演 / 结算 / 注入 / 快进进行中，暂不能保存 Prompt')
      return
    }
    setSaving(true)
    setError(null)
    try {
      const next = await api.savePrompt(selected, content)
      setDetail(next)
      setContent(next.effective_text)
      setPreview(null)
      toast.success('已保存，下一轮推演生效')
    } catch (reason) {
      const message =
        reason instanceof Error ? reason.message : 'Prompt 保存失败'
      setError(message)
      toast.error(message)
    } finally {
      setSaving(false)
    }
  }

  const restore = async () => {
    if (!selected) return
    if (busy) {
      toast.info('推演 / 结算 / 注入 / 快进进行中，暂不能恢复默认 Prompt')
      return
    }
    setSaving(true)
    setError(null)
    try {
      const next = await api.restorePrompt(selected)
      setDetail(next)
      setContent(next.effective_text)
      setPreview(null)
      setConfirmRestore(false)
      toast.success('已恢复默认模板')
    } catch (reason) {
      const message =
        reason instanceof Error ? reason.message : '恢复默认失败'
      setError(message)
      toast.error(message)
    } finally {
      setSaving(false)
    }
  }

  const runPreview = async () => {
    if (!selected) return
    setSaving(true)
    setError(null)
    try {
      setPreview(await api.previewPrompt(selected, content))
    } catch (reason) {
      const message =
        reason instanceof Error ? reason.message : '试渲染失败'
      setError(message)
      toast.error(message)
    } finally {
      setSaving(false)
    }
  }

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent className="flex max-h-[90vh] max-w-6xl flex-col gap-3 overflow-hidden">
        <DialogHeader className="shrink-0">
          <DialogTitle className="flex items-center gap-2">
            <span className="seal size-7 text-[10px] leading-none">令</span>
            Prompt 热更新
          </DialogTitle>
          <DialogDescription>
            覆盖模板写入 `backend/data/prompts/`，保存后立即重建 Jinja2 环境，下一轮生效。默认模板始终保留在代码仓库。
          </DialogDescription>
        </DialogHeader>

        {error ? (
          <div className="rounded-sm border border-cinnabar/40 bg-cinnabar/[0.07] px-3 py-2 text-[11px] text-[hsl(var(--cinnabar-bright))]">
            {error}
          </div>
        ) : null}

        <div className="grid min-h-0 flex-1 grid-cols-1 gap-3 md:grid-cols-[240px_1fr]">
          <div className="flex min-h-0 flex-col gap-1">
            <div className="flex items-center justify-between px-1">
              <span className="text-[9px] uppercase tracking-[0.2em] text-muted-foreground/45">
                Templates
              </span>
              {loading ? (
                <Loader2 className="size-3 animate-spin text-muted-foreground/40" />
              ) : null}
            </div>
            <div className="min-h-0 flex-1 space-y-1 overflow-y-auto rounded-sm border border-border/60 p-1">
              {prompts.map((item) => (
                <button
                  key={item.name}
                  type="button"
                  onClick={() => setSelected(item.name)}
                  className={cn(
                    'w-full rounded-[2px] border px-2 py-1.5 text-left transition-colors',
                    selected === item.name
                      ? 'border-gold/40 bg-gold/[0.06]'
                      : 'border-transparent hover:border-border/70',
                  )}
                >
                  <span className="flex items-center gap-1.5">
                    <FileCode2 className="size-3 text-gold/55" />
                    <span className="truncate text-[11.5px] text-foreground/85">
                      {item.label}
                    </span>
                    {item.is_override ? (
                      <Badge
                        variant="cinnabar"
                        className="ml-auto px-1 py-0 text-[7.5px] normal-case tracking-normal"
                      >
                        覆盖
                      </Badge>
                    ) : null}
                  </span>
                  <span className="mt-0.5 block truncate font-mono text-[8.5px] text-muted-foreground/40">
                    {item.name}
                  </span>
                </button>
              ))}
            </div>
            <p className="px-1 text-[9px] leading-relaxed text-muted-foreground/40">
              修改 Prompt 会影响后续所有推演；建议先在测试存档中验证。
            </p>
          </div>

          <div className="flex min-h-0 flex-col gap-2">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="font-display text-[13px] tracking-wide text-foreground/85">
                {detail?.label ?? '—'}
              </span>
              <span className="font-mono text-[9px] text-muted-foreground/40">
                {detail?.name}
              </span>
              {detail?.is_override ? (
                <Badge variant="cinnabar" className="normal-case">
                  使用覆盖
                </Badge>
              ) : (
                <Badge variant="secondary" className="normal-case">
                  默认模板
                </Badge>
              )}
              {busy ? (
                <Badge variant="outline" className="normal-case">
                  长操作进行中
                </Badge>
              ) : null}
            </div>
            {detail ? (
              <p className="text-[10px] leading-relaxed text-muted-foreground/50">
                {detail.description}
              </p>
            ) : null}

            <div className="min-h-0 flex-1">
              <Textarea
                value={content}
                onChange={(event) => setContent(event.target.value)}
                spellCheck={false}
                className="h-full min-h-[320px] resize-none whitespace-pre font-mono text-[11.5px] leading-relaxed"
              />
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <Button
                variant="gold"
                size="sm"
                onClick={() => void save()}
                disabled={saving || busy || !selected}
              >
                {saving ? (
                  <Loader2 className="size-3 animate-spin" />
                ) : (
                  <Save className="size-3" />
                )}
                保存覆盖
              </Button>
              <Button
                variant="outline"
                size="sm"
                onClick={() => void runPreview()}
                disabled={saving || !selected}
              >
                <Eye className="size-3" />
                预览
              </Button>
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setConfirmRestore(true)}
                disabled={saving || busy || !detail?.is_override}
              >
                <RotateCcw className="size-3" />
                恢复默认
              </Button>
            </div>

            {confirmRestore ? (
              <div className="rounded-sm border border-cinnabar/40 bg-cinnabar/[0.06] px-3 py-2">
                <p className="text-[10.5px] text-muted-foreground/70">
                  确认删除当前覆盖并恢复默认模板？旧覆盖会保留在 `.history/`。
                </p>
                <div className="mt-1.5 flex gap-2">
                  <Button
                    variant="destructive"
                    size="sm"
                    onClick={() => void restore()}
                    disabled={saving || busy}
                  >
                    确认恢复
                  </Button>
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => setConfirmRestore(false)}
                    disabled={saving}
                  >
                    取消
                  </Button>
                </div>
              </div>
            ) : null}

            {detail ? (
              <div className="grid gap-2 text-[9.5px] md:grid-cols-3">
                <PromptChips
                  label="允许变量"
                  values={detail.variables}
                  tone="jade"
                />
                <PromptChips
                  label="禁变量"
                  values={detail.forbidden_variables}
                  tone="cinnabar"
                />
                <PromptChips
                  label="必需 JSON 字段"
                  values={detail.required_tokens}
                  tone="gold"
                />
              </div>
            ) : null}

            {detail && detail.warnings.length > 0 ? (
              <div className="rounded-sm border border-gold/30 bg-gold/[0.05] px-3 py-2 text-[10px] leading-relaxed text-gold/80">
                <AlertTriangle className="mr-1 inline size-3" />
                {detail.warnings.join('；')}
              </div>
            ) : null}

            {preview ? (
              <div className="min-h-0 shrink-0 space-y-1.5">
                <Separator className="bg-border/50" />
                <div className="flex items-center gap-2 text-[9px] uppercase tracking-[0.2em] text-muted-foreground/45">
                  试渲染结果
                  <span className="font-mono normal-case tracking-normal">
                    {preview.variables.join(', ') || '无变量'}
                  </span>
                </div>
                {preview.warnings.length > 0 ? (
                  <p className="text-[10px] text-gold/70">
                    {preview.warnings.join('；')}
                  </p>
                ) : null}
                <pre className="max-h-40 overflow-auto whitespace-pre-wrap rounded-sm border border-border/60 bg-ink-900/50 p-2.5 text-[10.5px] leading-relaxed text-muted-foreground/70">
                  {preview.rendered || '（空）'}
                </pre>
              </div>
            ) : null}
          </div>
        </div>
      </DialogContent>
    </Dialog>
  )
}

function PromptChips({
  label,
  values,
  tone,
}: {
  label: string
  values: string[]
  tone: 'jade' | 'cinnabar' | 'gold'
}) {
  return (
    <div>
      <div className="text-[8.5px] uppercase tracking-[0.16em] text-muted-foreground/35">
        {label}
      </div>
      <div className="mt-1 flex flex-wrap gap-1">
        {values.length === 0 ? (
          <span className="text-[9px] text-muted-foreground/35">无</span>
        ) : (
          values.map((value) => (
            <span
              key={value}
              className={cn(
                'rounded-sm border px-1 py-0 font-mono text-[8.5px]',
                tone === 'jade' && 'border-jade/30 text-jade/75',
                tone === 'cinnabar' &&
                  'border-cinnabar/30 text-cinnabar/75',
                tone === 'gold' && 'border-gold/30 text-gold/75',
              )}
            >
              {value}
            </span>
          ))
        )}
      </div>
    </div>
  )
}
