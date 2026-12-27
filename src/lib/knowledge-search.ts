const itemCategories = { official: "正式设定", pending: "待确认", external: "外部参考" } as const;
export const categoryLabels = { all: "全部", ...itemCategories } as const;
export const modeLabels = { literal: "字面检索", hybrid: "混合检索", semantic: "语义检索" } as const;
export const sourceLabels = {
  entity: "知识实体", research: "研究资料", decision: "决策记录", chapter: "章节", plot_node: "剧情节点", plot_line: "剧情线",
} as const;
export const sourceFilterLabels = { all: "全部来源", ...sourceLabels } as const;
export const knowledgePageSize = 20;
export const queryLimit = 120;
export type KnowledgeCategory = keyof typeof categoryLabels;
export type KnowledgeMode = keyof typeof modeLabels;
export type KnowledgeSource = keyof typeof sourceFilterLabels;
export type KnowledgeRequest = { q: string; category: KnowledgeCategory; source: KnowledgeSource; mode: KnowledgeMode; offset: number };
export const initialSearch: KnowledgeRequest = { q: "", category: "all", source: "all", mode: "literal", offset: 0 };
export type KnowledgeItem = {
  id: string; type: keyof typeof sourceLabels; title: string; category: keyof typeof itemCategories;
  status: string; excerpt: string; revision: number; score: number | null;
};
export type KnowledgePage = {
  novel_id: string; query: string; mode: KnowledgeMode; semantic_available: boolean; engine: string;
  total: number; items: KnowledgeItem[];
};

const statuses: Record<string, string> = {
  accepted: "已接受", rejected: "已否决", revised: "已修订", superseded: "已替代", pending: "待确认", external: "外部参考",
};
const engines: Record<string, string> = {
  all: "全部条目", fts5: "FTS5 全文索引", substring: "子串匹配（未使用 FTS5）", literal: "字面匹配",
  hybrid: "混合匹配", semantic: "语义匹配",
};
const validNumber = (value: number) => Number.isSafeInteger(value) && value >= 0;
const validOffset = (value: number) => validNumber(value) && value % knowledgePageSize === 0;
const known = (labels: object, value: unknown) => typeof value === "string" && Object.hasOwn(labels, value);

export function statusLabel(status: string) {
  return known(statuses, status) ? statuses[status] : status || "未标注";
}

export function engineLabel(engine: string) {
  return known(engines, engine) ? engines[engine] : engine || "未标注";
}

export function queryLength(text: string) {
  return Array.from(text).length;
}

export function queryProblem(text: string) {
  if (typeof text !== "string" || text.includes("\0")) return "检索词不能包含空字符。";
  return queryLength(text) > queryLimit ? "检索词最多 120 个字符，请缩短后重试。" : "";
}

export function isKnowledgeSource(value: unknown): value is KnowledgeSource {
  return known(sourceFilterLabels, value);
}

export function knowledgePath(novelId: string, { q: keyword, category, source, mode, offset }: KnowledgeRequest) {
  if (!novelId.trim() || novelId === "." || novelId === ".." || novelId.includes("\0")) throw new Error("请先选择作品。");
  const problem = queryProblem(keyword);
  if (problem) throw new Error(problem);
  if (!isKnowledgeSource(source) || !known(categoryLabels, category) || !known(modeLabels, mode)) throw new Error("检索来源、类别或模式无效。");
  if (!validOffset(offset)) throw new Error("检索分页位置无效。");
  const query = new URLSearchParams({ q: keyword.trim(), category, source, mode, limit: String(knowledgePageSize), offset: String(offset) });
  return `/novels/${encodeURIComponent(novelId)}/knowledge/search?${query}`;
}

export function lastOffset(total: number) {
  return Math.max(0, Math.ceil(total / knowledgePageSize) - 1) * knowledgePageSize;
}

export function knowledgeKey(item: KnowledgeItem) {
  return item.type + ":" + item.id;
}

function validCategory(item: KnowledgeItem) {
  if (item.type === "research") return item.category !== "official";
  if (item.type === "plot_line") return item.category === "pending" && item.status === "待确认";
  if (item.type === "chapter" || item.type === "plot_node") {
    return item.category === (item.status === "已完成" ? "official" : "pending");
  }
  return true;
}

function validItem(item: KnowledgeItem, { category, source }: KnowledgeRequest) {
  return !!item && typeof item.id === "string" && !!item.id.trim() && known(sourceLabels, item.type) &&
    (source === "all" || source === item.type) && known(itemCategories, item.category) &&
    (category === "all" || category === item.category) && validCategory(item) &&
    typeof item.title === "string" && typeof item.excerpt === "string" && typeof item.status === "string" &&
    validNumber(item.revision) && (item.score === null || Number.isFinite(item.score));
}

export function checkKnowledgePage(page: KnowledgePage, novelId: string, request: KnowledgeRequest) {
  if (page?.novel_id !== novelId || page.query !== request.q.trim() || !known(modeLabels, page.mode) ||
      (page.mode !== request.mode && page.mode !== "literal") || typeof page.semantic_available !== "boolean" ||
      typeof page.engine !== "string" || !validNumber(page.total) || !Array.isArray(page.items) ||
      !isKnowledgeSource(request.source) || !validOffset(request.offset) ||
      (page.items.length === 0 && request.offset < page.total) ||
      page.items.length > Math.min(knowledgePageSize, Math.max(0, page.total - request.offset)) ||
      page.items.some(item => !validItem(item, request)) ||
      new Set(page.items.map(knowledgeKey)).size !== page.items.length) {
    throw new Error("检索结果与当前作品或条件不符，已停止展示。请重新检索。");
  }
  return page;
}

export function resolveSearch(request: KnowledgeRequest, page: KnowledgePage) {
  const fallback = request.mode !== "literal" && (!page.semantic_available || page.mode === "literal");
  const mode = fallback ? "literal" : request.mode;
  const offset = fallback ? 0 : Math.min(request.offset, lastOffset(page.total));
  return {
    request: { ...request, mode, offset },
    reload: mode !== page.mode || offset !== request.offset,
    notice: fallback ? `${modeLabels[request.mode]}未生效，已切换到字面检索。` : "",
  };
}

export function shortExcerpt(text: string, query: string) {
  const limit = 180;
  const trimmed = text.trim();
  const points = Array.from(trimmed);
  if (points.length <= limit) return trimmed;
  const index = trimmed.indexOf(query);
  const match = index > 0 ? queryLength(trimmed.slice(0, index)) : 0;
  const start = Math.min(points.length - limit, Math.max(0, match - 30));
  return (start ? "…" : "") + points.slice(start, start + limit).join("") + (start + limit < points.length ? "…" : "");
}
