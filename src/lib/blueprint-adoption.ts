import type { Blueprint } from "./blueprint-draft";

export const ADOPTION_LIMIT = 50;
export const ADOPTION_POLICY = "发布不会自动写入作品。确认后仅新增勾选项，不覆盖已有档案，不改正文。世界观和人物标为「待确认」，剧情线无状态。";
export const adoptionLabels = { world: "世界观", characters: "人物", plot: "剧情线" } as const;
type AdoptionStage = keyof typeof adoptionLabels;
const kinds: Record<AdoptionStage, string[]> = {
  world: ["世界规则", "地点", "势力", "历史", "设定", "组织"],
  characters: ["角色"],
  plot: ["主线", "人物线", "感情线", "阵营线", "悬疑线", "支线", "隐藏线", "自定义"],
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
const validId = (value: string) => nonblank(value) && !value.includes("\0") && value !== "." && value !== "..";
const validRevision = (value: number) => Number.isSafeInteger(value) && value >= 1;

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
    if (!item || !nonblank(item.key) || item.key.includes("\0") || keys.has(item.key) ||
      typeof item.stage !== "string" || !Object.hasOwn(kinds, item.stage) || !source.published ||
      !kinds[item.stage].includes(item.kind) || !nonblank(item.name) || !nonblank(item.content) ||
      !source.published.modules[item.stage]?.includes(item.content) || (item.blocked !== null && !nonblank(item.blocked)) ||
      !item.fields || typeof item.fields !== "object" || Array.isArray(item.fields) ||
      Object.entries(item.fields).some(([label, value]) => !nonblank(label) || typeof value !== "string")) {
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
