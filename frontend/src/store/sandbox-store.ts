import { create } from 'zustand'
import type {
  ActiveView,
  ActorPickedData,
  CharActedData,
  CharDeltaData,
  Character,
  Commitment,
  Fact,
  Faction,
  InjectRequest,
  Item,
  Location,
  Lorebook,
  NextTurnPayload,
  PowerSystem,
  Proposal,
  RefereeDeltaData,
  RumorItem,
  Scene,
  SceneMode,
  ScenePreset,
  SceneStatus,
  SettlePayload,
  StageErrorData,
  Thread,
  TimelineEntry,
  UndoTurnPayload,
  UsageSummary,
  Volume,
  World,
  WorldOverview,
} from '@/types/api'

export interface CreateScenePrefill {
  arc_id?: string | null
  participants?: string[]
  location?: string
  location_id?: string | null
  initial_conflict?: string
  override_rules?: string
  hidden_truth?: string
  mode?: SceneMode
  reason?: string
  /** 预填场景的参与人数区间；余韵小剧场按 PRD 4.4 为 1~2 人。 */
  minParticipants?: number
  maxParticipants?: number
}

const STATUS_RANK: Record<SceneStatus, number> = {
  ACTIVE: 0,
  SUSPENDED: 1,
  SETTLED: 2,
}

/** 后端按随机 scene_id 文件名排序；前端统一成“进行中 > 挂起 > 已结算、日志多者优先、ID 兜底”的稳定顺序。 */
function sortScenes(scenes: Scene[]): Scene[] {
  return [...scenes].sort((a, b) => {
    const rankDiff = STATUS_RANK[a.status] - STATUS_RANK[b.status]
    if (rankDiff !== 0) return rankDiff
    return (
      b.events.length - a.events.length ||
      a.scene_id.localeCompare(b.scene_id)
    )
  })
}

export interface StageFailure extends StageErrorData {
  /** 区分失败来源：只有推演失败才应提供“重试本轮”。 */
  source: 'turn' | 'inject' | 'settle' | 'timeskip' | 'undo'
  /** M13：天道 422 命中秘密短语时的错误码与候选列表（不含他人内心）。 */
  code?: string
  candidates?: string[]
  /** 触发 422 的原始天道提交载荷，供一键勾选揭示并重发。 */
  failedInject?: InjectRequest
}

export interface LiveCharDraft {
  scene_id: string
  turn: number
  actor_id: string
  actor_name: string
  thought: string
  action_intent: string
  speech: string
}

export interface LiveRefereeDraft {
  scene_id: string
  turn: number
  text: string
}

/** 排队中的天道事件必须绑定提交时的场景，避免切换场景后误注入。 */
export interface QueuedInject {
  sceneId: string
  payload: InjectRequest
}

/** V2.0 M22：每个舞台 Tab 独立的运行时状态，互不干扰。 */
export interface SceneRuntimeState {
  isGenerating: boolean
  isAutoPlaying: boolean
  forcedNextActorId: string | null
  pendingActor: ActorPickedData | null
  liveDraft: LiveCharDraft | null
  liveEvent: CharActedData | null
  liveRefereeDraft: LiveRefereeDraft | null
  stageError: StageFailure | null
  pendingInject: QueuedInject | null
  isInjecting: boolean
  isUndoing: boolean
  isSettling: boolean
  isTogglingStatus: boolean
  useFateDice: boolean
  turnUsage: UsageSummary | null
}

export const DEFAULT_SCENE_RUNTIME: SceneRuntimeState = Object.freeze({
  isGenerating: false,
  isAutoPlaying: false,
  forcedNextActorId: null,
  pendingActor: null,
  liveDraft: null,
  liveEvent: null,
  liveRefereeDraft: null,
  stageError: null,
  pendingInject: null,
  isInjecting: false,
  isUndoing: false,
  isSettling: false,
  isTogglingStatus: false,
  useFateDice: false,
  turnUsage: null,
})

