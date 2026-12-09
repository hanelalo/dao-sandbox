import {
  AlertTriangle,
  BookMarked,
  ChevronDown,
  ChevronRight,
  Compass,
  FileUp,
  Globe,
  Loader2,
  MapPin,
  Network,
  Search,
  Shield,
  Sparkles,
  Users,
} from 'lucide-react'
import { useCallback, useEffect, useMemo, useState } from 'react'
import { toast } from 'sonner'
import { NarrativePanelContent } from '@/components/modals/narrative-dialog'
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
import { Label } from '@/components/ui/label'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Textarea } from '@/components/ui/textarea'
import { api } from '@/lib/api'
import { formatUsageBrief } from '@/lib/format'
import { cn } from '@/lib/utils'
import { useSandboxStore } from '@/store/sandbox-store'
import type {
  AccentColor,
  CharacterTier,
  EntityReferencesResponse,
  FactionGraphNode,
  FactionGraphResponse,
  FactionRelation,
  ImportCommitResponse,
  ImportDraft,
  ImportExtractResponse,
  LocationMapNode,
  RelationGraphNode,
  RelationGraphResponse,
  SearchEntityKind,
  SearchHit,
} from '@/types/api'

type WorkbenchTab =
  | 'browser'
  | 'locations'
  | 'factions'
  | 'relations'
  | 'narrative'
  | 'import'

const KIND_OPTIONS: { kind: SearchEntityKind; label: string }[] = [
  { kind: 'character', label: '角色' },
  { kind: 'location', label: '地点' },
  { kind: 'faction', label: '势力' },
  { kind: 'item', label: '物品' },
  { kind: 'fact', label: '事实' },
  { kind: 'event', label: '事件' },
]

const SEARCHABLE_KINDS = new Set<string>([
  'character',
  'location',
  'faction',
  'item',
  'fact',
  'event',
])

const ACCENT_HEX: Record<AccentColor, string> = {
  gold: '#b8862d',
  jade: '#378f6d',
  cinnabar: '#c44d42',
  indigo: '#4b6bc4',
  amber: '#c47a27',
  plum: '#8b579d',
  slate: '#64748b',
  teal: '#2e8688',
}

const FACTION_REL_COLOR: Record<FactionRelation, string> = {
  allied: '#378f6d',
  friendly: '#4e9658',
  neutral: '#64748b',
  rival: '#c47a27',
  hostile: '#c44d42',
  vassal: '#4b6bc4',
  suzerain: '#8b579d',
}

const FACTION_REL_LABEL: Record<FactionRelation, string> = {
  allied: '同盟',
  friendly: '交好',
  neutral: '中立',
  rival: '竞争',
  hostile: '敌对',
  vassal: '附庸',
  suzerain: '宗主',
}

function edgeTrustColor(trust: number): string {
  if (trust >= 35) return '#378f6d'
  if (trust <= -20) return '#c44d42'
  return '#64748b'
}

function circularPositions<T extends { id: string }>(
  nodes: T[],
  width: number,
  height: number,
  radiusRatio = 0.36,
): Map<string, { x: number; y: number }> {
  const map = new Map<string, { x: number; y: number }>()
  if (nodes.length === 0) return map
  const cx = width / 2
  const cy = height / 2
  if (nodes.length === 1) {
    map.set(nodes[0].id, { x: cx, y: cy })
    return map
  }
  const rx = width * radiusRatio
  const ry = height * radiusRatio
  nodes.forEach((node, idx) => {
    const angle = (Math.PI * 2 * idx) / nodes.length - Math.PI / 2
    map.set(node.id, {
      x: cx + Math.cos(angle) * rx,
      y: cy + Math.sin(angle) * ry,
    })
  })
  return map
}

