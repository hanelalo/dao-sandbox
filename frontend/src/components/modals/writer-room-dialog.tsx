import {
  BookMarked,
  BookOpen,
  Check,
  Copy,
  Download,
  FileEdit,
  Library,
  Loader2,
  PenLine,
  Save,
  Search,
  Sparkles,
  Square,
  Trash2,
} from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { toast } from 'sonner'
import { MarkdownReader } from '@/components/markdown-reader'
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
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Textarea } from '@/components/ui/textarea'
import { api, downloadBlob } from '@/lib/api'
import { formatDate, formatUsageBrief, sceneModeLabel } from '@/lib/format'
import { streamWriterRender } from '@/lib/sse'
import { cn } from '@/lib/utils'
import { useSandboxStore } from '@/store/sandbox-store'
import type { ChapterDetail, ChapterMeta, UsageSummary } from '@/types/api'

const STYLE_PRESETS: Array<{ label: string; instruction: string }> = [
  {
    label: '冷峻写实',
    instruction: '冷峻写实，注重动作细节与器物质感，忌空洞抒情与过度解释。',
  },
  {
    label: '古龙短句',
    instruction: '短句如刀，对话惜字如金，多留白与眼神压迫感，节奏凌厉。',
  },
  {
    label: '细密心理',
    instruction: '贴近 POV 角色心境，细腻刻画猜忌、试探与情绪暗涌。',
  },
  {
    label: '史诗群像',
    instruction: '笔触沉雄开阔，注重局势流转、因果宿命与场面调度。',
  },
]

