import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import ts from "typescript";

async function loadLibrary(name) {
  const source = await readFile(new URL("../src/lib/" + name + ".ts", import.meta.url), "utf8");
  const compiled = ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
  }).outputText;
  return import("data:text/javascript;base64," + Buffer.from(compiled).toString("base64"));
}

const {
  applyBranch, branchKey, branchLength, branchPath, canApply, checkBranchDetail, checkBranchList,
  checkBranchOptions, checkBranchReceipt, checkBranchVersion, compareItems, draftProblem, nameProblem,
  recoverDrafts, saveBranch, startBranch,
} = await loadLibrary("branches");
const { buildProposalDiff, editProposalText } = await loadLibrary("proposal-diff");
const chapter = { kind: "chapter", target_id: "same" };
const character = { kind: "character", target_id: "same" };
const node = { kind: "plot_node", target_id: "node/1" };
const targets = [chapter, character, node].map((target, index) => ({ ...target, title: ["渡口", "守夜人", "告别"][index] }));
const options = { novel_id: "book", targets };
const root = "/novels/book/branches";
const path = root + "/first";
const timestamp = "2026-12-27T12:01:00Z";
const keys = (...items) => new Set(items.map(branchKey));
const item = (target, changes = {}) => ({
  title: "同名", ...target, base: "原文", draft: "原文", base_revision: 3, current: "原文", current_revision: 3, state: "unchanged", ...changes,
});
const detail = (items = targets.map(target => item(target)), changes = {}) => ({
  id: "first", name: "初稿", novel_id: "book", parent_id: null, parent_revision: null, revision: 2,
  created_at: timestamp, updated_at: timestamp, item_count: items.length, items, edges: [],
  history: [{ revision: 1, action: "created", targets: [chapter], created_at: timestamp }], ...changes,
});
const snapshot = (items, changes = {}) => ({ novel_id: "book", branch_id: "other", revision: 1, items, ...changes });
const changed = item(chapter, { draft: "新结局", state: "changed" });
const upstream = item(character, { current: "正式修改", current_revision: 5, state: "upstream" });
const conflict = item(node, { draft: "实验", current: "新正式", current_revision: 7, state: "conflict" });
const identical = item({ kind: "character", target_id: "another" }, { draft: "一致", current: "一致", current_revision: 4, state: "identical" });
const missing = item({ kind: "chapter", target_id: "deleted" }, { current: null, current_revision: null, state: "missing" });
const book = detail([changed, upstream, conflict, identical, missing]);

test("大批量实验稿按 JSON 字节限制，逐项保存不清空其他草稿", () => {
  const items = Array.from({ length: 5 }, (_, index) => item({ kind: "chapter", target_id: String(index) }));
  const before = detail(items);
  const draft = "🌙".repeat(200000);
  const drafts = new Map(items.map(entry => [branchKey(entry), draft]));
  assert.throws(() => saveBranch("book", before, drafts), /仅保存此项/);
  const request = saveBranch("book", before, new Map([[branchKey(items[0]), draft]]));
  const after = detail([{ ...items[0], draft, state: "changed" }, ...items.slice(1)], { revision: 3 });
  const latest = checkBranchReceipt(after, "book", before, request);
  const remaining = recoverDrafts(before, latest, drafts, new Set());
  assert.deepEqual([...remaining.drafts.keys()], items.slice(1).map(branchKey));
  assert.equal(remaining.unresolved.size, 0);
});

test("路径逐段转义，禁止空编号、路径回退、空字符及伪版本", () => {
  assert.equal(branchPath("book"), root);
  assert.equal(branchPath("书/一", "#b/?", 7), "/novels/%E4%B9%A6%2F%E4%B8%80/branches/%23b%2F%3F/versions/7");
  for (const id of ["", " ", ".", "..", "a\0b"]) {
    assert.throws(() => branchPath(id));
    assert.throws(() => branchPath("book", id));
  }
  for (const version of [0, -1, 1.2, "3", 2 ** 53]) assert.throws(() => branchPath("book", "first", version));
  assert.throws(() => branchPath("book", undefined, 3));
});