function updateRuntime(
  sceneStates: Record<string, SceneRuntimeState>,
  sceneId: string,
  updater: (prev: SceneRuntimeState) => Partial<SceneRuntimeState>,
): Record<string, SceneRuntimeState> {
  const prev = sceneStates[sceneId] ?? DEFAULT_SCENE_RUNTIME
  return {
    ...sceneStates,
    [sceneId]: { ...prev, ...updater(prev) },
  }
}

export function isRuntimeBusy(rt: SceneRuntimeState): boolean {
  return (
    rt.isGenerating ||
    rt.isInjecting ||
    rt.isUndoing ||
    rt.isSettling ||
    rt.isTogglingStatus
  )
}

interface SandboxState {
  /* worldSlice */
  world: World | null
  characters: Character[]
  scenes: Scene[]
  timeline: TimelineEntry[]
  activeView: ActiveView
  loading: boolean
  loadError: string | null

  /* stageSlice (M22：按场景 ID 隔离运行态) */
  currentSceneId: string | null
  sceneStates: Record<string, SceneRuntimeState>
  isTimeskipping: boolean
  showThoughts: boolean

  /* inspectorSlice */
  selectedCharId: string | null

  /* modalSlice */
  createSceneOpen: boolean
  createScenePrefill: CreateScenePrefill | null
  editSceneOpen: boolean
  createCharOpen: boolean
  settleData: SettlePayload | null
  writerOpen: boolean
  worldConfigOpen: boolean

  /* systemSlice (V1.5 / V1.6 / V1.7 / V2.0) */
  systemMenuOpen: boolean
  historyOpen: boolean
  usageOpen: boolean
  lorebookOpen: boolean
  templateOpen: boolean
  promptEditorOpen: boolean
  hotkeysOpen: boolean
  tutorialOpen: boolean
  tutorialDocId: string | null
  leftDrawerOpen: boolean
  onboardingDismissed: boolean
  avatarVersions: Record<string, number>
  lorebook: Lorebook
  scenePresets: ScenePreset[]
  powerSystem: PowerSystem | null
  locations: Location[]
  factions: Faction[]
  items: Item[]
  facts: Fact[]
  proposals: Proposal[]
  volumes: Volume[]
  commitments: Commitment[]
  threads: Thread[]
  narrativeOpen: boolean
  workbenchOpen: boolean
  proposalsOpen: boolean
  timeskipDialogOpen: boolean
  timeskipDialogDays: number
  migrationNotes: string[]
  timeskipUsage: UsageSummary | null

  hydrate: (overview: WorldOverview) => void
  setLoadError: (message: string | null) => void
  setLoading: (loading: boolean) => void
  setWorld: (world: World) => void
  setCharacters: (characters: Character[]) => void
  addCharacter: (character: Character) => void
  mergeCharacters: (characters: Character[]) => void
  setCharacter: (character: Character) => void
  updateScene: (scene: Scene) => void
  addScene: (scene: Scene) => void
  appendTimeline: (entry: TimelineEntry) => void
  setActiveView: (view: ActiveView) => void
  selectScene: (sceneId: string) => void

  setSceneGenerating: (sceneId: string, value: boolean) => void
  setSceneAutoPlaying: (sceneId: string, value: boolean) => void
  pauseAllAutoPlay: () => void
  setSceneForcedNextActorId: (sceneId: string, characterId: string | null) => void
  setScenePendingActor: (sceneId: string, actor: ActorPickedData | null) => void
  appendSceneCharDelta: (sceneId: string, delta: CharDeltaData) => void
  setSceneLiveEvent: (sceneId: string, event: CharActedData | null) => void
  appendSceneRefereeDelta: (sceneId: string, delta: RefereeDeltaData) => void
  clearSceneLiveDrafts: (sceneId: string) => void
  setSceneError: (sceneId: string, error: StageFailure | null) => void
  setScenePendingInject: (sceneId: string, payload: QueuedInject | null) => void
  setSceneInjecting: (sceneId: string, value: boolean) => void
  setSceneUndoing: (sceneId: string, value: boolean) => void
  setSceneSettling: (sceneId: string, value: boolean) => void
  setSceneTogglingStatus: (sceneId: string, value: boolean) => void
  setSceneUseFateDice: (sceneId: string, value: boolean) => void

