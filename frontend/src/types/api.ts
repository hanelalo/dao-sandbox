/**
 * 与 backend/app/schemas/* 保持一致的 REST / SSE 契约。
 * 所有字段名直接对应 Pydantic 序列化结果，避免前端出现“厂商视角”。
 */

export type SceneMode = 'NORMAL' | 'DUNGEON'
export type SceneStatus = 'ACTIVE' | 'SETTLED'
export type SceneEventType = 'CHARACTER_TURN' | 'DIVINE_INJECT'
export type ActiveView = 'MACRO' | 'MICRO'

export interface WorldMeta {
  title: string
  tone: string
  theme: string
}

export interface TickingClock {
  id: string
  name: string
  remaining_hours: number
}

export interface WorldClock {
  current_day: number
  time_desc: string
}

/** 天下公告板上一条带生命周期的公开传闻。 */
export interface RumorItem {
  id: string
  content: string
  created_day: number
  expires_day: number
}

/** LLM 余波单给出的新传闻草案，作者确认后才落盘。 */
export interface RumorProposal {
  content: string
  ttl_days: number
}

/** 天下公告板：慢变量，只保留大势力格局与全天下公开传闻。 */
export interface MacroState {
  factions: Record<string, string>
  public_rumors: RumorItem[]
}

export interface World {
  meta: WorldMeta
  world_rules: string
  clock: WorldClock
  macro_state: MacroState
}

export interface CharacterStatus {
  hp: string
  alive: boolean
  debuffs: string[]
}

export interface ImmutableCore {
  name: string
  origin: string
  core_obsession: string
}

export interface EvolvingProfile {
  identity: string
  temperament: string
  abilities: string[]
  traits: string[]
}

export interface Bottleneck {
  locked: boolean
  requirement: string
}

export interface Progression {
  tier: string
  exp_progress: number
  bottleneck: Bottleneck
}

export interface CognitiveCard {
  subjective_worldview: string
  current_goal: string
}

export interface Relationship {
  trust: number
  impression: string
}

export interface Character {
  id: string
  location: string
  status: CharacterStatus
  /** 随身物品与保命底牌：场内容易消耗、拾取或易主。 */
  inventory: string[]
  immutable_core: ImmutableCore
  evolving_profile: EvolvingProfile
  progression: Progression
  cognitive_card: CognitiveCard
  relationships: Record<string, Relationship>
  private_memory: string[]
  revealed_phrases: string[]
}

export interface HiddenOpportunity {
  id: string
  name: string
  trigger_condition: string
  reward: string
}

export interface CharacterStateUpdate {
  hp?: string | null
  alive?: boolean | null
  debuffs?: string[] | null
  inventory_add?: string[]
  inventory_remove?: string[]
}

/** 裁判 Diff：场景局部状态 → 场景，角色状态/物品 → 角色，大事件 → 天下公告板。 */
export interface RefereeStateDiff {
  scene_local_state: Record<string, unknown>
  ticking_clocks: Record<string, number>
  character_updates: Record<string, CharacterStateUpdate>
  new_public_rumors: string[]
}

export interface SceneEvent {
  turn: number
  type: SceneEventType
  actor_id: string | null
  actor_name: string | null
  private_thought: string | null
  action_intent: string | null
  speech: string | null
  referee_result: string | null
  visible_to: string[] | null
  state_diff: RefereeStateDiff
  triggered_opportunity_id: string | null
  revealed_phrases: string[]
}

export interface AftermathCharacterNote {
  character_id: string
  note: string
}

export interface AftermathOutput {
  summary: string
  /** 因本场事件完结或被证伪、建议下架的旧传闻 ID。 */
  obsolete_rumor_ids: string[]
  /** 本场引发的新传闻草案（含建议有效天数）。 */
  new_rumors: RumorProposal[]
  character_notes: AftermathCharacterNote[]
}

