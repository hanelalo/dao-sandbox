import type {
  AssistCharacterRequest,
  AssistCharacterResponse,
  AssistSceneRequest,
  AssistSceneResponse,
  AssistWorldRequest,
  AssistWorldResponse,
  BranchInfo,
  ChapterDetail,
  ChapterMeta,
  ChapterPatch,
  Character,
  CharacterPatch,
  CommitDiffResult,
  CommitInfo,
  CreateCharacterRequest,
  CreateSceneRequest,
  DeleteChapterResponse,
  DeleteCharacterResponse,
  HistoryOverview,
  InjectRequest,
  Lorebook,
  LoreEntry,
  LoreEntryDraft,
  LorePreviewRequest,
  LorePreviewResult,
  PricingStatusResponse,
  PromptDetail,
  PromptInfo,
  PromptPreviewResult,
  ResetWorldRequest,
  RestoreResult,
  Scene,
  SceneEvent,
  ScenePatch,
  ScenePreset,
  SettlePayload,
  SettleRequest,
  TemplateCreateRequest,
  TemplateDetail,
  TemplateSummary,
  TimeskipPayload,
  UndoTurnPayload,
  UsageGroupBy,
  UsagePeriod,
  UsageRecord,
  UsageReport,
  World,
  WorldOverview,
  WorldPatch,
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
}