  setTimeskipping: (value: boolean) => void
  toggleThoughts: () => void
  applyTurn: (payload: NextTurnPayload) => void
  applyUndo: (payload: UndoTurnPayload) => void
  selectCharacter: (characterId: string | null) => void
  openCreateScene: (prefill?: CreateScenePrefill) => void
  closeCreateScene: () => void
  setEditSceneOpen: (value: boolean) => void
  setCreateCharOpen: (value: boolean) => void
  openSettle: (payload: SettlePayload) => void
  closeSettle: () => void
  setWriterOpen: (value: boolean) => void
  setWorldConfigOpen: (value: boolean) => void
  setSystemMenuOpen: (value: boolean) => void
  setHistoryOpen: (value: boolean) => void
  setUsageOpen: (value: boolean) => void
  setLorebookOpen: (value: boolean) => void
  setTemplateOpen: (value: boolean) => void
  setPromptEditorOpen: (value: boolean) => void
  setHotkeysOpen: (value: boolean) => void
  openTutorial: (docId?: string) => void
  setTutorialOpen: (value: boolean) => void
  setTutorialDocId: (docId: string | null) => void
  setLeftDrawerOpen: (value: boolean) => void
  dismissOnboarding: () => void
  bumpAvatarVersion: (characterId: string) => void
  setLorebook: (lorebook: Lorebook) => void
  setScenePresets: (presets: ScenePreset[]) => void
  setPowerSystem: (powerSystem: PowerSystem | null) => void
  setLocations: (locations: Location[]) => void
  setFactions: (factions: Faction[]) => void
  setItems: (items: Item[]) => void
  setFacts: (facts: Fact[]) => void
  setProposals: (proposals: Proposal[]) => void
  upsertProposal: (proposal: Proposal) => void
  setVolumes: (volumes: Volume[]) => void
  setCommitments: (commitments: Commitment[]) => void
  setThreads: (threads: Thread[]) => void
  setNarrativeOpen: (value: boolean) => void
  setWorkbenchOpen: (value: boolean) => void
  setProposalsOpen: (value: boolean) => void
  openTimeskipDialog: (days?: number) => void
  closeTimeskipDialog: () => void
  dismissMigrationNotes: () => void
  setTimeskipUsage: (usage: UsageSummary | null) => void
}

function pauseStates(
  sceneStates: Record<string, SceneRuntimeState>,
): Record<string, SceneRuntimeState> {
  const next: Record<string, SceneRuntimeState> = {}
  let changed = false
  for (const [sid, rt] of Object.entries(sceneStates)) {
    if (rt.isAutoPlaying) {
      next[sid] = { ...rt, isAutoPlaying: false }
      changed = true
    } else {
      next[sid] = rt
    }
  }
  return changed ? next : sceneStates
}

