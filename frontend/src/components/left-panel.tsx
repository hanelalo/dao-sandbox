import {
  ChevronRight,
  Landmark,
  Loader2,
  Plus,
  ScrollText,
  Search,
  Settings2,
  Users,
  X,
} from 'lucide-react'
import { useMemo, useState } from 'react'
import { toast } from 'sonner'
import {
  CharacterAvatar,
  getAccentPalette,
  resolveAccentColor,
} from '@/components/character-avatar'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Progress } from '@/components/ui/progress'
import { Separator } from '@/components/ui/separator'
import { api } from '@/lib/api'
import { sceneModeLabel, shortId } from '@/lib/format'
import { cn } from '@/lib/utils'
import {
  selectAnySceneBusy,
  useSandboxStore,
} from '@/store/sandbox-store'
import type { RumorItem } from '@/types/api'

export function LeftPanel() {
  const world = useSandboxStore((state) => state.world)
  const characters = useSandboxStore((state) => state.characters)
  const factionEntities = useSandboxStore((state) => state.factions)
  const locationEntities = useSandboxStore((state) => state.locations)
  const scenes = useSandboxStore((state) => state.scenes)
  const selectedCharId = useSandboxStore((state) => state.selectedCharId)
  const currentSceneId = useSandboxStore((state) => state.currentSceneId)
  const selectCharacter = useSandboxStore((state) => state.selectCharacter)
  const selectScene = useSandboxStore((state) => state.selectScene)
  const openCreateScene = useSandboxStore((state) => state.openCreateScene)
  const setCreateCharOpen = useSandboxStore((state) => state.setCreateCharOpen)
  const setWorldConfigOpen = useSandboxStore(
    (state) => state.setWorldConfigOpen,
  )
  const sceneStates = useSandboxStore((state) => state.sceneStates)
  const anySceneBusy = useSandboxStore(selectAnySceneBusy)
  const isTimeskipping = useSandboxStore((state) => state.isTimeskipping)
  const setWorld = useSandboxStore((state) => state.setWorld)
  const leftDrawerOpen = useSandboxStore((state) => state.leftDrawerOpen)
  const setLeftDrawerOpen = useSandboxStore((state) => state.setLeftDrawerOpen)
  const busy = isTimeskipping || anySceneBusy

  const factions = Object.entries(world?.macro_state.factions ?? {})
  const rumors = world?.macro_state.public_rumors ?? []
  const currentDay = world?.clock.current_day ?? 1
  const activeRumors = rumors.filter(
    (rumor) => rumor.expires_day >= currentDay,
  )
  const [newRumorText, setNewRumorText] = useState('')
  const [newRumorDays, setNewRumorDays] = useState('14')
  const [rumorSaving, setRumorSaving] = useState(false)
  const [charSearch, setCharSearch] = useState('')
  const [charGroupBy, setCharGroupBy] = useState<
    'all' | 'tier' | 'faction' | 'location'
  >('all')
  const [poolScrollTop, setPoolScrollTop] = useState(0)
  const rumorDisabled = busy || rumorSaving || !world

  const filteredCharacters = useMemo(() => {
    const query = charSearch.trim().toLowerCase()
    if (!query) return characters
    return characters.filter((char) => {
      const text = [
        char.immutable_core.name,
        char.evolving_profile.identity,
        char.progression.tier,
        char.location,
      ]
        .join(' ')
        .toLowerCase()
      return text.includes(query)
    })
  }, [charSearch, characters])

  const groupedCharacters = useMemo(() => {
    if (charGroupBy === 'all') return null
    const buckets = new Map<string, typeof filteredCharacters>()
    const tierLabels: Record<string, string> = {
      protagonist: '主角',
      major: '主要角色',
      minor: '次要角色',
      extra: '群演/路人',
    }
    for (const char of filteredCharacters) {
      let groupLabel = '未分类'
      if (charGroupBy === 'tier') {
        groupLabel = tierLabels[char.tier_level ?? 'major'] ?? '主要角色'
      } else if (charGroupBy === 'location') {
        const loc = char.location_id
          ? locationEntities.find((l) => l.id === char.location_id)
          : null
        groupLabel = loc?.name ?? (char.location || '未知地点')
      } else if (charGroupBy === 'faction') {
        const firstFac = char.faction_ids?.[0]
        const fac = firstFac
          ? factionEntities.find((f) => f.id === firstFac)
          : null
        groupLabel = fac?.name ?? '无门无派'
      }
      const list = buckets.get(groupLabel) ?? []
      list.push(char)
      buckets.set(groupLabel, list)
    }
    return Array.from(buckets.entries())
  }, [charGroupBy, factionEntities, filteredCharacters, locationEntities])

  const ROW_HEIGHT = 72
  const VIEWPORT_HEIGHT = 340
  const useVirtual = charGroupBy === 'all' && filteredCharacters.length > 25
  const startIdx = useVirtual
    ? Math.max(0, Math.floor(poolScrollTop / ROW_HEIGHT) - 3)
    : 0
  const visibleCount = useVirtual
    ? Math.ceil(VIEWPORT_HEIGHT / ROW_HEIGHT) + 6
    : filteredCharacters.length
  const visibleFlatChars = useVirtual
    ? filteredCharacters.slice(startIdx, startIdx + visibleCount)
    : filteredCharacters

  const saveRumors = async (next: RumorItem[], message: string) => {
    setRumorSaving(true)
    try {
      const updated = await api.patchWorld({
        macro_state: { public_rumors: next },
      })
      setWorld(updated)
      toast.success(message)
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '传闻保存失败')
    } finally {
      setRumorSaving(false)
    }
  }

  const removeRumor = (rumorId: string) => {
    void saveRumors(
      rumors.filter((rumor) => rumor.id !== rumorId),
      '旧传闻已下架',
    )
  }

  const addRumor = () => {
    const content = newRumorText.trim()
    if (!content) {
      toast.error('传闻内容不能为空')
      return
    }
    if (rumors.some((rumor) => rumor.content === content)) {
      toast.error('该传闻已存在于天下公告板')
      return
    }
    const days = Number.parseInt(newRumorDays, 10)
    if (!Number.isFinite(days) || days < 1 || days > 365) {
      toast.error('有效天数必须是 1~365 的整数')
      return
    }
    const createdDay = world?.clock.current_day ?? 1
    const next: RumorItem = {
      id: `rumor_${Date.now().toString(36)}_${Math.random()
        .toString(36)
        .slice(2, 6)}`,
      content,
      created_day: createdDay,
      expires_day: createdDay + days,
    }
    setNewRumorText('')
    void saveRumors([...rumors, next], '新传闻已投放')
  }

  const remainingDays = (rumor: RumorItem) =>
    Math.max(0, rumor.expires_day - currentDay)

  return (
    <>
      {leftDrawerOpen ? (
        <div
          className="fixed inset-0 z-40 bg-black/60 backdrop-blur-xs lg:hidden"
          onClick={() => setLeftDrawerOpen(false)}
          aria-hidden="true"
        />
      ) : null}
      <aside
        className={cn(
          'flex w-[260px] shrink-0 flex-col border-r border-border/80 bg-ink-900/95 backdrop-blur-xl transition-transform duration-200 lg:static lg:z-auto lg:translate-x-0 lg:bg-ink-900/55',
          'fixed inset-y-0 left-0 z-50',
          leftDrawerOpen ? 'translate-x-0' : '-translate-x-full',
        )}
      >
        <div className="flex h-11 shrink-0 items-center justify-between border-b border-border/60 px-3 pl-4">
          <span className="text-[10px] uppercase tracking-[0.26em] text-muted-foreground/70">
            山河概览
          </span>
          <div className="flex items-center gap-1">
            <Button
              variant="ghost"
              size="icon-sm"
              onClick={() => setWorldConfigOpen(true)}
              disabled={busy}
              title="世界设定（基调 / 规则 / 时钟 / 势力 / 传闻）"
            >
              <Settings2 className="size-3.5" />
            </Button>
            <span className="font-mono text-[10px] text-muted-foreground/40">
              {characters.length} 人
            </span>
            <Button
              variant="ghost"
              size="icon-sm"
              onClick={() => setLeftDrawerOpen(false)}
              className="lg:hidden"
              title="收起山河概览"
            >
              <X className="size-3.5" />
            </Button>
          </div>
        </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-3 py-4">
        <section>
          <div className="mb-2 flex items-center gap-1.5 text-[11px] tracking-[0.16em] text-gold/80">
            <ScrollText className="size-3" />
            世界规则
          </div>
          <p className="line-clamp-4 rounded-sm border border-border/50 bg-white/[0.015] px-2 py-1.5 text-[10.5px] leading-relaxed text-muted-foreground/60">
            {world?.world_rules ?? '尚未设定世界规则'}
          </p>
        </section>

        <Separator className="my-4 bg-border/60" />

        <section>
          <div className="mb-2 flex items-center gap-1.5 text-[11px] tracking-[0.16em] text-gold/80">
            <Landmark className="size-3" />
            势力格局
          </div>
          <div className="space-y-1">
            {factions.length === 0 ? (
              <p className="px-1 text-[11px] text-muted-foreground/50">
                暂无势力记录
              </p>
            ) : (
              factions.map(([name, desc]) => (
                <div
                  key={name}
                  className="group rounded-sm border border-transparent px-2 py-1.5 transition-colors hover:border-border/70 hover:bg-white/[0.02]"
                >
                  <div className="text-[12px] text-foreground/85">{name}</div>
                  <div className="mt-0.5 line-clamp-2 text-[10.5px] leading-relaxed text-muted-foreground/60">
                    {desc}
                  </div>
                </div>
              ))
            )}
          </div>
        </section>

        <Separator className="my-4 bg-border/60" />

        <section>
          <div className="mb-2 flex items-center justify-between">
            <span className="flex items-center gap-1.5 text-[11px] tracking-[0.16em] text-gold/80">
              <Users className="size-3" />
              角色池
            </span>
            <Button
              variant="ghost"
              size="sm"
              onClick={() => setCreateCharOpen(true)}
              disabled={busy}
              className="h-6 gap-1 px-1.5 text-[10px] text-gold/80 hover:text-gold"
              title="新建原创角色（支持 AI 灵感起草）"
            >
              <Plus className="size-3" />
              新建
            </Button>
          </div>
          {characters.length === 0 ? (
            <p className="rounded-sm border border-dashed border-border/60 px-2.5 py-3 text-[10.5px] leading-relaxed text-muted-foreground/50">
              当前世界暂无角色。点击上方「新建」手动或用 AI 生成原创角色。
            </p>
          ) : (
            <div className="mb-2 space-y-1.5">
              <div className="relative">
                <Search className="pointer-events-none absolute left-2 top-2 size-3 text-muted-foreground/45" />
                <Input
                  value={charSearch}
                  onChange={(event) => {
                    setCharSearch(event.target.value)
                    setPoolScrollTop(0)
                  }}
                  placeholder="搜索角色名 / 境界 / 地点"
                  className="h-7 pl-6 text-[10.5px]"
                />
              </div>
              <div className="grid grid-cols-4 gap-1 rounded-sm border border-border/60 bg-ink-800/60 p-0.5 text-[9.5px]">
                {(
                  [
                    ['all', '全部'],
                    ['tier', '分级'],
                    ['faction', '势力'],
                    ['location', '地点'],
                  ] as const
                ).map(([mode, label]) => (
                  <button
                    key={mode}
                    type="button"
                    onClick={() => {
                      setCharGroupBy(mode)
                      setPoolScrollTop(0)
                    }}
                    className={cn(
                      'rounded-[2px] py-0.5 transition-colors',
                      charGroupBy === mode
                        ? 'bg-gold/15 text-gold'
                        : 'text-muted-foreground/60 hover:text-foreground',
                    )}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>
          )}

          {groupedCharacters ? (
            <div className="space-y-2.5">
              {groupedCharacters.map(([groupLabel, items]) => (
                <div key={groupLabel} className="space-y-1">
                  <div className="flex items-center justify-between px-1 text-[9.5px] tracking-wide text-gold/70">
                    <span className="truncate">{groupLabel}</span>
                    <span className="font-mono text-muted-foreground/50">
                      {items.length}
                    </span>
                  </div>
                  {items.map((character) => {
                    const selected = character.id === selectedCharId
                    const bottleneck =
                      character.progression.bottleneck.locked &&
                      character.progression.exp_progress >= 100
                    const palette = getAccentPalette(
                      resolveAccentColor(character),
                    )
                    return (
                      <button
                        key={character.id}
                        type="button"
                        onClick={() => {
                          selectCharacter(selected ? null : character.id)
                          setLeftDrawerOpen(false)
                        }}
                        className={cn(
                          'group relative w-full overflow-hidden rounded-sm border px-2.5 py-2 text-left transition-all',
                          selected
                            ? 'border-gold/40 bg-gold/[0.07] shadow-[inset_0_0_18px_hsl(var(--gold)/0.06)]'
                            : 'border-transparent hover:border-border/80 hover:bg-white/[0.025]',
                        )}
                      >
                        <span
                          className={cn(
                            'absolute bottom-1.5 left-0 top-1.5 w-0.5 rounded-r-full',
                            palette.bar,
                          )}
                        />
                        <div className="flex items-center justify-between gap-2 pl-1">
                          <span className="flex min-w-0 items-center gap-2">
                            <CharacterAvatar character={character} size="sm" />
                            <span className="min-w-0">
                              <span className="flex items-center gap-1.5">
                                <span className="truncate font-display text-[13.5px] tracking-wide text-foreground/90">
                                  {character.immutable_core.name}
                                </span>
                                <span
                                  className={cn(
                                    'size-1.5 shrink-0 rounded-full',
                                    character.status.alive
                                      ? 'bg-jade'
                                      : 'bg-cinnabar',
                                  )}
                                />
                                {bottleneck ? (
                                  <span
                                    className="size-1.5 rounded-full bg-cinnabar shadow-[0_0_8px_hsl(var(--cinnabar))]"
                                    title="瓶颈已满，急需机缘"
                                  />
                                ) : null}
                              </span>
                            </span>
                          </span>
                          <ChevronRight
                            className={cn(
                              'size-3 shrink-0 text-muted-foreground/30 transition-transform',
                              selected && 'translate-x-0.5 text-gold/60',
                            )}
                          />
                        </div>
                        <div className="mt-1 flex items-center justify-between gap-2 pl-1">
                          <span className="truncate text-[10px] tracking-wide text-muted-foreground/65">
                            {character.progression.tier} ·{' '}
                            {character.evolving_profile.identity}
                          </span>
                          <span
                            className={cn(
                              'shrink-0 text-[9.5px]',
                              character.status.alive
                                ? 'text-jade/80'
                                : 'text-cinnabar',
                            )}
                          >
                            {character.status.alive
                              ? character.status.hp
                              : '陨落'}
                          </span>
                        </div>
                        <Progress
                          value={character.progression.exp_progress}
                          className="mt-1.5 h-0.5 bg-ink-700/80"
                        />
                      </button>
                    )
                  })}
                </div>
              ))}
            </div>
          ) : (
            <div
              onScroll={
                useVirtual
                  ? (e) => setPoolScrollTop(e.currentTarget.scrollTop)
                  : undefined
              }
              style={
                useVirtual
                  ? { maxHeight: `${VIEWPORT_HEIGHT}px`, overflowY: 'auto' }
                  : undefined
              }
            >
              <div
                style={
                  useVirtual
                    ? {
                        height: `${filteredCharacters.length * ROW_HEIGHT}px`,
                        position: 'relative',
                      }
                    : undefined
                }
                className={useVirtual ? undefined : 'space-y-1'}
              >
                {visibleFlatChars.map((character, idx) => {
                  const selected = character.id === selectedCharId
                  const bottleneck =
                    character.progression.bottleneck.locked &&
                    character.progression.exp_progress >= 100
                  const palette = getAccentPalette(
                    resolveAccentColor(character),
                  )
                  const absIdx = startIdx + idx
                  return (
                    <button
                      key={character.id}
                      type="button"
                      onClick={() => {
                        selectCharacter(selected ? null : character.id)
                        setLeftDrawerOpen(false)
                      }}
                      style={
                        useVirtual
                          ? {
                              position: 'absolute',
                              top: `${absIdx * ROW_HEIGHT}px`,
                              left: 0,
                              right: 0,
                              height: `${ROW_HEIGHT - 4}px`,
                            }
                          : undefined
                      }
                      className={cn(
                        'group relative w-full overflow-hidden rounded-sm border px-2.5 py-2 text-left transition-all',
                        selected
                          ? 'border-gold/40 bg-gold/[0.07] shadow-[inset_0_0_18px_hsl(var(--gold)/0.06)]'
                          : 'border-transparent hover:border-border/80 hover:bg-white/[0.025]',
                      )}
                    >
                      <span
                        className={cn(
                          'absolute bottom-1.5 left-0 top-1.5 w-0.5 rounded-r-full',
                          palette.bar,
                        )}
                      />
                      <div className="flex items-center justify-between gap-2 pl-1">
                        <span className="flex min-w-0 items-center gap-2">
                          <CharacterAvatar character={character} size="sm" />
                          <span className="min-w-0">
                            <span className="flex items-center gap-1.5">
                              <span className="truncate font-display text-[13.5px] tracking-wide text-foreground/90">
                                {character.immutable_core.name}
                              </span>
                              <span
                                className={cn(
                                  'size-1.5 shrink-0 rounded-full',
                                  character.status.alive
                                    ? 'bg-jade'
                                    : 'bg-cinnabar',
                                )}
                              />
                              {bottleneck ? (
                                <span
                                  className="size-1.5 rounded-full bg-cinnabar shadow-[0_0_8px_hsl(var(--cinnabar))]"
                                  title="瓶颈已满，急需机缘"
                                />
                              ) : null}
                            </span>
                          </span>
                        </span>
                        <ChevronRight
                          className={cn(
                            'size-3 shrink-0 text-muted-foreground/30 transition-transform',
                            selected && 'translate-x-0.5 text-gold/60',
                          )}
                        />
                      </div>
                      <div className="mt-1 flex items-center justify-between gap-2 pl-1">
                        <span className="truncate text-[10px] tracking-wide text-muted-foreground/65">
                          {character.progression.tier} ·{' '}
                          {character.evolving_profile.identity}
                        </span>
                        <span
                          className={cn(
                            'shrink-0 text-[9.5px]',
                            character.status.alive
                              ? 'text-jade/80'
                              : 'text-cinnabar',
                          )}
                        >
                          {character.status.alive
                            ? character.status.hp
                            : '陨落'}
                        </span>
                      </div>
                      <Progress
                        value={character.progression.exp_progress}
                        className="mt-1.5 h-0.5 bg-ink-700/80"
                      />
                    </button>
                  )
                })}
              </div>
            </div>
          )}
        </section>

        <Separator className="my-4 bg-border/60" />

        <section>
          <div className="mb-2 flex items-center justify-between">
            <span className="flex items-center gap-1.5 text-[11px] tracking-[0.16em] text-gold/80">
              <ScrollText className="size-3" />
              舞台
            </span>
            <Badge variant="secondary" className="normal-case tracking-normal">
              {scenes.length}
            </Badge>
          </div>
          <div className="space-y-1">
            {scenes.length === 0 ? (
              <p className="px-1 text-[11px] leading-relaxed text-muted-foreground/50">
                尚未开启舞台。可从日常时间轴拉人入戏。
              </p>
            ) : (
              scenes.map((scene) => {
                const active = scene.scene_id === currentSceneId
                return (
                  <button
                    key={scene.scene_id}
                    type="button"
                    onClick={() => {
                      selectScene(scene.scene_id)
                      setLeftDrawerOpen(false)
                    }}
                    className={cn(
                      'w-full rounded-sm border px-2.5 py-2 text-left transition-colors',
                      active
                        ? 'border-gold/35 bg-gold/[0.05]'
                        : 'border-transparent hover:border-border/80 hover:bg-white/[0.02]',
                    )}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate text-[12px] text-foreground/85">
                        {scene.location}
                      </span>
                      <span
                        className={cn(
                          'size-1.5 shrink-0 rounded-full',
                          scene.status === 'ACTIVE'
                            ? sceneStates[scene.scene_id]?.isAutoPlaying ||
                              sceneStates[scene.scene_id]?.isGenerating
                              ? 'animate-pulse bg-jade'
                              : 'animate-pulse-soft bg-jade'
                            : scene.status === 'SUSPENDED'
                              ? 'bg-amber-400'
                              : 'bg-muted-foreground/40',
                        )}
                      />
                    </div>
                    <div className="mt-0.5 flex items-center justify-between text-[9.5px] tracking-wide text-muted-foreground/50">
                      <span>
                        {sceneModeLabel(scene.mode)} · {scene.events.length} 轮
                      </span>
                      <span className="font-mono">
                        {scene.status === 'ACTIVE'
                          ? sceneStates[scene.scene_id]?.isAutoPlaying
                            ? 'AUTO'
                            : 'LIVE'
                          : scene.status === 'SUSPENDED'
                            ? '挂起'
                            : 'SETTLED'}{' '}
                        · {shortId(scene.scene_id)}
                      </span>
                    </div>
                  </button>
                )
              })
            )}
          </div>
        </section>

        <Separator className="my-4 bg-border/60" />

        <section>
          <div className="mb-2 flex items-center justify-between">
            <span className="text-[11px] tracking-[0.16em] text-gold/80">
              市井传闻
            </span>
            <span className="text-[9px] uppercase tracking-[0.18em] text-muted-foreground/40">
              {activeRumors.length} active
            </span>
          </div>

          <div className="space-y-1.5">
            {activeRumors.length === 0 ? (
              <p className="rounded-sm border border-dashed border-border/60 px-2 py-2 text-[10.5px] leading-relaxed text-muted-foreground/45">
                天下暂无流传中的传闻。可在下方手动投放。
              </p>
            ) : (
              activeRumors.map((rumor) => {
                const remaining = remainingDays(rumor)
                return (
                  <div
                    key={rumor.id}
                    className="group rounded-sm border border-transparent px-2 py-1.5 transition-colors hover:border-border/70 hover:bg-white/[0.02]"
                  >
                    <div className="flex items-start gap-1.5">
                      <p className="min-w-0 flex-1 border-l border-gold/20 pl-2 text-[10.5px] leading-relaxed text-muted-foreground/65">
                        {rumor.content}
                      </p>
                      <Badge
                        variant={
                          remaining <= 3
                            ? 'cinnabar'
                            : remaining <= 7
                              ? 'default'
                              : 'secondary'
                        }
                        className="shrink-0 px-1 py-0 text-[8.5px] normal-case tracking-normal"
                      >
                        {remaining === 0 ? '今日到期' : `剩余 ${remaining} 天`}
                      </Badge>
                      <button
                        type="button"
                        onClick={() => removeRumor(rumor.id)}
                        disabled={rumorDisabled}
                        title="下架这条传闻"
                        className="shrink-0 rounded-sm p-0.5 text-muted-foreground/35 transition-colors hover:bg-cinnabar/10 hover:text-cinnabar disabled:cursor-not-allowed disabled:opacity-30"
                      >
                        <X className="size-3" />
                      </button>
                    </div>
                  </div>
                )
              })
            )}
          </div>

          <div className="mt-2 space-y-1.5 rounded-sm border border-border/60 bg-white/[0.015] p-2">
            <Input
              value={newRumorText}
              onChange={(event) => setNewRumorText(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === 'Enter' && !event.nativeEvent.isComposing) {
                  event.preventDefault()
                  addRumor()
                }
              }}
              disabled={rumorDisabled}
              placeholder="投放一条新传闻……"
              className="h-7 text-[10.5px]"
            />
            <div className="flex items-center gap-1.5">
              <Input
                value={newRumorDays}
                onChange={(event) => setNewRumorDays(event.target.value)}
                disabled={rumorDisabled}
                inputMode="numeric"
                aria-label="传闻有效天数"
                className="h-7 w-14 text-center font-mono text-[10.5px]"
              />
              <span className="text-[9px] text-muted-foreground/45">天</span>
              <Button
                variant="outline"
                size="sm"
                onClick={addRumor}
                disabled={rumorDisabled}
                className="ml-auto h-7 gap-1 px-2 text-[10.5px]"
              >
                {rumorSaving ? (
                  <Loader2 className="size-3 animate-spin" />
                ) : (
                  <Plus className="size-3" />
                )}
                投放
              </Button>
            </div>
          </div>
        </section>
      </div>

      <div className="shrink-0 border-t border-border/60 p-3">
        <Button
          variant="default"
          className="w-full justify-start"
          onClick={() => openCreateScene()}
          disabled={isTimeskipping}
          title={
            isTimeskipping
              ? '世界快进进行中，请稍后再开启新场景'
              : '开启新舞台（支持与现有未结算舞台并行，角色不可重叠）'
          }
        >
          <Plus className="size-3.5" />
          {isTimeskipping ? '快进进行中……' : '开启新场景 / 副本'}
        </Button>
        <p className="mt-2 px-1 text-[9.5px] leading-relaxed text-muted-foreground/40">
          点击角色可开启 X 光透视；支持随时新建原创角色或通过剧本管理切换世界。
        </p>
      </div>
    </aside>
    </>
  )
}
