"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  ArrowRight,
  ArrowUpRight,
  AlertCircle,
  BarChart3,
  BookOpen,
  Brain,
  CalendarDays,
  Check,
  CheckCircle2,
  ChevronDown,
  Clock3,
  Compass,
  FileText,
  GitBranch,
  Globe2,
  Layers,
  Lightbulb,
  Map,
  MoreHorizontal,
  Network,
  Plus,
  Search,
  Trash2,
  Shield,
  Sparkles,
  Target,
  UserRound,
  Users,
  Wand2,
  Workflow,
} from "lucide-react";
import { GlassTabs } from "@/components/liquid-glass/glass-tabs";
import { GlassSelect } from "@/components/liquid-glass/glass-select";
import { CreateButton } from "@/components/create-button";
import { MarkdownContent } from "@/components/markdown-content";
import { CharacterProfilePanel } from "@/components/character-profile-panel";
import { api, type Chapter, type Entity, type EntityVersion, type Novel, type NovelDetail, type OceanProfile } from "@/lib/api";

export type PlanningView =
  | "characters"
  | "map"
  | "plot"
  | "studio"
  | "approvals"
  | "blueprint"
  | "insights";

type PlanningPageProps = {
  view: PlanningView;
  novels: Novel[];
  novelId: string;
  novelTitle: string;
  onSelectNovel: (novelId: string) => void;
  onNotify: (message: string) => void;
};

const prototypeMessage = "界面原型：交互仅在当前页面预览，尚未接入持久化。";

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

