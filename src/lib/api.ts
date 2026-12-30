import type { StoryOptions, StorySelection } from "./story-context";

export type Novel = {
  id: string;
  title: string;
  subtitle: string;
  description: string;
  genre: string;
  cover: string;
  target: number;
  status: string;
  archived: number;
  updated_at: string;
  word_count: number;
  chapter_count: number;
  completed_chapters: number;
  last_chapter_id: string | null;
  structure_revision: number;
};

export type Chapter = {
  id: string;
  novel_id: string;
  title: string;
  content: string;
  status: string;
  position: number;
  revision: number;
  updated_at: string;
  word_count?: number;
};

export type EntityRelationship = {
  target_type: "entity" | "chapter";
  target_id: string;
  relation: string;
  evidence: string;
};

export type WorldRuleDefinition = {
  conditions: string[];
  applicability: string;
  exceptions: string[];
  related_rule_ids: string[];
  first_chapter_id: string | null;
};
export type WorldRuleEvidenceKind = "supports" | "contradicts" | "exception";
export type WorldRuleEvidence = {
  id: string;
  entity_id: string;
  chapter_id: string;
  chapter_title: string;
  rule_revision: number;
  current_rule_revision: number;
  chapter_revision: number;
  current_chapter_revision: number;
  excerpt: string;
  quote_start: number;
  quote_end: number;
  evidence_type: WorldRuleEvidenceKind;
  note: string;
  rule_snapshot: { kind: "世界规则"; name: string; content: string; scope: string; rule: WorldRuleDefinition };
  is_stale: boolean;
  stale_reasons: ("rule_updated" | "chapter_updated")[];
  created_at: string;
};

