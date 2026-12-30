"use client";

import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import {
  Activity,
  AlertCircle,
  BookOpen,
  Brain,
  CalendarDays,
  Check,
  CheckCircle2,
  ChevronDown,
  Clock3,
  FileText,
  GitBranch,
  Globe2,
  Layers,
  Lightbulb,
  Map,
  MoreHorizontal,
  Network,
  RefreshCw,
  Plus,
  Search,
  Trash2,
  Shield,
  Sparkles,
  UserRound,
  Users,
} from "lucide-react";
import { GlassTabs } from "@/components/liquid-glass/glass-tabs";
import { GlassSelect } from "@/components/liquid-glass/glass-select";
import { CreateButton } from "@/components/create-button";
import { agentProfileUpdate } from "@/lib/agent-profile-draft";
import { checkedAgentAvatar, readAgentAvatar } from "@/lib/agent-avatar";
import { AgentAvatar } from "@/components/agent-avatar";
import { AgentMemoryPanel } from "@/components/agent-project-memory";
import { AgentTeamManager } from "@/components/agent-team-manager";
import { BlueprintStudio } from "@/components/blueprint-studio";
import { InsightsWorkspace } from "@/components/insights-workspace";
import { VolumePlanner } from "@/components/volume-planner";
import { AnalysisReports } from "@/components/analysis-reports";
import { ResearchWorkspace } from "@/components/research-workspace";
import { DecisionLog } from "@/components/decision-log";
import { BranchWorkspace } from "@/components/branch-workspace";
import { ProposalPin, ProposalReview } from "@/components/proposal-review";
import { ProposalEvidencePicker } from "@/components/proposal-evidence-picker";
import { MarkdownContent } from "@/components/markdown-content";
import { NovelAudit } from "@/components/novel-audit";
import { WorkflowDesigner } from "@/components/workflow-designer";
import { WorkflowRuns } from "@/components/workflow-runs";
import { CharacterProfilePanel } from "@/components/character-profile-panel";
import { WorldMapPage } from "@/components/world-map-page";
import { PlotGraphWorkspace } from "@/components/plot-graph-workspace";
import { StoryTimelineWorkspace } from "@/components/story-timeline-workspace";
import { ForeshadowingWorkspace } from "@/components/foreshadowing-workspace";
import { api, type Chapter, type Entity, type EntityVersion, type Note, type Novel, type NovelDetail, type OceanProfile, type Proposal, type ProposalEvidence, type ProposalInbox, type ProposalSource, type Run } from "@/lib/api";

export type PlanningView =
  | "characters"
  | "map"
  | "plot"
  | "studio"
  | "approvals"
  | "blueprint"
  | "research"
  | "decisions"
  | "branches"
  | "insights";

type PlanningPageProps = {
  view: PlanningView;
  initialProposalId?: string;
  onMerged?: () => void;
  navigationGuard?: React.RefObject<(() => boolean) | null>;
  novels: Novel[];
  notes?: Note[];
  novelId: string;
  novelTitle: string;
  onSelectNovel: (novelId: string) => void;
  onNotify: (message: string) => void;
};

type JungFunctionKey = "Ni" | "Ne" | "Si" | "Se" | "Ti" | "Te" | "Fi" | "Fe";
type BaziPillarKey = "year" | "month" | "day" | "hour";
type ElementKey = "木" | "火" | "土" | "金" | "水";
type OceanTraitKey = "openness" | "conscientiousness" | "extraversion" | "agreeableness" | "neuroticism";
type CharacterProfile = import("@/lib/api").CharacterProfile;

type Character = {
  id: string;
  persisted: boolean;
  revision: number;
  updatedAt: string;
  relationshipCount: number;
  name: string;
  role: string;
  tone: string;
  detail: string;
  initials: string;
  profile: CharacterProfile;
  bazi: {
    birthDate: string;
    birthTime: string;
    calendar: "公历" | "农历" | "未注明";
    timeZone: string;
    pillars: Record<BaziPillarKey, { stem: string; branch: string; tenGod: string }>;
    elements: Record<ElementKey, string>;
    notes: string;
  };
  jung: {
    functions: Record<JungFunctionKey, { strength: string; evidence: string }>;
    preference: string;
    notes: string;
  };
  ocean: {
    [Key in OceanTraitKey]: { score: string; description: string; behavior: string; evidence: string; chapter_id: string };
  } & { notes: string };
};

type AgentModelParameters = {
  temperature?: number;
  top_p?: number;
  max_output_tokens?: number;
  reasoning_effort?: "none" | "minimal" | "low" | "medium" | "high" | "xhigh";
};

type AgentCapability =
  | "read_project"
  | "read_chapters"
  | "read_characters"
  | "read_character_psychology"
  | "read_relationships"
  | "read_world"
  | "read_knowledge"
  | "read_world_map"
  | "read_versions"
  | "read_plotlines"
  | "read_story_graph"
  | "read_timeline"
  | "read_foreshadowing"
  | "read_branches"
  | "read_decisions"
  | "read_research_documents"
  | "read_images"
  | "create_proposal"
  | "create_character_proposal"
  | "create_world_proposal";

const proposalReadAccess: Partial<Record<AgentCapability, AgentCapability>> = {
  create_proposal: "read_chapters",
  create_character_proposal: "read_character_psychology",
  create_world_proposal: "read_world",
};

const agentCapabilityOptions: { id: AgentCapability; label: string; detail: string }[] = [
  { id: "read_project", label: "作品资料", detail: "标题、题材与简介" },
  { id: "read_chapters", label: "章节内容", detail: "仅限本次运行选中的章节" },
  { id: "create_proposal", label: "创建正文提案", detail: "需同时读取章节。仅写作任务可用，每轮须指定章节并确认；不授予审批或改稿权" },
  { id: "read_characters", label: "人物基础信息", detail: "人物标识与已选人物知识" },
  { id: "read_character_psychology", label: "人物档案与心理", detail: "档案、荣格八维、八字、OCEAN 与动态状态" },
  { id: "create_character_proposal", label: "创建人物简介提案", detail: "需读取人物档案与心理。世界观任务可为指定人物建议新简介，其他字段不变" },
  { id: "read_relationships", label: "人物关系", detail: "关系记录与双方认知" },
  { id: "read_world", label: "世界观与地点", detail: "仅限本次运行选中的设定" },
  { id: "create_world_proposal", label: "创建世界设定提案", detail: "需读取世界观与地点。世界观任务可为一条非人物设定建议新说明" },
  { id: "read_knowledge", label: "正式知识 · 工作流检索", detail: "仅检索本书已确认的非人物设定标题与正文摘录，不含备注或研究资料" },
  { id: "read_world_map", label: "世界地图 · 区域与地点", detail: "只读本轮勾选的区域范围和地点坐标，不含底图、隐藏图层、备注或绑定资料" },
  { id: "read_versions", label: "章节历史 · 指定旧稿", detail: "仅可读取作者本轮明确勾选的历史修订；与读取章节现稿分开授权" },
  { id: "read_story_graph", label: "剧情图与人物出场", detail: "综合权限，包含下列概览与事件权限。可读取所选线的节点与内部连线、人物出场记录，不附带人物档案" },
  { id: "read_plotlines", label: "剧情线概览", detail: "仅限协作中勾选的剧情线名称、类型和说明，不含节点与连线" },
  { id: "read_timeline", label: "时段事件", detail: "仅限协作中选定的世界时间或叙事顺序区间内事件，不含创作时间和人物出场" },
  { id: "read_foreshadowing", label: "伏笔登记（只读）", detail: "剧情报告可读取伏笔描述、真实含义及作者备注；旧档案默认不授予，关联章节正文另需章节读取权限，不允许自动回收" },
  { id: "read_branches", label: "实验分支", detail: "只分析已保存的实验稿，还需授予所含资料的读取权限" },
  { id: "read_images", label: "本次运行附带图片", detail: "协作消息中临时附加的图片" },
  { id: "read_decisions", label: "创作决策", detail: "仅限本轮手选的历史决策摘要，不含原稿与建议正文" },
  { id: "read_research_documents", label: "研究资料正文", detail: "仅限作者本轮手选的外部参考或待确认资料，只读，不含引文关联和附件，不作为正式设定" },
];

type AgentProfile = {
  id: string;
  novel_id: string | null;
  name: string;
  role: string;
  description: string;
  avatar_url: string | null;
  system_prompt: string;
  work_goal: string;
  behavior_constraints: string;
  output_format: string;
  session_memory_enabled: boolean;
  model: string | null;
  provider_id: string | null;
  model_params: AgentModelParameters;
  capabilities: AgentCapability[];
  failure_policy: "stop" | "continue" | "retry";
  enabled: boolean;
  revision: number;
  created_at: string;
  updated_at: string;
};

type AgentProviderOption = {
  id: string;
  name: string;
  model: string;
  has_api_key: boolean;
};

type AgentProfileDraft = Omit<AgentProfile, "id" | "avatar_url" | "revision" | "created_at" | "updated_at"> & {
  id?: string;
  revision?: number;
};

type CharacterStateVariable = { key: string; label: string; value_type: "text" | "number" | "boolean"; value: string };
type CharacterStateRecord = {
  location_entity_id: string | null;
  story_time: string;
  trigger_chapter_id: string | null;
  faction_entity_id: string | null;
  action: string;
  goal: string;
  mental_state: string;
  recent_event_entity_id: string | null;
  next_appearance_chapter_id: string | null;
  variables: CharacterStateVariable[];
  revision: number;
  updated_at: string | null;
};
type CharacterKnowledgeRecord = {
  id: string;
  character_id: string;
  title: string;
  description: string;
  awareness: "known" | "unknown" | "suspected";
  certainty: number;
  target_type: "entity" | "chapter" | null;
  target_id: string | null;
  source_chapter_id: string | null;
  story_time: string;
  reason: string;
  revision: number;
  created_at: string;
  updated_at: string;
};
type CharacterAppearanceRecord = {
  id: string;
  character_id: string;
  chapter_id: string | null;
  event_entity_id: string | null;
  story_time: string;
  appearance_type: "actual" | "planned";
  role_in_scene: string;
  summary: string;
  revision: number;
  created_at: string;
  updated_at: string;
};
type CharacterRelationshipRecord = {
  id: string;
  novel_id: string;
  left_character_id: string;
  right_character_id: string;
  left_name: string;
  right_name: string;
  relation_type: string;
  strength: number;
  is_public: boolean;
  left_perception: string;
  right_perception: string;
  start_story_time: string;
  end_story_time: string;
  change_reason: string;
  event_entity_id: string | null;
  status: "active" | "historical";
  revision: number;
  created_at: string;
  updated_at: string;
};
type CharacterDomainVersion = {
  id: string;
  record_id: string;
  record_type: "state" | "knowledge" | "appearance" | "relationship";
  revision: number;
  snapshot: Record<string, unknown>;
  reason: string;
  created_at: string;
};
type CharacterStateSuggestion = {
  id: string;
  character_id: string;
  run_id: string;
  base_revision: number;
  changes: Partial<CharacterStateRecord>;
  reason: string;
  evidence: string;
  status: "pending" | "accepted" | "dismissed";
  applied_revision: number | null;
  created_at: string;
  updated_at: string;
};
type CharacterWorkspaceData = {
  state: CharacterStateRecord;
  state_suggestions?: CharacterStateSuggestion[];
  knowledge: CharacterKnowledgeRecord[];
  appearances: CharacterAppearanceRecord[];
  relationships: CharacterRelationshipRecord[];
  history: CharacterDomainVersion[];
  reports: CharacterAnalysisReport[];
};
type CharacterAnalysisReport = {
  id: string;
  character_id: string | null;
  mode: "local" | "model";
  status: string;
  prompt: string;
  created_at: string;
  updated_at: string;
  tasks: { id: string; role: string; status: string; output: string; error: string | null }[];
};

const jungFunctions: { key: JungFunctionKey; name: string; description: string }[] = [
  { key: "Ni", name: "内倾直觉", description: "在内在意象中整合潜在意义与走向。" },
  { key: "Ne", name: "外倾直觉", description: "从外部线索发散联想，探索多种可能。" },
  { key: "Si", name: "内倾感觉", description: "依照记忆与细节感受当下的变化。" },
  { key: "Se", name: "外倾感觉", description: "关注眼前环境，并即时回应具体变化。" },
  { key: "Ti", name: "内倾思考", description: "以内部逻辑检验概念是否自洽。" },
  { key: "Te", name: "外倾思考", description: "借助外部标准组织任务与结果。" },
  { key: "Fi", name: "内倾情感", description: "依据个人价值判断选择与承诺。" },
  { key: "Fe", name: "外倾情感", description: "留意关系氛围与他人的情绪需要。" },
];

const baziPillars: { key: BaziPillarKey; label: string }[] = [
  { key: "year", label: "年柱" },
  { key: "month", label: "月柱" },
  { key: "day", label: "日柱" },
  { key: "hour", label: "时柱" },
];

const oceanTraits: { key: OceanTraitKey; code: string; name: string; description: string }[] = [
  { key: "openness", code: "O", name: "开放性", description: "对新经验、想象与变化的接纳方式。" },
  { key: "conscientiousness", code: "C", name: "尽责性", description: "计划、坚持与自我管理的表现。" },
  { key: "extraversion", code: "E", name: "外向性", description: "从社交互动与外部刺激中获取能量的倾向。" },
  { key: "agreeableness", code: "A", name: "宜人性", description: "合作、信任与照顾他人的倾向。" },
  { key: "neuroticism", code: "N", name: "情绪敏感度", description: "面对压力与不确定性时的情绪反应强度。" },
];

function emptyOceanProfile(): Character["ocean"] {
  return {
    openness: { score: "", description: "", behavior: "", evidence: "", chapter_id: "" },
    conscientiousness: { score: "", description: "", behavior: "", evidence: "", chapter_id: "" },
    extraversion: { score: "", description: "", behavior: "", evidence: "", chapter_id: "" },
    agreeableness: { score: "", description: "", behavior: "", evidence: "", chapter_id: "" },
    neuroticism: { score: "", description: "", behavior: "", evidence: "", chapter_id: "" },
    notes: "",
  };
}

function emptyCharacterProfile(): CharacterProfile {
  return { role: "人物", tone: "violet", aliases: [], appearance: "", age: "", gender: "", occupation: "", origin: "", family: "", growth: "", personality: "", arc: "", external_goal: "", core_desire: "", fear: "", secret: "", abilities: "", weaknesses: "", inner_conflict: "", core_contradiction: "", representative_voice: "", known: "", unknown: "", ending: "", notes: "", custom_fields: {} };
}

function createCharacter(
  id: string,
  name: string,
  role: string,
  tone: string,
  detail: string,
  initials: string,
): Character {
  return {
    id,
    persisted: false,
    revision: 1,
    updatedAt: "",
    relationshipCount: 0,
    name,
    role,
    tone,
    detail,
    initials,
    profile: { ...emptyCharacterProfile(), role, tone: tone as "violet" | "green" | "sand" | "rose" },
    bazi: {
      birthDate: "",
      birthTime: "",
      calendar: "未注明",
      timeZone: "",
      pillars: {
        year: { stem: "", branch: "", tenGod: "" },
        month: { stem: "", branch: "", tenGod: "" },
        day: { stem: "", branch: "", tenGod: "" },
        hour: { stem: "", branch: "", tenGod: "" },
      },
      elements: { 木: "", 火: "", 土: "", 金: "", 水: "" },
      notes: "",
    },
    jung: {
      functions: {
        Ni: { strength: "", evidence: "" },
        Ne: { strength: "", evidence: "" },
        Si: { strength: "", evidence: "" },
        Se: { strength: "", evidence: "" },
        Ti: { strength: "", evidence: "" },
        Te: { strength: "", evidence: "" },
        Fi: { strength: "", evidence: "" },
        Fe: { strength: "", evidence: "" },
      },
      preference: "",
      notes: "",
    },
    ocean: emptyOceanProfile(),
  };
}

function characterFromEntity(entity: Entity): Character {
  const profile = { ...emptyCharacterProfile(), ...entity.character_profile };
  const jung = entity.jung ?? {
    functions: Object.fromEntries(jungFunctions.map(({ key }) => [key, { strength: null, evidence: "" }])) as unknown as Character["jung"]["functions"],
    preference: "", notes: "",
  };
  const ocean = entity.ocean;
  return {
    id: entity.id, persisted: true, revision: entity.revision, updatedAt: entity.updated_at, relationshipCount: (entity.relationships ?? []).length, name: entity.name, role: profile.role, tone: profile.tone, profile,
    detail: entity.content, initials: entity.name.slice(0, 1) || "人",
    bazi: entity.bazi ? {
      birthDate: entity.bazi.birthDate, birthTime: entity.bazi.birthTime, calendar: entity.bazi.calendar, timeZone: entity.bazi.timeZone,
      pillars: entity.bazi.pillars, elements: Object.fromEntries((Object.keys(entity.bazi.elements) as ElementKey[]).map((key) => [key, entity.bazi!.elements[key] == null ? "" : String(entity.bazi!.elements[key])])) as Character["bazi"]["elements"], notes: entity.bazi.notes,
    } : createCharacter("default", "", "", "violet", "", "").bazi,
    jung: {
      functions: Object.fromEntries(jungFunctions.map(({ key }) => [key, {
        strength: jung.functions[key]?.strength == null ? "" : String(jung.functions[key].strength),
        evidence: jung.functions[key]?.evidence ?? "",
      }])) as Character["jung"]["functions"],
      preference: jung.preference, notes: jung.notes,
    },
    ocean: {
      ...Object.fromEntries(oceanTraits.map(({ key }) => [key, {
        score: ocean?.[key]?.score == null ? "" : String(ocean[key].score),
        description: ocean?.[key]?.description ?? "",
        behavior: ocean?.[key]?.behavior ?? "",
        evidence: ocean?.[key]?.evidence ?? "",
        chapter_id: ocean?.[key]?.chapter_id ?? "",
      }])) as Pick<Character["ocean"], OceanTraitKey>,
      notes: ocean?.notes ?? "",
    },
  };
}

