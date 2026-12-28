export const scopeLabels = { book: "全书", volume: "单卷", chapter: "单章", character: "人物", plot: "剧情", world: "世界观", branch: "实验分支" } as const;
export const reportStatuses = {
  queued: "排队中", running: "分析中", completed: "已完成", failed: "失败", cancelled: "已取消", interrupted: "已中断",
} as const;
export const reportPageSize = 20;
export const focusLimit = 1000;
export const foreshadowingReviewFocus = "逐项审查伏笔的埋设、表层与真实含义、计划与实际回收及超期提醒；按已授权的来源给出回收建议和证据。计划不等于实际回收；未读取章节正文时明确证据不足，不确认已回收。正式回收须作者确认，不修改伏笔状态。";
export type ReportScope = keyof typeof scopeLabels;
export type ReportStatus = keyof typeof reportStatuses;
export type ReportSubject = { scope: ReportScope; target_id: string | null };
export type ReportTarget = ReportSubject & { title: string; required_capabilities?: string[] };
export type ReportProfile = { id: string; name: string; capabilities: string[]; available: boolean };
export type ReportOptions = { novel_id: string; targets: ReportTarget[]; profiles: ReportProfile[] };
export type ReportDraft = ReportSubject & { profile_id: string; focus: string };
export type ReportFilters = { scope: ReportScope | ""; target_id: string | null };
export const allReports: ReportFilters = { scope: "", target_id: null };
export type ReportSummary = ReportDraft & {
  id: string; novel_id: string; title: string; profile_name: string; status: ReportStatus; previous_id: string | null;
  created_at: string; updated_at: string; source_count: number; error: string;
};
export type ReportPage = { novel_id: string; total: number; items: ReportSummary[] };
export type ReportSource = { type: string; id: string; title: string; revision: number | null };
export type ReportPreview = {
  novel_id: string; profile_id: string; profile_name: string; capabilities: string[]; model: string; sources: ReportSource[]; input_chars: number;
  estimated_tokens: number; parts: number; snapshot: string;
};
export type ReportDetail = ReportSummary & { content: string; sources: ReportSource[]; stale: boolean; model: string };
export type ReportLink = ReportSubject & Pick<ReportSummary, "novel_id" | "id" | "profile_id" | "previous_id"> & { branch_revision?: number };

const required = {
  book: "read_chapters", volume: "read_chapters", chapter: "read_chapters", character: "read_characters",
  plot: "read_story_graph", world: "read_world", branch: "read_branches",
} as const;
const accessLabels = {
  read_chapters: "章节内容", read_characters: "人物基础信息与知识边界", read_story_graph: "剧情图谱", read_world: "世界观设定",
  read_branches: "实验分支",
};
const branchPermissions = new Map([
  ["read_branches", "实验分支"], ["read_chapters", "章节内容"], ["read_characters", "人物基础信息"],
  ["read_character_psychology", "人物心理档案（命运）"], ["read_story_graph", "剧情图谱"],
]);
const branchSources = new Map([
  ["branch_chapter", ["read_chapters"]], ["branch_character", ["read_characters", "read_character_psychology"]],
  ["branch_plot_node", ["read_story_graph"]], ["branch_plot_edge", ["read_story_graph"]],
]);
const validId = (id: string) => typeof id === "string" && !!id.trim() && id !== "." && id !== ".." && !id.includes("\0");
const nonnegative = (value: number) => Number.isSafeInteger(value) && value >= 0;
const isScope = (value: string): value is ReportScope => typeof value === "string" && Object.hasOwn(scopeLabels, value);
const strings = (values: unknown[]) => values.every(value => typeof value === "string");

export function needsTarget(scope: ReportScope | "") {
  return scope === "volume" || scope === "chapter" || scope === "character" || scope === "branch";
}

function branchRequirements(target?: ReportTarget) {
  if (target?.scope !== "branch" || !validSubject(target) || !Array.isArray(target.required_capabilities)) return null;
  const grants = new Set(target.required_capabilities);
  if (grants.size < 2 || !grants.has(required.branch) || grants.has("read_characters") !== grants.has("read_character_psychology") ||
      target.required_capabilities.some(permission => !branchPermissions.has(permission))) return null;
  return [...grants];
}

function validSubject(item: ReportSubject) {
  return !!item && isScope(item.scope) && (needsTarget(item.scope) ? item.target_id !== null && validId(item.target_id) : item.target_id === null);
}

export function sameSubject(left: ReportSubject, right: ReportSubject) {
  return left.scope === right.scope && left.target_id === right.target_id;
}