export type Entity = {
  id: string;
  novel_id: string;
  name: string;
  kind: string;
  content: string;
  status: "草稿" | "待整理" | "待确认" | "已确认" | "已归档";
  tags: string[];
  scope: string;
  relationships: EntityRelationship[];
  notes: string;
  rule: WorldRuleDefinition | null;
  character_profile: CharacterProfile | null;
  jung: JungProfile | null;
  bazi: BaziProfile | null;
  ocean: OceanProfile | null;
  revision: number;
  rule_revision: number;
  created_at: string;
  updated_at: string;
};
export type CharacterProfile = {
  identity?: string;
  core_goal?: string;
  aliases: string[];
  appearance: string;
  age: string;
  gender: string;
  occupation: string;
  origin: string;
  family: string;
  growth: string;
  personality: string;
  role: string;
  tone: "violet" | "green" | "sand" | "rose";
  arc: string;
  external_goal: string;
  inner_conflict: string;
  core_contradiction: string;
  representative_voice: string;
  known: string;
  unknown: string;
  core_desire: string;
  fear: string;
  secret: string;
  abilities: string;
  weaknesses: string;
  ending: string;
  notes: string;
  custom_fields: Record<string, string>;
};
export type JungFunctionRecord = {
  strength: number | null;
  description?: string;
  preference?: string;
  evidence: string;
  notes?: string;
};
export type JungProfile = {
  functions: Record<"Ni" | "Ne" | "Si" | "Se" | "Ti" | "Te" | "Fi" | "Fe", JungFunctionRecord>;
  preference: string;
  notes: string;
};
export type BaziProfile = {
  birthDate: string;
  birthTime: string;
  calendar: "公历" | "农历" | "未注明";
  timeZone: string;
  pillars: Record<"year" | "month" | "day" | "hour", { stem: string; branch: string; tenGod: string }>;
  elements: Record<"木" | "火" | "土" | "金" | "水", number | null>;
  notes: string;
};
export type OceanTrait = { score: number | null; description: string; behavior: string; evidence: string; chapter_id: string | null };
export type OceanProfile = {
  openness: OceanTrait;
  conscientiousness: OceanTrait;
  extraversion: OceanTrait;
  agreeableness: OceanTrait;
  neuroticism: OceanTrait;
  notes: string;
};
export type WorldImpactSource = {
  source_type: "entity" | "character_state" | "character_knowledge" | "character_appearance" | "character_relationship" | "world_rule_evidence" | "map_object" | "chapter_text" | "story_event";
  source_id: string;
  source_field: string;
  source_revision: number;
  rule_revision?: number;
  chapter_revision?: number;
  mention_count?: number;
  source_details?: Record<string, string | number | boolean | null>;
};
export type EntityImpact = {
  entry: Entity;
  references: ({
    target_type: "entity" | "chapter" | "event";
    target_id: string;
    relation: string;
    evidence: string;
  } & WorldImpactSource & {
    direction: "incoming" | "outgoing";
    target_name: string;
    kind: string;
    is_stale?: boolean;
  })[];
  count: number;
  candidate_count?: number;
  mutates_data: false;
  map_references: (WorldImpactSource & { map_id: string; map_name: string; object_id: string; object_name: string; relation: string; evidence: string })[];
};
export type EntityVersion = {
  id: string;
  revision: number;
  created_at: string;
  snapshot: Entity;
};
export type MapPoint = { x: number; y: number };
export type MapLayer = {
  id: string;
  name: string;
  kind: "geography" | "administrative" | "political" | "cultural" | "historical" | "plot" | "custom";
  visible: boolean;
  locked: boolean;
};
export type MapBinding = {
  target_type: "entity" | "chapter";
  target_id: string;
  relation: string;
  evidence: string;
};
export type MapObject = {
  id: string;
  layer_id: string;
  kind: "polygon" | "path" | "marker" | "label";
  name: string;
  points: MapPoint[];
  path_data: string;
  x: number;
  y: number;
  fill: string;
  stroke: string;
  stroke_width: number;
  text: string;
  bindings: MapBinding[];
  notes: string;
};
export type MapBackground = { data_url: string; x: number; y: number; width: number; height: number; opacity: number };
export type MapDocument = { width: number; height: number; layers: MapLayer[]; objects: MapObject[]; background: MapBackground | null };
export type MapSummary = { id: string; novel_id: string; name: string; revision: number; created_at: string; updated_at: string; object_count: number; layer_count: number };
export type MapRecord = { id: string; novel_id: string; name: string; document: MapDocument; revision: number; created_at: string; updated_at: string };
export type NovelDetail = Novel & { chapters: Chapter[]; entities: Entity[]; chapter_volumes?: Record<string, string> };
export type StoryTimelineKind = "global" | "character" | "location" | "plotline" | "event" | "parallel";
export type StoryEventReferenceInput = {
  target_type: "entity" | "chapter";
  target_id: string;
  relation: string;
  evidence: string;
};
export type StoryEventReference = StoryEventReferenceInput & { target_name: string };
export type StoryEventRecord = {
  id: string;
  novel_id: string;
  title: string;
  description: string;
  world_time: string;
  narrative_time: string;
  author_time: string;
  narrative_mode: "linear" | "flashback" | "foreshadow" | "jump" | "parallel";
  world_time_order: number | null;
  narrative_order: number | null;
  revision: number;
  created_at: string;
  updated_at: string;
  references: StoryEventReference[];
};
export type StoryTimelineRecord = {
  id: string;
  novel_id: string;
  name: string;
  kind: StoryTimelineKind;
  scope_id: string | null;
  description: string;
  revision: number;
  created_at: string;
  updated_at: string;
  events: StoryEventRecord[];
};
export type TimelineConflict = {
  severity: "error" | "warning" | "info";
  code: string;
  message: string;
  event_ids: string[];
  chapter_ids: string[];
  timeline_ids: string[];
  evidence: string[];
  current_values: Record<string, string>;
  suggested_fields: string[];
};
export type TimelineConflictReport = {
  novel_id: string;
  generated_at: string;
  conflicts: TimelineConflict[];
  summary: { errors: number; warnings: number; infos: number; total: number };
  truncated: boolean;
};
export type PlotNodeKind = "开端" | "转折" | "冲突" | "揭示" | "高潮" | "伏笔" | "回收" | "结局" | "线索" | "自定义";
export type PlotNodeLevel = "S" | "A" | "B" | "C" | "D";
export type PlotNodeStatus = "草稿" | "计划中" | "进行中" | "已完成" | "搁置";
export type PlotEdgeKind = "普通" | "条件" | "互斥" | "平行" | "自定义";
export type PlotNodeReferenceTarget = "entity" | "chapter" | "story_event" | "timeline" | "foreshadowing";
export type PlotNodeReferenceInput = {
  target_type: PlotNodeReferenceTarget;
  target_id: string;
  relation: string;
  evidence: string;
};
export type PlotNodeReferenceRecord = PlotNodeReferenceInput & {
  id: string;
  target_name: string;
  target_kind: string;
  created_at: string;
  updated_at: string;
};
export type PlotNodeNotes = {
  author_notes: string;
  agent_notes: string;
  plot_logic: string;
  creative_intent: string;
};
export type PlotNodeRecord = Partial<PlotNodeNotes> & {
  id: string;
  novel_id: string;
  title: string;
  summary: string;
  kind: PlotNodeKind;
  level: PlotNodeLevel;
  position: { x: number; y: number };
  status: PlotNodeStatus;
  revision: number;
  created_at: string;
  updated_at: string;
  references: PlotNodeReferenceRecord[];
};
export type PlotEdgeRecord = {
  id: string;
  novel_id: string;
  source: string;
  target: string;
  source_title: string;
  target_title: string;
  kind: PlotEdgeKind;
  condition: string;
  condition_expression: PlotCondition | null;
  revision: number;
  created_at: string;
  updated_at: string;
};
export type PlotConditionField =
  | "node.status"
  | "node.kind"
  | "node.level"
  | "reference.exists"
  | "reference.target_type"
  | "reference.target_id"
  | "story_event.world_time"
  | "story_event.narrative_time";
