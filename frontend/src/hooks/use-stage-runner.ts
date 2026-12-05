import { useCallback, useEffect, useRef } from 'react'
import { toast } from 'sonner'
import { api, ApiError } from '@/lib/api'
import { streamNextTurn } from '@/lib/sse'
import {
  getSandboxState,
  selectCurrentScene,
  useSandboxStore,
  type StageFailure,
} from '@/store/sandbox-store'
import type { InjectRequest, NextTurnPayload } from '@/types/api'

function toStageError(
  error: unknown,
  source: StageFailure['source'],
): StageFailure {
  if (error instanceof ApiError) {
    return {
      message: error.message,
      error_type: error.name,
      status_code: error.status,
      source,
    }
  }
  return {
    message:
      error instanceof Error ? error.message : '未知错误，请查看后端日志',
    error_type: 'Error',
    status_code: 500,
    source,
  }
}

export function useStageRunner() {
  const scene = useSandboxStore(selectCurrentScene)
  const isAutoPlaying = useSandboxStore((state) => state.isAutoPlaying)
  const isGenerating = useSandboxStore((state) => state.isGenerating)
  const isSettling = useSandboxStore((state) => state.isSettling)
  const isInjecting = useSandboxStore((state) => state.isInjecting)
  const isTimeskipping = useSandboxStore((state) => state.isTimeskipping)
  const isBusy =
    isGenerating || isSettling || isInjecting || isTimeskipping
  const runTurnRef = useRef<() => Promise<void>>(async () => {})

  const executeInject = useCallback(
    async (sceneId: string, payload: InjectRequest): Promise<boolean> => {
      const state = getSandboxState()
      if (state.currentSceneId !== sceneId) {
        state.setPendingInject(null)
        toast.info('当前场景已切换，排队的天道事件已取消')
        return false
      }

      state.setInjecting(true)
      state.setStageError(null)
      try {
        const event = await api.inject(sceneId, payload)
        const latest = getSandboxState()
        const target = latest.scenes.find(
          (item) => item.scene_id === sceneId,
        )
        if (target) {
          latest.updateScene({
            ...target,
            events: [...target.events, event],
          })
        }
        if (latest.pendingInject?.sceneId === sceneId) {
          latest.setPendingInject(null)
        }
        // reveal_phrases 会持久化到角色；后台同步一次角色表，避免 X 光面板过期。
        const overview = await api.getWorld()
        const synced = getSandboxState()
        synced.mergeCharacters(overview.characters)
        synced.setWorld(overview.world)
        toast.success('天道已降临')
        return true
      } catch (error) {
        const stageError = toStageError(error, 'inject')
        getSandboxState().setStageError(stageError)
        if (stageError.status_code === 422) {
          toast.error(
            '事件包含未声明的秘密或他人内心；如为合法揭示，请填写揭示短语',
          )
        } else {
          toast.error(stageError.message)
        }
        return false
      } finally {
        getSandboxState().setInjecting(false)
      }
    },
    [],
  )

  const submitInject = useCallback(
    async (payload: InjectRequest): Promise<boolean> => {
      const state = getSandboxState()
      const sceneId = state.currentSceneId
      if (!sceneId) return false
      if (state.isSettling || state.isTimeskipping) {
        toast.info('结算 / 快进进行中，暂不能降下天道事件')
        return false
      }
      if (state.isInjecting) return false
      // 天道事件优先于自动播放：先停表，再等待当前轮落盘后发送。
      state.setAutoPlaying(false)
      if (state.isGenerating) {
        state.setPendingInject({ sceneId, payload })
        toast.info('本轮推演进行中，结束后自动降下天道')
        return true
      }
      // 直接发送前清掉可能残留的旧队列，避免它在未来轮次“迟到执行”。
      if (state.pendingInject) {
        state.setPendingInject(null)
      }
      return executeInject(sceneId, payload)
    },
    [executeInject],
  )

  const runTurn = useCallback(async () => {
    const state = getSandboxState()
    const sceneId = state.currentSceneId
    if (
      !sceneId ||
      state.isGenerating ||
      state.isSettling ||
      state.isInjecting ||
      state.isTimeskipping
    ) {
      return
    }
    const current = state.scenes.find((item) => item.scene_id === sceneId)
    if (!current || current.status !== 'ACTIVE') return

    // 点名只作用于下一轮：记录本轮实际使用的值，成功后再按需复位。
    const forcedForTurn = state.forcedNextActorId

    state.setGenerating(true)
    state.setStageError(null)
    state.setPendingActor(null)
    state.setLiveEvent(null)

    let finished: NextTurnPayload | null = null
    let streamError: StageFailure | null = null

    const discardQueuedInject = (reason: string) => {
      const queued = getSandboxState().pendingInject
      // 只清理本轮所属场景的队列；切换后为新场景排队的事件不能被旧场景失败误清。
      if (!queued || queued.sceneId !== sceneId) return
      getSandboxState().setPendingInject(null)
      toast.info(`排队的天道事件已取消：${reason}`)
    }

    /** 旧场景本轮已结束：若用户当前正看着另一个场景且它有排队事件，立即补发。 */
    const flushCurrentSceneQueue = async () => {
      const queued = getSandboxState().pendingInject
      if (!queued || queued.sceneId !== getSandboxState().currentSceneId) {
        return
      }
      getSandboxState().setPendingInject(null)
      await executeInject(queued.sceneId, queued.payload)
    }

    try {
      await streamNextTurn(sceneId, {
        forcedActorId: forcedForTurn,
        onEvent: (event) => {
          const store = getSandboxState()
          // 切到别的场景后，旧场景的实时气泡与报错不再渲染到当前舞台。
          const stillCurrent = store.currentSceneId === sceneId
          switch (event.name) {
            case 'actor_picked':
              if (stillCurrent) store.setPendingActor(event.data)
              break
            case 'char_acted':
              if (stillCurrent) store.setLiveEvent(event.data)
              break
            case 'turn_done':
              finished = event.data
              store.applyTurn(event.data)
              break
            case 'error':
              streamError = { ...event.data, source: 'turn' }
              if (stillCurrent) store.setStageError(streamError)
              break
          }
        },
      })
    } catch (error) {
      streamError = toStageError(error, 'turn')
      const store = getSandboxState()
      const stillCurrent = store.currentSceneId === sceneId
      if (stillCurrent) store.setStageError(streamError)
      store.setGenerating(false)
      if (stillCurrent) store.setAutoPlaying(false)
      store.setPendingActor(null)
      store.setLiveEvent(null)
      discardQueuedInject('本轮推演失败')
      if (stillCurrent) toast.error(streamError.message)
      await flushCurrentSceneQueue()
      return
    }

    if (streamError) {
      const store = getSandboxState()
      const stillCurrent = store.currentSceneId === sceneId
      store.setGenerating(false)
      if (stillCurrent) store.setAutoPlaying(false)
      store.setPendingActor(null)
      store.setLiveEvent(null)
      discardQueuedInject('本轮推演失败')
      if (stillCurrent) {
        toast.error(
          store.stageError?.message ?? '本轮推演失败，请重试',
        )
      }
      await flushCurrentSceneQueue()
      return
    }

    if (!finished) {
      const error: StageFailure = {
        message: 'SSE 数据流意外中断，本轮未确认落盘；请重试本轮',
        error_type: 'StreamInterrupted',
        status_code: 502,
        source: 'turn',
      }
      const store = getSandboxState()
      const stillCurrent = store.currentSceneId === sceneId
      if (stillCurrent) store.setStageError(error)
      store.setGenerating(false)
      if (stillCurrent) store.setAutoPlaying(false)
      store.setPendingActor(null)
      store.setLiveEvent(null)
      discardQueuedInject('本轮推演未确认落盘')
      if (stillCurrent) toast.error(error.message)
      await flushCurrentSceneQueue()
      return
    }

    const store = getSandboxState()
    store.setGenerating(false)
    if (store.forcedNextActorId === forcedForTurn) {
      store.setForcedNextActorId(null)
    }

    const queuedInject = store.pendingInject
    if (queuedInject) {
      store.setPendingInject(null)
      if (queuedInject.sceneId === getSandboxState().currentSceneId) {
        await executeInject(queuedInject.sceneId, queuedInject.payload)
      } else {
        toast.info('当前场景已切换，排队的天道事件已取消')
      }
    }
  }, [executeInject])

  runTurnRef.current = runTurn

  useEffect(() => {
    if (!isAutoPlaying || isBusy) return
    if (!scene || scene.status !== 'ACTIVE') return
    const timer = window.setTimeout(() => {
      void runTurnRef.current()
    }, 1500)
    return () => window.clearTimeout(timer)
  }, [isAutoPlaying, isBusy, scene])

  const toggleAutoPlay = useCallback(() => {
    const store = getSandboxState()
    if (store.isAutoPlaying) {
      // 安全暂停：只在本地停表，当前轮 SSE 会继续到 turn_done 落盘。
      store.setAutoPlaying(false)
      return
    }
    if (
      store.isGenerating ||
      store.isSettling ||
      store.isInjecting ||
      store.isTimeskipping
    ) {
      toast.info('当前有操作在进行，请稍后再开始自动播放')
      return
    }
    const current = store.scenes.find(
      (item) => item.scene_id === store.currentSceneId,
    )
    if (!current || current.status !== 'ACTIVE') {
      toast.error('当前场景已结算，无法自动播放')
      return
    }
    store.setAutoPlaying(true)
  }, [])

  const settleScene = useCallback(async (triggerEvolutionIds: string[]) => {
    const store = getSandboxState()
    const sceneId = store.currentSceneId
    if (
      !sceneId ||
      store.isSettling ||
      store.isGenerating ||
      store.isInjecting ||
      store.isTimeskipping
    ) {
      return
    }
    store.setSettling(true)
    store.setAutoPlaying(false)
    store.setStageError(null)
    try {
      const payload = await api.settle(sceneId, {
        trigger_evolution_ids: triggerEvolutionIds,
      })
      store.updateScene(payload.scene)
      store.mergeCharacters(payload.updated_characters)
      store.openSettle(payload)
      toast.success('已喊卡，软着陆结算完成')
    } catch (error) {
      const stageError = toStageError(error, 'settle')
      store.setStageError(stageError)
      toast.error(stageError.message)
    } finally {
      store.setSettling(false)
    }
  }, [])

  const runTimeskip = useCallback(async (days: number) => {
    const store = getSandboxState()
    if (
      store.isTimeskipping ||
      store.isGenerating ||
      store.isInjecting ||
      store.isSettling
    ) {
      return
    }
    store.setTimeskipping(true)
    store.setStageError(null)
    const previousCharacters = new Map(
      store.characters.map((character) => [character.id, character]),
    )
    try {
      const payload = await api.timeskip(days)
      store.setWorld(payload.world)
      store.mergeCharacters(payload.characters)
      for (const scene of payload.scenes) store.updateScene(scene)
      store.appendTimeline(payload.timeline_entry)
      store.setTimeskipUsage(payload.usage ?? null)
      // 只提示本轮“新进入”瓶颈的角色，避免每次快进重复报警。
      const bottleneck = payload.timeline_entry.briefs.filter((brief) => {
        if (!brief.bottleneck_locked) return false
        const before = previousCharacters.get(brief.character_id)
        if (!before) return true
        return (
          before.progression.exp_progress < 100 ||
          !before.progression.bottleneck.locked
        )
      })
      if (bottleneck.length > 0) {
        toast.warning(
          `${bottleneck.map((item) => item.name).join('、')} 已达瓶颈（100%），急需机缘突破`,
        )
      } else {
        toast.success(`光阴流转 ${days} 日`)
      }
    } catch (error) {
      const stageError = toStageError(error, 'timeskip')
      store.setStageError(stageError)
      toast.error(stageError.message)
    } finally {
      getSandboxState().setTimeskipping(false)
    }
  }, [])

  return {
    runTurn,
    toggleAutoPlay,
    submitInject,
    settleScene,
    runTimeskip,
  }
}
