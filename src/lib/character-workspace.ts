import type { CharacterProfile, Entity } from "./api";

export type JungFunctionKey = "Ni" | "Ne" | "Si" | "Se" | "Ti" | "Te" | "Fi" | "Fe";
export type BaziPillarKey = "year" | "month" | "day" | "hour";
export type ElementKey = "木" | "火" | "土" | "金" | "水";
export type OceanTraitKey = "openness" | "conscientiousness" | "extraversion" | "agreeableness" | "neuroticism";

export type Character = {
  id: string;
  persisted: boolean;
  revision: number;
  updatedAt: string;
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
    functions: Record<JungFunctionKey, { strength: string; description: string; preference: string; evidence: string; notes: string }>;
    preference: string;
    notes: string;
  };
  ocean: {
    [Key in OceanTraitKey]: { score: string; description: string; behavior: string; evidence: string; chapter_id: string };
  } & { notes: string };
};

export type CharacterStateVariable = { key: string; label: string; value_type: "text" | "number" | "boolean"; value: string };
export type CharacterStateRecord = {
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
export type CharacterKnowledgeRecord = {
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
export type CharacterAppearanceRecord = {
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
export type CharacterRelationshipRecord = {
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
export type CharacterDomainVersion = {
  id: string;
  record_id: string;
  record_type: "state" | "knowledge" | "appearance" | "relationship";
  revision: number;
  snapshot: Record<string, unknown>;
  reason: string;
  created_at: string;
};
export type CharacterStateSuggestion = {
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
export type CharacterWorkspaceData = {
  character: Entity;
  state: CharacterStateRecord;
  state_suggestions?: CharacterStateSuggestion[];
  knowledge: CharacterKnowledgeRecord[];
  appearances: CharacterAppearanceRecord[];
  relationships: CharacterRelationshipRecord[];
  history: CharacterDomainVersion[];
  reports: CharacterAnalysisReport[];
};
export type CharacterAnalysisReport = {
  id: string;
  character_id: string | null;
  mode: "local" | "model";
  status: string;
  prompt: string;
  created_at: string;
  updated_at: string;
  tasks: { id: string; role: string; status: string; output: string; error: string | null }[];
};

export const jungFunctions: { key: JungFunctionKey; name: string; description: string }[] = [
  { key: "Ni", name: "内倾直觉", description: "在内在意象中整合潜在意义与走向。" },
  { key: "Ne", name: "外倾直觉", description: "从外部线索发散联想，探索多种可能。" },
  { key: "Si", name: "内倾感觉", description: "依照记忆与细节感受当下的变化。" },
  { key: "Se", name: "外倾感觉", description: "关注眼前环境，并即时回应具体变化。" },
  { key: "Ti", name: "内倾思考", description: "以内部逻辑检验概念是否自洽。" },
  { key: "Te", name: "外倾思考", description: "借助外部标准组织任务与结果。" },
  { key: "Fi", name: "内倾情感", description: "依据个人价值判断选择与承诺。" },
  { key: "Fe", name: "外倾情感", description: "留意关系氛围与他人的情绪需要。" },
];

export const baziPillars: { key: BaziPillarKey; label: string }[] = [
  { key: "year", label: "年柱" },
  { key: "month", label: "月柱" },
  { key: "day", label: "日柱" },
  { key: "hour", label: "时柱" },
];

export const oceanTraits: { key: OceanTraitKey; code: string; name: string; description: string }[] = [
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
  return { role: "人物", identity: "", core_goal: "", tone: "violet", aliases: [], appearance: "", age: "", gender: "", occupation: "", origin: "", family: "", growth: "", personality: "", arc: "", external_goal: "", core_desire: "", fear: "", secret: "", abilities: "", weaknesses: "", inner_conflict: "", core_contradiction: "", representative_voice: "", known: "", unknown: "", ending: "", notes: "", custom_fields: {} };
}

export function createCharacter(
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
      functions: Object.fromEntries(jungFunctions.map(({ key }) => [
        key, { strength: "", description: "", preference: "", evidence: "", notes: "" },
      ])) as Character["jung"]["functions"],
      preference: "",
      notes: "",
    },
    ocean: emptyOceanProfile(),
  };
}

export function characterFromEntity(entity: Entity): Character {
  const profile = { ...emptyCharacterProfile(), ...entity.character_profile };
  const { jung, ocean, bazi } = entity;
  const emptyBirth = createCharacter("", "", "", "violet", "", "").bazi;
  return {
    id: entity.id, persisted: true, revision: entity.revision, updatedAt: entity.updated_at, name: entity.name, role: profile.role, tone: profile.tone, profile,
    detail: entity.content, initials: entity.name.slice(0, 1) || "人",
    bazi: {
      ...emptyBirth, ...bazi,
      pillars: Object.fromEntries(baziPillars.map(({ key }) => [
        key, { ...emptyBirth.pillars[key], ...bazi?.pillars?.[key] },
      ])) as Character["bazi"]["pillars"],
      elements: Object.fromEntries((Object.keys(emptyBirth.elements) as ElementKey[]).map((key) => [
        key, String(bazi?.elements?.[key] ?? ""),
      ])) as Character["bazi"]["elements"],
    },
    jung: {
      functions: Object.fromEntries(jungFunctions.map(({ key }) => [key, {
        strength: String(jung?.functions?.[key]?.strength ?? ""),
        description: jung?.functions?.[key]?.description ?? "",
        preference: jung?.functions?.[key]?.preference ?? "",
        evidence: jung?.functions?.[key]?.evidence ?? "",
        notes: jung?.functions?.[key]?.notes ?? "",
      }])) as Character["jung"]["functions"],
      preference: jung?.preference ?? "", notes: jung?.notes ?? "",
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

export function characterPayload(character: Character) {
  return {
    name: character.name, kind: "角色", content: character.detail,
    character_profile: {
      ...character.profile, aliases: character.profile.aliases.map(value => value.trim()).filter(Boolean),
    },
    jung: {
      functions: Object.fromEntries(jungFunctions.map(({ key }) => [key, {
        ...character.jung.functions[key],
        strength: character.jung.functions[key].strength === "" ? null : Number(character.jung.functions[key].strength),
      }])),
      preference: character.jung.preference, notes: character.jung.notes,
    },
    bazi: hasBirthRecord(character.bazi) ? {
      ...character.bazi,
      elements: Object.fromEntries((Object.keys(character.bazi.elements) as ElementKey[]).map((key) => [key, character.bazi.elements[key].trim() === "" ? null : Number(character.bazi.elements[key])])),
    } : null,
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

export function characterUpdate(character: Character, source: Entity) {
  if (source.id !== character.id || source.revision !== character.revision) throw new Error("人物档案已变化，请刷新后重试。");
  const before = characterFromEntity(source);
  const body = characterPayload(character);
  const changed = (key: "profile" | "jung" | "ocean" | "bazi") =>
    JSON.stringify(before[key]) !== JSON.stringify(character[key]);
  return {
    name: body.name, kind: body.kind, content: body.content, revision: character.revision,
    ...(changed("profile") && { character_profile: body.character_profile }),
    ...(changed("jung") && { jung: body.jung }),
    ...(changed("ocean") && { ocean: body.ocean }),
    ...(changed("bazi") && { bazi: body.bazi }),
  };
}

export const characterSections = [
  { group: "人物档案", items: ["基础档案", "外貌与身份", "人物弧光"] },
  { group: "心理与生辰", items: ["心理建模", "生辰八字", "动态心理状态"] },
  { group: "剧情与出场", items: ["当前剧情状态", "出场记录", "参与的剧情节点", "人物时间线", "相关章节"] },
  { group: "关系与认知", items: ["人物关系网络", "人物知识边界"] },
  { group: "历史与分析", items: ["历史修改记录", "Agent 分析报告"] },
] as const;
export type CharacterSection = typeof characterSections[number]["items"][number];

export function hasBirthRecord(record: Character["bazi"]) {
  return Boolean(record.birthDate || record.birthTime || record.timeZone || record.notes || record.calendar !== "未注明"
    || Object.values(record.pillars).some(item => Object.values(item).some(Boolean))
    || Object.values(record.elements).some(value => value !== ""));
}

export function missingProfileFields({ name, profile }: Character) {
  return [
    name, profile.aliases.some(value => value.trim()), profile.appearance, profile.age, profile.gender,
    profile.identity || profile.role, profile.occupation, profile.origin, profile.family, profile.growth,
    profile.personality, profile.core_goal || profile.external_goal, profile.core_desire, profile.fear, profile.secret,
    profile.abilities, profile.weaknesses, profile.arc, profile.ending, profile.notes,
  ].filter(value => typeof value === "string" ? !value.trim() : !value).length;
}

function validInteger(value: string, max: number) {
  return value === "" || (value.trim() && Number.isInteger(Number(value)) && Number(value) >= 0 && Number(value) <= max);
}

export function characterError({ name, detail, profile, bazi, jung, ocean }: Character, source?: Entity): string {
  if (!name.trim() || !detail.trim()) return "请填写人物姓名和简介。";
  if (!profile.role.trim()) return "请在外貌与身份中填写人物定位。";
  if (profile.aliases.filter(value => value.trim()).length > 50) return "别名最多可保存 50 项。";
  for (const { key } of jungFunctions) {
    if (!validInteger(jung.functions[key].strength, 100)) return key + " 的强度应为 0–100 的整数或留空。";
  }
  for (const trait of oceanTraits) {
    const record = ocean[trait.key];
    if (!validInteger(record.score, 100)) return trait.name + "的观察值应为 0–100 的整数或留空。";
    if (record.chapter_id && !record.evidence.trim()) return "请补充" + trait.name + "的章节证据，或取消关联。";
  }
  if (Object.values(bazi.elements).some(value => !validInteger(value, 1000))) return "五行记录应为 0–1000 的整数或留空。";
  if (bazi.birthDate && (bazi.birthDate !== source?.bazi?.birthDate || bazi.calendar !== source.bazi.calendar)) {
    const [year, month, day] = bazi.birthDate.split("-").map(Number);
    if (!/^\d{4}-\d{2}-\d{2}$/.test(bazi.birthDate) || !year || month < 1 || month > 12 || day < 1 || day > 31)
      return "请按 YYYY-MM-DD 填写出生日期，或留空。";
    if (bazi.calendar === "公历" && new Date(bazi.birthDate + "T00:00:00Z").getUTCDate() !== day)
      return "请检查公历出生日期的月份与天数。";
    if (bazi.calendar === "农历" && day > 30) return "农历每月最多三十天，请核对出生日期。";
  }
  return "";
}
