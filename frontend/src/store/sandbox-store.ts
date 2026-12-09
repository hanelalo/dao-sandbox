import { toast } from 'sonner'
import { create } from 'zustand'
import type {
  ActiveView,
  ActorPickedData,
  CharActedData,
  CharDeltaData,
  Character,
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
  SettlePayload,
  StageErrorData,
  TimelineEntry,
  UndoTurnPayload,
  UsageSummary,
  World,
  WorldOverview,
} from '@/types/api'

export interface CreateScenePrefill {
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

/** 后端按随机 scene_id 文件名排序；前端统一成“进行中优先、日志多者优先、ID 兜底”的稳定顺序。 */
function sortScenes(scenes: Scene[]): Scene[] {
  return [...scenes].sort((a, b) => {
    if (a.status !== b.status) return a.status === 'ACTIVE' ? -1 : 1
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

interface SandboxState {
  /* worldSlice */
  world: World | null
  characters: Character[]
  scenes: Scene[]
  timeline: TimelineEntry[]
  activeView: ActiveView
  loading: boolean
  loadError: string | null

  /* stageSlice */
  currentSceneId: string | null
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
  isTimeskipping: boolean
  showThoughts: boolean
  useFateDice: boolean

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

  /* systemSlice (V1.5 / V1.6) */
  systemMenuOpen: boolean
  historyOpen: boolean
  usageOpen: boolean
  lorebookOpen: boolean
  templateOpen: boolean
  promptEditorOpen: boolean
  hotkeysOpen: boolean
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
  proposalsOpen: boolean
  timeskipDialogOpen: boolean
  timeskipDialogDays: number
  migrationNotes: string[]
  turnUsage: UsageSummary | null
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
  setGenerating: (value: boolean) => void
  setAutoPlaying: (value: boolean) => void
  setForcedNextActorId: (characterId: string | null) => void
  setPendingActor: (actor: ActorPickedData | null) => void
  appendCharDelta: (delta: CharDeltaData) => void
  setLiveEvent: (event: CharActedData | null) => void
  appendRefereeDelta: (delta: RefereeDeltaData) => void
  clearLiveDrafts: () => void
  setStageError: (error: StageFailure | null) => void
  setPendingInject: (payload: QueuedInject | null) => void
  setInjecting: (value: boolean) => void
  setUndoing: (value: boolean) => void
  setSettling: (value: boolean) => void
  setTimeskipping: (value: boolean) => void
  toggleThoughts: () => void
  setUseFateDice: (value: boolean) => void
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
  setProposalsOpen: (value: boolean) => void
  openTimeskipDialog: (days?: number) => void
  closeTimeskipDialog: () => void
  dismissMigrationNotes: () => void
  setTimeskipUsage: (usage: UsageSummary | null) => void
}

export const useSandboxStore = create<SandboxState>()((set, get) => ({
  world: null,
  characters: [],
  scenes: [],
  timeline: [],
  activeView: 'MACRO',
  loading: true,
  loadError: null,

  currentSceneId: null,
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
  isTimeskipping: false,
  showThoughts: true,
  useFateDice: false,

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
  proposalsOpen: false,
  timeskipDialogOpen: false,
  timeskipDialogDays: 30,
  migrationNotes: [],
  turnUsage: null,
  timeskipUsage: null,

  hydrate: (overview) =>
    set((state) => {
      const orderedScenes = sortScenes(overview.scenes)
      const currentStillExists = state.currentSceneId
        ? orderedScenes.some((scene) => scene.scene_id === state.currentSceneId)
        : false
      const selectedStillExists = state.selectedCharId
        ? overview.characters.some((char) => char.id === state.selectedCharId)
        : false
      const fallbackScene =
        orderedScenes.find((scene) => scene.status === 'ACTIVE') ??
        orderedScenes[0] ??
        null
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
        migrationNotes: overview.migration_notes ?? [],
        // 回滚 / 激活 / 刷新后必须清空上一世界的消耗，避免陈旧费用残留。
        turnUsage: null,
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
      // 状态从 ACTIVE → SETTLED 后立即重排，避免列表要等下次 hydrate 才归位。
      return {
        scenes:
          previous && previous.status !== scene.status
            ? sortScenes(nextScenes)
            : nextScenes,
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
          state.scenes[0] ??
          null
        return { activeView: view, currentSceneId: fallback?.scene_id ?? null }
      }
      return {
        activeView: view,
        isAutoPlaying: view === 'MACRO' ? false : state.isAutoPlaying,
      }
    }),

  selectScene: (sceneId) => {
    const state = get()
    if (state.currentSceneId === sceneId) {
      set({ activeView: 'MICRO' })
      return
    }
    const hadQueuedInject = state.pendingInject !== null
    set({
      currentSceneId: sceneId,
      activeView: 'MICRO',
      stageError: null,
      pendingActor: null,
      liveDraft: null,
      liveEvent: null,
      liveRefereeDraft: null,
      isAutoPlaying: false,
      forcedNextActorId: null,
      pendingInject: null,
      turnUsage: null,
    })
    if (hadQueuedInject) {
      toast.info('已切换场景，排队的天道事件已取消')
    }
  },

  setGenerating: (value) => set({ isGenerating: value }),
  setUseFateDice: (value) => set({ useFateDice: value }),
  setAutoPlaying: (value) => set({ isAutoPlaying: value }),
  setForcedNextActorId: (characterId) =>
    set({ forcedNextActorId: characterId }),
  setPendingActor: (actor) => set({ pendingActor: actor }),
  appendCharDelta: (delta) =>
    set((state) => {
      const base: LiveCharDraft =
        state.liveDraft &&
        state.liveDraft.scene_id === delta.scene_id &&
        state.liveDraft.turn === delta.turn
          ? state.liveDraft
          : {
              scene_id: delta.scene_id,
              turn: delta.turn,
              actor_id: delta.actor_id,
              actor_name:
                state.pendingActor?.actor_id === delta.actor_id
                  ? state.pendingActor.actor_name
                  : (state.characters.find((c) => c.id === delta.actor_id)
                      ?.immutable_core.name ?? delta.actor_id),
              thought: '',
              action_intent: '',
              speech: '',
            }
      return {
        liveDraft: {
          ...base,
          [delta.field]: base[delta.field] + delta.delta,
        },
      }
    }),
  setLiveEvent: (event) => set({ liveEvent: event, liveDraft: null }),
  appendRefereeDelta: (delta) =>
    set((state) => {
      const base: LiveRefereeDraft =
        state.liveRefereeDraft &&
        state.liveRefereeDraft.scene_id === delta.scene_id &&
        state.liveRefereeDraft.turn === delta.turn
          ? state.liveRefereeDraft
          : { scene_id: delta.scene_id, turn: delta.turn, text: '' }
      return {
        liveRefereeDraft: {
          ...base,
          text: base.text + delta.delta,
        },
      }
    }),
  clearLiveDrafts: () =>
    set({ pendingActor: null, liveDraft: null, liveEvent: null, liveRefereeDraft: null }),
  setStageError: (error) => set({ stageError: error }),
  setPendingInject: (payload) => set({ pendingInject: payload }),
  setInjecting: (value) => set({ isInjecting: value }),
  setUndoing: (value) => set({ isUndoing: value }),
  setSettling: (value) => set({ isSettling: value }),
  setTimeskipping: (value) => set({ isTimeskipping: value }),

  toggleThoughts: () => set((state) => ({ showThoughts: !state.showThoughts })),

  applyTurn: (payload) =>
    set((state) => {
      const byId = new Map(state.characters.map((char) => [char.id, char]))
      for (const char of payload.characters) byId.set(char.id, char)
      const forced = state.forcedNextActorId
        ? payload.characters.find(
            (char) => char.id === state.forcedNextActorId,
          )
        : null
      const stillCurrent = state.currentSceneId === payload.scene.scene_id
      // turn_done 不带 world；裁判认定的大事件传闻需要同步进天下公告板。
      // 后端会为传闻生成真实 ID 与保质期，这里先构造等价本地条目，
      // 下一次 GET /api/world 会以服务端数据为准。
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
          scene.scene_id === payload.scene.scene_id ? payload.scene : scene,
        ),
        characters: Array.from(byId.values()),
        // 旧场景的 turn_done 不应清掉当前场景自己的实时状态/注入错误。
        pendingActor: stillCurrent ? null : state.pendingActor,
        liveDraft: stillCurrent ? null : state.liveDraft,
        liveEvent: stillCurrent ? null : state.liveEvent,
        liveRefereeDraft: stillCurrent ? null : state.liveRefereeDraft,
        stageError: stillCurrent ? null : state.stageError,
        isGenerating: false,
        forcedNextActorId: forced?.status.alive
          ? state.forcedNextActorId
          : null,
        turnUsage: usage,
      }
    }),

  applyUndo: (payload) =>
    set((state) => {
      const byId = new Map(state.characters.map((char) => [char.id, char]))
      for (const char of payload.characters) byId.set(char.id, char)
      const stillCurrent = state.currentSceneId === payload.scene.scene_id
      return {
        world: payload.world,
        scenes: state.scenes.map((scene) =>
          scene.scene_id === payload.scene.scene_id ? payload.scene : scene,
        ),
        characters: Array.from(byId.values()),
        pendingActor: stillCurrent ? null : state.pendingActor,
        liveDraft: stillCurrent ? null : state.liveDraft,
        liveEvent: stillCurrent ? null : state.liveEvent,
        liveRefereeDraft: stillCurrent ? null : state.liveRefereeDraft,
        stageError: stillCurrent ? null : state.stageError,
        isUndoing: false,
      }
    }),

  selectCharacter: (characterId) => set({ selectedCharId: characterId }),

  openCreateScene: (prefill) => {
    // V1 为单舞台：已有 ACTIVE 场景时必须先喊卡，避免角色同时出现在两场。
    const state = get()
    if (
      state.isGenerating ||
      state.isSettling ||
      state.isInjecting ||
      state.isUndoing ||
      state.isTimeskipping
    ) {
      toast.info('当前有操作在进行，请稍后再开启新场景')
      return
    }
    if (state.scenes.some((scene) => scene.status === 'ACTIVE')) {
      toast.info('已有进行中的场景，请先喊卡结算后再开启新场景')
      return
    }
    set({
      createSceneOpen: true,
      createScenePrefill: prefill ?? null,
      isAutoPlaying: false,
    })
  },

  closeCreateScene: () =>
    set({ createSceneOpen: false, createScenePrefill: null }),

  setEditSceneOpen: (value) =>
    set({ editSceneOpen: value, isAutoPlaying: false }),

  setCreateCharOpen: (value) =>
    set({ createCharOpen: value, isAutoPlaying: false }),

  openSettle: (payload) => set({ settleData: payload, isSettling: false }),
  closeSettle: () => set({ settleData: null }),

  setWriterOpen: (value) =>
    set({ writerOpen: value, isAutoPlaying: false }),

  setWorldConfigOpen: (value) =>
    set({ worldConfigOpen: value, isAutoPlaying: false }),

  setSystemMenuOpen: (value) => set({ systemMenuOpen: value }),
  setHistoryOpen: (value) =>
    set({ historyOpen: value, systemMenuOpen: false, isAutoPlaying: false }),
  setUsageOpen: (value) =>
    set({ usageOpen: value, systemMenuOpen: false, isAutoPlaying: false }),
  setLorebookOpen: (value) =>
    set({ lorebookOpen: value, systemMenuOpen: false, isAutoPlaying: false }),
  setTemplateOpen: (value) =>
    set({ templateOpen: value, systemMenuOpen: false, isAutoPlaying: false }),
  setPromptEditorOpen: (value) =>
    set({
      promptEditorOpen: value,
      systemMenuOpen: false,
      isAutoPlaying: false,
    }),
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
    set({ proposalsOpen: value, systemMenuOpen: false, isAutoPlaying: false }),
  openTimeskipDialog: (days = 30) =>
    set({
      timeskipDialogOpen: true,
      timeskipDialogDays: days,
      isAutoPlaying: false,
    }),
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
