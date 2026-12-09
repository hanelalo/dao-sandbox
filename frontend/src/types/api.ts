/**
 * 与 backend/app/schemas/* 保持一致的 REST / SSE 契约。
 * 所有字段名直接对应 Pydantic 序列化结果，避免前端出现“厂商视角”。
 */

export type SceneMode = 'NORMAL' | 'DUNGEON'
export type SceneStatus = 'ACTIVE' | 'SUSPENDED' | 'SETTLED'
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
  character_rules_summary?: string | null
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

export type CharacterTier = 'protagonist' | 'major' | 'minor' | 'extra'

export type LocationKind =
  | 'continent'
  | 'region'
  | 'nation'
  | 'city'
  | 'site'
  | 'building'
  | 'realm_space'

export type FactionRelation =
  | 'allied'
  | 'friendly'
  | 'neutral'
  | 'rival'
  | 'hostile'
  | 'vassal'
  | 'suzerain'

export type ItemKind =
  | 'flame'
  | 'technique'
  | 'skill'
  | 'pill'
  | 'artifact'
  | 'material'
  | 'treasure'
  | 'other'

export interface RealmStage {
  name: string
}

export interface Realm {
  id: string
  name: string
  order: number
  stages: RealmStage[]
  breakthrough_rule?: string | null
}

export interface PowerSystem {
  name: string
  realms: Realm[]
  cross_realm_rule: string
}

export interface Location {
  id: string
  name: string
  kind: LocationKind
  parent_id: string | null
  description: string
  controlled_by: string | null
  adjacent: Record<string, number>
  danger_level: number
  tags: string[]
}

export interface FactionMember {
  character_id: string
  rank: string
  public: boolean
}

export interface FactionStrength {
  top_realm_id: string | null
  size_level: number
  summary: string
}

export type AgendaStepStatus =
  | 'pending'
  | 'in_progress'
  | 'done'
  | 'failed'
  | 'abandoned'

export interface AgendaStep {
  description: string
  status: AgendaStepStatus
}

export interface Agenda {
  long_term_goal: string
  current_plan: AgendaStep[]
  location_intent_id?: string | null
  travel_days_progress?: number
}

export interface Faction {
  id: string
  name: string
  description: string
  hq_location_id: string | null
  members: FactionMember[]
  strength: FactionStrength
  relations: Record<string, FactionRelation>
  agenda?: Agenda | string | null
  tags: string[]
}

export interface Item {
  id: string
  name: string
  kind: ItemKind
  grade?: string | null
  unique: boolean
  holder_character_id: string | null
  location_id: string | null
  public_description: string
  effects: string[]
  provenance_event_ids: string[]
}

export type Secrecy = 'secret' | 'restricted' | 'public'

export interface Persona {
  id: string
  display_name: string
  appearance?: string | null
  cover_story?: string | null
  is_true_identity: boolean
}

export interface Acquaintance {
  persona_id: string
  knows_true_identity: boolean
}

export interface ParticipantOption {
  persona_id?: string | null
  hidden_presence: boolean
  aware_character_ids: string[]
}

export interface Fact {
  id: string
  content: string
  subject_ids: string[]
  secrecy: Secrecy
  known_by: string[]
  known_by_factions: string[]
  scope_scene_id?: string | null
  keywords: string[]
  critical: boolean
  origin_event_ids: string[]
  revealed_event_ids: string[]
  identity_target_character_id?: string | null
}

export interface FactRevealProposal {
  fact_id: string
  fact_content: string
  character_ids: string[]
  reason: string
}

export interface KnownFactView {
  fact: Fact
  source: 'public' | 'direct' | 'faction'
}

export interface AcquaintanceView {
  character_id: string
  perceived_name: string
  persona_id: string
  appearance?: string | null
  cover_story?: string | null
  knows_true_identity: boolean
  true_name?: string | null
}

export interface CharacterKnowledgeResponse {
  character_id: string
  character_name: string
  known_facts: KnownFactView[]
  acquaintances: AcquaintanceView[]
}

export interface PublicizeFactResponse {
  fact: Fact
  requires_confirmation: boolean
  summary: string
  updated_characters: string[]
}

