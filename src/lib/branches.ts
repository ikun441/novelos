export const branchKinds = { chapter: "章节正文", character: "人物命运", plot_node: "节点摘要" };
export const draftLimits = { chapter: 200000, character: 2000, plot_node: 12000 };
export const branchStates = {
  unchanged: "未改动", changed: "可合并", upstream: "正式已更新", conflict: "有冲突", identical: "已一致", missing: "目标缺失",
};
export const branchActions = { created: "创建", forked: "复制", edited: "保存草稿", merged: "合并", rebased: "更新基线" };
export type BranchKind = keyof typeof branchKinds;
export type BranchState = keyof typeof branchStates;
export type BranchAction = "merge" | "rebase";
export type BranchRef = { kind: BranchKind; target_id: string };
export type BranchTarget = BranchRef & { title: string };
export type BranchOptions = { novel_id: string; targets: BranchTarget[] };
export type BranchSummary = {
  id: string; novel_id: string; name: string; parent_id: string | null; parent_revision: number | null;
  revision: number; item_count: number; created_at: string; updated_at: string;
};
export type BranchList = { novel_id: string; items: BranchSummary[] };
export type SnapshotItem = BranchTarget & { base: string; base_revision: number; draft: string };
export type BranchItem = SnapshotItem & { current: string | null; current_revision: number | null; state: BranchState };
export type BranchVersion = { novel_id: string; branch_id: string; revision: number; items: SnapshotItem[] };
export type BranchDetail = BranchSummary & {
  items: BranchItem[];
  edges: { id: string; source: string; target: string; kind: string; condition: string }[];
  history: { revision: number; action: keyof typeof branchActions; created_at: string; targets: BranchRef[] }[];
};

export const branchKey = (item: BranchRef) => item.kind + ":" + item.target_id;
const reference = ({ kind, target_id }: BranchRef) => ({ kind, target_id });
const text = (value: unknown): value is string => typeof value === "string" && !value.includes("\0");
const validId = (value: string) => text(value) && !!value.trim() && value !== "." && value !== "..";
const revision = (value: unknown): value is number => Number.isSafeInteger(value) && Number(value) > 0;
const validRef = (item: BranchRef) => !!item && text(item.kind) && Object.hasOwn(branchKinds, item.kind) && validId(item.target_id);
const uniqueRefs = (items: BranchRef[]) => Array.isArray(items) && items.every(validRef) && new Set(items.map(branchKey)).size === items.length;
const validTarget = (item: BranchTarget) => validRef(item) && text(item.title);
const validCount = (count: number) => Number.isInteger(count) && count > 0 && count <= 100;

export function branchLength(value: string) {
  let count = value.length;
  for (let index = 0; index < value.length; index++) {
    if (value.codePointAt(index)! > 0xffff) {
      count--;
      index++;
    }
  }
  return count;
}

export function branchPath(novelId: string, branchId?: string, version?: number) {
  if (!validId(novelId) || (branchId !== undefined && !validId(branchId)) ||
      (version !== undefined && (!branchId || !revision(version)))) throw new Error("作品、分支或版本编号无效。");
  const base = "/novels/" + encodeURIComponent(novelId) + "/branches";
  return branchId === undefined ? base : base + "/" + encodeURIComponent(branchId) + (version === undefined ? "" : "/versions/" + version);
}

function validSummary(item: BranchSummary, novelId: string) {
  return !!item && item.novel_id === novelId && validId(item.id) && text(item.name) && !!item.name.trim() &&
    revision(item.revision) && validCount(item.item_count) && text(item.created_at) && text(item.updated_at) &&
    (item.parent_id === null ? item.parent_revision === null :
      validId(item.parent_id) && item.parent_id !== item.id && revision(item.parent_revision));
}

export function checkBranchList(list: BranchList, novelId: string) {
  if (list?.novel_id !== novelId || !Array.isArray(list.items) || !list.items.every(item => validSummary(item, novelId)) ||
      new Set(list.items.map(item => item.id)).size !== list.items.length) throw new Error("分支列表无效或不属于本书。");
  return list.items;
}

export function checkBranchOptions(options: BranchOptions, novelId: string) {
  if (options?.novel_id !== novelId || !uniqueRefs(options.targets) || !options.targets.every(validTarget)) {
    throw new Error("可选条目无效或不属于本书。");
  }
  return options;
}

function validSnapshot(items: SnapshotItem[]) {
  return uniqueRefs(items) && validCount(items.length) && items.every(item =>
    validTarget(item) && revision(item.base_revision) && text(item.draft) && text(item.base));
}