function characterPayload(character: Character) {
  return {
    name: character.name, kind: "角色", content: character.detail,
    character_profile: {
      ...character.profile, role: character.role, tone: character.tone,
    },
    jung: {
      functions: Object.fromEntries(jungFunctions.map(({ key }) => [key, {
        strength: character.jung.functions[key].strength === "" ? null : Number(character.jung.functions[key].strength),
        evidence: character.jung.functions[key].evidence,
      }])),
      preference: character.jung.preference, notes: character.jung.notes,
    },
    bazi: {
      ...character.bazi,
      elements: Object.fromEntries((Object.keys(character.bazi.elements) as ElementKey[]).map((key) => [key, character.bazi.elements[key].trim() === "" ? null : Number(character.bazi.elements[key])])),
    },
    ocean: {
      ...Object.fromEntries(oceanTraits.map(({ key }) => [key, {
        score: character.ocean[key].score.trim() === "" ? null : Number(character.ocean[key].score),
        description: character.ocean[key].description,
        behavior: character.ocean[key].behavior,
        evidence: character.ocean[key].evidence,
        chapter_id: character.ocean[key].chapter_id || null,
      }])),
      notes: character.ocean.notes,
    },
  };
}

export function PlanningPage({ view, novels, notes, novelId, novelTitle, onSelectNovel, onNotify, navigationGuard, onMerged, initialProposalId }: PlanningPageProps) {
  const common = { novelTitle, onNotify };
  const localGuard = useRef<(() => boolean) | null>(null);
  const guard = navigationGuard ?? localGuard;
  let page: React.ReactNode;
  switch (view) {
    case "characters":
      page = <CharactersPage key={novelId} {...common} novelId={novelId} />;
      break;
    case "map":
      page = <WorldMapPage key={novelId} {...common} novelId={novelId} />;
      break;
    case "plot":
      page = <StoryStructurePage {...common} novelId={novelId} guard={guard} />;
      break;
    case "studio":
      page = <AgentStudioPage key={novelId} {...common} novels={novels} novelId={novelId} guard={guard} />;
      break;
    case "approvals":
      page = <ApprovalsPage key={novelId} {...common} novelId={novelId} notes={notes} guard={guard} initialProposalId={initialProposalId} />;
      break;
    case "blueprint":
      page = <BlueprintPage {...common} novelId={novelId} guard={guard} />;
      break;
    case "insights":
      page = <InsightsPage {...common} novelId={novelId} guard={guard} />;
      break;
    case "branches":
      page = <div className="planning-page">
        <PageHeading eyebrow="STORY BRANCHES · 平行世界" title="实验分支"
          description={novelId ? "为《" + novelTitle + "》试写另一种结局，对照人物命运和剧情走向。只有确认合并后才会修改正式作品。" : "选择作品后创建实验分支。"}
          prototype={false} connectedLabel={novelId ? "实验分支 · 已关联作品" : "实验分支 · 未关联作品"} />
        <BranchWorkspace novelId={novelId} onNotify={onNotify} guard={guard} onMerged={onMerged} />
      </div>;
      break;
    case "decisions":
      page = <div className="planning-page">
        <PageHeading eyebrow="DECISION LOG · 作者决定" title="创作决策记录"
          description={novelId ? "回顾《" + novelTitle + "》的设定取舍、修改原因和提案审批。新的决定保留原记录，不会改写正文。" : "选择作品后查看决策。"}
          prototype={false} connectedLabel={novelId ? "决策记录 · 已关联作品" : "决策记录 · 未关联作品"} />
        <DecisionLog novelId={novelId} onNotify={onNotify} guard={guard} />
      </div>;
      break;
    case "research":
      page = <div className="planning-page">
        <PageHeading eyebrow="RESEARCH LIBRARY · 资料与检索" title="研究资料库"
          description={novelId ? "整理《" + novelTitle + "》的资料与引文，按正式设定、待确认内容和外部参考检索本书。" : "选择作品后整理参考资料。"}
          prototype={false} connectedLabel={novelId ? "研究资料 · 已关联作品" : "研究资料 · 未关联作品"} />
        <ResearchWorkspace novelId={novelId} onNotify={onNotify} guard={guard} />
      </div>;
      break;
  }

  return (
    <div className="planning-workspace">
      <div className="planning-book-context">
        <label htmlFor="planning-book-select"><BookOpen size={14} />关联书籍</label>
        <GlassSelect label={<span className="sr-only">选择关联书籍</span>} value={novelId || null} placeholder="暂无作品" disabled={!novels.length} onValueChange={value => { if (value && value !== novelId && guard.current?.() !== false) onSelectNovel(value); }} options={novels.map((novel, index) => ({ value: novel.id, label: `${novel.title}${novel.archived ? "（已归档）" : index === 0 ? "（默认）" : ""}` }))} className="novel-glass-select planning-book-glass-select" />
        <span className="planning-book-context-note">页面内容将关联至所选作品</span>
      </div>
      {page}
    </div>
  );
}

function PageHeading({
  eyebrow,
  title,
  description,
  action,
  prototype = true,
  connectedLabel = "人物工作台 · 已连接作品",
}: {
  eyebrow: string;
  title: string;
  description: string;
  action?: React.ReactNode;
  prototype?: boolean;
  connectedLabel?: string;
}) {
  return (
    <header className="planning-heading">
      <div>
        <span className="planning-eyebrow">{eyebrow}</span>
        <h1>{title}</h1>
        <p>{description}</p>
      </div>
      <div className="planning-heading-actions">
        <span className="planning-prototype-tag">
          <span />{prototype ? "界面原型 · 示例数据" : connectedLabel}
        </span>
        {action}
      </div>
    </header>
  );
}

function Metric({ label, value, icon }: { label: string; value: string; icon: React.ReactNode }) {
  return (
    <div className="planning-metric">
      <span className="planning-metric-icon">{icon}</span>
      <span><small>{label}</small><strong>{value}</strong></span>
    </div>
  );
}

function Surface({ children, className = "" }: { children: React.ReactNode; className?: string }) {
  return <section className={`planning-surface ${className}`}>{children}</section>;
}

function CharactersPage({ novelTitle, novelId, onNotify }: Pick<PlanningPageProps, "novelTitle" | "onNotify" | "novelId">) {
  const [characters, setCharacters] = useState<Character[]>([]);
  const [chapters, setChapters] = useState<Chapter[]>([]);
  const [worldEntities, setWorldEntities] = useState<Entity[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [tab, setTab] = useState("档案");
  const [query, setQuery] = useState("");
  const [editing, setEditing] = useState(false);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [loadError, setLoadError] = useState("");
  const notifyRef = useRef(onNotify);
  const selected = characters.find((character) => character.id === selectedId) ?? characters[0];
  const visible = characters.filter((character) => `${character.name} ${character.role}`.includes(query));
  const profileCompletion = selected ? [
    selected.profile.aliases.length > 0, selected.profile.appearance, selected.profile.age,
    selected.profile.gender, selected.profile.occupation, selected.profile.origin,
    selected.profile.family, selected.profile.growth, selected.profile.personality,
    selected.profile.core_desire, selected.profile.fear, selected.profile.secret,
    selected.profile.abilities, selected.profile.weaknesses, selected.profile.ending, selected.profile.notes,
  ].filter(Boolean).length : 0;
  const missingProfileFields = selected ? Math.max(0, 16 - profileCompletion) + [selected.profile.arc, selected.profile.external_goal, selected.profile.inner_conflict, selected.profile.known, selected.profile.unknown].filter((value) => !value.trim()).length : 0;
  const lastUpdated = selected?.updatedAt ? new Date(selected.updatedAt).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "尚无保存记录";

  useEffect(() => { notifyRef.current = onNotify; }, [onNotify]);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setLoadError("");
    setCharacters([]);
    setChapters([]);
    setWorldEntities([]);
    setSelectedId("");
    void api<NovelDetail>(`/novels/${novelId}`).then((detail) => {
      if (!active) return;
      const loaded = detail.entities.filter((entity) => entity.kind === "角色").map(characterFromEntity);
      setCharacters(loaded);
      setChapters(detail.chapters);
      setWorldEntities(detail.entities);
      setSelectedId(loaded[0]?.id ?? "");
    }).catch(() => {
      if (active) {
        setLoadError("人物档案加载失败，请检查连接后重试。");
        notifyRef.current("人物档案加载失败，请稍后重试。");
      }
    }).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [novelId]);

  function updateCharacter(key: "name" | "detail", value: string) {
    setCharacters((items) => items.map((item) => item.id === selectedId ? { ...item, [key]: value } : item));
  }

  function updateProfile<Field extends keyof Character["profile"]>(field: Field, value: Character["profile"][Field]) {
    setCharacters((items) => items.map((item) => item.id === selectedId
      ? { ...item, profile: { ...item.profile, [field]: value }, ...(field === "role" || field === "tone" ? { [field]: value } : {}) }
      : item));
  }

  function updateBazi<Field extends keyof Character["bazi"]>(field: Field, value: Character["bazi"][Field]) {
    setEditing(true);
    setCharacters((items) => items.map((item) => item.id === selectedId
      ? { ...item, bazi: { ...item.bazi, [field]: value } }
      : item));
  }

  function updateBaziPillar(pillar: BaziPillarKey, field: "stem" | "branch" | "tenGod", value: string) {
    setEditing(true);
    setCharacters((items) => items.map((item) => item.id === selectedId
      ? { ...item, bazi: { ...item.bazi, pillars: { ...item.bazi.pillars, [pillar]: { ...item.bazi.pillars[pillar], [field]: value } } } }
      : item));
  }

  function updateBaziElement(element: ElementKey, value: string) {
    setEditing(true);
    setCharacters((items) => items.map((item) => item.id === selectedId
      ? { ...item, bazi: { ...item.bazi, elements: { ...item.bazi.elements, [element]: value } } }
      : item));
  }

  function updateJung<Field extends "preference" | "notes">(field: Field, value: Character["jung"][Field]) {
    setEditing(true);
    setCharacters((items) => items.map((item) => item.id === selectedId
      ? { ...item, jung: { ...item.jung, [field]: value } }
      : item));
  }

  function updateJungFunction(key: JungFunctionKey, field: "strength" | "evidence", value: string) {
    setEditing(true);
    setCharacters((items) => items.map((item) => item.id === selectedId
      ? { ...item, jung: { ...item.jung, functions: { ...item.jung.functions, [key]: { ...item.jung.functions[key], [field]: value } } } }
      : item));
  }

  function updateOceanTrait(key: OceanTraitKey, field: keyof Character["ocean"][OceanTraitKey], value: string) {
    setCharacters((items) => items.map((item) => item.id === selectedId
      ? { ...item, ocean: { ...item.ocean, [key]: { ...item.ocean[key], [field]: value } } }
      : item));
  }

  function updateOceanNotes(value: string) {
    setCharacters((items) => items.map((item) => item.id === selectedId
      ? { ...item, ocean: { ...item.ocean, notes: value } }
      : item));
  }

  function addCharacter() {
    const id = `draft-${Date.now()}`;
    setCharacters((items) => [...items, createCharacter(id, "未命名人物", "待补充身份", "violet", "为这个人物写下第一条设定。", "新")]);
    setSelectedId(id);
    setEditing(true);
  }

  async function saveCharacter() {
    if (!selected) return;
    setSaving(true);
    try {
      const saved = selected.persisted
        ? await api<Entity>(`/entities/${selected.id}`, { method: "PUT", body: JSON.stringify({ ...characterPayload(selected), revision: selected.revision }) })
        : await api<Entity>(`/novels/${novelId}/entities`, { method: "POST", body: JSON.stringify(characterPayload(selected)) });
      const next = characterFromEntity(saved);
      setCharacters((items) => items.map((item) => item.id === selected.id ? next : item));
      setSelectedId(next.id);
      setEditing(false);
      onNotify("人物档案已保存。");
    } catch (error) {
      onNotify(error instanceof Error ? error.message : "人物档案保存失败。");
    } finally { setSaving(false); }
  }

  async function restoreOcean(ocean: OceanProfile | null) {
    if (!selected?.persisted || saving || editing) return;
    setSaving(true);
    try {
      const saved = await api<Entity>("/entities/" + selected.id, {
        method: "PUT",
        body: JSON.stringify({ name: selected.name, kind: "角色", content: selected.detail, revision: selected.revision, ocean }),
      });
      setCharacters((items) => items.map((item) => item.id === saved.id ? characterFromEntity(saved) : item));
      onNotify("大五人格记录已恢复，其他人物档案保持原值。");
    } catch (error) {
      onNotify(error instanceof Error ? error.message : "大五人格恢复失败。");
    } finally { setSaving(false); }
  }

  return (
    <div className="planning-page">
      <PageHeading
        prototype={false}
        eyebrow="CHARACTER STUDIO · 人物工作台"
        title="让人物有自己的来处与去向"
        description={`《${novelTitle}》的人物档案、心理线索、状态变化与关系视图。`}
        action={<CreateButton onClick={addCharacter}>新增人物</CreateButton>}
      />
      <div className="planning-metrics">
        <Metric label="人物档案" value={`${characters.length} 位`} icon={<Users size={16} />} />
        <Metric label="已记录关系" value={`${characters.reduce((count, character) => count + character.relationshipCount, 0)} 条`} icon={<Network size={16} />} />
        <Metric label="待补档案" value={`${missingProfileFields} 项`} icon={<Activity size={16} />} />
        <Metric label="最近更新" value={lastUpdated} icon={<Clock3 size={16} />} />
      </div>
      <div className="character-layout">
        <Surface className="character-roster">
          <div className="planning-panel-title"><div><span className="planning-eyebrow">CAST</span><h2>人物名册</h2></div><button className="planning-icon-button" aria-label="更多名册选项"><MoreHorizontal size={17} /></button></div>
          <label className="planning-search"><Search size={15} /><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="搜索人物或身份" /></label>
          <div className="character-list">
            {loading ? <div className="planning-empty">正在加载《{novelTitle}》的人物档案…</div> : loadError ? <div className="planning-empty">{loadError}</div> : visible.length === 0 ? <div className="planning-empty">{characters.length ? "没有匹配的人物。" : "这本书还没有人物，新增人物即可开始记录。"}</div> : (
              <GlassTabs<string>
                aria-label="人物名册"
                orientation="vertical"
                size="sm"
                value={visible.some((character) => character.id === selectedId) ? selectedId : null}
                onValueChange={(id) => { setSelectedId(id); setEditing(false); }}
                className="character-roster-glass workbench-glass-tabs"
                highlightClassName="workbench-glass-highlight"
                options={visible.map((character) => ({
                  value: character.id,
                  "aria-label": character.name,
                  label: <span className="character-glass-option"><span className={`character-avatar avatar-${character.tone}`}>{character.initials}</span><span className="character-list-copy"><strong>{character.name}</strong><small>{character.role}</small></span><ChevronDown size={14} /></span>,
                }))}
              />
            )}
          </div>
          <div className="character-roster-foot"><span className="planning-dot" />人物档案按当前作品关联 <span>实时数据</span></div>
        </Surface>
        {selected ? <div className="character-detail-column">
          <Surface key={`character-hero-${selected.id}`} className="character-hero-card">
            <div className={`character-avatar character-avatar-large avatar-${selected.tone}`}>{selected.initials}</div>
            <div className="character-hero-copy">
              <span className="planning-eyebrow">{selected.role}</span>
              {editing ? <input className="planning-title-input" value={selected.name} onChange={(event) => updateCharacter("name", event.target.value)} aria-label="人物姓名" /> : <h2>{selected.name}</h2>}
              {editing ? <label className="character-form-field"><span>人物简介</span><textarea rows={3} value={selected.detail} onChange={(event) => updateCharacter("detail", event.target.value)} placeholder="记录人物的核心描述" /></label> : <p>{selected.detail || "尚未填写人物简介。"}</p>}
              <div className="character-tags"><span>《{novelTitle}》</span><span>{selected.persisted ? `版本 ${selected.revision}` : "未保存草稿"}</span></div>
            </div>
            <button className="planning-secondary" disabled={saving} onClick={() => editing ? void saveCharacter() : setEditing(true)}>{editing ? <><Check size={14} />{saving ? "保存中…" : "保存档案"}</> : <><UserRound size={14} />编辑档案</>}</button>
          </Surface>
          <GlassTabs<string> aria-label="人物档案分区" value={tab} onValueChange={setTab} options={[{ value: "档案", label: "档案" }, { value: "荣格八维", label: "荣格八维" }, { value: "大五人格", label: "大五人格" }, { value: "生辰八字", label: "生辰八字" }, { value: "状态", label: "状态时间线" }, { value: "认知与出场", label: "认知与出场" }, { value: "关系", label: "关系网络" }, { value: "Agent报告", label: "Agent 报告" }]} className="planning-tabs" size="sm" />
          <div key={`${selected.id}-${tab}`} className="workbench-pane-enter">
          {tab === "档案" && <CharacterProfilePanel key={selected.id} profile={selected.profile} editing={editing} onUpdate={updateProfile} />}
          {tab === "荣格八维" && (
            <JungPanel
              character={selected}
              onUpdateFunction={updateJungFunction}
              onUpdateField={updateJung}
              onRequestAnalysis={() => setTab("Agent报告")}
            />
          )}
          {tab === "大五人格" && <PsychologyPanel key={`character-ocean-${selected.id}`} character={selected} chapters={chapters} editing={editing} saving={saving} onUpdateTrait={updateOceanTrait} onUpdateNotes={updateOceanNotes} onRestore={restoreOcean} />}
          {tab === "生辰八字" && (
            <BaziPanel
              character={selected}
              onUpdateField={updateBazi}
              onUpdatePillar={updateBaziPillar}
              onUpdateElement={updateBaziElement}
            />
          )}
          {tab === "状态" && <CharacterTimeline key={selected.id} characterId={selected.id} enabled={selected.persisted} chapters={chapters} entities={worldEntities} onNotify={onNotify} />}
          {tab === "认知与出场" && <CharacterKnowledgePanel key={selected.id} characterId={selected.id} enabled={selected.persisted} chapters={chapters} entities={worldEntities} onNotify={onNotify} />}
          {tab === "关系" && <RelationshipPanel key={selected.id} novelId={novelId} characterId={selected.id} selectedName={selected.name} characters={characters} entities={worldEntities} enabled={selected.persisted} onNotify={onNotify} />}
          {tab === "Agent报告" && <CharacterReportsPanel key={selected.id} characterId={selected.id} enabled={selected.persisted} onNotify={onNotify} />}
          </div>
        </div> : <Surface className="planning-empty character-empty-state">{loading ? "正在载入人物工作台…" : loadError || "还没有人物档案。新增人物后即可填写档案、荣格八维与生辰八字。"}</Surface>}
      </div>
    </div>
  );
}