test("列表和候选项按作品与复合目标隔离，不混淆同编号的不同类型", () => {
  const list = { novel_id: "book", items: [book] };
  assert.equal(checkBranchList(list, "book"), list.items);
  assert.equal(checkBranchOptions(options, "book"), options);
  assert.throws(() => checkBranchList(list, "other"));
  assert.throws(() => checkBranchList({ ...list, items: [book, book] }, "book"));
  assert.throws(() => checkBranchList({ ...list, items: [{ ...book, novel_id: "other" }] }, "book"));
  assert.throws(() => checkBranchOptions(options, "other"));
  for (const invalid of [targets[0], { ...targets[0], target_id: "\0" }, { kind: "constructor", target_id: "x", title: "" }, null]) {
    assert.throws(() => checkBranchOptions({ ...options, targets: [...targets, invalid] }, "book"));
  }
  assert.notEqual(branchKey(chapter), branchKey(character));
});

test("详情拒绝串书、错分支、悬空连线、重复目标和异常历史；缺失不等同空正文", () => {
  const second = item({ kind: "plot_node", target_id: "node/2" });
  const edge = { id: "edge", source: node.target_id, target: second.target_id, kind: "条件", condition: "<i>未定</i>" };
  const graph = detail([...book.items, second], { edges: [edge] });
  assert.equal(checkBranchDetail(graph, "book", "first"), graph);
  assert.throws(() => checkBranchDetail(graph, "other"));
  assert.throws(() => checkBranchDetail(graph, "book", "second"));
  for (const invalid of [detail([changed, changed]), detail([{ ...missing, current: "" }]), detail([{ ...changed, current_revision: null }]),
    detail([{ ...changed, draft: "a\0b" }]), detail([{ ...changed, state: "other" }]), { ...graph, item_count: 2 },
    { ...graph, edges: [{ ...edge, target: "same" }] }, { ...graph, history: [{ ...graph.history[0], revision: 3 }] }]) {
    assert.throws(() => checkBranchDetail(invalid, "book"));
  }
});

test("新建仅发送显式选择的引用，名称去首尾、书内查重，下游仅对剧情节点生效", () => {
  const create = (name, selected, choices = options) => startBranch("book", [book], name, null, choices, selected, true);
  assert.deepEqual(create("  雨夜  ", keys(node, chapter)), {
    type: "create", path: root, method: "POST", body: { name: "雨夜", targets: [chapter, node], include_descendants: true },
  });
  assert.equal(create("😀".repeat(80), keys(character)).body.include_descendants, false);
  for (const name of [" ", " 初稿 ", "新\0版", "😀".repeat(81)]) assert.throws(() => create(name, keys(node)));
  assert.equal(nameProblem("初稿", []), "");
  assert.throws(() => create("新版", keys()));
  assert.throws(() => create("新版", keys(missing)));
  assert.throws(() => create("新版", keys(chapter), { ...options, novel_id: "other" }));
  const many = Array.from({ length: 101 }, (_, index) => ({ ...targets[0], target_id: String(index) }));
  assert.equal(create("满额", keys(...many.slice(1)), { ...options, targets: many }).body.targets.length, 100);
  assert.throws(() => create("超限", keys(...many), { ...options, targets: many }));
});

test("创建回执必须含所有显式目标，只能按需附带剧情节点，初稿与基线一致", () => {
  const create = startBranch("book", [], "初稿", null, options, keys(node), true);
  const result = detail([item(node), item({ ...node, target_id: "next" })]);
  assert.equal(checkBranchReceipt(result, "book", null, create), result);
  const simple = startBranch("book", [], "初稿", null, options, keys(node), false);
  assert.throws(() => checkBranchReceipt(result, "book", null, simple));
  for (const malformed of [detail([item(chapter)]), detail([item(node), item(character)]), detail([item(node, { draft: "其他版本" })])]) {
    assert.throws(() => checkBranchReceipt(malformed, "book", null, create));
  }
});

test("复制使用父分支版本而非正式版本，核验来源、原基线与实验稿", () => {
  const fork = startBranch("book", [book], " 分叉 ", book, null, keys(), true);
  assert.deepEqual(fork, { type: "fork", path: path + "/fork", method: "POST", body: { name: "分叉", revision: 2 } });
  assert.throws(() => startBranch("other", [], "分叉", book, null, keys(), false));
  const result = { ...book, id: "new", revision: 1, name: "分叉", parent_id: "first", parent_revision: 2 };
  assert.equal(checkBranchReceipt(result, "book", book, fork), result);
  for (const patch of [{ parent_revision: 1 }, { parent_id: "other" }, { id: "first" }, { name: "错名" },
    { items: book.items.map(entry => entry === upstream ? { ...entry, base: entry.current } : entry) }]) {
    assert.throws(() => checkBranchReceipt({ ...result, ...patch }, "book", book, fork));
  }
});