export function PlanningPage({ view, novels, novelId, novelTitle, onSelectNovel, onNotify }: PlanningPageProps) {
  const common = { novelTitle, onNotify };
  let page: React.ReactNode;
  switch (view) {
    case "characters":
      page = <CharactersPage key={novelId} {...common} novels={novels} novelId={novelId} />;
      break;
    case "map":
      page = <WorldMapPage {...common} />;
      break;
    case "plot":
      page = <StoryStructurePage {...common} />;
      break;
    case "studio":
      page = <AgentStudioPage {...common} />;
      break;
    case "approvals":
      page = <ApprovalsPage {...common} />;
      break;
    case "blueprint":
      page = <BlueprintPage {...common} />;
      break;
    case "insights":
      page = <InsightsPage {...common} />;
      break;
  }

  return (
    <div className="planning-workspace">
      <div className="planning-book-context">
        <label htmlFor="planning-book-select"><BookOpen size={14} />关联书籍</label>
        <GlassSelect label={<span className="sr-only">选择关联书籍</span>} value={novelId || null} placeholder="暂无作品" disabled={!novels.length} onValueChange={value => value && onSelectNovel(value)} options={novels.map((novel, index) => ({ value: novel.id, label: `${novel.title}${novel.archived ? "（已归档）" : index === 0 ? "（默认）" : ""}` }))} className="novel-glass-select planning-book-glass-select" />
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
}: {
  eyebrow: string;
  title: string;
  description: string;
  action?: React.ReactNode;
  prototype?: boolean;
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
          <span />{prototype ? "界面原型 · 示例数据" : "人物工作台 · 已连接作品"}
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

function CharactersPage({ novelTitle, novels, novelId, onNotify }: Pick<PlanningPageProps, "novelTitle" | "onNotify" | "novels" | "novelId">) {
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
      {appearanceDraft && <div className="character-domain-edit-form"><CharacterFieldSelect label="记录类型" value={appearanceDraft.appearance_type} onChange={(value) => setAppearanceDraft({ ...appearanceDraft, appearance_type: value as CharacterAppearanceRecord["appearance_type"] })} options={[{ value: "actual", label: "已发生的出场" }, { value: "planned", label: "计划中的出场" }]} /><CharacterFieldSelect label="关联章节" value={appearanceDraft.chapter_id ?? ""} onChange={(value) => setAppearanceDraft({ ...appearanceDraft, chapter_id: value || null })} options={[{ value: "", label: "以故事时间作为锚点" }, ...chapterOptions]} /><CharacterFieldSelect label="关联剧情事件" value={appearanceDraft.event_entity_id ?? ""} onChange={(value) => setAppearanceDraft({ ...appearanceDraft, event_entity_id: value || null })} options={[{ value: "", label: "暂不关联事件" }, ...entities.filter((entity) => ["事件", "剧情节点"].includes(entity.kind)).map((entity) => ({ value: entity.id, label: entity.name }))]} /><label className="character-form-field"><span>故事时间</span><input maxLength={120} value={appearanceDraft.story_time} onChange={(event) => setAppearanceDraft({ ...appearanceDraft, story_time: event.target.value })} placeholder="若未选章节，请填写故事时间" /></label><label className="character-form-field"><span>场景身份</span><input maxLength={300} value={appearanceDraft.role_in_scene} onChange={(event) => setAppearanceDraft({ ...appearanceDraft, role_in_scene: event.target.value })} placeholder="人物在本场景中的作用" /></label><label className="character-form-field"><span>场景与剧情摘要</span><textarea maxLength={3000} rows={3} value={appearanceDraft.summary} onChange={(event) => setAppearanceDraft({ ...appearanceDraft, summary: event.target.value })} placeholder="记录出场内容或计划节点" /></label><div className="character-domain-edit-actions"><button className="planning-secondary" disabled={saving} onClick={() => { setAppearanceDraft(null); setAppearanceEditingId(null); }}>取消</button><CreateButton size="sm" disabled={saving || (!appearanceDraft.chapter_id && !appearanceDraft.story_time.trim())} onClick={() => void saveAppearance()}>{saving ? "保存中…" : "保存出场"}</CreateButton></div></div>}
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

type MapPlace = { id: string; name: string; kind: string; x: number; y: number; summary: string };

function WorldMapPage({ novelTitle, onNotify }: Pick<PlanningPageProps, "novelTitle" | "onNotify">) {
  const places: MapPlace[] = [
    { id: "old-post", name: "月光邮局", kind: "核心地点", x: 52, y: 50, summary: "临海旧街上的小邮局，夜间仍会收到未寄出的信。" },
    { id: "clock", name: "停摆钟楼", kind: "地标", x: 76, y: 29, summary: "钟面永远停在 23:17，内部留有旧城档案。" },
    { id: "market", name: "潮汐集市", kind: "街区", x: 29, y: 28, summary: "每逢大潮开放，摊位交换旧物与传闻。" },
    { id: "ferry", name: "雾港渡口", kind: "交通节点", x: 23, y: 72, summary: "凌晨最后一班船会载着没有姓名的乘客。" },
    { id: "archive", name: "海雾档案室", kind: "秘密地点", x: 72, y: 70, summary: "保存着旧街区搬迁前的信件和地图。" },
  ];
  const [selectedId, setSelectedId] = useState("old-post");
  const [layers, setLayers] = useState(["地点", "人物", "剧情线"]);
  const [mapMode, setMapMode] = useState("区域图");
  const [query, setQuery] = useState("");
  const selected = places.find((place) => place.id === selectedId) ?? places[0];
  const visible = places.filter((place) => place.name.includes(query));
  function toggleLayer(layer: string) { setLayers((items) => items.includes(layer) ? items.filter((item) => item !== layer) : [...items, layer]); }

  return (
    <div className="planning-page">
      <PageHeading eyebrow="WORLD ATLAS · 世界地图" title="把故事发生的地方连起来" description={`《${novelTitle}》的地点、区域规则与剧情关联地图。`} action={<CreateButton onClick={() => onNotify(prototypeMessage)}>新增地点</CreateButton>} />
      <div className="world-map-layout">
        <Surface className="world-map-sidebar">
          <div className="planning-panel-title"><div><span className="planning-eyebrow">ATLAS</span><h2>雾港旧城区</h2></div><button className="planning-icon-button" aria-label="地图选项"><MoreHorizontal size={17} /></button></div>
          <GlassTabs<string>
            aria-label="地图视图"
            value={mapMode}
            onValueChange={setMapMode}
            options={[{ value: "区域图", label: "区域图", icon: <Map size={14} /> }, { value: "地点", label: "地点", icon: <Globe2 size={14} /> }]}
            className="world-map-tabs workbench-glass-tabs"
            highlightClassName="workbench-glass-highlight"
            size="sm"
          />
          <label className="planning-search"><Search size={15} /><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="搜索地点" /></label>
          <GlassTabs<string>
            aria-label="地图地点列表"
            orientation="vertical"
            size="sm"
            value={visible.some((place) => place.id === selectedId) ? selectedId : null}
            onValueChange={setSelectedId}
            className="map-place-list map-place-selection workbench-glass-tabs"
            highlightClassName="workbench-glass-highlight"
            options={visible.map((place) => ({
              value: place.id,
              "aria-label": place.name,
              label: <span className="map-place-glass-option"><span className="map-place-symbol"><Map size={14} /></span><span><strong>{place.name}</strong><small>{place.kind}</small></span><ChevronDown size={13} /></span>,
            }))}
          />
          <div className="map-layer-control"><span className="planning-eyebrow">图层</span>{["地点", "人物", "剧情线"].map((layer) => <button key={layer} className="workbench-glass-toggle" aria-pressed={layers.includes(layer)} onClick={() => toggleLayer(layer)}><span className={`planning-checkbox ${layers.includes(layer) ? "checked" : ""}`}>{layers.includes(layer) && <Check size={11} />}</span>{layer}<small>{layer === "地点" ? "12" : layer === "人物" ? "8" : "4"}</small></button>)}</div>
        </Surface>
        <Surface className="world-map-board"><div className="map-board-toolbar"><div><span className="planning-eyebrow">FOG HARBOR · 旧城区</span><strong>区域图 · v0.4 草稿</strong></div><div><button className="planning-secondary"><Layers size={14} />图层</button><button className="planning-icon-button" aria-label="地图更多操作"><MoreHorizontal size={17} /></button></div></div><div className="map-canvas"><div className="map-water-label">东湾 · 潮汐海域</div><div className="map-region-label region-one">旧港街区</div><div className="map-region-label region-two">雾桥以北</div><svg viewBox="0 0 900 600" preserveAspectRatio="none" aria-hidden="true"><path className="map-coastline" d="M560 0 C505 115 655 167 570 265 C505 345 655 395 560 600"/><path className="map-road" d="M95 440 C240 390 260 270 410 280 S670 300 785 150"/><path className="map-road secondary" d="M160 120 C275 175 330 235 440 280 S535 395 725 470"/><path className="map-route" d="M265 420 C355 360 415 325 475 290 S610 205 685 170"/></svg>{places.map((place) => <button key={place.id} className={`map-marker ${selectedId === place.id ? "active" : ""}`} style={{ left: `${place.x}%`, top: `${place.y}%` }} onClick={() => setSelectedId(place.id)}><span><Map size={13} /></span><small>{place.name}</small></button>)}<div className="map-compass"><Compass size={18} /><small>N</small></div><div className="map-scale">0 ─────── 500 m</div></div><div className="map-board-footer"><span>地图比例 1 : 12,000</span><span>最近编辑 · 2 小时前</span><button onClick={() => onNotify(prototypeMessage)}>打开地图编辑器 <ArrowRight size={13} /></button></div></Surface>
        <Surface className="map-inspector"><div className="planning-panel-title"><div><span className="planning-eyebrow">PLACE DETAIL</span><h2>{selected.name}</h2></div><button className="planning-icon-button" aria-label="地点操作"><MoreHorizontal size={17} /></button></div><span className="planning-chip">{selected.kind}</span><p className="map-inspector-summary">{selected.summary}</p><div className="map-inspector-section"><span>出现于</span><strong>第 1、3、6 章</strong></div><div className="map-inspector-section"><span>关联人物</span><strong>林深 · 沈知遥</strong></div><div className="map-inspector-section"><span>关联规则</span><strong>潮汐时邮局灯会亮起</strong></div><button className="planning-text-button" onClick={() => onNotify(prototypeMessage)}>查看关联内容 <ArrowRight size={13} /></button></Surface>
      </div>
      <PrototypeNote />
    </div>
  );
}

type StoryTab = "剧情图" | "时间线" | "伏笔";

function StoryStructurePage({ novelTitle, onNotify }: Pick<PlanningPageProps, "novelTitle" | "onNotify">) {
  const [tab, setTab] = useState<StoryTab>("剧情图");
  const [selectedNode, setSelectedNode] = useState(2);
  const [timeMode, setTimeMode] = useState("叙事时间");
  const [foreshadowing, setForeshadowing] = useState([
    { id: 1, title: "邮戳上的日期早于邮局建成", chapter: "第 1 章 · 雨夜来信", status: "已埋下", tone: "violet" },
    { id: 2, title: "沈知遥始终不说自己的住址", chapter: "第 3 章 · 潮汐集市", status: "待回收", tone: "sand" },
    { id: 3, title: "修表匠认得那种信封折法", chapter: "第 5 章 · 停摆钟楼", status: "已呼应", tone: "green" },
  ]);
  const nodes = [
    { id: 1, title: "雨夜来信", kind: "开端", summary: "无名信第一次送达旧邮局。", x: 5, y: 12 },
    { id: 2, title: "潮汐集市", kind: "转折", summary: "林深发现邮戳来自尚未建成的街区。", x: 30, y: 41 },
    { id: 3, title: "停摆钟楼", kind: "线索", summary: "沈知遥留下被涂改的旧地图。", x: 58, y: 14 },
    { id: 4, title: "未寄出的信", kind: "高潮", summary: "主角必须决定是否拆开最后一封信。", x: 74, y: 57 },
  ];
  const active = nodes.find((node) => node.id === selectedNode) ?? nodes[0];
  function markForeshadow(id: number) { setForeshadowing((items) => items.map((item) => item.id === id ? { ...item, status: item.status === "待回收" ? "已呼应" : "待回收" } : item)); }

  return (
    <div className="planning-page">
      <PageHeading eyebrow="STORY STRUCTURE · 剧情与时间" title="追踪故事如何一步步改变" description={`《${novelTitle}》的剧情节点、多重时间线与伏笔状态。`} action={<CreateButton onClick={() => onNotify(prototypeMessage)}>添加节点</CreateButton>} />
      <div className="story-toolbar"><GlassTabs<StoryTab> aria-label="剧情工作台分区" value={tab} onValueChange={setTab} options={[{ value: "剧情图", label: "剧情图", icon: <GitBranch size={14} /> }, { value: "时间线", label: "时间线", icon: <Clock3 size={14} /> }, { value: "伏笔", label: "伏笔追踪", icon: <Lightbulb size={14} /> }]} className="planning-tabs" size="sm" /><div className="story-toolbar-right"><span className="planning-chip">第一卷 · 草稿</span><button className="planning-secondary" onClick={() => onNotify(prototypeMessage)}>版本记录 <ChevronDown size={13} /></button></div></div>
      {tab === "剧情图" && <div className="plot-layout"><Surface className="plot-board"><div className="plot-board-toolbar"><div><span className="planning-eyebrow">PLOT CANVAS</span><strong>主线 · 4 个节点</strong></div><div><button className="planning-secondary">全部节点<ChevronDown size={13} /></button><button className="planning-icon-button" aria-label="剧情图选项"><MoreHorizontal size={17} /></button></div></div><div className="plot-canvas"><svg viewBox="0 0 900 500" preserveAspectRatio="none" aria-hidden="true"><defs><marker id="plot-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M0 0 L10 5 L0 10 z" /></marker></defs><path d="M185 160 C260 160 265 235 340 235"/><path d="M450 235 C520 235 510 150 585 150"/><path d="M680 175 C730 210 690 310 755 325"/></svg>{nodes.map((node) => <button key={node.id} className={`plot-node node-${node.kind} ${selectedNode === node.id ? "active" : ""}`} style={{ left: `${node.x}%`, top: `${node.y}%` }} onClick={() => setSelectedNode(node.id)}><span>{node.kind}</span><strong>{node.title}</strong><small>{node.summary}</small><i><MoreHorizontal size={14} /></i></button>)}</div><div className="plot-board-footer"><span><span className="planning-dot" />自动保存 · 原型</span><span>缩放 100%</span><CreateButton size="sm" onClick={() => onNotify(prototypeMessage)}>新增分支</CreateButton></div></Surface><Surface className="plot-inspector"><div className="planning-panel-title"><div><span className="planning-eyebrow">NODE INSPECTOR</span><h3>{active.title}</h3></div><button className="planning-icon-button" aria-label="节点选项"><MoreHorizontal size={17} /></button></div><span className="planning-chip">{active.kind}</span><p>{active.summary}</p><div className="plot-inspector-field"><span>前置节点</span><strong>{active.id === 1 ? "无 · 故事起点" : "雨夜来信"}</strong></div><div className="plot-inspector-field"><span>影响人物</span><strong>林深、沈知遥</strong></div><div className="plot-inspector-field"><span>世界状态</span><strong>旧邮局 · 线索出现</strong></div><button className="planning-secondary planning-full-button" onClick={() => onNotify(prototypeMessage)}>查看关联正文 <ArrowRight size={13} /></button></Surface></div>}
      {tab === "时间线" && <TimelineView mode={timeMode} onChangeMode={setTimeMode} onNotify={onNotify} />}
      {tab === "伏笔" && <div className="foreshadow-layout"><Surface><div className="planning-panel-title"><div><span className="planning-eyebrow">FORESHADOWING</span><h3>伏笔状态</h3></div><CreateButton size="sm" onClick={() => onNotify(prototypeMessage)}>记录伏笔</CreateButton></div><div className="foreshadow-list">{foreshadowing.map((item) => <article key={item.id} className="foreshadow-item"><span className={`foreshadow-icon tone-${item.tone}`}><Lightbulb size={16} /></span><div><strong>{item.title}</strong><small>{item.chapter}</small></div><button className={`foreshadow-status status-${item.status}`} onClick={() => markForeshadow(item.id)}>{item.status}<ChevronDown size={12} /></button></article>)}</div></Surface><Surface className="foreshadow-summary"><span className="planning-eyebrow">回收节奏</span><strong>2 <small>/ 3</small></strong><p>已有 2 条伏笔完成呼应，还有 1 条等待后续章节回收。</p><div className="planning-progress"><span style={{ width: "66%" }} /></div><button className="planning-text-button" onClick={() => onNotify(prototypeMessage)}>查看伏笔关系图 <ArrowRight size={13} /></button></Surface></div>}
      <PrototypeNote />
    </div>
  );
}

function TimelineView({ mode, onChangeMode, onNotify }: { mode: string; onChangeMode: (mode: string) => void; onNotify: (message: string) => void }) {
  const items = [{ date: "04.12", title: "无名信第一次送达", type: "世界时间", tag: "主线事件" }, { date: "04.10", title: "沈知遥抵达雾港", type: "叙事时间", tag: "人物出场" }, { date: "03.28", title: "旧邮局停止营业", type: "创作时间", tag: "背景事件" }, { date: "04.14", title: "钟楼时针停在 23:17", type: "世界时间", tag: "伏笔线索" }];
  return (
    <div className="timeline-layout">
      <Surface className="timeline-main">
        <div className="planning-panel-title"><div><span className="planning-eyebrow">MULTI TIMELINE</span><h3>事件发生顺序</h3></div><CreateButton size="sm" onClick={() => onNotify(prototypeMessage)}>新建事件</CreateButton></div>
        <GlassTabs<string>
          aria-label="时间线模式"
          value={mode}
          onValueChange={onChangeMode}
          options={["世界时间", "叙事时间", "创作时间"].map((item) => ({ value: item, label: item }))}
          className="timeline-mode-select workbench-glass-tabs"
          highlightClassName="workbench-glass-highlight"
          size="sm"
        />
        <div className="story-timeline-list">{items.map((item, index) => <div key={item.title} className="story-timeline-row"><time>{item.date}</time><span className={`timeline-dot dot-${index}`} /><div><span className="planning-eyebrow">{item.type}</span><strong>{item.title}</strong></div><span className="planning-chip">{item.tag}</span><button className="planning-icon-button" aria-label={"查看" + item.title}><ArrowUpRight size={15} /></button></div>)}</div>
      </Surface>
      <Surface className="timeline-aside"><span className="planning-eyebrow">时间差异提醒</span><div className="time-alert"><Clock3 size={16} /><p>“沈知遥抵达雾港”的叙事时间早于“无名信第一次送达”，请确认这是有意安排。</p></div><div className="timeline-aside-stat"><span>已记录事件</span><strong>18</strong></div><div className="timeline-aside-stat"><span>未关联剧情线</span><strong>3</strong></div></Surface>
    </div>
  );
}

function AgentStudioPage({ novelTitle, onNotify }: Pick<PlanningPageProps, "novelTitle" | "onNotify">) {
  const [selectedId, setSelectedId] = useState("planner");
  const [agents, setAgents] = useState([
    { id: "planner", name: "故事架构师", role: "规划章节结构、冲突与节奏", icon: "构", status: true, color: "violet" },
    { id: "world", name: "世界观守护者", role: "核对规则、地点与人物认知", icon: "界", status: true, color: "green" },
    { id: "writer", name: "文字创作者", role: "按作者要求撰写正文草稿", icon: "写", status: true, color: "sand" },
    { id: "editor", name: "文学审校师", role: "检查节奏、动机与语言重复", icon: "校", status: false, color: "rose" },
  ]);
  const active = agents.find((agent) => agent.id === selectedId) ?? agents[0];
  const [section, setSection] = useState("团队配置");
  function toggleAgent(id: string) { setAgents((items) => items.map((agent) => agent.id === id ? { ...agent, status: !agent.status } : agent)); }
  return (
    <div className="planning-page">
      <PageHeading eyebrow="AGENT STUDIO · 协作团队" title="组建理解这部作品的创作团队" description={`为《${novelTitle}》配置 Agent 角色、模型与工具权限。`} action={<CreateButton onClick={() => onNotify(prototypeMessage)}>添加 Agent</CreateButton>} />
      <div className="studio-toolbar"><div className="studio-workspace-select"><span className="planning-eyebrow">当前团队</span><strong>雾港创作组 <ChevronDown size={14} /></strong></div><GlassTabs<string> aria-label="Agent 工作室分区" value={section} onValueChange={setSection} options={[{ value: "团队配置", label: "团队配置" }, { value: "模型连接", label: "模型连接" }, { value: "权限策略", label: "权限策略" }, { value: "记忆与知识", label: "记忆与知识" }]} className="planning-tabs" size="sm" /></div>
      <div className="agent-studio-layout"><Surface className="agent-studio-roster"><div className="planning-panel-title"><div><span className="planning-eyebrow">TEAM MEMBERS</span><h3>团队成员 <small>{agents.filter((agent) => agent.status).length} 位启用</small></h3></div><button className="planning-icon-button" aria-label="Agent 团队菜单"><MoreHorizontal size={17} /></button></div>{agents.map((agent) => <button key={agent.id} className={`agent-studio-card ${selectedId === agent.id ? "selected" : ""}`} onClick={() => setSelectedId(agent.id)}><span className={`agent-studio-avatar avatar-${agent.color}`}>{agent.icon}</span><span className="agent-studio-card-copy"><strong>{agent.name}</strong><small>{agent.role}</small></span><span className={`planning-switch ${agent.status ? "on" : ""}`} onClick={(event) => { event.stopPropagation(); toggleAgent(agent.id); }} role="switch" aria-checked={agent.status} tabIndex={0} /></button>)}<CreateButton size="sm" className="agent-create-action w-full justify-center rounded-xl" onClick={() => onNotify(prototypeMessage)}>创建自定义角色</CreateButton></Surface><div className="agent-studio-detail"><Surface className="agent-config-card"><div className="planning-panel-title"><div><span className="planning-eyebrow">ROLE CONFIGURATION</span><h3>{section === "团队配置" ? active.name : section}</h3></div><button className="planning-secondary" onClick={() => onNotify(prototypeMessage)}>编辑配置</button></div>{section === "团队配置" ? <><div className="agent-role-field"><label>角色目标</label><div className="planning-input-like">{active.role}</div></div><div className="agent-role-field"><label>系统指令</label><div className="planning-textarea-like">你是《{novelTitle}》的{active.name}。优先依据已确认的设定和正文证据工作。对缺少证据的内容提出问题，不擅自覆盖作者的正式内容。</div></div><div className="agent-role-field"><label>本轮输入范围</label><div className="context-chip-row"><span><BookOpen size={13} />作品简介</span><span><FileText size={13} />最近 3 章</span><span><Globe2 size={13} />已确认设定</span><button onClick={() => onNotify(prototypeMessage)}>自定义 <Plus size={12} /></button></div></div></> : <StudioSection section={section} onNotify={onNotify} />}</Surface><Surface className="agent-policy-card"><div className="planning-panel-title"><div><span className="planning-eyebrow">SAFE EXECUTION</span><h3>操作权限</h3></div><Shield size={17} /></div><div className="permission-row"><span><strong>读取作品资料</strong><small>仅限当前项目与选定上下文</small></span><span className="planning-switch on" role="switch" aria-checked="true" /></div><div className="permission-row"><span><strong>提出内容修改</strong><small>以提案形式提交给作者审阅</small></span><span className="planning-switch on" role="switch" aria-checked="true" /></div><div className="permission-row"><span><strong>直接改写正文</strong><small>高风险操作默认关闭</small></span><span className="planning-switch" role="switch" aria-checked="false" /></div><p className="planning-footnote">权限将在后端执行校验；此页面仅展示策略结构。</p></Surface></div></div><PrototypeNote />
    </div>
  );
}

function StudioSection({ section, onNotify }: { section: string; onNotify: (message: string) => void }) {
  if (section === "模型连接") return <div className="provider-grid"><div className="provider-card provider-active"><span className="provider-mark">O</span><strong>OpenAI 兼容接口</strong><small>默认 Provider · 已配置</small><button onClick={() => onNotify(prototypeMessage)}>管理连接 <ArrowRight size={12} /></button></div><div className="provider-card"><span className="provider-mark provider-muted">+</span><strong>添加 Provider</strong><small>Anthropic · 本地模型 · 更多</small><CreateButton size="sm" className="provider-create-action" onClick={() => onNotify(prototypeMessage)}>添加连接</CreateButton></div></div>;
  if (section === "权限策略") return <div className="policy-preview"><p>每个工具调用由服务端单独检查项目成员身份、角色策略和本次任务授权。</p><div><Shield size={16} /><span><strong>作者确认</strong><small>写入正文、删除资料、批量操作</small></span><span className="planning-chip">需要审批</span></div><div><Shield size={16} /><span><strong>只读上下文</strong><small>读取正文、设定、人物与研究资料</small></span><span className="planning-chip">按项目授权</span></div></div>;
  return <div className="memory-preview"><div><Layers size={16} /><span><strong>短期任务记忆</strong><small>本轮提案与 Agent 交接摘要</small></span><button onClick={() => onNotify(prototypeMessage)}>设置</button></div><div><Globe2 size={16} /><span><strong>作品知识库</strong><small>已确认的规则、人物与地点条目</small></span><button onClick={() => onNotify(prototypeMessage)}>管理</button></div><div><FileText size={16} /><span><strong>引用范围</strong><small>仅包含作者选定或明确允许的资料</small></span><button onClick={() => onNotify(prototypeMessage)}>查看</button></div></div>;
}

function ApprovalsPage({ novelTitle, onNotify }: Pick<PlanningPageProps, "novelTitle" | "onNotify">) {
  const [tab, setTab] = useState("提案收件箱");
  const [selectedId, setSelectedId] = useState(1);
  const [proposals, setProposals] = useState([
    { id: 1, title: "补充沈知遥的出场动机", agent: "故事架构师", time: "今天 10:42", status: "待审阅", impact: "人物 · 沈知遥", summary: "在第三章加入她寻找旧街地图的具体理由，使人物行动与主线线索建立因果关系。" },
    { id: 2, title: "修正邮局营业时间冲突", agent: "世界观守护者", time: "昨天 16:08", status: "待审阅", impact: "设定 · 月光邮局", summary: "第二章与第四章对邮局开门时间的描述不一致。建议以夜间营业规则统一。" },
    { id: 3, title: "第一卷章节节奏建议", agent: "文学审校师", time: "昨天 14:21", status: "已批准", impact: "剧情 · 第一卷", summary: "将线索揭示分散至三个章节，给人物决定留出更多篇幅。" },
  ]);
  const proposal = proposals.find((item) => item.id === selectedId) ?? proposals[0];
  function updateStatus(status: string) { setProposals((items) => items.map((item) => item.id === selectedId ? { ...item, status } : item)); }
  return (
    <div className="planning-page">
      <PageHeading
        eyebrow="REVIEW DESK · 提案与工作流"
        title="让每项重要改动都有清晰来路"
        description={"审阅《" + novelTitle + "》的 Agent 建议，检查差异后再决定是否写入。"}
        action={<CreateButton icon={<Workflow size={16} />} onClick={() => onNotify(prototypeMessage)}>新建工作流</CreateButton>}
      />
      <div className="story-toolbar">
        <GlassTabs<string>
          aria-label="审批与工作流分区"
          value={tab}
          onValueChange={setTab}
          options={[{ value: "提案收件箱", label: "提案收件箱" }, { value: "工作流", label: "工作流画布" }, { value: "审计记录", label: "操作记录" }]}
          className="planning-tabs"
          size="sm"
        />
        <div className="story-toolbar-right"><span className="planning-chip">2 项待处理</span><button className="planning-secondary">全部筛选 <ChevronDown size={13} /></button></div>
      </div>
      {tab === "提案收件箱" && (
        <div className="approval-layout">
          <Surface className="proposal-list">
            <div className="planning-panel-title">
              <div><span className="planning-eyebrow">PROPOSALS</span><h3>待审阅的提案</h3></div>
              <button className="planning-icon-button" aria-label="提案列表选项"><MoreHorizontal size={17} /></button>
            </div>
            <GlassTabs<string>
              aria-label="提案收件箱列表"
              orientation="vertical"
              size="sm"
              value={String(selectedId)}
              onValueChange={(id) => setSelectedId(Number(id))}
              className="proposal-inbox-glass workbench-glass-tabs"
              highlightClassName="workbench-glass-highlight"
              options={proposals.map((item) => ({
                value: String(item.id),
                "aria-label": item.title,
                label: (
                  <span className="proposal-inbox-option">
                    <span className="proposal-agent-icon"><Sparkles size={15} /></span>
                    <span className="proposal-inbox-copy"><strong>{item.title}</strong><small>{item.agent} · {item.time}</small></span>
                    <span className={"proposal-badge " + (item.status === "待审阅" ? "pending" : "approved")}>{item.status}</span>
                  </span>
                ),
              }))}
            />
          </Surface>
          <Surface className="proposal-detail">
            <div className="proposal-detail-head"><div><span className="planning-eyebrow">PROPOSAL · #{proposal.id.toString().padStart(3, "0")}</span><h2>{proposal.title}</h2><span className="planning-chip">{proposal.impact}</span></div><button className="planning-icon-button" aria-label="提案选项"><MoreHorizontal size={17} /></button></div>
            <p className="proposal-summary">{proposal.summary}</p>
            <div className="diff-heading"><span>建议差异</span><small>来源：{proposal.agent} · {proposal.time}</small></div>
            <div className="proposal-diff"><div className="diff-line diff-remove"><span>−</span><p>沈知遥只是想找一张旧地图。</p></div><div className="diff-line diff-add"><span>+</span><p>沈知遥想找到搬迁前的旧街地图，因为那上面标记着她母亲最后一次寄信的地址。</p></div></div>
            <div className="proposal-evidence"><FileText size={14} /><span><strong>依据片段</strong><small>第 2 章 · “她把信封折起来，藏进伞柄里。”</small></span><button onClick={() => onNotify(prototypeMessage)}>定位正文 <ArrowUpRight size={12} /></button></div>
            <div className="proposal-actions"><button className="planning-secondary" onClick={() => updateStatus("已拒绝")}>拒绝</button><button className="planning-secondary" onClick={() => onNotify(prototypeMessage)}>修改后批准</button><button className="planning-primary" onClick={() => updateStatus("已批准")}><Check size={14} />批准并生成新版本</button></div>
          </Surface>
        </div>
      )}
      {tab === "工作流" && <WorkflowPage onNotify={onNotify} />}
      {tab === "审计记录" && <AuditPreview />}
      <PrototypeNote /></div>
  );
}

function WorkflowPage({ onNotify }: { onNotify: (message: string) => void }) {
  return <div className="workflow-layout"><Surface className="workflow-canvas"><div className="planning-panel-title"><div><span className="planning-eyebrow">WORKFLOW DESIGNER</span><h3>章节一致性检查</h3></div><button className="planning-secondary" onClick={() => onNotify(prototypeMessage)}>保存流程 <Check size={13} /></button></div><div className="workflow-track"><div className="workflow-node node-trigger"><span><ZapIcon /></span><small>触发条件</small><strong>章节保存时</strong></div><span className="workflow-connector" /><div className="workflow-node"><span><Sparkles size={17} /></span><small>Agent 任务</small><strong>并行检查设定</strong><em>世界观守护者</em></div><span className="workflow-connector" /><div className="workflow-node node-approval"><span><Shield size={17} /></span><small>人工审批</small><strong>作者查看提案</strong><em>有冲突时暂停</em></div><span className="workflow-connector" /><div className="workflow-node"><span><CheckCircle2 size={17} /></span><small>完成</small><strong>生成审阅报告</strong></div></div><div className="workflow-status-row"><span><span className="planning-dot" />草稿流程 · 4 个节点</span><button className="planning-text-button" onClick={() => onNotify(prototypeMessage)}>查看运行历史 <ArrowRight size={13} /></button></div></Surface><Surface className="workflow-inspector"><span className="planning-eyebrow">流程设置</span><h3>运行与恢复</h3><div className="workflow-setting"><span>失败处理</span><strong>暂停并记录错误</strong></div><div className="workflow-setting"><span>最大重试</span><strong>2 次</strong></div><div className="workflow-setting"><span>超时</span><strong>10 分钟</strong></div><p className="planning-footnote">正式工作流需要由后端持久化并在重启后恢复。</p></Surface></div>;
}

function ZapIcon() { return <Sparkles size={17} />; }

function AuditPreview() {
  return <Surface className="audit-preview"><div className="planning-panel-title"><div><span className="planning-eyebrow">AUDIT TRAIL</span><h3>最近的操作</h3></div><button className="planning-secondary">导出记录 <ArrowUpRight size={13} /></button></div>{[{ time: "今天 10:42", actor: "故事架构师 Agent", action: "提交人物动机提案", detail: "提案 #003 · 待作者审阅" }, { time: "今天 09:18", actor: "林深", action: "保存章节修订", detail: "第 4 章 · revision 12" }, { time: "昨天 16:08", actor: "世界观守护者 Agent", action: "记录设定冲突", detail: "月光邮局 · 营业时间" }].map((item) => <div className="audit-row" key={item.time}><time>{item.time}</time><span className="audit-avatar"><Activity size={13} /></span><span><strong>{item.actor}</strong><small>{item.action}</small></span><span className="audit-detail">{item.detail}</span><ArrowUpRight size={14} /></div>)}</Surface>;
}

function BlueprintPage({ novelTitle, onNotify }: Pick<PlanningPageProps, "novelTitle" | "onNotify">) {
  const [step, setStep] = useState(0);
  const [accepted, setAccepted] = useState<string[]>([]);
  const steps = ["创意约束", "故事核心", "世界与规则", "人物关系", "主支线与伏笔", "卷章规划", "一致性报告"];
  const drafts = [
    { title: "故事核心", text: "一位守夜邮差收到来自未来的信，必须在信件改变所有人的记忆前，找出真正的寄件人。", type: "主题 · 选择与记忆" },
    { title: "人物弧光建议", text: "林深从替他人保管秘密，走向愿意公开自己的旧事。转折由一次主动拆信触发。", type: "人物 · 林深" },
    { title: "第一卷主线", text: "调查无名信的来历，同时发现雾港街区正在从所有旧地图上消失。", type: "剧情 · 第一卷" },
  ];
  return <div className="planning-page"><PageHeading eyebrow="BOOK BLUEPRINT · 整书蓝图" title="从一个灵感搭起整本书的骨架" description={`为《${novelTitle}》生成可逐块审阅的故事蓝图草稿。`} action={<CreateButton icon={<FileText size={16} />} onClick={() => onNotify(prototypeMessage)}>打开草稿</CreateButton>} /><div className="blueprint-progress-card"><div className="blueprint-progress-copy"><span className="planning-eyebrow">BLUEPRINT DRAFT · 01</span><h2>雾港来信 · 整书规划</h2><p>按阶段生成，每一块都可以单独接受、修改或重新生成。</p></div><div className="blueprint-progress-ring"><strong>{step + 1}<small>/ 7</small></strong></div></div><div className="blueprint-stepper">{steps.map((item, index) => <button key={item} className={`${index === step ? "active" : ""} ${index < step ? "done" : ""}`} onClick={() => setStep(index)}><span>{index < step ? <Check size={13} /> : String(index + 1).padStart(2, "0")}</span><small>{item}</small></button>)}</div><div className="blueprint-content-grid"><Surface className="blueprint-drafts"><div className="planning-panel-title"><div><span className="planning-eyebrow">DRAFT MODULES</span><h3>{steps[step]} · 待作者审阅</h3></div><button className="planning-secondary" onClick={() => onNotify(prototypeMessage)}><Wand2 size={14} />重新生成</button></div>{drafts.map((draft) => <article key={draft.title} className={`blueprint-draft ${accepted.includes(draft.title) ? "accepted" : ""}`}><span className="blueprint-draft-type">{draft.type}</span><h4>{draft.title}</h4><p>{draft.text}</p><div><button className="planning-secondary" onClick={() => onNotify(prototypeMessage)}>修改</button><button className="planning-secondary" onClick={() => onNotify(prototypeMessage)}>拒绝</button><button className="planning-primary" onClick={() => setAccepted((items) => items.includes(draft.title) ? items.filter((item) => item !== draft.title) : [...items, draft.title])}>{accepted.includes(draft.title) ? <><Check size={13} />已接受</> : "接受此项"}</button></div></article>)}</Surface><Surface className="blueprint-context"><span className="planning-eyebrow">创意约束</span><h3>本次规划依据</h3><div className="context-summary"><span>题材</span><strong>都市奇幻 · 悬疑</strong></div><div className="context-summary"><span>预计规模</span><strong>3 卷 · 48 章</strong></div><div className="context-summary"><span>主题关键词</span><strong>记忆、承诺、归属</strong></div><div className="context-summary"><span>采用上下文</span><strong>作品简介、3 份设定</strong></div><button className="planning-text-button" onClick={() => onNotify(prototypeMessage)}>调整约束 <ArrowRight size={13} /></button></Surface></div><div className="blueprint-footer"><span><Shield size={14} />蓝图始终以草稿形式保存，未经作者确认不会改动正式内容。</span><div><button className="planning-secondary" disabled={step === 0} onClick={() => setStep((value) => Math.max(0, value - 1))}>上一步</button><button className="planning-primary" onClick={() => step < 6 ? setStep((value) => value + 1) : onNotify(prototypeMessage)}>{step < 6 ? <>下一阶段 <ArrowRight size={13} /></> : "检查完整蓝图"}</button></div></div><PrototypeNote /></div>;
}

function InsightsPage({ novelTitle, onNotify }: Pick<PlanningPageProps, "novelTitle" | "onNotify">) {
  const [tab, setTab] = useState("创作数据");
  const [search, setSearch] = useState("");
  const [range, setRange] = useState("近 30 天");
  const reports = ["第一卷人物出场密度", "主线节奏与冲突分布", "雾港设定一致性检查", "未回收伏笔与章节关联"];
  const filtered = useMemo(() => reports.filter((item) => item.includes(search)), [search]);
  return <div className="planning-page"><PageHeading eyebrow="STORY INTELLIGENCE · 分析与研究" title="从创作证据里看见故事的脉络" description={`《${novelTitle}》的写作趋势、资料引用与可追溯分析。`} action={<CreateButton icon={<Sparkles size={14} />} onClick={() => onNotify(prototypeMessage)}>生成分析报告</CreateButton>} /><div className="story-toolbar"><GlassTabs<string> aria-label="分析与研究分区" value={tab} onValueChange={setTab} options={[{ value: "创作数据", label: "创作数据", icon: <BarChart3 size={14} /> }, { value: "研究资料", label: "研究资料", icon: <FileText size={14} /> }, { value: "决策记录", label: "决策记录", icon: <CheckCircle2 size={14} /> }]} className="planning-tabs" size="sm" /><div className="story-toolbar-right"><button className="planning-secondary" onClick={() => setRange(range === "近 30 天" ? "近 90 天" : "近 30 天")}>{range}<ChevronDown size={13} /></button><button className="planning-secondary" onClick={() => onNotify(prototypeMessage)}>比较版本</button></div></div>{tab === "创作数据" && <div className="insights-grid"><Surface className="insights-chart-card"><div className="planning-panel-title"><div><span className="planning-eyebrow">WRITING RHYTHM</span><h3>写作节奏 <small>{range}</small></h3></div><button className="planning-icon-button" aria-label="写作图表设置"><MoreHorizontal size={17} /></button></div><div className="chart-summary"><strong>32,480 <small>字</small></strong><span><ArrowUpRight size={13} />较上期 +12.6%</span></div><div className="insights-chart">{[34, 48, 39, 60, 53, 72, 46, 83, 66, 58, 91, 70, 77, 62, 95, 68, 82, 59, 73, 88, 61, 79, 67, 92, 74, 85, 64, 96].map((height, index) => <span key={index} className={index === 14 ? "highlight" : ""} style={{ height: `${height}%` }} />)}</div><div className="chart-axis"><span>11.01</span><span>11.10</span><span>11.20</span><span>11.30</span></div></Surface><Surface className="insights-stat-stack"><Metric label="日均写作" value="1,082 字" icon={<Activity size={15} />} /><Metric label="完成章节" value="8 章" icon={<BookOpen size={15} />} /><Metric label="角色出场" value="12 位" icon={<Users size={15} />} /><Metric label="关联设定" value="24 条" icon={<Globe2 size={15} />} /></Surface><Surface className="report-list-card"><div className="planning-panel-title"><div><span className="planning-eyebrow">SAVED REPORTS</span><h3>可运行的分析</h3></div><button className="planning-secondary" onClick={() => onNotify(prototypeMessage)}>查看全部 <ArrowRight size={13} /></button></div><div className="analysis-report-list">{[{ title: "第一卷人物出场密度", icon: <Users size={15} />, result: "林深出场偏多，第 6 章后配角互动减少。" }, { title: "主线节奏与冲突分布", icon: <GitBranch size={15} />, result: "第 4–6 章缺少新的外部阻力。" }, { title: "雾港设定一致性检查", icon: <Globe2 size={15} />, result: "发现 2 处营业时间描述不一致。" }].map((item) => <button key={item.title} onClick={() => onNotify(prototypeMessage)}><span>{item.icon}</span><span><strong>{item.title}</strong><small>{item.result}</small></span><ArrowUpRight size={14} /></button>)}</div></Surface></div>}{tab === "研究资料" && <div className="research-layout"><Surface className="research-library"><div className="planning-panel-title"><div><span className="planning-eyebrow">REFERENCE LIBRARY</span><h3>研究资料与引用</h3></div><CreateButton size="sm" onClick={() => onNotify(prototypeMessage)}>添加资料</CreateButton></div><label className="planning-search"><Search size={15} /><input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="搜索资料与报告" /></label><div className="research-item"><span className="research-file-icon"><FileText size={16} /></span><span><strong>沿海旧城邮政史摘录</strong><small>PDF · 12 页 · 已索引</small><em>引用于 3 个设定 · 最后更新 2 天前</em></span><button className="planning-icon-button" aria-label="资料操作"><MoreHorizontal size={16} /></button></div><div className="research-item"><span className="research-file-icon icon-sand"><BookOpen size={16} /></span><span><strong>雾港地名与潮汐记录</strong><small>Markdown · 8 条笔记 · 已索引</small><em>引用于 5 个章节 · 最后更新昨天</em></span><button className="planning-icon-button" aria-label="资料操作"><MoreHorizontal size={16} /></button></div><div className="research-empty-hint"><Search size={15} />检索结果会显示匹配片段和原始资料位置。</div></Surface><Surface className="research-tools"><span className="planning-eyebrow">检索状态</span><h3>本地资料索引</h3><strong className="research-index-number">2 <small>份资料</small></strong><div className="planning-progress"><span style={{ width: "76%" }} /></div><p>结构化检索与引用定位将在后续阶段接入。</p></Surface></div>}{tab === "决策记录" && <Surface className="decision-log"><div className="planning-panel-title"><div><span className="planning-eyebrow">DECISION LOG</span><h3>创作决策与已否决建议</h3></div><CreateButton size="sm" onClick={() => onNotify(prototypeMessage)}>记录决策</CreateButton></div>{filtered.map((item, index) => <div className="decision-row" key={item}><span className="decision-date">11.{18 - index}</span><span className="decision-mark"><Check size={13} /></span><span><strong>{item}</strong><small>作者决定保留现有安排，避免破坏已建立的人物动机。</small></span><span className="planning-chip">已记录</span></div>)}{filtered.length === 0 && <div className="planning-empty">没有匹配的决策记录。</div>}</Surface>}<PrototypeNote /></div>;
}

function PrototypeNote() {
  return <div className="planning-prototype-note"><Sparkles size={14} /><span>页面结构与交互原型 · 示例内容不会写入作品数据库</span></div>;
}