export function checkBranchVersion(snapshot: BranchVersion, novelId: string, branchId: string, version: number) {
  if (snapshot?.novel_id !== novelId || snapshot.branch_id !== branchId || !revision(version) || snapshot.revision !== version ||
      !validSnapshot(snapshot.items)) throw new Error("对照快照与所选作品、分支或版本不符。");
  return snapshot;
}

export function checkBranchDetail(detail: BranchDetail, novelId: string, branchId?: string) {
  if (!validSummary(detail, novelId) || (branchId !== undefined && detail.id !== branchId) ||
      !validSnapshot(detail.items) || detail.items.length !== detail.item_count ||
      !detail.items.every(item => text(item.state) && Object.hasOwn(branchStates, item.state) && (item.state === "missing"
        ? item.current === null && item.current_revision === null : text(item.current) && revision(item.current_revision)))) {
    throw new Error("分支详情与当前作品或条目不符，请刷新核对。");
  }
  const nodes = new Set(detail.items.filter(item => item.kind === "plot_node").map(item => item.target_id));
  if (!Array.isArray(detail.edges) || !detail.edges.every(edge => edge && validId(edge.id) && nodes.has(edge.source) &&
      nodes.has(edge.target) && text(edge.kind) && text(edge.condition)) ||
      !Array.isArray(detail.history) || !detail.history.every(entry => entry && revision(entry.revision) &&
        entry.revision <= detail.revision && text(entry.action) && Object.hasOwn(branchActions, entry.action) && text(entry.created_at) && uniqueRefs(entry.targets))) {
    throw new Error("分支连线或版本记录无效，请刷新核对。");
  }
  return detail;
}

export function nameProblem(name: string, branches: BranchSummary[]) {
  if (!text(name) || !name.trim() || branchLength(name.trim()) > 80) return "名称需为 1–80 个字符，不能包含空字符。";
  return branches.some(branch => branch.name === name.trim()) ? "本书已有同名分支，请换个名称。" : "";
}

export function draftProblem(kind: BranchKind, draft: string) {
  if (!text(draft)) return "实验稿不能包含空字符。";
  return branchLength(draft) > draftLimits[kind] ? branchKinds[kind] + "不能超过 " + draftLimits[kind] + " 个字符。" : "";
}

export function startBranch(novelId: string, branches: BranchSummary[], name: string, source: BranchDetail | null,
  options: BranchOptions | null, selected: ReadonlySet<string>, descendants: boolean) {
  const problem = nameProblem(name, branches);
  if (problem) throw new Error(problem);
  if (source) {
    if (!validSummary(source, novelId)) throw new Error("只能复制本书的分支。");
    return { type: "fork", path: branchPath(novelId, source.id) + "/fork", method: "POST",
      body: { name: name.trim(), revision: source.revision } } as const;
  }
  if (!options || !validCount(selected.size)) throw new Error("请显式选择 1–100 个本书条目。");
  const targets = checkBranchOptions(options, novelId).targets.filter(item => selected.has(branchKey(item))).map(reference);
  if (targets.length !== selected.size) throw new Error("所选条目已不可用，请重新核对。");
  return { type: "create", path: branchPath(novelId), method: "POST",
    body: { name: name.trim(), targets, include_descendants: descendants && targets.some(item => item.kind === "plot_node") } } as const;
}

export function saveBranch(novelId: string, detail: BranchDetail, drafts: ReadonlyMap<string, string>) {
  if (!validSummary(detail, novelId)) throw new Error("实验稿与当前作品不符。");
  const changes = detail.items.flatMap(item => {
    const draft = drafts.get(branchKey(item));
    if (draft === undefined || draft === item.draft) return [];
    const problem = draftProblem(item.kind, draft);
    if (problem) throw new Error(item.title + "：" + problem);
    return [{ ...reference(item), draft }];
  });
  if (!changes.length || detail.items.filter(item => drafts.has(branchKey(item))).length !== drafts.size) {
    throw new Error("没有有效改动，或草稿包含其他分支的条目。");
  }
  const body = { revision: detail.revision, changes };
  if (new TextEncoder().encode(JSON.stringify(body)).byteLength > 3 * 1024 * 1024) {
    throw new Error("本次修改超过 3 MB，请在条目中选择「仅保存此项」分批保存。");
  }
  return { type: "save", path: branchPath(novelId, detail.id), method: "PUT", body } as const;
}

export function canApply(item: BranchItem, action: BranchAction) {
  if (item.current === null || !revision(item.current_revision)) return false;
  if (action === "merge") return item.state === "changed" && item.current_revision === item.base_revision &&
    item.current === item.base && item.draft !== item.current;
  return action === "rebase" && (item.state === "upstream" || item.state === "conflict" || item.state === "identical");
}

