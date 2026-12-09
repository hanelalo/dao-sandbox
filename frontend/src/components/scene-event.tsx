import {
  AlertTriangle,
  Dices,
  Eye,
  Gavel,
  Quote,
  Sparkles,
  Undo2,
  X,
} from 'lucide-react'
import { useState, type CSSProperties } from 'react'
import {
  CharacterAvatar,
  getAccentPalette,
  resolveAccentColor,
} from '@/components/character-avatar'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { cn } from '@/lib/utils'
import type { Character, Scene, SceneEvent } from '@/types/api'

interface SceneEventCardProps {
  event: SceneEvent
  scene: Scene | null
  characters: Character[]
  showThoughts: boolean
  index: number
  canUndo?: boolean
  canRegenerate?: boolean
  busy?: boolean
  onUndo?: () => void
  onRegenerate?: (options: {
    forcedActorId?: string | null
    directorNote?: string | null
  }) => void
}

function stateDiffChips(event: SceneEvent, characters: Character[]) {
  const nameOf = (id: string) =>
    characters.find((item) => item.id === id)?.immutable_core.name ?? id
  const chips: Array<{
    key: string
    label: string
    tone: 'jade' | 'cinnabar' | 'secondary'
  }> = []
  for (const [name, value] of Object.entries(
    event.state_diff.scene_local_state,
  )) {
    const rendered = typeof value === 'string' ? value : JSON.stringify(value)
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
  for (const move of event.state_diff.location_moves ?? []) {
    chips.push({
      key: `move-${move.character_id}-${move.to_location_id}`,
      label: `${nameOf(move.character_id)} 移动 → ${move.to_location_id}`,
      tone: 'jade',
    })
  }
  for (const rc of event.state_diff.realm_changes ?? []) {
    if (rc.stage_delta) {
      chips.push({
        key: `realm-${rc.character_id}`,
        label: `${nameOf(rc.character_id)} 境界 ${rc.stage_delta > 0 ? '+' : ''}${rc.stage_delta} 级`,
        tone: 'jade',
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
  canUndo = false,
  canRegenerate = false,
  busy = false,
  onUndo,
  onRegenerate,
}: SceneEventCardProps) {
  const [regenOpen, setRegenOpen] = useState(false)
  const [directorNote, setDirectorNote] = useState('')
  const [keepSameActor, setKeepSameActor] = useState(true)

  const style: CSSProperties = {
    animationDelay: `${Math.min(index, 8) * 35}ms`,
  }

  const submitRegenerate = () => {
    if (!onRegenerate) return
    const forcedActorId =
      keepSameActor && event.actor_id ? event.actor_id : null
    onRegenerate({
      forcedActorId,
      directorNote: directorNote.trim() || null,
    })
    setRegenOpen(false)
    setDirectorNote('')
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
        <div className="gold-banner rounded-sm px-4 py-3">
          <div className="flex items-center gap-2">
            <Sparkles className="size-3.5 text-gold" />
            <span className="text-[10px] uppercase tracking-[0.26em] text-gold/80">
              天道降临 · 第 {event.turn} 轮
            </span>
            <span className="ml-auto text-[9.5px] tracking-wide text-gold/50">
              {visibleLabel}
            </span>
            {canUndo && onUndo ? (
              <Button
                variant="ghost"
                size="sm"
                disabled={busy}
                onClick={onUndo}
                className="h-6 gap-1 px-1.5 text-[10px] text-gold/70 hover:text-gold"
                title="撤回此条天道事件"
              >
                <Undo2 className="size-3" />
                撤回
              </Button>
            ) : null}
          </div>
          <p className="mt-1.5 font-display text-[14px] leading-relaxed text-[hsl(var(--gold))] text-shadow-gold">
            {event.referee_result}
          </p>
          {event.fate_dice ? (
            <div className="mt-1.5 flex items-center gap-1.5">
              <Badge variant="outline" className="text-[9.5px] normal-case">
                <Dices className="mr-1 size-2.5" />
                命运骰：{event.fate_dice.tier}（{event.fate_dice.effective_roll}）
              </Badge>
            </div>
          ) : null}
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
  const actorChar = event.actor_id
    ? characters.find((item) => item.id === event.actor_id)
    : undefined
  const actorPalette = getAccentPalette(
    resolveAccentColor(
      actorChar ?? { id: event.actor_id ?? 'char_unknown', visual: null },
    ),
  )

  return (
    <article className="animate-rise" style={style}>
      <div className="mb-2 flex items-center gap-2">
        <span className="flex size-5 items-center justify-center rounded-full border border-gold/25 bg-gold/[0.06] font-mono text-[9px] text-gold/70">
          {event.turn}
        </span>
        <span className="flex items-center gap-2 font-display text-[13px] tracking-[0.08em] text-foreground/85">
          <CharacterAvatar
            character={actorChar}
            fallbackName={event.actor_name ?? event.actor_id ?? '未'}
            fallbackId={event.actor_id ?? 'char_unknown'}
            size="sm"
          />
          <span className={actorPalette.text}>
            {event.actor_name ?? event.actor_id ?? '未知角色'}
          </span>
        </span>
        <div className="hairline h-px flex-1" />
        {opportunity ? (
          <Badge variant="jade" className="normal-case">
            <Sparkles className="size-2.5" />
            机缘 · {opportunity.name}
          </Badge>
        ) : null}
        {canRegenerate && onRegenerate ? (
          <Button
            variant="ghost"
            size="sm"
            disabled={busy}
            onClick={() => setRegenOpen((value) => !value)}
            className="h-6 gap-1 px-1.5 text-[10px] text-muted-foreground/70 hover:text-gold"
            title="重骰本轮（支持附带导演微调指令）"
          >
            <Dices className="size-3" />
            重骰
          </Button>
        ) : null}
        {canUndo && onUndo ? (
          <Button
            variant="ghost"
            size="sm"
            disabled={busy}
            onClick={onUndo}
            className="h-6 gap-1 px-1.5 text-[10px] text-muted-foreground/70 hover:text-cinnabar"
            title="撤回本轮并还原血量、物品、局部布景、倒计时与传闻"
          >
            <Undo2 className="size-3" />
            撤回
          </Button>
        ) : null}
      </div>

      {regenOpen && canRegenerate && onRegenerate ? (
        <div className="mb-2 ml-7 space-y-2 rounded-sm border border-gold/30 bg-gold/[0.05] p-2.5">
          <div className="flex items-center justify-between gap-2">
            <span className="text-[10px] tracking-wide text-gold/80">
              重骰第 {event.turn} 轮 · 可选导演微调指令（仅本轮生效，失败不覆盖原轮）
            </span>
            <button
              type="button"
              onClick={() => setRegenOpen(false)}
              className="text-muted-foreground/60 hover:text-foreground"
              aria-label="关闭重骰面板"
            >
              <X className="size-3" />
            </button>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Input
              value={directorNote}
              onChange={(e) => setDirectorNote(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey) {
                  e.preventDefault()
                  submitRegenerate()
                }
              }}
              placeholder="例：语气更强硬，不要退让，直接逼问玉瓶来历（可留空）"
              className="h-8 flex-1 text-[11.5px]"
              maxLength={300}
            />
            <label className="flex cursor-pointer items-center gap-1 text-[10px] text-muted-foreground/75">
              <input
                type="checkbox"
                checked={keepSameActor}
                onChange={(e) => setKeepSameActor(e.target.checked)}
                className="accent-[hsl(var(--gold))]"
              />
              保持同角色
            </label>
            <Button
              variant="gold"
              size="sm"
              disabled={busy}
              onClick={submitRegenerate}
              className="h-8 gap-1"
            >
              <Dices className="size-3" />
              确认重骰
            </Button>
          </div>
        </div>
      ) : null}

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

        <div
          className={cn(
            'relative rounded-sm border border-border/70 border-l-2 bg-white/[0.025] px-3.5 py-2.5',
            actorPalette.border,
          )}
        >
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
          <div className="flex flex-wrap items-center gap-1.5">
            <Gavel className="size-3 text-gold/50" />
            <span className="text-[9px] uppercase tracking-[0.24em] text-muted-foreground/50">
              裁判 · 客观结果
            </span>
            {event.fate_dice ? (
              <Badge
                variant={
                  event.fate_dice.tier === '大成功' ||
                  event.fate_dice.tier === '成功'
                    ? 'default'
                    : event.fate_dice.tier === '勉强'
                      ? 'secondary'
                      : 'cinnabar'
                }
                className="ml-auto text-[9.5px] normal-case"
                title={`原始 ${event.fate_dice.raw_roll} / 修正 ${event.fate_dice.modifier} / 种子 ${event.fate_dice.seed}`}
              >
                <Dices className="mr-1 size-2.5" />
                命运骰 · {event.fate_dice.tier}（{event.fate_dice.effective_roll}）
              </Badge>
            ) : null}
          </div>
          <p className="mt-1 text-[11.5px] leading-relaxed text-muted-foreground/80">
            {event.referee_result}
          </p>
          {event.rule_warnings && event.rule_warnings.length > 0 ? (
            <div className="mt-2 space-y-1 rounded-sm border border-cinnabar/40 bg-cinnabar/[0.08] px-2.5 py-1.5 text-[10.5px] text-[hsl(var(--cinnabar-bright))]">
              {event.rule_warnings.map((warning, idx) => (
                <div key={idx} className="flex items-start gap-1.5">
                  <AlertTriangle className="mt-0.5 size-3 shrink-0" />
                  <span>{warning}</span>
                </div>
              ))}
            </div>
          ) : null}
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
