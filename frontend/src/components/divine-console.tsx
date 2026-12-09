import {
  AlertTriangle,
  ChevronDown,
  FastForward,
  Flag,
  Hourglass,
  Loader2,
  Pause,
  Play,
  Send,
  Sparkles,
  Timer,
  Users,
} from 'lucide-react'
import { useEffect, useState } from 'react'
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
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Separator } from '@/components/ui/separator'
import { Textarea } from '@/components/ui/textarea'
import { splitPhrases, cn } from '@/lib/utils'
import {
  DEFAULT_SCENE_RUNTIME,
  isRuntimeBusy,
  selectAnySceneBusy,
  selectCurrentScene,
  useSandboxStore,
} from '@/store/sandbox-store'

interface DivineConsoleProps {
  runTurn: (sceneId?: string) => Promise<void>
  toggleAutoPlay: (sceneId?: string) => void
  submitInject: (
    payload: {
      event_text: string
      visible_to?: string[] | null
      reveal_phrases?: string[]
      use_fate_dice?: boolean
    },
    sceneId?: string,
  ) => Promise<boolean>
  settleScene: (triggerEvolutionIds: string[], sceneId?: string) => Promise<void>
  runTimeskip: (days: number) => Promise<void>
}

export function DivineConsole({
  runTurn,
  toggleAutoPlay,
  submitInject,
  settleScene,
  runTimeskip,
}: DivineConsoleProps) {
  const activeView = useSandboxStore((state) => state.activeView)
  const world = useSandboxStore((state) => state.world)
  const characters = useSandboxStore((state) => state.characters)
  const scene = useSandboxStore(selectCurrentScene)
  const sceneStates = useSandboxStore((state) => state.sceneStates)
  const isTimeskipping = useSandboxStore((state) => state.isTimeskipping)
  const anySceneBusy = useSandboxStore(selectAnySceneBusy)
  const setSceneAutoPlaying = useSandboxStore((state) => state.setSceneAutoPlaying)
  const setSceneForcedNextActorId = useSandboxStore(
    (state) => state.setSceneForcedNextActorId,
  )
  const setSceneUseFateDice = useSandboxStore((state) => state.setSceneUseFateDice)
  const setSceneError = useSandboxStore((state) => state.setSceneError)
  const openTimeskipDialog = useSandboxStore((state) => state.openTimeskipDialog)

  const rt = scene
    ? (sceneStates[scene.scene_id] ?? DEFAULT_SCENE_RUNTIME)
    : DEFAULT_SCENE_RUNTIME
  const {
    isGenerating,
    isAutoPlaying,
    forcedNextActorId,
    isInjecting,
    isUndoing,
    isSettling,
    useFateDice,
    pendingInject,
    stageError,
  } = rt

  // 当前舞台 Tab 的长请求期间视为本 Tab busy；快进期间全局 busy。
  const busy = isTimeskipping || isRuntimeBusy(rt)
  const macroBusy = isTimeskipping || anySceneBusy

  const [injectText, setInjectText] = useState('')
  const [revealText, setRevealText] = useState('')
  const [checkedCandidates, setCheckedCandidates] = useState<string[]>([])
  // null = 全场广播；[] = 显式无人可见；非空 = 仅列出的角色可见。
  const [visibleTo, setVisibleTo] = useState<string[] | null>(null)
  const [showAdvanced, setShowAdvanced] = useState(false)
  const [customDays, setCustomDays] = useState('14')
  const [settleOpen, setSettleOpen] = useState(false)
  const [evolutionIds, setEvolutionIds] = useState<string[]>([])

  useEffect(() => {
    setVisibleTo(null)
  }, [scene?.scene_id])

  useEffect(() => {
    if (
      stageError?.source === 'inject' &&
      stageError.code === 'SECRET_REVEAL_REQUIRED' &&
      stageError.candidates &&
      stageError.candidates.length > 0
    ) {
      setCheckedCandidates(stageError.candidates)
    } else {
      setCheckedCandidates([])
    }
  }, [stageError])

  const exitedSet = new Set(scene?.exited_participants ?? [])
  const participants =
    scene?.participants
      .filter((id) => !exitedSet.has(id))
      .map((id) => ({
        id,
        character: characters.find((item) => item.id === id),
      })) ?? []

  const allSceneParticipants =
    scene?.participants.map((id) => ({
      id,
      character: characters.find((item) => item.id === id),
    })) ?? []

  const aliveParticipants = participants.filter(
    (item) => item.character?.status.alive !== false,
  )
  const aliveSettleParticipants = allSceneParticipants.filter(
    (item) => item.character?.status.alive !== false,
  )

  const confirmRevealAndResend = async () => {
    if (!stageError?.failedInject || checkedCandidates.length === 0) return
    const mergedReveals = Array.from(
      new Set([
        ...(stageError.failedInject.reveal_phrases ?? []),
        ...checkedCandidates,
      ]),
    )
    const ok = await submitInject({
      ...stageError.failedInject,
      reveal_phrases: mergedReveals,
    })
    if (ok) {
      setInjectText('')
      setRevealText('')
      setVisibleTo(null)
      setCheckedCandidates([])
    }
  }

  const acceptInject = async () => {
    const eventText = injectText.trim()
    if (!eventText) return
    const ok = await submitInject({
      event_text: eventText,
      visible_to: visibleTo,
      reveal_phrases: splitPhrases(revealText),
      use_fate_dice: useFateDice,
    })
    if (ok) {
      setInjectText('')
      setRevealText('')
      setVisibleTo(null)
    }
  }

  const openSettle = () => {
    // 打开确认框即停掉当前 Tab 的自动播放。
    if (scene) setSceneAutoPlaying(scene.scene_id, false)
    setEvolutionIds([])
    setSettleOpen(true)
  }

  if (activeView === 'MACRO') {
    return (
      <footer className="shrink-0 border-t border-border/80 bg-ink-900/80 px-5 py-3 backdrop-blur-xl">
        <div className="mx-auto flex max-w-5xl flex-wrap items-center gap-4">
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2 text-[9.5px] uppercase tracking-[0.26em] text-gold/60">
              <Hourglass className="size-3" />
              天道操作台 · 宏观
            </div>
            <p className="mt-1 text-[11px] leading-relaxed text-muted-foreground/55">
              推进时间，按 LOD 分级推演镜头外世界。当前第{' '}
              <span className="font-mono text-gold/80">
                {world?.clock.current_day ?? '—'}
              </span>{' '}
              天 · 每次快进前可预览调用预算与降级名单。
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button
              variant="default"
              size="sm"
              disabled={macroBusy}
              onClick={() => openTimeskipDialog(7)}
            >
              <FastForward className="size-3.5" />
              推进 7 天
            </Button>
            <Button
              variant="default"
              size="sm"
              disabled={macroBusy}
              onClick={() => openTimeskipDialog(30)}
            >
              <FastForward className="size-3.5" />
              推进 30 天
            </Button>
            <div className="flex items-center gap-1">
              <Input
                value={customDays}
                onChange={(event) => setCustomDays(event.target.value)}
                inputMode="numeric"
                className="h-8 w-16 text-center font-mono"
                aria-label="自定义快进天数"
              />
              <Button
                variant="outline"
                size="sm"
                disabled={macroBusy}
                onClick={() => {
                  const days = Number.parseInt(customDays, 10)
                  if (!Number.isFinite(days) || days < 1 || days > 365) return
                  openTimeskipDialog(days)
                }}
              >
                {isTimeskipping ? (
                  <Loader2 className="size-3.5 animate-spin" />
                ) : (
                  <Timer className="size-3.5" />
                )}
                自定义
              </Button>
              <Button
                variant="ghost"
                size="sm"
                disabled={macroBusy}
                onClick={() => void runTimeskip(7)}
                title="兼容 V1 逐人简报快进（不启用势力模拟）"
                className="text-[10.5px] text-muted-foreground/70"
              >
                经典 +7d
              </Button>
            </div>
          </div>
        </div>
        {isTimeskipping ? (
          <p className="mx-auto mt-2 max-w-5xl text-[10px] tracking-wide text-gold/50">
            正在执行分级世界模拟与观察者安检，请稍候……
          </p>
        ) : null}
      </footer>
    )
  }

  return (
    <footer className="shrink-0 border-t border-border/80 bg-ink-900/85 px-5 py-3 backdrop-blur-xl">
      <div className="mx-auto max-w-5xl space-y-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <div className="mr-1 flex items-center gap-2 text-[9.5px] uppercase tracking-[0.24em] text-gold/60">
            <Sparkles className="size-3" />
            天道操作台 · 微观
          </div>

          <Button
            variant="gold"
            size="sm"
            onClick={() => void runTurn()}
            disabled={!scene || scene.status !== 'ACTIVE' || busy}
          >
            {isGenerating ? (
              <Loader2 className="size-3.5 animate-spin" />
            ) : (
              <Play className="size-3.5" />
            )}
            {isGenerating ? '演算中' : '下一轮'}
          </Button>

          <Button
            variant={isAutoPlaying ? 'cinnabar' : 'outline'}
            size="sm"
            onClick={() => toggleAutoPlay()}
            disabled={
              !scene ||
              (scene.status !== 'ACTIVE' && !isAutoPlaying) ||
              (busy && !isAutoPlaying)
            }
            title="安全暂停：当前轮会继续落盘，随后停下"
          >
            {isAutoPlaying ? (
              <Pause className="size-3.5" />
            ) : (
              <Play className="size-3.5" />
            )}
            {isAutoPlaying ? '安全暂停' : '自动播放'}
          </Button>

          <div className="flex items-center gap-1.5">
            <span className="text-[9.5px] uppercase tracking-[0.16em] text-muted-foreground/45">
              指定发言
            </span>
            <Select
              value={forcedNextActorId ?? 'auto'}
              onValueChange={(value) => {
                if (scene) {
                  setSceneForcedNextActorId(
                    scene.scene_id,
                    value === 'auto' ? null : value,
                  )
                }
              }}
              disabled={!scene || scene.status !== 'ACTIVE' || busy}
            >
              <SelectTrigger className="h-8 w-[132px] text-[11.5px]">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="auto">自动选角</SelectItem>
                {aliveParticipants.map(({ id, character }) => (
                  <SelectItem key={id} value={id}>
                    {character?.immutable_core.name ?? id}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>

          <label className="flex cursor-pointer items-center gap-1.5 text-[10.5px] text-muted-foreground/80">
            <input
              type="checkbox"
              checked={useFateDice}
              onChange={(event) => {
                if (scene) {
                  setSceneUseFateDice(scene.scene_id, event.target.checked)
                }
              }}
              disabled={!scene || busy}
              className="accent-[hsl(var(--gold))]"
            />
            <span title="开启后由服务端生成确定性命运骰档位约束裁判">
              命运骰
            </span>
          </label>

          <div className="ml-auto flex items-center gap-2">
            {isAutoPlaying ? (
              <Badge variant="jade" className="normal-case tracking-normal">
                <span className="size-1.5 animate-pulse rounded-full bg-jade" />
                自动演算中
              </Badge>
            ) : null}
            <Button
              variant="cinnabar"
              size="sm"
              onClick={openSettle}
              disabled={
                !scene ||
                scene.status === 'SETTLED' ||
                busy
              }
            >
              {isSettling ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : (
                <Flag className="size-3.5" />
              )}
              {isSettling
                ? '软着陆中'
                : scene?.status === 'SETTLED'
                  ? '已结算'
                  : '喊卡结算'}
            </Button>
          </div>
        </div>

        <Separator className="bg-border/50" />

        {stageError?.source === 'inject' &&
        stageError.code === 'SECRET_REVEAL_REQUIRED' &&
        stageError.candidates &&
        stageError.candidates.length > 0 ? (
          <div className="space-y-2 rounded-sm border border-gold/45 bg-gold/[0.08] px-3 py-2">
            <div className="flex items-center justify-between gap-2 text-[11px] text-gold">
              <span className="flex items-center gap-1.5 font-medium">
                <AlertTriangle className="size-3.5 shrink-0" />
                命中未声明的秘密短语，勾选加入合法揭示后可直接重发：
              </span>
              <button
                type="button"
                onClick={() => scene && setSceneError(scene.scene_id, null)}
                className="text-[10px] text-muted-foreground/70 hover:text-foreground"
              >
                取消
              </button>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {stageError.candidates.map((phrase) => {
                const checked = checkedCandidates.includes(phrase)
                return (
                  <label
                    key={phrase}
                    className={cn(
                      'flex cursor-pointer items-center gap-1.5 rounded-sm border px-2 py-1 text-[11px] transition-colors',
                      checked
                        ? 'border-gold/55 bg-gold/15 text-gold'
                        : 'border-border/70 text-muted-foreground',
                    )}
                  >
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={() =>
                        setCheckedCandidates((current) =>
                          current.includes(phrase)
                            ? current.filter((item) => item !== phrase)
                            : [...current, phrase],
                        )
                      }
                      className="accent-[hsl(var(--gold))]"
                    />
                    <span>{phrase}</span>
                  </label>
                )
              })}
              <Button
                variant="gold"
                size="sm"
                disabled={
                  busy ||
                  checkedCandidates.length === 0 ||
                  !stageError.failedInject
                }
                onClick={() => void confirmRevealAndResend()}
                className="ml-auto h-7 text-[11px]"
              >
                确认揭示并重发
              </Button>
            </div>
          </div>
        ) : null}

        <div className="flex items-end gap-2">
          <div className="min-w-0 flex-1">
            <Textarea
              id="divine-inject-input"
              value={injectText}
              onChange={(event) => {
                setInjectText(event.target.value)
                if (scene && stageError?.source === 'inject') {
                  setSceneError(scene.scene_id, null)
                }
              }}
              onKeyDown={(event) => {
                if ((event.metaKey || event.ctrlKey) && event.key === 'Enter') {
                  event.preventDefault()
                  void acceptInject()
                }
              }}
              placeholder="降下天道事件……例：石室顶部突然掉落巨石，砸断了通往出口的石桥（⌘/Ctrl + Enter 发送）"
              disabled={
                !scene ||
                scene.status !== 'ACTIVE' ||
                isUndoing ||
                isSettling ||
                isTimeskipping
              }
              className="min-h-[42px] resize-none py-2 text-[12px]"
              rows={2}
            />
            {pendingInject ? (
              <p className="mt-1 flex items-center gap-1.5 text-[9.5px] tracking-wide text-gold/60">
                <span className="size-1 animate-pulse rounded-full bg-gold" />
                已排队：{pendingInject.payload.event_text.slice(0, 36)}
                {pendingInject.payload.event_text.length > 36 ? '…' : ''} · 等待本轮
                turn_done 落盘后发送
              </p>
            ) : null}
            {stageError?.source === 'inject' &&
            stageError.status_code === 422 &&
            stageError.code !== 'SECRET_REVEAL_REQUIRED' ? (
              <p className="mt-1 flex items-start gap-1.5 text-[9.5px] leading-relaxed text-[hsl(var(--cinnabar-bright))]">
                <AlertTriangle className="mt-0.5 size-2.5 shrink-0" />
                {stageError.message}
              </p>
            ) : null}
          </div>

          <Button
            variant="secondary"
            size="sm"
            onClick={() => setShowAdvanced((value) => !value)}
            className={cn(showAdvanced && 'border-gold/35 text-gold')}
            disabled={!scene}
          >
            <ChevronDown
              className={cn(
                'size-3.5 transition-transform',
                showAdvanced && 'rotate-180',
              )}
            />
            高级
          </Button>

          <Button
            variant="gold"
            size="sm"
            onClick={() => void acceptInject()}
            disabled={
              !scene ||
              scene.status !== 'ACTIVE' ||
              isInjecting ||
              isUndoing ||
              isSettling ||
              isTimeskipping ||
              injectText.trim().length === 0
            }
            className="min-w-[112px]"
          >
            {isInjecting || isSettling ? (
              <Loader2 className="size-3.5 animate-spin" />
            ) : (
              <Send className="size-3.5" />
            )}
            {isSettling
              ? '结算中…'
              : isTimeskipping
                ? '快进中…'
                : isInjecting
                  ? '降下中…'
                  : isGenerating
                    ? '等待本轮结束发送'
                    : '降下天道'}
          </Button>
        </div>

        {showAdvanced ? (
          <div className="grid gap-2 rounded-sm border border-border/60 bg-ink-800/50 p-2.5 md:grid-cols-2">
            <div>
              <label
                htmlFor="reveal-phrases"
                className="text-[9px] uppercase tracking-[0.2em] text-gold/60"
              >
                合法揭示短语 reveal_phrases
              </label>
              <Input
                id="reveal-phrases"
                value={revealText}
                onChange={(event) => setRevealText(event.target.value)}
                placeholder="如：养蛊场、残缺剑意石碑（、分隔）"
                className="mt-1 h-8 text-[11px]"
              />
              <p className="mt-1 text-[9px] leading-relaxed text-muted-foreground/40">
                未在此声明且命中世界真相/秘密关键词的事件会被 422 拒绝；短语必须出现在事件正文中。
              </p>
            </div>
            <div>
              <span className="text-[9px] uppercase tracking-[0.2em] text-gold/60">
                可见范围 visible_to
              </span>
              <div className="mt-1 flex flex-wrap gap-1">
                <button
                  type="button"
                  onClick={() => setVisibleTo(null)}
                  className={cn(
                    'rounded-sm border px-2 py-1 text-[10px] transition-colors',
                    visibleTo === null
                      ? 'border-gold/40 bg-gold/10 text-gold'
                      : 'border-border text-muted-foreground hover:text-foreground',
                  )}
                >
                  <Users className="mr-1 inline size-2.5" />
                  全场广播
                </button>
                <button
                  type="button"
                  onClick={() => setVisibleTo([])}
                  className={cn(
                    'rounded-sm border px-2 py-1 text-[10px] transition-colors',
                    visibleTo !== null && visibleTo.length === 0
                      ? 'border-cinnabar/45 bg-cinnabar/10 text-[hsl(var(--cinnabar-bright))]'
                      : 'border-border text-muted-foreground hover:text-foreground',
                  )}
                >
                  无人可见
                </button>
                {participants.map(({ id, character }) => {
                  const active = visibleTo?.includes(id) ?? false
                  return (
                    <button
                      key={id}
                      type="button"
                      onClick={() =>
                        setVisibleTo((current) => {
                          const list = current ?? []
                          return list.includes(id)
                            ? list.filter((item) => item !== id)
                            : [...list, id]
                        })
                      }
                      className={cn(
                        'rounded-sm border px-2 py-1 text-[10px] transition-colors',
                        active
                          ? 'border-gold/40 bg-gold/10 text-gold'
                          : 'border-border text-muted-foreground hover:text-foreground',
                      )}
                    >
                      {character?.immutable_core.name ?? id}
                    </button>
                  )
                })}
              </div>
            </div>
          </div>
        ) : null}
      </div>

      <Dialog open={settleOpen} onOpenChange={setSettleOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle>喊卡 · 软着陆</DialogTitle>
            <DialogDescription>
              后端将并发执行在场角色的消化复盘，并检测破境。可手动指定需要触发“质变蜕变”的角色；破境由后端自动检测。
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-2">
            <div className="text-[9.5px] uppercase tracking-[0.2em] text-muted-foreground/50">
              强制质变蜕变（可选）
            </div>
            <div className="flex flex-wrap gap-1.5">
              {aliveSettleParticipants.map(({ id, character }) => {
                const active = evolutionIds.includes(id)
                return (
                  <button
                    key={id}
                    type="button"
                    onClick={() =>
                      setEvolutionIds((current) =>
                        current.includes(id)
                          ? current.filter((item) => item !== id)
                          : [...current, id],
                      )
                    }
                    className={cn(
                      'rounded-sm border px-2.5 py-1.5 text-[11.5px] transition-colors',
                      active
                        ? 'border-gold/50 bg-gold/10 text-gold'
                        : 'border-border text-muted-foreground hover:text-foreground',
                    )}
                  >
                    {character?.immutable_core.name ?? id}
                  </button>
                )
              })}
            </div>
            <p className="text-[10px] leading-relaxed text-muted-foreground/50">
              未勾选时默认不生成蜕变建议单；若角色本场解锁硬瓶颈，仍会生成破境建议单等待审批。
            </p>
          </div>
          <DialogFooter>
            <Button
              variant="ghost"
              onClick={() => setSettleOpen(false)}
              disabled={isSettling}
            >
              再演一会
            </Button>
            <Button
              variant="cinnabar"
              disabled={busy}
              onClick={() => {
                setSettleOpen(false)
                void settleScene(evolutionIds)
              }}
            >
              {busy ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : (
                <Flag className="size-3.5" />
              )}
              {isGenerating ? '等待本轮结束' : isSettling ? '结算中…' : '确认喊卡'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </footer>
  )
}