test("字符计数按码点，保留首尾空白、换行和纯文本，不截断超长输入", () => {
  assert.equal(branchLength("😀江\r\n"), 4);
  for (const [kind, limit] of [["chapter", 200000], ["character", 2000], ["plot_node", 12000]]) {
    const maximum = "😀".repeat(limit);
    assert.equal(draftProblem(kind, maximum), "");
    assert.ok(draftProblem(kind, maximum + "a"));
    assert.ok(draftProblem(kind, "\0"));
    assert.equal(draftProblem(kind, ""), "");
  }
  const before = " 序\r\n旧\r\n尾 ";
  const after = editProposalText(before, " 序\n<em>改</em>\n尾 ");
  assert.equal(after, " 序\r\n<em>改</em>\r\n尾 ");
  assert.equal(buildProposalDiff(before, after).changes[0].suggested, "<em>改</em>\r\n");
});

test("只批量保存实际改动；清空、空白及缺失正式目标的实验稿不被吞掉", () => {
  const changes = new Map([[branchKey(chapter), ""], [branchKey(character), "  \r\n "], [branchKey(node), conflict.draft], [branchKey(missing), "保留"]]);
  const request = saveBranch("book", book, changes);
  assert.deepEqual(request, { type: "save", path, method: "PUT", body: { revision: 2, changes: [
    { ...chapter, draft: "" }, { ...character, draft: "  \r\n " }, { kind: "chapter", target_id: "deleted", draft: "保留" },
  ] } });
  const result = { ...book, revision: 3, items: book.items.map(entry => ({ ...entry, draft: changes.get(branchKey(entry)) ?? entry.draft })) };
  assert.equal(checkBranchReceipt(result, "book", book, request), result);
  assert.throws(() => checkBranchReceipt({ ...book, revision: 3 }, "book", book, request));
  assert.throws(() => checkBranchReceipt({ ...result, items: result.items.map(entry => ({ ...entry, base_revision: 8 })) }, "book", book, request));
  assert.throws(() => checkBranchReceipt({ ...result, revision: 2 }, "book", book, request));
  assert.throws(() => saveBranch("other", book, changes));
  for (const entries of [[], [[branchKey(node), conflict.draft]], [[branchKey(character), "a".repeat(2001)]], [[branchKey(node), "\0"]], [...changes, ["other", "x"]]]) {
    assert.throws(() => saveBranch("book", book, new Map(entries)));
  }
});

test("六种状态严格分流：确认前不生成写入请求，不自动筛掉不合格的勾选项", () => {
  for (const entry of [...book.items, item(chapter)]) {
    assert.equal(canApply(entry, "merge"), entry.state === "changed");
    assert.equal(canApply(entry, "rebase"), ["upstream", "identical", "conflict"].includes(entry.state));
  }
  for (const invalid of [{ current: "其他" }, { current_revision: 4 }, { draft: "原文" }]) assert.equal(canApply({ ...changed, ...invalid }, "merge"), false);
  for (const action of ["merge", "rebase"]) {
    const allowed = keys(action === "merge" ? changed : conflict);
    assert.throws(() => applyBranch("book", book, action, allowed, false));
    assert.throws(() => applyBranch("book", book, action, keys(), true));
    assert.throws(() => applyBranch("book", book, action, keys(changed, conflict), true));
    assert.throws(() => applyBranch("book", book, action, keys(missing), true));
    assert.throws(() => applyBranch("other", book, action, allowed, true));
  }
});

