export const decisionPageSize = 30;
export const decisionLinkLimit = 50;
export const outcomeLabels = { accepted: "已接受", rejected: "已否决", revised: "已修订" } as const;
export const statusLabels = { ...outcomeLabels, superseded: "已替代" } as const;
export const targetLabels = { character: "人物", world: "世界设定", chapter: "章节", plot_node: "剧情节点", proposal: "Agent 提案" } as const;
export type DecisionOutcome = keyof typeof outcomeLabels;
export type DecisionStatus = keyof typeof statusLabels;
export type DecisionLink = { target_type: keyof typeof targetLabels; target_id: string; title: string | null };
export type DecisionFilters = { q: string; status: DecisionStatus | ""; target: DecisionLink | null };
export const emptyFilters: DecisionFilters = { q: "", status: "", target: null };

type DecisionText = { title: string; reason: string; author_decision: string; links: DecisionLink[] };
type Settings = { original_content: string; suggested_content: string };
export type DecisionDraft = DecisionText & Settings & { status: DecisionOutcome };
export type DecisionSummary = DecisionText & {
  id: string; novel_id: string; revision: number; created_at: string; updated_at: string;
  status: DecisionStatus; original_status: DecisionOutcome; origin: "author" | "proposal";
  supersedes_id: string | null; superseded_by_id: string | null;
};
export type DecisionDetail = DecisionSummary & Settings;
export type DecisionPage = { novel_id: string; items: DecisionSummary[]; total: number };

const validId = (value: string) => typeof value === "string" && !!value.trim() && !value.includes("\0");
const validRevision = (value: number) => Number.isSafeInteger(value) && value > 0;

export function pointCount(value: string) {
  let count = 0;
  for (let offset = 0; offset < value.length; count++) offset += value.codePointAt(offset)! > 0xffff ? 2 : 1;
  return count;
}

export function decisionBase(novelId: string) {
  if (!validId(novelId)) throw new Error("请先选择作品。");
  return "/novels/" + encodeURIComponent(novelId) + "/decisions";
}

export function decisionPath(novelId: string, id: string) {
  if (!validId(id)) throw new Error("决策编号无效。");
  return decisionBase(novelId) + "/" + encodeURIComponent(id);
}

function validLink(link: DecisionLink) {
  return link && Object.hasOwn(targetLabels, link.target_type) && validId(link.target_id) && pointCount(link.target_id) <= 120 &&
    (link.title === null || typeof link.title === "string");
}

export function linkKey(link: DecisionLink) {
  return link.target_type + ":" + link.target_id.trim();
}

export function linkLabel(link: DecisionLink) {
  return targetLabels[link.target_type] + " · " + (link.title ?? "已删除 · " + link.target_id);
}

export function decisionQuery({ q, status, target }: DecisionFilters, offset: number) {
  if (pointCount(q) > 120 || q.includes("\0")) throw new Error("搜索词最多 120 个字符，不能包含空字符。");
  if (status && !Object.hasOwn(statusLabels, status)) throw new Error("筛选状态无效。");
  if (target && !validLink(target)) throw new Error("筛选对象无效。");
  if (!Number.isSafeInteger(offset) || offset < 0) throw new Error("分页位置无效。");
  return "?" + new URLSearchParams({
    q: q.trim(), status, target_type: target?.target_type ?? "", target_id: target?.target_id ?? "",
    limit: String(decisionPageSize), offset: String(offset),
  });
}

export function lastOffset(total: number, size = decisionPageSize) {
  return Math.max(0, Math.ceil(total / size) - 1) * size;
}

export function decisionTargets(result: { items: DecisionLink[] }) {
  if (!Array.isArray(result?.items) || !result.items.every(validLink)) throw new Error("关联对象列表无效。");
  const unique = new Map<string, DecisionLink>();
  for (const link of result.items) {
    if (link.title !== null) unique.set(linkKey(link), link);
  }
  return [...unique.values()];
}

export function filterTargets(items: DecisionLink[], type: string, query: string) {
  const word = query.trim().toLowerCase();
  return items.filter(link => link.title !== null && (!type || link.target_type === type) &&
    (!word || link.title.toLowerCase().includes(word) || link.target_id.toLowerCase().includes(word)));
}

export function toggleLink(links: DecisionLink[], target: DecisionLink) {
  const key = linkKey(target);
  if (links.some(link => linkKey(link) === key)) return links.filter(link => linkKey(link) !== key);
  if (links.length >= decisionLinkLimit || target.title === null) return links;
  return [...links, target];
}

export function canSupersede(item: DecisionSummary) {
  return item.status !== "superseded" && item.superseded_by_id === null;
}

export function decisionDraft(item?: DecisionDetail): DecisionDraft {
  if (item && !canSupersede(item)) throw new Error("此记录已被替代，请查看后继决策。");
  return {
    title: item?.title ?? "", original_content: item?.original_content ?? "", suggested_content: item?.suggested_content ?? "",
    reason: "", author_decision: "", status: item ? "revised" : "accepted",
    links: item?.links.filter(link => link.title !== null).map(link => ({ ...link })) ?? [],
  };
}

