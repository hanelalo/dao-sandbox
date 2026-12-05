import {
  Eye,
  Gavel,
  Quote,
  Sparkles,
  UserRound,
} from 'lucide-react'
import type { CSSProperties } from 'react'
import { Badge } from '@/components/ui/badge'
import { cn } from '@/lib/utils'
import type { Character, Scene, SceneEvent } from '@/types/api'

interface SceneEventCardProps {
  event: SceneEvent
  scene: Scene | null
  characters: Character[]
  showThoughts: boolean
  index: number
}

function stateDiffChips(event: SceneEvent, characters: Character[]) {
  const nameOf = (id: string) =>
    characters.find((item) => item.id === id)?.immutable_core.name ?? id
  const chips: Array<{ key: string; label: string; tone: 'jade' | 'cinnabar' | 'secondary' }> = []
  for (const [name, value] of Object.entries(
    event.state_diff.scene_local_state,
  )) {
    const rendered =
      typeof value === 'string' ? value : JSON.stringify(value)
    chips.push({
      key: `local-${name}`,
      label: `${name} → ${rendered}`,
      tone: 'jade',
    })
  }
  for (const [characterId, change] of Object.entries(
    event.state_diff.character_updates,
  )) {
    if (change.hp) {
      chips.push({
        key: `hp-${characterId}`,
        label: `${nameOf(characterId)} 伤势：${change.hp}`,
        tone: 'cinnabar',
      })
    }
    if (change.alive === false) {
      chips.push({
        key: `dead-${characterId}`,
        label: `${nameOf(characterId)} 陨落`,
        tone: 'cinnabar',
      })
    }
    if (change.debuffs && change.debuffs.length > 0) {
      chips.push({
        key: `debuff-${characterId}`,
        label: `${nameOf(characterId)}：${change.debuffs.join('、')}`,
        tone: 'secondary',
      })
    }
    if (change.inventory_add && change.inventory_add.length > 0) {
      chips.push({
        key: `inv-add-${characterId}`,
        label: `${nameOf(characterId)} 获得：${change.inventory_add.join('、')}`,
        tone: 'jade',
      })
    }
    if (change.inventory_remove && change.inventory_remove.length > 0) {
      chips.push({
        key: `inv-remove-${characterId}`,
        label: `${nameOf(characterId)} 失去：${change.inventory_remove.join('、')}`,
        tone: 'cinnabar',
      })
    }
  }
  for (const rumor of event.state_diff.new_public_rumors) {
    chips.push({
      key: `rumor-${rumor}`,
      label: `天下传闻：${rumor}`,
      tone: 'secondary',
    })
  }
  return chips
}

