import { useCallback, useEffect, useRef } from 'react'
import { toast } from 'sonner'
import { api, ApiError } from '@/lib/api'
import { streamNextTurn, streamRegenerateTurn } from '@/lib/sse'
import {
  getSandboxState,
  selectCurrentScene,
  useSandboxStore,
  type StageFailure,
} from '@/store/sandbox-store'
import type {
  ExpiredClockNotice,
  InjectRequest,
  NextTurnPayload,
  WorldSimTimeskipRequest,
} from '@/types/api'

function toStageError(
  error: unknown,
  source: StageFailure['source'],
  failedInject?: InjectRequest,
): StageFailure {
  if (error instanceof ApiError) {
    return {
      message: error.message,
      error_type: error.name,
      status_code: error.status,
      source,
      code: error.code,
      candidates: error.candidates,
      failedInject:
        error.code === 'SECRET_REVEAL_REQUIRED' ? failedInject : undefined,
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

function notifyExpiredClocks(notices: ExpiredClockNotice[] | undefined): void {
  if (!notices || notices.length === 0) return
  for (const notice of notices) {
    toast.error(
      notice.expiry_hook
        ? `倒计时归零「${notice.name}」：${notice.expiry_hook}`
        : `倒计时「${notice.name}」已归零！`,
    )
  }
}

export function useStageRunner() {
  const scene = useSandboxStore(selectCurrentScene)
  const isAutoPlaying = useSandboxStore((state) => state.isAutoPlaying)
  const isGenerating = useSandboxStore((state) => state.isGenerating)
  const isSettling = useSandboxStore((state) => state.isSettling)
  const isInjecting = useSandboxStore((state) => state.isInjecting)
  const isUndoing = useSandboxStore((state) => state.isUndoing)
  const isTimeskipping = useSandboxStore((state) => state.isTimeskipping)
  const isBusy =
    isGenerating || isSettling || isInjecting || isUndoing || isTimeskipping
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
        // 同步角色（revealed_phrases）与场景（turn_snapshots），保证立刻可撤回。
        const overview = await api.getWorld()
        const synced = getSandboxState()
        synced.mergeCharacters(overview.characters)
        synced.setWorld(overview.world)
        const refreshedScene = overview.scenes.find(
          (item) => item.scene_id === sceneId,
        )
        if (refreshedScene) synced.updateScene(refreshedScene)
        toast.success('天道已降临')
        return true
      } catch (error) {
        const stageError = toStageError(error, 'inject', payload)
        getSandboxState().setStageError(stageError)
        if (
          stageError.status_code === 422 &&
          stageError.code === 'SECRET_REVEAL_REQUIRED' &&
          stageError.candidates &&
          stageError.candidates.length > 0
        ) {
          toast.warning('命中未声明的秘密短语，请在输入框上方一键确认揭示')
        } else if (stageError.status_code === 422) {
          toast.error(
            stageError.message ||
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
      if (state.isSettling || state.isTimeskipping || state.isUndoing) {
        toast.info('当前有操作在进行，暂不能降下天道事件')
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
      state.isUndoing ||
      state.isTimeskipping
    ) {
      return
    }
    const current = state.scenes.find((item) => item.scene_id === sceneId)
    if (!current || current.status !== 'ACTIVE') return

    const forcedForTurn = state.forcedNextActorId
    const diceForTurn = state.useFateDice

    state.setGenerating(true)
    state.setStageError(null)
    state.clearLiveDrafts()

    let finished: NextTurnPayload | null = null
    let streamError: StageFailure | null = null

    const discardQueuedInject = (reason: string) => {
      const queued = getSandboxState().pendingInject
      if (!queued || queued.sceneId !== sceneId) return
      getSandboxState().setPendingInject(null)
      toast.info(`排队的天道事件已取消：${reason}`)
    }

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
        useFateDice: diceForTurn,
        onEvent: (event) => {
          const store = getSandboxState()
          const stillCurrent = store.currentSceneId === sceneId
          switch (event.name) {
            case 'actor_picked':
              if (stillCurrent) store.setPendingActor(event.data)
              break
            case 'char_delta':
              if (stillCurrent) store.appendCharDelta(event.data)
              break
            case 'char_acted':
              if (stillCurrent) store.setLiveEvent(event.data)
              break
            case 'referee_delta':
              if (stillCurrent) store.appendRefereeDelta(event.data)
              break
            case 'turn_done':
              finished = event.data
              store.applyTurn(event.data)
              notifyExpiredClocks(event.data.triggered_clocks)
              if (
                event.data.rule_warnings &&
                event.data.rule_warnings.length > 0
              ) {
                toast.warning(event.data.rule_warnings[0])
              }
              break
            case 'error':
              streamError = { ...event.data, source: 'turn' }
              if (stillCurrent) {
                store.clearLiveDrafts()
                store.setStageError(streamError)
              }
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
      store.clearLiveDrafts()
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
      store.clearLiveDrafts()
      discardQueuedInject('本轮推演失败')
      if (stillCurrent) {
        toast.error(store.stageError?.message ?? '本轮推演失败，请重试')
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
      store.clearLiveDrafts()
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

  const undoLastTurn = useCallback(async () => {
    const state = getSandboxState()
    const sceneId = state.currentSceneId
    if (
      !sceneId ||
      state.isGenerating ||
      state.isSettling ||
      state.isInjecting ||
      state.isUndoing ||
      state.isTimeskipping
    ) {
      return
    }
    const current = state.scenes.find((item) => item.scene_id === sceneId)
    if (!current || current.status !== 'ACTIVE') return

    state.setAutoPlaying(false)
    state.setUndoing(true)
    state.setStageError(null)
    try {
      const payload = await api.undoTurn(sceneId)
      getSandboxState().applyUndo(payload)
      const extraCount = payload.undone_extra_events?.length ?? 0
      toast.success(
        extraCount > 0
          ? `已撤回第 ${payload.undone_event.turn} 轮及同轮 ${extraCount} 条危机事件`
          : `已撤回第 ${payload.undone_event.turn} 轮`,
      )
    } catch (error) {
      const stageError = toStageError(error, 'undo')
      getSandboxState().setStageError(stageError)
      toast.error(stageError.message)
    } finally {
      getSandboxState().setUndoing(false)
    }
  }, [])

  const regenerateLastTurn = useCallback(
    async (options?: {
      forcedActorId?: string | null
      directorNote?: string | null
    }) => {
      const state = getSandboxState()
      const sceneId = state.currentSceneId
      if (
        !sceneId ||
        state.isGenerating ||
        state.isSettling ||
        state.isInjecting ||
        state.isUndoing ||
        state.isTimeskipping
      ) {
        return
      }
      const current = state.scenes.find((item) => item.scene_id === sceneId)
      if (!current || current.status !== 'ACTIVE') return

      state.setAutoPlaying(false)
      state.setGenerating(true)
      state.setStageError(null)
      state.clearLiveDrafts()

      let finished: NextTurnPayload | null = null
      let streamError: StageFailure | null = null

      try {
        await streamRegenerateTurn(sceneId, {
          forcedActorId: options?.forcedActorId ?? null,
          directorNote: options?.directorNote ?? null,
          onEvent: (event) => {
            const store = getSandboxState()
            const stillCurrent = store.currentSceneId === sceneId
            switch (event.name) {
              case 'actor_picked':
                if (stillCurrent) store.setPendingActor(event.data)
                break
              case 'char_delta':
                if (stillCurrent) store.appendCharDelta(event.data)
                break
              case 'char_acted':
                if (stillCurrent) store.setLiveEvent(event.data)
                break
              case 'referee_delta':
                if (stillCurrent) store.appendRefereeDelta(event.data)
                break
              case 'turn_done':
                finished = event.data
                store.applyTurn(event.data)
                notifyExpiredClocks(event.data.triggered_clocks)
                break
              case 'error':
                streamError = { ...event.data, source: 'turn' }
                if (stillCurrent) {
                  store.clearLiveDrafts()
                  store.setStageError(streamError)
                }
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
        store.clearLiveDrafts()
        if (stillCurrent) toast.error(streamError.message)
        return
      }

      if (streamError) {
        const store = getSandboxState()
        const stillCurrent = store.currentSceneId === sceneId
        store.setGenerating(false)
        store.clearLiveDrafts()
        if (stillCurrent) {
          toast.error(store.stageError?.message ?? '重骰本轮失败，原轮未受影响')
        }
        return
      }

      if (!finished) {
        const store = getSandboxState()
        store.setGenerating(false)
        store.clearLiveDrafts()
        toast.error('重骰流意外中断，原轮未确认覆盖')
        return
      }

      getSandboxState().setGenerating(false)
      // 重骰可能移除了旧轮写入的传闻，顺带同步一次世界公告板。
      try {
        const overview = await api.getWorld()
        getSandboxState().setWorld(overview.world)
      } catch {
        // 忽略后台同步失败
      }
      toast.success('已完成重骰')
    },
    [],
  )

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
      store.setAutoPlaying(false)
      return
    }
    if (
      store.isGenerating ||
      store.isSettling ||
      store.isInjecting ||
      store.isUndoing ||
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
      store.isUndoing ||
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
      store.isUndoing ||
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
      for (const updatedScene of payload.scenes) store.updateScene(updatedScene)
      store.appendTimeline(payload.timeline_entry)
      store.setTimeskipUsage(payload.usage ?? null)
      notifyExpiredClocks(payload.triggered_clocks)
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

  const runSimTimeskip = useCallback(
    async (request: WorldSimTimeskipRequest): Promise<boolean> => {
      const store = getSandboxState()
      if (
        store.isTimeskipping ||
        store.isGenerating ||
        store.isInjecting ||
        store.isUndoing ||
        store.isSettling
      ) {
        return false
      }
      store.setTimeskipping(true)
      store.setStageError(null)
      try {
        const payload = await api.simTimeskip(request)
        store.setWorld(payload.world)
        store.mergeCharacters(payload.characters)
        store.setFactions(payload.factions)
        for (const updatedScene of payload.scenes) {
          store.updateScene(updatedScene)
        }
        store.appendTimeline(payload.timeline_entry)
        store.setProposals(payload.proposals)
        store.setTimeskipUsage(payload.usage ?? null)
        notifyExpiredClocks(payload.triggered_clocks)
        if (payload.filtered_warnings.length > 0) {
          toast.warning(
            `观察者二次安检拦截了 ${payload.filtered_warnings.length} 条潜在泄密写回`,
          )
        }
        const hookCount = payload.conflict_hooks.length
        const propCount = payload.sim_stats.proposals_created
        if (hookCount > 0 || propCount > 0) {
          toast.success(
            `光阴流转 ${request.days} 日 · 触发 ${hookCount} 个冲突钩子、${propCount} 条新提案`,
          )
        } else {
          toast.success(`光阴流转 ${request.days} 日`)
        }
        return true
      } catch (error) {
        const stageError = toStageError(error, 'timeskip')
        store.setStageError(stageError)
        toast.error(stageError.message)
        return false
      } finally {
        getSandboxState().setTimeskipping(false)
      }
    },
    [],
  )

  return {
    runTurn,
    undoLastTurn,
    regenerateLastTurn,
    toggleAutoPlay,
    submitInject,
    settleScene,
    runTimeskip,
    runSimTimeskip,
  }
}
