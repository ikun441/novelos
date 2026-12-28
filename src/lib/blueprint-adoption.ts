import type { Blueprint } from "./blueprint-draft";

export const ADOPTION_LIMIT = 50;
export const ADOPTION_POLICY = "发布不会自动写入作品。确认后仅新增勾选项，不覆盖已有档案，不改正文。知识条目和角色标为「待确认」，剧情线无状态。";
export const MAP_POLICY = "每项新建一张可编辑地图，不覆盖原图。若需绑定，请先为对应地点建档，再刷新列表勾选地图。";
export const RELATION_POLICY = "关系项只新增当前关系，不会自动创建或修改人物档案。";
export const NODE_POLICY = "剧情节点以草稿新建，不自动连线。若有归属，请先建立对应剧情线，再刷新列表勾选节点。";
export const EDGE_POLICY = "请先为起点和终点建档，再勾选连线。条件说明只保存文字，不会执行。";
const edgeKinds = new Set(["普通", "条件", "互斥", "平行", "自定义"]);
const edgeFields = new Set(["起点", "终点", "条件说明"]);
const nodeKinds = new Set(["开端", "转折", "冲突", "揭示", "高潮", "伏笔", "回收", "结局", "线索", "自定义"]);
const nodeFields = new Set(["节点类型", "等级", "说明", "剧情线"]);
export const RELATION_DETAILS = ["甲方认知", "乙方认知", "开始时间", "变化原因"] as const;
const relationFields = new Set(["人物甲", "人物乙", "关系强度", "是否公开", ...RELATION_DETAILS]);
export const adoptionLabels = { world: "世界观", characters: "人物", plot: "剧情线" } as const;
type AdoptionStage = keyof typeof adoptionLabels;
const kinds: Record<AdoptionStage, string[]> = {
  world: ["世界规则", "地点", "势力", "历史", "设定", "组织", "地图"],
  characters: ["角色", "人物关系"],
  plot: ["主线", "人物线", "感情线", "阵营线", "悬疑线", "支线", "隐藏线", "自定义", "剧情节点", "剧情连线"],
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

function validPlotItem({ stage, kind, name, fields }: AdoptionItem) {
  if (stage !== "plot") return true;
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
  if (剧情线 === undefined) return true;
  const lines = 剧情线.split("、");
  return lines.length <= 100 && lines.every(line => nonblank(line) && line === line.trim() &&
    !/[,，]/.test(line) && Array.from(line).length <= 120) && new Set(lines.map(line => line.toLowerCase())).size === lines.length;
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

export function adoptionConfirmation({ preview, keys }: AdoptionChange) {
  const entries = preview.items.filter(entry => keys.includes(entry.key));
  const selected = new Set(entries.map(entry => entry.kind));
  const policy = [ADOPTION_POLICY, selected.has("人物关系") && RELATION_POLICY, selected.has("地图") && MAP_POLICY,
    selected.has("剧情节点") && NODE_POLICY, selected.has("剧情连线") && EDGE_POLICY].filter(Boolean).join("\n");
  const names = entries.map(entry => {
    const { label, title, detail } = adoptionHeading(entry);
    return label + "｜" + title + (detail ? " · " + detail : "");
  });
  return {
    title: "为所选 " + entries.length + " 项建档？",
    text: "正式快照 r" + preview.published_revision + "。" + policy + "\n\n" + names.join("\n"),
    submit: "确认建档",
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
  for (const item of preview.items) {
    if (!item || !nonblank(item.key) || item.key.length > 80 || item.key.includes("\0") || keys.has(item.key) ||
      typeof item.stage !== "string" || !Object.hasOwn(kinds, item.stage) || !source.published ||
      !kinds[item.stage].includes(item.kind) || !nonblank(item.name) || !nonblank(item.content) ||
      !source.published.modules[item.stage]?.includes(item.content) || (item.blocked !== null && !nonblank(item.blocked)) ||
      !item.fields || typeof item.fields !== "object" || Array.isArray(item.fields) ||
      Object.entries(item.fields).some(([label, value]) => !nonblank(label) || typeof value !== "string") ||
      !validWorldItem(item) || !validCharacterItem(item) || !validPlotItem(item)) {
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
  const keys = selectedItems(source, change).map(item => item.key);
  return {
    path: adoptionPath(source), method: "POST",
    body: { revision: source.revision, published_revision: source.published.revision, keys, confirm_create: true },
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
