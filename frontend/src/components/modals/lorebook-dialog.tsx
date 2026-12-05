import {
  Eye,
  Globe2,
  Loader2,
  Plus,
  Save,
  Search,
  ShieldAlert,
  Trash2,
  Wand2,
} from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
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
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Separator } from '@/components/ui/separator'
import { Switch } from '@/components/ui/switch'
import { Textarea } from '@/components/ui/textarea'
import { api } from '@/lib/api'
import { cn } from '@/lib/utils'
import { useSandboxStore } from '@/store/sandbox-store'
import type {
  LoreEntry,
  LoreEntryDraft,
  LorePreviewResult,
  LoreVisibility,
} from '@/types/api'

interface DraftState {
  id: string | null
  title: string
  keywords: string
  content: string
  priority: string
  visibility: LoreVisibility
  enabled: boolean
  tags: string
}

const EMPTY_DRAFT: DraftState = {
  id: null,
  title: '',
  keywords: '',
  content: '',
  priority: '0',
  visibility: 'public',
  enabled: true,
  tags: '',
}

function splitTokens(value: string): string[] {
  return Array.from(
    new Set(
      value
        .split(/[\n,，、]+/)
        .map((item) => item.trim())
        .filter(Boolean),
    ),
  )
}

function toDraft(entry: LoreEntry): DraftState {
  return {
    id: entry.id,
    title: entry.title,
    keywords: entry.keywords.join('\n'),
    content: entry.content,
    priority: String(entry.priority),
    visibility: entry.visibility,
    enabled: entry.enabled,
    tags: entry.tags.join(', '),
  }
}

function toPayload(draft: DraftState): LoreEntryDraft {
  return {
    id: draft.id ?? undefined,
    title: draft.title.trim(),
    keywords: splitTokens(draft.keywords),
    content: draft.content.trim(),
    priority: Math.max(
      -100,
      Math.min(100, Number.parseInt(draft.priority, 10) || 0),
    ),
    enabled: draft.enabled,
    visibility: draft.visibility,
    tags: splitTokens(draft.tags),
  }
}