export type PlotCondition =
  | { op: "equals" | "contains"; field: PlotConditionField; value: string | number | boolean }
  | { op: "exists"; field: PlotConditionField }
  | { op: "all" | "any"; items: PlotCondition[] }
  | { op: "not"; item: PlotCondition };
export type PlotGraphRecord = { novel_id: string; nodes: PlotNodeRecord[]; edges: PlotEdgeRecord[] };
export type PlotGraphAnalysis = {
  novel_id: string;
  node_count: number;
  edge_count: number;
  root_node_ids: string[];
  terminal_node_ids: string[];
  unreachable_node_ids: string[];
  cycle_node_ids: string[];
  conditional_edges_without_text: string[];
  invalid_condition_edge_ids: string[];
};
export type PlotConsistencyIssue = {
  code: string;
  severity: "error" | "warning" | "info";
  source_type: "node" | "edge" | "event" | "timeline" | "foreshadowing";
  source_id: string;
  message: string;
  related_type: string | null;
  related_id: string | null;
};
export type PlotConsistencyReport = {
  novel_id: string;
  issue_count: number;
  error_count: number;
  warning_count: number;
  info_count: number;
  issues: PlotConsistencyIssue[];
};
export type PlotEdgeEvaluation = {
  edge_id: string;
  source: string;
  target: string;
  has_condition: boolean;
  satisfied: boolean | null;
  reason: string;
};
export type PlotGraphEvaluationReport = {
  novel_id: string;
  evaluations: PlotEdgeEvaluation[];
};
export type ForeshadowingStatus = "open" | "partial" | "resolved" | "abandoned";
export type ForeshadowingTarget = "entity" | "story_event" | "timeline" | "plot_node" | "plot_line";
export type ForeshadowingLinkInput = {
  target_type: ForeshadowingTarget;
  target_id: string;
  relation: string;
};
export type ForeshadowingLinkRecord = ForeshadowingLinkInput & { target_name: string };
export type ForeshadowingRecord = {
  id: string;
  novel_id: string;
  title: string;
  description: string;
  setup_chapter_id: string | null;
  setup_chapter_title: string | null;
  setup_paragraph: number | null;
  surface_meaning: string;
  true_meaning: string;
  planned_resolution_chapter_id: string | null;
  planned_resolution_chapter_title: string | null;
  actual_resolution_chapter_id: string | null;
  actual_resolution_chapter_title: string | null;
  status: ForeshadowingStatus;
  importance: number;
  notes: string;
  revision: number;
  created_at: string;
  updated_at: string;
  links: ForeshadowingLinkRecord[];
  is_overdue: boolean;
  overdue_reason: string | null;
};
export type ForeshadowingInput = {
  title: string;
  description: string;
  setup_chapter_id: string | null;
  setup_paragraph: number | null;
  surface_meaning: string;
  true_meaning: string;
  planned_resolution_chapter_id: string | null;
  actual_resolution_chapter_id: string | null;
  status: ForeshadowingStatus;
  importance: number;
  notes: string;
  links: ForeshadowingLinkInput[];
};
export type ForeshadowingUpdate = ForeshadowingInput & { revision: number };
export type Note = {
  id: string;
  novel_id: string | null;
  title: string;
  content: string;
  tag: string;
  color: string;
  created_at: string;
};
export type AgentRole = "planner" | "world" | "writer" | "editor";
export type AgentTeamMember = {
  profile_id: string;
  responsibility: string;
  depends_on: string[];
  name: string;
  role: string;
  position: number;
};
export type AgentTeam = {
  id: string;
  novel_id: string;
  name: string;
  description: string;
  leader_profile_id: string | null;
  members: AgentTeamMember[];
  revision: number;
  created_at: string;
  updated_at: string;
};
export type Task = {
  id: string;
  role: string;
  position: number;
  status: string;
  output: string;
  error: string | null;
  started_at: string | null;
  finished_at: string | null;
  agent_profile?: { id: string; name: string; role: string; revision: number };
};
export type Run = {
  id: string;
  novel_id: string;
  agent_tool?: ProposalToolTarget & {
    task_id: string;
    target_revision: number;
    quote_chapters?: ProposalQuoteChapter[];
    status: "requested" | "not_executed" | "declined" | "conflict" | "unchanged" | "created";
    proposal_id?: string;
  };
  prompt: string;
  mode: "model" | "local";
  status: string;
  applied: number;
  images_requested: boolean;
  task_memory_requested: boolean;
  is_proposal_review: boolean;
  team_parallel: boolean;
  agent_team: Pick<AgentTeam, "id" | "name" | "revision" | "members" | "leader_profile_id"> | null;
  can_resume: boolean;
  resumed_from_id: string | null;
  resumed_as_id: string | null;
  created_at: string;
  updated_at: string;
  context?: RunContextPreview | null;
  tasks: Task[];
};
export type ProposalEvidence = {
  source_type: "chapter" | "entity" | "note" | "task";
  source_id: string;
  label: string;
  excerpt: string;
};
export type Proposal = {
  id: string;
  novel_id: string;
  chapter_id: string | null;
  entity_id: string | null;
  target_title: string;
  target_type: "chapter" | "character" | "world";
  task_id: string;
  agent_profile_id: string | null;
  agent_name: string;
  title: string;
  change_type: "chapter_body" | "character_content" | "world_content";
  reason: string;
  original_content: string;
  suggested_content: string;
  evidence: ProposalEvidence[];
  base_revision: number;
  current_revision: number | null;
  is_stale: boolean;
  status: "pending" | "approved" | "rejected" | "revised" | "superseded" | "cancelled";
  decision_type: string | null;
  decision_reason: string;
  accepted_content: string | null;
  reanalysis_count: number;
  reanalysis_requested_at: string | null;
  created_at: string;
  updated_at: string;
  decided_at: string | null;
};
export type ProposalSource = {
  task_id: string;
  run_id: string;
  prompt: string;
  agent_name: string;
  output_preview: string;
  finished_at: string | null;
};
export type ProposalInbox = {
  items: Pick<Proposal, "id" | "change_type" | "title" | "agent_name" | "status" | "created_at">[];
  total: number;
  pending_count: number;
};
export type ProposalDetail = Proposal & {
  chapter_title?: string;
  entity_kind?: string;
  archived?: boolean;
  category_changed?: boolean;
  current_content?: string;
  reanalysis?: {
    run_id: string;
    status: string;
    target_revision: number;
    replacement_id: string | null;
    created_at: string;
    output: string | null;
    error: string | null;
  };
};
export type ProposalCreateRequest = {
  task_id: string;
  target_revision: number;
  title: string;
  reason: string;
  suggested_content: string;
  evidence: ProposalEvidence[];
};
export type RunContextMode = "current" | "selected" | "adjacent" | "full_book";
export type ResearchDocumentSelection = { id: string; revision: number };
export type WorldMapSelection = { map_id: string; revision: number; object_ids: string[] };
export type MapLocation = { name: string } & (
  | { kind: "marker"; x: number; y: number }
  | { kind: "polygon"; bounds: { left: number; top: number; right: number; bottom: number } }
);
export type MapMaterial = { name: string; revision: number; width: number; height: number; objects: MapLocation[] };
export type MapContextPage = Omit<MapMaterial, "objects"> & {
  novel_id: string; map_id: string; total: number; offset: number; items: Array<MapLocation & { id: string }>;
};
export type ChapterVersionSelection = { id: string; chapter_id: string; revision: number };
export type ChapterVersionOption = ChapterVersionSelection & { title: string; created_at: string };
export type ChapterVersionOptions = { chapter_id: string; total: number; offset: number; items: ChapterVersionOption[] };
export type RunContextSelection = StorySelection & {
  mode: RunContextMode;
  anchor_chapter_id: string | null;
  chapter_ids: string[];
  neighbor_count: number;
  entity_ids: string[];
  decision_ids: string[];
  research_documents: ResearchDocumentSelection[];
  world_map?: WorldMapSelection | null;
  chapter_versions?: ChapterVersionSelection[];
};
export type RunTaskMemory = {
  profile_id: string;
  profile_revision: number;
  recipient_digest: string;
  content?: string;
  long_term?: { revision: number; digest: string };
} & ({ role: AgentRole; team_revision?: never } | { team_revision: number; role?: never });
export type ProposalQuoteChapter = { chapter_id: string; revision: number };
export type ProposalToolTarget =
  | { name: "create_proposal"; chapter_id: string; entity_id?: never }
  | { name: "create_character_proposal" | "create_world_proposal"; entity_id: string; chapter_id?: never };
