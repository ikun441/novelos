import type { Blueprint } from "./blueprint-draft";

export const ADOPTION_LIMIT = 50;
export const ADOPTION_POLICY = "发布不会自动写入作品。确认后仅新增勾选项，不覆盖已有档案，不改正文。知识条目和角色标为「待确认」，剧情线无状态。";
export const MAP_POLICY = "每项新建一张可编辑地图，不覆盖原图。若需绑定，请先为对应地点建档，再刷新列表勾选地图。";
export const RELATION_POLICY = "关系项只新增当前关系，不会自动创建或修改人物档案。";
export const NODE_POLICY = "剧情节点以草稿新建，不自动连线。若有归属，请先建立对应剧情线，再刷新列表勾选节点。";
export const EDGE_POLICY = "请先为起点和终点建档，再勾选连线。条件说明只保存文字，不会执行。";
const timePolicy = "请先建立相关人物和地点，再创建故事事件。时间线按所列顺序关联已有事件，不改变事件的世界时间。";
const volumePolicy = "分卷按蓝图顺序追加到目录末尾，不会移动已有章节。请先建立所属卷，再勾选对应章节。";
const chapterPolicy = "新章节按蓝图顺序追加为空白草稿。摘要仅保存在首个版本，不写入正文。";
const assignmentPolicy = "请先建立章节和分配目标。确认分配会给已有节点、事件追加「计划章节」关联并更新版本。人物仅新增计划出场，不记为实际出场，不修改章节或正文。";
const assignmentLimits = new Map([["剧情节点", 160], ["人物出场", 80], ["故事事件", 160]]);
const cluePolicy = "请先建立关联的人物、事件、时间线、剧情节点、剧情线和章节。伏笔一律以「未回收」建档，正式回收须由作者另行确认。";
const clueLinks = new Map([["关联人物", 80], ["关联事件", 160], ["关联时间线", 120], ["关联剧情节点", 160], ["关联剧情线", 120]]);
const clueText = new Map([["描述", 12000], ["表层含义", 4000], ["真实含义", 4000], ["埋设章节", 120], ["计划回收章节", 120]]);
const eventFields = new Set(["世界时间", "顺序", "说明", "叙事时间", "叙事顺序", "作者时间", "叙事模式", "人物", "地点", "剧情节点"]);
const narrativeModes = new Set(["线性", "闪回", "预叙", "时间跳跃", "平行叙事"]);
const timelineFields = new Set(["类型", "范围", "事件", "说明"]);
const scopedTypes = new Map([["人物", 80], ["地点", 80], ["剧情线", 120], ["事件", 160]]);
const edgeKinds = new Set(["普通", "条件", "互斥", "平行", "自定义"]);
const edgeFields = new Set(["起点", "终点", "条件说明"]);
const nodeKinds = new Set(["开端", "转折", "冲突", "揭示", "高潮", "伏笔", "回收", "结局", "线索", "自定义"]);
const nodeFields = new Set(["节点类型", "等级", "说明", "剧情线"]);
export const RELATION_DETAILS = ["甲方认知", "乙方认知", "开始时间", "变化原因"] as const;
const relationFields = new Set(["人物甲", "人物乙", "关系强度", "是否公开", ...RELATION_DETAILS]);
export const adoptionLabels = { world: "世界观", characters: "人物", plot: "剧情线", chapters: "章节规划" } as const;
type AdoptionStage = keyof typeof adoptionLabels;
const kinds: Record<AdoptionStage, string[]> = {
  world: ["世界规则", "地点", "势力", "历史", "设定", "组织", "地图"],
  characters: ["角色", "人物关系"],
  chapters: ["分卷", "章节", "章节分配"],
  plot: ["主线", "人物线", "感情线", "阵营线", "悬疑线", "支线", "隐藏线", "自定义", "剧情节点", "剧情连线", "故事事件", "时间线", "伏笔"],
};

type Source = Pick<Blueprint, "novel_id" | "id" | "revision" | "published">;
type AdoptionVersion = { novel_id: string; blueprint_id: string; revision: number; published_revision: number | null };
export type AdoptionItem = {
  readonly key: string;
  stage: AdoptionStage;
  kind: string;
  name: string;
  content: string;
  fields: Record<string, string>;
  blocked: string | null;
};
export type AdoptionPreview = AdoptionVersion & { items: AdoptionItem[]; warnings: string[] };
export type AdoptionChange = { kind: "adoption"; preview: AdoptionPreview; keys: string[] };
type CreatedItem = Pick<AdoptionItem, "key" | "kind" | "name"> & { id: string };
type AdoptionResult = AdoptionVersion & { published_revision: number; created: CreatedItem[] };

