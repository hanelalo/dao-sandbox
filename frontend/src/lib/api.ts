import type {
  Agenda,
  Arc,
  ArcStatus,
  AssistCharacterRequest,
  AssistCharacterResponse,
  AssistSceneRequest,
  AssistSceneResponse,
  AssistWorldRequest,
  AssistWorldResponse,
  BatchResolveProposalsRequest,
  BatchResolveProposalsResponse,
  BranchInfo,
  ChapterDetail,
  ChapterMeta,
  ChapterPatch,
  Character,
  CharacterKnowledgeResponse,
  CharacterMemoriesResponse,
  CharacterPageResponse,
  CharacterPatch,
  CharacterTier,
  CommitDiffResult,
  CommitInfo,
  Commitment,
  CommitmentStatus,
  CreateCharacterRequest,
  CreateSceneRequest,
  DeleteChapterResponse,
  DeleteCharacterResponse,
  EntityReferencesResponse,
  EventListResponse,
  Fact,
  Faction,
  FactionGraphResponse,
  FactionMember,
  FactionRelation,
  FactionStrength,
  HistoryOverview,
  ImportCommitRequest,
  ImportCommitResponse,
  ImportExtractRequest,
  ImportExtractResponse,
  InboxResponse,
  InjectRequest,
  Item,
  ItemKind,
  Location,
  LocationKind,
  LocationMapResponse,
  Lorebook,
  LoreEntry,
  LoreEntryDraft,
  LorePreviewRequest,
  LorePreviewResult,
  MemoryRefPatch,
  NarrativeOverview,
  NarrativeSummaryResponse,
  PowerSystem,
  PricingStatusResponse,
  PromoteCharacterRequest,
  PromptDetail,
  PromptInfo,
  PromptPreviewResult,
  Proposal,
  ProposalKind,
  ProposalStatus,
  PublicizeFactResponse,
  RelationGraphResponse,
  ResetWorldRequest,
  ResolveProposalRequest,
  ResolveProposalResponse,
  ResolveRuleProposalResponse,
  RestoreResult,
  Scene,
  SceneEvent,
  ScenePatch,
  ScenePreset,
  SearchEntityKind,
  Secrecy,
  SettlePayload,
  SettleRequest,
  SpawnExtraRequest,
  SpawnExtraResponse,
  TemplateCreateRequest,
  TemplateDetail,
  TemplateSummary,
  ThreadMutationResponse,
  ThreadStatus,
  TimeskipPayload,
  TimeskipPreviewRequest,
  TimeskipPreviewResponse,
  TutorialDocDetail,
  TutorialDocMeta,
  UndoTurnPayload,
  UsageGroupBy,
  UsagePeriod,
  UsageRecord,
  UsageReport,
  Volume,
  WorkbenchSearchResponse,
  World,
  WorldEventKind,
  WorldOverview,
  WorldPatch,
  WorldRulesSummaryDraftResponse,
  WorldSimTimeskipPayload,
  WorldSimTimeskipRequest,
  WriterPayload,
  WriterRenderRequest,
} from '@/types/api'

const RAW_BASE =
  (import.meta.env.VITE_API_BASE_URL as string | undefined) ??
  'http://localhost:9000'

export const API_BASE = RAW_BASE.replace(/\/+$/, '')

export class ApiError extends Error {
  readonly status: number
  readonly code?: string
  readonly candidates?: string[]

  constructor(
    status: number,
    message: string,
    options?: { code?: string; candidates?: string[] },
  ) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = options?.code
    this.candidates = options?.candidates
  }
}

interface ProblemDetail {
  detail?: unknown
  code?: unknown
  candidates?: unknown
}

function extractErrorOptions(
  payload: unknown,
): { code?: string; candidates?: string[] } | undefined {
  if (typeof payload !== 'object' || payload === null) return undefined
  const problem = payload as ProblemDetail
  const code = typeof problem.code === 'string' ? problem.code : undefined
  const candidates = Array.isArray(problem.candidates)
    ? problem.candidates.filter((item): item is string => typeof item === 'string')
    : undefined
  if (!code && (!candidates || candidates.length === 0)) return undefined
  return { code, candidates }
}

function extractDetail(payload: unknown, fallback: string): string {
  if (typeof payload !== 'object' || payload === null) return fallback
  const detail = (payload as ProblemDetail).detail
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    const messages = detail
      .map((item) => {
        if (typeof item === 'object' && item !== null && 'msg' in item) {
          return String((item as { msg: unknown }).msg)
        }
        return null
      })
      .filter((item): item is string => Boolean(item))
    if (messages.length > 0) return messages.join('；')
  }
  return fallback
}

async function request<T>(
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const headers = new Headers(init.headers)
  // GET 不携带 body 时不发 Content-Type，避免无谓的 CORS 预检。
  if (init.body != null && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }
  const response = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers,
  })

  if (!response.ok) {
    let payload: unknown = null
    try {
      payload = await response.json()
    } catch {
      // 非 JSON 错误体，保留状态码提示。
    }
    throw new ApiError(
      response.status,
      extractDetail(payload, `请求失败（HTTP ${response.status}）`),
      extractErrorOptions(payload),
    )
  }

  return (await response.json()) as T
}

