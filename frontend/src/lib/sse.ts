import { API_BASE, ApiError } from '@/lib/api'
import type { StageStreamEvent } from '@/types/api'

interface StreamOptions {
  forcedActorId: string | null
  signal?: AbortSignal
  onEvent: (event: StageStreamEvent) => void
}

function parseBlock(block: string): StageStreamEvent | null {
  let eventName = 'message'
  const dataLines: string[] = []

  for (const line of block.split(/\r?\n/)) {
    if (line.startsWith('event:')) {
      eventName = line.slice(6).trim()
    } else if (line.startsWith('data:')) {
      dataLines.push(line.slice(5).trimStart())
    }
  }

  if (dataLines.length === 0) return null
  const raw = dataLines.join('\n')
  let data: unknown
  try {
    data = JSON.parse(raw)
  } catch {
    return null
  }

  switch (eventName) {
    case 'actor_picked':
    case 'char_acted':
    case 'turn_done':
    case 'error':
      return { name: eventName, data } as StageStreamEvent
    default:
      return null
  }
}

/**
 * 以 POST + fetch stream 消费 next_turn 的 SSE。
 * EventSource 只能 GET，因此这里手工解析 `event:` / `data:` 帧。
 */
export async function streamNextTurn(
  sceneId: string,
  { forcedActorId, signal, onEvent }: StreamOptions,
): Promise<void> {
  const response = await fetch(
    `${API_BASE}/api/scenes/${sceneId}/next_turn`,
    {
      method: 'POST',
      signal,
      headers: {
        Accept: 'text/event-stream',
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(
        forcedActorId ? { forced_actor_id: forcedActorId } : {},
      ),
    },
  )

  if (!response.ok) {
    let detail = `推演请求失败（HTTP ${response.status}）`
    try {
      const payload = (await response.json()) as { detail?: unknown }
      if (typeof payload.detail === 'string') detail = payload.detail
    } catch {
      // 保留默认提示
    }
    throw new ApiError(response.status, detail)
  }

  if (!response.body) {
    throw new ApiError(502, '后端未返回 SSE 数据流')
  }

  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''

  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      buffer = buffer.replace(/\r\n/g, '\n')

      let boundary = buffer.indexOf('\n\n')
      while (boundary !== -1) {
        const block = buffer.slice(0, boundary)
        buffer = buffer.slice(boundary + 2)
        const event = parseBlock(block)
        if (event) onEvent(event)
        boundary = buffer.indexOf('\n\n')
      }
    }

    const tail = parseBlock(buffer.trim())
    if (tail) onEvent(tail)
  } finally {
    reader.releaseLock()
  }
}