export type RunToolRequest = ProposalToolTarget & {
  profile_id: string;
  profile_revision: number;
  team_revision?: number;
  target_revision: number;
  quote_chapters?: ProposalQuoteChapter[];
  confirmed: true;
};
export type RunCreateRequest = {
  novel_id: string;
  prompt: string;
  roles?: AgentRole[];
  agent_profile_ids: Partial<Record<AgentRole, string>>;
  context: RunContextSelection;
  expected_story_snapshot?: string;
  expected_story_recipients?: Record<string, number>;
  expected_map_snapshot?: string;
  expected_map_recipients?: Record<string, number>;
  expected_version_snapshot?: string;
  expected_version_recipients?: Record<string, number>;
  task_memories?: RunTaskMemory[];
  tool_request?: RunToolRequest;
  images: Array<{ data_url: string }>;
  team_id?: string;
  team_parallel?: boolean;
};
export type RunContextItem = {
  type: "project" | "chapter" | "chapter_version" | "entity" | "character_domain" | "decision" | "research_document" | "plot_line" | "plot_node" | "plot_edge" | "story_event" | "world_map";
  id: string;
  title: string;
  source: string;
};
export type RunContextPreview = {
  story_snapshot?: string;
  map_snapshot?: string;
  version_snapshot?: string;
  selected: RunContextItem[];
  excluded: Array<RunContextItem & { reason: string }>;
  excluded_count: number;
  excluded_capacity_count: number;
  exclusion_list_truncated: boolean;
  chars: number;
  estimated_tokens: number;
  can_run: boolean;
  selection: RunContextSelection;
};
export type RunContextOptions = {
  preview: RunContextPreview;
  available: {
    story: StoryOptions;
    map_selection?: MapMaterial;
    chapters: Array<{ id: string; title: string; position: number; status: string; selected: boolean; revision: number }>;
    entities: Array<{ id: string; name: string; kind: string; status: string; selected: boolean; revision: number }>;
  };
};
export type Settings = {
  base_url: string;
  model: string;
  api_format: "responses" | "chat_completions";
  streaming: boolean;
  has_key: boolean;
  daily_goal: number;
};
export type Stats = {
  today: number;
  goal: number;
  week: { day: string; count: number }[];
  total_words: number;
  total_chapters: number;
  streak: number;
  completed_week: number;
};
export type AuthorProfile = { nickname: string; avatar_url: string | null; revision: number };

