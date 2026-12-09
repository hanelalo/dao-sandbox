import {
  ArrowUpRight,
  CalendarDays,
  Flame,
  Hourglass,
  Inbox,
  Plus,
  ScrollText,
  Sparkles,
  Swords,
} from 'lucide-react'
import { CharacterAvatar } from '@/components/character-avatar'
import { OnboardingGuide } from '@/components/onboarding-guide'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Progress } from '@/components/ui/progress'
import { formatDate, formatUsageBrief } from '@/lib/format'
import { cn } from '@/lib/utils'
import { useSandboxStore } from '@/store/sandbox-store'
import type { ConflictHook, DailyBrief, TimelineEntry } from '@/types/api'

interface MacroTimelineProps {
  onQuickTimeskip: (days: number) => void
}

export function MacroTimeline({ onQuickTimeskip }: MacroTimelineProps) {
  const timeline = useSandboxStore((state) => state.timeline)
  const characters = useSandboxStore((state) => state.characters)
  const proposals = useSandboxStore((state) => state.proposals)
  const setProposalsOpen = useSandboxStore((state) => state.setProposalsOpen)
  const openCreateScene = useSandboxStore((state) => state.openCreateScene)
  const world = useSandboxStore((state) => state.world)
  const timeskipUsage = useSandboxStore((state) => state.timeskipUsage)

  const pendingProposals = proposals.filter((p) => p.status === 'pending').length

  const openFromHook = (hook: ConflictHook) => {
    openCreateScene({
      participants: hook.participant_ids,
      location: hook.location_name,
      location_id: hook.location_id ?? null,
      mode: 'DUNGEON',
      initial_conflict: hook.initial_conflict,
      hidden_truth: hook.suggested_hidden_truth ?? '',
      reason: `由第 ${hook.created_day} 天冲突钩子「${hook.title}」一键开台`,
    })
  }

  const pullIntoStage = (entry: TimelineEntry, brief: DailyBrief) => {
    const character = characters.find((item) => item.id === brief.character_id)
    openCreateScene({
      participants: [brief.character_id],
      location: character?.location ?? '',
      mode: 'NORMAL',
      initial_conflict: `围绕${brief.name}的日常出现异动：${brief.brief}`,
      reason: `由第 ${entry.start_day}–${entry.end_day} 天的日常简报拉入舞台`,
    })
  }

  return (
    <div className="flex h-full flex-col">
      <div className="flex shrink-0 items-end justify-between gap-4 border-b border-border/70 bg-ink-900/40 px-6 py-4">
        <div>
          <div className="flex items-center gap-2 text-[9.5px] uppercase tracking-[0.28em] text-muted-foreground/50">
            <ScrollText className="size-3" />
            Macro Chronicle
          </div>
          <h2 className="mt-1 font-display text-xl tracking-[0.14em] text-foreground/90">
            山河流光 · 日常时间轴
          </h2>
          <p className="mt-0.5 text-[11px] text-muted-foreground/55">
            {world?.meta.tone ?? '冷峻写实'} · 每次快进都会让全体角色自行生活
          </p>
          {timeskipUsage ? (
            <p className="mt-1 flex items-center gap-1 font-mono text-[9px] text-gold/50">
              <Sparkles className="size-2.5" />
              本次快进 {formatUsageBrief(timeskipUsage)}
            </p>
          ) : null}
        </div>
        <div className="flex items-center gap-3">
          <div className="text-right">
            <div className="font-mono text-2xl tabular-nums text-gold/85">
              {timeline.length}
            </div>
            <div className="text-[9px] uppercase tracking-[0.2em] text-muted-foreground/40">
              chronicles
            </div>
          </div>
          <Button variant="ghost" size="icon-sm" onClick={() => openCreateScene()}>
            <Plus className="size-3.5" />
          </Button>
        </div>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-6 py-6">
        <OnboardingGuide onQuickTimeskip={onQuickTimeskip} />
        {pendingProposals > 0 ? (
          <div className="mx-auto mb-5 flex max-w-4xl items-center justify-between gap-3 rounded-sm border border-gold/35 bg-gold/[0.06] px-4 py-2.5">
            <div className="flex items-center gap-2 text-[12px] text-foreground/90">
              <Inbox className="size-4 text-gold" />
              当前有{' '}
              <span className="font-mono font-semibold text-gold">
                {pendingProposals}
              </span>{' '}
              条高影响天道提案（死亡 / 易主 / 破境 / 势力 / 公开化）等待审批
            </div>
            <Button
              variant="gold"
              size="sm"
              onClick={() => setProposalsOpen(true)}
            >
              前往提案队列
            </Button>
          </div>
        ) : null}
        {timeline.length === 0 ? (
          <div className="mx-auto flex max-w-xl flex-col items-center justify-center py-20 text-center">
            <div className="relative flex size-20 items-center justify-center">
              <span className="absolute inset-0 rounded-full border border-gold/15" />
              <span className="absolute inset-3 rounded-full border border-gold/10" />
              <Hourglass className="size-7 text-gold/40" />
            </div>
            <h3 className="mt-5 font-display text-lg tracking-[0.14em] text-foreground/75">
              时间尚未流动
            </h3>
            <p className="mt-2 max-w-sm text-[12px] leading-relaxed text-muted-foreground/55">
              在底部操作台点击「推进 7 天」或「推进 30 天」，让角色在世界里自行活过一段日子，再决定把谁推上舞台。
            </p>
          </div>
        ) : (
          <div className="relative mx-auto max-w-4xl">
            <div className="absolute bottom-6 left-[15px] top-2 w-px bg-gradient-to-b from-gold/40 via-border to-transparent md:left-[19px]" />

            <div className="space-y-6">
              {timeline.map((entry, entryIndex) => (
                <article
                  key={entry.id}
                  className="animate-rise relative pl-10 md:pl-14"
                  style={{ animationDelay: `${Math.min(entryIndex, 6) * 60}ms` }}
                >
                  <span
                    className={cn(
                      'absolute left-0 top-3 flex size-8 items-center justify-center rounded-full border bg-ink-900 md:size-10',
                      entryIndex === 0
                        ? 'border-gold/50 text-gold shadow-gold'
                        : 'border-border/80 text-muted-foreground/50',
                    )}
                  >
                    <CalendarDays className="size-3.5 md:size-4" />
                  </span>

                  <div className="rounded-sm border border-border/75 panel-surface p-4">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-[12px] tabular-nums text-gold/80">
                        第 {entry.start_day} → {entry.end_day} 天
                      </span>
                      <Badge variant="secondary" className="normal-case tracking-normal">
                        +{entry.days_elapsed}d
                      </Badge>
                      {entry.sim_stats ? (
                        <Badge variant="jade" className="font-mono text-[9.5px] normal-case">
                          模拟 {entry.sim_stats.actual_calls}/{entry.sim_stats.budget_max_calls} 次
                        </Badge>
                      ) : null}
                      <span className="text-[10px] text-muted-foreground/50">
                        {entry.time_desc}
                      </span>
                      <span className="ml-auto font-mono text-[9px] text-muted-foreground/30">
                        {formatDate(entry.created_at)}
                      </span>
                    </div>

                    {entry.faction_updates && entry.faction_updates.length > 0 ? (
                      <div className="mt-3 space-y-1.5 rounded-sm border border-border/60 bg-white/[0.015] p-2.5">
                        <div className="text-[9.5px] uppercase tracking-[0.2em] text-gold/75">
                          势力意志动向（L2）
                        </div>
                        <div className="grid gap-1.5 md:grid-cols-2">
                          {entry.faction_updates.map((fu) => (
                            <div
                              key={fu.faction_id}
                              className="text-[11px] leading-relaxed text-muted-foreground/85"
                            >
                              <span className="font-medium text-foreground/90">
                                【{fu.faction_name}】
                              </span>
                              {fu.summary}
                            </div>
                          ))}
                        </div>
                      </div>
                    ) : null}

                    {entry.conflict_hooks && entry.conflict_hooks.length > 0 ? (
                      <div className="mt-3 space-y-2">
                        <div className="flex items-center gap-1.5 text-[9.5px] uppercase tracking-[0.2em] text-[hsl(var(--cinnabar-bright))]">
                          <Swords className="size-3" />
                          冲突钩子 · 可一键预填开台
                        </div>
                        <div className="grid gap-2 md:grid-cols-2">
                          {entry.conflict_hooks.map((hook) => (
                            <div
                              key={hook.id}
                              className="rounded-sm border border-cinnabar/35 bg-cinnabar/[0.05] p-2.5"
                            >
                              <div className="flex items-center justify-between gap-2">
                                <span className="text-[12px] font-medium text-foreground/90">
                                  {hook.title}
                                </span>
                                <Badge variant="cinnabar" className="text-[9px]">
                                  P{hook.priority}
                                </Badge>
                              </div>
                              <p className="mt-1 text-[11px] leading-relaxed text-muted-foreground/80">
                                {hook.initial_conflict}
                              </p>
                              <div className="mt-2 flex items-center justify-between">
                                <span className="text-[10px] text-muted-foreground/55">
                                  {hook.location_name} · {hook.participant_ids.length} 人
                                </span>
                                <Button
                                  variant="gold"
                                  size="sm"
                                  className="h-6 px-2 text-[10.5px]"
                                  onClick={() => openFromHook(hook)}
                                >
                                  <Flame className="size-3" />
                                  一键开台
                                </Button>
                              </div>
                            </div>
                          ))}
                        </div>
                      </div>
                    ) : null}

                    <div className="mt-3 grid gap-2 md:grid-cols-2">
                      {entry.briefs.map((brief) => {
                        const character = characters.find(
                          (item) => item.id === brief.character_id,
                        )
                        const bottleneck =
                          brief.bottleneck_locked ||
                          character?.progression.bottleneck.locked

                        return (
                          <div
                            key={brief.character_id}
                            className="group rounded-sm border border-border/60 bg-white/[0.015] p-3 transition-colors hover:border-gold/25"
                          >
                            <div className="flex items-center justify-between gap-2">
                              <div className="flex items-center gap-2">
                                <CharacterAvatar
                                  character={character}
                                  fallbackName={brief.name}
                                  fallbackId={brief.character_id}
                                  size="xs"
                                />
                                <span className="font-display text-[13px] tracking-wide text-foreground/90">
                                  {brief.name}
                                </span>
                                {bottleneck ? (
                                  <Badge variant="cinnabar" className="normal-case">
                                    <Hourglass className="size-2.5" />
                                    瓶颈
                                  </Badge>
                                ) : null}
                              </div>
                              <span className="font-mono text-[10px] text-muted-foreground/50">
                                {brief.exp_progress}%
                              </span>
                            </div>
                            <p className="mt-1.5 text-[11.5px] leading-relaxed text-muted-foreground/75">
                              {brief.brief}
                            </p>
                            <div className="mt-2 flex items-center gap-2">
                              <Progress
                                value={brief.exp_progress}
                                className="h-1 flex-1"
                              />
                              <span className="font-mono text-[9px] text-jade/70">
                                +{brief.exp_gained}
                              </span>
                            </div>
                            <div className="mt-2 flex items-center justify-between">
                              <span className="text-[9px] uppercase tracking-[0.18em] text-muted-foreground/35">
                                {character?.progression.tier ?? '修为未知'}
                              </span>
                              <button
                                type="button"
                                onClick={() => pullIntoStage(entry, brief)}
                                className="flex items-center gap-1 text-[10px] text-gold/60 opacity-70 transition-all hover:text-gold group-hover:opacity-100"
                              >
                                <Sparkles className="size-2.5" />
                                拉入舞台
                                <ArrowUpRight className="size-2.5" />
                              </button>
                            </div>
                          </div>
                        )
                      })}
                    </div>
                  </div>
                </article>
              ))}
            </div>

            <div className="mt-8 flex justify-center">
              <span className="flex items-center gap-2 text-[9px] uppercase tracking-[0.26em] text-muted-foreground/30">
                <span className="h-px w-8 bg-border" />
                更早的时光已封存
                <span className="h-px w-8 bg-border" />
              </span>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