export function LorebookDialog() {
  const open = useSandboxStore((state) => state.lorebookOpen)
  const setOpen = useSandboxStore((state) => state.setLorebookOpen)
  const lorebook = useSandboxStore((state) => state.lorebook)
  const setLorebook = useSandboxStore((state) => state.setLorebook)

  const [draft, setDraft] = useState<DraftState>(EMPTY_DRAFT)
  const [search, setSearch] = useState('')
  const [loading, setLoading] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [confirmDelete, setConfirmDelete] = useState<string | null>(null)
  const [previewCorpus, setPreviewCorpus] = useState('')
  const [preview, setPreview] = useState<LorePreviewResult | null>(null)
  const [previewing, setPreviewing] = useState(false)

  const reload = async () => {
    setLoading(true)
    try {
      const next = await api.getLorebook()
      setLorebook(next)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : '读取词条失败')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    if (!open) return
    setDraft(EMPTY_DRAFT)
    setError(null)
    setConfirmDelete(null)
    setPreview(null)
    setPreviewCorpus('')
    void reload()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open])

  const filtered = useMemo(() => {
    const keyword = search.trim().toLowerCase()
    const entries = [...lorebook.entries].sort(
      (a, b) => b.priority - a.priority || a.id.localeCompare(b.id),
    )
    if (!keyword) return entries
    return entries.filter(
      (entry) =>
        entry.title.toLowerCase().includes(keyword) ||
        entry.content.toLowerCase().includes(keyword) ||
        entry.keywords.some((item) => item.toLowerCase().includes(keyword)),
    )
  }, [lorebook.entries, search])

  const save = async () => {
    const payload = toPayload(draft)
    if (!payload.title || payload.keywords.length === 0 || !payload.content) {
      toast.error('标题、关键词与内容都不能为空')
      return
    }
    setSaving(true)
    setError(null)
    try {
      if (draft.id) {
        await api.updateLoreEntry(draft.id, payload)
      } else {
        await api.createLoreEntry(payload)
      }
      await reload()
      toast.success('词条已保存，下一轮推演生效')
      setDraft(EMPTY_DRAFT)
    } catch (reason) {
      const message =
        reason instanceof Error ? reason.message : '词条保存失败'
      setError(message)
      toast.error(message)
    } finally {
      setSaving(false)
    }
  }

  const remove = async (entryId: string) => {
    try {
      await api.deleteLoreEntry(entryId)
      await reload()
      if (draft.id === entryId) setDraft(EMPTY_DRAFT)
      setConfirmDelete(null)
      toast.success('词条已删除')
    } catch (reason) {
      toast.error(reason instanceof Error ? reason.message : '删除失败')
    }
  }

  const toggle = async (entry: LoreEntry, enabled: boolean) => {
    try {
      await api.updateLoreEntry(entry.id, {
        ...toPayload(toDraft(entry)),
        enabled,
      })
      await reload()
    } catch (reason) {
      toast.error(reason instanceof Error ? reason.message : '状态更新失败')
    }
  }

  const runPreview = async () => {
    if (!previewCorpus.trim()) {
      toast.error('请输入用于命中测试的文本')
      return
    }
    setPreviewing(true)
    try {
      setPreview(
        await api.previewLore({ corpus: previewCorpus.trim() }),
      )
    } catch (reason) {
      toast.error(reason instanceof Error ? reason.message : '命中测试失败')
    } finally {
      setPreviewing(false)
    }
  }

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent className="flex max-h-[90vh] max-w-5xl flex-col gap-3 overflow-hidden">
        <DialogHeader className="shrink-0">
          <DialogTitle className="flex items-center gap-2">
            <span className="seal size-7 text-[10px] leading-none">词</span>
            世界观词条 · Lorebook
          </DialogTitle>
          <DialogDescription>
            按关键词从世界观词条中按需注入相关设定。公共词条进入角色上下文；仅裁判词条只进入裁判/作者侧 Prompt。
          </DialogDescription>
        </DialogHeader>

        {error ? (
          <div className="rounded-sm border border-cinnabar/40 bg-cinnabar/[0.07] px-3 py-2 text-[11px] text-[hsl(var(--cinnabar-bright))]">
            {error}
          </div>
        ) : null}

        <div className="grid min-h-0 flex-1 grid-cols-1 gap-3 md:grid-cols-[300px_1fr]">
          <div className="flex min-h-0 flex-col gap-2">
            <div className="flex items-center gap-2">
              <div className="relative flex-1">
                <Search className="absolute left-2 top-1/2 size-3 -translate-y-1/2 text-muted-foreground/40" />
                <Input
                  value={search}
                  onChange={(event) => setSearch(event.target.value)}
                  placeholder="搜索标题 / 关键词 / 内容"
                  className="h-8 pl-7 text-[11px]"
                />
              </div>
              <Button
                variant="outline"
                size="icon-sm"
                title="新建词条"
                onClick={() => setDraft(EMPTY_DRAFT)}
              >
                <Plus className="size-3.5" />
              </Button>
            </div>
            <div className="min-h-0 flex-1 space-y-1 overflow-y-auto rounded-sm border border-border/60 p-1">
              {loading ? (
                <div className="flex items-center gap-1.5 px-2 py-4 text-[10px] text-muted-foreground/50">
                  <Loader2 className="size-3 animate-spin" />
                  读取词条
                </div>
              ) : filtered.length === 0 ? (
                <p className="px-2 py-4 text-[10.5px] text-muted-foreground/45">
                  暂无词条。新建一条，让角色在提到关键词时记起这段设定。
                </p>
              ) : (
                filtered.map((entry) => (
                  <button
                    key={entry.id}
                    type="button"
                    onClick={() => setDraft(toDraft(entry))}
                    className={cn(
                      'flex w-full items-start gap-2 rounded-[2px] border px-2 py-1.5 text-left transition-colors',
                      draft.id === entry.id
                        ? 'border-gold/40 bg-gold/[0.06]'
                        : 'border-transparent hover:border-border/70',
                    )}
                  >
                    <span
                      className={cn(
                        'mt-0.5 flex size-4 shrink-0 items-center justify-center rounded-[2px] border',
                        entry.visibility === 'public'
                          ? 'border-jade/40 text-jade'
                          : 'border-cinnabar/40 text-cinnabar',
                      )}
                    >
                      {entry.visibility === 'public' ? (
                        <Globe2 className="size-2.5" />
                      ) : (
                        <ShieldAlert className="size-2.5" />
                      )}
                    </span>
                    <span className="min-w-0 flex-1">
                      <span className="flex items-center gap-1.5">
                        <span className="truncate text-[11.5px] text-foreground/85">
                          {entry.title}
                        </span>
                        <span className="shrink-0 font-mono text-[8.5px] text-muted-foreground/35">
                          P{entry.priority}
                        </span>
                      </span>
                      <span className="mt-0.5 flex flex-wrap gap-1">
                        {entry.keywords.slice(0, 4).map((keyword) => (
                          <span
                            key={keyword}
                            className="rounded-sm bg-white/[0.04] px-1 py-0 text-[8.5px] text-muted-foreground/55"
                          >
                            {keyword}
                          </span>
                        ))}
                      </span>
                      {!entry.enabled ? (
                        <span className="mt-0.5 block text-[8.5px] text-muted-foreground/40">
                          已禁用
                        </span>
                      ) : null}
                    </span>
                  </button>
                ))
              )}
            </div>
          </div>

          <div className="flex min-h-0 flex-col gap-2 overflow-y-auto pr-1">
            <div className="grid gap-2 md:grid-cols-2">
              <div className="space-y-1">
                <Label htmlFor="lore-title">标题</Label>
                <Input
                  id="lore-title"
                  value={draft.title}
                  onChange={(event) =>
                    setDraft({ ...draft, title: event.target.value })
                  }
                  className="h-8 text-[11.5px]"
                  placeholder="落日山脉"
                />
              </div>
              <div className="space-y-1">
                <Label>可见性</Label>
                <Select
                  value={draft.visibility}
                  onValueChange={(value) =>
                    setDraft({
                      ...draft,
                      visibility: value as LoreVisibility,
                    })
                  }
                >
                  <SelectTrigger className="h-8 text-[11.5px]">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="public">公共 · 角色可见</SelectItem>
                    <SelectItem value="referee_only">
                      仅裁判 · 绝不进入角色上下文
                    </SelectItem>
                  </SelectContent>
                </Select>
              </div>
            </div>

            <div className="space-y-1">
              <Label htmlFor="lore-keywords">关键词（换行或逗号分隔）</Label>
              <Textarea
                id="lore-keywords"
                value={draft.keywords}
                onChange={(event) =>
                  setDraft({ ...draft, keywords: event.target.value })
                }
                className="min-h-[54px] text-[11.5px]"
                placeholder="落日山脉&#10;赤雾"
              />
            </div>

            <div className="space-y-1">
              <Label htmlFor="lore-content">词条内容（≤4000 字）</Label>
              <Textarea
                id="lore-content"
                value={draft.content}
                onChange={(event) =>
                  setDraft({ ...draft, content: event.target.value })
                }
                className="min-h-[130px] text-[11.5px]"
                placeholder="山脉终年笼罩在赤色雾霭中，传说剑修在此埋剑。"
              />
              <p className="text-[9px] leading-relaxed text-muted-foreground/40">
                公共词条会经过与公开传闻同级的安检：不得包含隐藏真相、未公开机缘或他人内心。
              </p>
            </div>

            <div className="grid gap-2 md:grid-cols-3">
              <div className="space-y-1">
                <Label htmlFor="lore-priority">优先级</Label>
                <Input
                  id="lore-priority"
                  value={draft.priority}
                  onChange={(event) =>
                    setDraft({ ...draft, priority: event.target.value })
                  }
                  className="h-8 font-mono text-[11px]"
                  inputMode="numeric"
                />
              </div>
              <div className="space-y-1">
                <Label htmlFor="lore-tags">标签</Label>
                <Input
                  id="lore-tags"
                  value={draft.tags}
                  onChange={(event) =>
                    setDraft({ ...draft, tags: event.target.value })
                  }
                  className="h-8 text-[11px]"
                  placeholder="wuxia, place"
                />
              </div>
              <div className="flex items-end gap-2 pb-1">
                <Switch
                  checked={draft.enabled}
                  onCheckedChange={(value) =>
                    setDraft({ ...draft, enabled: value })
                  }
                />
                <span className="text-[10.5px] text-muted-foreground/60">
                  {draft.enabled ? '启用' : '禁用'}
                </span>
              </div>
            </div>

            <div className="flex items-center gap-2">
              <Button
                variant="gold"
                size="sm"
                onClick={() => void save()}
                disabled={saving}
              >
                {saving ? (
                  <Loader2 className="size-3 animate-spin" />
                ) : (
                  <Save className="size-3" />
                )}
                {draft.id ? '更新词条' : '新建词条'}
              </Button>
              {draft.id ? (
                <>
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => setDraft(EMPTY_DRAFT)}
                  >
                    取消编辑
                  </Button>
                  <Button
                    variant="ghost"
                    size="sm"
                    className="text-muted-foreground hover:text-foreground"
                    onClick={() =>
                      void toggle(
                        lorebook.entries.find(
                          (entry) => entry.id === draft.id,
                        ) as LoreEntry,
                        !draft.enabled,
                      )
                    }
                  >
                    {draft.enabled ? '禁用' : '启用'}
                  </Button>
                  <Button
                    variant="destructive"
                    size="sm"
                    onClick={() => setConfirmDelete(draft.id)}
                  >
                    <Trash2 className="size-3" />
                    删除
                  </Button>
                </>
              ) : null}
            </div>

            {confirmDelete ? (
              <div className="rounded-sm border border-cinnabar/40 bg-cinnabar/[0.06] px-3 py-2">
                <p className="text-[10.5px] text-muted-foreground/70">
                  确认删除词条 `{confirmDelete}`？该操作不可撤销。
                </p>
                <div className="mt-1.5 flex gap-2">
                  <Button
                    variant="destructive"
                    size="sm"
                    onClick={() => void remove(confirmDelete)}
                  >
                    确认删除
                  </Button>
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => setConfirmDelete(null)}
                  >
                    取消
                  </Button>
                </div>
              </div>
            ) : null}

            <Separator className="bg-border/50" />

            <div className="space-y-1.5">
              <div className="flex items-center gap-1.5 text-[9px] uppercase tracking-[0.2em] text-gold/60">
                <Wand2 className="size-3" />
                命中测试
              </div>
              <Textarea
                value={previewCorpus}
                onChange={(event) => setPreviewCorpus(event.target.value)}
                className="min-h-[58px] text-[11px]"
                placeholder="粘贴一段文本，查看会命中哪些词条"
              />
              <Button
                variant="outline"
                size="sm"
                onClick={() => void runPreview()}
                disabled={previewing}
              >
                {previewing ? (
                  <Loader2 className="size-3 animate-spin" />
                ) : (
                  <Eye className="size-3" />
                )}
                测试命中
              </Button>
              {preview ? (
                <div className="rounded-sm border border-border/60 bg-ink-900/40 p-2.5">
                  <div className="flex flex-wrap items-center gap-2 text-[9px] text-muted-foreground/50">
                    <span>命中 {preview.entries.length} 条</span>
                    <span>共 {preview.total_chars} 字符</span>
                    {preview.truncated ? (
                      <Badge variant="cinnabar" className="normal-case">
                        被预算截断
                      </Badge>
                    ) : null}
                  </div>
                  <div className="mt-1.5 space-y-1">
                    {preview.entries.map((entry) => (
                      <div
                        key={entry.id}
                        className="text-[10.5px] leading-relaxed text-muted-foreground/70"
                      >
                        <span className="text-jade/80">【{entry.title}】</span>
                        <span className="ml-1 text-muted-foreground/55">
                          {entry.content}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              ) : null}
            </div>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  )
}