function JungPanel({
  character,
  onUpdateFunction,
  onUpdateField,
  onRequestAnalysis,
}: {
  character: Character;
  onUpdateFunction: (key: JungFunctionKey, field: "strength" | "evidence", value: string) => void;
  onUpdateField: <Field extends "preference" | "notes">(field: Field, value: Character["jung"][Field]) => void;
  onRequestAnalysis: () => void;
}) {
  return (
    <div className="character-model-page">
      <Surface className="jung-intro">
        <div className="planning-panel-title">
          <div><span className="planning-eyebrow">COGNITIVE FUNCTIONS</span><h3>荣格八种认知功能</h3></div>
          <Brain size={17} />
        </div>
        <p>记录人物在故事中的认知倾向与行为线索。强度仅是创作参考，由作者填写，不代表客观心理测量。</p>
      </Surface>
      <div className="jung-function-grid">
        {jungFunctions.map(({ key, name, description }) => {
          const strength = character.jung.functions[key].strength;
          const width = Math.max(0, Math.min(100, Number(strength) || 0));
          return (
            <Surface className="jung-function-card" key={key}>
              <div className="jung-function-heading">
                <span className={`jung-function-code code-${key.toLowerCase()}`}>{key}</span>
                <span><strong>{name}</strong><small>{description}</small></span>
              </div>
              <label className="character-form-field jung-strength-field">
                <span>创作强度</span>
                <span className="jung-strength-input"><input type="number" min="0" max="100" step="1" inputMode="numeric" aria-label={`${key} ${name}创作强度`} placeholder="未填写" value={strength} onChange={(event) => onUpdateFunction(key, "strength", event.target.value)} /><small>/ 100</small></span>
              </label>
              <div className="planning-progress jung-strength-bar"><span style={{ width: `${width}%` }} /></div>
              <label className="character-form-field">
                <span>行为证据</span>
                <textarea aria-label={`${key} ${name}行为证据`} rows={2} placeholder="记录关联情节、对白或动作" value={character.jung.functions[key].evidence} onChange={(event) => onUpdateFunction(key, "evidence", event.target.value)} />
              </label>
            </Surface>
          );
        })}
      </div>
      <div className="jung-notes-grid">
        <Surface>
          <div className="planning-panel-title"><div><span className="planning-eyebrow">AUTHOR MODEL</span><h3>认知偏好与作者备注</h3></div><FileText size={17} /></div>
          <label className="character-form-field"><span>认知偏好</span><input value={character.jung.preference} onChange={(event) => onUpdateField("preference", event.target.value)} placeholder="例如：倾向先观察整体走向，再核对具体细节" /></label>
          <label className="character-form-field"><span>作者备注</span><textarea rows={3} value={character.jung.notes} onChange={(event) => onUpdateField("notes", event.target.value)} placeholder="记录人物塑造假设与后续调整方向" /></label>
        </Surface>
        <Surface className="jung-agent-panel">
          <div className="planning-panel-title"><div><span className="planning-eyebrow">AGENT REVIEW</span><h3>文本分析建议</h3></div><Sparkles size={17} /></div>
          <p>可根据人物对白与行为线索提出八维分析建议，结果需由作者确认后再采用。</p>
          <button className="planning-secondary" onClick={onRequestAnalysis}><Sparkles size={14} />请求 Agent 分析</button>
          <small>分析、版本记录与提案审批将在后续阶段接入。</small>
        </Surface>
      </div>
    </div>
  );
}

function BaziPanel({ character, onUpdateField, onUpdatePillar, onUpdateElement }: {
  character: Character;
  onUpdateField: <Field extends keyof Character["bazi"]>(field: Field, value: Character["bazi"][Field]) => void;
  onUpdatePillar: (pillar: BaziPillarKey, field: "stem" | "branch" | "tenGod", value: string) => void;
  onUpdateElement: (element: ElementKey, value: string) => void;
}) {
  return (
    <div className="character-model-page bazi-page">
      <div className="bazi-notice"><AlertCircle size={16} /><span>传统文化创作资料，与心理模型分开保存。当前原型不自动换算历法或排盘，请按设定手动填写并核对。</span></div>
      <Surface>
        <div className="planning-panel-title"><div><span className="planning-eyebrow">BIRTH DETAILS</span><h3>出生信息</h3></div><CalendarDays size={17} /></div>
        <div className="character-field-grid">
          <label className="character-form-field"><span>出生日期</span><input type="date" value={character.bazi.birthDate} onChange={(event) => onUpdateField("birthDate", event.target.value)} /></label>
          <label className="character-form-field"><span>出生时间</span><input type="time" value={character.bazi.birthTime} onChange={(event) => onUpdateField("birthTime", event.target.value)} /></label>
          <GlassSelect label="历法" value={character.bazi.calendar} onValueChange={value => value && onUpdateField("calendar", value as Character["bazi"]["calendar"])} options={["未注明", "公历", "农历"].map(value => ({ value, label: value }))} className="novel-glass-select character-form-field" />
          <label className="character-form-field"><span>时区</span><input value={character.bazi.timeZone} onChange={(event) => onUpdateField("timeZone", event.target.value)} placeholder="例如 Asia/Shanghai 或 UTC+08:00" /></label>
        </div>
      </Surface>
      <Surface>
        <div className="planning-panel-title"><div><span className="planning-eyebrow">FOUR PILLARS</span><h3>四柱与十神</h3></div><span className="planning-chip">作者手动录入</span></div>
        <div className="bazi-pillar-list">
          <div className="bazi-pillar-head"><span>柱位</span><span>天干</span><span>地支</span><span>十神</span></div>
          {baziPillars.map(({ key, label }) => (
            <div className="bazi-pillar-row" key={key}>
              <strong>{label}</strong>
              <input maxLength={1} aria-label={`${label}天干`} value={character.bazi.pillars[key].stem} onChange={(event) => onUpdatePillar(key, "stem", event.target.value)} placeholder="—" />
              <input maxLength={1} aria-label={`${label}地支`} value={character.bazi.pillars[key].branch} onChange={(event) => onUpdatePillar(key, "branch", event.target.value)} placeholder="—" />
              <input aria-label={`${label}十神`} value={character.bazi.pillars[key].tenGod} onChange={(event) => onUpdatePillar(key, "tenGod", event.target.value)} placeholder="待填写" />
            </div>
          ))}
        </div>
      </Surface>
      <div className="bazi-bottom-grid">
        <Surface>
          <div className="planning-panel-title"><div><span className="planning-eyebrow">FIVE ELEMENTS</span><h3>五行记录</h3></div><Globe2 size={17} /></div>
          <div className="bazi-elements-grid">
            {(Object.keys(character.bazi.elements) as ElementKey[]).map((element) => (
              <label className={`bazi-element-field element-${element}`} key={element}><span>{element}</span><input type="number" min="0" step="1" inputMode="numeric" aria-label={`${element}元素记录`} value={character.bazi.elements[element]} onChange={(event) => onUpdateElement(element, event.target.value)} placeholder="—" /></label>
            ))}
          </div>
          <small className="character-field-hint">按作者设定记录，不会从出生日期自动推算。</small>
        </Surface>
        <Surface>
          <div className="planning-panel-title"><div><span className="planning-eyebrow">AUTHOR NOTES</span><h3>命理设定备注</h3></div><FileText size={17} /></div>
          <label className="character-form-field"><span>备注</span><textarea rows={4} value={character.bazi.notes} onChange={(event) => onUpdateField("notes", event.target.value)} placeholder="补充排盘来源、设定依据或故事中的表现" /></label>
        </Surface>
      </div>
    </div>
  );
}