export const useSandboxStore = create<SandboxState>()((set) => ({
  world: null,
  characters: [],
  scenes: [],
  timeline: [],
  activeView: 'MACRO',
  loading: true,
  loadError: null,

  currentSceneId: null,
  sceneStates: {},
  isTimeskipping: false,
  showThoughts: true,

  selectedCharId: null,

  createSceneOpen: false,
  createScenePrefill: null,
  editSceneOpen: false,
  createCharOpen: false,
  settleData: null,
  writerOpen: false,
  worldConfigOpen: false,

  systemMenuOpen: false,
  historyOpen: false,
  usageOpen: false,
  lorebookOpen: false,
  templateOpen: false,
  promptEditorOpen: false,
  hotkeysOpen: false,
  tutorialOpen: false,
  tutorialDocId: null,
  leftDrawerOpen: false,
  onboardingDismissed: false,
  avatarVersions: {},
  lorebook: { entries: [] },
  scenePresets: [],
  powerSystem: null,
  locations: [],
  factions: [],
  items: [],
  facts: [],
  proposals: [],
  volumes: [],
  commitments: [],
  threads: [],
  narrativeOpen: false,
  workbenchOpen: false,
  proposalsOpen: false,
  timeskipDialogOpen: false,
  timeskipDialogDays: 30,
  migrationNotes: [],
  timeskipUsage: null,

  hydrate: (overview) =>
    set((state) => {
      const orderedScenes = sortScenes(overview.scenes)
      const validIds = new Set(orderedScenes.map((sc) => sc.scene_id))
      const currentStillExists = state.currentSceneId
        ? validIds.has(state.currentSceneId)
        : false
      const selectedStillExists = state.selectedCharId
        ? overview.characters.some((char) => char.id === state.selectedCharId)
        : false
      const fallbackScene =
        orderedScenes.find((scene) => scene.status === 'ACTIVE') ??
        orderedScenes.find((scene) => scene.status === 'SUSPENDED') ??
        orderedScenes[0] ??
        null
      const nextStates: Record<string, SceneRuntimeState> = {}
      for (const [sid, rt] of Object.entries(state.sceneStates)) {
        if (validIds.has(sid)) {
          nextStates[sid] = { ...rt, turnUsage: null }
        }
      }
      return {
        world: overview.world,
        characters: overview.characters,
        scenes: orderedScenes,
        // 文档要求宏观时间轴按时间倒序展示；存档本身按插入顺序保存。
        timeline: [...overview.timeline.entries].sort(
          (a, b) =>
            b.start_day - a.start_day ||
            b.created_at.localeCompare(a.created_at),
        ),
        lorebook: overview.lorebook ?? { entries: [] },
        scenePresets: overview.scene_presets ?? [],
        powerSystem: overview.power_system ?? null,
        locations: overview.locations ?? [],
        factions: overview.factions ?? [],
        items: overview.items ?? [],
        facts: overview.facts ?? [],
        proposals: overview.proposals ?? [],
        volumes: overview.volumes ?? [],
        commitments: overview.commitments ?? [],
        threads: overview.threads ?? [],
        migrationNotes: overview.migration_notes ?? [],
        sceneStates: nextStates,
        // 回滚 / 激活 / 刷新后必须清空上一世界的消耗，避免陈旧费用残留。
        timeskipUsage: null,
        loading: false,
        loadError: null,
        selectedCharId: selectedStillExists ? state.selectedCharId : null,
        currentSceneId: currentStillExists
          ? state.currentSceneId
          : (fallbackScene?.scene_id ?? null),
        avatarVersions: Object.fromEntries(
          overview.characters.map((char) => [
            char.id,
            (state.avatarVersions[char.id] ?? 0) + 1,
          ]),
        ),
      }
    }),

  setLoadError: (message) => set({ loadError: message, loading: false }),
  setLoading: (loading) => set({ loading }),

  setWorld: (world) => set({ world }),

  setCharacters: (characters) =>
    set((state) => ({
      characters,
      selectedCharId: characters.some((char) => char.id === state.selectedCharId)
        ? state.selectedCharId
        : null,
    })),

  addCharacter: (character) =>
    set((state) => ({
      characters: [
        ...state.characters.filter((item) => item.id !== character.id),
        character,
      ],
    })),

  mergeCharacters: (characters) =>
    set((state) => {
      const byId = new Map(state.characters.map((char) => [char.id, char]))
      for (const char of characters) byId.set(char.id, char)
      return { characters: Array.from(byId.values()) }
    }),

  setCharacter: (character) =>
    set((state) => ({
      characters: state.characters.map((item) =>
        item.id === character.id ? character : item,
      ),
    })),

  updateScene: (scene) =>
    set((state) => {
      const previous = state.scenes.find(
        (item) => item.scene_id === scene.scene_id,
      )
      const nextScenes = state.scenes.map((item) =>
        item.scene_id === scene.scene_id ? scene : item,
      )
      const nextStates =
        scene.status !== 'ACTIVE'
          ? updateRuntime(state.sceneStates, scene.scene_id, () => ({
              isAutoPlaying: false,
            }))
          : state.sceneStates
      return {
        scenes:
          previous && previous.status !== scene.status
            ? sortScenes(nextScenes)
            : nextScenes,
        sceneStates: nextStates,
      }
    }),

  addScene: (scene) =>
    set((state) => ({
      scenes: sortScenes([
        ...state.scenes.filter((item) => item.scene_id !== scene.scene_id),
        scene,
      ]),
    })),

  appendTimeline: (entry) =>
    set((state) => ({
      timeline: [entry, ...state.timeline.filter((item) => item.id !== entry.id)],
    })),

  setActiveView: (view) =>
    set((state) => {
      if (view === 'MICRO' && !state.currentSceneId) {
        const fallback =
          state.scenes.find((scene) => scene.status === 'ACTIVE') ??
          state.scenes.find((scene) => scene.status === 'SUSPENDED') ??
          state.scenes[0] ??
          null
        return { activeView: view, currentSceneId: fallback?.scene_id ?? null }
      }
      return {
        activeView: view,
        sceneStates:
          view === 'MACRO' ? pauseStates(state.sceneStates) : state.sceneStates,
      }
    }),

  selectScene: (sceneId) =>
    // M22：切换场景 Tab 绝不中断其他 Tab 的自动播放、流式生成或排队天道事件。
    set({
      currentSceneId: sceneId,
      activeView: 'MICRO',
    }),

  setSceneGenerating: (sceneId, value) =>
    set((state) => ({
      sceneStates: updateRuntime(state.sceneStates, sceneId, () => ({
        isGenerating: value,
      })),
    })),

  setSceneAutoPlaying: (sceneId, value) =>
    set((state) => ({
      sceneStates: updateRuntime(state.sceneStates, sceneId, () => ({
        isAutoPlaying: value,
      })),
    })),

  pauseAllAutoPlay: () =>
    set((state) => ({
      sceneStates: pauseStates(state.sceneStates),
    })),

  setSceneForcedNextActorId: (sceneId, characterId) =>
    set((state) => ({
      sceneStates: updateRuntime(state.sceneStates, sceneId, () => ({
        forcedNextActorId: characterId,
      })),
    })),

  setScenePendingActor: (sceneId, actor) =>
    set((state) => ({
      sceneStates: updateRuntime(state.sceneStates, sceneId, () => ({
        pendingActor: actor,
      })),
    })),

  appendSceneCharDelta: (sceneId, delta) =>
    set((state) => {
      const currentRt = state.sceneStates[sceneId] ?? DEFAULT_SCENE_RUNTIME
      const base: LiveCharDraft =
        currentRt.liveDraft &&
        currentRt.liveDraft.scene_id === delta.scene_id &&
        currentRt.liveDraft.turn === delta.turn
          ? currentRt.liveDraft
          : {
              scene_id: delta.scene_id,
              turn: delta.turn,
              actor_id: delta.actor_id,
              actor_name:
                currentRt.pendingActor?.actor_id === delta.actor_id
                  ? currentRt.pendingActor.actor_name
                  : (state.characters.find((c) => c.id === delta.actor_id)
                      ?.immutable_core.name ?? delta.actor_id),
              thought: '',
              action_intent: '',
              speech: '',
            }
      return {
        sceneStates: updateRuntime(state.sceneStates, sceneId, () => ({
          liveDraft: {
            ...base,
            [delta.field]: base[delta.field] + delta.delta,
          },
        })),
      }
    }),

  setSceneLiveEvent: (sceneId, event) =>
    set((state) => ({
      sceneStates: updateRuntime(state.sceneStates, sceneId, () => ({
        liveEvent: event,
        liveDraft: null,
      })),
    })),

  appendSceneRefereeDelta: (sceneId, delta) =>
    set((state) => {
      const currentRt = state.sceneStates[sceneId] ?? DEFAULT_SCENE_RUNTIME
      const base: LiveRefereeDraft =
        currentRt.liveRefereeDraft &&
        currentRt.liveRefereeDraft.scene_id === delta.scene_id &&
        currentRt.liveRefereeDraft.turn === delta.turn
          ? currentRt.liveRefereeDraft
          : { scene_id: delta.scene_id, turn: delta.turn, text: '' }
      return {
        sceneStates: updateRuntime(state.sceneStates, sceneId, () => ({
          liveRefereeDraft: {
            ...base,
            text: base.text + delta.delta,
          },
        })),
      }
    }),

  clearSceneLiveDrafts: (sceneId) =>
    set((state) => ({
      sceneStates: updateRuntime(state.sceneStates, sceneId, () => ({
        pendingActor: null,
        liveDraft: null,
        liveEvent: null,
        liveRefereeDraft: null,
      })),
    })),

  setSceneError: (sceneId, error) =>
    set((state) => ({
      sceneStates: updateRuntime(state.sceneStates, sceneId, () => ({
        stageError: error,
      })),
    })),

  setScenePendingInject: (sceneId, payload) =>
    set((state) => ({
      sceneStates: updateRuntime(state.sceneStates, sceneId, () => ({
        pendingInject: payload,
      })),
    })),

  setSceneInjecting: (sceneId, value) =>
    set((state) => ({
      sceneStates: updateRuntime(state.sceneStates, sceneId, () => ({
        isInjecting: value,
      })),
    })),

  setSceneUndoing: (sceneId, value) =>
    set((state) => ({
      sceneStates: updateRuntime(state.sceneStates, sceneId, () => ({
        isUndoing: value,
      })),
    })),

  setSceneSettling: (sceneId, value) =>
    set((state) => ({
      sceneStates: updateRuntime(state.sceneStates, sceneId, () => ({
        isSettling: value,
      })),
    })),

  setSceneTogglingStatus: (sceneId, value) =>
    set((state) => ({
      sceneStates: updateRuntime(state.sceneStates, sceneId, () => ({
        isTogglingStatus: value,
      })),
    })),

  setSceneUseFateDice: (sceneId, value) =>
    set((state) => ({
      sceneStates: updateRuntime(state.sceneStates, sceneId, () => ({
        useFateDice: value,
      })),
    })),

  setTimeskipping: (value) => set({ isTimeskipping: value }),

  toggleThoughts: () => set((state) => ({ showThoughts: !state.showThoughts })),

  applyTurn: (payload) =>
    set((state) => {
      const sceneId = payload.scene.scene_id
      const rt = state.sceneStates[sceneId] ?? DEFAULT_SCENE_RUNTIME
      const byId = new Map(state.characters.map((char) => [char.id, char]))
      for (const char of payload.characters) byId.set(char.id, char)
      const forced = rt.forcedNextActorId
        ? payload.characters.find(
            (char) => char.id === rt.forcedNextActorId,
          )
        : null

      const newRumors = payload.event.state_diff.new_public_rumors
      const currentDay = state.world?.clock.current_day ?? 1
      const existingContents = new Set(
        (state.world?.macro_state.public_rumors ?? []).map(
          (rumor) => rumor.content,
        ),
      )
      const localRumors: RumorItem[] = newRumors
        .filter((content) => !existingContents.has(content))
        .map((content, index) => ({
          id: `rumor_${Date.now().toString(36)}_${index}_${Math.random()
            .toString(36)
            .slice(2, 6)}`,
          content,
          created_day: currentDay,
          expires_day: currentDay + 14,
        }))
      const usage = payload.usage ?? null
      const world =
        state.world && localRumors.length > 0
          ? {
              ...state.world,
              macro_state: {
                ...state.world.macro_state,
                public_rumors: [
                  ...state.world.macro_state.public_rumors,
                  ...localRumors,
                ],
              },
            }
          : state.world
      return {
        world,
        scenes: state.scenes.map((scene) =>
          scene.scene_id === sceneId ? payload.scene : scene,
        ),
        characters: Array.from(byId.values()),
        sceneStates: updateRuntime(state.sceneStates, sceneId, () => ({
          pendingActor: null,
          liveDraft: null,
          liveEvent: null,
          liveRefereeDraft: null,
          stageError: null,
          isGenerating: false,
          forcedNextActorId: forced?.status.alive ? rt.forcedNextActorId : null,
          turnUsage: usage,
        })),
      }
    }),

  applyUndo: (payload) =>
    set((state) => {
      const sceneId = payload.scene.scene_id
      const byId = new Map(state.characters.map((char) => [char.id, char]))
      for (const char of payload.characters) byId.set(char.id, char)
      return {
        world: payload.world,
        scenes: state.scenes.map((scene) =>
          scene.scene_id === sceneId ? payload.scene : scene,
        ),
        characters: Array.from(byId.values()),
        sceneStates: updateRuntime(state.sceneStates, sceneId, () => ({
          pendingActor: null,
          liveDraft: null,
          liveEvent: null,
          liveRefereeDraft: null,
          stageError: null,
          isUndoing: false,
        })),
      }
    }),

  selectCharacter: (characterId) => set({ selectedCharId: characterId }),

  openCreateScene: (prefill) =>
    set((state) => {
      if (state.isTimeskipping) {
        return state
      }
      return {
        createSceneOpen: true,
        createScenePrefill: prefill ?? null,
      }
    }),

  closeCreateScene: () =>
    set({ createSceneOpen: false, createScenePrefill: null }),

  setEditSceneOpen: (value) =>
    set((state) => ({
      editSceneOpen: value,
      sceneStates:
        value && state.currentSceneId
          ? updateRuntime(state.sceneStates, state.currentSceneId, () => ({
              isAutoPlaying: false,
            }))
          : state.sceneStates,
    })),

  setCreateCharOpen: (value) => set({ createCharOpen: value }),

  openSettle: (payload) =>
    set((state) => ({
      settleData: payload,
      sceneStates: updateRuntime(
        state.sceneStates,
        payload.scene.scene_id,
        () => ({ isSettling: false }),
      ),
    })),
  closeSettle: () => set({ settleData: null }),

  setWriterOpen: (value) =>
    set((state) => ({
      writerOpen: value,
      sceneStates: value ? pauseStates(state.sceneStates) : state.sceneStates,
    })),

  setWorldConfigOpen: (value) =>
    set((state) => ({
      worldConfigOpen: value,
      sceneStates: value ? pauseStates(state.sceneStates) : state.sceneStates,
    })),

  setSystemMenuOpen: (value) => set({ systemMenuOpen: value }),
  setHistoryOpen: (value) =>
    set((state) => ({
      historyOpen: value,
      systemMenuOpen: false,
      sceneStates: value ? pauseStates(state.sceneStates) : state.sceneStates,
    })),
  setUsageOpen: (value) =>
    set((state) => ({
      usageOpen: value,
      systemMenuOpen: false,
      sceneStates: value ? pauseStates(state.sceneStates) : state.sceneStates,
    })),
  setLorebookOpen: (value) =>
    set((state) => ({
      lorebookOpen: value,
      systemMenuOpen: false,
      sceneStates: value ? pauseStates(state.sceneStates) : state.sceneStates,
    })),
  setTemplateOpen: (value) =>
    set((state) => ({
      templateOpen: value,
      systemMenuOpen: false,
      sceneStates: value ? pauseStates(state.sceneStates) : state.sceneStates,
    })),
  setPromptEditorOpen: (value) =>
    set((state) => ({
      promptEditorOpen: value,
      systemMenuOpen: false,
      sceneStates: value ? pauseStates(state.sceneStates) : state.sceneStates,
    })),
  setHotkeysOpen: (value) =>
    set({ hotkeysOpen: value, systemMenuOpen: false }),
  setLeftDrawerOpen: (value) => set({ leftDrawerOpen: value }),
  dismissOnboarding: () => set({ onboardingDismissed: true }),
  bumpAvatarVersion: (characterId) =>
    set((state) => ({
      avatarVersions: {
        ...state.avatarVersions,
        [characterId]: (state.avatarVersions[characterId] ?? 0) + 1,
      },
    })),
  setLorebook: (lorebook) => set({ lorebook }),
  setScenePresets: (scenePresets) => set({ scenePresets }),
  setPowerSystem: (powerSystem) => set({ powerSystem }),
  setLocations: (locations) => set({ locations }),
  setFactions: (factions) => set({ factions }),
  setItems: (items) => set({ items }),
  setFacts: (facts) => set({ facts }),
  setProposals: (proposals) => set({ proposals }),
  setVolumes: (volumes) => set({ volumes }),
  setCommitments: (commitments) => set({ commitments }),
  setThreads: (threads) => set({ threads }),
  setNarrativeOpen: (value) =>
    set((state) => ({
      narrativeOpen: value,
      systemMenuOpen: false,
      sceneStates: value ? pauseStates(state.sceneStates) : state.sceneStates,
    })),
  setWorkbenchOpen: (value) =>
    set((state) => ({
      workbenchOpen: value,
      systemMenuOpen: false,
      sceneStates: value ? pauseStates(state.sceneStates) : state.sceneStates,
    })),
  upsertProposal: (proposal) =>
    set((state) => {
      const exists = state.proposals.some((item) => item.id === proposal.id)
      return {
        proposals: exists
          ? state.proposals.map((item) =>
              item.id === proposal.id ? proposal : item,
            )
          : [proposal, ...state.proposals],
      }
    }),
  setProposalsOpen: (value) =>
    set((state) => ({
      proposalsOpen: value,
      systemMenuOpen: false,
      sceneStates: value ? pauseStates(state.sceneStates) : state.sceneStates,
    })),
  openTutorial: (docId) =>
    set((state) => ({
      tutorialOpen: true,
      tutorialDocId: docId ?? state.tutorialDocId,
      systemMenuOpen: false,
    })),
  setTutorialOpen: (value) => set({ tutorialOpen: value, systemMenuOpen: false }),
  setTutorialDocId: (docId) => set({ tutorialDocId: docId }),
  openTimeskipDialog: (days = 30) =>
    set((state) => ({
      timeskipDialogOpen: true,
      timeskipDialogDays: days,
      sceneStates: pauseStates(state.sceneStates),
    })),
  closeTimeskipDialog: () => set({ timeskipDialogOpen: false }),
  dismissMigrationNotes: () => set({ migrationNotes: [] }),
  setTimeskipUsage: (usage) => set({ timeskipUsage: usage }),
}))