export class AdoptionConflict extends Error {}

const nonblank = (value: unknown): value is string => typeof value === "string" && !!value.trim();
const singleLine = (value: string) => nonblank(value) && !value.includes("\0") && !/[\r\n]/.test(value);
const validId = (value: string) => nonblank(value) && !value.includes("\0") && value !== "." && value !== "..";
const validRevision = (value: number) => Number.isSafeInteger(value) && value >= 1;

function validWorldItem({ stage, kind, name, fields }: AdoptionItem) {
  if (stage !== "world") return true;
  if (kind !== "地图") return Object.keys(fields).length === 0;
  const { 区域数, 地点数, 绑定数 } = fields;
  if (!singleLine(name) || Object.keys(fields).length !== 3 ||
    ![区域数, 地点数, 绑定数].every(value => /^(?:0|[1-9][0-9]?)$/.test(value))) return false;
  const total = Number(区域数) + Number(地点数);
  return total >= 1 && total <= 50 && Number(绑定数) <= total;
}

function fits(value: string, limit: number) {
  return singleLine(value) && value === value.trim() && Array.from(value).length <= limit;
}

function validNames(value: string, limit: number, count: number) {
  if (!singleLine(value) || /[,，]/.test(value)) return false;
  const names = value.split("、");
  return names.length <= count && names.every(name => fits(name, limit)) &&
    new Set(names.map(name => name.toLowerCase())).size === names.length;
}

function validOrder(value: string, minimum: number) {
  return /^-?(?:0|[1-9]\d{0,7})$/.test(value) && String(Number(value)) === value &&
    Number(value) >= minimum && Number(value) <= 10000000;
}

function validEvent({ name, fields, blocked }: AdoptionItem) {
  if (!fits(name, 160) || !fits(fields.世界时间, 200) || !fits(fields.说明, 12000) ||
    !validOrder(fields.顺序, -10000000) || !narrativeModes.has(fields.叙事模式) ||
    !Object.keys(fields).every(label => eventFields.has(label))) return false;
  if ((fields.叙事顺序 !== undefined && !validOrder(fields.叙事顺序, 0)) ||
    (fields.剧情节点 !== undefined && !blocked) ||
    [fields.叙事时间, fields.作者时间].some(value => value !== undefined && !fits(value, 200))) return false;
  let count = 0;
  for (const label of ["人物", "地点", "剧情节点"]) {
    const value = fields[label];
    if (value === undefined) continue;
    if (!validNames(value, label === "剧情节点" ? 160 : 80, 200)) return false;
    count += value.split("、").length;
  }
  return count <= 200;
}

function validTimeline({ name, fields }: AdoptionItem) {
  const { 类型, 范围, 事件, 说明 } = fields;
  if (!fits(name, 120) || !validNames(事件, 160, 10000) || !Object.keys(fields).every(label => timelineFields.has(label)) ||
    (说明 !== undefined && !fits(说明, 4000))) return false;
  const limit = scopedTypes.get(类型);
  return limit ? validNames(范围, limit, 1) : (类型 === "全局" || 类型 === "平行") && 范围 === undefined;
}

function validClue({ name, fields }: AdoptionItem) {
  if (!fits(name, 160) || !fits(fields.描述, 12000) || !/^[1-5]$/.test(fields.重要程度)) return false;
  let links = 0;
  for (const [label, value] of Object.entries(fields)) {
    if (label === "重要程度") continue;
    const limit = clueLinks.get(label);
    if (limit !== undefined) {
      if (!validNames(value, limit, 100)) return false;
      links += value.split("、").length;
    } else if (!fits(value, clueText.get(label) ?? 0)) return false;
  }
  return links <= 100;
}

