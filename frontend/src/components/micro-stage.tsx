import {
  Activity,
  AlertTriangle,
  ChevronDown,
  Eye,
  EyeOff,
  Flame,
  Gavel,
  Hourglass,
  MapPin,
  Pause,
  Play,
  Plus,
  RotateCcw,
  SlidersHorizontal,
  Swords,
  Users,
  X,
} from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { toast } from 'sonner'
import { api } from '@/lib/api'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Separator } from '@/components/ui/separator'
import { Switch } from '@/components/ui/switch'
import { CharacterAvatar } from '@/components/character-avatar'
import { SceneEventCard } from '@/components/scene-event'
import {
  formatUsageBrief,
  sceneModeLabel,
  urgencyLevel,
} from '@/lib/format'
import { cn } from '@/lib/utils'
import {
  DEFAULT_SCENE_RUNTIME,
  isRuntimeBusy,
  selectCurrentScene,
  useSandboxStore,
} from '@/store/sandbox-store'

interface MicroStageProps {
  onRetry: () => void
  onUndo: () => void
  onRegenerate: (options: {
    forcedActorId?: string | null
    directorNote?: string | null
  }) => void
  onSuspend: (sceneId: string) => void
  onResume: (sceneId: string) => void
}

export function MicroStage({
  onRetry,
  onUndo,
  onRegenerate,
  onSuspend,
  onResume,
}: MicroStageProps) {
  const scene = useSandboxStore(selectCurrentScene)
  const scenes = useSandboxStore((state) => state.scenes)
  const sceneStates = useSandboxStore((state) => state.sceneStates)
  const selectScene = useSandboxStore((state) => state.selectScene)
  const characters = useSandboxStore((state) => state.characters)
  const showThoughts = useSandboxStore((state) => state.showThoughts)
  const toggleThoughts = useSandboxStore((state) => state.toggleThoughts)
  const isTimeskipping = useSandboxStore((state) => state.isTimeskipping)
  const setSceneError = useSandboxStore((state) => state.setSceneError)
  const openCreateScene = useSandboxStore((state) => state.openCreateScene)
  const setEditSceneOpen = useSandboxStore((state) => state.setEditSceneOpen)
  const updateScene = useSandboxStore((state) => state.updateScene)
  const mergeCharacters = useSandboxStore((state) => state.mergeCharacters)
  const items = useSandboxStore((state) => state.items)
  const setItems = useSandboxStore((state) => state.setItems)
  const [resolvingProposalId, setResolvingProposalId] = useState<string | null>(
    null,
  )

  const rt = scene
    ? (sceneStates[scene.scene_id] ?? DEFAULT_SCENE_RUNTIME)
    : DEFAULT_SCENE_RUNTIME
  const {
    pendingActor,
    liveDraft,
    liveEvent,
    liveRefereeDraft,
    stageError,
    turnUsage,
    isTogglingStatus,
  } = rt
  const busy = isTimeskipping || isRuntimeBusy(rt)

  // 顶部 Tab 展示全部未结算舞台（ACTIVE / SUSPENDED）以及当前正在回看的 SETTLED 场景。
  const tabScenes = scenes.filter(
    (item) =>
      item.status !== 'SETTLED' ||
      (scene !== null && item.scene_id === scene.scene_id),
  )

  const scrollRef = useRef<HTMLDivElement>(null)
  const stickRef = useRef(true)

  const eventCount = scene?.events.length ?? 0

  useEffect(() => {
    if (!stickRef.current) return
    const node = scrollRef.current
    if (!node) return
    node.scrollTo({ top: node.scrollHeight, behavior: 'smooth' })
  }, [eventCount, liveDraft, liveEvent, liveRefereeDraft, pendingActor])

  if (!scene) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-5 px-8 text-center">
        <div className="relative flex size-20 items-center justify-center">
          <span className="absolute inset-0 rounded-full border border-gold/15" />
          <span className="absolute inset-3 rounded-full border border-gold/10" />
          <Swords className="size-7 text-gold/40" />
        </div>
        <div>
          <h2 className="font-display text-xl tracking-[0.16em] text-foreground/80">
            舞台尚未开启
          </h2>
          <p className="mt-2 max-w-md text-[12px] leading-relaxed text-muted-foreground">
            从左侧角色池拉人入戏，或推进宏观日常，等待某条简报把命运推上舞台。
          </p>
        </div>
        <Button variant="default" onClick={() => openCreateScene()}>
          <Plus className="size-3.5" />
          开启新场景 / 副本
        </Button>
      </div>
    )
  }

  const exitedSet = new Set(scene.exited_participants ?? [])
  const activeParticipantCharacters = scene.participants
    .filter((id) => !exitedSet.has(id))
    .map((id) => ({
      id,
      character: characters.find((item) => item.id === id),
    }))
  const exitedParticipantCharacters = (scene.exited_participants ?? []).map(
    (id) => ({
      id,
      character: characters.find((item) => item.id === id),
    }),
  )

  const expiredClocks = scene.ticking_clocks.filter(
    (clock) => clock.remaining_hours === 0,
  )
  const pendingProposals = (scene.pending_rule_proposals ?? []).filter(
    (item) => item.status === 'pending',
  )

  const handleRuleProposal = async (
    proposalId: string,
    decision: 'approve' | 'reject',
  ) => {
    setResolvingProposalId(proposalId)
    try {
      const res = await api.resolveRuleProposal(
        scene.scene_id,
        proposalId,
        decision,
      )
      updateScene(res.scene)
      if (res.characters.length > 0) mergeCharacters(res.characters)
      if (res.items.length > 0) {
        const byId = new Map(items.map((it) => [it.id, it]))
        for (const it of res.items) byId.set(it.id, it)
        setItems(Array.from(byId.values()))
      }
      toast.success(
        decision === 'approve' ? '提案已批准并原子落盘' : '已驳回该提案',
      )
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '审批提案失败')
    } finally {
      setResolvingProposalId(null)
    }
  }

  // 计算最新可撤回/重骰的事件索引（兼容同轮自动追加的倒计时危机事件）。
  const latestSnapshot =
    scene.status === 'ACTIVE' &&
    scene.turn_snapshots &&
    scene.turn_snapshots.length > 0
      ? scene.turn_snapshots[scene.turn_snapshots.length - 1]
      : null
  const popCount = latestSnapshot
    ? 1 + (latestSnapshot.extra_event_count ?? 0)
    : 0
  const latestUndoableIndex =
    latestSnapshot &&
    scene.events.length >= popCount &&
    scene.events[scene.events.length - popCount]?.turn ===
      latestSnapshot.turn &&
    scene.events[scene.events.length - popCount]?.type ===
      latestSnapshot.event_type
      ? scene.events.length - popCount
      : -1

  return (
    <div className="relative flex h-full flex-col">
      <div className="stage-grid pointer-events-none absolute inset-0 opacity-60" />

      {/* M22：多舞台并行 Tab 栏 */}
      <div className="relative z-20 flex items-center gap-1.5 overflow-x-auto border-b border-border/70 bg-ink-950/85 px-3 py-1.5 backdrop-blur-md no-scrollbar">
        {tabScenes.map((tab) => {
          const isCurrent = tab.scene_id === scene.scene_id
          const tabRt = sceneStates[tab.scene_id] ?? DEFAULT_SCENE_RUNTIME
          const statusDotClass =
            tab.status === 'ACTIVE'
              ? tabRt.isAutoPlaying || tabRt.isGenerating
                ? 'animate-pulse bg-jade'
                : 'bg-jade/85'
              : tab.status === 'SUSPENDED'
                ? 'bg-amber-500 dark:bg-amber-400'
                : 'bg-muted-foreground/45'
          const statusText =
            tab.status === 'ACTIVE'
              ? tabRt.isAutoPlaying
                ? '自动'
                : tabRt.isGenerating
                  ? '演算'
                  : 'LIVE'
              : tab.status === 'SUSPENDED'
                ? '挂起'
                : 'SETTLED'
          return (
            <button
              key={tab.scene_id}
              type="button"
              onClick={() => selectScene(tab.scene_id)}
              className={cn(
                'flex shrink-0 items-center gap-1.5 rounded-sm border px-2.5 py-1 text-[11px] transition-colors',
                isCurrent
                  ? 'border-gold/50 bg-gold/10 text-foreground'
                  : 'border-border/60 bg-ink-900/50 text-muted-foreground hover:border-border hover:text-foreground/90',
              )}
              title={`${tab.location}（${statusText} · ${tab.events.length} 轮）`}
            >
              <span className={cn('size-1.5 rounded-full', statusDotClass)} />
              <span className="max-w-[140px] truncate font-medium">
                {tab.location}
              </span>
              <span className="font-mono text-[9.5px] opacity-65">
                {statusText} · {tab.events.length}轮
              </span>
            </button>
          )
        })}
        <Button
          type="button"
          variant="ghost"
          size="sm"
          disabled={isTimeskipping}
          onClick={() => openCreateScene()}
          className="ml-auto h-7 shrink-0 gap-1 px-2 text-[10.5px] text-gold/80 hover:text-gold"
          title="平行开启另一个无角色重叠的舞台"
        >
          <Plus className="size-3" />
          新开舞台
        </Button>
      </div>

      <div className="relative z-10 border-b border-border/70 bg-ink-900/55 px-5 py-3 backdrop-blur-md">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <Badge
                variant={scene.mode === 'DUNGEON' ? 'cinnabar' : 'secondary'}
              >
                {scene.mode === 'DUNGEON' ? (
                  <Flame className="size-2.5" />
                ) : null}
                {sceneModeLabel(scene.mode)}
              </Badge>
              <Badge
                variant={
                  scene.status === 'ACTIVE'
                    ? 'jade'
                    : scene.status === 'SUSPENDED'
                      ? 'default'
                      : 'outline'
                }
                className="normal-case tracking-normal"
              >
                <span
                  className={cn(
                    'size-1.5 rounded-full',
                    scene.status === 'ACTIVE'
                      ? 'animate-pulse bg-jade'
                      : scene.status === 'SUSPENDED'
                        ? 'bg-amber-500 dark:bg-amber-400'
                        : 'bg-muted-foreground/50',
                  )}
                />
                {scene.status === 'ACTIVE'
                  ? '正在演算'
                  : scene.status === 'SUSPENDED'
                    ? '已挂起（冻结）'
                    : '已软着陆'}
              </Badge>
              {scene.start_day != null ? (
                <span className="font-mono text-[9.5px] text-muted-foreground">
                  第 {scene.start_day}
                  {scene.end_day != null && scene.end_day !== scene.start_day
                    ? `–${scene.end_day}`
                    : ''}
                  天
                </span>
              ) : null}
              <span className="font-mono text-[9.5px] tracking-[0.16em] text-muted-foreground/85">
                {scene.scene_id}
              </span>
            </div>
            <h2 className="mt-1.5 flex items-center gap-2 font-display text-xl tracking-[0.12em] text-foreground">
              <MapPin className="size-4 text-gold/60" />
              {scene.location}
            </h2>
            <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1">
              <span className="flex items-center gap-1 text-[10px] uppercase tracking-[0.18em] text-muted-foreground/85">
                <Users className="size-3" />
                在场
              </span>
              {activeParticipantCharacters.map(({ id, character }) => (
                <span
                  key={id}
                  className="flex items-center gap-1.5 text-[11px] text-muted-foreground"
                >
                  <CharacterAvatar
                    character={character}
                    fallbackName={id}
                    fallbackId={id}
                    size="xs"
                  />
                  <span>{character?.immutable_core.name ?? id}</span>
                  <span
                    className={cn(
                      'size-1.5 rounded-full',
                      character?.status.alive === false
                        ? 'bg-cinnabar'
                        : 'bg-jade/80',
                    )}
                  />
                  {character?.status.alive === false ? '（陨落）' : ''}
                </span>
              ))}
              {exitedParticipantCharacters.length > 0 ? (
                <>
                  <span className="text-[10px] text-muted-foreground/85">
                    · 已退场
                  </span>
                  {exitedParticipantCharacters.map(({ id, character }) => (
                    <span
                      key={id}
                      className="text-[10.5px] text-muted-foreground/85 line-through"
                    >
                      {character?.immutable_core.name ?? id}
                    </span>
                  ))}
                </>
              ) : null}
            </div>
          </div>

          <div className="flex shrink-0 items-center gap-2">
            {scene.status === 'ACTIVE' ? (
              <>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={busy || isTogglingStatus}
                  onClick={() => onSuspend(scene.scene_id)}
                  className="h-8 gap-1.5 text-[11px]"
                  title="挂起当前舞台（冻结参与者与倒计时），允许快进世界或切换其他舞台"
                >
                  <Pause className="size-3 text-amber-600 dark:text-amber-400" />
                  挂起
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={busy}
                  onClick={() => setEditSceneOpen(true)}
                  className="h-8 gap-1.5 text-[11px]"
                  title="场内动态拉入/退场角色、调整局部布景、倒计时与机缘"
                >
                  <SlidersHorizontal className="size-3 text-gold/75" />
                  改局 / 增减角色
                </Button>
              </>
            ) : scene.status === 'SUSPENDED' ? (
              <Button
                variant="gold"
                size="sm"
                disabled={busy || isTogglingStatus}
                onClick={() => onResume(scene.scene_id)}
                className="h-8 gap-1.5 text-[11px]"
                title="恢复当前挂起舞台为进行中"
              >
                <Play className="size-3" />
                恢复演戏
              </Button>
            ) : null}
            <div className="flex items-center gap-2 rounded-sm border border-border/70 bg-ink-900/60 px-2.5 py-1.5">
              {showThoughts ? (
                <Eye className="size-3 text-gold/60" />
              ) : (
                <EyeOff className="size-3 text-muted-foreground/85" />
              )}
              <span className="text-[10px] tracking-wide text-muted-foreground">
                内心戏
              </span>
              <Switch checked={showThoughts} onCheckedChange={toggleThoughts} />
            </div>
          </div>
        </div>

        <p className="mt-2.5 max-w-3xl text-[11.5px] leading-relaxed text-muted-foreground">
          <span className="mr-1 text-gold/60">初始局势 ·</span>
          {scene.initial_conflict}
        </p>

        {turnUsage ? (
          <div className="mt-1.5 flex items-center gap-1.5 font-mono text-[9px] tracking-wide text-gold/55">
            <Activity className="size-2.5" />
            本轮 {formatUsageBrief(turnUsage)}
          </div>
        ) : null}

        {scene.ticking_clocks.length > 0 ? (
          <div className="mt-2 flex flex-wrap items-center gap-1.5">
            {scene.ticking_clocks.map((clock) => {
              const urgency = urgencyLevel(clock.remaining_hours)
              return (
                <Badge
                  key={clock.id}
                  variant={
                    urgency === 'critical'
                      ? 'cinnabar'
                      : urgency === 'tense'
                        ? 'default'
                        : 'secondary'
                  }
                  className="normal-case tracking-normal"
                >
                  <Hourglass className="size-2.5" />
                  {clock.name}
                  <span className="font-mono text-[9px] opacity-80">
                    {clock.remaining_hours}h
                    {clock.hours_per_turn && clock.hours_per_turn > 0
                      ? ` · -${clock.hours_per_turn}h/轮`
                      : ''}
                  </span>
                </Badge>
              )
            })}
          </div>
        ) : null}

        {scene.status === 'SUSPENDED' ? (
          <div className="mt-2 flex items-center justify-between gap-2 rounded-sm border border-amber-600/35 bg-amber-500/10 px-3 py-1.5 text-[11px] text-amber-800 dark:border-amber-500/35 dark:text-amber-200">
            <span>
              本舞台已挂起：在场角色与副本倒计时保持冻结（不参与世界模拟快进），可随时点击「恢复演戏」或直接「喊卡结算」。
            </span>
          </div>
        ) : null}

        {expiredClocks.length > 0 && scene.status === 'ACTIVE' ? (
          <div className="mt-2 flex items-start gap-2 rounded-sm border border-cinnabar/45 bg-cinnabar/[0.09] px-3 py-1.5 text-[11px] text-[hsl(var(--cinnabar-bright))]">
            <AlertTriangle className="mt-0.5 size-3.5 shrink-0 text-cinnabar" />
            <div className="min-w-0">
              <span className="font-medium">倒计时归零告警：</span>
              {expiredClocks
                .map((clock) =>
                  clock.expiry_hook
                    ? `「${clock.name}」${clock.expiry_hook}`
                    : `「${clock.name}」已到期`,
                )
                .join('；')}
            </div>
          </div>
        ) : null}

        {pendingProposals.length > 0 && scene.status === 'ACTIVE' ? (
          <div className="mt-2 space-y-1.5 rounded-sm border border-gold/40 bg-gold/[0.06] px-3 py-2 text-[11px]">
            <div className="flex items-center justify-between text-[10px] font-medium uppercase tracking-[0.16em] text-gold/85">
              <span>待审批高影响规则提案（{pendingProposals.length}）</span>
              <span className="text-[9.5px] text-muted-foreground">
                死亡 · 易主 · 跨阶突破
              </span>
            </div>
            {pendingProposals.map((prop) => (
              <div
                key={prop.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-sm border border-border/50 bg-ink-900/50 px-2.5 py-1.5"
              >
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-1.5">
                    <Badge variant="outline" className="text-[9px]">
                      {prop.kind === 'death'
                        ? '死亡'
                        : prop.kind === 'item_transfer'
                          ? '易主'
                          : '破境'}
                    </Badge>
                    <span className="font-medium text-foreground/90">
                      {prop.summary}
                    </span>
                  </div>
                  {prop.reason ? (
                    <p className="mt-0.5 text-[10px] text-muted-foreground">
                      原因：{prop.reason}
                    </p>
                  ) : null}
                </div>
                <div className="flex items-center gap-1.5">
                  <Button
                    type="button"
                    variant="gold"
                    size="sm"
                    disabled={busy || resolvingProposalId === prop.id}
                    onClick={() => void handleRuleProposal(prop.id, 'approve')}
                    className="h-6 px-2 text-[10px]"
                  >
                    批准落盘
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    disabled={busy || resolvingProposalId === prop.id}
                    onClick={() => void handleRuleProposal(prop.id, 'reject')}
                    className="h-6 px-2 text-[10px] text-muted-foreground hover:text-cinnabar"
                  >
                    驳回
                  </Button>
                </div>
              </div>
            ))}
          </div>
        ) : null}

        {scene.override_rules ||
        scene.hidden_truth ||
        scene.hidden_opportunities.length > 0 ||
        Object.keys(scene.local_state).length > 0 ? (
          <details className="group mt-2">
            <summary className="flex w-fit cursor-pointer items-center gap-1 text-[9.5px] uppercase tracking-[0.22em] text-muted-foreground/85 transition-colors hover:text-gold/70">
              <ChevronDown className="size-3 transition-transform group-open:rotate-180" />
              副本布景 · 隐藏真相 · 机缘（仅天道可见）
            </summary>
            <div className="mt-2 grid gap-2 rounded-sm border border-border/60 bg-ink-900/60 p-3 md:grid-cols-2">
              <div>
                <div className="text-[9px] uppercase tracking-[0.2em] text-muted-foreground/85">
                  临时规则
                </div>
                <p className="mt-1 text-[11px] leading-relaxed text-muted-foreground">
                  {scene.override_rules ?? '无特殊覆写'}
                </p>
              </div>
              <div>
                <div className="text-[9px] uppercase tracking-[0.2em] text-muted-foreground/85">
                  本场局部环境 / 场上物件
                </div>
                <pre className="mt-1 max-h-32 overflow-auto whitespace-pre-wrap text-[10px] leading-relaxed text-muted-foreground">
                  {Object.keys(scene.local_state).length === 0
                    ? '暂无局部布景'
                    : JSON.stringify(scene.local_state, null, 2)}
                </pre>
              </div>
              <div className="md:col-span-2">
                <div className="text-[9px] uppercase tracking-[0.2em] text-[hsl(var(--cinnabar-bright))]">
                  本场隐藏真相 · 绝不进入角色上下文
                </div>
                <p className="mt-1 whitespace-pre-wrap text-[11px] leading-relaxed text-muted-foreground">
                  {scene.hidden_truth ?? '本场无额外隐藏真相'}
                </p>
                {scene.secret_keywords.length > 0 ? (
                  <div className="mt-1 flex flex-wrap gap-1">
                    {scene.secret_keywords.map((word) => (
                      <Badge
                        key={word}
                        variant="cinnabar"
                        className="normal-case tracking-normal"
                      >
                        {word}
                      </Badge>
                    ))}
                  </div>
                ) : null}
              </div>
              <div className="space-y-1.5 md:col-span-2">
                <div className="text-[9px] uppercase tracking-[0.2em] text-muted-foreground/85">
                  隐藏机缘
                </div>
                {scene.hidden_opportunities.length === 0 ? (
                  <p className="text-[11px] text-muted-foreground/85">
                    本场未布置机缘
                  </p>
                ) : (
                  scene.hidden_opportunities.map((item) => (
                    <div key={item.id} className="text-[11px] leading-relaxed">
                      <span className="text-jade/90">{item.name}</span>
                      <span className="text-muted-foreground/85">
                        {' '}
                        · 触发：{item.trigger_condition}
                      </span>
                      <div className="text-[10px] text-gold/55">
                        奖励：{item.reward}
                      </div>
                    </div>
                  ))
                )}
              </div>
            </div>
          </details>
        ) : null}
      </div>

      {stageError && stageError.code !== 'SECRET_REVEAL_REQUIRED' ? (
        <div className="relative z-10 mx-4 mt-3 flex items-start gap-2.5 rounded-sm border border-cinnabar/40 bg-cinnabar/[0.07] px-3 py-2">
          <AlertTriangle className="mt-0.5 size-3.5 shrink-0 text-cinnabar" />
          <div className="min-w-0 flex-1">
            <p className="text-[11.5px] leading-relaxed text-[hsl(var(--cinnabar-bright))]">
              {stageError.message}
            </p>
            {stageError.source === 'inject' && stageError.status_code === 422 ? (
              <p className="mt-0.5 text-[10px] leading-relaxed text-muted-foreground">
                若为合法揭示，请改写为公开表述并在高级选项填写“揭示短语”；内心独白不能直接作为天道事件。
              </p>
            ) : null}
          </div>
          {stageError.source === 'turn' ? (
            <Button
              variant="ghost"
              size="sm"
              onClick={onRetry}
              disabled={busy || scene.status !== 'ACTIVE'}
              className="shrink-0 text-cinnabar hover:text-[hsl(var(--cinnabar-bright))]"
            >
              <RotateCcw className="size-3" />
              重试本轮
            </Button>
          ) : (
            <Button
              variant="ghost"
              size="sm"
              onClick={() => setSceneError(scene.scene_id, null)}
              className="shrink-0 text-muted-foreground hover:text-foreground"
            >
              <X className="size-3" />
              知道了
            </Button>
          )}
        </div>
      ) : null}

      <div
        ref={scrollRef}
        onScroll={(event) => {
          const node = event.currentTarget
          stickRef.current =
            node.scrollHeight - node.scrollTop - node.clientHeight < 90
        }}
        className="relative z-10 min-h-0 flex-1 overflow-y-auto px-5 py-5"
      >
        <div className="mx-auto max-w-3xl space-y-5">
          <div className="flex items-center gap-3 text-[9px] uppercase tracking-[0.24em] text-muted-foreground/85">
            <Separator className="flex-1 bg-border/60" />
            <span className="flex items-center gap-1">
              <Activity className="size-3" />
              舞台开场
            </span>
            <Separator className="flex-1 bg-border/60" />
          </div>

          {scene.events.length === 0 ? (
            <div className="rounded-sm border border-dashed border-border/70 px-4 py-8 text-center">
              <p className="font-display text-[14px] tracking-[0.1em] text-muted-foreground">
                幕布已启，尚无人开口。
              </p>
              <p className="mt-1 text-[11px] text-muted-foreground/85">
                点击底部「下一轮」让角色自主行动，或降下天道事件推动局势。
              </p>
            </div>
          ) : (
            scene.events.map((event, index) => {
              const isLatestUndoable = index === latestUndoableIndex
              return (
                <SceneEventCard
                  key={`${event.turn}-${event.type}`}
                  event={event}
                  scene={scene}
                  characters={characters}
                  showThoughts={showThoughts}
                  index={index}
                  canUndo={isLatestUndoable}
                  canRegenerate={
                    isLatestUndoable && event.type === 'CHARACTER_TURN'
                  }
                  busy={busy}
                  onUndo={onUndo}
                  onRegenerate={onRegenerate}
                />
              )
            })
          )}

          {pendingActor && !liveDraft && !liveEvent ? (
            <div className="animate-rise flex items-center gap-3 rounded-sm border border-gold/20 bg-gold/[0.04] px-4 py-3">
              <span className="relative flex size-2">
                <span className="absolute inline-flex size-full animate-ping rounded-full bg-gold/50" />
                <span className="relative inline-flex size-2 rounded-full bg-gold" />
              </span>
              <span className="text-[12px] tracking-wide text-gold/80">
                {pendingActor.actor_name} 正在权衡……
              </span>
              <span className="ml-auto font-mono text-[9.5px] text-muted-foreground/85">
                turn {pendingActor.turn}
              </span>
            </div>
          ) : null}

          {liveDraft && !liveEvent ? (
            <div className="animate-rise rounded-sm border border-gold/25 bg-surface p-3">
              <div className="flex items-center gap-2 font-display text-[13px] tracking-wide text-foreground/85">
                <CharacterAvatar
                  character={characters.find(
                    (item) => item.id === liveDraft.actor_id,
                  )}
                  fallbackName={liveDraft.actor_name}
                  fallbackId={liveDraft.actor_id}
                  size="sm"
                />
                {liveDraft.actor_name}
                <Badge
                  variant="secondary"
                  className="ml-1 px-1.5 py-0 text-[9px] font-normal text-gold/80"
                >
                  {liveDraft.speech
                    ? '发言中…'
                    : liveDraft.action_intent
                      ? '动作酝酿中…'
                      : '思考中…'}
                </Badge>
                <span className="ml-auto font-mono text-[9px] text-muted-foreground/85">
                  turn {liveDraft.turn}
                </span>
              </div>
              {showThoughts && liveDraft.thought ? (
                <p className="mt-2 rounded-sm border border-border/60 bg-ink-800/60 px-2.5 py-1.5 text-[11px] italic leading-relaxed text-muted-foreground">
                  {liveDraft.thought}
                  <span className="ml-0.5 inline-block h-3 w-1 animate-pulse bg-gold/60 align-middle" />
                </p>
              ) : null}
              {liveDraft.action_intent ? (
                <p className="mt-2 text-[11px] leading-relaxed text-muted-foreground">
                  {liveDraft.action_intent}
                </p>
              ) : null}
              {liveDraft.speech ? (
                <p className="mt-1.5 font-display text-[14px] leading-relaxed text-foreground/90">
                  “{liveDraft.speech}”
                </p>
              ) : null}
            </div>
          ) : null}

          {liveEvent ? (
            <div className="animate-rise rounded-sm border border-gold/25 bg-surface p-3">
              <div className="flex items-center gap-2 font-display text-[13px] tracking-wide text-foreground/85">
                <CharacterAvatar
                  character={characters.find(
                    (item) => item.id === liveEvent.actor_id,
                  )}
                  fallbackName={liveEvent.actor_name}
                  fallbackId={liveEvent.actor_id}
                  size="sm"
                />
                {liveEvent.actor_name}
                <span className="ml-auto font-mono text-[9px] text-muted-foreground/85">
                  turn {liveEvent.turn}
                </span>
              </div>
              {showThoughts ? (
                <p className="mt-2 rounded-sm border border-border/60 bg-ink-800/60 px-2.5 py-1.5 text-[11px] italic leading-relaxed text-muted-foreground">
                  {liveEvent.thought}
                </p>
              ) : null}
              <p className="mt-2 text-[11px] leading-relaxed text-muted-foreground">
                {liveEvent.action_intent}
              </p>
              <p className="mt-1.5 font-display text-[14px] leading-relaxed text-foreground/90">
                {liveEvent.speech ? `“${liveEvent.speech}”` : '沉默。'}
              </p>
              <div className="mt-2 rounded-sm border border-dashed border-gold/25 bg-ink-800/50 px-2.5 py-2">
                <div className="flex items-center gap-1.5 text-[9.5px] uppercase tracking-[0.2em] text-gold/70">
                  <Gavel className="size-3 text-gold/60" />
                  <span className="size-1 animate-pulse rounded-full bg-gold" />
                  裁判裁决中
                </div>
                {liveRefereeDraft?.text ? (
                  <p className="mt-1 text-[11.5px] leading-relaxed text-muted-foreground/85">
                    {liveRefereeDraft.text}
                    <span className="ml-0.5 inline-block h-3 w-1 animate-pulse bg-gold/60 align-middle" />
                  </p>
                ) : null}
              </div>
            </div>
          ) : null}

          {scene.status === 'SETTLED' ? (
            <div className="rounded-sm border border-border/70 bg-ink-800/50 px-4 py-3 text-center">
              <p className="text-[10px] uppercase tracking-[0.24em] text-muted-foreground/85">
                本场已结算
              </p>
              <p className="mt-1 text-[11px] leading-relaxed text-muted-foreground">
                可进入作家室将本场日志渲染为章节，或从时间轴开启新的余韵。
              </p>
            </div>
          ) : null}
        </div>
      </div>
    </div>
  )
}
