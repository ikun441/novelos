export const researchPageSize = 30;
export const researchFileLimit = 2 * 1024 * 1024;
export const statusLabels = { external: "外部参考", pending: "待确认" } as const;
export const formatLabels = { note: "笔记", md: "MD", txt: "TXT", pdf: "PDF", docx: "DOCX" } as const;
export const targetLabels = { chapter: "章节", entity: "实体", plot_node: "剧情节点" } as const;
export type ResearchStatus = keyof typeof statusLabels;
export type ResearchFormat = keyof typeof formatLabels;
export type ResearchTarget = { target_type: keyof typeof targetLabels; target_id: string; title: string; kind: string };
export type Quote = { start: number; end: number; quote: string };
export type CitationDraft = Quote & { note: string; target: ResearchTarget | null };
export type Citation = Quote & {
  id: string; note: string; target_type: string | null; target_id: string | null; target_title: string | null;
  source_revision: number; stale: boolean; created_at: string;
};

type Metadata = { title: string; source: string; category: string; tags: string[]; status: ResearchStatus; format: ResearchFormat };
type ResearchRecord = Metadata & { id: string; novel_id: string; revision: number; created_at: string; updated_at: string };
export type ResearchSummary = ResearchRecord & { excerpt: string; citation_count: number };
export type ResearchDetail = ResearchRecord & { content: string; citations: Citation[] };
export type ResearchDraft = Metadata & { content: string; tagInput: string };
export type ResearchPage = {
  novel_id: string; items: ResearchSummary[]; total: number; categories: string[]; tags: string[];
  engine: "fts5" | "substring" | "all";
};
export type ResearchFilters = { q: string; category: string; tag: string; status: ResearchStatus | "" };
export const emptyFilters: ResearchFilters = { q: "", category: "", tag: "", status: "" };
const controls = /[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]/;
const validRevision = (value: number) => Number.isSafeInteger(value) && value > 0;

export function pointCount(text: string) {
  let size = 0;
  for (let offset = 0; offset < text.length; size++) offset += text.codePointAt(offset)! > 0xffff ? 2 : 1;
  return size;
}

export function researchBase(novelId: string) {
  if (!novelId.trim()) throw new Error("请先选择作品。");
  return "/novels/" + encodeURIComponent(novelId) + "/research";
}

export function researchQuery(filters: ResearchFilters, offset: number) {
  if (pointCount(filters.q) > 120) throw new Error("搜索词不能超过 120 个字符。");
  if ([filters.q, filters.category, filters.tag].some(value => value.includes("\0"))) throw new Error("搜索条件不能包含空字符。");
  if (!Number.isSafeInteger(offset) || offset < 0) throw new Error("分页位置无效。");
  return "?" + new URLSearchParams({ ...filters, q: filters.q.trim(), limit: String(researchPageSize), offset: String(offset) });
}

export function lastOffset(total: number) {
  return Math.max(0, Math.ceil(total / researchPageSize) - 1) * researchPageSize;
}

export function researchDraft(item?: ResearchDetail): ResearchDraft {
  return {
    title: item?.title ?? "", source: item?.source ?? "", category: item?.category ?? "未分类", tags: [...(item?.tags ?? [])],
    status: item?.status ?? "external", format: item?.format ?? "note", content: item?.content ?? "", tagInput: "",
  };
}

function sameTags(left: string[], right: string[]) {
  return left.length === right.length && left.every((tag, index) => tag === right[index]);
}

export function researchChanged(draft: ResearchDraft, item?: ResearchDetail) {
  const original = item ?? researchDraft();
  return !!draft.tagInput || !sameTags(draft.tags, original.tags) || draft.title !== original.title || draft.source !== original.source ||
    draft.category !== original.category || draft.content !== original.content || draft.status !== original.status || draft.format !== original.format;
}

export function rebaseResearch(draft: ResearchDraft, original: ResearchDetail, latest: ResearchDetail): ResearchDraft {
  if (original.novel_id !== latest.novel_id || original.id !== latest.id || original.revision >= latest.revision) {
    throw new Error("无法合并不同资料或过期版本。");
  }
  const merged = researchDraft(latest);
  for (const field of ["title", "source", "category", "content"] as const) {
    if (draft[field] !== original[field]) merged[field] = draft[field];
  }
  if (draft.status !== original.status) merged.status = draft.status;
  if (!sameTags(draft.tags, original.tags)) merged.tags = [...draft.tags];
  merged.tagInput = draft.tagInput;
  return merged;
}