export function SceneEventCard({
  event,
  scene,
  characters,
  showThoughts,
  index,
}: SceneEventCardProps) {
  const style: CSSProperties = {
    animationDelay: `${Math.min(index, 8) * 35}ms`,
  }

  if (event.type === 'DIVINE_INJECT') {
    const visibleLabel =
      event.visible_to === null
        ? '全场广播'
        : event.visible_to.length === 0
          ? '无人可见'
          : `仅 ${event.visible_to.length} 人可见`
    return (
      <div className="animate-rise" style={style}>
        <div className="gold-banner rounded-sm px-4 py-3 pr-16">
          <div className="flex items-center gap-2">
            <Sparkles className="size-3.5 text-gold" />
            <span className="text-[10px] uppercase tracking-[0.26em] text-gold/80">
              天道降临 · 第 {event.turn} 轮
            </span>
            <span className="ml-auto text-[9.5px] tracking-wide text-gold/50">
              {visibleLabel}
            </span>
          </div>
          <p className="mt-1.5 font-display text-[14px] leading-relaxed text-[hsl(var(--gold))] text-shadow-gold">
            {event.referee_result}
          </p>
          {event.revealed_phrases.length > 0 ? (
            <div className="mt-2 flex flex-wrap gap-1">
              {event.revealed_phrases.map((phrase) => (
                <Badge key={phrase} variant="secondary" className="normal-case">
                  揭示：{phrase}
                </Badge>
              ))}
            </div>
          ) : null}
        </div>
      </div>
    )
  }

  const opportunity = event.triggered_opportunity_id
    ? scene?.hidden_opportunities.find(
        (item) => item.id === event.triggered_opportunity_id,
      )
    : null
  const chips = stateDiffChips(event, characters)

  return (
    <article className="animate-rise" style={style}>
      <div className="mb-2 flex items-center gap-2">
        <span className="flex size-5 items-center justify-center rounded-full border border-gold/25 bg-gold/[0.06] font-mono text-[9px] text-gold/70">
          {event.turn}
        </span>
        <span className="flex items-center gap-1.5 font-display text-[13px] tracking-[0.08em] text-foreground/85">
          <UserRound className="size-3 text-muted-foreground/60" />
          {event.actor_name ?? event.actor_id ?? '未知角色'}
        </span>
        <div className="hairline h-px flex-1" />
        {opportunity ? (
          <Badge variant="jade" className="normal-case">
            <Sparkles className="size-2.5" />
            机缘 · {opportunity.name}
          </Badge>
        ) : null}
      </div>

      <div className="space-y-2 pl-7">
        {showThoughts && event.private_thought ? (
          <details className="group rounded-sm border border-border/70 bg-ink-800/60">
            <summary className="flex cursor-pointer select-none items-center gap-1.5 px-2.5 py-1.5 text-[10px] tracking-[0.16em] text-muted-foreground/60 transition-colors hover:text-muted-foreground">
              <Eye className="size-2.5" />
              内心独白
              <span className="text-[9px] opacity-50 group-open:hidden">
                · 点击窥探
              </span>
            </summary>
            <p className="border-t border-border/50 px-2.5 py-2 text-[11.5px] italic leading-relaxed text-muted-foreground/75">
              {event.private_thought}
            </p>
          </details>
        ) : null}

        {event.action_intent ? (
          <div className="flex gap-2 text-[11px] leading-relaxed">
            <span className="mt-0.5 shrink-0 rounded-[2px] border border-border/80 px-1 py-px text-[9px] tracking-[0.14em] text-muted-foreground/50">
              动作
            </span>
            <span className="text-muted-foreground/80">
              {event.action_intent}
            </span>
          </div>
        ) : null}

        <div className="relative rounded-sm border border-border/70 bg-white/[0.025] px-3.5 py-2.5">
          <Quote className="absolute right-2.5 top-2 size-4 text-gold/15" />
          {event.speech && event.speech.trim().length > 0 ? (
            <p className="pr-6 font-display text-[14.5px] leading-relaxed tracking-[0.02em] text-foreground/95">
              “{event.speech}”
            </p>
          ) : (
            <p className="pr-6 text-[11.5px] italic text-muted-foreground/40">
              沉默。
            </p>
          )}
        </div>

        <div className="rounded-sm border border-dashed border-border/80 bg-ink-800/40 px-3 py-2">
          <div className="flex items-center gap-1.5">
            <Gavel className="size-3 text-gold/50" />
            <span className="text-[9px] uppercase tracking-[0.24em] text-muted-foreground/50">
              裁判 · 客观结果
            </span>
          </div>
          <p className="mt-1 text-[11.5px] leading-relaxed text-muted-foreground/80">
            {event.referee_result}
          </p>
          {chips.length > 0 ? (
            <div className="mt-2 flex flex-wrap gap-1">
              {chips.map((chip) => (
                <Badge
                  key={chip.key}
                  variant={chip.tone}
                  className={cn('normal-case tracking-normal')}
                >
                  {chip.label}
                </Badge>
              ))}
            </div>
          ) : null}
        </div>
      </div>
    </article>
  )
}