export function reportBase(novelId: string) {
  if (!validId(novelId)) throw new Error("请先选择作品。");
  return `/novels/${encodeURIComponent(novelId)}/reports`;
}

export function reportPath(novelId: string, id: string, action?: "cancel" | "rerun") {
  if (!validId(id)) throw new Error("报告编号无效。");
  return `${reportBase(novelId)}/${encodeURIComponent(id)}${action ? "/" + action : ""}`;
}

export function reportQuery(filters: ReportFilters, offset = 0) {
  const { scope, target_id } = filters;
  if ((scope !== "" && !isScope(scope)) || (target_id !== null && (!needsTarget(scope) || !validId(target_id))) || !nonnegative(offset)) {
    throw new Error("报告筛选条件或分页无效。");
  }
  return "?" + new URLSearchParams({ scope, target_id: target_id ?? "", limit: String(reportPageSize), offset: String(offset) });
}

export function reportLastOffset(total: number) {
  return Math.max(0, Math.ceil(total / reportPageSize) - 1) * reportPageSize;
}

export function checkReportOptions(options: ReportOptions, novelId: string) {
  if (options?.novel_id !== novelId || !Array.isArray(options.targets) || !Array.isArray(options.profiles) ||
      options.targets.some(target => !validSubject(target) || typeof target.title !== "string" ||
        (target.scope === "branch" && !branchRequirements(target))) ||
      new Set(options.targets.map(target => JSON.stringify([target.scope, target.target_id]))).size !== options.targets.length ||
      options.profiles.some(profile => !profile || !validId(profile.id) || typeof profile.name !== "string" ||
        typeof profile.available !== "boolean" || !Array.isArray(profile.capabilities) || !strings(profile.capabilities)) ||
      new Set(options.profiles.map(profile => profile.id)).size !== options.profiles.length) {
    throw new Error("分析选项无效或与当前作品不符，请刷新。");
  }
  return options;
}

export function profileAccess(scope: ReportScope, profile?: Pick<ReportProfile, "capabilities">, target?: ReportTarget) {
  if (scope === "branch") {
    const grants = branchRequirements(target);
    return grants ? grants.map(permission => branchPermissions.get(permission)).join("、") : "实验分支及所选分支包含的全部资料类别";
  }
  const labels: string[] = [accessLabels[required[scope]]];
  if (scope === "volume") labels.unshift("卷摘要");
  if (scope === "plot" && profile?.capabilities.includes("read_foreshadowing")) {
    labels.push("伏笔登记");
    if (profile.capabilities.includes("read_chapters")) labels.push("伏笔直接关联的章节正文与完成进度");
  }
  if (scope === "world" && profile?.capabilities.includes("read_relationships")) labels.push("设定关联");
  if (scope === "character") {
    if (profile?.capabilities.includes("read_character_psychology")) labels.push("心理档案与状态记录");
    if (profile?.capabilities.includes("read_relationships")) labels.push("人物关系");
  }
  return labels.join("、");
}

export function eligibleProfiles(options: ReportOptions, scope: ReportScope, targetId: string | null = null) {
  const grants = scope === "branch" ? branchRequirements(options.targets.find(target =>
    target.scope === scope && target.target_id === targetId)) : [required[scope]];
  if (!grants) return [];
  return options.profiles.filter(profile => profile.available && grants.every(permission => profile.capabilities.includes(permission)));
}

export function focusLength(focus: string) {
  return Array.from(focus).length;
}

export function reportChanged(initial: ReportDraft, draft: ReportDraft) {
  return !sameSubject(initial, draft) || initial.profile_id !== draft.profile_id || initial.focus !== draft.focus;
}

export function isActive(report: ReportSummary) {
  return report.status === "queued" || report.status === "running";
}

export function reportProblem(novelId: string, options: ReportOptions, draft: ReportDraft, previous?: ReportSummary | null) {
  if (options.novel_id !== novelId || !isScope(draft.scope)) return "分析选项与当前作品或范围不符。";
  if (previous && (!validSummary(previous, novelId) || isActive(previous) || !sameSubject(previous, draft) || previous.focus !== draft.focus)) {
    return "追踪只能沿用本书非活动报告的范围、目标和分析重点。";
  }
  if (draft.scope === "branch" && !draft.target_id) return "请选择本书中的实验分支。";
  if (!validSubject(draft)) return needsTarget(draft.scope) ? "请选择本书中的分析目标。" : "此范围无需指定目标。";
  const target = options.targets.find(item => sameSubject(item, draft));
  if (!target) return "当前目标已不可用，请刷新选项或另建报告。";
  if (typeof draft.focus !== "string" || draft.focus.includes("\0") || focusLength(draft.focus) > focusLimit) return "分析重点不能包含空字符，且最多 1,000 个字符。";
  const eligible = eligibleProfiles(options, draft.scope, draft.target_id);
  if (!eligible.length) return `暂无可用档案，请在本书启用具备「${profileAccess(draft.scope, undefined, target)}」读取权限和可用模型的档案。`;
  if (!eligible.some(profile => profile.id === draft.profile_id)) return "请选择有对应权限的可用档案。";
  return "";
}

