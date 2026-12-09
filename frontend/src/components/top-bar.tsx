import {
  BookMarked,
  BookOpen,
  BookOpenText,
  CalendarClock,
  Clock3,
  Globe,
  Hourglass,
  Inbox,
  Keyboard,
  Moon,
  PanelLeft,
  RefreshCw,
  ScrollText,
  Sun,
  Swords,
} from 'lucide-react'
import { SystemMenu } from '@/components/system-menu'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Separator } from '@/components/ui/separator'
import { useTheme } from '@/hooks/use-theme'
import { urgencyLevel } from '@/lib/format'
import { cn } from '@/lib/utils'
import {
  selectAnySceneBusy,
  selectCurrentScene,
  useSandboxStore,
} from '@/store/sandbox-store'
import type { ActiveView } from '@/types/api'

interface TopBarProps {
  refreshing: boolean
  onRefresh: () => void
}

const VIEW_OPTIONS: Array<{
  value: ActiveView
  label: string
  icon: typeof ScrollText
}> = [
  { value: 'MACRO', label: '宏观日常', icon: ScrollText },
  { value: 'MICRO', label: '微观舞台', icon: Swords },
]

export function TopBar({ refreshing, onRefresh }: TopBarProps) {
  const world = useSandboxStore((state) => state.world)
  const activeView = useSandboxStore((state) => state.activeView)
  const setActiveView = useSandboxStore((state) => state.setActiveView)
  const setWriterOpen = useSandboxStore((state) => state.setWriterOpen)
  const setProposalsOpen = useSandboxStore((state) => state.setProposalsOpen)
  const setNarrativeOpen = useSandboxStore((state) => state.setNarrativeOpen)
  const setWorkbenchOpen = useSandboxStore((state) => state.setWorkbenchOpen)
  const proposals = useSandboxStore((state) => state.proposals)
  const commitments = useSandboxStore((state) => state.commitments)
  const setHotkeysOpen = useSandboxStore((state) => state.setHotkeysOpen)
  const openTutorial = useSandboxStore((state) => state.openTutorial)
  const leftDrawerOpen = useSandboxStore((state) => state.leftDrawerOpen)
  const setLeftDrawerOpen = useSandboxStore((state) => state.setLeftDrawerOpen)
  const scenes = useSandboxStore((state) => state.scenes)
  const currentScene = useSandboxStore(selectCurrentScene)
  const anySceneBusy = useSandboxStore(selectAnySceneBusy)
  const isTimeskipping = useSandboxStore((state) => state.isTimeskipping)
  const { theme, toggleTheme } = useTheme()
  // 任意舞台长请求或快进期间禁止刷新与开作家室，避免读半提交状态。
  const busy = anySceneBusy || isTimeskipping

  const activeScenes = scenes.filter((scene) => scene.status === 'ACTIVE')
  const suspendedScenes = scenes.filter(
    (scene) => scene.status === 'SUSPENDED',
  )
  const clockSourceScene =
    currentScene && currentScene.status !== 'SETTLED'
      ? currentScene
      : (activeScenes[0] ?? suspendedScenes[0])
  const pendingProposals = proposals.filter((p) => p.status === 'pending').length
  const currentDay = world?.clock.current_day ?? 1
  const urgentCommitments = commitments.filter(
    (cmt) =>
      cmt.status === 'pending' &&
      cmt.deadline_day - currentDay <= Math.max(cmt.warn_days_before, 0),
  )
  // 副本倒计时优先展示当前选中开放舞台，其次展示首个活跃/挂起舞台。
  const clocks = clockSourceScene?.ticking_clocks ?? []

  return (
    <header className="relative z-30 flex h-16 shrink-0 items-center gap-4 border-b border-border/80 bg-ink-900/75 px-4 backdrop-blur-xl">
      <div className="flex min-w-0 items-center gap-3">
        <Button
          variant="ghost"
          size="icon-sm"
          onClick={() => setLeftDrawerOpen(!leftDrawerOpen)}
          className="lg:hidden"
          title="展开 / 收起山河概览"
        >
          <PanelLeft className="size-4" />
        </Button>
        <span className="seal size-9 shrink-0 text-[13px] leading-none">
          道
        </span>
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <h1 className="truncate font-display text-[17px] tracking-[0.14em] text-foreground">
              {world?.meta.title ?? '天道沙盒'}
            </h1>
            <span className="hidden text-[10px] uppercase tracking-[0.24em] text-muted-foreground/85 lg:inline">
              天机阁
            </span>
          </div>
          <p className="truncate text-[10.5px] tracking-wide text-muted-foreground">
            {world?.meta.theme ?? '本地多 Agent 故事推演'}
          </p>
        </div>
      </div>

      <Separator orientation="vertical" className="h-8 shrink-0" />

      <div className="flex shrink-0 items-center gap-2.5">
        <Clock3 className="size-3.5 text-gold/70" />
        <div className="leading-tight">
          <div className="font-mono text-[13px] tracking-wide text-foreground/90">
            {world?.clock.time_desc ?? '—'}
          </div>
          <div className="text-[9.5px] uppercase tracking-[0.2em] text-muted-foreground">
            day {world?.clock.current_day ?? '—'}
          </div>
        </div>
      </div>

      <div className="hidden min-w-0 flex-1 items-center gap-2 overflow-x-auto no-scrollbar md:flex">
        {clocks.map((clock, index) => {
          const urgency = urgencyLevel(clock.remaining_hours)
          return (
            <div key={clock.id} className="flex shrink-0 items-center gap-2">
              {index > 0 ? (
                <span className="text-gold/25">◆</span>
              ) : null}
              <Badge
                variant={
                  urgency === 'critical'
                    ? 'cinnabar'
                    : urgency === 'tense'
                      ? 'default'
                      : 'secondary'
                }
                className={cn(
                  'gap-1.5 whitespace-nowrap py-1 normal-case tracking-normal',
                  urgency === 'critical' && 'animate-pulse-soft',
                )}
              >
                <Hourglass className="size-3" />
                <span className="max-w-[190px] truncate">{clock.name}</span>
                <span className="font-mono tabular-nums text-[10px] opacity-80">
                  {clock.remaining_hours}h
                </span>
              </Badge>
            </div>
          )
        })}
        {clocks.length === 0 && urgentCommitments.length === 0 ? (
          <span className="text-[11px] tracking-wide text-muted-foreground/85">
            无倒计时 · 山河暂安
          </span>
        ) : null}
        {urgentCommitments.map((cmt) => {
          const daysLeft = cmt.deadline_day - currentDay
          return (
            <button
              key={cmt.id}
              type="button"
              onClick={() => setNarrativeOpen(true)}
              className="shrink-0"
              title="点击管理世界级约定"
            >
              <Badge
                variant={daysLeft <= 0 ? 'cinnabar' : 'default'}
                className="gap-1.5 whitespace-nowrap py-1 normal-case tracking-normal"
              >
                <CalendarClock className="size-3" />
                <span className="max-w-[160px] truncate">{cmt.title}</span>
                <span className="font-mono text-[10px]">
                  {daysLeft <= 0 ? '今日期至' : `${daysLeft}d`}
                </span>
              </Badge>
            </button>
          )
        })}
      </div>

      <div className="ml-auto flex shrink-0 items-center gap-2">
        {activeScenes.length > 0 ? (
          <Badge
            variant="jade"
            className="hidden normal-case tracking-normal lg:inline-flex"
          >
            <span className="size-1.5 animate-pulse rounded-full bg-jade" />
            {activeScenes.length === 1
              ? '场次进行中'
              : `${activeScenes.length} 场并行中`}
          </Badge>
        ) : null}
        {suspendedScenes.length > 0 ? (
          <Badge
            variant="secondary"
            className="hidden normal-case tracking-normal text-amber-700 dark:text-amber-300 lg:inline-flex"
          >
            {suspendedScenes.length} 场挂起
          </Badge>
        ) : null}

        <div className="flex items-center rounded-sm border border-border bg-ink-800/80 p-0.5">
          {VIEW_OPTIONS.map((option) => {
            const Icon = option.icon
            const active = activeView === option.value
            return (
              <button
                key={option.value}
                type="button"
                onClick={() => setActiveView(option.value)}
                className={cn(
                  'flex h-7 items-center gap-1.5 rounded-[2px] px-2.5 text-[11.5px] tracking-wide transition-colors',
                  active
                    ? 'bg-gold/10 text-gold shadow-[inset_0_0_12px_hsl(var(--gold)/0.08)]'
                    : 'text-muted-foreground hover:text-foreground',
                )}
              >
                <Icon className="size-3.5" />
                {option.label}
              </button>
            )
          })}
        </div>

        <SystemMenu />

        <Button
          variant="outline"
          size="sm"
          onClick={() => setWorkbenchOpen(true)}
          disabled={busy}
          title="大世界工作台：实体索引 / 舆图 / 关系图谱 / AI 设定导入"
          className="gap-1.5"
        >
          <Globe className="size-3.5" />
          <span className="hidden lg:inline">大世界</span>
        </Button>

        <Button
          variant="outline"
          size="sm"
          onClick={() => setNarrativeOpen(true)}
          disabled={busy}
          title="叙事脉络：卷 / 弧线 / 约定 / 伏笔"
          className="gap-1.5"
        >
          <BookMarked className="size-3.5" />
          <span className="hidden lg:inline">脉络</span>
        </Button>

        <Button
          variant="outline"
          size="sm"
          onClick={() => setProposalsOpen(true)}
          disabled={busy}
          title="查看待审批天道提案队列"
          className="relative gap-1.5"
        >
          <Inbox className="size-3.5" />
          <span className="hidden md:inline">提案</span>
          {pendingProposals > 0 ? (
            <Badge
              variant="cinnabar"
              className="px-1.5 py-0 font-mono text-[9.5px]"
            >
              {pendingProposals}
            </Badge>
          ) : null}
        </Button>

        <Button
          variant="outline"
          size="sm"
          onClick={() => openTutorial()}
          title="使用手册：从入门到精通图文教程（H）"
          className="gap-1.5"
        >
          <BookOpenText className="size-3.5 text-gold/85" />
          <span className="hidden md:inline">手册</span>
        </Button>

        <Button
          variant="ghost"
          size="icon-sm"
          onClick={toggleTheme}
          title={
            theme === 'dark'
              ? '切换浅色模式（素卷护眼）'
              : '切换深色模式（青墨）'
          }
          aria-label={
            theme === 'dark'
              ? '切换浅色模式（素卷护眼）'
              : '切换深色模式（青墨）'
          }
        >
          {theme === 'dark' ? (
            <Sun className="size-3.5 text-gold" />
          ) : (
            <Moon className="size-3.5" />
          )}
        </Button>

        <Button
          variant="ghost"
          size="icon-sm"
          onClick={() => setHotkeysOpen(true)}
          title="快捷键速查（?）"
        >
          <Keyboard className="size-3.5" />
        </Button>

        <Button
          variant="ghost"
          size="icon-sm"
          onClick={onRefresh}
          disabled={refreshing || busy}
          title={busy ? '推演 / 结算 / 快进进行中，暂不能刷新' : '重新读取存档'}
        >
          <RefreshCw className={cn('size-3.5', refreshing && 'animate-spin')} />
        </Button>

        <Button
          variant="outline"
          size="sm"
          onClick={() => setWriterOpen(true)}
          disabled={busy}
          title={busy ? '推演 / 结算 / 快进进行中，暂不能进入作家室' : undefined}
          className="gap-1.5"
        >
          <BookOpen className="size-3.5" />
          <span className="hidden sm:inline">作家室</span>
        </Button>

        <div
          className="flex items-center gap-1.5 pl-1"
          title={world ? '后端已连接' : '等待后端连接'}
        >
          <span
            className={cn(
              'size-1.5 rounded-full',
              world
                ? 'bg-jade shadow-[0_0_8px_hsl(var(--jade))]'
                : 'bg-cinnabar',
            )}
          />
          <span className="hidden text-[9px] uppercase tracking-[0.2em] text-muted-foreground xl:inline">
            {world ? 'linked' : 'offline'}
          </span>
        </div>
      </div>
    </header>
  )
}
