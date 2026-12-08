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
  /** V1.6：每轮自动扣减小时数；0 表示仅靠快进或裁判扣减。 */
  hours_per_turn?: number
  /** V1.6：归零时自动生成的危机钩子正文。 */
  expiry_hook?: string | null
  /** V1.6：是否已触发过归零危机。 */
  expired_triggered?: boolean
}

export interface ExpiredClockNotice {
  clock_id: string
  name: string
  expiry_hook?: string | null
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

export interface TurnSnapshot {
  turn: number
  event_type: SceneEventType
  previous_characters: Character[]
  previous_local_state: Record<string, unknown>
  previous_ticking_clocks: TickingClock[]
  added_rumor_ids: string[]
  extra_event_count?: number
}

export interface Scene {
  scene_id: string
  mode: SceneMode
  status: SceneStatus
  location: string
  participants: string[]
  /** V1.6：中途退场角色 ID 列表（participants 的子集）。 */
  exited_participants?: string[]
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
  /** V1.6：最近最多 5 轮轮前快照，供撤回 / 重骰判断。 */
  turn_snapshots?: TurnSnapshot[]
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
  lorebook: Lorebook
  scene_presets?: ScenePreset[]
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
  /** 本轮刚归零的倒计时危机提示。 */
  triggered_clocks?: ExpiredClockNotice[]
  /** 本轮所有 LLM 调用的消耗；旧后端可能省略。 */
  usage?: UsageSummary | null
}

export interface UndoTurnPayload {
  undone_event: SceneEvent
  undone_extra_events?: SceneEvent[]
  scene: Scene
  world: World
  characters: Character[]
}

export interface RegenerateTurnRequest {
  forced_actor_id?: string | null
  director_note?: string | null
}

export interface ScenePatch {
  location?: string
  override_rules?: string | null
  clear_override_rules?: boolean
  hidden_truth?: string | null
  clear_hidden_truth?: boolean
  secret_keywords?: string[]
  local_state?: Record<string, unknown>
  ticking_clocks?: TickingClock[]
  hidden_opportunities?: HiddenOpportunity[]
  add_participants?: string[]
  remove_participants?: string[]
}

export interface SettlePayload {
  scene: Scene
  updated_characters: Character[]
  aftermath: AftermathOutput
  evolution_proposals: Record<string, EvolutionProposal>
  progression_proposals: Record<string, ProgressionProposal>
  usage?: UsageSummary | null
}

export interface TimeskipPayload {
  timeline_entry: TimelineEntry
  world: World
  characters: Character[]
  /** 快进会推进当前 ACTIVE 场景的 ticking_clocks。 */
  scenes: Scene[]
  triggered_clocks?: ExpiredClockNotice[]
  usage?: UsageSummary | null
}

export interface ChapterMeta {
  chapter_id: string
  title: string
  scene_ids: string[]
  pov_char_id: string
  style_instruction: string
  previous_chapter_id: string | null
  word_count: number
  created_at: string
  updated_at: string
}

export interface ChapterDetail extends ChapterMeta {
  markdown: string
}

export interface ChapterPatch {
  title?: string
  markdown?: string
}

export interface DeleteChapterResponse {
  deleted: boolean
  chapter_id: string
}

export interface WriterPayload {
  chapter_id: string
  title: string
  markdown: string
  path: string
  chapter?: ChapterMeta | null
  usage?: UsageSummary | null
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
  style_instruction?: string | null
  previous_chapter_id?: string | null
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

export interface CharDeltaData {
  scene_id: string
  turn: number
  actor_id: string
  field: 'thought' | 'action_intent' | 'speech'
  delta: string
}

export interface RefereeDeltaData {
  scene_id: string
  turn: number
  delta: string
}

export interface StageErrorData {
  message: string
  error_type: string
  status_code: number
}

export interface WriterDeltaData {
  field: 'title' | 'markdown'
  delta: string
}

export type WriterStreamEvent =
  | { name: 'writer_delta'; data: WriterDeltaData }
  | { name: 'writer_done'; data: WriterPayload }
  | { name: 'error'; data: StageErrorData }

export type StageStreamEvent =
  | { name: 'actor_picked'; data: ActorPickedData }
  | { name: 'char_delta'; data: CharDeltaData }
  | { name: 'char_acted'; data: CharActedData }
  | { name: 'referee_delta'; data: RefereeDeltaData }
  | { name: 'turn_done'; data: NextTurnPayload }
  | { name: 'error'; data: StageErrorData }

/* ------------------------------- V1.5 Usage ------------------------------ */

export type PricingStatus = 'configured' | 'partial' | 'unconfigured'
export type UsagePeriod = 'today' | '7d' | '30d' | 'all'
export type UsageGroupBy = 'day' | 'model' | 'operation' | 'scene'

export interface OperationUsage {
  calls: number
  total_tokens: number
  cost_usd: number
}

export interface UsageSummary {
  calls: number
  prompt_tokens: number
  completion_tokens: number
  total_tokens: number
  cached_tokens: number
  cache_hit_rate: number
  cost_usd: number
  currency: string
  pricing_status: PricingStatus
  by_operation: Record<string, OperationUsage>
}

export interface UsageBucket {
  calls: number
  prompt_tokens: number
  completion_tokens: number
  total_tokens: number
  cached_tokens: number
  cost_usd: number
  last_active?: string | null
}

export interface UsageRecord {
  id: string
  timestamp: string
  operation: string
  tier: 'strong' | 'fast'
  model: string
  scene_id: string | null
  character_id: string | null
  call_index: number
  validation_attempt: number
  prompt_tokens: number
  completion_tokens: number
  total_tokens: number
  cached_tokens: number
  cache_hit_rate: number
  duration_ms: number
  pricing_status: 'configured' | 'unconfigured'
  cost_usd: number | null
  usage_available: boolean
}

export interface UsageReport {
  summary: UsageSummary
  period: UsagePeriod
  group_by: UsageGroupBy
  groups: Record<string, UsageBucket>
}

export interface PricingModelInfo {
  name: string
  input_per_1m: number
  cached_input_per_1m: number
  output_per_1m: number
}

export interface PricingStatusResponse {
  configured: boolean
  currency: string
  models: PricingModelInfo[]
  path: string
}

/* ------------------------------ V1.5 Lorebook ---------------------------- */

export type LoreVisibility = 'public' | 'referee_only'

export interface LoreEntry {
  id: string
  title: string
  keywords: string[]
  content: string
  priority: number
  enabled: boolean
  visibility: LoreVisibility
  tags: string[]
  created_day: number | null
  updated_at: string | null
}

export interface Lorebook {
  entries: LoreEntry[]
}

export interface LoreEntryDraft {
  id?: string
  title: string
  keywords: string[]
  content: string
  priority: number
  enabled: boolean
  visibility: LoreVisibility
  tags: string[]
  created_day?: number | null
}

export interface LorePreviewRequest {
  corpus?: string
  scene_id?: string
  character_id?: string
  allow_referee_only?: boolean
}

export interface LorePreviewResult {
  entries: LoreEntry[]
  total_chars: number
  truncated: boolean
  corpus_chars: number
}

/* ------------------------------ V1.5 Prompts ----------------------------- */

export interface PromptInfo {
  name: string
  label: string
  description: string
  is_override: boolean
  updated_at: string | null
}

export interface PromptDetail extends PromptInfo {
  default_text: string
  override_text: string | null
  effective_text: string
  variables: string[]
  forbidden_variables: string[]
  required_tokens: string[]
  warnings: string[]
}

export interface PromptPreviewResult {
  rendered: string
  warnings: string[]
  variables: string[]
}

/* ----------------------------- V1.5 Templates ---------------------------- */

export interface TemplateManifest {
  id: string
  name: string
  description: string
  schema_version: string
  source_app_version: string
  created_at: string
  tags: string[]
  builtin: boolean
}

export interface TemplateSummary {
  id: string
  name: string
  description: string
  schema_version: string
  source_app_version: string
  created_at: string
  tags: string[]
  builtin: boolean
  character_count: number
  scene_count: number
}

export interface TemplateDetail {
  manifest: TemplateManifest
  world_title: string
  world_tone: string
  character_count: number
  scene_count: number
  has_timeline: boolean
  has_lorebook: boolean
}

export interface TemplateCreateRequest {
  id: string
  name: string
  description?: string
  include_history?: boolean
  overwrite?: boolean
  tags?: string[]
}

export interface TemplateActivateRequest {
  confirm: boolean
}

/* ------------------------------ V1.5 History ----------------------------- */

export interface CommitInfo {
  sha: string
  short_sha: string
  summary: string
  operation: string
  scene_id: string | null
  day: number | null
  schema_version: string | null
  prompt_rev: string | null
  extra: Record<string, string>
  committed_at: string
}

export interface BranchInfo {
  name: string
  sha: string
  short_sha: string
  is_current: boolean
}

export interface HistoryOverview {
  commits: CommitInfo[]
  branches: BranchInfo[]
  current_branch: string | null
  dirty: boolean
  dirty_files: string[]
  git_available: boolean
}

export interface RestoreResult {
  restored_commit: string
  new_commit: string | null
  branch: string | null
}

export interface CommitDiffFile {
  path: string
  status: string
  additions: number | null
  deletions: number | null
}

export interface CommitDiffResult {
  sha: string
  files: CommitDiffFile[]
}

/* ------------------------------- V1.6 M12 -------------------------------- */

export interface ScenePreset {
  id: string
  name: string
  description: string
  mode: SceneMode
  location: string
  participant_ids: string[]
  initial_conflict: string
  override_rules: string | null
  hidden_truth: string | null
  secret_keywords: string[]
  local_state: Record<string, unknown>
  ticking_clocks: TickingClock[]
  hidden_opportunities: HiddenOpportunity[]
}

export interface CreateCharacterRequest {
  id?: string | null
  location: string
  status?: CharacterStatus
  inventory?: string[]
  immutable_core: ImmutableCore
  evolving_profile: EvolvingProfile
  progression?: Progression
  cognitive_card: CognitiveCard
  relationships?: Record<string, Relationship>
  private_memory?: string[]
  revealed_phrases?: string[]
}

export interface DeleteCharacterResponse {
  deleted: boolean
  character_id: string
  updated_characters: Character[]
}

export interface ResetWorldRequest {
  world: World
  confirm: boolean
  clear_characters?: boolean
  clear_lorebook?: boolean
  clear_presets?: boolean
}

export interface AssistWorldRequest {
  premise: string
  genre?: string | null
  tone_hint?: string | null
  faction_count?: number
}

export interface AssistWorldResponse {
  world: World
  usage?: UsageSummary | null
}

export interface AssistCharacterRequest {
  concept: string
  role_hint?: string | null
  include_relationships?: boolean
}

export interface AssistCharacterResponse {
  character: CreateCharacterRequest
  usage?: UsageSummary | null
}

export interface AssistSceneRequest {
  concept: string
  mode: SceneMode
  participant_ids: string[]
}

export interface AssistSceneResponse {
  scene: CreateSceneRequest
  usage?: UsageSummary | null
}