export interface CharacterPageResponse {
  items: Character[]
  total: number
  next_cursor: string | null
}

export interface Progression {
  tier: string
  realm_id?: string | null
  stage_index?: number | null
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

export type AccentColor =
  | 'gold'
  | 'jade'
  | 'cinnabar'
  | 'indigo'
  | 'amber'
  | 'plum'
  | 'slate'
  | 'teal'

export interface CharacterVisual {
  accent_color?: AccentColor | null
  seal_text?: string | null
  avatar_file?: string | null
}

export interface CharacterVisualPatch {
  accent_color?: AccentColor | null
  seal_text?: string | null
}

export interface Character {
  id: string
  tier_level?: CharacterTier
  location: string
  location_id?: string | null
  faction_ids?: string[]
  item_ids?: string[]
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
  visual?: CharacterVisual | null
  personas?: Persona[]
  acquaintances?: Record<string, Acquaintance>
  memories?: MemoryRef[]
  core_commitments?: string[]
  agenda?: Agenda | null
}

export type WorldEventKind =
  | 'scene_summary'
  | 'scene_beat'
  | 'daily'
  | 'sim_step'
  | 'divine'
  | 'breakthrough'
  | 'death'
  | 'item_transfer'
  | 'faction_change'
  | 'legacy_memory'
  | 'commitment'
  | 'summary'

export type SummaryScope = 'character' | 'arc' | 'volume'

export interface WorldEvent {
  id: string
  day: number
  kind: WorldEventKind
  summary: string
  location_id?: string | null
  participant_ids: string[]
  entity_tags: string[]
  importance: number
  visible_to?: string[] | null
  fact_ids: string[]
  source_scene_id?: string | null
  arc_id?: string | null
}

export interface MemoryRef {
  event_id: string
  note: string
  importance: number
  pinned: boolean
}

export interface SummaryNode {
  id: string
  scope: SummaryScope
  owner_character_id?: string | null
  arc_id?: string | null
  volume_id?: string | null
  day_start: number
  day_end: number
  covered_event_ids: string[]
  content: string
  event_id?: string | null
}

export interface CharacterMemoryView {
  event_id: string
  note: string
  importance: number
  pinned: boolean
  day?: number | null
  kind?: WorldEventKind | null
  summary?: string | null
  covered_by_summary_id?: string | null
}

export interface CharacterMemoriesResponse {
  character_id: string
  core_commitments: string[]
  memories: CharacterMemoryView[]
  summaries: SummaryNode[]
  pinned_count: number
  max_pinned: number
}

export interface MemoryRefPatch {
  note?: string
  importance?: number
  pinned?: boolean
}

export interface EventListResponse {
  events: WorldEvent[]
  total: number
}

export interface WorldRulesSummaryDraftResponse {
  character_rules_summary: string
  usage?: UsageSummary | null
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

export type FateDiceTier = '大成功' | '成功' | '勉强' | '失败' | '大失败'
export type RuleProposalKind = 'death' | 'item_transfer' | 'breakthrough'
export type RuleProposalStatus = 'pending' | 'approved' | 'rejected'

export interface FateDiceRoll {
  seed: number
  raw_roll: number
  modifier: number
  effective_roll: number
  tier: FateDiceTier
  summary: string
}

export interface RuleProposal {
  id: string
  kind: RuleProposalKind
  character_id?: string | null
  item_id?: string | null
  from_character_id?: string | null
  to_character_id?: string | null
  to_location_id?: string | null
  target_realm_id?: string | null
  target_stage_index?: number | null
  summary: string
  reason: string
  turn: number
  status: RuleProposalStatus
}

export interface ItemTransferDiff {
  item_id: string
  from_character_id?: string | null
  to_character_id?: string | null
  to_location_id?: string | null
  reason?: string
}

export interface LocationMoveDiff {
  character_id: string
  to_location_id: string
}

export interface RealmChangeDiff {
  character_id: string
  new_realm_id?: string | null
  stage_delta?: number
  reason?: string
}

export interface DeathDiff {
  character_id: string
  reason?: string
}

/** 裁判 Diff：场景局部状态 → 场景，角色状态/物品 → 角色，大事件 → 天下公告板。 */
export interface RefereeStateDiff {
  scene_local_state: Record<string, unknown>
  ticking_clocks: Record<string, number>
  character_updates: Record<string, CharacterStateUpdate>
  new_public_rumors: string[]
  item_transfers?: ItemTransferDiff[]
  location_moves?: LocationMoveDiff[]
  realm_changes?: RealmChangeDiff[]
  deaths?: DeathDiff[]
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
  fate_dice?: FateDiceRoll | null
  rule_warnings?: string[]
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
  previous_facts?: Fact[]
  extra_event_count?: number
}

export interface Scene {
  scene_id: string
  mode: SceneMode
  status: SceneStatus
  arc_id?: string | null
  start_day?: number | null
  end_day?: number | null
  location: string
  location_id?: string | null
  participants: string[]
  participant_options?: Record<string, ParticipantOption>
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
  pending_rule_proposals?: RuleProposal[]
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

export type ConflictHookKind =
  | 'co_location'
  | 'unique_item_contest'
  | 'hostile_factions'
  | 'commitment_due'

export interface ConflictHook {
  id: string
  kind: ConflictHookKind
  priority: number
  title: string
  location_id?: string | null
  location_name: string
  participant_ids: string[]
  initial_conflict: string
  suggested_hidden_truth?: string | null
  related_item_id?: string | null
  related_faction_ids: string[]
  related_commitment_id?: string | null
  arc_id?: string | null
  created_day: number
}

export interface FactionSimUpdate {
  faction_id: string
  faction_name: string
  summary: string
}

export interface SimStats {
  budget_max_calls: number
  estimated_calls: number
  actual_calls: number
  l0_skipped_ids: string[]
  l1_simulated_ids: string[]
  l2_faction_ids: string[]
  l3_character_ids: string[]
  degraded_character_ids: string[]
  filtered_output_count: number
  proposals_created: number
  hooks_created: number
}

export type ProposalKind =
  | 'death'
  | 'item_transfer'
  | 'breakthrough'
  | 'faction_relation'
  | 'faction_membership'
  | 'publicize_fact'
  | 'evolution'

export type ProposalStatus = 'pending' | 'accepted' | 'rejected'
export type ProposalSource = 'world_sim' | 'stage_rule' | 'settle' | 'manual'

export interface Proposal {
  id: string
  kind: ProposalKind
  title: string
  summary: string
  reason: string
  payload: Record<string, unknown>
  source: ProposalSource
  source_event_id?: string | null
  source_scene_id?: string | null
  status: ProposalStatus
  created_day: number
  resolved_day?: number | null
  resolution_note?: string | null
}

export interface ResolveProposalRequest {
  decision: 'accept' | 'reject'
  override_payload?: Record<string, unknown> | null
  resolution_note?: string | null
}

export interface ResolveProposalResponse {
  proposal: Proposal
  world?: World | null
  characters: Character[]
  factions: Faction[]
  items: Item[]
  facts: Fact[]
  event?: WorldEvent | null
}

export interface TimeskipPreviewRequest {
  days: number
  include_character_ids?: string[]
  exclude_character_ids?: string[]
  max_calls?: number | null
}

export interface TimeskipPreviewResponse {
  days: number
  blocked_reason?: string | null
  active_scene_ids: string[]
  suspended_scene_ids?: string[]
  l0_character_ids: string[]
  l1_character_ids: string[]
  l1_batches: string[][]
  l2_faction_ids: string[]
  l2_batches: string[][]
  l3_character_ids: string[]
  degraded_character_ids: string[]
  estimated_calls: number
  max_calls: number
  within_budget: boolean
}

export interface WorldSimTimeskipRequest {
  days: number
  include_character_ids?: string[]
  exclude_character_ids?: string[]
  max_calls?: number | null
}

export interface WorldSimTimeskipPayload {
  timeline_entry: TimelineEntry
  world: World
  characters: Character[]
  factions: Faction[]
  scenes: Scene[]
  triggered_clocks?: ExpiredClockNotice[]
  conflict_hooks: ConflictHook[]
  proposals: Proposal[]
  filtered_warnings: string[]
  sim_stats: SimStats
  usage?: UsageSummary | null
}

export interface SpawnExtraRequest {
  location_id: string
  faction_id?: string | null
  role_hint?: string | null
  name?: string | null
  count?: number
}

export interface SpawnExtraResponse {
  characters: Character[]
  faction?: Faction | null
}

export interface PromoteCharacterRequest {
  target_tier_level: 'minor' | 'major'
  core_obsession?: string | null
  evolving_profile?: EvolvingProfile | null
  cognitive_card?: CognitiveCard | null
  agenda?: Agenda | null
}

export interface TimelineEntry {
  id: string
  start_day: number
  end_day: number
  days_elapsed: number
  time_desc: string
  briefs: DailyBrief[]
  faction_updates?: FactionSimUpdate[]
  conflict_hooks?: ConflictHook[]
  sim_stats?: SimStats | null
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
  power_system?: PowerSystem | null
  locations?: Location[]
  factions?: Faction[]
  items?: Item[]
  facts?: Fact[]
  proposals?: Proposal[]
  volumes?: Volume[]
  commitments?: Commitment[]
  threads?: Thread[]
  migration_notes?: string[]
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
  rule_warnings?: string[]
  rule_proposals?: RuleProposal[]
  /** 本轮所有 LLM 调用的消耗；旧后端可能省略。 */
  usage?: UsageSummary | null
}

export interface ResolveRuleProposalResponse {
  proposal: RuleProposal
  scene: Scene
  characters: Character[]
  items: Item[]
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
  arc_id?: string | null
  clear_arc_id?: boolean
  location?: string
  override_rules?: string | null
  clear_override_rules?: boolean
  hidden_truth?: string | null
  clear_hidden_truth?: boolean
  secret_keywords?: string[]
  local_state?: Record<string, unknown>
  ticking_clocks?: TickingClock[]
  hidden_opportunities?: HiddenOpportunity[]
  participant_options?: Record<string, ParticipantOption>
  add_participants?: string[]
  remove_participants?: string[]
}

export interface SettlePayload {
  scene: Scene
  updated_characters: Character[]
  aftermath: AftermathOutput
  evolution_proposals: Record<string, EvolutionProposal>
  progression_proposals: Record<string, ProgressionProposal>
  fact_reveal_proposals?: FactRevealProposal[]
  thread_suggestions?: ThreadSuggestion[]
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
  arc_id?: string | null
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
  arc_id?: string | null
  location: string
  location_id?: string | null
  participants: string[]
  participant_options?: Record<string, ParticipantOption>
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
  reveal_fact_ids?: string[]
  use_fate_dice?: boolean
  fate_dice_seed?: number | null
}

export interface SettleRequest {
  trigger_evolution_ids?: string[]
}

export interface WorldPatch {
  // 后端 WorldPatch 对 meta / clock 使用完整子模型；
  // macro_state 的子字段都有默认值，因此允许局部提交（如只改传闻）。
  meta?: WorldMeta
  world_rules?: string
  character_rules_summary?: string | null
  clear_character_rules_summary?: boolean
  clock?: WorldClock
  macro_state?: Partial<MacroState>
}

export interface CharacterPatch {
  tier_level?: CharacterTier
  location?: string
  location_id?: string | null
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
  visual?: CharacterVisualPatch | null
  personas?: Persona[]
  acquaintances?: Record<string, Acquaintance>
  acquaintance_removals?: string[]
  core_commitments?: string[]
  agenda?: Agenda | null
  clear_agenda?: boolean
}

export interface WriterRenderRequest {
  scene_ids: string[]
  arc_id?: string | null
  payoff_thread_ids?: string[]
  use_arc_summary?: boolean
  pov_char_id: string
  word_count: number
  style_instruction?: string | null
  previous_chapter_id?: string | null
}

/* ------------------------------- V2.0 M23 -------------------------------- */

export type ArcStatus = 'planned' | 'active' | 'closed'
export type CommitmentStatus = 'pending' | 'fulfilled' | 'broken' | 'expired'
export type ThreadStatus = 'planted' | 'hinted' | 'paid_off' | 'dropped'

export interface Arc {
  id: string
  title: string
  status: ArcStatus
  synopsis?: string | null
  scene_ids: string[]
  summary_id?: string | null
}

export interface Volume {
  id: string
  title: string
  synopsis?: string | null
  arcs: Arc[]
  summary_id?: string | null
}

export interface Commitment {
  id: string
  title: string
  party_ids: string[]
  deadline_day: number
  warn_days_before: number
  stakes: string
  location_id?: string | null
  secrecy_fact_id?: string | null
  status: CommitmentStatus
  warned_pre_due: boolean
  created_day: number
}

export interface Thread {
  id: string
  title: string
  description?: string | null
  planted_event_id: string
  hint_event_ids: string[]
  payoff_event_id?: string | null
  arc_id?: string | null
  secrecy_fact_id?: string | null
  status: ThreadStatus
}

export interface ThreadSuggestion {
  action: 'plant' | 'hint' | 'payoff'
  thread_id?: string | null
  title: string
  reason: string
}

export interface NarrativeOverview {
  volumes: Volume[]
  commitments: Commitment[]
  threads: Thread[]
  summaries: SummaryNode[]
}

export interface ThreadMutationResponse {
  thread: Thread
  event?: WorldEvent | null
}

export interface NarrativeSummaryResponse {
  summary: SummaryNode
  event?: WorldEvent | null
  volumes: Volume[]
  usage?: UsageSummary | null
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
  tier_level?: CharacterTier
  location: string
  location_id?: string | null
  status?: CharacterStatus
  inventory?: string[]
  immutable_core: ImmutableCore
  evolving_profile: EvolvingProfile
  progression?: Progression
  cognitive_card: CognitiveCard
  relationships?: Record<string, Relationship>
  private_memory?: string[]
  revealed_phrases?: string[]
  visual?: CharacterVisualPatch | null
  personas?: Persona[]
  acquaintances?: Record<string, Acquaintance>
  agenda?: Agenda | null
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

/* ------------------------------- V2.0 M24 -------------------------------- */

export type SearchEntityKind =
  | 'character'
  | 'location'
  | 'faction'
  | 'item'
  | 'fact'
  | 'event'

export interface SearchHit {
  kind: SearchEntityKind
  id: string
  title: string
  subtitle: string
  tags: string[]
  extra: Record<string, unknown>
}

export interface WorkbenchSearchResponse {
  query: string
  total: number
  hits: SearchHit[]
}

export interface EntityReferenceItem {
  kind: string
  id: string
  title: string
  relation: string
}

export interface EntityReferencesResponse {
  kind: SearchEntityKind
  id: string
  title: string
  summary: string
  references: EntityReferenceItem[]
}

export interface RelationGraphNode {
  id: string
  name: string
  tier_level: CharacterTier
  realm_label: string
  location_id: string | null
  location_name: string
  faction_ids: string[]
  alive: boolean
  accent_color?: AccentColor | null
  seal_text?: string | null
  avatar_file?: string | null
}

export interface RelationGraphEdge {
  source: string
  target: string
  trust: number
  impression: string
  knows_true_identity: boolean
}

export interface RelationGraphResponse {
  nodes: RelationGraphNode[]
  edges: RelationGraphEdge[]
  total_matching_characters: number
  truncated: boolean
}

export interface FactionGraphNode {
  id: string
  name: string
  description: string
  size_level: number
  top_realm_name: string | null
  member_count: number
  hq_location_id: string | null
  hq_location_name: string | null
}

export interface FactionGraphEdge {
  source: string
  target: string
  relation: FactionRelation
}

export interface FactionGraphResponse {
  nodes: FactionGraphNode[]
  edges: FactionGraphEdge[]
}

export interface LocationMapNode {
  id: string
  name: string
  kind: LocationKind
  parent_id: string | null
  description: string
  danger_level: number
  controlled_by: string | null
  controlled_by_name: string | null
  adjacent: Record<string, number>
  character_ids: string[]
  character_names: string[]
  item_count: number
  tags: string[]
}

export interface LocationMapResponse {
  locations: LocationMapNode[]
}

export interface InboxHookItem {
  entry_id: string
  entry_day: number
  hook: ConflictHook
}

export interface InboxResponse {
  pending_proposals: Proposal[]
  hooks: InboxHookItem[]
}

export interface BatchResolveItem {
  proposal_id: string
  decision: 'accept' | 'reject'
  override_payload?: Record<string, unknown> | null
  resolution_note?: string | null
}

export interface BatchResolveProposalsRequest {
  items: BatchResolveItem[]
}

export interface BatchResolveFailure {
  proposal_id: string
  error: string
}

export interface BatchResolveProposalsResponse {
  resolved_ids: string[]
  failed: BatchResolveFailure[]
  proposals: Proposal[]
}

export type ImportAction = 'create' | 'reuse_existing'

export interface ImportLocationItem {
  draft_id: string
  selected: boolean
  action: ImportAction
  existing_id: string | null
  name: string
  kind: LocationKind
  parent_id: string | null
  parent_name: string | null
  controlled_by: string | null
  controlled_by_name: string | null
  adjacent: Record<string, number>
  danger_level: number
  description: string
  tags: string[]
}

export interface ImportFactionMemberItem {
  character_id: string | null
  character_name: string
  rank: string
  public: boolean
}

export interface ImportFactionItem {
  draft_id: string
  selected: boolean
  action: ImportAction
  existing_id: string | null
  name: string
  description: string
  hq_location_id: string | null
  hq_location_name: string | null
  size_level: number
  top_realm_id: string | null
  strength_summary: string
  members: ImportFactionMemberItem[]
  relations: Record<string, FactionRelation>
  tags: string[]
}

export interface ImportItemItem {
  draft_id: string
  selected: boolean
  action: ImportAction
  existing_id: string | null
  name: string
  kind: ItemKind
  grade: string | null
  unique: boolean
  holder_character_id: string | null
  holder_name: string | null
  location_id: string | null
  location_name: string | null
  public_description: string
  effects: string[]
}

export interface ImportCharacterRelItem {
  target_id: string | null
  target_name: string
  trust: number
  impression: string
}

export interface ImportCharacterItem {
  draft_id: string
  selected: boolean
  action: ImportAction
  existing_id: string | null
  name: string
  tier_level: CharacterTier
  location_id: string | null
  location_name: string
  origin: string
  core_obsession: string
  identity: string
  temperament: string
  abilities: string[]
  traits: string[]
  realm_id: string | null
  realm_name: string | null
  stage_index: number | null
  subjective_worldview: string
  current_goal: string
  relationships: ImportCharacterRelItem[]
}

export interface ImportFactItem {
  draft_id: string
  selected: boolean
  content: string
  subject_ids: string[]
  subject_names: string[]
  known_by: string[]
  known_by_names: string[]
  keywords: string[]
  critical: boolean
}

export interface ImportDraft {
  locations: ImportLocationItem[]
  factions: ImportFactionItem[]
  items: ImportItemItem[]
  characters: ImportCharacterItem[]
  facts: ImportFactItem[]
  warnings: string[]
}

export interface ImportExtractRequest {
  raw_text: string
  chunk_size?: number | null
  start_chunk_index?: number
  max_calls?: number | null
  existing_draft?: ImportDraft | null
}

export interface ImportExtractResponse {
  draft: ImportDraft
  total_chunks: number
  processed_chunks: number
  next_chunk_index: number
  completed: boolean
  calls_used: number
  budget_limit: number
  usage?: UsageSummary | null
}

export interface ImportCommitRequest {
  draft: ImportDraft
}

export interface ImportCommitResponse {
  created_locations: number
  created_factions: number
  created_items: number
  created_characters: number
  created_facts: number
  reused_count: number
  commit_sha: string | null
}

export interface TutorialDocMeta {
  id: string
  filename: string
  title: string
  group: string
  order: number
}

export interface TutorialDocDetail extends TutorialDocMeta {
  markdown: string
  prev_id: string | null
  next_id: string | null
}