export function reportRequest(novelId: string, options: ReportOptions, draft: ReportDraft, previous?: ReportSummary | null, preview?: ReportPreview) {
  checkReportOptions(options, novelId);
  const problem = reportProblem(novelId, options, draft, previous);
  if (problem) throw new Error(problem);
  const { scope, target_id, profile_id, focus } = draft;
  const target = options.targets.find(item => sameSubject(item, draft));
  const confirmation = preview ? { expected_snapshot: checkReportPreview(preview, novelId, draft, target).snapshot } : {};
  return previous ? { path: reportPath(novelId, previous.id, "rerun"), body: { profile_id, ...confirmation } }
    : { path: reportBase(novelId), body: { scope, target_id, profile_id, focus, ...confirmation } };
}

export function reportCancelPath(novelId: string, item: ReportSummary) {
  if (item.novel_id !== novelId || !isActive(item)) throw new Error("只能取消本书正在排队或分析的报告。");
  return reportPath(novelId, item.id, "cancel");
}

function validSummary(item: ReportSummary, novelId: string) {
  return validSubject(item) && item.novel_id === novelId && validId(item.id) && validId(item.profile_id) &&
    strings([item.title, item.profile_name, item.focus, item.created_at, item.updated_at, item.error, item.status]) &&
    Object.hasOwn(reportStatuses, item.status) && nonnegative(item.source_count) &&
    (item.previous_id === null || (validId(item.previous_id) && item.previous_id !== item.id));
}

export function checkReportPage(page: ReportPage, novelId: string, filters: ReportFilters) {
  if (page?.novel_id !== novelId || !Array.isArray(page.items) || !nonnegative(page.total) ||
      page.items.length > Math.min(page.total, reportPageSize) || page.items.some(item => !validSummary(item, novelId) ||
        (filters.scope && filters.scope !== item.scope) || (filters.target_id !== null && filters.target_id !== item.target_id)) ||
      new Set(page.items.map(item => item.id)).size !== page.items.length || page.items.filter(isActive).length > 1) {
    throw new Error("报告列表无效或与当前筛选不符，请刷新。");
  }
  return page;
}

function validSources(sources: ReportSource[], subject: ReportSubject, capabilities?: string[], target?: ReportTarget) {
  if (!Array.isArray(sources) || !sources.every(source => source && validId(source.id) && validId(source.type) &&
      typeof source.title === "string" && (source.revision === null || nonnegative(source.revision)))) return false;
  if (subject.scope !== "branch") return !sources.some(source => source.type === "branch" || source.type.startsWith("branch_"));
  const header = sources[0];
  if (sources.length < 2 || header.type !== "branch" || header.id !== subject.target_id || !header.revision ||
      !header.title.trim().endsWith(" · r" + header.revision)) return false;
  const needed = new Set<string>([required.branch]);
  const seen = new Set<string>();
  for (const source of sources.slice(1)) {
    const grants = branchSources.get(source.type);
    const key = JSON.stringify([source.type, source.id]);
    if (!grants || !source.title.trim() || source.revision !== header.revision || seen.has(key)) return false;
    seen.add(key);
    for (const permission of grants) needed.add(permission);
  }
  if (needed.has("read_story_graph") && !sources.some(source => source.type === "branch_plot_node")) return false;
  if (capabilities && ![...needed].every(permission => capabilities.includes(permission))) return false;
  if (!target) return true;
  const expected = branchRequirements(target);
  return sameSubject(subject, target) && target.title === header.title && expected?.length === needed.size &&
    expected.every(permission => needed.has(permission));
}

export function checkReportPreview(item: ReportPreview, novelId: string, draft: ReportDraft, target?: ReportTarget) {
  if (!validSubject(draft) || item?.novel_id !== novelId || item.profile_id !== draft.profile_id || !validId(item.profile_name) || !validId(item.model) ||
      !Array.isArray(item.capabilities) || !strings(item.capabilities) || !item.capabilities.includes(required[draft.scope]) ||
      !item.sources?.length || ![item.parts, item.estimated_tokens, item.input_chars].every(count => nonnegative(count) && count > 0) ||
      item.parts > 128 || item.input_chars > item.parts * 50000 || item.estimated_tokens > item.parts * 16000 ||
      typeof item.snapshot !== "string" || !/^[0-9a-f]{64}$/.test(item.snapshot)) {
    throw new Error("分析预览无效或与当前作品、档案不符，请重新预览。");
  }
  if (!validSources(item.sources, draft, item.capabilities, target)) {
    throw new Error(draft.scope === "branch" ? "分支版本、来源或授权不符，请返回并刷新选项后重新预览。" : "分析预览来源无效，请重新预览。");
  }
  return item;
}