export function decisionChanged(draft: DecisionDraft, initial: DecisionDraft) {
  return draft.title !== initial.title || draft.original_content !== initial.original_content ||
    draft.suggested_content !== initial.suggested_content || draft.reason !== initial.reason ||
    draft.author_decision !== initial.author_decision || draft.status !== initial.status ||
    draft.links.length !== initial.links.length || draft.links.some((link, index) => linkKey(link) !== linkKey(initial.links[index]));
}

export function decisionProblem(draft: DecisionDraft) {
  const { title, original_content, suggested_content, reason, author_decision, links, status } = draft;
  if ([title, original_content, suggested_content, reason, author_decision].some(text => text.includes("\0"))) return "决策不能包含空字符。";
  if (!title.trim() || pointCount(title) > 160) return "标题须为 1 至 160 个字符。";
  if (!original_content.trim() && !suggested_content.trim()) return "原始设定与建议设定至少填写一项。";
  if (pointCount(original_content) > 200000 || pointCount(suggested_content) > 200000) return "每项设定最多 200,000 个字符。";
  if (!reason.trim() || pointCount(reason) > 4000) return "修改原因须为 1 至 4,000 个字符。";
  if (!author_decision.trim() || pointCount(author_decision) > 4000) return "作者决定须为 1 至 4,000 个字符。";
  if (!Object.hasOwn(outcomeLabels, status)) return "请选择接受、否决或修订。";
  if (links.length > decisionLinkLimit) return "最多关联 50 个对象。";
  if (links.some(link => !validLink(link) || link.title === null)) return "请移除无效或已删除的关联。";
  if (new Set(links.map(linkKey)).size !== links.length) return "不能重复关联同一对象。";
  return "";
}

export function decisionRequest(novelId: string, draft: DecisionDraft, previous: DecisionDetail | null) {
  const problem = decisionProblem(draft);
  if (problem) throw new Error(problem);
  if (previous && (previous.novel_id !== novelId || !canSupersede(previous) || !validRevision(previous.revision))) {
    throw new Error("无法替代其他作品或已失效的决策，请核对原记录。");
  }
  return {
    path: previous ? decisionPath(novelId, previous.id) + "/supersede" : decisionBase(novelId),
    body: {
      title: draft.title.trim(), original_content: draft.original_content, suggested_content: draft.suggested_content,
      reason: draft.reason.trim(), author_decision: draft.author_decision.trim(), status: draft.status,
      links: draft.links.map(({ target_type, target_id }) => ({ target_type, target_id: target_id.trim() })),
      ...(previous ? { revision: previous.revision } : {}),
    },
  };
}

function validSummary(item: DecisionSummary, novelId: string) {
  return item && item.novel_id === novelId && validId(item.id) && validRevision(item.revision) &&
    [item.title, item.reason, item.author_decision, item.created_at, item.updated_at].every(value => typeof value === "string") &&
    Object.hasOwn(statusLabels, item.status) && Object.hasOwn(outcomeLabels, item.original_status) &&
    (item.origin === "author" || item.origin === "proposal") && Array.isArray(item.links) && item.links.every(validLink) &&
    [item.supersedes_id, item.superseded_by_id].every(id => id === null || (validId(id) && id !== item.id));
}

export function checkDecisionPage(page: DecisionPage, novelId: string) {
  if (page?.novel_id !== novelId || !Number.isSafeInteger(page.total) || page.total < 0 || !Array.isArray(page.items) ||
      page.items.length > page.total || !page.items.every(item => validSummary(item, novelId)) ||
      new Set(page.items.map(item => item.id)).size !== page.items.length) throw new Error("决策列表无效或与当前作品不符。");
}

export function checkDecisionDetail(item: DecisionDetail, novelId: string, id?: string) {
  if (!validSummary(item, novelId) || (id !== undefined && item.id !== id) ||
      typeof item.original_content !== "string" || typeof item.suggested_content !== "string") {
    throw new Error("决策详情无效或与当前作品、所选记录不符。");
  }
}

export function checkDecisionCreated(item: DecisionDetail, novelId: string, previous: DecisionDetail | null) {
  checkDecisionDetail(item, novelId);
  if (item.id === previous?.id || item.supersedes_id !== (previous?.id ?? null) || item.origin !== "author") {
    throw new Error("未收到对应的新决策，请核对记录。");
  }
}

export function highlightChange(original: string, suggested: string) {
  const before = original.match(/\r\n|./gsu) ?? [];
  const after = suggested.match(/\r\n|./gsu) ?? [];
  const limit = Math.min(before.length, after.length);
  let start = 0;
  let suffix = 0;
  while (start < limit && before[start] === after[start]) start++;
  while (suffix < limit - start && before[before.length - suffix - 1] === after[after.length - suffix - 1]) suffix++;
  return [before, after].map(tokens => ({
    prefix: tokens.slice(0, start).join(""), change: tokens.slice(start, tokens.length - suffix).join(""),
    suffix: tokens.slice(tokens.length - suffix).join(""),
  }));
}

export function showWhitespace(text: string) {
  return text.replace(/\r\n?|\n|[ \t　]/g, token => {
    if (token === " ") return "·";
    if (token === "　") return "□";
    if (token === "\t") return "⇥";
    return token === "\r\n" ? "⟨CRLF⟩\n" : token === "\r" ? "⟨CR⟩\n" : "⟨LF⟩\n";
  });
}