function PsychologyPanel({ character, chapters, editing, saving, onUpdateTrait, onUpdateNotes, onRestore }: {
  character: Character;
  chapters: Chapter[];
  editing: boolean;
  saving: boolean;
  onUpdateTrait: (key: OceanTraitKey, field: keyof Character["ocean"][OceanTraitKey], value: string) => void;
  onUpdateNotes: (value: string) => void;
  onRestore: (ocean: OceanProfile | null) => Promise<void>;
}) {
  const [history, setHistory] = useState<EntityVersion[]>([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState("");
  const [historyRefresh, setHistoryRefresh] = useState(0);

  useEffect(() => {
    if (!character.persisted) return;
    let active = true;
    setHistoryLoading(true);
    setHistoryError("");
    void api<EntityVersion[]>("/entities/" + character.id + "/versions").then((versions) => {
      if (active) setHistory(versions);
    }).catch(() => {
      if (active) setHistoryError("历史记录加载失败，请重试。");
    }).finally(() => { if (active) setHistoryLoading(false); });
    return () => { active = false; };
  }, [character.id, character.persisted, character.revision, historyRefresh]);

  return <div className="character-model-page ocean-page">
    <Surface>
      <div className="planning-panel-title"><div><span className="planning-eyebrow">OCEAN · PERSONALITY EVIDENCE</span><h3>大五人格 · 文本观察</h3></div><Brain size={17} /></div>
      <p className="planning-footnote">记录人物相对稳定的人格倾向、行为表现和文本证据。数值仅作创作参考，不构成心理测量或诊断。</p>
    </Surface>
    <div className="jung-function-grid">{oceanTraits.map((trait) => {
        const record = character.ocean[trait.key];
        const score = record.score === "" ? null : Number(record.score);
        const evidenceChapter = chapters.find((chapter) => chapter.id === record.chapter_id);
        return <Surface className="jung-function-card ocean-trait" key={trait.key}>
          <div className="trait-label"><strong>{trait.code} · {trait.name}</strong><span>{score == null ? "未记录" : String(score) + " / 100"}</span></div>
          <small className="character-field-hint">{trait.description}</small>
          <div className="planning-progress"><span style={{ width: String(Math.max(0, Math.min(100, score ?? 0))) + "%" }} /></div>
          {editing ? <>
            <label className="character-form-field"><span>创作观察值（0–100）</span><input aria-label={trait.name + "观察值"} type="number" min="0" max="100" step="1" value={record.score} onChange={(event) => onUpdateTrait(trait.key, "score", event.target.value)} placeholder="暂不评分" /></label>
            <label className="character-form-field"><span>人物特征描述</span><textarea aria-label={trait.name + "描述"} rows={2} maxLength={1000} value={record.description} onChange={(event) => onUpdateTrait(trait.key, "description", event.target.value)} placeholder="这个维度如何塑造人物" /></label>
            <label className="character-form-field"><span>行为表现</span><textarea aria-label={trait.name + "行为表现"} rows={2} maxLength={2000} value={record.behavior} onChange={(event) => onUpdateTrait(trait.key, "behavior", event.target.value)} placeholder="人物通常会怎样行动" /></label>
            <label className="character-form-field"><span>具体证据</span><textarea aria-label={trait.name + "证据"} rows={2} maxLength={2000} value={record.evidence} onChange={(event) => onUpdateTrait(trait.key, "evidence", event.target.value)} placeholder="记录具体对白、动作或情节" /></label>
            <GlassSelect label={trait.name + "关联章节"} value={record.chapter_id || null} placeholder="暂不关联" onValueChange={value => onUpdateTrait(trait.key, "chapter_id", value || "")} options={chapters.map(chapter => ({ value: chapter.id, label: chapter.title }))} className="novel-glass-select character-form-field" />
          </> : <>
            <div className="character-profile-fields">
              <label className="character-form-field"><span>人物特征描述</span><p>{record.description || "尚未记录"}</p></label>
              <label className="character-form-field"><span>行为表现</span><p>{record.behavior || "尚未记录"}</p></label>
              <label className="character-form-field"><span>具体证据</span><p>{record.evidence || "尚未记录"}</p></label>
              {evidenceChapter && <small className="character-field-hint">关联章节：{evidenceChapter.title}</small>}
            </div>
          </>}
        </Surface>;
      })}</div>
    <Surface>
      {editing ? <label className="character-form-field"><span>作者备注</span><textarea rows={3} maxLength={6000} value={character.ocean.notes} onChange={(event) => onUpdateNotes(event.target.value)} placeholder="记录评估依据、人物阶段或后续调整" /></label> : character.ocean.notes && <p className="planning-footnote">作者备注：{character.ocean.notes}</p>}
      <div className="planning-panel-title"><div><span className="planning-eyebrow">OBSERVATION HISTORY</span><h3>人格观察历史</h3></div><Clock3 size={17} /></div>
      {historyLoading ? <p className="planning-footnote">正在载入记录…</p> : historyError ? <div className="planning-footnote" role="alert">{historyError} <button className="planning-text-button" onClick={() => setHistoryRefresh((value) => value + 1)}>重新加载</button></div> : history.length ? history.map((version) => <details className="ocean-history-entry" key={version.id}>
        <summary>版本 {version.revision} · {new Date(version.created_at).toLocaleString()}</summary>
        <div className="ocean-history-values">{oceanTraits.map((trait) => {
          const record = version.snapshot.ocean?.[trait.key];
          return <div key={trait.key}><strong>{trait.name}：{record?.score == null ? "未记录" : record.score}</strong><p>{record?.evidence || "暂无行为证据"}</p></div>;
        })}</div>
        <button className="planning-secondary" disabled={editing || saving} onClick={() => void onRestore(version.snapshot.ocean ?? null)}>恢复此人格记录</button>
      </details>) : <p className="planning-footnote">尚无历史记录。修改并保存后，将保留此前的观察版本。</p>}
      <p className="planning-footnote">点击上方“编辑档案”后可修改并保存。历史恢复仅更新大五人格。</p>
    </Surface>
  </div>;
}

function useCharacterWorkspace(characterId: string, enabled: boolean) {
  const [workspace, setWorkspace] = useState<CharacterWorkspaceData | null>(null);
  const [loadError, setLoadError] = useState("");
  const reload = useCallback(async () => {
    const result = await api<CharacterWorkspaceData>(`/characters/${characterId}/workspace`);
    setWorkspace(result);
    setLoadError("");
    return result;
  }, [characterId]);
  useEffect(() => {
    let active = true;
    setWorkspace(null);
    setLoadError("");
    if (enabled) void api<CharacterWorkspaceData>(`/characters/${characterId}/workspace`).then((result) => {
      if (active) setWorkspace(result);
    }).catch((error: unknown) => {
      if (active) setLoadError(error instanceof Error ? error.message : "人物领域数据加载失败。");
    });
    return () => { active = false; };
  }, [characterId, enabled]);
  return { workspace, loadError, reload };
}

const characterKnowledgeLabels = { known: "已知", unknown: "未知", suspected: "怀疑" } as const;

function CharacterFieldSelect({ label, value, options, onChange, disabled = false }: {
  label: string; value: string; options: { value: string; label: string }[]; onChange: (value: string) => void; disabled?: boolean;
}) {
  return <GlassSelect label={label} value={value} onValueChange={(next) => onChange(next ?? "")} options={options} disabled={disabled} density="compact" className="novel-glass-select character-compact-select" />;
}

function CharacterTimeline({ characterId, enabled, chapters, entities, onNotify }: {
  characterId: string; enabled: boolean; chapters: Chapter[]; entities: Entity[]; onNotify: (message: string) => void;
}) {
  const { workspace, loadError, reload } = useCharacterWorkspace(characterId, enabled);
  const [draft, setDraft] = useState<CharacterStateRecord | null>(null);
  const [stateReason, setStateReason] = useState("");
  const [saving, setSaving] = useState(false);
  const [suggestionBusyId, setSuggestionBusyId] = useState<string | null>(null);
  const [suggestionError, setSuggestionError] = useState("");
  const [showAllHistory, setShowAllHistory] = useState(false);
  useEffect(() => { if (workspace) setDraft(workspace.state); }, [workspace]);
  const chapterName = (id: string | null) => chapters.find((chapter) => chapter.id === id)?.title ?? "尚未关联";
  const stateHistory = workspace?.history.filter((item) => item.record_type === "state") ?? [];
  const pendingSuggestions = workspace?.state_suggestions?.filter((item) => item.status === "pending") ?? [];
  const dirty = Boolean(draft && workspace && (JSON.stringify(draft) !== JSON.stringify(workspace.state) || stateReason.trim()));
  const invalidVariables = draft?.variables.some((variable) => !variable.label.trim() || (variable.value_type === "number" && (!variable.value.trim() || !Number.isFinite(Number(variable.value)))));
  function updateVariable(index: number, changes: Partial<CharacterStateVariable>) {
    setDraft((current) => current ? { ...current, variables: current.variables.map((variable, variableIndex) => variableIndex === index ? { ...variable, ...changes } : variable) } : current);
  }
  async function saveState() {
    if (!draft) return;
    setSaving(true);
    try {
      await api<CharacterStateRecord>(`/characters/${characterId}/state`, { method: "PUT", body: JSON.stringify({ location_entity_id: draft.location_entity_id, story_time: draft.story_time, trigger_chapter_id: draft.trigger_chapter_id, faction_entity_id: draft.faction_entity_id, action: draft.action, goal: draft.goal, mental_state: draft.mental_state, recent_event_entity_id: draft.recent_event_entity_id, next_appearance_chapter_id: draft.next_appearance_chapter_id, variables: draft.variables, revision: draft.revision, reason: stateReason }) });
      await reload();
      setStateReason("");
      onNotify("人物当前状态与时间线已保存。");
    } catch (error) { onNotify(error instanceof Error ? error.message : "人物状态保存失败。"); } finally { setSaving(false); }
  }
  async function restoreState(version: CharacterDomainVersion) {
    if (!workspace || saving) return;
    setSaving(true);
    try {
      await api(`/characters/${characterId}/history/${version.id}/restore`, { method: "POST", body: JSON.stringify({ revision: workspace.state.revision }) });
      await reload();
      onNotify(`已恢复人物状态第 ${version.revision} 版。`);
    } catch (error) { onNotify(error instanceof Error ? error.message : "人物状态恢复失败。"); } finally { setSaving(false); }
  }
  async function updateSuggestion(suggestion: CharacterStateSuggestion, action: "accept" | "dismiss") {
    if (suggestionBusyId) return;
    setSuggestionBusyId(suggestion.id);
    setSuggestionError("");
    try {
      await api(`/characters/${characterId}/state-suggestions/${suggestion.id}/${action}`, { method: "POST" });
      await reload();
    } catch (error) {
      setSuggestionError(error instanceof Error ? error.message : "状态建议处理失败，请重试。");
    } finally {
      setSuggestionBusyId(null);
    }
  }
  if (!enabled || !workspace || !draft) return <Surface className="character-state-loading"><p className="planning-empty">{!enabled ? "保存人物档案后，即可记录状态与章节时间线。" : loadError || "正在加载人物状态…"}</p></Surface>;
  const links = [
    { field: "location_entity_id" as const, label: "所在地点", icon: Map, options: entities.filter((entity) => ["地点", "区域", "城市", "国家"].includes(entity.kind)).map((entity) => ({ value: entity.id, label: entity.name })) },
    { field: "faction_entity_id" as const, label: "所属阵营", icon: Shield, options: entities.filter((entity) => ["阵营", "组织"].includes(entity.kind)).map((entity) => ({ value: entity.id, label: entity.name })) },
    { field: "recent_event_entity_id" as const, label: "最近事件", icon: Activity, options: entities.filter((entity) => ["事件", "剧情节点"].includes(entity.kind)).map((entity) => ({ value: entity.id, label: entity.name })) },
    { field: "next_appearance_chapter_id" as const, label: "预计出场", icon: CalendarDays, options: chapters.map((chapter) => ({ value: chapter.id, label: chapter.title })) },
  ];
  return <div className="character-state-workspace">
    <Surface className="character-state-editor">
      <div className="planning-panel-title">
        <div><span className="planning-eyebrow">CURRENT STATE</span><h3>当前剧情状态</h3></div>
        <div className="character-state-save-actions">
          <span className={`character-state-save-status${dirty ? " is-dirty" : ""}`} role="status">{saving ? "正在保存" : dirty ? "有未保存更改" : workspace.state.revision ? `已保存 · v${workspace.state.revision}` : "尚未记录"}</span>
          {dirty && <button className="planning-secondary" disabled={saving} onClick={() => { setDraft(workspace.state); setStateReason(""); }}>撤销更改</button>}
          <CreateButton size="sm" icon={<Check size={13} />} disabled={saving || !dirty || invalidVariables} onClick={() => void saveState()}>{saving ? "保存中…" : "保存状态"}</CreateButton>
        </div>
      </div>
      <fieldset className="character-state-fields" disabled={saving}>
        <div className="character-state-links">{links.map(({ field, label, icon: Icon, options }) => <div className="character-state-link" data-empty={!draft[field] || undefined} key={field}>
          <span className="character-state-link-icon"><Icon size={13} /></span>
          <CharacterFieldSelect label={label} value={draft[field] ?? ""} disabled={saving} onChange={(value) => setDraft({ ...draft, [field]: value || null })} options={[{ value: "", label: "尚未关联" }, ...options]} />
        </div>)}</div>
        <div className="character-state-form">
          <label className="character-form-field"><span>故事时间</span><input maxLength={120} value={draft.story_time} onChange={(event) => setDraft({ ...draft, story_time: event.target.value })} placeholder="例如：入夜后，抵达旧港" /></label>
          <CharacterFieldSelect label="触发章节" value={draft.trigger_chapter_id ?? ""} disabled={saving} onChange={(value) => setDraft({ ...draft, trigger_chapter_id: value || null })} options={[{ value: "", label: "未关联章节" }, ...chapters.map((chapter) => ({ value: chapter.id, label: chapter.title }))]} />
          <label className="character-form-field"><span>当前行动</span><input maxLength={1000} value={draft.action} onChange={(event) => setDraft({ ...draft, action: event.target.value })} placeholder="人物眼下正在做什么" /></label>
          <label className="character-form-field"><span>当前目标</span><input maxLength={1000} value={draft.goal} onChange={(event) => setDraft({ ...draft, goal: event.target.value })} placeholder="此刻想实现的事情" /></label>
          <label className="character-form-field"><span>当前心理状态</span><textarea maxLength={2000} rows={2} value={draft.mental_state} onChange={(event) => setDraft({ ...draft, mental_state: event.target.value })} placeholder="描述短期情绪和心理变化" /></label>
          <label className="character-form-field"><span>状态变化原因</span><textarea rows={2} maxLength={1000} value={stateReason} onChange={(event) => setStateReason(event.target.value)} placeholder="本次变化的原因或剧情依据" /></label>
        </div>
      </fieldset>
    </Surface>
    {pendingSuggestions.length > 0 && <Surface className="character-state-suggestions" aria-label="待确认的状态建议">
      <div className="planning-panel-title"><div><span className="planning-eyebrow">AGENT STATE SUGGESTIONS</span><h3>待确认状态建议 <small>{pendingSuggestions.length}</small></h3></div></div>
      <div className="character-state-suggestion-list">{pendingSuggestions.map((suggestion) => {
        const stale = suggestion.base_revision !== workspace.state.revision;
        const fields: { key: keyof CharacterStateRecord; label: string }[] = [
          { key: "location_entity_id", label: "所在地点" }, { key: "story_time", label: "故事时间" },
          { key: "trigger_chapter_id", label: "触发章节" }, { key: "faction_entity_id", label: "所属阵营" },
          { key: "action", label: "当前行动" }, { key: "goal", label: "当前目标" },
          { key: "mental_state", label: "当前心理状态" }, { key: "recent_event_entity_id", label: "最近事件" },
          { key: "next_appearance_chapter_id", label: "预计出场" }, { key: "variables", label: "自定义状态" },
        ];
        const changedFields = fields.filter(({ key }) => Object.prototype.hasOwnProperty.call(suggestion.changes, key));
        const describeValue = (key: keyof CharacterStateRecord, value: unknown) => {
          if (value === null || value === "") return "清空";
          if (key === "location_entity_id" || key === "faction_entity_id" || key === "recent_event_entity_id") return entities.find((entity) => entity.id === value)?.name ?? String(value);
          if (key === "trigger_chapter_id" || key === "next_appearance_chapter_id") return chapters.find((chapter) => chapter.id === value)?.title ?? String(value);
          if (key === "variables") return Array.isArray(value) ? value.map((item) => `${item.label}: ${item.value}`).join("；") || "清空" : String(value);
          return String(value);
        };
        return <article className="character-state-suggestion-card" key={suggestion.id}>
          <header><div><strong>状态建议</strong><span className={`character-state-suggestion-badge${stale ? " is-stale" : ""}`}>{stale ? `基于 v${suggestion.base_revision} · 当前 v${workspace.state.revision}` : `基于当前 v${suggestion.base_revision}`}</span></div>
            <time dateTime={suggestion.created_at}>{new Date(suggestion.created_at).toLocaleString("zh-CN", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" })}</time></header>
          {stale && <p className="character-state-suggestion-stale" role="status">人物状态已在建议生成后更新，请核对内容再决定是否采纳。</p>}
          <dl className="character-state-suggestion-changes">{changedFields.length ? changedFields.map(({ key, label }) => <div key={key}><dt>{label}</dt><dd>{describeValue(key, suggestion.changes[key])}</dd></div>) : <div><dt>建议内容</dt><dd>没有可显示的状态字段变更</dd></div>}</dl>
          {suggestion.reason && <p className="character-state-suggestion-copy"><strong>建议原因</strong>{suggestion.reason}</p>}
          {suggestion.evidence && <p className="character-state-suggestion-copy"><strong>剧情依据</strong>{suggestion.evidence}</p>}
          <div className="character-state-suggestion-actions"><button className="planning-secondary" disabled={Boolean(suggestionBusyId)} onClick={() => void updateSuggestion(suggestion, "dismiss")}>{suggestionBusyId === suggestion.id ? "处理中…" : "忽略"}</button><CreateButton size="sm" disabled={Boolean(suggestionBusyId)} onClick={() => void updateSuggestion(suggestion, "accept")}>{suggestionBusyId === suggestion.id ? "处理中…" : "采纳建议"}</CreateButton></div>
        </article>;
      })}</div>
      {suggestionError && <p className="character-state-suggestion-error" role="alert">{suggestionError}</p>}
    </Surface>}
    <div className="character-state-support">
      <Surface className="character-state-variables">
        <div className="planning-panel-title">
          <div><span className="planning-eyebrow">VARIABLES</span><h3>自定义动态状态 <small>{draft.variables.length}</small></h3></div>
          <CreateButton size="sm" icon={<Plus size={13} />} disabled={saving || draft.variables.length >= 100} onClick={() => setDraft({ ...draft, variables: [...draft.variables, { key: "state_" + crypto.randomUUID().slice(0, 12), label: "新状态", value_type: "text", value: "" }] })}>新增状态</CreateButton>
        </div>
        {draft.variables.length ? <div className="character-variable-list">{draft.variables.map((variable, index) => <div className="character-variable-row" key={variable.key}>
          <label className="character-form-field"><span>状态名称</span><input aria-label={`状态 ${index + 1} 名称`} disabled={saving} maxLength={60} value={variable.label} onChange={(event) => updateVariable(index, { label: event.target.value })} placeholder="例如：疲惫程度" /></label>
          <CharacterFieldSelect label="类型" value={variable.value_type} disabled={saving} onChange={(value) => {
            const valueType = value as CharacterStateVariable["value_type"];
            const nextValue = valueType === "boolean" && !["true", "false"].includes(variable.value) ? "false" : valueType === "number" && (!variable.value.trim() || !Number.isFinite(Number(variable.value))) ? "0" : variable.value;
            updateVariable(index, { value_type: valueType, value: nextValue });
          }} options={[{ value: "text", label: "文本" }, { value: "number", label: "数值" }, { value: "boolean", label: "是 / 否" }]} />
          {variable.value_type === "boolean"
            ? <CharacterFieldSelect label="当前值" value={variable.value} disabled={saving} onChange={(value) => updateVariable(index, { value })} options={[{ value: "true", label: "是" }, { value: "false", label: "否" }]} />
            : <label className="character-form-field"><span>当前值</span><input aria-label={`${variable.label} 当前值`} disabled={saving} type={variable.value_type === "number" ? "number" : "text"} step={variable.value_type === "number" ? "any" : undefined} maxLength={2000} value={variable.value} onChange={(event) => updateVariable(index, { value: event.target.value })} placeholder={variable.value_type === "number" ? "0" : "填写状态"} /></label>}
          <button className="planning-icon-button character-variable-remove" disabled={saving} aria-label={`删除状态：${variable.label}`} onClick={() => setDraft({ ...draft, variables: draft.variables.filter((item) => item.key !== variable.key) })}><Trash2 size={13} /></button>
        </div>)}</div> : <div className="character-state-empty"><Layers size={18} /><div><strong>还没有自定义状态</strong><p>按需记录情绪、体力或其他会随剧情变化的数值。</p></div></div>}
      </Surface>
      <Surface className="character-state-history">
        <div className="planning-panel-title"><div><span className="planning-eyebrow">PLOT TIMELINE</span><h3>状态变化与剧情时间线</h3></div><span className="character-state-count">{stateHistory.length} 条记录</span></div>
        {stateHistory.length ? <ol className="character-state-timeline-list">{(showAllHistory ? stateHistory : stateHistory.slice(0, 4)).map((item) => <li key={item.id}>
          <div className="character-state-history-heading"><strong>{item.snapshot.story_time as string || `状态第 ${item.revision} 版`}</strong><button className="planning-secondary" aria-label={`恢复人物状态第 ${item.revision} 版`} disabled={saving || item.revision === workspace.state.revision} onClick={() => void restoreState(item)}>{item.revision === workspace.state.revision ? "当前版本" : "恢复"}</button></div>
          <p className="character-state-history-description">{item.snapshot.action as string || item.snapshot.mental_state as string || "记录了一次人物状态变化"}</p>
          {item.reason && <p className="character-state-history-reason">{item.reason}</p>}
          <div className="character-state-history-meta"><span>{item.snapshot.trigger_chapter_id ? chapterName(item.snapshot.trigger_chapter_id as string) : "手动记录"}</span><time dateTime={item.created_at}>{new Date(item.created_at).toLocaleString("zh-CN", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" })}</time><span>v{item.revision}</span></div>
        </li>)}</ol> : <div className="character-state-empty"><Clock3 size={18} /><div><strong>尚无状态变化记录</strong><p>保存状态后，在这里查看剧情时间与历史版本。</p></div></div>}
        {stateHistory.length > 4 && <button className="planning-text-button character-state-history-more" onClick={() => setShowAllHistory(!showAllHistory)}>{showAllHistory ? "收起历史记录" : `查看全部 ${stateHistory.length} 条记录`}<ChevronDown size={12} style={{ rotate: showAllHistory ? "180deg" : "0deg" }} /></button>}
      </Surface>
    </div>
  </div>;
}

type CharacterKnowledgeDraft = Omit<CharacterKnowledgeRecord, "id" | "character_id" | "revision" | "created_at" | "updated_at">;
type CharacterAppearanceDraft = Omit<CharacterAppearanceRecord, "id" | "character_id" | "revision" | "created_at" | "updated_at">;

function CharacterKnowledgePanel({ characterId, enabled, chapters, entities, onNotify }: {
  characterId: string; enabled: boolean; chapters: Chapter[]; entities: Entity[]; onNotify: (message: string) => void;
}) {
  const { workspace, loadError, reload } = useCharacterWorkspace(characterId, enabled);
  const [section, setSection] = useState("认知边界");
  const [knowledgeDraft, setKnowledgeDraft] = useState<CharacterKnowledgeDraft | null>(null);
  const [appearanceDraft, setAppearanceDraft] = useState<CharacterAppearanceDraft | null>(null);
  const [knowledgeEditingId, setKnowledgeEditingId] = useState<string | null>(null);
  const [appearanceEditingId, setAppearanceEditingId] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const entityOptions = entities.map((entity) => ({ value: entity.id, label: `${entity.name} · ${entity.kind}` }));
  const chapterOptions = chapters.map((chapter) => ({ value: chapter.id, label: chapter.title }));
  async function saveKnowledge() {
    if (!knowledgeDraft) return;
    setSaving(true);
    try {
      const body = { ...knowledgeDraft, title: knowledgeDraft.title.trim(), revision: workspace?.knowledge.find((item) => item.id === knowledgeEditingId)?.revision };
      if (knowledgeEditingId) await api(`/character-knowledge/${knowledgeEditingId}`, { method: "PUT", body: JSON.stringify(body) });
      else await api(`/characters/${characterId}/knowledge`, { method: "POST", body: JSON.stringify(knowledgeDraft) });
      setKnowledgeDraft(null); setKnowledgeEditingId(null); await reload(); onNotify("人物认知边界已保存。");
    } catch (error) { onNotify(error instanceof Error ? error.message : "人物认知保存失败。"); } finally { setSaving(false); }
  }
  async function saveAppearance() {
    if (!appearanceDraft) return;
    setSaving(true);
    try {
      const body = { ...appearanceDraft, revision: workspace?.appearances.find((item) => item.id === appearanceEditingId)?.revision };
      if (appearanceEditingId) await api(`/character-appearances/${appearanceEditingId}`, { method: "PUT", body: JSON.stringify(body) });
      else await api(`/characters/${characterId}/appearances`, { method: "POST", body: JSON.stringify(appearanceDraft) });
      setAppearanceDraft(null); setAppearanceEditingId(null); await reload(); onNotify("人物出场与剧情参与记录已保存。");
    } catch (error) { onNotify(error instanceof Error ? error.message : "人物出场记录保存失败。"); } finally { setSaving(false); }
  }
  async function removeRecord(kind: "knowledge" | "appearance", id: string, revision: number) {
    setSaving(true);
    try { await api(kind === "knowledge" ? `/character-knowledge/${id}?revision=${revision}` : `/character-appearances/${id}?revision=${revision}`, { method: "DELETE" }); await reload(); onNotify(kind === "knowledge" ? "已删除人物认知条目。" : "已删除人物出场记录。"); }
    catch (error) { onNotify(error instanceof Error ? error.message : "删除失败。"); } finally { setSaving(false); }
  }
  async function restoreRecord(version: CharacterDomainVersion) {
    if (!workspace || version.record_type === "state") return;
    const currentRevision = version.record_type === "knowledge" ? workspace.knowledge.find((item) => item.id === version.record_id)?.revision : workspace.appearances.find((item) => item.id === version.record_id)?.revision;
    const revision = currentRevision ?? 0;
    setSaving(true);
    try { await api(`/characters/${characterId}/history/${version.id}/restore`, { method: "POST", body: JSON.stringify({ revision }) }); await reload(); onNotify("人物领域记录已恢复为历史版本。"); }
    catch (error) { onNotify(error instanceof Error ? error.message : "历史记录恢复失败。"); } finally { setSaving(false); }
  }
  if (!enabled) return <Surface className="character-domain-panel"><p className="planning-empty">保存人物档案后，即可建立认知、出场和剧情节点记录。</p></Surface>;
  if (!workspace) return <Surface className="character-domain-panel"><p className="planning-empty">{loadError || "正在加载认知与出场记录…"}</p></Surface>;
  return <Surface className="character-domain-panel">
    <div className="planning-panel-title"><div><span className="planning-eyebrow">KNOWLEDGE & APPEARANCES</span><h3>认知边界与人物时间线</h3></div></div>
    <GlassTabs<string> aria-label="人物认知和出场记录" value={section} onValueChange={(value) => { setSection(value); setKnowledgeDraft(null); setAppearanceDraft(null); }} options={[{ value: "认知边界", label: "认知边界" }, { value: "出场与剧情节点", label: "出场与剧情节点" }, { value: "修改历史", label: "修改历史" }]} className="planning-tabs character-domain-tabs" size="sm" />
    {section === "认知边界" && <div className="character-domain-section"><div className="character-domain-section-heading"><div><span className="planning-eyebrow">KNOWN · UNKNOWN · SUSPECTED</span><h4>人物掌握的信息</h4></div><CreateButton size="sm" onClick={() => { setKnowledgeEditingId(null); setKnowledgeDraft({ title: "", description: "", awareness: "known", certainty: 100, target_type: null, target_id: null, source_chapter_id: null, story_time: "", reason: "" }); }}>新增认知</CreateButton></div>
      {workspace.knowledge.length ? <div className="character-record-list">{workspace.knowledge.map((item) => <article className="character-record-card" key={item.id}><div><span className={`character-record-badge awareness-${item.awareness}`}>{characterKnowledgeLabels[item.awareness]}</span><strong>{item.title}</strong><small>{item.target_id ? `关联：${item.target_type === "chapter" ? chapters.find((chapter) => chapter.id === item.target_id)?.title ?? "章节" : entities.find((entity) => entity.id === item.target_id)?.name ?? "设定"}` : item.story_time || "未关联具体设定"}</small></div><p>{item.description || item.reason || "尚未补充认知细节。"}</p><div className="character-record-actions"><button className="planning-secondary" disabled={saving} onClick={() => { setKnowledgeEditingId(item.id); setKnowledgeDraft({ title: item.title, description: item.description, awareness: item.awareness, certainty: item.certainty, target_type: item.target_type, target_id: item.target_id, source_chapter_id: item.source_chapter_id, story_time: item.story_time, reason: item.reason }); }}>编辑</button><button className="planning-secondary" disabled={saving} onClick={() => void removeRecord("knowledge", item.id, item.revision)}><Trash2 size={13} />删除</button></div></article>)}</div> : <p className="planning-empty">这里将列出人物已知、未知和怀疑的线索。</p>}
      {knowledgeDraft && <div className="character-domain-edit-form"><label className="character-form-field"><span>线索或事实</span><input maxLength={160} value={knowledgeDraft.title} onChange={(event) => setKnowledgeDraft({ ...knowledgeDraft, title: event.target.value })} placeholder="例如：信封来自旧港" /></label><label className="character-form-field"><span>认知描述</span><textarea maxLength={3000} rows={2} value={knowledgeDraft.description} onChange={(event) => setKnowledgeDraft({ ...knowledgeDraft, description: event.target.value })} placeholder="人物如何理解、误解或怀疑这条信息" /></label><CharacterFieldSelect label="认知状态" value={knowledgeDraft.awareness} onChange={(value) => setKnowledgeDraft({ ...knowledgeDraft, awareness: value as CharacterKnowledgeRecord["awareness"] })} options={Object.entries(characterKnowledgeLabels).map(([value, label]) => ({ value, label }))} /><label className="character-form-field"><span>确信程度 · {knowledgeDraft.certainty}</span><input type="range" min={0} max={100} value={knowledgeDraft.certainty} onChange={(event) => setKnowledgeDraft({ ...knowledgeDraft, certainty: Number(event.target.value) })} /></label><CharacterFieldSelect label="关联设定类型" value={knowledgeDraft.target_type ?? ""} onChange={(value) => setKnowledgeDraft({ ...knowledgeDraft, target_type: value as "entity" | "chapter" || null, target_id: null })} options={[{ value: "", label: "不关联设定" }, { value: "entity", label: "世界观或人物" }, { value: "chapter", label: "章节" }]} />{knowledgeDraft.target_type && <CharacterFieldSelect label="关联目标" value={knowledgeDraft.target_id ?? ""} onChange={(value) => setKnowledgeDraft({ ...knowledgeDraft, target_id: value || null })} options={[{ value: "", label: "选择关联目标" }, ...(knowledgeDraft.target_type === "chapter" ? chapterOptions : entityOptions)]} />}<CharacterFieldSelect label="信息来源章节" value={knowledgeDraft.source_chapter_id ?? ""} onChange={(value) => setKnowledgeDraft({ ...knowledgeDraft, source_chapter_id: value || null })} options={[{ value: "", label: "未指定来源章节" }, ...chapterOptions]} /><label className="character-form-field"><span>故事时间</span><input maxLength={120} value={knowledgeDraft.story_time} onChange={(event) => setKnowledgeDraft({ ...knowledgeDraft, story_time: event.target.value })} placeholder="信息被获知或隐瞒的时间" /></label><label className="character-form-field"><span>获知原因与线索</span><textarea maxLength={1000} rows={2} value={knowledgeDraft.reason} onChange={(event) => setKnowledgeDraft({ ...knowledgeDraft, reason: event.target.value })} placeholder="描述事件缘由或信息边界" /></label><div className="character-domain-edit-actions"><button className="planning-secondary" disabled={saving} onClick={() => { setKnowledgeDraft(null); setKnowledgeEditingId(null); }}>取消</button><CreateButton size="sm" disabled={saving || !knowledgeDraft.title.trim() || Boolean(knowledgeDraft.target_type && !knowledgeDraft.target_id)} onClick={() => void saveKnowledge()}>{saving ? "保存中…" : "保存认知"}</CreateButton></div></div>}
    </div>}
    {section === "出场与剧情节点" && <div className="character-domain-section"><div className="character-domain-section-heading"><div><span className="planning-eyebrow">SCENES & STORY EVENTS</span><h4>出场、参与事件与计划</h4></div><CreateButton size="sm" onClick={() => { setAppearanceEditingId(null); setAppearanceDraft({ chapter_id: null, event_entity_id: null, story_time: "", appearance_type: "actual", role_in_scene: "", summary: "" }); }}>新增出场</CreateButton></div>
      {workspace.appearances.length ? <div className="character-record-list">{workspace.appearances.map((item) => <article className="character-record-card" key={item.id}><div><span className={`character-record-badge appearance-${item.appearance_type}`}>{item.appearance_type === "planned" ? "计划" : "已出场"}</span><strong>{(chapters.find((chapter) => chapter.id === item.chapter_id)?.title ?? item.story_time) || "未标注时间"}</strong><small>{item.event_entity_id ? entities.find((entity) => entity.id === item.event_entity_id)?.name ?? "剧情事件" : item.role_in_scene || "人物出场"}</small></div><p>{item.summary || "尚未添加场景摘要。"}</p><div className="character-record-actions"><button className="planning-secondary" disabled={saving} onClick={() => { setAppearanceEditingId(item.id); setAppearanceDraft({ chapter_id: item.chapter_id, event_entity_id: item.event_entity_id, story_time: item.story_time, appearance_type: item.appearance_type, role_in_scene: item.role_in_scene, summary: item.summary }); }}>编辑</button><button className="planning-secondary" disabled={saving} onClick={() => void removeRecord("appearance", item.id, item.revision)}><Trash2 size={13} />删除</button></div></article>)}</div> : <p className="planning-empty">还没有人物出场或剧情节点记录。</p>}
      {appearanceDraft && <div className="character-domain-edit-form"><CharacterFieldSelect label="记录类型" value={appearanceDraft.appearance_type} onChange={(value) => setAppearanceDraft({ ...appearanceDraft, appearance_type: value as CharacterAppearanceRecord["appearance_type"] })} options={[{ value: "actual", label: "已发生的出场" }, { value: "planned", label: "计划中的出场" }]} /><CharacterFieldSelect label="关联章节" value={appearanceDraft.chapter_id ?? ""} onChange={(value) => setAppearanceDraft({ ...appearanceDraft, chapter_id: value || null })} options={[{ value: "", label: "以故事时间作为锚点" }, ...chapterOptions]} /><CharacterFieldSelect label="关联剧情事件" value={appearanceDraft.event_entity_id ?? ""} onChange={(value) => setAppearanceDraft({ ...appearanceDraft, event_entity_id: value || null })} options={[{ value: "", label: "暂不关联事件" }, ...entities.filter((entity) => ["事件", "剧情节点"].includes(entity.kind)).map((entity) => ({ value: entity.id, label: entity.name }))]} /><label className="character-form-field"><span>故事时间</span><input maxLength={120} value={appearanceDraft.story_time} onChange={(event) => setAppearanceDraft({ ...appearanceDraft, story_time: event.target.value })} placeholder="若未选章节，请填写故事时间" /></label><label className="character-form-field"><span>场景身份</span><input maxLength={300} value={appearanceDraft.role_in_scene} onChange={(event) => setAppearanceDraft({ ...appearanceDraft, role_in_scene: event.target.value })} placeholder="如：视角、POV 或其他场景身份" /></label><label className="character-form-field"><span>场景与剧情摘要</span><textarea maxLength={3000} rows={3} value={appearanceDraft.summary} onChange={(event) => setAppearanceDraft({ ...appearanceDraft, summary: event.target.value })} placeholder="记录出场内容或计划节点" /></label><div className="character-domain-edit-actions"><button className="planning-secondary" disabled={saving} onClick={() => { setAppearanceDraft(null); setAppearanceEditingId(null); }}>取消</button><CreateButton size="sm" disabled={saving || (!appearanceDraft.chapter_id && !appearanceDraft.story_time.trim())} onClick={() => void saveAppearance()}>{saving ? "保存中…" : "保存出场"}</CreateButton></div></div>}
    </div>}
    {section === "修改历史" && <div className="character-record-list">{workspace.history.filter((item) => item.record_type === "knowledge" || item.record_type === "appearance").map((item) => <article className="character-record-card" key={item.id}><div><strong>{item.record_type === "knowledge" ? `认知记录 · ${item.snapshot.title as string}` : `出场记录 · ${item.snapshot.role_in_scene as string || "剧情节点"}`}</strong><small>第 {item.revision} 版 · {new Date(item.created_at).toLocaleString()} · {item.reason || "作者修改"}</small></div><p>{item.record_type === "knowledge" ? item.snapshot.description as string || item.snapshot.reason as string : item.snapshot.summary as string}</p><button className="planning-secondary" disabled={saving || (item.record_type === "knowledge" ? workspace.knowledge.find((record) => record.id === item.record_id)?.revision === item.revision : workspace.appearances.find((record) => record.id === item.record_id)?.revision === item.revision)} onClick={() => void restoreRecord(item)}>恢复此版本</button></article>)}{workspace.history.every((item) => item.record_type !== "knowledge" && item.record_type !== "appearance") && <p className="planning-empty">新增或修改认知与出场记录后，历史版本会显示在这里。</p>}</div>}
  </Surface>;
}

function CharacterReportsPanel({ characterId, enabled, onNotify }: { characterId: string; enabled: boolean; onNotify: (message: string) => void }) {
  const { workspace, loadError, reload } = useCharacterWorkspace(characterId, enabled);
  const [focus, setFocus] = useState<"all" | "profile" | "psychology" | "continuity" | "state_suggestion">("all");
  const [activeRunId, setActiveRunId] = useState("");
  const [starting, setStarting] = useState(false);
  const notifyRef = useRef(onNotify);
  useEffect(() => { notifyRef.current = onNotify; }, [onNotify]);

  useEffect(() => {
    if (!activeRunId) return;
    let active = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const poll = async () => {
      try {
        const run = await api<CharacterAnalysisReport>(`/runs/${activeRunId}`);
        if (!active) return;
        if (["completed", "failed", "cancelled", "interrupted"].includes(run.status)) {
          await reload();
          if (active) {
            setActiveRunId("");
            if (run.status !== "completed") notifyRef.current(run.tasks.find((task) => task.error)?.error || "人物分析未能完成。");
          }
          return;
        }
        timer = setTimeout(() => void poll(), 900);
      } catch (error) {
        if (active) {
          setActiveRunId("");
          notifyRef.current(error instanceof Error ? error.message : "人物分析状态读取失败。");
        }
      }
    };
    void poll();
    return () => { active = false; if (timer) clearTimeout(timer); };
  }, [activeRunId, reload]);

  async function requestAnalysis() {
    if (starting || activeRunId) return;
    setStarting(true);
    try {
      const run = await api<CharacterAnalysisReport>(`/characters/${characterId}/analysis`, {
        method: "POST", body: JSON.stringify({ focus }),
      });
      setActiveRunId(run.id);
      await reload();
      onNotify(run.mode === "model" ? "人物分析已提交给已配置模型。" : "人物结构报告已生成，当前使用本地模式。");
    } catch (error) {
      onNotify(error instanceof Error ? error.message : "人物分析启动失败。");
    } finally { setStarting(false); }
  }

  if (!enabled) return <Surface className="character-domain-panel"><p className="planning-empty">保存人物档案后，即可生成可追溯的人物分析报告。</p></Surface>;
  if (!workspace) return <Surface className="character-domain-panel"><p className="planning-empty">{loadError || "正在加载人物分析报告…"}</p></Surface>;
  const reports = workspace.reports;
  return <Surface className="character-domain-panel character-reports-panel">
    <div className="planning-panel-title"><div><span className="planning-eyebrow">CHARACTER ANALYSIS · REPORT HISTORY</span><h3>人物分析报告</h3></div><CreateButton size="sm" icon={<Sparkles size={14} />} disabled={starting || Boolean(activeRunId)} onClick={() => void requestAnalysis()}>{activeRunId ? "分析中…" : starting ? "正在启动…" : focus === "state_suggestion" ? "生成状态建议" : "生成分析报告"}</CreateButton></div>
    <div className="character-report-controls"><CharacterFieldSelect label="分析范围" value={focus} onChange={(value) => setFocus(value as typeof focus)} options={[{ value: "all", label: "完整人物资料" }, { value: "profile", label: "档案与人物弧光" }, { value: "psychology", label: "心理模型与状态" }, { value: "continuity", label: "剧情连续性" }, { value: "state_suggestion", label: "提出人物状态建议" }]} disabled={Boolean(activeRunId) || starting} /><p className="planning-footnote">选择“提出人物状态建议”将把分析结果保存为待确认建议；其他范围继续生成报告历史。Agent 不会直接修改人物数据。</p></div>
    {reports.length ? <div className="character-report-list">{reports.map((report) => {
      const output = report.tasks.map((task) => task.output).filter(Boolean).join("\n\n");
      const statusLabel = report.status === "completed" ? "已完成" : report.status === "failed" ? "失败" : report.status === "cancelled" ? "已取消" : report.status === "interrupted" ? "已中断" : "生成中";
      return <article className="character-report-card" key={report.id}><header><div><span className={`character-record-badge report-${report.status}`}>{statusLabel}</span><strong>{report.mode === "model" ? "模型分析" : "本地结构报告"}</strong></div><time>{new Date(report.created_at).toLocaleString()}</time></header>{output ? <MarkdownContent content={output} className="character-analysis-markdown" /> : report.status === "failed" ? <p className="planning-empty">{report.tasks.find((task) => task.error)?.error || "生成失败，请检查模型设置后重试。"}</p> : <p className="planning-empty">Agent 正在整理人物资料与分析依据…</p>}</article>;
    })}</div> : <p className="planning-empty">还没有人物分析报告。生成报告后，结果会保存在此人物的作品记录中。</p>}
  </Surface>;
}

function RelationshipPanel({ novelId, characterId, selectedName, characters, entities, enabled, onNotify }: { novelId: string; characterId: string; selectedName: string; characters: Character[]; entities: Entity[]; enabled: boolean; onNotify: (message: string) => void }) {
  const { workspace, loadError, reload } = useCharacterWorkspace(characterId, enabled);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [targetId, setTargetId] = useState("");
  const [relationType, setRelationType] = useState("朋友");
  const [strength, setStrength] = useState(50);
  const [isPublic, setIsPublic] = useState(true);
  const [leftPerception, setLeftPerception] = useState("");
  const [rightPerception, setRightPerception] = useState("");
  const [startStoryTime, setStartStoryTime] = useState("");
  const [endStoryTime, setEndStoryTime] = useState("");
  const [changeReason, setChangeReason] = useState("");
  const [eventEntityId, setEventEntityId] = useState("");
  const [status, setStatus] = useState<"active" | "historical">("active");
  const [saving, setSaving] = useState(false);
  const charactersById = useMemo(() => new globalThis.Map(characters.map((character) => [character.id, character])), [characters]);
  const eligible = characters.filter((character) => character.persisted && character.id !== characterId);
  const relationships = workspace?.relationships ?? [];
  const connectedIds = Array.from(new Set(relationships.map((item) => item.left_character_id === characterId ? item.right_character_id : item.left_character_id))).filter((id) => charactersById.has(id));
  const nodes = [characterId, ...connectedIds];
  function resetEditor() { setEditingId(null); setTargetId(""); setRelationType("朋友"); setStrength(50); setIsPublic(true); setLeftPerception(""); setRightPerception(""); setStartStoryTime(""); setEndStoryTime(""); setChangeReason(""); setEventEntityId(""); setStatus("active"); }
  function editRelationship(item: CharacterRelationshipRecord) {
    const target = item.left_character_id === characterId ? item.right_character_id : item.left_character_id;
    setEditingId(item.id); setTargetId(target); setRelationType(item.relation_type); setStrength(item.strength); setIsPublic(item.is_public);
    const currentIsLeft = item.left_character_id === characterId; setLeftPerception(currentIsLeft ? item.left_perception : item.right_perception); setRightPerception(currentIsLeft ? item.right_perception : item.left_perception);
    setStartStoryTime(item.start_story_time); setEndStoryTime(item.end_story_time); setChangeReason(item.change_reason); setEventEntityId(item.event_entity_id ?? ""); setStatus(item.status);
  }
  async function saveRelationship() {
    if (!targetId || !relationType.trim()) return;
    setSaving(true);
    try {
      let body: Record<string, unknown> = { relation_type: relationType.trim(), strength, is_public: isPublic, left_perception: leftPerception, right_perception: rightPerception, start_story_time: startStoryTime, end_story_time: status === "historical" ? endStoryTime : "", change_reason: changeReason, event_entity_id: eventEntityId || null, status };
      if (editingId) { const current = relationships.find((item) => item.id === editingId); if (!current) return; if (current.left_character_id !== characterId) body = { ...body, left_perception: rightPerception, right_perception: leftPerception }; body = { ...body, revision: current.revision }; await api(`/character-relationships/${editingId}`, { method: "PUT", body: JSON.stringify(body) }); }
      else await api(`/novels/${novelId}/character-relationships`, { method: "POST", body: JSON.stringify({ ...body, left_character_id: characterId, right_character_id: targetId }) });
      resetEditor(); await reload(); onNotify("人物关系与双方认知已保存。");
    } catch (error) { onNotify(error instanceof Error ? error.message : "人物关系保存失败。"); } finally { setSaving(false); }
  }
  async function removeRelationship(item: CharacterRelationshipRecord) {
    setSaving(true); try { await api(`/character-relationships/${item.id}?revision=${item.revision}`, { method: "DELETE" }); await reload(); if (editingId === item.id) resetEditor(); onNotify("已删除人物关系。"); }
    catch (error) { onNotify(error instanceof Error ? error.message : "人物关系删除失败。"); } finally { setSaving(false); }
  }
  async function restoreRelationship(version: CharacterDomainVersion) {
    const current = relationships.find((item) => item.id === version.record_id);
    if (!workspace) return;
    setSaving(true); try { await api(`/characters/${characterId}/history/${version.id}/restore`, { method: "POST", body: JSON.stringify({ revision: current?.revision ?? 0 }) }); await reload(); onNotify("已恢复关系记录第 " + version.revision + " 版。"); }
    catch (error) { onNotify(error instanceof Error ? error.message : "关系历史恢复失败。"); } finally { setSaving(false); }
  }
  if (!enabled) return <Surface className="relationship-panel character-domain-panel"><p className="planning-empty">保存至少两个人物档案后，即可建立可追溯的关系网络。</p></Surface>;
  if (!workspace) return <Surface className="relationship-panel character-domain-panel"><p className="planning-empty">{loadError || "正在加载人物关系…"}</p></Surface>;
  const position = (index: number) => { const angle = -Math.PI / 2 + ((index - 1) * Math.PI * 2) / Math.max(connectedIds.length, 1); return { x: 50 + Math.cos(angle) * 37, y: 50 + Math.sin(angle) * 38 }; };
  return <Surface className="relationship-panel character-domain-panel"><div className="planning-panel-title"><div><span className="planning-eyebrow">RELATIONSHIP MAP · HISTORY</span><h3>关系网络与双方认知</h3></div><CreateButton size="sm" disabled={!eligible.length} onClick={() => { resetEditor(); setTargetId(eligible[0]?.id ?? ""); }}>建立关系</CreateButton></div>
    <div className="relationship-canvas character-relationship-graph"><svg viewBox="0 0 100 100" preserveAspectRatio="none" role="img" aria-label={`${selectedName}的人物关系图`}>{relationships.filter((item) => nodes.includes(item.left_character_id) && nodes.includes(item.right_character_id)).map((item) => { const first = item.left_character_id === characterId ? { x: 50, y: 50 } : position(nodes.indexOf(item.left_character_id)); const second = item.right_character_id === characterId ? { x: 50, y: 50 } : position(nodes.indexOf(item.right_character_id)); return <line key={item.id} x1={first.x} y1={first.y} x2={second.x} y2={second.y} className={item.status === "historical" ? "character-relationship-edge historical" : "character-relationship-edge"} />; })}</svg>{nodes.map((id, index) => { const character = charactersById.get(id); const at = index === 0 ? { x: 50, y: 50 } : position(index); return <button key={id} className={`character-graph-node${index === 0 ? " is-current" : ""}`} style={{ left: `${at.x}%`, top: `${at.y}%` }} onClick={() => { const relationship = relationships.find((item) => item.left_character_id === id || item.right_character_id === id); if (id === characterId) resetEditor(); else if (relationship) editRelationship(relationship); }} title={character?.name ?? selectedName}><span>{character?.initials ?? selectedName.slice(0, 1)}</span><strong>{character?.name ?? selectedName}</strong></button>; })}{!connectedIds.length && <p className="relationship-graph-empty">添加人物关系后，将在这里展示真实关系网络。</p>}</div>
    {eligible.length === 0 && <p className="planning-empty">请先新增并保存另一位人物，再建立关系。</p>}
    {relationships.length > 0 && <div className="character-record-list character-relationship-list">{relationships.map((item) => { const currentIsLeft = item.left_character_id === characterId; const otherName = currentIsLeft ? item.right_name : item.left_name; const ownView = currentIsLeft ? item.left_perception : item.right_perception; const otherView = currentIsLeft ? item.right_perception : item.left_perception; return <article className="character-record-card relationship-record" key={item.id}><div><span className={`character-record-badge appearance-${item.status === "active" ? "actual" : "planned"}`}>{item.status === "active" ? "当前" : "已结束"}</span><strong>{item.relation_type} · {otherName}</strong><small>关系强度 {item.strength} / 100 · {item.is_public ? "公开关系" : "隐藏关系"} · {item.start_story_time || "未标注起始时间"}{item.end_story_time ? ` → ${item.end_story_time}` : ""}</small></div><p><b>{selectedName}的认知：</b>{ownView || "尚未记录"}<br /><b>{otherName}的认知：</b>{otherView || "尚未记录"}</p>{item.change_reason && <p><b>变化原因：</b>{item.change_reason}</p>}<div className="character-record-actions"><button className="planning-secondary" disabled={saving} onClick={() => editRelationship(item)}>编辑</button><button className="planning-secondary" disabled={saving} onClick={() => void removeRelationship(item)}><Trash2 size={13} />删除</button></div></article>; })}</div>}
    {editingId || targetId ? <div className="character-domain-edit-form character-relationship-form"><CharacterFieldSelect label="关系另一方" value={targetId} disabled={Boolean(editingId)} onChange={setTargetId} options={[{ value: "", label: "选择人物" }, ...eligible.map((item) => ({ value: item.id, label: item.name }))]} /><label className="character-form-field"><span>关系类型</span><input maxLength={60} value={relationType} onChange={(event) => setRelationType(event.target.value)} placeholder="亲属、朋友、恋人、敌对或自定义" /></label><CharacterFieldSelect label="关系状态" value={status} onChange={(value) => { setStatus(value as "active" | "historical"); if (value === "active") setEndStoryTime(""); }} options={[{ value: "active", label: "当前关系" }, { value: "historical", label: "已结束关系" }]} /><label className="character-form-field"><span>关系强度 · {strength}</span><input type="range" min={0} max={100} value={strength} onChange={(event) => setStrength(Number(event.target.value))} /></label><label className="character-form-field"><span>起始时间</span><input maxLength={120} value={startStoryTime} onChange={(event) => setStartStoryTime(event.target.value)} placeholder="关系开始的故事时间" /></label>{status === "historical" && <label className="character-form-field"><span>结束时间</span><input maxLength={120} value={endStoryTime} onChange={(event) => setEndStoryTime(event.target.value)} placeholder="关系结束的故事时间" /></label>}<label className="character-form-field"><span>{selectedName}的关系认知</span><textarea maxLength={1000} rows={2} value={leftPerception} onChange={(event) => setLeftPerception(event.target.value)} placeholder="当前人物如何理解这段关系" /></label><label className="character-form-field"><span>{charactersById.get(targetId)?.name ?? "对方"}的关系认知</span><textarea maxLength={1000} rows={2} value={rightPerception} onChange={(event) => setRightPerception(event.target.value)} placeholder="允许与另一方的判断不同" /></label><label className="character-form-field"><span>关系变化原因</span><textarea maxLength={1500} rows={2} value={changeReason} onChange={(event) => setChangeReason(event.target.value)} placeholder="说明关系变化的剧情原因" /></label><CharacterFieldSelect label="关联剧情事件" value={eventEntityId} onChange={setEventEntityId} options={[{ value: "", label: "暂不关联事件" }, ...entities.filter((entity) => ["事件", "剧情节点"].includes(entity.kind)).map((entity) => ({ value: entity.id, label: entity.name }))]} /><label className="character-relationship-public"><input type="checkbox" checked={isPublic} onChange={(event) => setIsPublic(event.target.checked)} />在故事中公开这段关系</label><div className="character-domain-edit-actions"><button className="planning-secondary" disabled={saving} onClick={resetEditor}>取消</button><CreateButton size="sm" disabled={saving || !targetId || !relationType.trim() || (status === "historical" && !endStoryTime.trim())} onClick={() => void saveRelationship()}>{saving ? "保存中…" : editingId ? "保存修改" : "保存关系"}</CreateButton></div></div> : null}
    <div className="character-domain-section-heading"><div><span className="planning-eyebrow">RELATIONSHIP HISTORY</span><h4>关系变化记录</h4></div></div>{workspace.history.filter((item) => item.record_type === "relationship").map((item) => <article className="character-history-row" key={item.id}><div><strong>{item.snapshot.relation_type as string} · 第 {item.revision} 版</strong><small>{new Date(item.created_at).toLocaleString()} · {item.reason || item.snapshot.change_reason as string || "关系记录更新"}</small></div><button className="planning-secondary" disabled={saving || relationships.find((entry) => entry.id === item.record_id)?.revision === item.revision} onClick={() => void restoreRelationship(item)}>恢复此版本</button></article>)}{relationships.length === 0 && <div className="relationship-legend"><span><i className="legend-violet" />当前关系</span><span><i className="legend-sand" />双方认知</span><span><i className="legend-green" />关系历史</span></div>}
  </Surface>;
}


type StoryTab = "剧情图" | "时间线" | "伏笔";

function StoryStructurePage({ novelTitle, novelId, onNotify, guard }: Pick<PlanningPageProps, "novelTitle" | "onNotify"> & { novelId: string; guard: React.RefObject<(() => boolean) | null> }) {
  const [tab, setTab] = useState<StoryTab>("剧情图");

  return (
    <div className="planning-page">
      <PageHeading eyebrow="STORY STRUCTURE · 剧情与时间" title="追踪故事如何一步步改变" description={`《${novelTitle}》的剧情节点、多重时间线与伏笔状态。`} prototype={false} connectedLabel="剧情数据 · 已连接作品" />
      <div className="story-toolbar"><GlassTabs<StoryTab> aria-label="剧情工作台分区" value={tab} onValueChange={value => { if (value !== tab && guard.current?.() !== false) setTab(value); }} options={[{ value: "剧情图", label: "剧情图", icon: <GitBranch size={14} /> }, { value: "时间线", label: "时间线", icon: <Clock3 size={14} /> }, { value: "伏笔", label: "伏笔追踪", icon: <Lightbulb size={14} /> }]} className="planning-tabs" size="sm" /><div className="story-toolbar-right"><span className="planning-chip">《{novelTitle}》· 已关联</span></div></div>
      {tab === "剧情图" && <PlotGraphWorkspace key={novelId} novelId={novelId} onNotify={onNotify} />}
      {tab === "时间线" && <StoryTimelineWorkspace key={novelId} novelId={novelId} onNotify={onNotify} />}
      {tab === "伏笔" && <ForeshadowingWorkspace key={novelId} novelId={novelId} novelTitle={novelTitle} onNotify={onNotify} guard={guard} />}
    </div>
  );
}

function AgentStudioPage({ novelTitle, novelId, novels, onNotify, guard }: Pick<PlanningPageProps, "novelTitle" | "novelId" | "novels" | "onNotify"> & {
  guard: React.RefObject<(() => boolean) | null>;
}) {
  const [section, setSection] = useState("profiles");
  const [agents, setAgents] = useState<AgentProfile[]>([]);
  const [providers, setProviders] = useState<AgentProviderOption[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [draft, setDraft] = useState<AgentProfileDraft | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const active = agents.find((agent) => agent.id === selectedId);
  const avatarInput = useRef<HTMLInputElement>(null);
  const avatarRequest = useRef<AbortController | null>(null);
  const avatarScope = useRef(novelId);
  avatarScope.current = novelId;

  useEffect(() => {
    setSaving(false);
    return () => { avatarRequest.current?.abort(); avatarRequest.current = null; };
  }, [novelId]);

  useEffect(() => {
    let current = true;
    api<AgentProviderOption[]>("/agent-studio/providers")
      .then((items) => { if (current) setProviders(items); })
      .catch((loadError: Error) => { if (current) setError(loadError.message); });
    return () => { current = false; };
  }, []);

  useEffect(() => {
    let current = true;
    setLoading(true);
    setError("");
    setAgents([]);
    setSelectedId("");
    setDraft(null);
    api<AgentProfile[]>(`/agent-studio/agents?novel_id=${encodeURIComponent(novelId)}`)
      .then((profiles) => {
        if (!current) return;
        setAgents(profiles);
        setSelectedId((selected) => profiles.some((profile) => profile.id === selected) ? selected : profiles[0]?.id ?? "");
      })
      .catch((loadError: Error) => {
        if (current) setError(loadError.message);
      })
      .finally(() => {
        if (current) setLoading(false);
      });
    return () => { current = false; };
  }, [novelId]);

  function createDraft() {
    if (saving || guard.current?.() === false) return;
    setError("");
    setNotice("");
    setDraft({
      novel_id: novelId || null, name: "", role: "custom-agent", description: "", system_prompt: "",
      work_goal: "", behavior_constraints: "", output_format: "", session_memory_enabled: true,
      model: null, provider_id: null, model_params: {}, capabilities: [], failure_policy: "stop", enabled: true,
    });
  }

  function editDraft(agent: AgentProfile) {
    if (guard.current?.() === false) return;
    setError("");
    setNotice("");
    setDraft({
      id: agent.id, revision: agent.revision, novel_id: agent.novel_id, name: agent.name, role: agent.role,
      description: agent.description, system_prompt: agent.system_prompt,
      work_goal: agent.work_goal, behavior_constraints: agent.behavior_constraints, output_format: agent.output_format,
      session_memory_enabled: agent.session_memory_enabled,
      model: agent.model, provider_id: agent.provider_id, model_params: agent.model_params, capabilities: agent.capabilities,
      failure_policy: agent.failure_policy, enabled: agent.enabled,
    });
  }

  async function saveDraft(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!draft) return;
    setSaving(true);
    setError("");
    setNotice("");
    try {
      const { id, revision, ...values } = draft;
      const saved = await api<AgentProfile>(
        id ? `/agent-studio/agents/${encodeURIComponent(id)}?novel_id=${encodeURIComponent(novelId)}` : "/agent-studio/agents",
        { method: id ? "PUT" : "POST", body: JSON.stringify(id ? { ...values, revision } : values) },
      );
      setAgents((items) => id ? items.map((item) => item.id === id ? saved : item) : [...items, saved]);
      setSelectedId(saved.id);
      setDraft(null);
      setNotice("Agent 配置已保存。");
    } catch (saveError) {
      setError((saveError as Error).message);
    } finally {
      setSaving(false);
    }
  }

  async function saveAvatar(file: File | null) {
    if (!active || saving || avatarRequest.current || guard.current?.() === false) return;
    const source = active;
    const book = novelId;
    const controller = new AbortController();
    avatarRequest.current = controller;
    setSaving(true);
    setError("");
    setNotice("");
    try {
      const data = file ? await readAgentAvatar(file, controller.signal) : null;
      if (controller.signal.aborted || avatarScope.current !== book) return;
      const result = await api<unknown>(
        `/agent-studio/agents/${encodeURIComponent(source.id)}/avatar?novel_id=${encodeURIComponent(book)}`,
        { method: "PUT", signal: controller.signal, body: JSON.stringify({ revision: source.revision, avatar_data_url: data }) },
      );
      if (controller.signal.aborted || avatarScope.current !== book) return;
      const saved = checkedAgentAvatar(source, result);
      setAgents((items) => items.map((agent) => agent.id === source.id ? { ...agent, ...saved } : agent));
      setNotice(file ? "Agent 头像已保存在本机。" : "已恢复名称首字头像。");
    } catch (avatarError) {
      if (!controller.signal.aborted && avatarScope.current === book) setError(avatarError instanceof Error ? avatarError.message : "头像保存未确认，请重新载入档案核对。");
    } finally {
      if (avatarRequest.current === controller) avatarRequest.current = null;
      if (!controller.signal.aborted && avatarScope.current === book) setSaving(false);
    }
  }

  async function toggleAgent(agent: AgentProfile) {
    if (active?.id === agent.id && guard.current?.() === false) return;
    setSaving(true);
    setError("");
    setNotice("");
    try {
      const saved = await api<AgentProfile>(`/agent-studio/agents/${encodeURIComponent(agent.id)}?novel_id=${encodeURIComponent(novelId)}`, {
        method: "PUT", body: JSON.stringify(agentProfileUpdate(agent, !agent.enabled)),
      });
      setAgents((items) => items.map((item) => item.id === agent.id ? saved : item));
      setNotice(saved.enabled ? "Agent 配置已启用。" : "Agent 配置已停用。");
    } catch (saveError) {
      setError((saveError as Error).message);
    } finally {
      setSaving(false);
    }
  }

  async function deleteAgent(agent: AgentProfile) {
    if (guard.current?.() === false || !window.confirm(`删除「${agent.name}」配置及其全部作品记忆和长期记忆？此操作无法撤销。`)) return;
    setSaving(true);
    setError("");
    setNotice("");
    try {
      await api<void>(`/agent-studio/agents/${encodeURIComponent(agent.id)}?revision=${agent.revision}&novel_id=${encodeURIComponent(novelId)}`, { method: "DELETE" });
      const remaining = agents.filter((item) => item.id !== agent.id);
      setAgents(remaining);
      setSelectedId(remaining[0]?.id ?? "");
      setNotice("Agent 配置已删除。");
    } catch (deleteError) {
      setError((deleteError as Error).message);
    } finally {
      setSaving(false);
    }
  }

  function updateModelParameter<Key extends keyof AgentModelParameters>(key: Key, value: AgentModelParameters[Key]) {
    setDraft((current) => current ? {
      ...current, model_params: { ...current.model_params, [key]: value },
    } : current);
  }

  function updateCapability(capability: AgentCapability, enabled: boolean) {
    setDraft((current) => {
      if (!current) return current;
      const next = new Set(current.capabilities);
      if (enabled) {
        next.add(capability);
        if (capability === "read_character_psychology") {
          next.add("read_characters");
        }
      } else {
        next.delete(capability);
        if (capability === "read_characters") {
          next.delete("read_character_psychology");
        }
        for (const tool of next) {
          const required = proposalReadAccess[tool];
          if (required && !next.has(required)) next.delete(tool);
        }
      }
      return { ...current, capabilities: [...next].sort() };
    });
  }

  return (
    <div className="planning-page">
      <PageHeading prototype={false} connectedLabel="团队工作室 · 已连接作品" eyebrow="AGENT STUDIO · 团队工作室" title={section === "profiles" ? "维护可复用的 Agent 配置" : "安排团队分工与任务依赖"} description={"管理《" + novelTitle + "》的角色、职责与协作关系。"} action={section === "profiles" && <CreateButton onClick={createDraft}>新增 Agent</CreateButton>} />
      <GlassTabs<string> aria-label="工作室设置" value={section} onValueChange={(next) => { if (next !== section && guard.current?.() !== false) setSection(next); }} size="sm" className="planning-tabs"
        options={[{ value: "profiles", label: "Agent 档案" }, { value: "teams", label: "团队管理" }]} />
      {section === "teams" ? <AgentTeamManager novelId={novelId} onNotify={onNotify} /> : <>
      <div className="agent-studio-status"><span><CheckCircle2 size={14} />档案保存至本机数据库</span><span><Shield size={14} />运行时按档案权限过滤上下文</span></div>
      {error && <div className="agent-studio-message is-error" role="alert">{error}</div>}
      {notice && <div className="agent-studio-message" role="status">{notice}</div>}
      <div className="agent-studio-layout">
        <Surface className="agent-studio-roster">
          <div className="planning-panel-title"><div><span className="planning-eyebrow">AGENT PROFILES</span><h3>Agent 档案 <small>{agents.filter((agent) => agent.enabled).length} 位启用</small></h3></div></div>
          {loading ? <p className="planning-empty">正在载入 Agent 档案…</p> : agents.length ? agents.map((agent) => (
            <div className="agent-studio-row" key={agent.id}>
              <button type="button" className={`agent-studio-card ${selectedId === agent.id ? "selected" : ""}`} onClick={() => { if (agent.id !== selectedId && guard.current?.() === false) return; setSelectedId(agent.id); setDraft(null); }}>
                <AgentAvatar name={agent.name} avatarUrl={agent.avatar_url} />
                <span className="agent-studio-card-copy"><strong>{agent.name}</strong><small>{agent.novel_id ? `《${novelTitle}》专属` : "全局共享"} · {agent.description || agent.role}</small></span>
              </button>
              <button type="button" className={`planning-switch ${agent.enabled ? "on" : ""}`} role="switch" aria-checked={agent.enabled} aria-label={`${agent.enabled ? "停用" : "启用"}${agent.name}`} disabled={saving} onClick={() => void toggleAgent(agent)} />
            </div>
          )) : !loading && <p className="planning-empty">还没有 Agent 档案。新增一个角色配置后，它会保存在本机数据库中。</p>}
          <CreateButton size="sm" className="agent-create-action w-full justify-center rounded-xl" onClick={createDraft}>创建自定义角色</CreateButton>
        </Surface>
        <div className="agent-studio-detail">
          <Surface className="agent-config-card">
            <div className="planning-panel-title"><div><span className="planning-eyebrow">ROLE CONFIGURATION</span><h3>{draft ? (draft.id ? "编辑 Agent" : "新建 Agent") : active?.name ?? "尚未选择 Agent"}</h3></div>
              {draft ? <button type="button" className="planning-secondary" onClick={() => setDraft(null)}>取消编辑</button> : active && <div className="agent-profile-actions"><button type="button" className="planning-secondary" disabled={saving} onClick={() => editDraft(active)}>编辑配置</button><button type="button" className="planning-secondary" disabled={saving} onClick={() => void deleteAgent(active)}><Trash2 size={13} />删除</button></div>}
            </div>
            {draft ? <form className="agent-profile-form" onSubmit={saveDraft}>
              {!draft.id && <label className="character-form-field"><span>所属范围</span><GlassSelect label={<span className="sr-only">选择 Agent 档案所属范围</span>} value={draft.novel_id ?? "__global__"} onValueChange={(value) => setDraft({ ...draft, novel_id: value === "__global__" ? null : value })} options={[{ value: "__global__", label: "全局共享" }, ...(novelId ? [{ value: novelId, label: `当前作品 · ${novelTitle}` }] : [])]} className="novel-glass-select agent-profile-scope-select" /></label>}
              <label className="character-form-field"><span>名称</span><input required maxLength={120} value={draft.name} onChange={(event) => setDraft({ ...draft, name: event.target.value })} placeholder="例如：世界观审阅员" /></label>
              <label className="character-form-field"><span>角色标识</span><input required maxLength={80} value={draft.role} onChange={(event) => setDraft({ ...draft, role: event.target.value })} placeholder="例如：world-analyst" /></label>
              <label className="character-form-field"><span>角色描述</span><input maxLength={1000} value={draft.description} onChange={(event) => setDraft({ ...draft, description: event.target.value })} placeholder="说明这个 Agent 负责的工作" /></label>
              <label className="character-form-field"><span>系统指令</span><textarea required maxLength={20000} value={draft.system_prompt} onChange={(event) => setDraft({ ...draft, system_prompt: event.target.value })} placeholder="描述角色目标、边界和输出要求" /></label>
              <div className="agent-profile-parameter-grid">
                <label className="character-form-field"><span>工作目标</span><textarea maxLength={2000} value={draft.work_goal} onChange={(event) => setDraft({ ...draft, work_goal: event.target.value })} placeholder="例如：识别人物动机和情节中的证据缺口" /></label>
                <label className="character-form-field"><span>行为约束</span><textarea maxLength={4000} value={draft.behavior_constraints} onChange={(event) => setDraft({ ...draft, behavior_constraints: event.target.value })} placeholder="例如：不猜测缺失设定，遇到冲突先列出依据" /></label>
                <label className="character-form-field col-span-full"><span>输出格式</span><textarea maxLength={2000} value={draft.output_format} onChange={(event) => setDraft({ ...draft, output_format: event.target.value })} placeholder="例如：按问题、原文依据、建议分组输出 Markdown" /></label>
              </div>
              <p className="planning-footnote">行为配置作为模型指令，不会增加读取或写入权限；输出格式是文本要求，不保证模型返回严格结构。</p>
              <section className="agent-capability-panel" aria-labelledby="agent-memory-heading">
                <div className="agent-capability-heading"><strong id="agent-memory-heading">本轮会话参考</strong><p>仅控制固定角色或团队协作收到的上游产物，不改变本轮资料选择或读取权限。</p></div>
                <label className="agent-profile-enabled"><input type="checkbox" checked={draft.session_memory_enabled} onChange={(event) => setDraft({ ...draft, session_memory_enabled: event.target.checked })} /><span>接收获准的上游 Agent 产物</span></label>
                <p className="planning-footnote">关闭后仍执行原任务，保留依赖顺序；不传入上游文本。不是跨会话、作品或长期记忆开关，其他运行入口沿用各自上下文。</p>
              </section>
              <section className="agent-capability-panel" aria-labelledby="agent-capability-heading">
                <div className="agent-capability-heading"><strong id="agent-capability-heading">资料与工具权限</strong><p>默认不授权。先选择对应的读取权限才可启用提案工具，取消读取会同时撤销该工具。</p></div>
                <div className="agent-capability-grid">{agentCapabilityOptions.map((option) => {
                  const included = draft.capabilities.includes("read_story_graph") && (option.id === "read_plotlines" || option.id === "read_timeline");
                  const required = proposalReadAccess[option.id];
                  return <label className="agent-capability-option" key={option.id}>
                    <input type="checkbox" checked={included || draft.capabilities.includes(option.id)}
                      disabled={included || (!!required && !draft.capabilities.includes(required))}
                      onChange={(event) => updateCapability(option.id, event.target.checked)} />
                    <span><strong>{option.label}</strong><small>{included ? "已包含在综合权限中。取消综合权限后可单独设置。" : option.detail}</small></span>
                  </label>;
                })}</div>
              </section>
              <div className="agent-profile-parameter-grid">
                <label className="character-form-field"><span>模型 Provider</span><GlassSelect label={<span className="sr-only">选择 Agent 模型 Provider</span>} value={draft.provider_id ?? "__global__"} onValueChange={(value) => setDraft({ ...draft, provider_id: value === "__global__" ? null : value ?? null })} options={[{ value: "__global__", label: "使用工作区默认模型" }, ...providers.map((provider) => ({ value: provider.id, label: `${provider.name} · ${provider.has_api_key ? provider.model : "未配置密钥"}` }))]} className="novel-glass-select agent-profile-scope-select" /></label>
                <label className="character-form-field"><span>模型覆盖（可留空）</span><input maxLength={120} value={draft.model ?? ""} onChange={(event) => setDraft({ ...draft, model: event.target.value || null })} placeholder={providers.find((provider) => provider.id === draft.provider_id)?.model ?? "使用 Provider 或全局模型"} /></label>
                <label className="character-form-field"><span>Temperature</span><input type="number" min="0" max="2" step="0.1" value={draft.model_params.temperature ?? ""} onChange={(event) => updateModelParameter("temperature", event.target.value === "" ? undefined : Number(event.target.value))} /></label>
                <label className="character-form-field"><span>Top P</span><input type="number" min="0" max="1" step="0.05" value={draft.model_params.top_p ?? ""} onChange={(event) => updateModelParameter("top_p", event.target.value === "" ? undefined : Number(event.target.value))} /></label>
                <label className="character-form-field"><span>最大输出 token</span><input type="number" min="1" max="64000" step="1" value={draft.model_params.max_output_tokens ?? ""} onChange={(event) => updateModelParameter("max_output_tokens", event.target.value === "" ? undefined : Number(event.target.value))} /></label>
                <GlassSelect label="推理强度" density="compact" className="novel-glass-select" value={draft.model_params.reasoning_effort ?? "default"}
                  onValueChange={(value) => updateModelParameter("reasoning_effort", (value === "default" ? undefined : value) as AgentModelParameters["reasoning_effort"])}
                  options={[{ value: "default", label: "使用服务默认值" }, ...["none", "minimal", "low", "medium", "high", "xhigh"].map((value) => ({ value, label: value }))]} />
                <GlassSelect label="失败策略" density="compact" className="novel-glass-select" value={draft.failure_policy}
                  onValueChange={(value) => { if (value) setDraft({ ...draft, failure_policy: value as AgentProfileDraft["failure_policy"] }); }}
                  options={[{ value: "stop", label: "停止任务" }, { value: "continue", label: "继续后续任务" }, { value: "retry", label: "重试任务" }]} />
              </div>
              <label className="agent-profile-enabled"><input type="checkbox" checked={draft.enabled} onChange={(event) => setDraft({ ...draft, enabled: event.target.checked })} /><span>启用此 Agent 配置</span></label>
              <div className="agent-profile-form-actions"><button type="button" className="planning-secondary" onClick={() => setDraft(null)}>取消</button><button type="submit" className="planning-primary" disabled={saving}>{saving ? "正在保存…" : "保存配置"}</button></div>
            </form> : active ? <div className="agent-profile-readonly">
              <div className="agent-profile-actions"><AgentAvatar name={active.name} avatarUrl={active.avatar_url} /><button type="button" className="planning-secondary" disabled={saving} onClick={() => avatarInput.current?.click()}>{saving ? "正在保存…" : "更换头像"}</button>{active.avatar_url && <button type="button" className="planning-secondary" disabled={saving} onClick={() => void saveAvatar(null)}>移除头像</button>}<input ref={avatarInput} type="file" accept="image/png,image/jpeg,image/webp" aria-label="选择 Agent 头像图片" className="sr-only" tabIndex={-1} onChange={(event) => { const file = event.target.files?.[0]; event.target.value = ""; if (file) void saveAvatar(file); }} /></div>
              <p className="planning-footnote">PNG、JPEG、WebP · 最大 2 MB，最多 1200 万像素。自动裁剪为 256px 方形，仅本地保存，不作为模型图片。更换会推进档案版本，未完成运行须重新核对。</p>
              <div className="agent-role-field"><label>角色标识</label><div className="planning-input-like">{active.role}</div></div>
              <div className="agent-role-field"><label>角色描述</label><div className="planning-input-like">{active.description || "尚未填写"}</div></div>
              <div className="agent-role-field"><label>系统指令</label><div className="planning-textarea-like">{active.system_prompt}</div></div>
              {([['work_goal', '工作目标'], ['behavior_constraints', '行为约束'], ['output_format', '输出格式']] as const).map(([field, label]) => <div className="agent-role-field" key={field}><label>{label}</label><div className="planning-textarea-like">{active[field] || "未单独配置 · 沿用系统指令"}</div></div>)}
              <p className="planning-footnote">本轮会话参考：{active.session_memory_enabled ? "接收获准上游产物 · 受全局容量限制" : "已关闭 · 不接收上游产物"}。仅用于固定角色与团队协作。</p>
              {novelId && <AgentMemoryPanel key={`${novelId}:${active.id}:${active.revision}`} novelId={novelId} novelTitle={novelTitle} profileId={active.id} profileRevision={active.revision} shared={active.novel_id === null} canEnable={active.enabled && active.capabilities.includes("read_project")} busy={saving} guard={guard} />}
              <div className="agent-profile-summary-grid"><div><small>所属范围</small><strong>{active.novel_id ? novels.find((novel) => novel.id === active.novel_id)?.title ?? "指定作品" : "全局共享"}</strong></div><div><small>Provider</small><strong>{providers.find((provider) => provider.id === active.provider_id)?.name ?? (active.provider_id ? "Provider 不可用" : "工作区默认")}</strong></div><div><small>模型</small><strong>{active.model || providers.find((provider) => provider.id === active.provider_id)?.model || "使用全局设置"}</strong></div><div><small>资料与工具权限</small><strong>{active.capabilities.length ? active.capabilities.map((capability) => agentCapabilityOptions.find((option) => option.id === capability)?.label ?? capability).join("、") : "默认拒绝 · 未授权作品数据"}</strong></div><div><small>失败策略</small><strong>{{ stop: "停止任务", continue: "继续后续任务", retry: "重试任务" }[active.failure_policy]}</strong></div><div><small>配置版本</small><strong>revision {active.revision}</strong></div><div><small>状态</small><strong>{active.enabled ? "已启用" : "已停用"}</strong></div></div>
              <p className="planning-footnote">新建运行会冻结档案及行为配置；修改配置后，未完成任务会停止并拒收在途结果。已完成成果保留，请核对后新建运行。</p>
            </div> : <p className="planning-empty">选择左侧档案，或新增 Agent 配置开始设置。</p>}
          </Surface>
          <Surface className="agent-policy-card agent-runtime-notice"><div className="planning-panel-title"><div><span className="planning-eyebrow">RUNTIME STATUS</span><h3>配置与运行状态</h3></div><Shield size={17} /></div><p>档案会在新建协作任务时冻结；服务端先按档案权限过滤数据，再与本次手动选择范围取交集。</p><p className="planning-footnote">未获准的前序 Agent 产物不会传给权限范围更窄的后续角色。</p><p className="planning-footnote">协作会话参考按既定顺序保留最后 8 份获准上游产物，合计最多 16000 个输出字符、每份最多 4000 个字符；超限会明确标注截断或省略。完整任务结果仍保存在协作记录中，不等于跨会话或长期记忆。</p></Surface>
        </div>
      </div>
      </>}
    </div>
  );
}

const proposalLabels = { chapter: "章节正文", character: "人物简介", world: "世界设定" } as const;
type ProposalKind = keyof typeof proposalLabels;

function ApprovalsPage({ novelId, novelTitle, notes = [], onNotify, guard, initialProposalId }: Pick<PlanningPageProps, "novelId" | "novelTitle" | "notes" | "onNotify" | "initialProposalId"> & {
  guard: React.RefObject<(() => boolean) | null>;
}) {
  const [tab, setTab] = useState("提案收件箱");
  const [statusFilter, setStatusFilter] = useState<Proposal["status"] | "all">(initialProposalId ? "all" : "pending");
  const linkedProposal = useRef(initialProposalId);
  const [proposals, setProposals] = useState<ProposalInbox["items"]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [pendingCount, setPendingCount] = useState(0);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [reload, setReload] = useState(0);
  const [dirty, setDirty] = useState(false);
  const [pinned, setPinned] = useState<string[]>([]);
  const pageSize = 25;
  const [composeOpen, setComposeOpen] = useState(false);
  const [sourceLoading, setSourceLoading] = useState(false);
  const [sourceRows, setSourceRows] = useState<ProposalSource[]>([]);
  const [sourceTaskId, setSourceTaskId] = useState("");
  const [loadedTaskId, setLoadedTaskId] = useState("");
  const [composeDirty, setComposeDirty] = useState(false);
  const sourceReady = !!sourceTaskId && sourceTaskId === loadedTaskId;
  const [proposalKind, setProposalKind] = useState<ProposalKind>("chapter");
  const [proposalTargetId, setProposalTargetId] = useState("");
  const [chapterRows, setChapterRows] = useState<Chapter[]>([]);
  const [entityRows, setEntityRows] = useState<Entity[]>([]);
  const [evidence, setEvidence] = useState<ProposalEvidence[]>([]);
  const [proposalTitle, setProposalTitle] = useState("");
  const [proposalReason, setProposalReason] = useState("");
  const [proposalContent, setProposalContent] = useState("");
  const [creating, setCreating] = useState(false);
  const forChapter = proposalKind === "chapter";
  const contentLimit = forChapter ? 200000 : 20000;
  const oversized = Array.from(proposalContent).length > contentLimit;
  const targetOptions = forChapter
    ? chapterRows.map(chapter => ({ value: chapter.id, label: chapter.title, revision: chapter.revision }))
    : entityRows.filter(item => item.status !== "已归档" && (item.kind === "角色") === (proposalKind === "character"))
      .map(item => ({ value: item.id, label: item.kind + " · " + item.name, revision: item.revision }));
  const selectedTarget = targetOptions.find(item => item.value === proposalTargetId);
  const canCreate = !creating && !sourceLoading && sourceReady && selectedTarget && !oversized
    && proposalTitle.trim() && proposalContent.trim();
  const sourceRequest = useRef(0);
  const notifyRef = useRef(onNotify);
  notifyRef.current = onNotify;
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError("");
    const query = new URLSearchParams({ offset: String(offset), limit: String(pageSize) });
    if (statusFilter !== "all") query.set("status", statusFilter);
    void api<ProposalInbox>("/novels/" + novelId + "/proposal-inbox?" + query, { signal: controller.signal }).then((result) => {
      if (controller.signal.aborted) return;
      if (!result.items.length && offset > 0) {
        setOffset(Math.max(0, offset - pageSize));
        return;
      }
      setProposals(result.items);
      setTotal(result.total);
      setPendingCount(result.pending_count);
      const linkedId = linkedProposal.current;
      linkedProposal.current = undefined;
      setSelectedId(current => linkedId ?? (result.items.some(item => item.id === current) ? current : result.items[0]?.id ?? null));
    }).catch((failure) => {
      if (!controller.signal.aborted) setError((failure as Error).message);
    }).finally(() => {
      if (!controller.signal.aborted) setLoading(false);
    });
    return () => controller.abort();
  }, [novelId, statusFilter, offset, reload]);
  const canLeaveReview = useCallback(() => {
    if (busy || creating || (dirty && !window.confirm("切换后将放弃当前提案的未提交修改。继续？"))) return false;
    if (composeOpen) {
      if (composeDirty && !window.confirm("关闭后将放弃未保存的提案。继续？")) return false;
      sourceRequest.current++;
      setComposeOpen(false);
      setComposeDirty(false);
    }
    setDirty(false);
    return true;
  }, [busy, creating, dirty, composeOpen, composeDirty]);
  useEffect(() => {
    guard.current = canLeaveReview;
    const warn = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = true; };
    if (dirty || composeDirty || creating || busy) window.addEventListener("beforeunload", warn);
    return () => {
      guard.current = null;
      window.removeEventListener("beforeunload", warn);
    };
  }, [guard, canLeaveReview, dirty, composeDirty, creating, busy]);
  function reviewComplete(replacementId?: string) {
    if (!composeOpen) setPinned((ids) => ids.filter((id) => id !== selectedId));
    setComposeDirty(false);
    setDirty(false);
    if (replacementId) {
      setOffset(0);
      setStatusFilter("pending");
      setSelectedId(replacementId);
    } else {
      setSelectedId(null);
    }
    setReload((value) => value + 1);
  }
  async function openProposalComposer(kind: ProposalKind = "chapter") {
    if (creating || (composeOpen ? kind === proposalKind || (composeDirty && !window.confirm("更换提案类型将放弃当前草稿。继续？"))
      : !canLeaveReview())) return;
    setProposalKind(kind);
    setProposalTargetId("");
    setEvidence([]);
    const requestId = ++sourceRequest.current;
    setComposeDirty(false);
    setLoadedTaskId("");
    setComposeOpen(true);
    setSourceLoading(true);
    setSourceRows([]);
    setSourceTaskId("");
    setProposalContent("");
    setProposalTitle("");
    setProposalReason("");
    try {
      const [sources, novel] = await Promise.all([
        api<ProposalSource[]>(`/novels/${novelId}/proposal-sources?role=${kind === "chapter" ? "writer" : "world"}`),
        api<NovelDetail>(`/novels/${novelId}`),
      ]);
      if (requestId !== sourceRequest.current) return;
      setSourceRows(sources);
      setChapterRows(novel.chapters);
      setEntityRows(novel.entities);
      if (kind === "chapter") setProposalTargetId(novel.chapters.find((chapter) => chapter.status === "写作中")?.id ?? novel.chapters[0]?.id ?? "");
      if (sources[0]) setSourceTaskId(sources[0].task_id);
    } catch (sourceError) {
      if (requestId === sourceRequest.current) onNotify((sourceError as Error).message);
    } finally {
      if (requestId === sourceRequest.current) setSourceLoading(false);
    }
  }
  useEffect(() => {
    if (!composeOpen || !sourceTaskId) return;
    const source = sourceRows.find((item) => item.task_id === sourceTaskId);
    if (!source) return;
    let active = true;
    setProposalTitle("");
    setProposalContent("");
    setProposalReason("");
    setLoadedTaskId("");
    setEvidence([]);
    void api<Run>(`/runs/${source.run_id}`).then((run) => {
      if (!active) return;
      const task = run.tasks.find((item) => item.id === source.task_id);
      if (!task || task.status !== "completed" || !task.output.trim()) {
        throw new Error("该任务产物已不可用，请选择其他任务。");
      }
      setProposalTitle(`${source.agent_name} · ${proposalLabels[proposalKind]}建议`);
      setProposalContent(task.output);
      setProposalReason(source.prompt);
      setLoadedTaskId(source.task_id);
    }).catch((sourceError) => {
      if (active) notifyRef.current((sourceError as Error).message);
    });
    return () => { active = false; };
  }, [composeOpen, sourceRows, sourceTaskId, proposalKind]);
  async function createProposal() {
    if (!canCreate || !selectedTarget) return;
    setCreating(true);
    try {
      const created = await api<Proposal>(`/novels/${novelId}/${forChapter ? "chapters" : "entities"}/${encodeURIComponent(selectedTarget.value)}/proposals`, {
        method: "POST", body: JSON.stringify({
          task_id: sourceTaskId,
          target_revision: selectedTarget.revision,
          title: proposalTitle, reason: proposalReason, suggested_content: proposalContent, evidence,
        }),
      });
      setComposeOpen(false);
      reviewComplete(created.id);
      onNotify("提案已进入收件箱，作品内容尚未修改。");
    } catch (createError) { onNotify((createError as Error).message); } finally { setCreating(false); }
  }
  return (
    <div className="planning-page">
      <PageHeading
        prototype={false}
        connectedLabel={tab + " · 已连接作品"}
        eyebrow="REVIEW DESK · 提案与工作流"
        title="让每项重要改动都有清晰来路"
        description={tab === "工作流" ? `为《${novelTitle}》配置节点、依赖和人工审批，查看每一步的执行结果。` : "审阅《" + novelTitle + "》的 Agent 建议，检查差异后再决定是否写入。"}
        action={tab === "提案收件箱" && <CreateButton disabled={busy || composeOpen} icon={<Plus size={16} />} onClick={() => void openProposalComposer()}>从 Agent 任务创建提案</CreateButton>}
      />
      <div className="story-toolbar">
        <GlassTabs<string>
          aria-label="审批与工作流分区"
          value={tab}
          onValueChange={(next) => { if (next !== tab && canLeaveReview()) setTab(next); }}
          options={[{ value: "提案收件箱", label: "提案收件箱" }, { value: "工作流", label: "工作流画布" }, { value: "审计记录", label: "操作记录" }]}
          className="planning-tabs"
          size="sm"
        />
        {tab === "提案收件箱" && !composeOpen && <div className="story-toolbar-right"><span className="planning-chip">{pendingCount} 项待处理</span>
          <GlassSelect label={<span className="sr-only">提案状态</span>} density="compact" value={statusFilter} onValueChange={(value) => {
            if (!value || value === statusFilter || !canLeaveReview()) return;
            setOffset(0);
            setStatusFilter(value as Proposal["status"] | "all");
          }} options={[{ value: "pending", label: "待审阅" }, { value: "all", label: "全部提案" }, { value: "approved", label: "已批准" }, { value: "revised", label: "已修改" }, { value: "rejected", label: "已拒绝" }, { value: "superseded", label: "已取代" }, { value: "cancelled", label: "已取消" }]} className="novel-glass-select proposal-filter-select" /></div>}
      </div>
      {composeOpen && <Surface className="proposal-compose">
        <div className="planning-panel-title"><div><span className="planning-eyebrow">NEW PROPOSAL</span><h3>从已完成的 Agent 任务建立提案</h3></div><button className="planning-icon-button" disabled={creating} aria-label="关闭提案创建" onClick={canLeaveReview}><span aria-hidden="true">×</span></button></div>
        <GlassTabs<ProposalKind> aria-label="提案类型" size="sm" className="workbench-glass-tabs"
          highlightClassName="workbench-glass-highlight" value={proposalKind} onValueChange={value => void openProposalComposer(value)}
          options={(Object.keys(proposalLabels) as ProposalKind[]).map(value => ({ value, label: proposalLabels[value] }))} />
        {sourceLoading ? <p className="planning-footnote">正在载入已完成任务…</p> : sourceRows.length === 0 ?
          <p className="planning-footnote">当前作品还没有可用的{forChapter ? "写作" : "世界观"}任务。请先在模型协作中完成相应任务。</p>
          : <div className="proposal-compose-grid">
          <div><GlassSelect label="来源 Agent 任务" className="novel-glass-select" density="compact" value={sourceTaskId} disabled={creating} onValueChange={(value) => {
            if (!value || value === sourceTaskId || (composeDirty && !window.confirm("更换来源将覆盖已编辑的提案。继续？"))) return;
            setComposeDirty(false);
            setLoadedTaskId("");
            setSourceTaskId(value);
          }} options={sourceRows.map((source) => ({ value: source.task_id, label: `${source.agent_name} · ${source.prompt.slice(0, 54)}` }))} /></div>
          <div><GlassSelect label={forChapter ? "目标章节" : "目标条目"} className="novel-glass-select" density="compact"
            disabled={creating || !targetOptions.length} value={proposalTargetId || null} placeholder={targetOptions.length ? "请明确选择目标" : "暂无可用条目"}
            onValueChange={value => { if (value) { setProposalTargetId(value); setComposeDirty(true); } }}
            options={targetOptions.map(item => ({ value: item.value, label: item.label + " · v" + item.revision }))} /></div>
          <label className="proposal-compose-wide">提案标题<input value={proposalTitle} disabled={!sourceReady || creating} onChange={(event) => { setComposeDirty(true); setProposalTitle(event.target.value); }} maxLength={160} /></label>
          <label className="proposal-compose-wide">修改原因<textarea value={proposalReason} disabled={!sourceReady || creating} onChange={(event) => { setComposeDirty(true); setProposalReason(event.target.value); }} rows={2} maxLength={4000} /></label>
          <label className="proposal-compose-wide">完整建议稿 · {proposalLabels[proposalKind]}<textarea value={proposalContent} disabled={!sourceReady || creating} onChange={(event) => { setComposeDirty(true); setProposalContent(event.target.value); }} rows={8} /></label>
          {oversized && <p className="proposal-conflict-note proposal-compose-wide" role="alert">建议稿超过 {contentLimit} 字，请缩短后再提交。</p>}
          <ProposalEvidencePicker limit={forChapter ? 100 : 99} key={sourceTaskId} novelId={novelId} chapters={chapterRows} entities={entityRows} notes={notes}
            disabled={!sourceReady || creating} evidence={evidence} onChange={items => { setEvidence(items); setComposeDirty(true); }} />
          <p className="proposal-compose-warning proposal-compose-wide">创建后进入收件箱，批准时才会替换{proposalLabels[proposalKind]}。{!forChapter && "只更新说明，档案、规则和其他字段保持不变。"}请核对完整内容与目标版本。</p>
          <div className="proposal-compose-actions proposal-compose-wide"><button className="planning-secondary" disabled={creating} onClick={canLeaveReview}>取消</button><button className="planning-primary" disabled={!canCreate} onClick={() => void createProposal()}>{creating ? "正在保存…" : "加入待审阅"}</button></div>
        </div>}
      </Surface>}
      {tab === "提案收件箱" && !composeOpen && (
        <div className="approval-layout">
          <Surface className="proposal-list">
            <div className="planning-panel-title">
              <div><span className="planning-eyebrow">PROPOSALS</span><h3>提案收件箱 · {total}</h3></div>
              <button className="planning-icon-button" aria-label="刷新提案列表" disabled={loading || busy} onClick={() => { if (canLeaveReview()) setReload((value) => value + 1); }}><RefreshCw size={15} /></button>
            </div>
            {loading ? <Surface className="proposal-empty-state">正在载入提案…</Surface> : error ? <Surface className="proposal-empty-state">{error}</Surface> : proposals.length ? <GlassTabs<string>
              aria-label="提案收件箱列表"
              orientation="vertical"
              size="sm"
              value={String(selectedId)}
              onValueChange={(id) => { if (selectedId !== id && canLeaveReview()) setSelectedId(id); }}
              className="proposal-inbox-glass workbench-glass-tabs"
              highlightClassName="workbench-glass-highlight"
              options={proposals.map((item) => ({
                value: String(item.id),
                "aria-label": item.title,
                label: (
                  <span className="proposal-inbox-option">
                    <span className="proposal-agent-icon"><Sparkles size={15} /></span>
                  <span className="proposal-inbox-copy"><strong>{item.title}</strong><small>{{ chapter_body: "正文", character_content: "人物", world_content: "设定" }[item.change_type]} · {item.agent_name} · {new Date(item.created_at).toLocaleString("zh-CN")}</small></span>
                    <span className={"proposal-badge " + item.status}>{({ pending: "待审阅", approved: "已批准", revised: "已修改", rejected: "已拒绝", superseded: "已取代", cancelled: "已取消" }[item.status])}</span>
                  </span>
                ),
              }))}
            /> : <Surface className="proposal-empty-state">当前筛选条件下没有提案。</Surface>}
            {!loading && !error && total > pageSize && <nav className="proposal-pager" aria-label="提案分页">
              <button className="planning-secondary" disabled={busy || !offset} onClick={() => { if (canLeaveReview()) setOffset(offset - pageSize); }}>上一页</button>
              <span>{offset + 1}–{Math.min(offset + pageSize, total)} / {total}</span>
              <button className="planning-secondary" disabled={busy || offset + pageSize >= total} onClick={() => { if (canLeaveReview()) setOffset(offset + pageSize); }}>下一页</button>
            </nav>}
          </Surface>
          <div className="proposal-review-stack">
          {initialProposalId && selectedId === initialProposalId && !loading && !proposals.some(item => item.id === selectedId) &&
            <p className="planning-footnote">已打开协作记录关联的提案，不在当前列表页内。</p>}
          {pinned.length > 0 && <Surface className="proposal-pins">
            <div className="planning-panel-title"><h3>对照提案 · {pinned.length} / 3</h3><span className="planning-footnote">仅审阅下方当前项</span></div>
            <div className="proposal-pin-grid">{pinned.map((id) => <ProposalPin key={id + ":" + reload} novelId={novelId} proposalId={id}
              selected={selectedId === id} onRemove={() => setPinned((ids) => ids.filter((item) => item !== id))}
              onSelect={() => { if (canLeaveReview()) setSelectedId(id); }} />)}</div>
          </Surface>}
          <Surface className="proposal-detail">{selectedId && !error && !loading ?
            <ProposalReview key={selectedId} novelId={novelId} proposalId={selectedId} onNotify={onNotify}
              onBusy={setBusy} onDirty={setDirty} onComplete={reviewComplete}
              pinned={pinned.includes(selectedId)} full={pinned.length >= 3}
              onPin={() => setPinned((ids) => ids.includes(selectedId) ? ids.filter((id) => id !== selectedId) : [...ids, selectedId].slice(0, 3))} /> :
            <div className="proposal-empty-state">{loading ? "正在载入…" : "选择左侧提案查看差异与审批操作。"}</div>}
          </Surface>
          </div>
        </div>
      )}
      {tab === "工作流" && <WorkflowDesigner novelId={novelId} onNotify={onNotify}
        renderRuns={workflow => <WorkflowRuns workflow={workflow} onNotify={onNotify} />} />}
      {tab === "审计记录" && <NovelAudit novelId={novelId} onNotify={onNotify} />}
    </div>
  );
}

function BlueprintPage({ novelId, novelTitle, onNotify, guard }: Pick<PlanningPageProps, "novelId" | "novelTitle" | "onNotify"> & {
  guard: React.RefObject<(() => boolean) | null>;
}) {
  return <div className="planning-page">
    <PageHeading eyebrow="BOOK BLUEPRINT · 整书蓝图" title="从一个灵感搭起整本书的骨架"
      description={novelId ? "为《" + novelTitle + "》分阶段生成草稿，逐项审阅后发布独立的正式框架。" : "关联书籍后即可创建蓝图。"}
      prototype={false} connectedLabel={novelId ? "整书蓝图 · 已关联作品" : "整书蓝图 · 未关联作品"} />
    <BlueprintStudio novelId={novelId} novelTitle={novelTitle} onNotify={onNotify} guard={guard} />
  </div>;
}

type InsightSection = "stats" | "volumes" | "reports";

function InsightsPage({ novelId, novelTitle, onNotify, guard }: Pick<PlanningPageProps, "novelId" | "novelTitle" | "onNotify"> & {
  guard: React.RefObject<(() => boolean) | null>;
}) {
  const [section, setSection] = useState<InsightSection>("stats");
  const description = {
    stats: "核对《" + novelTitle + "》的写作趋势、人物出场、剧情进度与章节依据。",
    volumes: "整理《" + novelTitle + "》的卷名、摘要和章节归属，保留原稿与章节顺序。",
    reports: "为《" + novelTitle + "》选择分析范围与 Agent，核对来源并对比历次建议。",
  }[section];
  return <div className="planning-page">
    <PageHeading eyebrow="STORY INTELLIGENCE · 分析与研究" title="创作分析中心"
      description={novelId ? description : "选择作品后查看创作数据。"}
      prototype={false} connectedLabel={novelId ? "创作数据 · 已关联作品" : "创作数据 · 未关联作品"} />
    <div className="story-toolbar">
      <GlassTabs<InsightSection> aria-label="创作分析分区" className="workbench-glass-tabs insights-sections"
        highlightClassName="workbench-glass-highlight" size="sm" value={section}
        onValueChange={next => { if (next !== section && guard.current?.() !== false) setSection(next); }}
        options={[
          { value: "stats", label: "创作统计", icon: <Activity size={14} /> },
          { value: "volumes", label: "卷结构", icon: <Layers size={14} /> },
          { value: "reports", label: "Agent 报告", icon: <Sparkles size={14} /> },
        ]} />
    </div>
    {section === "stats" && <InsightsWorkspace novelId={novelId} onNotify={onNotify} />}
    {section === "volumes" && <VolumePlanner novelId={novelId} onNotify={onNotify} guard={guard} />}
    {section === "reports" && <AnalysisReports novelId={novelId} onNotify={onNotify} guard={guard} />}
  </div>;
}