export interface Scene {
  scene_id: string
  mode: SceneMode
  status: SceneStatus
  location: string
  participants: string[]
  initial_conflict: string
  override_rules: string | null
  /** 本场 / 副本专属隐藏真相：仅裁判与天道可见。 */
  hidden_truth: string | null
  /** 隔离安检用短关键词，不注入任何角色 Prompt。 */
  secret_keywords: string[]
  /** 本场局部环境与场上无主物件。 */
  local_state: Record<string, unknown>
  /** 仅在当前场景生效的副本倒计时。 */
  ticking_clocks: TickingClock[]
  hidden_opportunities: HiddenOpportunity[]
  events: SceneEvent[]
  aftermath: AftermathOutput | null
}

export interface DailyBrief {
  character_id: string
  name: string
  brief: string
  exp_gained: number
  exp_progress: number
  bottleneck_locked: boolean
}

export interface TimelineEntry {
  id: string
  start_day: number
  end_day: number
  days_elapsed: number
  time_desc: string
  briefs: DailyBrief[]
  created_at: string
}

export interface Timeline {
  entries: TimelineEntry[]
}

export interface WorldOverview {
  world: World
  characters: Character[]
  scenes: Scene[]
  timeline: Timeline
}

export interface EvolutionProposal {
  identity: string
  temperament: string
  abilities: string[]
  traits: string[]
  reason: string
}

export interface ProgressionProposal {
  character_id: string
  current: Progression
  proposed: Progression
  reason: string
}

export interface NextTurnPayload {
  event: SceneEvent
  scene: Scene
  characters: Character[]
}

export interface SettlePayload {
  scene: Scene
  updated_characters: Character[]
  aftermath: AftermathOutput
  evolution_proposals: Record<string, EvolutionProposal>
  progression_proposals: Record<string, ProgressionProposal>
}

export interface TimeskipPayload {
  timeline_entry: TimelineEntry
  world: World
  characters: Character[]
  /** 快进会推进当前 ACTIVE 场景的 ticking_clocks。 */
  scenes: Scene[]
}

export interface WriterPayload {
  chapter_id: string
  title: string
  markdown: string
  path: string
}

export interface CreateSceneRequest {
  scene_id?: string
  mode: SceneMode
  location: string
  participants: string[]
  initial_conflict: string
  override_rules?: string | null
  hidden_truth?: string | null
  secret_keywords?: string[]
  local_state?: Record<string, unknown>
  ticking_clocks?: TickingClock[]
  hidden_opportunities?: HiddenOpportunity[]
}

export interface InjectRequest {
  event_text: string
  visible_to?: string[] | null
  reveal_phrases?: string[]
}

export interface SettleRequest {
  trigger_evolution_ids?: string[]
}

export interface WorldPatch {
  // 后端 WorldPatch 对 meta / clock 使用完整子模型；
  // macro_state 的子字段都有默认值，因此允许局部提交（如只改传闻）。
  meta?: WorldMeta
  world_rules?: string
  clock?: WorldClock
  macro_state?: Partial<MacroState>
}

export interface CharacterPatch {
  location?: string
  status?: CharacterStatus
  inventory?: string[]
  immutable_core?: ImmutableCore
  evolving_profile?: EvolvingProfile
  progression?: Progression
  cognitive_card?: CognitiveCard
  relationships?: Record<string, Relationship>
  relationship_removals?: string[]
  private_memory?: string[]
  revealed_phrases?: string[]
}

export interface WriterRenderRequest {
  scene_ids: string[]
  pov_char_id: string
  word_count: number
}

/* ------------------------------- SSE data ------------------------------- */

export interface ActorPickedData {
  scene_id: string
  turn: number
  actor_id: string
  actor_name: string
}

export interface CharActedData {
  scene_id: string
  turn: number
  actor_id: string
  actor_name: string
  thought: string
  action_intent: string
  speech: string
}

export interface StageErrorData {
  message: string
  error_type: string
  status_code: number
}

export type StageStreamEvent =
  | { name: 'actor_picked'; data: ActorPickedData }
  | { name: 'char_acted'; data: CharActedData }
  | { name: 'turn_done'; data: NextTurnPayload }
  | { name: 'error'; data: StageErrorData }