export type Bootstrap = {
  profile: AuthorProfile;
  novels: Novel[];
  notes: Note[];
  runs: Run[];
  stats: Stats;
  settings: Settings;
};
export type Snapshot = {
  id: string;
  chapter_id: string;
  title: string;
  content: string;
  created_at: string;
};
export type ChapterVersion = Snapshot & {
  revision: number;
  status: string;
  source: "system" | "editor" | "manual" | "agent" | "restore" | "import" | "migration" | "legacy";
  summary: string;
  label: string | null;
};
export type ChapterSearchResult = {
  chapter_id: string;
  chapter_title: string;
  position: number;
  match_index: number;
  match_length: number;
  matched_title: boolean;
  snippet: string;
};
export type ChapterAssistAction =
  | "continue"
  | "expand"
  | "shorten"
  | "rewrite"
  | "style"
  | "logic"
  | "character"
  | "world"
  | "emotion"
  | "pacing"
  | "proposal";
export type ChapterAssistResult = {
  action: ChapterAssistAction;
  action_label: string;
  original: string;
  analysis: string;
  suggestion: string;
  context_sources: string[];
};

export async function api<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const response = await fetch(`/api${path}`, {
    ...options,
    headers: { "Content-Type": "application/json", ...options.headers },
    cache: "no-store",
  });
  if (!response.ok) {
    const error = await response.json().catch(() => null);
    const message =
      typeof error?.error?.message === "string"
        ? error.error.message
        : typeof error?.detail === "string"
        ? error.detail
        : response.status === 422
          ? "请检查填写内容，确保所有字段有效。"
          : "暂时无法连接服务，请稍后重试。";
    throw new Error(message);
  }
  if (response.status === 204) return undefined as T;
  return response.json();
}