export function WorldWorkbenchDialog() {
  const open = useSandboxStore((state) => state.workbenchOpen)
  const setOpen = useSandboxStore((state) => state.setWorkbenchOpen)
  const selectCharacter = useSandboxStore((state) => state.selectCharacter)
  const hydrate = useSandboxStore((state) => state.hydrate)
  const locations = useSandboxStore((state) => state.locations)
  const factions = useSandboxStore((state) => state.factions)
  const volumes = useSandboxStore((state) => state.volumes)

  const [tab, setTab] = useState<WorkbenchTab>('browser')

  /* ----------------------- Tab 1: Entity Browser ------------------------ */
  const [searchQ, setSearchQ] = useState('')
  const [searchKinds, setSearchKinds] = useState<SearchEntityKind[]>([])
  const [searchHits, setSearchHits] = useState<SearchHit[]>([])
  const [searchTotal, setSearchTotal] = useState(0)
  const [searchLoading, setSearchLoading] = useState(false)
  const [selectedRef, setSelectedRef] =
    useState<EntityReferencesResponse | null>(null)
  const [refLoading, setRefLoading] = useState(false)

  /* ----------------------- Tab 2: Location Map -------------------------- */
  const [locationNodes, setLocationNodes] = useState<LocationMapNode[]>([])
  const [collapsedLocIds, setCollapsedLocIds] = useState<Record<string, boolean>>({})
  const [locLoading, setLocLoading] = useState(false)

  /* ----------------------- Tab 3: Faction Graph ------------------------- */
  const [factionGraph, setFactionGraph] = useState<FactionGraphResponse | null>(
    null,
  )
  const [selectedFactionNode, setSelectedFactionNode] =
    useState<FactionGraphNode | null>(null)
  const [factionLoading, setFactionLoading] = useState(false)

  /* ----------------------- Tab 4: Relation Graph ------------------------ */
  const [relFactionId, setRelFactionId] = useState('')
  const [relLocationId, setRelLocationId] = useState('')
  const [relArcId, setRelArcId] = useState('')
  const [relTier, setRelTier] = useState<CharacterTier | ''>('')
  const [relQuery, setRelQuery] = useState('')
  const [relLimit, setRelLimit] = useState('80')
  const [relGraph, setRelGraph] = useState<RelationGraphResponse | null>(null)
  const [relLoading, setRelLoading] = useState(false)
  const [hoveredCharNode, setHoveredCharNode] =
    useState<RelationGraphNode | null>(null)

  /* ----------------------- Tab 6: AI Lore Import ------------------------ */
  const [rawText, setRawText] = useState('')
  const [chunkSize, setChunkSize] = useState('4000')
  const [maxCalls, setMaxCalls] = useState('12')
  const [extractMeta, setExtractMeta] = useState<ImportExtractResponse | null>(
    null,
  )
  const [draft, setDraft] = useState<ImportDraft | null>(null)
  const [extractBusy, setExtractBusy] = useState(false)
  const [commitBusy, setCommitBusy] = useState(false)
  const [commitResult, setCommitResult] = useState<ImportCommitResponse | null>(
    null,
  )

  const allArcs = useMemo(
    () =>
      volumes.flatMap((vol) =>
        vol.arcs.map((arc) => ({
          id: arc.id,
          label: `${vol.title} · ${arc.title}`,
        })),
      ),
    [volumes],
  )

  const runSearch = useCallback(
    async (queryText: string, kinds: SearchEntityKind[]) => {
      setSearchLoading(true)
      try {
        const res = await api.workbenchSearch({
          q: queryText.trim(),
          kinds: kinds.length > 0 ? kinds : undefined,
          limit: 80,
        })
        setSearchHits(res.hits)
        setSearchTotal(res.total)
      } catch (error) {
        toast.error(error instanceof Error ? error.message : '搜索失败')
      } finally {
        setSearchLoading(false)
      }
    },
    [],
  )

  const loadReferences = async (kind: SearchEntityKind, id: string) => {
    setRefLoading(true)
    try {
      const res = await api.entityReferences(kind, id)
      setSelectedRef(res)
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '加载引用详情失败')
    } finally {
      setRefLoading(false)
    }
  }

  const loadLocations = useCallback(async () => {
    setLocLoading(true)
    try {
      const res = await api.locationMap()
      setLocationNodes(res.locations)
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '加载地点舆图失败')
    } finally {
      setLocLoading(false)
    }
  }, [])

  const loadFactions = useCallback(async () => {
    setFactionLoading(true)
    try {
      const res = await api.factionGraph()
      setFactionGraph(res)
      if (res.nodes.length > 0) {
        setSelectedFactionNode((prev) =>
          prev
            ? (res.nodes.find((n) => n.id === prev.id) ?? res.nodes[0])
            : res.nodes[0],
        )
      }
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '加载势力格局失败')
    } finally {
      setFactionLoading(false)
    }
  }, [])

  const loadRelationGraph = useCallback(async () => {
    setRelLoading(true)
    try {
      const parsedLimit = Math.min(300, Math.max(1, Number(relLimit) || 80))
      const res = await api.relationGraph({
        faction_id: relFactionId || undefined,
        location_id: relLocationId || undefined,
        arc_id: relArcId || undefined,
        tier: relTier || undefined,
        q: relQuery.trim() || undefined,
        limit: parsedLimit,
      })
      setRelGraph(res)
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '加载关系图谱失败')
    } finally {
      setRelLoading(false)
    }
  }, [relFactionId, relLocationId, relArcId, relTier, relQuery, relLimit])

  useEffect(() => {
    if (!open) return
    if (tab === 'browser' && searchHits.length === 0) {
      void runSearch(searchQ, searchKinds)
    } else if (tab === 'locations') {
      void loadLocations()
    } else if (tab === 'factions') {
      void loadFactions()
    } else if (tab === 'relations') {
      void loadRelationGraph()
    }
  }, [
    open,
    tab,
    searchHits.length,
    searchQ,
    searchKinds,
    runSearch,
    loadLocations,
    loadFactions,
    loadRelationGraph,
  ])

  const toggleKind = (kind: SearchEntityKind) => {
    const next = searchKinds.includes(kind)
      ? searchKinds.filter((item) => item !== kind)
      : [...searchKinds, kind]
    setSearchKinds(next)
    void runSearch(searchQ, next)
  }

  /* ----------------------- Location Tree Helpers ------------------------ */
  const locationById = useMemo(
    () => new Map(locationNodes.map((loc) => [loc.id, loc])),
    [locationNodes],
  )
  const locationChildrenMap = useMemo(() => {
    const map = new Map<string, LocationMapNode[]>()
    for (const loc of locationNodes) {
      const parentKey =
        loc.parent_id && locationById.has(loc.parent_id)
          ? loc.parent_id
          : '__root__'
      const list = map.get(parentKey) ?? []
      list.push(loc)
      map.set(parentKey, list)
    }
    return map
  }, [locationNodes, locationById])

  const renderLocationNode = (loc: LocationMapNode, depth = 0) => {
    const children = locationChildrenMap.get(loc.id) ?? []
    const isCollapsed = !!collapsedLocIds[loc.id]
    const adjacentList = Object.entries(loc.adjacent)
    return (
      <div key={loc.id} className={cn('space-y-1', depth > 0 && 'ml-4 border-l border-border/50 pl-3')}>
        <div className="rounded-sm border border-border/70 bg-surface p-2.5">
          <div className="flex flex-wrap items-center gap-2">
            {children.length > 0 ? (
              <button
                type="button"
                onClick={() =>
                  setCollapsedLocIds((prev) => ({
                    ...prev,
                    [loc.id]: !prev[loc.id],
                  }))
                }
                className="rounded-sm p-0.5 text-muted-foreground hover:text-foreground"
              >
                {isCollapsed ? (
                  <ChevronRight className="size-3.5" />
                ) : (
                  <ChevronDown className="size-3.5" />
                )}
              </button>
            ) : (
              <MapPin className="size-3.5 text-gold/70" />
            )}
            <span className="text-[12.5px] font-medium text-foreground">
              {loc.name}
            </span>
            <Badge variant="outline" className="text-[9.5px]">
              {loc.kind}
            </Badge>
            <Badge
              variant={loc.danger_level >= 4 ? 'cinnabar' : 'secondary'}
              className="text-[9.5px]"
            >
              险度 {loc.danger_level}
            </Badge>
            {loc.controlled_by_name ? (
              <Badge variant="default" className="text-[9.5px]">
                {loc.controlled_by_name}
              </Badge>
            ) : null}
            <span className="ml-auto font-mono text-[10px] text-muted-foreground">
              物品 {loc.item_count} · 驻留 {loc.character_ids.length}
            </span>
          </div>
          <p className="mt-1 text-[11px] text-muted-foreground">
            {loc.description}
          </p>
          {loc.character_names.length > 0 ? (
            <div className="mt-1.5 flex flex-wrap items-center gap-1">
              <span className="text-[10px] text-muted-foreground">
                当前人物：
              </span>
              {loc.character_ids.map((cid, idx) => (
                <button
                  key={cid}
                  type="button"
                  onClick={() => {
                    selectCharacter(cid)
                    setOpen(false)
                  }}
                  className="rounded-sm border border-border/60 px-1.5 py-0.5 text-[10px] text-foreground/85 hover:border-gold/50 hover:text-gold"
                >
                  {loc.character_names[idx] ?? cid}
                </button>
              ))}
            </div>
          ) : null}
          {adjacentList.length > 0 ? (
            <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[10px] text-muted-foreground">
              <span>邻接路线：</span>
              {adjacentList.map(([adjId, days]) => (
                <span key={adjId} className="rounded-sm bg-muted/70 px-1.5 py-0.5">
                  {locationById.get(adjId)?.name ?? adjId}（{days}日）
                </span>
              ))}
            </div>
          ) : null}
        </div>
        {!isCollapsed && children.length > 0
          ? children.map((child) => renderLocationNode(child, depth + 1))
          : null}
      </div>
    )
  }

  /* ----------------------- Graph Positions ------------------------------ */
  const factionPos = useMemo(
    () =>
      circularPositions(factionGraph?.nodes ?? [], 640, 360, 0.35),
    [factionGraph],
  )
  const relationPos = useMemo(
    () => circularPositions(relGraph?.nodes ?? [], 680, 400, 0.38),
    [relGraph],
  )

  /* ----------------------- Import Handlers ------------------------------ */
  const runExtract = async (startChunkIndex = 0, existing: ImportDraft | null = null) => {
    if (!rawText.trim()) {
      toast.error('请先粘贴设定文本')
      return
    }
    setExtractBusy(true)
    setCommitResult(null)
    try {
      const res = await api.extractLoreImport({
        raw_text: rawText,
        chunk_size: Math.min(12000, Math.max(500, Number(chunkSize) || 4000)),
        max_calls: Math.min(100, Math.max(1, Number(maxCalls) || 12)),
        start_chunk_index: startChunkIndex,
        existing_draft: existing,
      })
      setExtractMeta(res)
      setDraft(res.draft)
      if (res.completed) {
        toast.success(`分块抽取完成（共 ${res.total_chunks} 块）`)
      } else {
        toast.info(
          `已抽取至第 ${res.processed_chunks}/${res.total_chunks} 块（预算上限），可点击继续抽取`,
        )
      }
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '设定抽取失败')
    } finally {
      setExtractBusy(false)
    }
  }

  const runCommitImport = async () => {
    if (!draft) return
    setCommitBusy(true)
    try {
      const res = await api.commitLoreImport({ draft })
      setCommitResult(res)
      hydrate(await api.getWorld())
      toast.success(
        `入库完成：地点 +${res.created_locations}、势力 +${res.created_factions}、物品 +${res.created_items}、角色 +${res.created_characters}、秘密事实 +${res.created_facts}`,
      )
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '原子入库失败')
    } finally {
      setCommitBusy(false)
    }
  }

  const toggleDraftSelected = (
    section: 'locations' | 'factions' | 'items' | 'characters' | 'facts',
    draftId: string,
  ) => {
    setDraft((prev) => {
      if (!prev) return prev
      return {
        ...prev,
        [section]: prev[section].map((item) =>
          item.draft_id === draftId
            ? { ...item, selected: !item.selected }
            : item,
        ),
      }
    })
  }

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent className="flex h-[88vh] max-w-5xl flex-col overflow-hidden">
        <DialogHeader className="shrink-0">
          <DialogTitle className="flex items-center gap-2">
            <Globe className="size-4 text-gold" />
            大世界工作台
          </DialogTitle>
          <DialogDescription>
            全局实体索引与反向引用、地点舆图、势力外交、百人关系子图、叙事脉络与 AI 设定批量导入。
          </DialogDescription>
        </DialogHeader>

        <Tabs
          value={tab}
          onValueChange={(v) => setTab(v as WorkbenchTab)}
          className="flex min-h-0 flex-1 flex-col overflow-hidden"
        >
          <TabsList className="h-auto w-fit shrink-0 flex-wrap">
            <TabsTrigger value="browser" className="gap-1.5">
              <Search className="size-3.5" />
              实体浏览器
            </TabsTrigger>
            <TabsTrigger value="locations" className="gap-1.5">
              <Compass className="size-3.5" />
              地点舆图
            </TabsTrigger>
            <TabsTrigger value="factions" className="gap-1.5">
              <Shield className="size-3.5" />
              势力格局图
            </TabsTrigger>
            <TabsTrigger value="relations" className="gap-1.5">
              <Network className="size-3.5" />
              人物关系图谱
            </TabsTrigger>
            <TabsTrigger value="narrative" className="gap-1.5">
              <BookMarked className="size-3.5" />
              叙事脉络
            </TabsTrigger>
            <TabsTrigger value="import" className="gap-1.5">
              <FileUp className="size-3.5" />
              AI 设定导入
            </TabsTrigger>
          </TabsList>

          {/* --------------------- Tab 1: Entity Browser -------------------- */}
          <TabsContent
            value="browser"
            className="mt-3 flex min-h-0 flex-1 flex-col gap-3 overflow-hidden"
          >
            <div className="flex shrink-0 flex-wrap items-center gap-2">
              <Input
                value={searchQ}
                onChange={(e) => setSearchQ(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') void runSearch(searchQ, searchKinds)
                }}
                placeholder="搜索角色、地点、势力、物品、事实、历史事件..."
                className="h-8 max-w-sm text-[12px]"
              />
              <Button
                type="button"
                variant="gold"
                size="sm"
                onClick={() => void runSearch(searchQ, searchKinds)}
                disabled={searchLoading}
              >
                {searchLoading ? (
                  <Loader2 className="size-3.5 animate-spin" />
                ) : (
                  <Search className="size-3.5" />
                )}
                搜索 ({searchTotal})
              </Button>
              <div className="flex flex-wrap items-center gap-1">
                {KIND_OPTIONS.map((opt) => {
                  const active = searchKinds.includes(opt.kind)
                  return (
                    <button
                      key={opt.kind}
                      type="button"
                      onClick={() => toggleKind(opt.kind)}
                      className={cn(
                        'rounded-sm border px-2 py-1 text-[11px] transition-colors',
                        active
                          ? 'border-gold/60 bg-gold/15 text-gold'
                          : 'border-border/60 text-muted-foreground hover:text-foreground',
                      )}
                    >
                      {opt.label}
                    </button>
                  )
                })}
              </div>
            </div>

            <div className="grid min-h-0 flex-1 grid-cols-1 gap-3 overflow-hidden md:grid-cols-2">
              <div className="min-h-0 space-y-1.5 overflow-y-auto rounded-sm border border-border/60 p-2">
                {searchHits.length === 0 ? (
                  <div className="py-10 text-center text-[12px] text-muted-foreground">
                    暂无匹配实体
                  </div>
                ) : (
                  searchHits.map((hit) => (
                    <button
                      key={`${hit.kind}-${hit.id}`}
                      type="button"
                      onClick={() => void loadReferences(hit.kind, hit.id)}
                      className={cn(
                        'flex w-full flex-col items-start rounded-sm border p-2 text-left transition-colors',
                        selectedRef?.id === hit.id && selectedRef?.kind === hit.kind
                          ? 'border-gold/60 bg-gold/10'
                          : 'border-border/50 bg-surface hover:border-border',
                      )}
                    >
                      <div className="flex w-full items-center gap-1.5">
                        <Badge variant="outline" className="text-[9.5px]">
                          {KIND_OPTIONS.find((k) => k.kind === hit.kind)?.label ??
                            hit.kind}
                        </Badge>
                        <span className="truncate text-[12px] font-medium text-foreground">
                          {hit.title}
                        </span>
                        <span className="ml-auto font-mono text-[9.5px] text-muted-foreground/85">
                          {hit.id}
                        </span>
                      </div>
                      {hit.subtitle ? (
                        <div className="mt-1 line-clamp-2 text-[11px] text-muted-foreground">
                          {hit.subtitle}
                        </div>
                      ) : null}
                    </button>
                  ))
                )}
              </div>

              <div className="min-h-0 overflow-y-auto rounded-sm border border-border/60 p-3">
                {refLoading ? (
                  <div className="flex items-center justify-center gap-2 py-10 text-[12px] text-muted-foreground">
                    <Loader2 className="size-4 animate-spin" />
                    加载双向引用...
                  </div>
                ) : !selectedRef ? (
                  <div className="py-10 text-center text-[12px] text-muted-foreground">
                    点击左侧实体查看详情与全盘双向引用
                  </div>
                ) : (
                  <div className="space-y-3">
                    <div className="flex flex-wrap items-start justify-between gap-2 border-b border-border/60 pb-2.5">
                      <div>
                        <div className="flex items-center gap-2">
                          <Badge variant="default" className="text-[10px]">
                            {KIND_OPTIONS.find((k) => k.kind === selectedRef.kind)
                              ?.label ?? selectedRef.kind}
                          </Badge>
                          <h4 className="text-[14px] font-semibold text-foreground">
                            {selectedRef.title}
                          </h4>
                        </div>
                        <p className="mt-1 text-[11.5px] leading-relaxed text-muted-foreground">
                          {selectedRef.summary || '（无摘要）'}
                        </p>
                      </div>
                      {selectedRef.kind === 'character' ? (
                        <Button
                          type="button"
                          variant="gold"
                          size="sm"
                          onClick={() => {
                            selectCharacter(selectedRef.id)
                            setOpen(false)
                          }}
                        >
                          在 X 光面板打开
                        </Button>
                      ) : null}
                    </div>

                    <div className="space-y-1.5">
                      <div className="text-[11px] font-medium text-muted-foreground">
                        反向关联与引用（{selectedRef.references.length}）
                      </div>
                      {selectedRef.references.length === 0 ? (
                        <div className="text-[11px] text-muted-foreground">
                          暂无关联记录
                        </div>
                      ) : (
                        selectedRef.references.map((ref, idx) => (
                          <div
                            key={`${ref.kind}-${ref.id}-${idx}`}
                            className="flex items-center justify-between gap-2 rounded-sm border border-border/50 bg-surface px-2.5 py-1.5 text-[11.5px]"
                          >
                            <div className="min-w-0">
                              <div className="flex items-center gap-1.5">
                                <Badge variant="secondary" className="text-[9.5px]">
                                  {ref.kind}
                                </Badge>
                                <span className="truncate font-medium">
                                  {ref.title}
                                </span>
                              </div>
                              <div className="mt-0.5 text-[10.5px] text-muted-foreground">
                                {ref.relation} · {ref.id}
                              </div>
                            </div>
                            {ref.kind === 'character' ? (
                              <Button
                                type="button"
                                variant="ghost"
                                size="sm"
                                className="h-6 px-2 text-[10.5px]"
                                onClick={() => {
                                  selectCharacter(ref.id)
                                  setOpen(false)
                                }}
                              >
                                查看角色
                              </Button>
                            ) : SEARCHABLE_KINDS.has(ref.kind) ? (
                              <Button
                                type="button"
                                variant="ghost"
                                size="sm"
                                className="h-6 px-2 text-[10.5px]"
                                onClick={() =>
                                  void loadReferences(
                                    ref.kind as SearchEntityKind,
                                    ref.id,
                                  )
                                }
                              >
                                跳转
                              </Button>
                            ) : null}
                          </div>
                        ))
                      )}
                    </div>
                  </div>
                )}
              </div>
            </div>
          </TabsContent>

          {/* --------------------- Tab 2: Location Map ---------------------- */}
          <TabsContent
            value="locations"
            className="mt-3 min-h-0 flex-1 space-y-2 overflow-y-auto pr-1"
          >
            {locLoading ? (
              <div className="flex items-center justify-center gap-2 py-12 text-[12px] text-muted-foreground">
                <Loader2 className="size-4 animate-spin" />
                正在加载地点舆图...
              </div>
            ) : locationNodes.length === 0 ? (
              <div className="py-12 text-center text-[12px] text-muted-foreground">
                当前世界尚未定义结构化地点。
              </div>
            ) : (
              (locationChildrenMap.get('__root__') ?? []).map((loc) =>
                renderLocationNode(loc, 0),
              )
            )}
          </TabsContent>

          {/* --------------------- Tab 3: Faction Graph --------------------- */}
          <TabsContent
            value="factions"
            className="mt-3 grid min-h-0 flex-1 grid-cols-1 gap-3 overflow-hidden md:grid-cols-3"
          >
            <div className="flex min-h-0 flex-col overflow-hidden rounded-sm border border-border/60 bg-ink-900/50 p-2 md:col-span-2">
              {factionLoading ? (
                <div className="flex flex-1 items-center justify-center gap-2 text-[12px] text-muted-foreground">
                  <Loader2 className="size-4 animate-spin" />
                  加载势力格局...
                </div>
              ) : !factionGraph || factionGraph.nodes.length === 0 ? (
                <div className="flex flex-1 items-center justify-center text-[12px] text-muted-foreground">
                  暂无势力数据
                </div>
              ) : (
                <svg
                  viewBox="0 0 640 360"
                  className="h-full w-full select-none"
                  role="img"
                  aria-label="势力外交格局图"
                >
                  {factionGraph.edges.map((edge, idx) => {
                    const p1 = factionPos.get(edge.source)
                    const p2 = factionPos.get(edge.target)
                    if (!p1 || !p2) return null
                    const color = FACTION_REL_COLOR[edge.relation] ?? '#64748b'
                    const mx = (p1.x + p2.x) / 2
                    const my = (p1.y + p2.y) / 2
                    return (
                      <g key={`${edge.source}-${edge.target}-${idx}`}>
                        <line
                          x1={p1.x}
                          y1={p1.y}
                          x2={p2.x}
                          y2={p2.y}
                          stroke={color}
                          strokeWidth={edge.relation === 'hostile' ? 2.5 : 1.6}
                          strokeDasharray={
                            edge.relation === 'neutral' ? '4 4' : undefined
                          }
                          opacity={0.78}
                        />
                        <text
                          x={mx}
                          y={my - 4}
                          fill={color}
                          fontSize="10"
                          textAnchor="middle"
                        >
                          {FACTION_REL_LABEL[edge.relation] ?? edge.relation}
                        </text>
                      </g>
                    )
                  })}
                  {factionGraph.nodes.map((node) => {
                    const pos = factionPos.get(node.id)
                    if (!pos) return null
                    const radius = 16 + node.size_level * 3.5
                    const active = selectedFactionNode?.id === node.id
                    return (
                      <g
                        key={node.id}
                        transform={`translate(${pos.x}, ${pos.y})`}
                        onClick={() => setSelectedFactionNode(node)}
                        className="cursor-pointer"
                      >
                        <circle
                          r={radius}
                          fill={active ? 'hsl(var(--gold) / 0.2)' : 'hsl(var(--card))'}
                          stroke={active ? 'hsl(var(--gold))' : 'hsl(var(--border))'}
                          strokeWidth={active ? 2.2 : 1.4}
                        />
                        <text
                          y={3}
                          textAnchor="middle"
                          fill="hsl(var(--foreground))"
                          fontSize="11"
                          fontWeight="600"
                        >
                          {node.name.slice(0, 6)}
                        </text>
                      </g>
                    )
                  })}
                </svg>
              )}
            </div>

            <div className="min-h-0 overflow-y-auto rounded-sm border border-border/60 p-3">
              {selectedFactionNode ? (
                <div className="space-y-2.5">
                  <div className="flex items-center justify-between gap-2">
                    <h4 className="text-[14px] font-semibold text-gold">
                      {selectedFactionNode.name}
                    </h4>
                    <Badge variant="default" className="text-[10px]">
                      体量 Lv.{selectedFactionNode.size_level}
                    </Badge>
                  </div>
                  <p className="text-[11.5px] leading-relaxed text-muted-foreground">
                    {selectedFactionNode.description}
                  </p>
                  <div className="space-y-1 text-[11px] text-muted-foreground/85">
                    <div>
                      最高战力：{selectedFactionNode.top_realm_name ?? '未知'}
                    </div>
                    <div>在册成员：{selectedFactionNode.member_count} 名</div>
                    <div>
                      驻地：
                      {selectedFactionNode.hq_location_name ??
                        selectedFactionNode.hq_location_id ??
                        '未定'}
                    </div>
                  </div>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    className="w-full"
                    onClick={() => {
                      setRelFactionId(selectedFactionNode.id)
                      setTab('relations')
                    }}
                  >
                    <Users className="size-3.5" />
                    筛选该势力人物关系图
                  </Button>
                </div>
              ) : (
                <div className="py-10 text-center text-[11.5px] text-muted-foreground">
                  点击图中势力节点查看详情
                </div>
              )}
            </div>
          </TabsContent>

          {/* --------------------- Tab 4: Relation Graph -------------------- */}
          <TabsContent
            value="relations"
            className="mt-3 flex min-h-0 flex-1 flex-col gap-2.5 overflow-hidden"
          >
            <div className="flex shrink-0 flex-wrap items-center gap-2 border-b border-border/60 pb-2.5">
              <select
                value={relFactionId}
                onChange={(e) => setRelFactionId(e.target.value)}
                className="h-7 rounded-sm border border-input bg-ink-800 px-2 text-[11px]"
              >
                <option value="">全部势力</option>
                {factions.map((f) => (
                  <option key={f.id} value={f.id}>
                    {f.name}
                  </option>
                ))}
              </select>
              <select
                value={relLocationId}
                onChange={(e) => setRelLocationId(e.target.value)}
                className="h-7 rounded-sm border border-input bg-ink-800 px-2 text-[11px]"
              >
                <option value="">全部地点</option>
                {locations.map((loc) => (
                  <option key={loc.id} value={loc.id}>
                    {loc.name}
                  </option>
                ))}
              </select>
              <select
                value={relArcId}
                onChange={(e) => setRelArcId(e.target.value)}
                className="h-7 rounded-sm border border-input bg-ink-800 px-2 text-[11px]"
              >
                <option value="">全部弧线</option>
                {allArcs.map((arc) => (
                  <option key={arc.id} value={arc.id}>
                    {arc.label}
                  </option>
                ))}
              </select>
              <select
                value={relTier}
                onChange={(e) =>
                  setRelTier(e.target.value as CharacterTier | '')
                }
                className="h-7 rounded-sm border border-input bg-ink-800 px-2 text-[11px]"
              >
                <option value="">全部重要度</option>
                <option value="protagonist">主角 (protagonist)</option>
                <option value="major">重要配角 (major)</option>
                <option value="minor">常驻次要 (minor)</option>
                <option value="extra">路人 (extra)</option>
              </select>
              <Input
                value={relQuery}
                onChange={(e) => setRelQuery(e.target.value)}
                placeholder="姓名/身份关键词"
                className="h-7 w-36 text-[11px]"
              />
              <Input
                value={relLimit}
                onChange={(e) => setRelLimit(e.target.value)}
                placeholder="上限"
                className="h-7 w-16 text-[11px]"
              />
              <Button
                type="button"
                variant="gold"
                size="sm"
                className="h-7"
                onClick={() => void loadRelationGraph()}
                disabled={relLoading}
              >
                {relLoading ? (
                  <Loader2 className="size-3.5 animate-spin" />
                ) : (
                  '应用筛选'
                )}
              </Button>
            </div>

            {relGraph?.truncated ? (
              <div className="flex shrink-0 items-center gap-2 rounded-sm border border-amber-600/40 bg-amber-500/10 px-3 py-1.5 text-[11px] text-amber-800 dark:border-amber-500/40 dark:text-amber-200">
                <AlertTriangle className="size-3.5 shrink-0" />
                <span>
                  共匹配 {relGraph.total_matching_characters} 名角色，当前子图仅渲染前{' '}
                  {relGraph.nodes.length} 名（按重要度与境界排序），请通过上方条件收窄视图。
                </span>
              </div>
            ) : null}

            <div className="relative min-h-0 flex-1 overflow-hidden rounded-sm border border-border/60 bg-ink-900/50">
              {relLoading ? (
                <div className="flex h-full items-center justify-center gap-2 text-[12px] text-muted-foreground">
                  <Loader2 className="size-4 animate-spin" />
                  生成人物关系子图...
                </div>
              ) : !relGraph || relGraph.nodes.length === 0 ? (
                <div className="flex h-full items-center justify-center text-[12px] text-muted-foreground">
                  当前筛选下暂无人物节点
                </div>
              ) : (
                <svg
                  viewBox="0 0 680 400"
                  className="h-full w-full select-none"
                  role="img"
                  aria-label="人物关系子图"
                >
                  {relGraph.edges.map((edge, idx) => {
                    const p1 = relationPos.get(edge.source)
                    const p2 = relationPos.get(edge.target)
                    if (!p1 || !p2) return null
                    const stroke = edgeTrustColor(edge.trust)
                    return (
                      <line
                        key={`${edge.source}-${edge.target}-${idx}`}
                        x1={p1.x}
                        y1={p1.y}
                        x2={p2.x}
                        y2={p2.y}
                        stroke={stroke}
                        strokeWidth={Math.abs(edge.trust) >= 50 ? 2 : 1.2}
                        strokeDasharray={
                          edge.knows_true_identity ? undefined : '4 3'
                        }
                        opacity={0.7}
                      />
                    )
                  })}
                  {relGraph.nodes.map((node) => {
                    const pos = relationPos.get(node.id)
                    if (!pos) return null
                    const accent =
                      (node.accent_color && ACCENT_HEX[node.accent_color]) ||
                      (node.tier_level === 'protagonist' ? '#b8862d' : '#378f6d')
                    const r =
                      node.tier_level === 'protagonist'
                        ? 21
                        : node.tier_level === 'major'
                          ? 17
                          : 13
                    return (
                      <g
                        key={node.id}
                        transform={`translate(${pos.x}, ${pos.y})`}
                        onMouseEnter={() => setHoveredCharNode(node)}
                        onMouseLeave={() => setHoveredCharNode(null)}
                        onClick={() => {
                          selectCharacter(node.id)
                          setOpen(false)
                        }}
                        className="cursor-pointer"
                      >
                        <circle
                          r={r}
                          fill="hsl(var(--card))"
                          stroke={node.alive ? accent : 'hsl(var(--muted-foreground))'}
                          strokeWidth={node.alive ? 2 : 1.2}
                          strokeDasharray={node.alive ? undefined : '3 2'}
                        />
                        <text
                          y={4}
                          textAnchor="middle"
                          fill={node.alive ? 'hsl(var(--foreground))' : 'hsl(var(--muted-foreground))'}
                          fontSize="11"
                          fontWeight="600"
                        >
                          {(node.seal_text || node.name.slice(0, 1)).slice(0, 2)}
                        </text>
                        <text
                          y={r + 12}
                          textAnchor="middle"
                          fill="hsl(var(--foreground))"
                          fontSize="10"
                        >
                          {node.name.slice(0, 6)}
                        </text>
                      </g>
                    )
                  })}
                </svg>
              )}

              {hoveredCharNode ? (
                <div className="pointer-events-none absolute bottom-3 left-3 rounded-sm border border-gold/40 bg-ink-900/95 px-3 py-2 text-[11px] shadow-lg">
                  <div className="font-medium text-gold">
                    {hoveredCharNode.name} · {hoveredCharNode.realm_label}
                  </div>
                  <div className="mt-0.5 text-muted-foreground">
                    {hoveredCharNode.location_name || '未知地点'} ·{' '}
                    {hoveredCharNode.alive ? '存活' : '已故'}（点击跳转 X 光面板）
                  </div>
                </div>
              ) : null}
            </div>
          </TabsContent>

          {/* --------------------- Tab 5: Narrative ------------------------- */}
          <TabsContent
            value="narrative"
            className="mt-3 flex min-h-0 flex-1 flex-col overflow-hidden"
          >
            <NarrativePanelContent />
          </TabsContent>

          {/* --------------------- Tab 6: AI Lore Import -------------------- */}
          <TabsContent
            value="import"
            className="mt-3 flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto pr-1"
          >
            <div className="space-y-2 rounded-sm border border-border/70 bg-surface p-3">
              <div className="flex flex-wrap items-end gap-3">
                <div className="w-28 space-y-1">
                  <Label className="text-[11px]">单块字符上限</Label>
                  <Input
                    value={chunkSize}
                    onChange={(e) => setChunkSize(e.target.value)}
                    className="h-7 text-[11px]"
                  />
                </div>
                <div className="w-28 space-y-1">
                  <Label className="text-[11px]">单批调用预算</Label>
                  <Input
                    value={maxCalls}
                    onChange={(e) => setMaxCalls(e.target.value)}
                    className="h-7 text-[11px]"
                  />
                </div>
                <Button
                  type="button"
                  variant="gold"
                  size="sm"
                  onClick={() => void runExtract(0, null)}
                  disabled={extractBusy || commitBusy}
                >
                  {extractBusy ? (
                    <Loader2 className="size-3.5 animate-spin" />
                  ) : (
                    <Sparkles className="size-3.5" />
                  )}
                  AI 分块抽取草稿
                </Button>
                {extractMeta && !extractMeta.completed && draft ? (
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() =>
                      void runExtract(extractMeta.next_chunk_index, draft)
                    }
                    disabled={extractBusy || commitBusy}
                  >
                    继续抽取剩余分块 ({extractMeta.processed_chunks}/
                    {extractMeta.total_chunks})
                  </Button>
                ) : null}
                {extractMeta?.usage ? (
                  <span className="ml-auto font-mono text-[10.5px] text-muted-foreground">
                    {formatUsageBrief(extractMeta.usage)}
                  </span>
                ) : null}
              </div>

              <Textarea
                rows={5}
                value={rawText}
                onChange={(e) => setRawText(e.target.value)}
                placeholder="粘贴长篇小说大纲、人物表、势力背景与异宝秘辛，AI 将按段分块抽取并自动去重合并..."
                className="text-[12px]"
              />
            </div>

            {commitResult ? (
              <div className="rounded-sm border border-jade/50 bg-jade/10 p-3 text-[12px] text-jade">
                <div>
                  单事务导入已落盘：新增地点 {commitResult.created_locations}、势力{' '}
                  {commitResult.created_factions}、物品 {commitResult.created_items}
                  、角色 {commitResult.created_characters}、秘密事实{' '}
                  {commitResult.created_facts}（复用已有{' '}
                  {commitResult.reused_count} 项）。
                </div>
                {commitResult.commit_sha ? (
                  <div className="mt-1 font-mono text-[10.5px] text-jade/85">
                    已生成时光机提交点 {commitResult.commit_sha.slice(0, 8)}，可随时在「系统 → 时光机」一键回滚整批导入。
                  </div>
                ) : null}
              </div>
            ) : null}

            {draft ? (
              <div className="space-y-3 rounded-sm border border-border/70 p-3">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border/60 pb-2">
                  <div className="text-[12.5px] font-medium">
                    抽取草稿审阅（地点 {draft.locations.length} · 势力{' '}
                    {draft.factions.length} · 物品 {draft.items.length} · 角色{' '}
                    {draft.characters.length} · 秘密事实 {draft.facts.length}）
                  </div>
                  <Button
                    type="button"
                    variant="gold"
                    size="sm"
                    disabled={commitBusy || extractBusy}
                    onClick={() => void runCommitImport()}
                  >
                    {commitBusy ? (
                      <Loader2 className="size-3.5 animate-spin" />
                    ) : (
                      '确认单事务原子入库'
                    )}
                  </Button>
                </div>

                {draft.warnings.length > 0 ? (
                  <div className="space-y-1 rounded-sm border border-amber-600/40 bg-amber-500/10 p-2 text-[11px] text-amber-800 dark:border-amber-500/40 dark:text-amber-200">
                    {draft.warnings.map((w, idx) => (
                      <div key={idx}>• {w}</div>
                    ))}
                  </div>
                ) : null}

                <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                  <div className="space-y-1.5">
                    <div className="text-[11px] font-medium text-muted-foreground">
                      角色 ({draft.characters.length})
                    </div>
                    {draft.characters.map((ch) => (
                      <label
                        key={ch.draft_id}
                        className="flex cursor-pointer items-start gap-2 rounded-sm border border-border/50 p-2 text-[11px]"
                      >
                        <input
                          type="checkbox"
                          checked={ch.selected}
                          onChange={() =>
                            toggleDraftSelected('characters', ch.draft_id)
                          }
                          className="mt-0.5 accent-gold"
                        />
                        <div className="min-w-0 flex-1">
                          <div className="flex items-center gap-1.5">
                            <span className="font-medium">{ch.name}</span>
                            <Badge variant="outline" className="text-[9.5px]">
                              {ch.action === 'reuse_existing' ? '复用已有' : '新建'}
                            </Badge>
                            <Badge variant="secondary" className="text-[9.5px]">
                              {ch.tier_level}
                            </Badge>
                          </div>
                          <div className="mt-0.5 text-muted-foreground">
                            {ch.identity} · {ch.location_name}
                          </div>
                        </div>
                      </label>
                    ))}
                  </div>

                  <div className="space-y-1.5">
                    <div className="text-[11px] font-medium text-muted-foreground">
                      地点 / 势力 / 物品 ({draft.locations.length + draft.factions.length + draft.items.length})
                    </div>
                    {draft.locations.map((loc) => (
                      <label
                        key={loc.draft_id}
                        className="flex cursor-pointer items-start gap-2 rounded-sm border border-border/50 p-2 text-[11px]"
                      >
                        <input
                          type="checkbox"
                          checked={loc.selected}
                          onChange={() =>
                            toggleDraftSelected('locations', loc.draft_id)
                          }
                          className="mt-0.5 accent-gold"
                        />
                        <div className="min-w-0 flex-1">
                          <span className="font-medium">[地点] {loc.name}</span>
                          <Badge variant="outline" className="ml-1.5 text-[9.5px]">
                            {loc.action === 'reuse_existing' ? '复用' : loc.kind}
                          </Badge>
                        </div>
                      </label>
                    ))}
                    {draft.factions.map((fac) => (
                      <label
                        key={fac.draft_id}
                        className="flex cursor-pointer items-start gap-2 rounded-sm border border-border/50 p-2 text-[11px]"
                      >
                        <input
                          type="checkbox"
                          checked={fac.selected}
                          onChange={() =>
                            toggleDraftSelected('factions', fac.draft_id)
                          }
                          className="mt-0.5 accent-gold"
                        />
                        <div className="min-w-0 flex-1">
                          <span className="font-medium">[势力] {fac.name}</span>
                          <Badge variant="outline" className="ml-1.5 text-[9.5px]">
                            {fac.action === 'reuse_existing'
                              ? '复用'
                              : `Lv.${fac.size_level}`}
                          </Badge>
                        </div>
                      </label>
                    ))}
                    {draft.items.map((item) => (
                      <label
                        key={item.draft_id}
                        className="flex cursor-pointer items-start gap-2 rounded-sm border border-border/50 p-2 text-[11px]"
                      >
                        <input
                          type="checkbox"
                          checked={item.selected}
                          onChange={() =>
                            toggleDraftSelected('items', item.draft_id)
                          }
                          className="mt-0.5 accent-gold"
                        />
                        <div className="min-w-0 flex-1">
                          <span className="font-medium">[物品] {item.name}</span>
                          <Badge variant="outline" className="ml-1.5 text-[9.5px]">
                            {item.action === 'reuse_existing'
                              ? '复用'
                              : item.unique
                                ? '孤品'
                                : item.kind}
                          </Badge>
                        </div>
                      </label>
                    ))}
                  </div>
                </div>

                {draft.facts.length > 0 ? (
                  <div className="space-y-1.5">
                    <div className="text-[11px] font-medium text-cinnabar">
                      秘密事实路由（默认写入 secrecy=&quot;secret&quot; 账本，不注入公开背景）
                    </div>
                    {draft.facts.map((fact) => (
                      <label
                        key={fact.draft_id}
                        className="flex cursor-pointer items-start gap-2 rounded-sm border border-cinnabar/35 bg-cinnabar/[0.04] p-2 text-[11px]"
                      >
                        <input
                          type="checkbox"
                          checked={fact.selected}
                          onChange={() =>
                            toggleDraftSelected('facts', fact.draft_id)
                          }
                          className="mt-0.5 accent-cinnabar"
                        />
                        <div className="min-w-0 flex-1">
                          <div>{fact.content}</div>
                          <div className="mt-0.5 text-[10px] text-muted-foreground">
                            知晓者：{fact.known_by_names.join('、') || '暂无（仅天道掌握）'}
                            {fact.critical ? ' · 关键秘密' : ''}
                          </div>
                        </div>
                      </label>
                    ))}
                  </div>
                ) : null}
              </div>
            ) : null}
          </TabsContent>
        </Tabs>

        <DialogFooter className="shrink-0 border-t border-border/60 pt-3">
          <Button variant="outline" onClick={() => setOpen(false)}>
            关闭
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