export function draftTags(draft: ResearchDraft) {
  const added = draft.tagInput.split(/[,，、\n]/).map(tag => tag.trim()).filter(Boolean);
  return [...new Set([...draft.tags, ...added])];
}

export function tagsProblem(tags: string[]) {
  if (tags.length > 16) return "最多添加 16 个标签。";
  if (tags.some(tag => controls.test(tag))) return "标签不能包含控制字符。";
  if (tags.some(tag => !tag.trim() || pointCount(tag) > 40)) return "每个标签须为 1 至 40 个字符。";
  return "";
}

export function draftProblem(draft: ResearchDraft) {
  if ([draft.title, draft.content, draft.source, draft.category].some(value => controls.test(value))) return "资料不能包含控制字符。";
  if (!draft.title.trim() || pointCount(draft.title) > 160) return "标题须为 1 至 160 个字符。";
  if (pointCount(draft.source) > 500) return "来源不能超过 500 个字符。";
  if (!draft.category.trim() || pointCount(draft.category) > 60) return "分类须为 1 至 60 个字符。";
  if (!Object.hasOwn(statusLabels, draft.status)) return "请选择外部参考或待确认。";
  if (!Object.hasOwn(formatLabels, draft.format)) return "资料格式无效。";
  if (!draft.content.trim() || pointCount(draft.content) > 200000) return "正文须为 1 至 200,000 个字符。";
  return tagsProblem(draftTags(draft));
}

export function researchPayload(draft: ResearchDraft, revision?: number) {
  if (revision !== undefined && !validRevision(revision)) throw new Error("资料版本无效，请重新核对。");
  const issue = draftProblem(draft);
  if (issue) throw new Error(issue);
  return {
    title: draft.title.trim(), source: draft.source.trim(), category: draft.category.trim(),
    tags: draftTags(draft), status: draft.status, content: draft.content,
    ...(revision === undefined ? { format: draft.format } : { revision }),
  };
}

function filenameFormat(filename: string) {
  const match = /^(.+)\.(md|txt|pdf|docx)$/i.exec(filename);
  if (pointCount(filename) > 500) throw new Error("文件名不能超过 500 个字符。");
  if (!match || !match[1].replace(/[. ]/g, "") || /[\\/:\x00-\x1f\x7f-\x9f]/.test(filename)) throw new Error("请选择 MD、TXT、PDF 或 DOCX 文件。");
  return match[2].toLowerCase() as Exclude<ResearchFormat, "note">;
}

export function importFormat(filename: string, size: number) {
  if (!Number.isSafeInteger(size) || size <= 0 || size > researchFileLimit) throw new Error("文件不能为空，且不能超过 2 MiB。");
  return filenameFormat(filename);
}

export function fileBase64(bytes: Uint8Array) {
  let binary = "";
  for (let offset = 0; offset < bytes.length; offset += 8192) {
    binary += String.fromCharCode(...bytes.subarray(offset, offset + 8192));
  }
  return btoa(binary);
}

export function importedDraft(filename: string, extracted: { format: ResearchFormat; content: string }): ResearchDraft {
  if (extracted?.format !== filenameFormat(filename) || typeof extracted.content !== "string" ||
      !extracted.content.trim() || pointCount(extracted.content) > 200000) throw new Error("抽取结果为空、格式不符或正文过长，请检查原文件。");
  return {
    ...researchDraft(), title: Array.from(filename.slice(0, filename.lastIndexOf(".")).trim()).slice(0, 160).join(""),
    source: filename, format: extracted.format, content: extracted.content,
  };
}

export function editResearchText(previous: string, next: string) {
  if (!previous.includes("\r")) return next;
  const displayed = previous.replace(/\r\n?/g, "\n");
  if (displayed === next) return previous;
  let prefix = 0;
  while (prefix < displayed.length && displayed[prefix] === next[prefix]) prefix++;
  let suffix = 0;
  while (suffix < Math.min(displayed.length, next.length) - prefix &&
    displayed[displayed.length - suffix - 1] === next[next.length - suffix - 1]) suffix++;
  const rawStart = rawOffset(previous, prefix);
  const rawEnd = rawOffset(previous, displayed.length - suffix);
  return previous.slice(0, rawStart) + next.slice(prefix, next.length - suffix) + previous.slice(rawEnd);
}

function rawOffset(content: string, index: number) {
  let offset = index;
  for (let cursor = content.indexOf("\r\n"); cursor !== -1 && cursor < offset; cursor = content.indexOf("\r\n", cursor + 2)) offset++;
  return offset;
}

