import {
  ArrowLeft,
  ArrowRight,
  BookOpenText,
  Loader2,
  Search,
  X,
} from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { MarkdownReader } from '@/components/markdown-reader'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { api } from '@/lib/api'
import { cn } from '@/lib/utils'
import { useSandboxStore } from '@/store/sandbox-store'
import type { TutorialDocDetail, TutorialDocMeta } from '@/types/api'

const GROUP_ORDER = ['总览', '入门篇', '进阶篇', '精通篇', '专家篇', '指南']

export function TutorialDialog() {
  const open = useSandboxStore((state) => state.tutorialOpen)
  const setOpen = useSandboxStore((state) => state.setTutorialOpen)
  const tutorialDocId = useSandboxStore((state) => state.tutorialDocId)
  const setTutorialDocId = useSandboxStore((state) => state.setTutorialDocId)

  const [docs, setDocs] = useState<TutorialDocMeta[]>([])
  const [listLoading, setListLoading] = useState(false)
  const [listError, setListError] = useState<string | null>(null)
  const [docLoading, setDocLoading] = useState(false)
  const [docError, setDocError] = useState<string | null>(null)
  const [activeDoc, setActiveDoc] = useState<TutorialDocDetail | null>(null)
  const [search, setSearch] = useState('')
  const [lightbox, setLightbox] = useState<{ src: string; alt: string } | null>(
    null,
  )

  const cacheRef = useRef<Map<string, TutorialDocDetail>>(new Map())
  const scrollRef = useRef<HTMLDivElement>(null)

  const loadDoc = useCallback(
    async (docId: string) => {
      const normalized = docId.replace(/^\.\//, '').replace(/\.md$/i, '')
      setTutorialDocId(normalized)
      const cached = cacheRef.current.get(normalized)
      if (cached) {
        setActiveDoc(cached)
        setDocError(null)
        scrollRef.current?.scrollTo({ top: 0 })
        return
      }
      setDocLoading(true)
      setDocError(null)
      try {
        const detail = await api.getTutorialDoc(normalized)
        cacheRef.current.set(detail.id, detail)
        setActiveDoc(detail)
        scrollRef.current?.scrollTo({ top: 0 })
      } catch (err) {
        setDocError(err instanceof Error ? err.message : '加载教程正文失败')
      } finally {
        setDocLoading(false)
      }
    },
    [setTutorialDocId],
  )

  useEffect(() => {
    if (!open) {
      setLightbox(null)
      return
    }
    let cancelled = false
    const bootstrap = async () => {
      let list = docs
      if (list.length === 0) {
        setListLoading(true)
        setListError(null)
        try {
          list = await api.listTutorialDocs()
          if (cancelled) return
          setDocs(list)
        } catch (err) {
          if (!cancelled) {
            setListError(
              err instanceof Error ? err.message : '加载教程目录失败',
            )
          }
          return
        } finally {
          if (!cancelled) setListLoading(false)
        }
      }
      const targetId = tutorialDocId ?? list[0]?.id
      if (targetId && (!activeDoc || activeDoc.id !== targetId)) {
        await loadDoc(targetId)
      }
    }
    void bootstrap()
    return () => {
      cancelled = true
    }
  }, [activeDoc, docs, loadDoc, open, tutorialDocId])

  const filteredDocs = useMemo(() => {
    const q = search.trim().toLowerCase()
    if (!q) return docs
    return docs.filter(
      (item) =>
        item.title.toLowerCase().includes(q) ||
        item.group.toLowerCase().includes(q) ||
        item.filename.toLowerCase().includes(q),
    )
  }, [docs, search])

  const groupedDocs = useMemo(() => {
    const buckets = new Map<string, TutorialDocMeta[]>()
    for (const item of filteredDocs) {
      const arr = buckets.get(item.group) ?? []
      arr.push(item)
      buckets.set(item.group, arr)
    }
    return GROUP_ORDER.filter((g) => buckets.has(g)).map((group) => ({
      group,
      items: buckets.get(group) ?? [],
    }))
  }, [filteredDocs])

  const resolveImageSrc = useCallback((src: string) => {
    if (src.startsWith('./images/')) {
      return api.tutorialImageUrl(src.slice('./images/'.length))
    }
    if (src.startsWith('images/')) {
      return api.tutorialImageUrl(src.slice('images/'.length))
    }
    return src
  }, [])

  const handleLinkClick = useCallback(
    (href: string) => {
      const cleaned = href.split('#')[0] ?? href
      if (cleaned.startsWith('./') || cleaned.endsWith('.md')) {
        void loadDoc(cleaned)
      }
    },
    [loadDoc],
  )

  const metaMap = useMemo(
    () => new Map(docs.map((item) => [item.id, item])),
    [docs],
  )
  const prevMeta = activeDoc?.prev_id ? metaMap.get(activeDoc.prev_id) : null
  const nextMeta = activeDoc?.next_id ? metaMap.get(activeDoc.next_id) : null

  return (
    <Dialog
      open={open}
      onOpenChange={(nextOpen) => {
        if (!nextOpen && lightbox) {
          setLightbox(null)
          return
        }
        setOpen(nextOpen)
      }}
    >
      <DialogContent className="flex h-[88vh] max-w-6xl flex-col gap-0 overflow-hidden p-0">
        <DialogHeader className="shrink-0 border-b border-border/70 px-6 py-4">
          <DialogTitle className="flex items-center gap-2.5">
            <span className="seal size-7 text-[11px] leading-none">典</span>
            天道沙盒 · 使用手册
          </DialogTitle>
          <DialogDescription>
            从环境安装到百人长篇大世界实战：内含全部实机截图与快捷键指南，随时可按 H 呼出。
          </DialogDescription>
        </DialogHeader>

        <div className="flex min-h-0 flex-1 flex-col md:flex-row">
          {/* 左侧目录栏 */}
          <aside className="flex shrink-0 flex-col border-b border-border/70 bg-ink-900/55 md:w-[270px] md:border-b-0 md:border-r">
            <div className="border-b border-border/60 p-3">
              <div className="relative">
                <Search className="pointer-events-none absolute left-2.5 top-2 size-3.5 text-muted-foreground/85" />
                <Input
                  value={search}
                  onChange={(event) => setSearch(event.target.value)}
                  placeholder="搜索章节或主题…"
                  className="h-8 pl-7 text-[11.5px]"
                />
              </div>
              {/* 窄屏快捷选章 */}
              <div className="mt-2 md:hidden">
                <select
                  value={activeDoc?.id ?? tutorialDocId ?? ''}
                  onChange={(event) => {
                    if (event.target.value) void loadDoc(event.target.value)
                  }}
                  className="h-8 w-full rounded-sm border border-input bg-ink-800 px-2 text-[11.5px]"
                >
                  {docs.map((item) => (
                    <option key={item.id} value={item.id}>
                      [{item.group}] {item.title}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div className="hidden min-h-0 flex-1 overflow-y-auto p-3 md:block">
              {listLoading ? (
                <div className="flex items-center justify-center gap-2 py-8 text-[12px] text-muted-foreground">
                  <Loader2 className="size-4 animate-spin" />
                  正在加载目录…
                </div>
              ) : listError ? (
                <div className="rounded-sm border border-cinnabar/40 bg-cinnabar/10 p-3 text-[11.5px] text-[hsl(var(--cinnabar-bright))]">
                  {listError}
                </div>
              ) : groupedDocs.length === 0 ? (
                <div className="py-8 text-center text-[12px] text-muted-foreground">
                  没有匹配的章节
                </div>
              ) : (
                <div className="space-y-4">
                  {groupedDocs.map(({ group, items }) => (
                    <div key={group} className="space-y-1">
                      <div className="px-2 text-[10px] font-medium uppercase tracking-[0.2em] text-gold/70">
                        {group}
                      </div>
                      {items.map((item) => {
                        const selected =
                          (activeDoc?.id ?? tutorialDocId) === item.id
                        return (
                          <button
                            key={item.id}
                            type="button"
                            onClick={() => void loadDoc(item.id)}
                            className={cn(
                              'flex w-full items-start gap-2 rounded-sm border px-2.5 py-2 text-left text-[12px] leading-snug transition-colors',
                              selected
                                ? 'border-gold/50 bg-gold/10 text-gold'
                                : 'border-transparent text-foreground/80 hover:border-border/70 hover:bg-accent/60',
                            )}
                          >
                            <BookOpenText className="mt-0.5 size-3.5 shrink-0 opacity-70" />
                            <span className="min-w-0 flex-1">{item.title}</span>
                          </button>
                        )
                      })}
                    </div>
                  ))}
                </div>
              )}
            </div>
          </aside>

          {/* 右侧正文阅读区 */}
          <div
            ref={scrollRef}
            className="min-h-0 flex-1 overflow-y-auto bg-ink-950/35 px-5 py-6 md:px-10 md:py-7"
          >
            {docLoading ? (
              <div className="flex h-full min-h-[260px] items-center justify-center gap-2 text-[13px] text-muted-foreground">
                <Loader2 className="size-4 animate-spin text-gold" />
                正在载入教程内容…
              </div>
            ) : docError ? (
              <div className="mx-auto max-w-2xl rounded-sm border border-cinnabar/40 bg-cinnabar/10 p-4 text-[13px] text-[hsl(var(--cinnabar-bright))]">
                {docError}
              </div>
            ) : activeDoc ? (
              <div className="mx-auto max-w-3xl">
                <MarkdownReader
                  markdown={activeDoc.markdown}
                  resolveImageSrc={resolveImageSrc}
                  onImageClick={(src, alt) => setLightbox({ src, alt })}
                  onLinkClick={handleLinkClick}
                />

                <div className="mt-8 flex flex-wrap items-center justify-between gap-3 border-t border-border/60 pt-5">
                  {prevMeta ? (
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => void loadDoc(prevMeta.id)}
                      className="gap-1.5"
                    >
                      <ArrowLeft className="size-3.5" />
                      {prevMeta.title}
                    </Button>
                  ) : (
                    <span />
                  )}
                  {nextMeta ? (
                    <Button
                      variant="gold"
                      size="sm"
                      onClick={() => void loadDoc(nextMeta.id)}
                      className="ml-auto gap-1.5"
                    >
                      {nextMeta.title}
                      <ArrowRight className="size-3.5" />
                    </Button>
                  ) : null}
                </div>
              </div>
            ) : (
              <div className="flex h-full items-center justify-center text-[13px] text-muted-foreground">
                请从左侧选择一篇教程开始阅读
              </div>
            )}
          </div>
        </div>

        {/* 截图放大灯箱 */}
        {lightbox ? (
          <div
            className="absolute inset-0 z-50 flex flex-col items-center justify-center bg-black/85 p-6 backdrop-blur-xs"
            onClick={() => setLightbox(null)}
            role="presentation"
          >
            <Button
              variant="outline"
              size="icon-sm"
              onClick={() => setLightbox(null)}
              className="absolute right-4 top-4 border-stone-500/60 bg-stone-900/90 text-stone-100 hover:border-amber-400 hover:text-amber-300"
              title="关闭放大预览 (Esc)"
            >
              <X className="size-4" />
            </Button>
            <img
              src={lightbox.src}
              alt={lightbox.alt}
              onClick={(event) => event.stopPropagation()}
              className="max-h-[80vh] max-w-full rounded-sm border border-gold/30 shadow-2xl"
            />
            {lightbox.alt ? (
              <p className="mt-3 text-center text-[12px] text-stone-100">
                {lightbox.alt}
              </p>
            ) : null}
          </div>
        ) : null}
      </DialogContent>
    </Dialog>
  )
}