/* ------------------------------ selectors ------------------------------- */

export function selectCurrentScene(state: SandboxState): Scene | null {
  if (!state.currentSceneId) return null
  return (
    state.scenes.find((scene) => scene.scene_id === state.currentSceneId) ?? null
  )
}

export function selectSceneRuntime(
  state: SandboxState,
  sceneId: string | null | undefined,
): SceneRuntimeState {
  if (!sceneId) return DEFAULT_SCENE_RUNTIME
  return state.sceneStates[sceneId] ?? DEFAULT_SCENE_RUNTIME
}

export function selectCurrentSceneRuntime(
  state: SandboxState,
): SceneRuntimeState {
  return selectSceneRuntime(state, state.currentSceneId)
}

export function selectSceneBusy(
  state: SandboxState,
  sceneId: string | null | undefined,
): boolean {
  if (state.isTimeskipping) return true
  if (!sceneId) return false
  return isRuntimeBusy(state.sceneStates[sceneId] ?? DEFAULT_SCENE_RUNTIME)
}

export function selectAnySceneBusy(state: SandboxState): boolean {
  return Object.values(state.sceneStates).some(isRuntimeBusy)
}

export function selectAnyAutoPlaying(state: SandboxState): boolean {
  return Object.values(state.sceneStates).some((rt) => rt.isAutoPlaying)
}

export function selectSelectedCharacter(
  state: SandboxState,
): Character | null {
  if (!state.selectedCharId) return null
  return (
    state.characters.find((char) => char.id === state.selectedCharId) ?? null
  )
}

/** 供外部在异步流程中稳定读取当前快照。 */
export const getSandboxState = (): SandboxState => useSandboxStore.getState()

export type { SandboxState }
