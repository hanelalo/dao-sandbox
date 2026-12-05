import {
  BookMarked,
  Check,
  Copy,
  Download,
  Loader2,
  PenLine,
  Sparkles,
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
import { api } from '@/lib/api'
import { formatUsageBrief, sceneModeLabel } from '@/lib/format'
import { cn } from '@/lib/utils'
import { useSandboxStore } from '@/store/sandbox-store'
import type { WriterPayload } from '@/types/api'

export function WriterRoomDialog() {
  const open = useSandboxStore((state) => state.writerOpen)
  const setWriterOpen = useSandboxStore((state) => state.setWriterOpen)
  const scenes = useSandboxStore((state) => state.scenes)
  const characters = useSandboxStore((state) => state.characters)

  const [selectedSceneIds, setSelectedSceneIds] = useState<string[]>([])
  const [pov, setPov] = useState('omniscient')
  const [wordCount, setWordCount] = useState(1500)
  const [rendering, setRendering] = useState(false)
  const [chapter, setChapter] = useState<WriterPayload | null>(null)

  useEffect(() => {
    if (!open) return
    const settled = useSandboxStore
      .getState()
      .scenes.filter(
        (scene) => scene.status === 'SETTLED' && scene.events.length > 0,
      )
      .map((scene) => scene.scene_id)
    setSelectedSceneIds(settled)
    setPov('omniscient')
    setWordCount(1500)
  }, [open])

  // 作家室只接受已结算且有日志的场景；进行中场景在后端必然 422。
  const settledScenes = scenes.filter(
    (scene) => scene.status === 'SETTLED' && scene.events.length > 0,
  )
  const activeSceneCount = scenes.filter(
    (scene) => scene.status === 'ACTIVE',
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

  const toggleScene = (sceneId: string) => {
    setSelectedSceneIds((current) =>
      current.includes(sceneId)
        ? current.filter((item) => item !== sceneId)
        : [...current, sceneId],
    )
  }

  const render = async () => {
    if (selectedSceneIds.length === 0) {
      toast.error('至少选择一个已完成场景')
      return
    }
    if (wordCount < 200 || wordCount > 20000) {
      toast.error('目标字数需在 200~20000 之间')
      return
    }
    setRendering(true)
    try {
      const payload = await api.writerRender({
        scene_ids: selectedSceneIds,
        pov_char_id: pov,
        word_count: wordCount,
      })
      setChapter(payload)
      toast.success(`《${payload.title}》已渲染完成`)
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '渲染失败')
    } finally {
      setRendering(false)
    }
  }

  const copyMarkdown = async () => {
    if (!chapter) return
    try {
      await navigator.clipboard.writeText(chapter.markdown)
      toast.success('正文已复制到剪贴板')
    } catch {
      toast.error('剪贴板不可用，请手动选中复制')
    }
  }

  const downloadMarkdown = () => {
    if (!chapter) return
    const blob = new Blob([chapter.markdown], {
      type: 'text/markdown;charset=utf-8',
    })
    const url = URL.createObjectURL(blob)
    const anchor = document.createElement('a')
    anchor.href = url
    anchor.download = `${chapter.title || chapter.chapter_id}.md`
    document.body.appendChild(anchor)
    anchor.click()
    anchor.remove()
    URL.revokeObjectURL(url)
  }

  return (
    <Dialog open={open} onOpenChange={setWriterOpen}>
      <DialogContent className="max-w-5xl p-0">
        <div className="border-b border-border/70 px-6 pb-4 pt-5">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <span className="seal size-7 text-[10px] leading-none">文</span>
              离线作家室
            </DialogTitle>
            <DialogDescription>
              将已完成的场景日志按指定 POV 渲染为 Markdown 章节。渲染只读取本地存档，不改变任何世界状态。
            </DialogDescription>
          </DialogHeader>
        </div>

        <div className="grid h-[68vh] min-h-[460px] grid-cols-1 md:grid-cols-[300px_1fr]">
          <div className="flex min-h-0 flex-col border-b border-border/70 md:border-b-0 md:border-r">
            <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-4">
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
                  <p className="rounded-sm border border-dashed border-border/60 px-3 py-4 text-[10.5px] leading-relaxed text-muted-foreground/45">
                    还没有已结算的场景日志。先完成一场戏并喊卡结算，再进行成文。
                  </p>
                ) : (
                  <div className="space-y-1.5">
                    {settledScenes.map((scene) => {
                      const active = selectedSceneIds.includes(scene.scene_id)
                      return (
                        <button
                          key={scene.scene_id}
                          type="button"
                          onClick={() => toggleScene(scene.scene_id)}
                          className={cn(
                            'flex w-full items-start gap-2 rounded-sm border px-2.5 py-2 text-left transition-colors',
                            active
                              ? 'border-gold/40 bg-gold/[0.06]'
                              : 'border-border/60 hover:border-border',
                          )}
                        >
                          <span
                            className={cn(
                              'mt-0.5 flex size-3.5 shrink-0 items-center justify-center rounded-[2px] border',
                              active
                                ? 'border-gold bg-gold text-ink-900'
                                : 'border-border',
                            )}
                          >
                            {active ? <Check className="size-2.5" /> : null}
                          </span>
                          <span className="min-w-0">
                            <span className="block truncate text-[12px] text-foreground/85">
                              {scene.location}
                            </span>
                            <span className="mt-0.5 flex items-center gap-1.5 text-[9px] tracking-wide text-muted-foreground/45">
                              {sceneModeLabel(scene.mode)} · {scene.events.length}{' '}
                              轮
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
                  <p className="mt-1.5 text-[9px] leading-relaxed text-muted-foreground/40">
                    另有 {activeSceneCount} 场进行中；喊卡结算后才能进入作家室。
                  </p>
                ) : null}
              </div>

              <Separator className="bg-border/60" />

              <div className="space-y-1.5">
                <Label>叙事 POV</Label>
                <Select value={pov} onValueChange={setPov}>
                  <SelectTrigger className="h-8 text-[11.5px]">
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
                  value={wordCount}
                  onChange={(event) =>
                    setWordCount(Math.round(Number(event.target.value) || 0))
                  }
                  className="h-8 font-mono text-[12px]"
                />
                <p className="text-[9px] tracking-wide text-muted-foreground/40">
                  建议 800~3000；字数为软约束。
                </p>
              </div>
            </div>

            <div className="border-t border-border/60 p-3">
              <Button
                variant="gold"
                className="w-full"
                onClick={() => void render()}
                disabled={rendering || selectedSceneIds.length === 0}
              >
                {rendering ? (
                  <Loader2 className="size-3.5 animate-spin" />
                ) : (
                  <PenLine className="size-3.5" />
                )}
                {rendering ? '正在落笔……' : '开始渲染'}
              </Button>
            </div>
          </div>

          <div className="flex min-h-0 flex-col bg-ink-900/40">
            <div className="flex h-10 shrink-0 items-center justify-between border-b border-border/60 px-4">
              <div className="flex items-center gap-1.5 text-[9.5px] uppercase tracking-[0.22em] text-muted-foreground/50">
                <BookMarked className="size-3" />
                章节预览
              </div>
              {chapter ? (
                <div className="flex items-center gap-1">
                  <span className="mr-1 font-mono text-[9px] text-muted-foreground/35">
                    {chapter.markdown.length} chars
                  </span>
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
                    onClick={downloadMarkdown}
                    title="导出 .md"
                  >
                    <Download className="size-3.5" />
                  </Button>
                </div>
              ) : null}
            </div>

            <div className="min-h-0 flex-1 overflow-y-auto p-5">
              {chapter ? (
                <div className="mx-auto max-w-2xl">
                  <div className="flex items-center gap-2 text-[9px] tracking-[0.2em] text-gold/50">
                    <Sparkles className="size-3" />
                    {chapter.chapter_id} · {chapter.path}
                  </div>
                  <h3 className="mt-2 border-b border-border/50 pb-3 font-display text-2xl tracking-[0.1em] text-foreground">
                    {chapter.title}
                  </h3>
                  {chapter.usage ? (
                    <p className="mt-1.5 font-mono text-[9px] text-gold/55">
                      本次成文 {formatUsageBrief(chapter.usage)}
                    </p>
                  ) : null}
                  <div className="manuscript mt-4">{chapter.markdown}</div>
                </div>
              ) : (
                <div className="flex h-full flex-col items-center justify-center text-center">
                  <div className="relative flex size-16 items-center justify-center">
                    <span className="absolute inset-0 rounded-full border border-gold/15" />
                    <span className="absolute inset-2.5 rounded-full border border-gold/10" />
                    <BookMarked className="size-6 text-gold/30" />
                  </div>
                  <p className="mt-3 font-display text-[14px] tracking-[0.12em] text-muted-foreground/55">
                    纸已铺开，墨尚未落
                  </p>
                  <p className="mt-1 max-w-xs text-[10.5px] leading-relaxed text-muted-foreground/35">
                    在左侧选择场景、POV 与目标字数，然后点击「开始渲染」。生成结果会同时写入 backend/data/chapters/。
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