test("合并发送正式版本和分支版本，回执必须推进所选基线，不能替换其他条目", () => {
  const request = applyBranch("book", book, "merge", keys(chapter), true);
  assert.deepEqual(request, { type: "merge", method: "POST", path: path + "/merge",
    body: { revision: 2, confirm_merge: true, targets: [{ ...chapter, current_revision: 3 }] } });
  const merged = { ...changed, base: changed.draft, current: changed.draft, current_revision: 4, base_revision: 4, state: "unchanged" };
  const result = { ...book, revision: 3, items: [merged, ...book.items.slice(1)] };
  assert.equal(checkBranchReceipt(result, "book", book, request), result);
  assert.throws(() => checkBranchReceipt({ ...result, items: [{ ...merged, base_revision: 3 }, ...book.items.slice(1)] }, "book", book, request));
  assert.throws(() => checkBranchReceipt({ ...book, revision: 3 }, "book", book, request));
  assert.throws(() => checkBranchReceipt({ ...result, items: [merged, { ...upstream, draft: "错误同步" }, ...book.items.slice(2)] }, "book", book, request));
});

test("基线更新传逐项正式版本，落后项同步、冲突和一致项保留实验内容", () => {
  const request = applyBranch("book", book, "rebase", keys(upstream, conflict, identical), true);
  assert.deepEqual(request, { type: "rebase", method: "POST", path: path + "/rebase", body: { revision: 2, confirm_rebase: true, targets: [
    { ...character, current_revision: 5 }, { ...node, current_revision: 7 }, { kind: "character", target_id: "another", current_revision: 4 },
  ] } });
  const result = { ...book, revision: 3, items: book.items.map(entry => canApply(entry, "rebase") ? {
    ...entry, base: entry.current, base_revision: entry.current_revision, draft: entry === upstream ? entry.current : entry.draft,
    state: entry === conflict ? "changed" : "unchanged",
  } : entry) };
  assert.equal(checkBranchReceipt(result, "book", book, request), result);
  assert.throws(() => checkBranchReceipt({ ...result, items: result.items.map(entry => entry.kind === "plot_node" ? { ...entry, base_revision: 3 } : entry) }, "book", book, request));
  assert.throws(() => checkBranchReceipt({ ...result, items: result.items.map(entry => entry.kind === "plot_node" ? { ...entry, draft: entry.current } : entry) }, "book", book, request));
});

test("刷新保留 409 本地草稿；同项并发修改或换基线须人工取舍，重复刷新不能消除提示", () => {
  const local = new Map([[branchKey(chapter), "本地"], [branchKey(character), ""], [branchKey(node), "提交成功但未收到回执"]]);
  const latest = { ...book, revision: 3, items: book.items.map(entry => {
    if (entry === changed) return { ...entry, draft: "另一窗口" };
    if (entry === conflict) return { ...entry, draft: local.get(branchKey(node)) };
    return entry;
  }) };
  const result = recoverDrafts(book, latest, local, new Set());
  assert.deepEqual(result.drafts, new Map([[branchKey(chapter), "本地"], [branchKey(character), ""]]));
  assert.deepEqual(result.unresolved, keys(chapter));
  assert.deepEqual(recoverDrafts(latest, latest, result.drafts, result.unresolved), result);
  const rebased = { ...latest, items: latest.items.map(entry => entry === upstream ? { ...entry, base_revision: 5 } : entry) };
  assert.deepEqual(recoverDrafts(book, rebased, local, new Set()).unresolved, keys(chapter, character));
  for (const patch of [{ novel_id: "other" }, { id: "other" }, { revision: 1 }, { items: latest.items.slice(1) }]) {
    assert.throws(() => recoverDrafts(book, { ...latest, ...patch }, local, new Set()));
  }
  assert.equal(local.size, 3);
});

test("历史与跨分支只比对同书同类同编号，拒绝错序版本并显示两边独有条目", () => {
  const other = item({ ...chapter, target_id: "other" });
  const version = snapshot([item(character), other]);
  assert.equal(checkBranchVersion(version, "book", "other", 1), version);
  for (const patch of [{ revision: 2 }, { branch_id: "wrong" }, { novel_id: "wrong" }, { items: [other, other] }]) {
    assert.throws(() => checkBranchVersion({ ...version, ...patch }, "book", "other", 1));
  }
  const result = compareItems(book, version);
  assert.equal(result.shared, 1);
  assert.equal(result.currentOnly, 4);
  assert.deepEqual(result.otherOnly, [other]);
  assert.equal(result.counterpart.has(branchKey(chapter)), false);
  assert.throws(() => compareItems(book, { ...version, novel_id: "other" }));
});
