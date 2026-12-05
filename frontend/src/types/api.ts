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
  ticking_clocks: TickingClock[]
}

export interface ObjectiveWorld {
  static_rules: string
  hidden_truth: string
  secret_keywords: string[]
}

export interface DynamicState {
  locations: Record<string, string>
  key_items: Record<string, string>
  public_rumors: string[]
}

export interface World {
  meta: WorldMeta
  objective_world: ObjectiveWorld
  clock: WorldClock
  dynamic_state: DynamicState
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

export interface CharacterStatusChange {
  hp?: string | null
  alive?: boolean | null
  debuffs?: string[] | null
}

export interface RefereeStateDiff {
  key_items: Record<string, string>
  character_status: Record<string, CharacterStatusChange>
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
  public_rumors: string[]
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
  // 后端 WorldPatch 对 meta / objective_world / clock 使用完整子模型；
  // dynamic_state 的子字段都有默认值，因此允许局部提交（如只改传闻）。
  meta?: WorldMeta
  objective_world?: ObjectiveWorld
  clock?: WorldClock
  dynamic_state?: Partial<DynamicState>
}

export interface CharacterPatch {
  location?: string
  status?: CharacterStatus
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