function countClientWords(markdown: string): number {
  const cleaned = markdown
    .replace(/^```[^\n]*$|^~~~[^\n]*$/gm, '')
    .replace(/!?\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/`([^`]*)`/g, '$1')
    .replace(/^[ \t]{0,3}#{1,6}[ \t]+/gm, '')
    .replace(/^[ \t]{0,3}>[ \t]?/gm, '')
    .replace(/[*_~]+/g, '')
  const cjk = cleaned.match(/[\u4e00-\u9fff\u3400-\u4dbf]/g)?.length ?? 0
  const latin =
    cleaned.match(/[A-Za-z0-9]+(?:['’-][A-Za-z0-9]+)*/g)?.length ?? 0
  return cjk + latin
}

export function WriterRoomDialog() {
  const open = useSandboxStore((state) => state.writerOpen)
  const setWriterOpen = useSandboxStore((state) => state.setWriterOpen)
  const scenes = useSandboxStore((state) => state.scenes)
  const characters = useSandboxStore((state) => state.characters)
  const volumes = useSandboxStore((state) => state.volumes)
  const threads = useSandboxStore((state) => state.threads)

  const [leftTab, setLeftTab] = useState<'compose' | 'library'>('compose')
  const [selectedArcId, setSelectedArcId] = useState<string>('none')
  const [selectedPayoffThreadIds, setSelectedPayoffThreadIds] = useState<
    string[]
  >([])
  const [useArcSummary, setUseArcSummary] = useState(true)
  const [selectedSceneIds, setSelectedSceneIds] = useState<string[]>([])
  const [pov, setPov] = useState('omniscient')
  const [wordCount, setWordCount] = useState(1500)
  const [styleInstruction, setStyleInstruction] = useState('')
  const [previousChapterId, setPreviousChapterId] = useState<string>('none')

  const [chapters, setChapters] = useState<ChapterMeta[]>([])
  const [libraryLoading, setLibraryLoading] = useState(false)
  const [searchQuery, setSearchQuery] = useState('')
  const [exportSelectedIds, setExportSelectedIds] = useState<string[]>([])
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null)
  const [deletingId, setDeletingId] = useState<string | null>(null)

  const [activeChapter, setActiveChapter] = useState<ChapterDetail | null>(null)
  const [chapterLoading, setChapterLoading] = useState(false)
  const [lastRenderUsage, setLastRenderUsage] = useState<UsageSummary | null>(
    null,
  )

  const [viewMode, setViewMode] = useState<'read' | 'edit'>('read')
  const [draftTitle, setDraftTitle] = useState('')
  const [draftMarkdown, setDraftMarkdown] = useState('')
  const [saving, setSaving] = useState(false)
  const [exporting, setExporting] = useState(false)

  const [rendering, setRendering] = useState(false)
  const [streamTitle, setStreamTitle] = useState('')
  const [streamMarkdown, setStreamMarkdown] = useState('')
  const streamAbortRef = useRef<AbortController | null>(null)

  const characterNameById = useMemo(() => {
    const map = new Map<string, string>()
    for (const char of characters) {
      map.set(char.id, char.immutable_core.name)
    }
    return map
  }, [characters])

  const povBadgeLabel = useCallback(
    (povId: string) => {
      if (povId === 'omniscient') return '全知'
      return characterNameById.get(povId) ?? povId
    },
    [characterNameById],
  )

  const selectChapter = useCallback(async (chapterId: string) => {
    setChapterLoading(true)
    setConfirmDeleteId(null)
    try {
      const detail = await api.getChapter(chapterId)
      setActiveChapter(detail)
      setDraftTitle(detail.title)
      setDraftMarkdown(detail.markdown)
      setLastRenderUsage(null)
      setViewMode('read')
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '读取章节失败')
    } finally {
      setChapterLoading(false)
    }
  }, [])

  const loadChapters = useCallback(
    async (preferredId?: string | null) => {
      setLibraryLoading(true)
      try {
        const list = await api.listChapters('asc')
        setChapters(list)
        setExportSelectedIds((current) =>
          current.filter((id) => list.some((item) => item.chapter_id === id)),
        )
        const targetId =
          preferredId && list.some((item) => item.chapter_id === preferredId)
            ? preferredId
            : list[list.length - 1]?.chapter_id ?? null
        if (targetId) {
          await selectChapter(targetId)
        } else {
          setActiveChapter(null)
          setDraftTitle('')
          setDraftMarkdown('')
        }
      } catch (error) {
        toast.error(error instanceof Error ? error.message : '读取章节库失败')
      } finally {
        setLibraryLoading(false)
      }
    },
    [selectChapter],
  )

  useEffect(() => {
    if (!open) {
      streamAbortRef.current?.abort()
      streamAbortRef.current = null
      return
    }
    const settled = useSandboxStore
      .getState()
      .scenes.filter(
        (scene) => scene.status === 'SETTLED' && scene.events.length > 0,
      )
      .map((scene) => scene.scene_id)
    setSelectedSceneIds(settled)
    setSelectedArcId('none')
    setSelectedPayoffThreadIds([])
    setUseArcSummary(true)
    setPov('omniscient')
    setWordCount(1500)
    setConfirmDeleteId(null)
    void loadChapters(activeChapter?.chapter_id ?? null)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open])

  // 作家室只接受已结算且有日志的场景；进行中场景在后端必然 422。
  const settledScenes = scenes.filter(
    (scene) => scene.status === 'SETTLED' && scene.events.length > 0,
  )
  const activeSceneCount = scenes.filter(
    (scene) => scene.status === 'ACTIVE' || scene.status === 'SUSPENDED',
  ).length

  const selectedParticipants = new Set<string>()
  for (const scene of settledScenes) {
    if (!selectedSceneIds.includes(scene.scene_id)) continue
    for (const id of scene.participants) selectedParticipants.add(id)
  }
  const povCharacters = characters.filter((character) =>
    selectedParticipants.has(character.id),
  )

  useEffect(() => {
    if (pov === 'omniscient') return
    const allowed = useSandboxStore
      .getState()
      .scenes.some(
        (scene) =>
          scene.status === 'SETTLED' &&
          scene.events.length > 0 &&
          selectedSceneIds.includes(scene.scene_id) &&
          scene.participants.includes(pov),
      )
    if (!allowed) setPov('omniscient')
  }, [pov, selectedSceneIds])

  const isDirty = Boolean(
    activeChapter &&
      (draftTitle.trim() !== activeChapter.title ||
        draftMarkdown !== activeChapter.markdown),
  )

  const arcTitleById = useMemo(() => {
    const map = new Map<string, string>()
    for (const vol of volumes) {
      for (const arc of vol.arcs) {
        map.set(arc.id, `${vol.title} · ${arc.title}`)
      }
    }
    return map
  }, [volumes])

  const filteredChapters = useMemo(() => {
    const query = searchQuery.trim().toLowerCase()
    if (!query) return chapters
    return chapters.filter(
      (item) =>
        item.title.toLowerCase().includes(query) ||
        item.chapter_id.toLowerCase().includes(query) ||
        povBadgeLabel(item.pov_char_id).toLowerCase().includes(query) ||
        (item.arc_id && (arcTitleById.get(item.arc_id) ?? '').toLowerCase().includes(query)),
    )
  }, [arcTitleById, chapters, povBadgeLabel, searchQuery])

  const groupedChapters = useMemo(() => {
    if (volumes.length === 0) {
      return [{ key: '__all', label: '', items: filteredChapters }]
    }
    const groups: Array<{ key: string; label: string; items: ChapterMeta[] }> = []
    const assigned = new Set<string>()
    for (const vol of volumes) {
      for (const arc of vol.arcs) {
        const items = filteredChapters.filter((c) => c.arc_id === arc.id)
        if (items.length > 0) {
          groups.push({
            key: arc.id,
            label: `${vol.title} › ${arc.title}`,
            items,
          })
          for (const item of items) assigned.add(item.chapter_id)
        }
      }
    }
    const ungrouped = filteredChapters.filter(
      (c) => !assigned.has(c.chapter_id),
    )
    if (ungrouped.length > 0) {
      groups.push({
        key: '__ungrouped',
        label: '未归属弧线章节',
        items: ungrouped,
      })
    }
    return groups
  }, [filteredChapters, volumes])

  const openThreads = useMemo(
    () =>
      threads.filter(
        (thr) =>
          (thr.status === 'planted' || thr.status === 'hinted') &&
          (selectedArcId === 'none' ||
            !thr.arc_id ||
            thr.arc_id === selectedArcId),
      ),
    [selectedArcId, threads],
  )

  const handleArcChange = (nextArcId: string) => {
    setSelectedArcId(nextArcId)
    if (nextArcId === 'none') return
    const targetArc = volumes
      .flatMap((v) => v.arcs)
      .find((a) => a.id === nextArcId)
    if (!targetArc) return
    const arcSettled = targetArc.scene_ids.filter((sid) =>
      settledScenes.some((sc) => sc.scene_id === sid),
    )
    if (arcSettled.length > 0) {
      setSelectedSceneIds(arcSettled)
    }
  }

  const togglePayoffThread = (threadId: string) => {
    setSelectedPayoffThreadIds((prev) =>
      prev.includes(threadId)
        ? prev.filter((id) => id !== threadId)
        : [...prev, threadId],
    )
  }

  const toggleScene = (sceneId: string) => {
    setSelectedSceneIds((current) =>
      current.includes(sceneId)
        ? current.filter((item) => item !== sceneId)
        : [...current, sceneId],
    )
  }

  const toggleExportSelection = (chapterId: string) => {
    setExportSelectedIds((current) =>
      current.includes(chapterId)
        ? current.filter((item) => item !== chapterId)
        : [...current, chapterId],
    )
  }

  const handleSelectChapter = (chapterId: string) => {
    if (rendering || saving || deletingId) return
    if (activeChapter?.chapter_id === chapterId) return
    if (isDirty) {
      toast.info('当前章节有未保存修改，请先保存或还原后再切换')
      return
    }
    void selectChapter(chapterId)
  }

  const startStreamRender = async () => {
    if (selectedSceneIds.length === 0) {
      toast.error('至少选择一个已完成场景')
      return
    }
    if (wordCount < 200 || wordCount > 20000) {
      toast.error('目标字数需在 200~20000 之间')
      return
    }
    if (isDirty) {
      toast.info('当前编辑尚未保存，请先保存修改后再生成新章节')
      return
    }

    const controller = new AbortController()
    streamAbortRef.current = controller
    setRendering(true)
    setStreamTitle('')
    setStreamMarkdown('')

    let streamFailed = false
    try {
      await streamWriterRender(
        {
          scene_ids: selectedSceneIds,
          arc_id: selectedArcId !== 'none' ? selectedArcId : null,
          payoff_thread_ids: selectedPayoffThreadIds,
          use_arc_summary: useArcSummary,
          pov_char_id: pov,
          word_count: wordCount,
          style_instruction: styleInstruction.trim() || null,
          previous_chapter_id:
            previousChapterId !== 'none' ? previousChapterId : null,
        },
        {
          signal: controller.signal,
          onEvent: (event) => {
            if (event.name === 'writer_delta') {
              if (event.data.field === 'title') {
                setStreamTitle((prev) => prev + event.data.delta)
              } else {
                setStreamMarkdown((prev) => prev + event.data.delta)
              }
            } else if (event.name === 'writer_done') {
              const payload = event.data
              const meta: ChapterMeta = payload.chapter ?? {
                chapter_id: payload.chapter_id,
                title: payload.title,
                scene_ids: selectedSceneIds,
                pov_char_id: pov,
                style_instruction: styleInstruction.trim(),
                previous_chapter_id:
                  previousChapterId !== 'none' ? previousChapterId : null,
                word_count: countClientWords(payload.markdown),
                created_at: new Date().toISOString(),
                updated_at: new Date().toISOString(),
              }
              const detail: ChapterDetail = {
                ...meta,
                markdown: payload.markdown,
              }
              setChapters((current) => [
                ...current.filter((item) => item.chapter_id !== meta.chapter_id),
                meta,
              ])
              setActiveChapter(detail)
              setDraftTitle(detail.title)
              setDraftMarkdown(detail.markdown)
              setLastRenderUsage(payload.usage ?? null)
              setPreviousChapterId(meta.chapter_id)
              setViewMode('read')
              setStreamTitle('')
              setStreamMarkdown('')
              toast.success(`《${payload.title}》已落盘入库`)
            } else if (event.name === 'error') {
              streamFailed = true
              setStreamTitle('')
              setStreamMarkdown('')
              toast.error(event.data.message)
            }
          },
        },
      )
    } catch (error) {
      if ((error as Error)?.name === 'AbortError') {
        setStreamTitle('')
        setStreamMarkdown('')
        toast.info('已中止流式成文')
      } else if (!streamFailed) {
        setStreamTitle('')
        setStreamMarkdown('')
        toast.error(error instanceof Error ? error.message : '成文失败')
      }
    } finally {
      if (streamAbortRef.current === controller) {
        streamAbortRef.current = null
      }
      setRendering(false)
    }
  }

  const saveEdit = useCallback(async () => {
    if (!activeChapter || saving) return
    const nextTitle = draftTitle.trim()
    if (!nextTitle) {
      toast.error('章节标题不能为空')
      return
    }
    if (!draftMarkdown.trim()) {
      toast.error('章节正文不能为空')
      return
    }
    setSaving(true)
    try {
      const updated = await api.updateChapter(activeChapter.chapter_id, {
        title: nextTitle,
        markdown: draftMarkdown,
      })
      setActiveChapter(updated)
      setDraftTitle(updated.title)
      setDraftMarkdown(updated.markdown)
      setChapters((current) =>
        current.map((item) =>
          item.chapter_id === updated.chapter_id
            ? {
                chapter_id: updated.chapter_id,
                title: updated.title,
                scene_ids: updated.scene_ids,
                pov_char_id: updated.pov_char_id,
                style_instruction: updated.style_instruction,
                previous_chapter_id: updated.previous_chapter_id,
                word_count: updated.word_count,
                created_at: updated.created_at,
                updated_at: updated.updated_at,
              }
            : item,
        ),
      )
      toast.success('章节精修已保存')
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '保存失败')
    } finally {
      setSaving(false)
    }
  }, [activeChapter, draftMarkdown, draftTitle, saving])

  const handleDeleteChapter = async (chapterId: string) => {
    if (deletingId || rendering || saving) return
    setDeletingId(chapterId)
    try {
      await api.deleteChapter(chapterId)
      const nextList = chapters.filter((item) => item.chapter_id !== chapterId)
      setChapters(nextList)
      setExportSelectedIds((current) =>
        current.filter((item) => item !== chapterId),
      )
      if (previousChapterId === chapterId) {
        setPreviousChapterId('none')
      }
      setConfirmDeleteId(null)
      toast.success('章节已删除（可在时光机恢复）')
      if (activeChapter?.chapter_id === chapterId) {
        const fallback = nextList[nextList.length - 1]?.chapter_id
        if (fallback) {
          await selectChapter(fallback)
        } else {
          setActiveChapter(null)
          setDraftTitle('')
          setDraftMarkdown('')
        }
      }
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '删除章节失败')
    } finally {
      setDeletingId(null)
    }
  }

  const copyMarkdown = async () => {
    const content = rendering ? streamMarkdown : draftMarkdown
    if (!content) return
    try {
      await navigator.clipboard.writeText(content)
      toast.success('正文已复制到剪贴板')
    } catch {
      toast.error('剪贴板不可用，请手动选中复制')
    }
  }

  const exportSingle = async () => {
    if (!activeChapter || exporting) return
    setExporting(true)
    try {
      const blob = await api.exportChapters([activeChapter.chapter_id])
      downloadBlob(blob, `${activeChapter.title || activeChapter.chapter_id}.md`)
      toast.success('单章 Markdown 已导出')
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '导出失败')
    } finally {
      setExporting(false)
    }
  }

  const exportCollection = async () => {
    if (chapters.length === 0 || exporting) return
    setExporting(true)
    try {
      const targetIds =
        exportSelectedIds.length > 0 ? exportSelectedIds : undefined
      const blob = await api.exportChapters(targetIds)
      const label = targetIds ? `选定${targetIds.length}章_合集.md` : '全书合集.md'
      downloadBlob(blob, label)
      toast.success('合集 Markdown 已导出')
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '合集导出失败')
    } finally {
      setExporting(false)
    }
  }

  const liveWordCount = useMemo(
    () => countClientWords(rendering ? streamMarkdown : draftMarkdown),
    [draftMarkdown, rendering, streamMarkdown],
  )

  return (
    <Dialog open={open} onOpenChange={setWriterOpen}>
      <DialogContent className="max-w-6xl p-0">
        <div className="border-b border-border/70 px-6 pb-4 pt-5">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <span className="seal size-7 text-[10px] leading-none">文</span>
              离线作家室 · 章节库
            </DialogTitle>
            <DialogDescription>
              支持多场景选材、文风控制、跨章限知衔接与流式落笔，成文自动写入本地章节库并支持在线精修与合集导出。
            </DialogDescription>
          </DialogHeader>
        </div>

        <div className="grid h-[76vh] min-h-[520px] grid-cols-1 md:grid-cols-[340px_1fr]">
          {/* 左侧：新建章节 / 章节库 */}
          <div className="flex min-h-0 flex-col border-b border-border/70 md:border-b-0 md:border-r">
            <Tabs
              value={leftTab}
              onValueChange={(value) =>
                setLeftTab(value as 'compose' | 'library')
              }
              className="flex min-h-0 flex-1 flex-col"
            >
              <div className="border-b border-border/60 px-3 py-2">
                <TabsList className="grid w-full grid-cols-2">
                  <TabsTrigger value="compose" className="gap-1.5 text-[11px]">
                    <PenLine className="size-3" />
                    新建章节
                  </TabsTrigger>
                  <TabsTrigger value="library" className="gap-1.5 text-[11px]">
                    <Library className="size-3" />
                    章节库 ({chapters.length})
                  </TabsTrigger>
                </TabsList>
              </div>

              <TabsContent
                value="compose"
                className="mt-0 flex min-h-0 flex-1 flex-col"
              >
                <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-4">
                  {volumes.some((v) => v.arcs.length > 0) ? (
                    <div className="space-y-1.5">
                      <Label>按故事弧线成书（可选）</Label>
                      <Select
                        value={selectedArcId}
                        onValueChange={handleArcChange}
                        disabled={rendering}
                      >
                        <SelectTrigger className="h-8 text-[11px]">
                          <SelectValue placeholder="自由选择场景" />
                        </SelectTrigger>
                        <SelectContent>
                          <SelectItem value="none">自由选择场景</SelectItem>
                          {volumes.flatMap((vol) =>
                            vol.arcs.map((arc) => (
                              <SelectItem key={arc.id} value={arc.id}>
                                {vol.title} › {arc.title}（{arc.scene_ids.length}场）
                              </SelectItem>
                            )),
                          )}
                        </SelectContent>
                      </Select>
                      {selectedArcId !== 'none' ? (
                        <div className="flex items-center justify-between pt-0.5 text-[10px] text-muted-foreground">
                          <span>注入该弧线阶段摘要</span>
                          <Switch
                            checked={useArcSummary}
                            onCheckedChange={setUseArcSummary}
                            disabled={rendering}
                          />
                        </div>
                      ) : null}
                    </div>
                  ) : null}

                  <div>
                    <div className="mb-2 flex items-center justify-between">
                      <Label>选择场景</Label>
                      <button
                        type="button"
                        onClick={() =>
                          setSelectedSceneIds(
                            settledScenes.map((scene) => scene.scene_id),
                          )
                        }
                        className="text-[9.5px] tracking-wide text-gold/60 hover:text-gold"
                      >
                        全选已完成
                      </button>
                    </div>
                    {settledScenes.length === 0 ? (
                      <p className="rounded-sm border border-dashed border-border/60 px-3 py-4 text-[10.5px] leading-relaxed text-muted-foreground/85">
                        还没有已结算的场景日志。先完成一场戏并喊卡结算，再进行成文。
                      </p>
                    ) : (
                      <div className="space-y-1.5">
                        {settledScenes.map((scene) => {
                          const active = selectedSceneIds.includes(
                            scene.scene_id,
                          )
                          return (
                            <button
                              key={scene.scene_id}
                              type="button"
                              disabled={rendering}
                              onClick={() => toggleScene(scene.scene_id)}
                              className={cn(
                                'flex w-full items-start gap-2 rounded-sm border px-2.5 py-2 text-left transition-colors disabled:opacity-60',
                                active
                                  ? 'border-gold/40 bg-gold/[0.06]'
                                  : 'border-border/60 hover:border-border',
                              )}
                            >
                              <span
                                className={cn(
                                  'mt-0.5 flex size-3.5 shrink-0 items-center justify-center rounded-[2px] border',
                                  active
                                    ? 'border-gold bg-gold text-primary-foreground'
                                    : 'border-border',
                                )}
                              >
                                {active ? <Check className="size-2.5" /> : null}
                              </span>
                              <span className="min-w-0">
                                <span className="block truncate text-[12px] text-foreground/85">
                                  {scene.location}
                                </span>
                                <span className="mt-0.5 flex items-center gap-1.5 text-[9px] tracking-wide text-muted-foreground/85">
                                  {sceneModeLabel(scene.mode)} ·{' '}
                                  {scene.events.length} 轮
                                  <Badge
                                    variant="jade"
                                    className="px-1 py-0 text-[8px] normal-case"
                                  >
                                    已结算
                                  </Badge>
                                </span>
                              </span>
                            </button>
                          )
                        })}
                      </div>
                    )}
                    {activeSceneCount > 0 ? (
                      <p className="mt-1.5 text-[9px] leading-relaxed text-muted-foreground/85">
                        另有 {activeSceneCount} 场进行中；喊卡结算后才能进入作家室。
                      </p>
                    ) : null}
                  </div>

                  <Separator className="bg-border/60" />

                  <div className="grid grid-cols-2 gap-2.5">
                    <div className="space-y-1.5">
                      <Label>叙事 POV</Label>
                      <Select
                        value={pov}
                        onValueChange={setPov}
                        disabled={rendering}
                      >
                        <SelectTrigger className="h-8 text-[11px]">
                          <SelectValue />
                        </SelectTrigger>
                        <SelectContent>
                          <SelectItem value="omniscient">
                            上帝视角 · 全知
                          </SelectItem>
                          {povCharacters.map((character) => (
                            <SelectItem key={character.id} value={character.id}>
                              {character.immutable_core.name} · 限知
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                    </div>

                    <div className="space-y-1.5">
                      <Label htmlFor="word-count">目标字数</Label>
                      <Input
                        id="word-count"
                        type="number"
                        min={200}
                        max={20000}
                        step={100}
                        disabled={rendering}
                        value={wordCount}
                        onChange={(event) =>
                          setWordCount(
                            Math.round(Number(event.target.value) || 0),
                          )
                        }
                        className="h-8 font-mono text-[12px]"
                      />
                    </div>
                  </div>

                  <div className="space-y-1.5">
                    <div className="flex items-center justify-between">
                      <Label htmlFor="style-instruction">文风与节奏指令</Label>
                      {styleInstruction ? (
                        <button
                          type="button"
                          onClick={() => setStyleInstruction('')}
                          className="text-[9.5px] text-muted-foreground/85 hover:text-foreground"
                        >
                          清空
                        </button>
                      ) : null}
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      {STYLE_PRESETS.map((preset) => {
                        const selected =
                          styleInstruction.trim() === preset.instruction
                        return (
                          <button
                            key={preset.label}
                            type="button"
                            disabled={rendering}
                            onClick={() =>
                              setStyleInstruction(
                                selected ? '' : preset.instruction,
                              )
                            }
                            className={cn(
                              'rounded-sm border px-2 py-0.5 text-[10px] transition-colors',
                              selected
                                ? 'border-gold/55 bg-gold/15 text-gold'
                                : 'border-border/70 text-muted-foreground hover:border-gold/30 hover:text-foreground',
                            )}
                          >
                            {preset.label}
                          </button>
                        )
                      })}
                    </div>
                    <Textarea
                      id="style-instruction"
                      rows={2}
                      maxLength={500}
                      disabled={rendering}
                      placeholder="可选：补充文风、节奏或镜头感要求（将经过严格信息隔离校验）"
                      value={styleInstruction}
                      onChange={(event) =>
                        setStyleInstruction(event.target.value)
                      }
                      className="min-h-[58px] text-[11.5px]"
                    />
                  </div>

                  <div className="space-y-1.5">
                    <Label>跨章衔接（可选）</Label>
                    <Select
                      value={previousChapterId}
                      onValueChange={setPreviousChapterId}
                      disabled={rendering || chapters.length === 0}
                    >
                      <SelectTrigger className="h-8 text-[11px]">
                        <SelectValue placeholder="不衔接上一章" />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="none">不衔接上一章</SelectItem>
                        {chapters.map((item) => (
                          <SelectItem
                            key={item.chapter_id}
                            value={item.chapter_id}
                          >
                            {item.title}（{povBadgeLabel(item.pov_char_id)}）
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                    <p className="text-[9px] leading-relaxed text-muted-foreground/85">
                      自动截取上一章末尾 600 字；若限知 POV 检测到秘密或他人内心会被安全拦截。
                    </p>
                  </div>

                  {openThreads.length > 0 ? (
                    <div className="space-y-1.5">
                      <Label>可提示 / 回收伏笔（{selectedPayoffThreadIds.length}）</Label>
                      <div className="max-h-28 space-y-1 overflow-y-auto rounded-sm border border-border/60 p-1.5">
                        {openThreads.map((thr) => {
                          const checked = selectedPayoffThreadIds.includes(
                            thr.id,
                          )
                          return (
                            <button
                              key={thr.id}
                              type="button"
                              disabled={rendering}
                              onClick={() => togglePayoffThread(thr.id)}
                              className={cn(
                                'flex w-full items-center gap-2 rounded-sm px-2 py-1 text-left text-[10.5px] transition-colors',
                                checked
                                  ? 'bg-gold/10 text-gold'
                                  : 'text-muted-foreground hover:bg-accent/60',
                              )}
                            >
                              <span
                                className={cn(
                                  'flex size-3 shrink-0 items-center justify-center rounded-[2px] border',
                                  checked
                                    ? 'border-gold bg-gold text-primary-foreground'
                                    : 'border-border',
                                )}
                              >
                                {checked ? <Check className="size-2" /> : null}
                              </span>
                              <span className="min-w-0 flex-1 truncate">
                                {thr.title}
                              </span>
                              <span className="text-[9px] opacity-60">
                                {thr.status}
                              </span>
                            </button>
                          )
                        })}
                      </div>
                    </div>
                  ) : null}
                </div>

                <div className="border-t border-border/60 p-3">
                  {rendering ? (
                    <div className="flex gap-2">
                      <Button
                        variant="gold"
                        className="flex-1"
                        disabled
                      >
                        <Loader2 className="size-3.5 animate-spin" />
                        正在流式落笔……
                      </Button>
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => streamAbortRef.current?.abort()}
                        title="中止生成"
                      >
                        <Square className="size-3.5" />
                      </Button>
                    </div>
                  ) : (
                    <Button
                      variant="gold"
                      className="w-full"
                      onClick={() => void startStreamRender()}
                      disabled={selectedSceneIds.length === 0 || saving}
                    >
                      <PenLine className="size-3.5" />
                      开始流式成文
                    </Button>
                  )}
                </div>
              </TabsContent>

              <TabsContent
                value="library"
                className="mt-0 flex min-h-0 flex-1 flex-col"
              >
                <div className="space-y-2 border-b border-border/60 p-3">
                  <div className="relative">
                    <Search className="pointer-events-none absolute left-2.5 top-2 size-3.5 text-muted-foreground/85" />
                    <Input
                      value={searchQuery}
                      onChange={(event) => setSearchQuery(event.target.value)}
                      placeholder="搜索章节标题、POV 或 ID……"
                      className="h-7.5 pl-8 text-[11px]"
                    />
                  </div>
                  <div className="flex items-center justify-between text-[10px] text-muted-foreground">
                    <span>
                      {exportSelectedIds.length > 0
                        ? `已选 ${exportSelectedIds.length} 章`
                        : `共 ${chapters.length} 章`}
                    </span>
                    <div className="flex items-center gap-2">
                      {exportSelectedIds.length > 0 ? (
                        <button
                          type="button"
                          onClick={() => setExportSelectedIds([])}
                          className="hover:text-foreground"
                        >
                          取消勾选
                        </button>
                      ) : null}
                      <Button
                        variant="outline"
                        size="sm"
                        className="h-6.5 px-2 text-[10px]"
                        disabled={chapters.length === 0 || exporting}
                        onClick={() => void exportCollection()}
                      >
                        {exporting ? (
                          <Loader2 className="size-3 animate-spin" />
                        ) : (
                          <Download className="size-3" />
                        )}
                        {exportSelectedIds.length > 0
                          ? '导出选中合集'
                          : '导出全部 .md'}
                      </Button>
                    </div>
                  </div>
                </div>

                <div className="min-h-0 flex-1 space-y-1.5 overflow-y-auto p-3">
                  {libraryLoading ? (
                    <div className="flex items-center justify-center py-10 text-muted-foreground/85">
                      <Loader2 className="size-4 animate-spin" />
                    </div>
                  ) : filteredChapters.length === 0 ? (
                    <p className="rounded-sm border border-dashed border-border/60 px-3 py-6 text-center text-[11px] text-muted-foreground/85">
                      {chapters.length === 0
                        ? '章节库暂无章节，切到「新建章节」落笔第一回。'
                        : '没有匹配的章节。'}
                    </p>
                  ) : (
                    <div className="space-y-3">
                      {groupedChapters.map((group) => (
                        <div key={group.key} className="space-y-1.5">
                          {group.label ? (
                            <div className="px-1 text-[10px] font-medium tracking-wide text-gold/75">
                              {group.label}（{group.items.length}）
                            </div>
                          ) : null}
                          {group.items.map((item) => {
                            const isActive =
                              activeChapter?.chapter_id === item.chapter_id
                            const checked = exportSelectedIds.includes(
                              item.chapter_id,
                            )
                            const confirmingDelete =
                              confirmDeleteId === item.chapter_id
                            return (
                              <div
                                key={item.chapter_id}
                                className={cn(
                                  'rounded-sm border p-2.5 transition-colors',
                                  isActive
                                    ? 'border-gold/45 bg-gold/[0.06]'
                                    : 'border-border/60 hover:border-border',
                                )}
                              >
                                <div className="flex items-start gap-2">
                                  <button
                                    type="button"
                                    onClick={() =>
                                      toggleExportSelection(item.chapter_id)
                                    }
                                    title="勾选导出合集"
                                    className={cn(
                                      'mt-0.5 flex size-3.5 shrink-0 items-center justify-center rounded-[2px] border',
                                      checked
                                        ? 'border-gold bg-gold text-primary-foreground'
                                        : 'border-border hover:border-gold/50',
                                    )}
                                  >
                                    {checked ? <Check className="size-2.5" /> : null}
                                  </button>
                                  <button
                                    type="button"
                                    onClick={() =>
                                      handleSelectChapter(item.chapter_id)
                                    }
                                    className="min-w-0 flex-1 text-left"
                                  >
                                    <div className="truncate text-[12px] font-medium text-foreground/90">
                                      {item.title}
                                    </div>
                                    <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[9.5px] text-muted-foreground/85">
                                      <Badge
                                        variant="outline"
                                        className="px-1 py-0 text-[8.5px]"
                                      >
                                        {povBadgeLabel(item.pov_char_id)}
                                      </Badge>
                                      {item.arc_id && arcTitleById.has(item.arc_id) ? (
                                        <Badge
                                          variant="secondary"
                                          className="max-w-[140px] truncate px-1 py-0 text-[8.5px]"
                                        >
                                          {arcTitleById.get(item.arc_id)}
                                        </Badge>
                                      ) : null}
                                      <span className="font-mono">
                                        {item.word_count} 字
                                      </span>
                                      <span>· {formatDate(item.updated_at)}</span>
                                    </div>
                                  </button>
                                  <button
                                    type="button"
                                    disabled={rendering || saving || deletingId !== null}
                                    onClick={() =>
                                      setConfirmDeleteId(
                                        confirmingDelete ? null : item.chapter_id,
                                      )
                                    }
                                    title="删除章节"
                                    className="rounded p-1 text-muted-foreground/85 hover:text-crimson disabled:opacity-40"
                                  >
                                    <Trash2 className="size-3.5" />
                                  </button>
                                </div>

                                {confirmingDelete ? (
                                  <div className="mt-2 flex items-center justify-between border-t border-border/50 pt-2 text-[10px]">
                                    <span className="text-crimson">
                                      确认删除此章？
                                    </span>
                                    <div className="flex gap-1.5">
                                      <Button
                                        variant="ghost"
                                        size="sm"
                                        className="h-6 px-2 text-[10px]"
                                        onClick={() => setConfirmDeleteId(null)}
                                      >
                                        取消
                                      </Button>
                                      <Button
                                        variant="destructive"
                                        size="sm"
                                        className="h-6 px-2 text-[10px]"
                                        disabled={deletingId === item.chapter_id}
                                        onClick={() =>
                                          void handleDeleteChapter(item.chapter_id)
                                        }
                                      >
                                        {deletingId === item.chapter_id
                                          ? '删除中'
                                          : '确认删除'}
                                      </Button>
                                    </div>
                                  </div>
                                ) : null}
                              </div>
                            )
                          })}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </TabsContent>
            </Tabs>
          </div>

          {/* 右侧：排版阅读 / Markdown 编辑 / 流式预览 */}
          <div className="flex min-h-0 flex-col bg-ink-900/40">
            <div className="flex min-h-11 shrink-0 flex-wrap items-center justify-between gap-2 border-b border-border/60 px-4 py-1.5">
              <div className="flex items-center gap-2 text-[10px] tracking-wider text-muted-foreground">
                <BookMarked className="size-3.5 text-gold/70" />
                {rendering ? (
                  <span className="text-gold">正在流式成文……</span>
                ) : activeChapter ? (
                  <>
                    <span className="font-mono">{activeChapter.chapter_id}</span>
                    <Badge variant="outline" className="px-1.5 py-0 text-[9px]">
                      {povBadgeLabel(activeChapter.pov_char_id)}
                    </Badge>
                    <span className="font-mono text-muted-foreground/85">
                      {liveWordCount} 字
                    </span>
                    {isDirty ? (
                      <Badge variant="default" className="px-1.5 py-0 text-[9px]">
                        未保存
                      </Badge>
                    ) : null}
                  </>
                ) : (
                  <span>章节工作区</span>
                )}
              </div>

              {rendering ? (
                <div className="flex items-center gap-2">
                  <span className="font-mono text-[9.5px] text-muted-foreground/85">
                    {liveWordCount} 字
                  </span>
                  <Button
                    variant="ghost"
                    size="icon-sm"
                    onClick={() => void copyMarkdown()}
                    title="复制当前草稿"
                  >
                    <Copy className="size-3.5" />
                  </Button>
                </div>
              ) : activeChapter ? (
                <div className="flex items-center gap-1.5">
                  <div className="mr-1 flex rounded-sm border border-border/70 bg-ink-950/60 p-0.5">
                    <button
                      type="button"
                      onClick={() => setViewMode('read')}
                      className={cn(
                        'flex items-center gap-1 rounded-[2px] px-2 py-0.5 text-[10.5px] transition-colors',
                        viewMode === 'read'
                          ? 'bg-gold/15 text-gold'
                          : 'text-muted-foreground hover:text-foreground',
                      )}
                    >
                      <BookOpen className="size-3" />
                      排版阅读
                    </button>
                    <button
                      type="button"
                      onClick={() => setViewMode('edit')}
                      className={cn(
                        'flex items-center gap-1 rounded-[2px] px-2 py-0.5 text-[10.5px] transition-colors',
                        viewMode === 'edit'
                          ? 'bg-gold/15 text-gold'
                          : 'text-muted-foreground hover:text-foreground',
                      )}
                    >
                      <FileEdit className="size-3" />
                      Markdown 编辑
                    </button>
                  </div>

                  <Button
                    variant={isDirty ? 'gold' : 'outline'}
                    size="sm"
                    className="h-7 px-2.5 text-[10.5px]"
                    disabled={!isDirty || saving}
                    onClick={() => void saveEdit()}
                  >
                    {saving ? (
                      <Loader2 className="size-3 animate-spin" />
                    ) : (
                      <Save className="size-3" />
                    )}
                    保存修改
                  </Button>

                  <Button
                    variant="ghost"
                    size="icon-sm"
                    onClick={() => void copyMarkdown()}
                    title="复制 Markdown"
                  >
                    <Copy className="size-3.5" />
                  </Button>
                  <Button
                    variant="ghost"
                    size="icon-sm"
                    disabled={exporting}
                    onClick={() => void exportSingle()}
                    title="导出本章 .md"
                  >
                    <Download className="size-3.5" />
                  </Button>
                </div>
              ) : null}
            </div>

            <div className="min-h-0 flex-1 overflow-y-auto p-5">
              {rendering ? (
                <div className="mx-auto max-w-2xl">
                  <div className="flex items-center gap-2 text-[9.5px] tracking-[0.18em] text-gold/70">
                    <Sparkles className="size-3 animate-pulse" />
                    AI 正在逐字落笔（未通过安检前不会落盘）
                  </div>
                  <h3 className="mt-2 border-b border-border/50 pb-3 font-display text-2xl tracking-[0.08em] text-foreground">
                    {streamTitle || '拟题中……'}
                  </h3>
                  <div className="mt-4">
                    <MarkdownReader
                      markdown={streamMarkdown || '墨色铺展中……'}
                    />
                  </div>
                </div>
              ) : chapterLoading ? (
                <div className="flex h-full items-center justify-center text-muted-foreground/85">
                  <Loader2 className="size-5 animate-spin" />
                </div>
              ) : activeChapter ? (
                viewMode === 'read' ? (
                  <div className="mx-auto max-w-2xl">
                    <div className="flex flex-wrap items-center gap-2 text-[9.5px] tracking-[0.15em] text-gold/60">
                      <Sparkles className="size-3" />
                      <span>{activeChapter.chapter_id}</span>
                      <span>· 更新于 {formatDate(activeChapter.updated_at)}</span>
                      {activeChapter.previous_chapter_id ? (
                        <span>
                          · 承接 {activeChapter.previous_chapter_id}
                        </span>
                      ) : null}
                    </div>
                    {lastRenderUsage ? (
                      <p className="mt-1.5 font-mono text-[9.5px] text-gold/60">
                        本次成文 {formatUsageBrief(lastRenderUsage)}
                      </p>
                    ) : null}
                    {activeChapter.style_instruction ? (
                      <p className="mt-1.5 text-[10.5px] text-muted-foreground/85">
                        文风：{activeChapter.style_instruction}
                      </p>
                    ) : null}
                    <div className="mt-4">
                      <MarkdownReader markdown={draftMarkdown} />
                    </div>
                  </div>
                ) : (
                  <div className="mx-auto flex h-full max-w-3xl flex-col gap-3">
                    <div className="space-y-1">
                      <Label htmlFor="chapter-edit-title">章节标题</Label>
                      <Input
                        id="chapter-edit-title"
                        value={draftTitle}
                        maxLength={120}
                        onChange={(event) => setDraftTitle(event.target.value)}
                        onKeyDown={(event) => {
                          if (
                            (event.metaKey || event.ctrlKey) &&
                            event.key.toLowerCase() === 's'
                          ) {
                            event.preventDefault()
                            void saveEdit()
                          }
                        }}
                        className="h-9 font-display text-base tracking-wide"
                      />
                    </div>
                    <div className="flex min-h-0 flex-1 flex-col space-y-1">
                      <div className="flex items-center justify-between">
                        <Label htmlFor="chapter-edit-md">
                          Markdown 正文（支持 Ctrl/Cmd + S 保存）
                        </Label>
                        {isDirty ? (
                          <button
                            type="button"
                            onClick={() => {
                              setDraftTitle(activeChapter.title)
                              setDraftMarkdown(activeChapter.markdown)
                            }}
                            className="text-[10px] text-muted-foreground hover:text-foreground"
                          >
                            还原未保存修改
                          </button>
                        ) : null}
                      </div>
                      <Textarea
                        id="chapter-edit-md"
                        value={draftMarkdown}
                        onChange={(event) =>
                          setDraftMarkdown(event.target.value)
                        }
                        onKeyDown={(event) => {
                          if (
                            (event.metaKey || event.ctrlKey) &&
                            event.key.toLowerCase() === 's'
                          ) {
                            event.preventDefault()
                            void saveEdit()
                          }
                        }}
                        className="min-h-[320px] flex-1 resize-none font-mono text-[12.5px] leading-relaxed"
                      />
                    </div>
                  </div>
                )
              ) : (
                <div className="flex h-full flex-col items-center justify-center text-center">
                  <div className="relative flex size-16 items-center justify-center">
                    <span className="absolute inset-0 rounded-full border border-gold/15" />
                    <span className="absolute inset-2.5 rounded-full border border-gold/10" />
                    <BookMarked className="size-6 text-gold/30" />
                  </div>
                  <p className="mt-3 font-display text-[14px] tracking-[0.12em] text-muted-foreground/85">
                    纸已铺开，墨尚未落
                  </p>
                  <p className="mt-1 max-w-sm text-[10.5px] leading-relaxed text-muted-foreground/85">
                    在左侧选择已结算场景、POV 与文风指令后点击「开始流式成文」，或在「章节库」中浏览、精修与合集导出历史章节。
                  </p>
                </div>
              )}
            </div>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  )
}