export function checkReportDetail(item: ReportDetail, novelId: string, expected?: string | ReportLink) {
  const id = typeof expected === "string" ? expected : expected?.id;
  if (!validSummary(item, novelId) || (id !== undefined && item.id !== id) || !strings([item.content, item.model]) ||
      typeof item.stale !== "boolean" || !validSources(item.sources, item) || item.sources.length !== item.source_count) {
    throw new Error("报告详情无效或与当前作品、编号不符。");
  }
  if (expected && typeof expected !== "string" && (expected.novel_id !== novelId || !sameSubject(item, expected) ||
      item.profile_id !== expected.profile_id || item.previous_id !== expected.previous_id ||
      (expected.branch_revision !== undefined && item.sources[0]?.revision !== expected.branch_revision))) {
    throw new Error("报告与选中的目标、档案或追踪关系不符，请刷新。");
  }
  return item;
}

export function checkReportCreated(item: ReportDetail, novelId: string, draft: ReportDraft, previous?: ReportSummary | null, preview?: ReportPreview) {
  checkReportDetail(item, novelId);
  if (!sameSubject(item, draft) || item.profile_id !== draft.profile_id || item.focus.trim() !== draft.focus.trim() ||
      item.previous_id !== (previous?.id ?? null) || (previous && (previous.novel_id !== novelId || !sameSubject(previous, item)))) {
    throw new Error("返回的报告与本次提交不符，请先核对历史。");
  }
  if (item.scope === "branch") {
    if (!preview) throw new Error("未找到已确认的分支预览，请先核对历史。");
    const changes = sourceChanges(checkReportPreview(preview, novelId, draft).sources, item.sources);
    if (changes.added || changes.removed || changes.changed || item.model !== preview.model || item.profile_name !== preview.profile_name) {
      throw new Error("分支报告与已确认的快照或档案不符，请先核对历史。");
    }
  }
  return item;
}

export function reportLink({ id, novel_id, scope, target_id, profile_id, previous_id, sources }: ReportSummary & { sources?: ReportSource[] }): ReportLink {
  const link: ReportLink = { id, novel_id, scope, target_id, profile_id, previous_id };
  if (scope === "branch" && sources?.[0]?.revision) link.branch_revision = sources[0].revision;
  return link;
}

export function checkReportTrace(item: ReportLink, trail: ReportLink[]) {
  const next = trail[trail.length - 1];
  if (next && (next.previous_id !== item.id || next.novel_id !== item.novel_id || !sameSubject(next, item) ||
      trail.some(link => link.id === item.id || link.id === item.previous_id))) {
    throw new Error("前序报告与当前追踪链不符，已停止跳转。");
  }
}

export function compareProblem(baseline: ReportSummary, current: ReportSummary) {
  if (baseline.novel_id !== current.novel_id || !validSubject(baseline) || !sameSubject(baseline, current)) return "仅可对照同一作品、同范围且同目标的报告。";
  if (baseline.status !== "completed" || current.status !== "completed") return "只能对照两份已完成的报告。";
  if (baseline.id === current.id) return "请从历史中选择另一份已完成的报告。";
  return "";
}

export function reportRelation(baseline: ReportSummary, current: ReportSummary) {
  const problem = compareProblem(baseline, current);
  if (problem) throw new Error(problem);
  if (current.previous_id === baseline.id) return "当前报告追踪自基准报告";
  if (baseline.previous_id === current.id) return "基准报告追踪自当前报告";
  if (current.previous_id && current.previous_id === baseline.previous_id) return "两份报告有同一前序";
  return "同目标报告，非直接前后序";
}

export function sourceChanges(baseline: ReportSource[], current: ReportSource[]) {
  const key = (source: ReportSource) => JSON.stringify([source.type, source.id]);
  const remaining = new Map(baseline.map(source => [key(source), source]));
  let added = 0;
  let changed = 0;
  for (const source of current) {
    const previous = remaining.get(key(source));
    if (!previous) added++;
    else if (source.revision !== previous.revision || source.title !== previous.title) changed++;
    remaining.delete(key(source));
  }
  return { added, removed: remaining.size, changed };
}
