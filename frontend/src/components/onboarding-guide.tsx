import { BookOpenText, CheckCircle2, Circle, Compass, Plus, Settings2, Swords, X } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import { selectAnySceneBusy, useSandboxStore } from '@/store/sandbox-store'

interface OnboardingGuideProps {
  onQuickTimeskip: (days: number) => void
}

export function OnboardingGuide({ onQuickTimeskip }: OnboardingGuideProps) {
  const world = useSandboxStore((state) => state.world)
  const characters = useSandboxStore((state) => state.characters)
  const scenes = useSandboxStore((state) => state.scenes)
  const timeline = useSandboxStore((state) => state.timeline)
  const onboardingDismissed = useSandboxStore(
    (state) => state.onboardingDismissed,
  )
  const dismissOnboarding = useSandboxStore((state) => state.dismissOnboarding)
  const setWorldConfigOpen = useSandboxStore(
    (state) => state.setWorldConfigOpen,
  )
  const setTemplateOpen = useSandboxStore((state) => state.setTemplateOpen)
  const setCreateCharOpen = useSandboxStore((state) => state.setCreateCharOpen)
  const openCreateScene = useSandboxStore((state) => state.openCreateScene)
  const openTutorial = useSandboxStore((state) => state.openTutorial)
  const anySceneBusy = useSandboxStore(selectAnySceneBusy)
  const isTimeskipping = useSandboxStore((state) => state.isTimeskipping)
  const busy = isTimeskipping || anySceneBusy

  const shouldShow =
    !onboardingDismissed &&
    (characters.length < 2 || (scenes.length === 0 && timeline.length === 0))

  if (!shouldShow) return null

  const step1Done = world !== null
  const step2Done = characters.length >= 2
  const step3Done = scenes.length > 0 || timeline.length > 0

  return (
    <div className="mx-auto mb-6 max-w-4xl rounded-sm border border-gold/30 bg-gold/[0.04] p-4 shadow-[inset_0_0_24px_hsl(var(--gold)/0.05)]">
      <div className="flex items-start justify-between gap-3">
        <div>
          <div className="flex items-center gap-2 text-[10px] uppercase tracking-[0.26em] text-gold/80">
            <Compass className="size-3.5" />
            开书三步指引
          </div>
          <h3 className="mt-1 font-display text-[15px] tracking-[0.1em] text-foreground/90">
            从世界观到第一幕，随时可切换多题材剧本或 AI 灵感开书
          </h3>
        </div>
        <div className="flex shrink-0 items-center gap-1.5">
          <Button
            variant="outline"
            size="sm"
            onClick={() => openTutorial('README')}
            className="h-7 gap-1.5 border-gold/35 bg-gold/[0.06] px-2.5 text-[11px] text-gold hover:bg-gold/15"
          >
            <BookOpenText className="size-3.5" />
            查看图文教程
          </Button>
          <Button
            variant="ghost"
            size="icon-sm"
            onClick={dismissOnboarding}
            title="收起指引"
          >
            <X className="size-3.5" />
          </Button>
        </div>
      </div>

      <div className="mt-4 grid gap-3 md:grid-cols-3">
        <div
          className={cn(
            'flex flex-col justify-between rounded-sm border p-3',
            step1Done
              ? 'border-jade/35 bg-jade/[0.04]'
              : 'border-border/70 bg-ink-900/50',
          )}
        >
          <div>
            <div className="flex items-center gap-1.5 text-[11px] font-medium text-foreground/90">
              {step1Done ? (
                <CheckCircle2 className="size-3.5 text-jade" />
              ) : (
                <Circle className="size-3.5 text-gold/60" />
              )}
              <span>① 设定世界观 / 选剧本</span>
            </div>
            <p className="mt-1.5 text-[10.5px] leading-relaxed text-muted-foreground/70">
              当前世界：{world?.meta.title ?? '未配置'}。可切换内置权谋/悬疑剧本或 AI 从零创世。
            </p>
          </div>
          <div className="mt-3 flex flex-wrap gap-1.5">
            <Button
              variant="outline"
              size="sm"
              disabled={busy}
              onClick={() => setWorldConfigOpen(true)}
              className="h-7 gap-1 px-2 text-[10.5px]"
            >
              <Settings2 className="size-3" />
              世界设定
            </Button>
            <Button
              variant="outline"
              size="sm"
              disabled={busy}
              onClick={() => setTemplateOpen(true)}
              className="h-7 px-2 text-[10.5px]"
            >
              剧本管理
            </Button>
          </div>
        </div>

        <div
          className={cn(
            'flex flex-col justify-between rounded-sm border p-3',
            step2Done
              ? 'border-jade/35 bg-jade/[0.04]'
              : 'border-border/70 bg-ink-900/50',
          )}
        >
          <div>
            <div className="flex items-center gap-1.5 text-[11px] font-medium text-foreground/90">
              {step2Done ? (
                <CheckCircle2 className="size-3.5 text-jade" />
              ) : (
                <Circle className="size-3.5 text-gold/60" />
              )}
              <span>② 准备至少 2 名角色</span>
            </div>
            <p className="mt-1.5 text-[10.5px] leading-relaxed text-muted-foreground/70">
              当前角色：{characters.length} 人。支持手写或一句话灵感让 AI 自动补齐内核与初始关系。
            </p>
          </div>
          <div className="mt-3 flex flex-wrap gap-1.5">
            <Button
              variant="outline"
              size="sm"
              disabled={busy}
              onClick={() => setCreateCharOpen(true)}
              className="h-7 gap-1 px-2 text-[10.5px]"
            >
              <Plus className="size-3" />
              新建角色
            </Button>
          </div>
        </div>

        <div
          className={cn(
            'flex flex-col justify-between rounded-sm border p-3',
            step3Done
              ? 'border-jade/35 bg-jade/[0.04]'
              : 'border-border/70 bg-ink-900/50',
          )}
        >
          <div>
            <div className="flex items-center gap-1.5 text-[11px] font-medium text-foreground/90">
              {step3Done ? (
                <CheckCircle2 className="size-3.5 text-jade" />
              ) : (
                <Circle className="size-3.5 text-gold/60" />
              )}
              <span>③ 立即开演或快进日常</span>
            </div>
            <p className="mt-1.5 text-[10.5px] leading-relaxed text-muted-foreground/70">
              直接选用剧本预设开启第一幕副本，或先推进 7 天让角色在世界里攒够经历。
            </p>
          </div>
          <div className="mt-3 flex flex-wrap gap-1.5">
            <Button
              variant="gold"
              size="sm"
              disabled={busy || characters.length === 0}
              onClick={() => openCreateScene()}
              className="h-7 gap-1 px-2 text-[10.5px]"
            >
              <Swords className="size-3" />
              立即开演
            </Button>
            <Button
              variant="outline"
              size="sm"
              disabled={busy || characters.length === 0}
              onClick={() => onQuickTimeskip(7)}
              className="h-7 px-2 text-[10.5px]"
            >
              推进 7 天
            </Button>
          </div>
        </div>
      </div>
    </div>
  )
}