export function quoteFromSelection(content: string, from: number, to: number): Quote {
  if (!Number.isInteger(from) || !Number.isInteger(to) || from < 0 || from >= to) throw new Error("请在原文中选中要摘录的文字。");
  const rawStart = rawOffset(content, from);
  const rawEnd = rawOffset(content, to);
  if (rawEnd > content.length) throw new Error("选区超出原文，请重新选择。");
  if ([rawStart, rawEnd].some(index => index > 0 && content.codePointAt(index - 1)! > 0xffff)) throw new Error("请选择完整的字符。");
  const quote = content.slice(rawStart, rawEnd);
  const length = pointCount(quote);
  if (length > 2000) throw new Error("单条引文最多 2,000 个字符，请缩小选区。");
  const start = pointCount(content.slice(0, rawStart));
  return { start, end: start + length, quote };
}

export function quoteLocation(content: string, selection: Quote) {
  const { start, end, quote } = selection;
  if (!Number.isSafeInteger(start) || start < 0 || end <= start || end - start !== pointCount(quote) || end - start > 2000) return null;
  const points = Array.from(content);
  if (points.slice(start, end).join("") !== quote) return null;
  const from = points.slice(0, start).join("").replace(/\r\n/g, "\n").length;
  return { from, to: from + quote.replace(/\r\n/g, "\n").length };
}

export function citationNoteProblem(note: string) {
  if (controls.test(note)) return "引文备注不能包含控制字符。";
  return pointCount(note) > 500 ? "引文备注不能超过 500 个字符。" : "";
}

export function citationPayload(item: ResearchDetail, draft: CitationDraft) {
  if (!validRevision(item.revision)) throw new Error("资料版本无效，请重新核对。");
  if (!quoteLocation(item.content, draft)) throw new Error("原文位置已变，请重新选取引文。");
  const problem = citationNoteProblem(draft.note);
  if (problem) throw new Error(problem);
  const { target, start, end, quote, note } = draft;
  if (target && (!Object.hasOwn(targetLabels, target.target_type) || !target.target_id.trim())) throw new Error("关联对象无效。");
  return { revision: item.revision, start, end, quote, note, target_type: target?.target_type ?? null, target_id: target?.target_id ?? null };
}

const strings = (values: string[]) => Array.isArray(values) && values.every(value => typeof value === "string");
const validId = (value: string) => typeof value === "string" && !!value.trim();
const count = (value: number) => Number.isSafeInteger(value) && value >= 0;
function validRecord(record: ResearchRecord, novelId: string) {
  return record?.novel_id === novelId && validId(record.id) && validRevision(record.revision) && strings(record.tags) &&
    strings([record.title, record.source, record.category, record.created_at, record.updated_at]) &&
    Object.hasOwn(statusLabels, record.status) && Object.hasOwn(formatLabels, record.format);
}

export function checkResearchPage(page: ResearchPage, novelId: string) {
  if (page?.novel_id !== novelId || !count(page.total) || !strings(page.categories) || !strings(page.tags) ||
      !["all", "fts5", "substring"].includes(page.engine) || !Array.isArray(page.items) ||
      page.items.some(item => !validRecord(item, novelId) || typeof item.excerpt !== "string" || !count(item.citation_count)) ||
      new Set(page.items.map(item => item.id)).size !== page.items.length) throw new Error("资料列表格式异常或与当前作品不符。");
}

export function checkResearchDetail(item: ResearchDetail, novelId: string, id?: string) {
  if (!validRecord(item, novelId) || (id !== undefined && item.id !== id) || typeof item.content !== "string" ||
      !Array.isArray(item.citations) || item.citations.some(citation => !validId(citation?.id) || !count(citation.start) ||
        !count(citation.end) || !validRevision(citation.source_revision) || typeof citation.stale !== "boolean" ||
        (citation.target_type !== null && !Object.hasOwn(targetLabels, citation.target_type)) ||
        !strings([citation.quote, citation.note, citation.created_at]) ||
        [citation.target_type, citation.target_id, citation.target_title].some(value => value !== null && typeof value !== "string"))) {
    throw new Error("资料详情格式异常或与当前作品、资料不符。");
  }
}

export function checkResearchTargets(targets: ResearchTarget[]) {
  if (!Array.isArray(targets) || targets.some(target => !target || !Object.hasOwn(targetLabels, target.target_type) ||
    !validId(target.target_id) || pointCount(target.target_id) > 120 || !strings([target.title, target.kind]))) throw new Error("关联对象格式异常，请重新加载。");
}
