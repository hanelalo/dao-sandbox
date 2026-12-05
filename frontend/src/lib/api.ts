import type {
  Character,
  CharacterPatch,
  CreateSceneRequest,
  InjectRequest,
  Scene,
  SceneEvent,
  SettlePayload,
  SettleRequest,
  TimeskipPayload,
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

  constructor(status: number, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

interface ProblemDetail {
  detail?: unknown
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
    )
  }

  return (await response.json()) as T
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

  patchCharacter(
    characterId: string,
    patch: CharacterPatch,
  ): Promise<Character> {
    return request<Character>(`/api/characters/${characterId}`, {
      method: 'PATCH',
      body: JSON.stringify(patch),
    })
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
}