async function requestBlob(
  path: string,
  init: RequestInit = {},
): Promise<Blob> {
  const response = await fetch(`${API_BASE}${path}`, init)
  if (!response.ok) {
    let payload: unknown = null
    try {
      payload = await response.json()
    } catch {
      // 非 JSON 错误体。
    }
    throw new ApiError(
      response.status,
      extractDetail(payload, `请求失败（HTTP ${response.status}）`),
      extractErrorOptions(payload),
    )
  }
  return response.blob()
}

async function requestForm<T>(path: string, form: FormData): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    method: 'POST',
    body: form,
  })
  if (!response.ok) {
    let payload: unknown = null
    try {
      payload = await response.json()
    } catch {
      // 非 JSON 错误体。
    }
    throw new ApiError(
      response.status,
      extractDetail(payload, `请求失败（HTTP ${response.status}）`),
      extractErrorOptions(payload),
    )
  }
  return (await response.json()) as T
}

export function downloadBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  URL.revokeObjectURL(url)
}

function jsonBody(payload: unknown): RequestInit {
  return {
    method: 'POST',
    body: JSON.stringify(payload),
  }
}

export const api = {
  getWorld(): Promise<WorldOverview> {
    return request<WorldOverview>('/api/world')
  },

  patchWorld(patch: WorldPatch): Promise<World> {
    return request<World>('/api/world', {
      method: 'PATCH',
      body: JSON.stringify(patch),
    })
  },

  replaceWorld(world: World): Promise<World> {
    return request<World>('/api/world', {
      method: 'PUT',
      body: JSON.stringify(world),
    })
  },

  resetWorld(payload: ResetWorldRequest): Promise<WorldOverview> {
    return request<WorldOverview>('/api/world/reset', jsonBody(payload))
  },

  listCharactersPage(params?: {
    tier?: CharacterTier
    location_id?: string
    faction_id?: string
    q?: string
    cursor?: string
    limit?: number
  }): Promise<CharacterPageResponse> {
    const query = new URLSearchParams()
    if (params?.tier) query.set('tier', params.tier)
    if (params?.location_id) query.set('location_id', params.location_id)
    if (params?.faction_id) query.set('faction_id', params.faction_id)
    if (params?.q) query.set('q', params.q)
    if (params?.cursor) query.set('cursor', params.cursor)
    if (params?.limit) query.set('limit', String(params.limit))
    const suffix = query.toString() ? `?${query.toString()}` : ''
    return request<CharacterPageResponse>(`/api/characters${suffix}`)
  },

  /* ------------------------------ V1.7 entities --------------------------- */
  getPowerSystem(): Promise<PowerSystem | null> {
    return request<PowerSystem | null>('/api/power_system')
  },

  putPowerSystem(powerSystem: PowerSystem): Promise<PowerSystem> {
    return request<PowerSystem>('/api/power_system', {
      method: 'PUT',
      body: JSON.stringify(powerSystem),
    })
  },

  listLocations(params?: { parent_id?: string; q?: string }): Promise<Location[]> {
    const query = new URLSearchParams()
    if (params?.parent_id) query.set('parent_id', params.parent_id)
    if (params?.q) query.set('q', params.q)
    const suffix = query.toString() ? `?${query.toString()}` : ''
    return request<Location[]>(`/api/locations${suffix}`)
  },

  createLocation(payload: {
    id?: string | null
    name: string
    kind: LocationKind
    parent_id?: string | null
    description: string
    controlled_by?: string | null
    adjacent?: Record<string, number>
    danger_level?: number
    tags?: string[]
  }): Promise<Location> {
    return request<Location>('/api/locations', jsonBody(payload))
  },

  patchLocation(
    locationId: string,
    patch: Partial<Omit<Location, 'id'>>,
  ): Promise<Location> {
    return request<Location>(
      `/api/locations/${encodeURIComponent(locationId)}`,
      { method: 'PATCH', body: JSON.stringify(patch) },
    )
  },

  deleteLocation(
    locationId: string,
    migrateTo?: string | null,
  ): Promise<{ deleted: boolean; location_id: string; migrated_to: string | null }> {
    const query = migrateTo
      ? `?migrate_to=${encodeURIComponent(migrateTo)}`
      : ''
    return request(
      `/api/locations/${encodeURIComponent(locationId)}${query}`,
      { method: 'DELETE' },
    )
  },

  listFactions(q?: string): Promise<Faction[]> {
    const suffix = q ? `?q=${encodeURIComponent(q)}` : ''
    return request<Faction[]>(`/api/factions${suffix}`)
  },

  createFaction(payload: {
    id?: string | null
    name: string
    description: string
    hq_location_id?: string | null
    members?: FactionMember[]
    strength?: FactionStrength
    relations?: Record<string, FactionRelation>
    agenda?: Agenda | string | null
    tags?: string[]
  }): Promise<Faction> {
    return request<Faction>('/api/factions', jsonBody(payload))
  },

  patchFaction(
    factionId: string,
    patch: Partial<Omit<Faction, 'id'>>,
  ): Promise<Faction> {
    return request<Faction>(
      `/api/factions/${encodeURIComponent(factionId)}`,
      { method: 'PATCH', body: JSON.stringify(patch) },
    )
  },

  deleteFaction(
    factionId: string,
  ): Promise<{ deleted: boolean; faction_id: string }> {
    return request(
      `/api/factions/${encodeURIComponent(factionId)}`,
      { method: 'DELETE' },
    )
  },

  listItems(params?: {
    holder_id?: string
    location_id?: string
    kind?: ItemKind
    q?: string
  }): Promise<Item[]> {
    const query = new URLSearchParams()
    if (params?.holder_id) query.set('holder_id', params.holder_id)
    if (params?.location_id) query.set('location_id', params.location_id)
    if (params?.kind) query.set('kind', params.kind)
    if (params?.q) query.set('q', params.q)
    const suffix = query.toString() ? `?${query.toString()}` : ''
    return request<Item[]>(`/api/items${suffix}`)
  },

  createItem(payload: {
    id?: string | null
    name: string
    kind: ItemKind
    grade?: string | null
    unique?: boolean
    holder_character_id?: string | null
    location_id?: string | null
    public_description: string
    effects?: string[]
  }): Promise<Item> {
    return request<Item>('/api/items', jsonBody(payload))
  },

  patchItem(
    itemId: string,
    patch: Partial<Omit<Item, 'id'>> & { confirm_transfer?: boolean },
  ): Promise<Item> {
    return request<Item>(
      `/api/items/${encodeURIComponent(itemId)}`,
      { method: 'PATCH', body: JSON.stringify(patch) },
    )
  },

  deleteItem(itemId: string): Promise<{ deleted: boolean; item_id: string }> {
    return request(`/api/items/${encodeURIComponent(itemId)}`, {
      method: 'DELETE',
    })
  },

  /* ----------------------------- V1.7 M18 Facts ---------------------------- */
  listFacts(params?: {
    secrecy?: Secrecy
    subject_id?: string
    scene_id?: string
    critical?: boolean
  }): Promise<Fact[]> {
    const query = new URLSearchParams()
    if (params?.secrecy) query.set('secrecy', params.secrecy)
    if (params?.subject_id) query.set('subject_id', params.subject_id)
    if (params?.scene_id) query.set('scene_id', params.scene_id)
    if (params?.critical !== undefined) {
      query.set('critical', params.critical ? 'true' : 'false')
    }
    const suffix = query.toString() ? `?${query.toString()}` : ''
    return request<Fact[]>(`/api/facts${suffix}`)
  },

  createFact(payload: {
    id?: string | null
    content: string
    subject_ids: string[]
    secrecy?: Secrecy
    known_by?: string[]
    known_by_factions?: string[]
    scope_scene_id?: string | null
    keywords?: string[]
    critical?: boolean
    identity_target_character_id?: string | null
  }): Promise<Fact> {
    return request<Fact>('/api/facts', jsonBody(payload))
  },

  patchFact(
    factId: string,
    patch: {
      content?: string
      subject_ids?: string[]
      secrecy?: Exclude<Secrecy, 'public'>
      known_by?: string[]
      known_by_factions?: string[]
      scope_scene_id?: string | null
      clear_scope_scene_id?: boolean
      keywords?: string[]
      critical?: boolean
      identity_target_character_id?: string | null
      clear_identity_target?: boolean
    },
  ): Promise<Fact> {
    return request<Fact>(`/api/facts/${encodeURIComponent(factId)}`, {
      method: 'PATCH',
      body: JSON.stringify(patch),
    })
  },

  deleteFact(factId: string): Promise<{ deleted: boolean; fact_id: string }> {
    return request(`/api/facts/${encodeURIComponent(factId)}`, {
      method: 'DELETE',
    })
  },

  revealFact(
    factId: string,
    payload: {
      character_ids?: string[]
      faction_ids?: string[]
      event_id?: string | null
      sync_identity_acquaintance?: boolean
    },
  ): Promise<Fact> {
    return request<Fact>(
      `/api/facts/${encodeURIComponent(factId)}/reveal`,
      jsonBody(payload),
    )
  },

  publicizeFact(
    factId: string,
    confirm: boolean,
  ): Promise<PublicizeFactResponse> {
    return request<PublicizeFactResponse>(
      `/api/facts/${encodeURIComponent(factId)}/publicize`,
      jsonBody({ confirm }),
    )
  },

  getCharacterKnowledge(
    characterId: string,
  ): Promise<CharacterKnowledgeResponse> {
    return request<CharacterKnowledgeResponse>(
      `/api/characters/${encodeURIComponent(characterId)}/knowledge`,
    )
  },

  createCharacter(payload: CreateCharacterRequest): Promise<Character> {
    return request<Character>('/api/characters', jsonBody(payload))
  },

  deleteCharacter(characterId: string): Promise<DeleteCharacterResponse> {
    return request<DeleteCharacterResponse>(
      `/api/characters/${encodeURIComponent(characterId)}`,
      { method: 'DELETE' },
    )
  },

  patchCharacter(
    characterId: string,
    patch: CharacterPatch,
  ): Promise<Character> {
    return request<Character>(`/api/characters/${characterId}`, {
      method: 'PATCH',
      body: JSON.stringify(patch),
    })
  },

  uploadCharacterAvatar(characterId: string, file: File): Promise<Character> {
    const form = new FormData()
    form.append('file', file)
    return requestForm<Character>(
      `/api/characters/${encodeURIComponent(characterId)}/avatar`,
      form,
    )
  },

  deleteCharacterAvatar(characterId: string): Promise<Character> {
    return request<Character>(
      `/api/characters/${encodeURIComponent(characterId)}/avatar`,
      { method: 'DELETE' },
    )
  },

  characterAvatarUrl(
    characterId: string,
    avatarFile?: string | null,
    version = 0,
  ): string | null {
    if (!avatarFile) return null
    const params = new URLSearchParams({ f: avatarFile })
    if (version > 0) params.set('v', String(version))
    return `${API_BASE}/api/characters/${encodeURIComponent(characterId)}/avatar?${params.toString()}`
  },

  getScenePresets(): Promise<ScenePreset[]> {
    return request<ScenePreset[]>('/api/scenes/presets')
  },

  saveScenePresets(presets: ScenePreset[]): Promise<ScenePreset[]> {
    return request<ScenePreset[]>('/api/scenes/presets', {
      method: 'PUT',
      body: JSON.stringify({ presets }),
    })
  },

  /* ------------------------------ V1.6 assist ------------------------------ */
  assistWorld(payload: AssistWorldRequest): Promise<AssistWorldResponse> {
    return request<AssistWorldResponse>('/api/assist/world', jsonBody(payload))
  },

  assistCharacter(
    payload: AssistCharacterRequest,
  ): Promise<AssistCharacterResponse> {
    return request<AssistCharacterResponse>(
      '/api/assist/character',
      jsonBody(payload),
    )
  },

  assistScene(payload: AssistSceneRequest): Promise<AssistSceneResponse> {
    return request<AssistSceneResponse>('/api/assist/scene', jsonBody(payload))
  },

  timeskip(days: number): Promise<TimeskipPayload> {
    return request<TimeskipPayload>('/api/world/timeskip', {
      method: 'POST',
      body: JSON.stringify({ days }),
    })
  },

  createScene(payload: CreateSceneRequest): Promise<Scene> {
    return request<Scene>('/api/scenes', {
      method: 'POST',
      body: JSON.stringify(payload),
    })
  },

  patchScene(sceneId: string, patch: ScenePatch): Promise<Scene> {
    return request<Scene>(`/api/scenes/${encodeURIComponent(sceneId)}`, {
      method: 'PATCH',
      body: JSON.stringify(patch),
    })
  },

  suspendScene(sceneId: string): Promise<Scene> {
    return request<Scene>(
      `/api/scenes/${encodeURIComponent(sceneId)}/suspend`,
      jsonBody({}),
    )
  },

  resumeScene(sceneId: string): Promise<Scene> {
    return request<Scene>(
      `/api/scenes/${encodeURIComponent(sceneId)}/resume`,
      jsonBody({}),
    )
  },

  undoTurn(sceneId: string): Promise<UndoTurnPayload> {
    return request<UndoTurnPayload>(
      `/api/scenes/${encodeURIComponent(sceneId)}/undo_turn`,
      { method: 'POST', body: JSON.stringify({}) },
    )
  },

  inject(sceneId: string, payload: InjectRequest): Promise<SceneEvent> {
    return request<SceneEvent>(`/api/scenes/${sceneId}/inject`, {
      method: 'POST',
      body: JSON.stringify(payload),
    })
  },

  resolveRuleProposal(
    sceneId: string,
    proposalId: string,
    decision: 'approve' | 'reject',
  ): Promise<ResolveRuleProposalResponse> {
    return request<ResolveRuleProposalResponse>(
      `/api/scenes/${encodeURIComponent(sceneId)}/proposals/${encodeURIComponent(proposalId)}`,
      jsonBody({ decision }),
    )
  },

  settle(sceneId: string, payload: SettleRequest): Promise<SettlePayload> {
    return request<SettlePayload>(`/api/scenes/${sceneId}/settle`, {
      method: 'POST',
      body: JSON.stringify(payload),
    })
  },

  writerRender(payload: WriterRenderRequest): Promise<WriterPayload> {
    return request<WriterPayload>('/api/writer/render', {
      method: 'POST',
      body: JSON.stringify(payload),
    })
  },

  listChapters(order: 'asc' | 'desc' = 'asc'): Promise<ChapterMeta[]> {
    return request<ChapterMeta[]>(`/api/writer/chapters?order=${order}`)
  },

  getChapter(chapterId: string): Promise<ChapterDetail> {
    return request<ChapterDetail>(
      `/api/writer/chapters/${encodeURIComponent(chapterId)}`,
    )
  },

  updateChapter(
    chapterId: string,
    patch: ChapterPatch,
  ): Promise<ChapterDetail> {
    return request<ChapterDetail>(
      `/api/writer/chapters/${encodeURIComponent(chapterId)}`,
      {
        method: 'PATCH',
        body: JSON.stringify(patch),
      },
    )
  },

  deleteChapter(chapterId: string): Promise<DeleteChapterResponse> {
    return request<DeleteChapterResponse>(
      `/api/writer/chapters/${encodeURIComponent(chapterId)}`,
      { method: 'DELETE' },
    )
  },

  exportChapters(chapterIds?: string[]): Promise<Blob> {
    const query =
      chapterIds && chapterIds.length > 0
        ? `?chapter_ids=${encodeURIComponent(chapterIds.join(','))}`
        : ''
    return requestBlob(`/api/writer/chapters/export${query}`)
  },

  /* ------------------------------- V1.5 usage ------------------------------ */
  usage(period: UsagePeriod, groupBy: UsageGroupBy): Promise<UsageReport> {
    const query = new URLSearchParams({ period, group_by: groupBy })
    return request<UsageReport>(`/api/usage?${query.toString()}`)
  },

  usageRecent(limit = 50): Promise<UsageRecord[]> {
    return request<UsageRecord[]>(`/api/usage/recent?limit=${limit}`)
  },

  usagePricing(): Promise<PricingStatusResponse> {
    return request<PricingStatusResponse>('/api/usage/pricing')
  },

  /* ------------------------------- V1.5 lore ------------------------------- */
  getLorebook(): Promise<Lorebook> {
    return request<Lorebook>('/api/lorebook')
  },

  createLoreEntry(draft: LoreEntryDraft): Promise<LoreEntry> {
    return request<LoreEntry>('/api/lorebook/entries', jsonBody(draft))
  },

  updateLoreEntry(id: string, draft: LoreEntryDraft): Promise<LoreEntry> {
    return request<LoreEntry>(
      `/api/lorebook/entries/${encodeURIComponent(id)}`,
      { method: 'PUT', body: JSON.stringify(draft) },
    )
  },

  deleteLoreEntry(id: string): Promise<{ deleted: boolean }> {
    return request<{ deleted: boolean }>(
      `/api/lorebook/entries/${encodeURIComponent(id)}`,
      { method: 'DELETE' },
    )
  },

  replaceLorebook(lorebook: Lorebook): Promise<Lorebook> {
    return request<Lorebook>('/api/lorebook', {
      method: 'PUT',
      body: JSON.stringify(lorebook),
    })
  },

  previewLore(payload: LorePreviewRequest): Promise<LorePreviewResult> {
    return request<LorePreviewResult>('/api/lorebook/preview', jsonBody(payload))
  },

  /* ------------------------------ V1.5 prompts ----------------------------- */
  getPrompts(): Promise<PromptInfo[]> {
    return request<PromptInfo[]>('/api/prompts')
  },

  getPrompt(name: string): Promise<PromptDetail> {
    return request<PromptDetail>(`/api/prompts/${encodeURIComponent(name)}`)
  },

  savePrompt(name: string, content: string): Promise<PromptDetail> {
    return request<PromptDetail>(
      `/api/prompts/${encodeURIComponent(name)}`,
      { method: 'PUT', body: JSON.stringify({ content }) },
    )
  },

  restorePrompt(name: string): Promise<PromptDetail> {
    return request<PromptDetail>(
      `/api/prompts/${encodeURIComponent(name)}`,
      { method: 'DELETE' },
    )
  },

  previewPrompt(
    name: string,
    content?: string,
  ): Promise<PromptPreviewResult> {
    return request<PromptPreviewResult>(
      `/api/prompts/${encodeURIComponent(name)}/preview`,
      jsonBody(content === undefined ? {} : { content }),
    )
  },

  /* ----------------------------- V1.5 templates ---------------------------- */
  getTemplates(): Promise<TemplateSummary[]> {
    return request<TemplateSummary[]>('/api/templates')
  },

  getTemplate(id: string): Promise<TemplateDetail> {
    return request<TemplateDetail>(
      `/api/templates/${encodeURIComponent(id)}`,
    )
  },

  saveTemplate(payload: TemplateCreateRequest): Promise<TemplateSummary> {
    return request<TemplateSummary>('/api/templates', jsonBody(payload))
  },

  deleteTemplate(id: string): Promise<{ deleted: boolean }> {
    return request<{ deleted: boolean }>(
      `/api/templates/${encodeURIComponent(id)}`,
      { method: 'DELETE' },
    )
  },

  exportTemplate(id: string): Promise<Blob> {
    return requestBlob(`/api/templates/${encodeURIComponent(id)}/export`)
  },

  exportCurrent(): Promise<Blob> {
    return requestBlob('/api/templates/current/export')
  },

  importTemplate(file: File, overwrite: boolean): Promise<TemplateSummary> {
    const form = new FormData()
    form.append('file', file)
    form.append('overwrite', overwrite ? 'true' : 'false')
    return requestForm<TemplateSummary>('/api/templates/import', form)
  },

  activateTemplate(id: string): Promise<WorldOverview> {
    return request<WorldOverview>(
      `/api/templates/${encodeURIComponent(id)}/activate`,
      jsonBody({ confirm: true }),
    )
  },

  /* ------------------------------ V1.5 history ----------------------------- */
  getHistory(): Promise<HistoryOverview> {
    return request<HistoryOverview>('/api/history')
  },

  manualCommit(summary?: string): Promise<CommitInfo> {
    return request<CommitInfo>(
      '/api/history/commits',
      jsonBody({ summary: summary ?? null }),
    )
  },

  restoreCommit(
    commitSha: string,
    branchName?: string,
  ): Promise<RestoreResult> {
    return request<RestoreResult>(
      '/api/history/restore',
      jsonBody({
        commit_sha: commitSha,
        branch_name: branchName ?? null,
      }),
    )
  },

  createBranch(name: string, fromCommit: string): Promise<BranchInfo> {
    return request<BranchInfo>(
      '/api/history/branches',
      jsonBody({ name, from_commit: fromCommit }),
    )
  },

  switchBranch(name: string): Promise<RestoreResult> {
    return request<RestoreResult>(
      `/api/history/branches/${encodeURIComponent(name)}/switch`,
      { method: 'POST', body: JSON.stringify({}) },
    )
  },

  deleteBranch(name: string, force = false): Promise<{ deleted: boolean }> {
    return request<{ deleted: boolean }>(
      `/api/history/branches/${encodeURIComponent(name)}`,
      { method: 'DELETE', body: JSON.stringify({ force }) },
    )
  },

  commitDiff(sha: string): Promise<CommitDiffResult> {
    return request<CommitDiffResult>(
      `/api/history/commits/${encodeURIComponent(sha)}/diff`,
    )
  },

  /* ------------------------- V1.7 M19 Events & Memory ----------------------- */
  listEvents(params?: {
    participant_id?: string
    entity_id?: string
    location_id?: string
    kind?: WorldEventKind
    day_from?: number
    day_to?: number
    limit?: number
    offset?: number
  }): Promise<EventListResponse> {
    const query = new URLSearchParams()
    if (params?.participant_id) {
      query.set('participant_id', params.participant_id)
    }
    if (params?.entity_id) query.set('entity_id', params.entity_id)
    if (params?.location_id) query.set('location_id', params.location_id)
    if (params?.kind) query.set('kind', params.kind)
    if (params?.day_from !== undefined) {
      query.set('day_from', String(params.day_from))
    }
    if (params?.day_to !== undefined) {
      query.set('day_to', String(params.day_to))
    }
    if (params?.limit !== undefined) query.set('limit', String(params.limit))
    if (params?.offset !== undefined) query.set('offset', String(params.offset))
    const suffix = query.toString() ? `?${query.toString()}` : ''
    return request<EventListResponse>(`/api/events${suffix}`)
  },

  getCharacterMemories(
    characterId: string,
  ): Promise<CharacterMemoriesResponse> {
    return request<CharacterMemoriesResponse>(
      `/api/characters/${encodeURIComponent(characterId)}/memories`,
    )
  },

  patchCharacterMemory(
    characterId: string,
    eventId: string,
    patch: MemoryRefPatch,
  ): Promise<CharacterMemoriesResponse> {
    return request<CharacterMemoriesResponse>(
      `/api/characters/${encodeURIComponent(characterId)}/memories/${encodeURIComponent(eventId)}`,
      { method: 'PATCH', body: JSON.stringify(patch) },
    )
  },

  putCharacterCommitments(
    characterId: string,
    coreCommitments: string[],
  ): Promise<Character> {
    return request<Character>(
      `/api/characters/${encodeURIComponent(characterId)}/commitments`,
      {
        method: 'PUT',
        body: JSON.stringify({ core_commitments: coreCommitments }),
      },
    )
  },

  summarizeCharacterMemories(
    characterId: string,
  ): Promise<CharacterMemoriesResponse> {
    return request<CharacterMemoriesResponse>(
      `/api/characters/${encodeURIComponent(characterId)}/memories/summarize`,
      jsonBody({}),
    )
  },

  draftWorldRulesSummary(): Promise<WorldRulesSummaryDraftResponse> {
    return request<WorldRulesSummaryDraftResponse>(
      '/api/world/rules-summary',
      jsonBody({}),
    )
  },

  /* -------------------- V2.0 M21 World Sim & Proposals --------------------- */
  previewTimeskip(
    payload: TimeskipPreviewRequest,
  ): Promise<TimeskipPreviewResponse> {
    return request<TimeskipPreviewResponse>(
      '/api/world/sim/preview',
      jsonBody(payload),
    )
  },

  simTimeskip(
    payload: WorldSimTimeskipRequest,
  ): Promise<WorldSimTimeskipPayload> {
    return request<WorldSimTimeskipPayload>(
      '/api/world/sim/timeskip',
      jsonBody(payload),
    )
  },

  listProposals(params?: {
    status?: ProposalStatus
    kind?: ProposalKind
    source_scene_id?: string
  }): Promise<Proposal[]> {
    const query = new URLSearchParams()
    if (params?.status) query.set('status', params.status)
    if (params?.kind) query.set('kind', params.kind)
    if (params?.source_scene_id) {
      query.set('source_scene_id', params.source_scene_id)
    }
    const suffix = query.toString() ? `?${query.toString()}` : ''
    return request<Proposal[]>(`/api/proposals${suffix}`)
  },

  getProposal(proposalId: string): Promise<Proposal> {
    return request<Proposal>(
      `/api/proposals/${encodeURIComponent(proposalId)}`,
    )
  },

  resolveProposal(
    proposalId: string,
    payload: ResolveProposalRequest,
  ): Promise<ResolveProposalResponse> {
    return request<ResolveProposalResponse>(
      `/api/proposals/${encodeURIComponent(proposalId)}/resolve`,
      jsonBody(payload),
    )
  },

  deleteProposal(
    proposalId: string,
    force = false,
  ): Promise<{ deleted: boolean; proposal_id: string }> {
    const suffix = force ? '?force=true' : ''
    return request<{ deleted: boolean; proposal_id: string }>(
      `/api/proposals/${encodeURIComponent(proposalId)}${suffix}`,
      { method: 'DELETE' },
    )
  },

  spawnExtras(payload: SpawnExtraRequest): Promise<SpawnExtraResponse> {
    return request<SpawnExtraResponse>(
      '/api/characters/extras/spawn',
      jsonBody(payload),
    )
  },

  promoteCharacter(
    characterId: string,
    payload: PromoteCharacterRequest,
  ): Promise<Character> {
    return request<Character>(
      `/api/characters/${encodeURIComponent(characterId)}/promote`,
      jsonBody(payload),
    )
  },

  /* ------------------------- V2.0 M23 Narrative ---------------------------- */
  getNarrativeOverview(): Promise<NarrativeOverview> {
    return request<NarrativeOverview>('/api/narrative')
  },

  createVolume(payload: {
    id?: string | null
    title: string
    synopsis?: string | null
  }): Promise<Volume> {
    return request<Volume>('/api/narrative/volumes', jsonBody(payload))
  },

  updateVolume(
    volumeId: string,
    patch: { title?: string; synopsis?: string | null; clear_synopsis?: boolean },
  ): Promise<Volume> {
    return request<Volume>(
      `/api/narrative/volumes/${encodeURIComponent(volumeId)}`,
      { method: 'PATCH', body: JSON.stringify(patch) },
    )
  },

  deleteVolume(volumeId: string): Promise<{ deleted: boolean; id: string }> {
    return request<{ deleted: boolean; id: string }>(
      `/api/narrative/volumes/${encodeURIComponent(volumeId)}`,
      { method: 'DELETE' },
    )
  },

  createArc(
    volumeId: string,
    payload: {
      id?: string | null
      title: string
      status?: ArcStatus
      synopsis?: string | null
    },
  ): Promise<Arc> {
    return request<Arc>(
      `/api/narrative/volumes/${encodeURIComponent(volumeId)}/arcs`,
      jsonBody(payload),
    )
  },

  updateArc(
    arcId: string,
    patch: {
      title?: string
      status?: ArcStatus
      synopsis?: string | null
      clear_synopsis?: boolean
    },
  ): Promise<Arc> {
    return request<Arc>(
      `/api/narrative/arcs/${encodeURIComponent(arcId)}`,
      { method: 'PATCH', body: JSON.stringify(patch) },
    )
  },

  deleteArc(arcId: string): Promise<{ deleted: boolean; id: string }> {
    return request<{ deleted: boolean; id: string }>(
      `/api/narrative/arcs/${encodeURIComponent(arcId)}`,
      { method: 'DELETE' },
    )
  },

  summarizeArc(arcId: string): Promise<NarrativeSummaryResponse> {
    return request<NarrativeSummaryResponse>(
      `/api/narrative/arcs/${encodeURIComponent(arcId)}/summarize`,
      jsonBody({}),
    )
  },

  summarizeVolume(volumeId: string): Promise<NarrativeSummaryResponse> {
    return request<NarrativeSummaryResponse>(
      `/api/narrative/volumes/${encodeURIComponent(volumeId)}/summarize`,
      jsonBody({}),
    )
  },

  createCommitment(payload: {
    id?: string | null
    title: string
    party_ids: string[]
    deadline_day: number
    warn_days_before?: number
    stakes: string
    location_id?: string | null
    secrecy_fact_id?: string | null
  }): Promise<Commitment> {
    return request<Commitment>('/api/narrative/commitments', jsonBody(payload))
  },

  updateCommitment(
    commitmentId: string,
    patch: {
      title?: string
      party_ids?: string[]
      deadline_day?: number
      warn_days_before?: number
      stakes?: string
      location_id?: string | null
      clear_location_id?: boolean
      secrecy_fact_id?: string | null
      clear_secrecy_fact_id?: boolean
      status?: CommitmentStatus
    },
  ): Promise<Commitment> {
    return request<Commitment>(
      `/api/narrative/commitments/${encodeURIComponent(commitmentId)}`,
      { method: 'PATCH', body: JSON.stringify(patch) },
    )
  },

  deleteCommitment(
    commitmentId: string,
  ): Promise<{ deleted: boolean; id: string }> {
    return request<{ deleted: boolean; id: string }>(
      `/api/narrative/commitments/${encodeURIComponent(commitmentId)}`,
      { method: 'DELETE' },
    )
  },

  createThread(payload: {
    id?: string | null
    title: string
    description?: string | null
    planted_event_id?: string | null
    arc_id?: string | null
    secrecy_fact_id?: string | null
    status?: ThreadStatus
  }): Promise<ThreadMutationResponse> {
    return request<ThreadMutationResponse>(
      '/api/narrative/threads',
      jsonBody(payload),
    )
  },

  updateThread(
    threadId: string,
    patch: {
      title?: string
      description?: string | null
      clear_description?: boolean
      add_hint_event_id?: string | null
      payoff_event_id?: string | null
      arc_id?: string | null
      clear_arc_id?: boolean
      secrecy_fact_id?: string | null
      clear_secrecy_fact_id?: boolean
      status?: ThreadStatus
    },
  ): Promise<ThreadMutationResponse> {
    return request<ThreadMutationResponse>(
      `/api/narrative/threads/${encodeURIComponent(threadId)}`,
      { method: 'PATCH', body: JSON.stringify(patch) },
    )
  },

  deleteThread(threadId: string): Promise<{ deleted: boolean; id: string }> {
    return request<{ deleted: boolean; id: string }>(
      `/api/narrative/threads/${encodeURIComponent(threadId)}`,
      { method: 'DELETE' },
    )
  },

  applyThreadSuggestion(payload: {
    scene_id: string
    action: 'plant' | 'hint' | 'payoff'
    thread_id?: string | null
    title: string
    reason?: string
    arc_id?: string | null
    secrecy_fact_id?: string | null
  }): Promise<ThreadMutationResponse> {
    return request<ThreadMutationResponse>(
      '/api/narrative/threads/apply-suggestion',
      jsonBody(payload),
    )
  },

  /* ----------------------------- V2.0 M24 Workbench ------------------------ */
  batchResolveProposals(
    payload: BatchResolveProposalsRequest,
  ): Promise<BatchResolveProposalsResponse> {
    return request<BatchResolveProposalsResponse>(
      '/api/proposals/batch-resolve',
      jsonBody(payload),
    )
  },

  workbenchSearch(params?: {
    q?: string
    kinds?: SearchEntityKind[]
    limit?: number
  }): Promise<WorkbenchSearchResponse> {
    const query = new URLSearchParams()
    if (params?.q) query.set('q', params.q)
    for (const kind of params?.kinds ?? []) {
      query.append('kinds', kind)
    }
    if (params?.limit !== undefined) query.set('limit', String(params.limit))
    const suffix = query.toString() ? `?${query.toString()}` : ''
    return request<WorkbenchSearchResponse>(`/api/workbench/search${suffix}`)
  },

  entityReferences(
    kind: SearchEntityKind,
    entityId: string,
  ): Promise<EntityReferencesResponse> {
    return request<EntityReferencesResponse>(
      `/api/workbench/references/${encodeURIComponent(kind)}/${encodeURIComponent(entityId)}`,
    )
  },

  relationGraph(params?: {
    faction_id?: string | null
    location_id?: string | null
    arc_id?: string | null
    tier?: CharacterTier | null
    q?: string | null
    limit?: number
  }): Promise<RelationGraphResponse> {
    const query = new URLSearchParams()
    if (params?.faction_id) query.set('faction_id', params.faction_id)
    if (params?.location_id) query.set('location_id', params.location_id)
    if (params?.arc_id) query.set('arc_id', params.arc_id)
    if (params?.tier) query.set('tier', params.tier)
    if (params?.q) query.set('q', params.q)
    if (params?.limit !== undefined) query.set('limit', String(params.limit))
    const suffix = query.toString() ? `?${query.toString()}` : ''
    return request<RelationGraphResponse>(
      `/api/workbench/relations/graph${suffix}`,
    )
  },

  factionGraph(): Promise<FactionGraphResponse> {
    return request<FactionGraphResponse>('/api/workbench/factions/graph')
  },

  locationMap(): Promise<LocationMapResponse> {
    return request<LocationMapResponse>('/api/workbench/locations/map')
  },

  getInbox(): Promise<InboxResponse> {
    return request<InboxResponse>('/api/workbench/inbox')
  },

  extractLoreImport(
    payload: ImportExtractRequest,
  ): Promise<ImportExtractResponse> {
    return request<ImportExtractResponse>(
      '/api/workbench/import/extract',
      jsonBody(payload),
    )
  },

  commitLoreImport(
    payload: ImportCommitRequest,
  ): Promise<ImportCommitResponse> {
    return request<ImportCommitResponse>(
      '/api/workbench/import/commit',
      jsonBody(payload),
    )
  },

  listTutorialDocs(): Promise<TutorialDocMeta[]> {
    return request<TutorialDocMeta[]>('/api/tutorial/docs')
  },

  getTutorialDoc(docId: string): Promise<TutorialDocDetail> {
    return request<TutorialDocDetail>(
      `/api/tutorial/docs/${encodeURIComponent(docId)}`,
    )
  },

  tutorialImageUrl(imageName: string): string {
    return `${API_BASE}/api/tutorial/images/${encodeURIComponent(imageName)}`
  },
}