function assignmentSections(source: string) {
  const sections = new Map<string, string[]>();
  let fence = "";
  let name = "";
  let start = 0;
  let visible: string[] = [];
  function finish(end: number) {
    if (!name) return;
    const content = source.slice(start, end).replace(/^[\r\n]+|[\r\n]+$/g, "");
    sections.set(name + "\n" + content, visible);
  }
  for (const match of source.matchAll(/([^\r\n]*)(?:\r\n?|\n|$)/gu)) {
    const line = match[1];
    const marker = line.match(/^ {0,3}(\x60{3,}|~{3,})(.*)$/u);
    if (fence) {
      if (marker?.[1].startsWith(fence) && !marker[2].trim()) fence = "";
    } else if (marker && (marker[1].startsWith("~") || !marker[2].includes("\x60"))) {
      fence = marker[1];
    } else if (/^ {0,3}#{1,2}(?:[ \t]|$)/u.test(line)) {
      finish(match.index);
      const title = line.trimEnd().replace(/[ \t]+#+$/u, "");
      name = title.match(/^ {0,3}##[ \t]+章节分配\s*[｜|]([^｜|]+)$/u)?.[1].trim() ?? "";
      start = match.index + match[0].length;
      visible = [];
    } else if (name && line.trim()) visible.push(line);
  }
  finish(source.length);
  return sections;
}

function validAssignment(fields: AdoptionItem["fields"], lines?: string[]) {
  if (!lines?.length || lines.length !== Object.keys(fields).length) return false;
  const seen = new Set<string>();
  let count = 0;
  for (const line of lines) {
    const match = line.match(/^ {0,3}(剧情节点|人物出场|故事事件)[ \t]*[:：](.*)$/u);
    if (!match || seen.has(match[1])) return false;
    const [, label, raw] = match;
    seen.add(label);
    const names = raw.split("、").map(value => value.trim());
    count += names.length;
    if (count > 50 || fields[label] !== names.join("、") || !validNames(fields[label], assignmentLimits.get(label) ?? 0, 50) ||
      /(?:摘要|所属卷|正文|剧情节点|人物出场|人物|角色|事件|状态|顺序)[ \t]*[:：]/u.test(raw)) return false;
  }
  return true;
}

function validChapterItem({ stage, kind, name, fields, content }: AdoptionItem, sections: Map<string, string[]>) {
  if (stage !== "chapters") return true;
  if (kind === "章节分配") return fits(name, 120) && validAssignment(fields, sections.get(name + "\n" + content));
  const { 摘要, 所属卷 } = fields;
  if (kind === "分卷") {
    if (!fits(name, 100) || Object.keys(fields).some(label => label !== "摘要")) return false;
    if (摘要 !== undefined) return fits(摘要, 4000) && content.includes(摘要);
    const heading = content.trim().replace(/[ \t]+#+$/, "").match(/^##[ \t]+分卷[ \t]*[｜|](.*)$/u);
    return heading?.[1].trim() === name;
  }
  return kind === "章节" && fits(name, 120) && fits(摘要, 500) && content.includes(摘要) &&
    (所属卷 === undefined || (fits(所属卷, 100) && content.includes(所属卷))) &&
    Object.keys(fields).every(label => label === "摘要" || label === "所属卷");
}

function validPlotItem(item: AdoptionItem) {
  const { stage, kind, name, fields } = item;
  if (stage !== "plot") return true;
  if (kind === "伏笔") return validClue(item);
  if (kind === "故事事件") return validEvent(item);
  if (kind === "时间线") return validTimeline(item);
  if (kind === "剧情连线") {
    const { 起点, 终点, 条件说明 } = fields;
    return edgeKinds.has(name) && [起点, 终点].every(value => singleLine(value) && value === value.trim() && Array.from(value).length <= 160) &&
      起点.toLowerCase() !== 终点.toLowerCase() && Object.keys(fields).every(label => edgeFields.has(label)) &&
      (条件说明 === undefined || (singleLine(条件说明) && Array.from(条件说明).length <= 4000));
  }
  if (kind !== "剧情节点") return Object.keys(fields).length === 0;
  const { 节点类型, 等级, 说明, 剧情线 } = fields;
  if (!singleLine(name) || Array.from(name).length > 160 || !nodeKinds.has(节点类型) || !/^[SABCD]$/.test(等级) ||
    !singleLine(说明) || Array.from(说明).length > 12000 ||
    !Object.entries(fields).every(([label, value]) => nodeFields.has(label) && singleLine(value))) return false;
  return 剧情线 === undefined || validNames(剧情线, 120, 100);
}

function validCharacterItem({ stage, kind, name, content, fields }: AdoptionItem) {
  if (stage !== "characters") return true;
  if (/^\s*人物关系\s*[｜|]/u.test(name)) return false;
  if (kind === "角色") {
    const firstField = content.trimStart().match(/^([^：:\r\n]+)[:：]/u)?.[1].trimEnd();
    return !(firstField && relationFields.has(firstField)) && !Object.keys(fields).some(label => relationFields.has(label));
  }
  if (kind !== "人物关系") return false;
  const { 人物甲, 人物乙, 关系强度, 是否公开 } = fields;
  return singleLine(name) && nonblank(人物甲) && nonblank(人物乙) && 人物甲.trim() !== 人物乙.trim() &&
    /^(?:100|[1-9]?[0-9])$/.test(关系强度) && (是否公开 === "是" || 是否公开 === "否") &&
    Object.entries(fields).every(([label, value]) => relationFields.has(label) && singleLine(value));
}

export function adoptionHeading({ stage, kind, name, fields }: AdoptionItem) {
  if (kind === "章节分配") {
    const detail = [["人物出场", " 人计划出场"], ["剧情节点", " 个节点"], ["故事事件", " 个事件"]]
      .filter(([label]) => fields[label]).map(([label, unit]) => fields[label].split("、").length + unit).join(" · ");
    return { label: kind, title: name, detail };
  }
  if (kind === "分卷") return { label: kind, title: name, detail: "新增空卷" };
  if (kind === "章节") return { label: kind, title: name, detail: (fields.所属卷 || "未分卷") + " · 空白草稿" };
  if (kind === "伏笔") {
    const plan = fields.计划回收章节 ? " · 计划回收：" + fields.计划回收章节 : "";
    return { label: kind, title: name, detail: "未回收 · 重要度 " + fields.重要程度 + "/5" + plan };
  }
  if (kind === "故事事件") {
    return { label: kind, title: name, detail: fields.世界时间 + " · 顺序 " + fields.顺序 + " · " + fields.叙事模式 };
  }
  if (kind === "时间线") {
    const scope = fields.类型 + (fields.范围 ? " · " + fields.范围 : "");
    return { label: kind, title: name, detail: scope + " · " + fields.事件.split("、").length + " 个事件" };
  }
  if (kind === "剧情连线") {
    return { label: kind, title: fields.起点 + " → " + fields.终点, detail: name + (fields.条件说明 ? " · 含条件说明" : "") };
  }
  if (kind === "剧情节点") {
    const detail = fields.节点类型 + " · " + fields.等级 + " 级 · " + (fields.剧情线 || "未归入剧情线");
    return { label: kind, title: name, detail };
  }
  if (kind === "地图") {
    const detail = fields.区域数 + " 个区域 · " + fields.地点数 + " 个地点 · " + fields.绑定数 + " 处绑定";
    return { label: kind, title: name, detail };
  }
  if (kind !== "人物关系") return { label: adoptionLabels[stage] + " · " + kind, title: name, detail: "" };
  const title = name + " · 甲：" + fields.人物甲 + " · 乙：" + fields.人物乙;
  const detail = "强度 " + fields.关系强度 + " · " + (fields.是否公开 === "是" ? "公开" : "隐藏");
  return { label: kind, title, detail };
}

export function adoptionGuidance(entries: AdoptionItem[]) {
  const kinds = new Set(entries.map(entry => entry.kind));
  const rules: string[] = [];
  if (kinds.has("地图")) rules.push(MAP_POLICY);
  if (kinds.has("人物关系")) rules.push("请先完成人物建档或处理重名，刷新建档列表后再勾选并确认关系。" + RELATION_POLICY);
  if (kinds.has("剧情节点")) rules.push(NODE_POLICY);
  if (kinds.has("剧情连线")) rules.push(EDGE_POLICY);
  if (kinds.has("故事事件") || kinds.has("时间线")) rules.push(timePolicy);
  if (kinds.has("分卷") || entries.some(item => item.kind === "章节" && item.fields.所属卷)) rules.push(volumePolicy);
  if (kinds.has("章节")) rules.push(chapterPolicy);
  if (kinds.has("章节分配")) rules.push(assignmentPolicy);
  if (kinds.has("伏笔")) rules.push(cluePolicy);
  return rules;
}

export function adoptionConfirmation({ preview, keys }: AdoptionChange) {
  const entries = preview.items.filter(entry => keys.includes(entry.key));
  const assignments = entries.filter(entry => entry.kind === "章节分配").length;
  const policy = [ADOPTION_POLICY, ...adoptionGuidance(entries)].join("\n");
  const names = entries.map(entry => {
    const { label, title, detail } = adoptionHeading(entry);
    if (entry.kind === "章节分配") {
      const targets = Object.entries(entry.fields).map(([field, value]) => field + "：" + value);
      return [label + "｜" + title, ...targets].join("\n");
    }
    return label + "｜" + title + (detail ? " · " + detail : "");
  });
  return {
    title: assignments ? "确认所选 " + entries.length + " 项（含 " + assignments + " 组章节分配）？" : "为所选 " + entries.length + " 项建档？",
    text: "正式快照 r" + preview.published_revision + "。" + policy + "\n\n" + names.join("\n"),
    submit: assignments ? (assignments === entries.length ? "确认分配" : "确认建档与分配") : "确认建档",
  };
}

export function adoptionPath(source: Source) {
  if (!validId(source.novel_id) || !validId(source.id)) throw new Error("作品或蓝图编号无效。");
  return "/novels/" + encodeURIComponent(source.novel_id) + "/blueprints/" + encodeURIComponent(source.id) + "/adoption";
}

function checkVersion(response: AdoptionVersion, source: Source) {
  if (!validId(source.novel_id) || !validId(source.id) || response?.novel_id !== source.novel_id || response.blueprint_id !== source.id) {
    throw new Error("建档数据与当前作品或蓝图不符。");
  }
  const { revision, published_revision: published } = response;
  if (!validRevision(revision) || (published !== null && (!validRevision(published) || published > revision))) {
    throw new Error("建档数据的修订号无效。");
  }
  if (revision !== source.revision || published !== (source.published?.revision ?? null)) {
    throw new AdoptionConflict("蓝图或正式快照的版本已变化，请刷新后重新勾选。");
  }
}

export function checkAdoptionPreview(preview: AdoptionPreview, source: Source) {
  checkVersion(preview, source);
  if (!Array.isArray(preview.warnings) || !preview.warnings.every(nonblank) || !Array.isArray(preview.items)) {
    throw new Error("建档列表或警告格式无效。");
  }
  const keys = new Set<string>();
  const sections = assignmentSections(source.published?.modules.chapters ?? "");
  for (const item of preview.items) {
    if (!item || !nonblank(item.key) || item.key.length > 80 || item.key.includes("\0") || keys.has(item.key) ||
      typeof item.stage !== "string" || !Object.hasOwn(kinds, item.stage) || !source.published ||
      !kinds[item.stage].includes(item.kind) || !nonblank(item.name) || !nonblank(item.content) ||
      !source.published.modules[item.stage]?.includes(item.content) || (item.blocked !== null && !nonblank(item.blocked)) ||
      !item.fields || typeof item.fields !== "object" || Array.isArray(item.fields) ||
      Object.entries(item.fields).some(([label, value]) => !nonblank(label) || typeof value !== "string") ||
      !validWorldItem(item) || !validCharacterItem(item) || !validPlotItem(item) || !validChapterItem(item, sections)) {
      throw new Error("建档条目重复、格式无效或不属于正式快照。");
    }
    keys.add(item.key);
  }
  return preview;
}

export async function readAdoption(source: Source, signal: AbortSignal) {
  const response = await fetch("/api" + adoptionPath(source), { cache: "no-store", signal });
  const result = await response.json().catch(() => null);
  signal.throwIfAborted();
  if (!response.ok) {
    if (response.status === 409 || response.status === 404) throw new AdoptionConflict("蓝图已变化，请刷新后重新核对。");
    const message = result?.error?.message ?? result?.detail;
    throw new Error(nonblank(message) ? message : "无法读取建档列表，请刷新重试。");
  }
  return checkAdoptionPreview(result, source);
}

function selectedItems(source: Source, { preview, keys }: AdoptionChange) {
  checkAdoptionPreview(preview, source);
  if (!Array.isArray(keys) || !keys.length || keys.length > ADOPTION_LIMIT || new Set(keys).size !== keys.length) {
    throw new Error("请勾选 1 至 50 个不同的条目。");
  }
  const available = new Map(preview.items.filter(item => item.blocked === null).map(item => [item.key, item]));
  return Array.from(keys, key => {
    const item = available.get(key);
    if (!item) throw new Error("所选条目不存在或无法建档，请重新核对。");
    return item;
  });
}

export function prepareAdoption(source: Source, change: AdoptionChange, confirmed: boolean) {
  if (confirmed !== true || !source.published) throw new Error("请先核对正式快照并确认建档。");
  const items = selectedItems(source, change);
  const keys = items.map(item => item.key);
  const consent = items.some(item => item.kind === "章节分配") ? { confirm_assignments: true } : {};
  return {
    path: adoptionPath(source), method: "POST",
    body: { revision: source.revision, published_revision: source.published.revision, keys, confirm_create: true, ...consent },
  };
}

export function checkAdoptionResult(result: AdoptionResult, source: Source, change: AdoptionChange) {
  checkVersion(result, source);
  const expected = new Map(selectedItems(source, change).map(item => [item.key, item]));
  const ids = new Set<string>();
  if (!Array.isArray(result.created) || result.created.length !== expected.size) throw new Error("建档结果数量不符。");
  for (const record of result.created) {
    const item = expected.get(record?.key);
    if (!item || !validId(record.id) || ids.has(record.id) || record.kind !== item.kind || record.name !== item.name) {
      throw new Error("建档结果与勾选的条目不符。");
    }
    expected.delete(record.key);
    ids.add(record.id);
  }
  return result;
}
