import { useCallback, useEffect, useRef } from 'react'
import { toast } from 'sonner'
import { api, ApiError } from '@/lib/api'
import { streamNextTurn, streamRegenerateTurn } from '@/lib/sse'
import {
  getSandboxState,
  isRuntimeBusy,
  selectAnySceneBusy,
  selectSceneRuntime,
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
  const scenes = useSandboxStore((state) => state.scenes)
  const sceneStates = useSandboxStore((state) => state.sceneStates)
  const isTimeskipping = useSandboxStore((state) => state.isTimeskipping)
  const runTurnRef = useRef<(sceneId?: string) => Promise<void>>(async () => {})
  const timersRef = useRef<Map<string, number>>(new Map())

  const executeInject = useCallback(
    async (sceneId: string, payload: InjectRequest): Promise<boolean> => {
      const state = getSandboxState()
      const target = state.scenes.find((item) => item.scene_id === sceneId)
      if (!target || target.status !== 'ACTIVE') {
        state.setScenePendingInject(sceneId, null)
        return false
      }

      state.setSceneInjecting(sceneId, true)
      state.setSceneError(sceneId, null)
      try {
        const event = await api.inject(sceneId, payload)
        const latest = getSandboxState()
        const curScene = latest.scenes.find((item) => item.scene_id === sceneId)
        if (curScene) {
          latest.updateScene({
            ...curScene,
            events: [...curScene.events, event],
          })
        }
        if (selectSceneRuntime(latest, sceneId).pendingInject?.sceneId === sceneId) {
          latest.setScenePendingInject(sceneId, null)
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
        getSandboxState().setSceneError(sceneId, stageError)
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
        getSandboxState().setSceneInjecting(sceneId, false)
      }
    },
    [],
  )

  const submitInject = useCallback(
    async (
      payload: InjectRequest,
      targetSceneId?: string,
    ): Promise<boolean> => {
      const state = getSandboxState()
      const sceneId = targetSceneId ?? state.currentSceneId
      if (!sceneId) return false
      const target = state.scenes.find((item) => item.scene_id === sceneId)
      if (!target || target.status !== 'ACTIVE') return false
      const rt = selectSceneRuntime(state, sceneId)
      if (
        rt.isSettling ||
        rt.isUndoing ||
        rt.isTogglingStatus ||
        state.isTimeskipping
      ) {
        toast.info('当前场景有操作在进行，暂不能降下天道事件')
        return false
      }
      if (rt.isInjecting) return false
      // 天道事件仅作用于当前场景：先停该场景自动播放，再等待本场 turn_done 后发送。
      state.setSceneAutoPlaying(sceneId, false)
      if (rt.isGenerating) {
        state.setScenePendingInject(sceneId, { sceneId, payload })
        toast.info('本轮推演进行中，结束后自动降下天道')
        return true
      }
      if (rt.pendingInject) {
        state.setScenePendingInject(sceneId, null)
      }
      return executeInject(sceneId, payload)
    },
    [executeInject],
  )

  const runTurn = useCallback(
    async (targetSceneId?: string) => {
      const state = getSandboxState()
      const sceneId = targetSceneId ?? state.currentSceneId
      if (!sceneId || state.isTimeskipping) return
      const rt = selectSceneRuntime(state, sceneId)
      if (isRuntimeBusy(rt)) return

      const current = state.scenes.find((item) => item.scene_id === sceneId)
      if (!current || current.status !== 'ACTIVE') return

      const forcedForTurn = rt.forcedNextActorId
      const diceForTurn = rt.useFateDice

      state.setSceneGenerating(sceneId, true)
      state.setSceneError(sceneId, null)
      state.clearSceneLiveDrafts(sceneId)

      let finished: NextTurnPayload | null = null
      let streamError: StageFailure | null = null

      const discardQueuedInject = (reason: string) => {
        const latest = getSandboxState()
        const queued = selectSceneRuntime(latest, sceneId).pendingInject
        if (!queued || queued.sceneId !== sceneId) return
        latest.setScenePendingInject(sceneId, null)
        toast.info(`排队的天道事件已取消：${reason}`)
      }

      try {
        await streamNextTurn(sceneId, {
          forcedActorId: forcedForTurn,
          useFateDice: diceForTurn,
          onEvent: (event) => {
            const store = getSandboxState()
            switch (event.name) {
              case 'actor_picked':
                store.setScenePendingActor(sceneId, event.data)
                break
              case 'char_delta':
                store.appendSceneCharDelta(sceneId, event.data)
                break
              case 'char_acted':
                store.setSceneLiveEvent(sceneId, event.data)
                break
              case 'referee_delta':
                store.appendSceneRefereeDelta(sceneId, event.data)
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
                store.clearSceneLiveDrafts(sceneId)
                store.setSceneError(sceneId, streamError)
                break
            }
          },
        })
      } catch (error) {
        streamError = toStageError(error, 'turn')
        const store = getSandboxState()
        store.setSceneError(sceneId, streamError)
        store.setSceneGenerating(sceneId, false)
        store.setSceneAutoPlaying(sceneId, false)
        store.clearSceneLiveDrafts(sceneId)
        discardQueuedInject('本轮推演失败')
        if (store.currentSceneId === sceneId) toast.error(streamError.message)
        return
      }

      if (streamError) {
        const store = getSandboxState()
        store.setSceneGenerating(sceneId, false)
        store.setSceneAutoPlaying(sceneId, false)
        store.clearSceneLiveDrafts(sceneId)
        discardQueuedInject('本轮推演失败')
        if (store.currentSceneId === sceneId) {
          toast.error(
            selectSceneRuntime(store, sceneId).stageError?.message ??
              '本轮推演失败，请重试',
          )
        }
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
        store.setSceneError(sceneId, error)
        store.setSceneGenerating(sceneId, false)
        store.setSceneAutoPlaying(sceneId, false)
        store.clearSceneLiveDrafts(sceneId)
        discardQueuedInject('本轮推演未确认落盘')
        if (store.currentSceneId === sceneId) toast.error(error.message)
        return
      }

      const store = getSandboxState()
      store.setSceneGenerating(sceneId, false)
      const latestRt = selectSceneRuntime(store, sceneId)
      if (latestRt.forcedNextActorId === forcedForTurn) {
        store.setSceneForcedNextActorId(sceneId, null)
      }

      const queuedInject = selectSceneRuntime(store, sceneId).pendingInject
      if (queuedInject && queuedInject.sceneId === sceneId) {
        store.setScenePendingInject(sceneId, null)
        await executeInject(queuedInject.sceneId, queuedInject.payload)
      }
    },
    [executeInject],
  )

  const undoLastTurn = useCallback(async (targetSceneId?: string) => {
    const state = getSandboxState()
    const sceneId = targetSceneId ?? state.currentSceneId
    if (!sceneId || state.isTimeskipping) return
    const rt = selectSceneRuntime(state, sceneId)
    if (isRuntimeBusy(rt)) return
    const current = state.scenes.find((item) => item.scene_id === sceneId)
    if (!current || current.status !== 'ACTIVE') return

    state.setSceneAutoPlaying(sceneId, false)
    state.setSceneUndoing(sceneId, true)
    state.setSceneError(sceneId, null)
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
      getSandboxState().setSceneError(sceneId, stageError)
      toast.error(stageError.message)
    } finally {
      getSandboxState().setSceneUndoing(sceneId, false)
    }
  }, [])

  const regenerateLastTurn = useCallback(
    async (
      options?: {
        forcedActorId?: string | null
        directorNote?: string | null
      },
      targetSceneId?: string,
    ) => {
      const state = getSandboxState()
      const sceneId = targetSceneId ?? state.currentSceneId
      if (!sceneId || state.isTimeskipping) return
      const rt = selectSceneRuntime(state, sceneId)
      if (isRuntimeBusy(rt)) return
      const current = state.scenes.find((item) => item.scene_id === sceneId)
      if (!current || current.status !== 'ACTIVE') return

      state.setSceneAutoPlaying(sceneId, false)
      state.setSceneGenerating(sceneId, true)
      state.setSceneError(sceneId, null)
      state.clearSceneLiveDrafts(sceneId)

      let finished: NextTurnPayload | null = null
      let streamError: StageFailure | null = null

      try {
        await streamRegenerateTurn(sceneId, {
          forcedActorId: options?.forcedActorId ?? null,
          directorNote: options?.directorNote ?? null,
          onEvent: (event) => {
            const store = getSandboxState()
            switch (event.name) {
              case 'actor_picked':
                store.setScenePendingActor(sceneId, event.data)
                break
              case 'char_delta':
                store.appendSceneCharDelta(sceneId, event.data)
                break
              case 'char_acted':
                store.setSceneLiveEvent(sceneId, event.data)
                break
              case 'referee_delta':
                store.appendSceneRefereeDelta(sceneId, event.data)
                break
              case 'turn_done':
                finished = event.data
                store.applyTurn(event.data)
                notifyExpiredClocks(event.data.triggered_clocks)
                break
              case 'error':
                streamError = { ...event.data, source: 'turn' }
                store.clearSceneLiveDrafts(sceneId)
                store.setSceneError(sceneId, streamError)
                break
            }
          },
        })
      } catch (error) {
        streamError = toStageError(error, 'turn')
        const store = getSandboxState()
        store.setSceneError(sceneId, streamError)
        store.setSceneGenerating(sceneId, false)
        store.clearSceneLiveDrafts(sceneId)
        toast.error(streamError.message)
        return
      }

      if (streamError) {
        const store = getSandboxState()
        store.setSceneGenerating(sceneId, false)
        store.clearSceneLiveDrafts(sceneId)
        toast.error(
          selectSceneRuntime(store, sceneId).stageError?.message ??
            '重骰本轮失败，原轮未受影响',
        )
        return
      }

      if (!finished) {
        const store = getSandboxState()
        store.setSceneGenerating(sceneId, false)
        store.clearSceneLiveDrafts(sceneId)
        toast.error('重骰流意外中断，原轮未确认覆盖')
        return
      }

      getSandboxState().setSceneGenerating(sceneId, false)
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

  // M22：每个处于 ACTIVE && isAutoPlaying 的舞台 Tab 拥有独立 1.5s 调度定时器，互不干扰。
  useEffect(() => {
    const timers = timersRef.current
    const activeIds = new Set<string>()
    for (const sc of scenes) {
      const rt = sceneStates[sc.scene_id]
      const shouldSchedule =
        sc.status === 'ACTIVE' &&
        Boolean(rt?.isAutoPlaying) &&
        !isTimeskipping &&
        !(rt && isRuntimeBusy(rt))
      if (!shouldSchedule) continue
      activeIds.add(sc.scene_id)
      if (!timers.has(sc.scene_id)) {
        const sid = sc.scene_id
        const handle = window.setTimeout(() => {
          timers.delete(sid)
          void runTurnRef.current(sid)
        }, 1500)
        timers.set(sid, handle)
      }
    }
    for (const [sid, handle] of Array.from(timers.entries())) {
      if (!activeIds.has(sid)) {
        window.clearTimeout(handle)
        timers.delete(sid)
      }
    }
  }, [scenes, sceneStates, isTimeskipping])

  useEffect(() => {
    const timers = timersRef.current
    return () => {
      for (const handle of timers.values()) {
        window.clearTimeout(handle)
      }
      timers.clear()
    }
  }, [])

  const toggleAutoPlay = useCallback((targetSceneId?: string) => {
    const store = getSandboxState()
    const sceneId = targetSceneId ?? store.currentSceneId
    if (!sceneId) return
    const rt = selectSceneRuntime(store, sceneId)
    if (rt.isAutoPlaying) {
      store.setSceneAutoPlaying(sceneId, false)
      return
    }
    if (isRuntimeBusy(rt) || store.isTimeskipping) {
      toast.info('当前场景有操作在进行，请稍后再开始自动播放')
      return
    }
    const current = store.scenes.find((item) => item.scene_id === sceneId)
    if (!current || current.status !== 'ACTIVE') {
      toast.error('只有进行中的场景可以开启自动播放')
      return
    }
    store.setSceneAutoPlaying(sceneId, true)
  }, [])

  const suspendScene = useCallback(async (targetSceneId?: string) => {
    const store = getSandboxState()
    const sceneId = targetSceneId ?? store.currentSceneId
    if (!sceneId) return
    const rt = selectSceneRuntime(store, sceneId)
    if (isRuntimeBusy(rt) || store.isTimeskipping) {
      toast.info('当前场景有操作在进行，请等待落盘后再挂起')
      return
    }
    store.setSceneAutoPlaying(sceneId, false)
    store.setSceneTogglingStatus(sceneId, true)
    try {
      const updated = await api.suspendScene(sceneId)
      getSandboxState().updateScene(updated)
      toast.success(`已挂起舞台「${updated.location}」，参与者与倒计时已冻结`)
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '挂起场景失败')
    } finally {
      getSandboxState().setSceneTogglingStatus(sceneId, false)
    }
  }, [])

  const resumeScene = useCallback(async (targetSceneId?: string) => {
    const store = getSandboxState()
    const sceneId = targetSceneId ?? store.currentSceneId
    if (!sceneId) return
    const rt = selectSceneRuntime(store, sceneId)
    if (isRuntimeBusy(rt) || store.isTimeskipping) {
      toast.info('当前有操作在进行，请稍后再恢复演戏')
      return
    }
    store.setSceneTogglingStatus(sceneId, true)
    try {
      const updated = await api.resumeScene(sceneId)
      getSandboxState().updateScene(updated)
      toast.success(`已恢复舞台「${updated.location}」`)
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '恢复场景失败')
    } finally {
      getSandboxState().setSceneTogglingStatus(sceneId, false)
    }
  }, [])

  const settleScene = useCallback(
    async (triggerEvolutionIds: string[], targetSceneId?: string) => {
      const store = getSandboxState()
      const sceneId = targetSceneId ?? store.currentSceneId
      if (!sceneId || store.isTimeskipping) return
      const rt = selectSceneRuntime(store, sceneId)
      if (isRuntimeBusy(rt)) return
      store.setSceneSettling(sceneId, true)
      store.setSceneAutoPlaying(sceneId, false)
      store.setSceneError(sceneId, null)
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
        store.setSceneError(sceneId, stageError)
        toast.error(stageError.message)
      } finally {
        store.setSceneSettling(sceneId, false)
      }
    },
    [],
  )

  const runTimeskip = useCallback(async (days: number) => {
    const store = getSandboxState()
    if (store.isTimeskipping || selectAnySceneBusy(store)) return
    store.setTimeskipping(true)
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
      toast.error(stageError.message)
    } finally {
      getSandboxState().setTimeskipping(false)
    }
  }, [])

  const runSimTimeskip = useCallback(
    async (request: WorldSimTimeskipRequest): Promise<boolean> => {
      const store = getSandboxState()
      if (store.isTimeskipping || selectAnySceneBusy(store)) return false
      store.setTimeskipping(true)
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
    suspendScene,
    resumeScene,
    submitInject,
    settleScene,
    runTimeskip,
    runSimTimeskip,
  }
}