export function applyBranch(novelId: string, detail: BranchDetail, action: BranchAction, selected: ReadonlySet<string>, confirmed: boolean) {
  if (!validSummary(detail, novelId) || confirmed !== true || !validCount(selected.size)) throw new Error("请逐项勾选并确认本次操作。");
  const items = detail.items.filter(item => selected.has(branchKey(item)));
  if (items.length !== selected.size || items.some(item => !canApply(item, action))) throw new Error("所选条目状态不允许本次操作，请刷新核对。");
  const targets = items.map(item => ({ ...reference(item), current_revision: item.current_revision! }));
  const confirmation = action === "merge" ? { confirm_merge: true } : { confirm_rebase: true };
  return { type: action, path: branchPath(novelId, detail.id) + "/" + action, method: "POST",
    body: { revision: detail.revision, targets, ...confirmation } } as const;
}

export type BranchRequest = ReturnType<typeof startBranch | typeof saveBranch | typeof applyBranch>;

export function checkBranchReceipt(result: BranchDetail, novelId: string, previous: BranchDetail | null, request: BranchRequest) {
  const detail = checkBranchDetail(result, novelId);
  const received = new Map(detail.items.map(item => [branchKey(item), item]));
  const mismatch = new Error("回执与提交内容不符，请刷新核对结果。");
  if (request.type === "create" || request.type === "fork") {
    if (detail.name !== request.body.name || detail.id === previous?.id) throw mismatch;
    if (request.type === "create") {
      const selected = new Set(request.body.targets.map(branchKey));
      if (detail.parent_id !== null || !request.body.targets.every(item => received.has(branchKey(item))) ||
          detail.items.some(item => item.base !== item.draft || (!selected.has(branchKey(item)) &&
            (!request.body.include_descendants || item.kind !== "plot_node")))) throw mismatch;
    } else if (!previous || detail.parent_id !== previous.id || detail.parent_revision !== previous.revision ||
      received.size !== previous.items.length || previous.items.some(item => {
        const copy = received.get(branchKey(item));
        return !copy || copy.base_revision !== item.base_revision || copy.base !== item.base || copy.draft !== item.draft;
      })) throw mismatch;
  } else {
    if (!previous || detail.id !== previous.id || detail.revision <= previous.revision || received.size !== previous.items.length) throw mismatch;
    const changes = new Map(request.type === "save" ? request.body.changes.map(item => [branchKey(item), item.draft] as const) : []);
    const targets = new Set(request.type === "save" ? [] : request.body.targets.map(branchKey));
    for (const item of previous.items) {
      const key = branchKey(item);
      const next = received.get(key);
      const selected = targets.has(key);
      const draft = selected && request.type === "rebase" && item.state === "upstream" ? item.current : changes.get(key) ?? item.draft;
      const base = !selected ? item.base : request.type === "merge" ? item.draft : item.current;
      if (!next || next.draft !== draft || next.base !== base) throw mismatch;
      if (!selected && next.base_revision !== item.base_revision) throw mismatch;
      if (selected && request.type === "merge" && next.base_revision <= item.base_revision) throw mismatch;
      if (selected && request.type === "rebase" && next.base_revision !== item.current_revision) throw mismatch;
    }
  }
  return detail;
}

export function recoverDrafts(previous: BranchDetail, latest: BranchDetail, drafts: ReadonlyMap<string, string>, unresolved: ReadonlySet<string>) {
  if (previous.novel_id !== latest.novel_id || previous.id !== latest.id || latest.revision < previous.revision) {
    throw new Error("刷新结果与当前分支不符或版本较旧，已保留草稿。");
  }
  const before = new Map(previous.items.map(item => [branchKey(item), item]));
  const local = new Map<string, string>();
  const conflicts = new Set<string>();
  for (const item of latest.items) {
    const key = branchKey(item);
    const original = before.get(key);
    if (!original) throw new Error("分支条目发生变化，已保留草稿。");
    const draft = drafts.get(key);
    if (draft === undefined || draft === item.draft) continue;
    local.set(key, draft);
    if (unresolved.has(key) || original.draft !== item.draft || original.base_revision !== item.base_revision || original.base !== item.base) {
      conflicts.add(key);
    }
  }
  if (before.size !== latest.items.length) throw new Error("分支条目发生变化，已保留草稿。");
  return { drafts: local, unresolved: conflicts };
}

export function compareItems(detail: BranchDetail, snapshot: BranchVersion) {
  if (detail.novel_id !== snapshot.novel_id) throw new Error("不能跨作品对照。");
  const counterpart = new Map(snapshot.items.map(item => [branchKey(item), item]));
  const keys = new Set(detail.items.map(branchKey));
  const otherOnly = snapshot.items.filter(item => !keys.has(branchKey(item)));
  const shared = counterpart.size - otherOnly.length;
  return { counterpart, otherOnly, shared, currentOnly: keys.size - shared };
}