export function countWords(content: string) {
  return (
    content.match(/[\u3400-\u9fff]|[A-Za-z0-9]+(?:['’-][A-Za-z0-9]+)*/g) || []
  ).length;
}

export const formatNumber = (value: number) =>
  new Intl.NumberFormat("zh-CN").format(value);
export const shortNumber = (value: number) =>
  value >= 10000 ? `${(value / 10000).toFixed(1)} 万` : formatNumber(value);
export const utcOffset = () => -new Date().getTimezoneOffset();

export const agents: {
  role: AgentRole;
  name: string;
  letter: string;
  subtitle: string;
  description: string;
  color: string;
}[] = [
  {
    role: "planner",
    name: "故事架构师",
    letter: "A",
    subtitle: "THE ARCHITECT",
    description: "编织情节，让每一处伏笔都有回响。",
    color: "violet",
  },
  {
    role: "world",
    name: "世界观守护者",
    letter: "W",
    subtitle: "THE WORLDBUILDER",
    description: "记住每条规则，守护故事的自洽。",
    color: "blue",
  },
  {
    role: "writer",
    name: "文字创作者",
    letter: "P",
    subtitle: "THE STORYTELLER",
    description: "让人物开口，让想象跃然纸上。",
    color: "sand",
  },
  {
    role: "editor",
    name: "文学审校师",
    letter: "E",
    subtitle: "THE EDITOR",
    description: "推敲字句，让好故事更进一步。",
    color: "green",
  },
];

export const statusNames: Record<string, string> = {
  queued: "等待中",
  running: "进行中",
  completed: "已完成",
  failed: "未完成",
  cancelled: "已取消",
  skipped: "已跳过",
  interrupted: "已中断",
};
