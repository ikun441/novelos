import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import ts from "typescript";

const source = await readFile(new URL("../src/lib/analysis-reports.ts", import.meta.url), "utf8");
const compiled = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
}).outputText;
const {
  allReports, checkReportCreated, checkReportDetail, checkReportOptions, checkReportPage, checkReportPreview, checkReportTrace, compareProblem,
  eligibleProfiles, focusLength, foreshadowingReviewFocus, isActive, needsTarget, profileAccess, reportBase, reportCancelPath, reportChanged, reportLastOffset,
  reportLink, reportPath, reportQuery, reportRelation, reportRequest, sourceChanges,
} = await import(`data:text/javascript;base64,${Buffer.from(compiled).toString("base64")}`);

function options(novel_id = "book") {
  return {
    novel_id,
    targets: [
      { scope: "book", target_id: null, title: "雾港" }, { scope: "volume", target_id: "same", title: "江上夜航" },
      { scope: "chapter", target_id: "same", title: "渡口" }, { scope: "chapter", target_id: "next", title: "沉钟" },
      { scope: "character", target_id: "person", title: "林越" }, { scope: "plot", target_id: null, title: "剧情图谱" },
      { scope: "world", target_id: null, title: "世界设定" },
    ],
    profiles: [
      { id: "editor", name: "主编", capabilities: ["read_chapters"], available: true },
      { id: "disabled", name: "未配置", capabilities: ["read_chapters", "read_characters"], available: false },
      { id: "reader", name: "人物研究员", capabilities: ["read_characters", "read_relationships"], available: true },
      { id: "graph", name: "剧情研究员", capabilities: ["read_story_graph", "read_world"], available: true },
    ],
  };
}

function report(id = "first", patch = {}) {
  return {
    id, novel_id: "book", title: "雾港结构分析", scope: "book", target_id: null, profile_id: "editor", profile_name: "主编",
    focus: "叙事节奏", status: "completed", previous_id: null, created_at: "2026-12-01T16:20:00Z", updated_at: "2026-12-01T16:21:00Z",
    source_count: 1, error: "", content: "雾散时刻。\n第二章的对话更短。", stale: false, model: "本地测试模型",
    sources: [{ type: "chapter", id: "same", title: "渡口", revision: 3 }], ...patch,
  };
}

function pageOf(items, total = items.length, novel_id = "book") {
  const summaries = items.map(item => {
    const summary = { ...item };
    for (const field of ["sources", "content", "stale", "model"]) delete summary[field];
    return summary;
  });
  return { novel_id, total, items: summaries };
}

test("伏笔审查重点只提供建议，正文权限单独披露", () => {
  assert.match(foreshadowingReviewFocus, /正式回收须作者确认/);
  assert.match(foreshadowingReviewFocus, /未读取章节正文/);
  assert.doesNotMatch(profileAccess("plot"), /伏笔/);
  assert.match(profileAccess("plot", { capabilities: ["read_story_graph", "read_foreshadowing"] }), /伏笔登记/);
  assert.doesNotMatch(profileAccess("plot"), /章节正文/);
  assert.match(profileAccess("plot", { capabilities: ["read_story_graph", "read_foreshadowing", "read_chapters"] }), /直接关联的章节正文/);
});

const draft = { scope: "book", target_id: null, profile_id: "editor", focus: "叙事节奏" };

test("预览须匹配书籍、档案、来源、分片预算和确认快照", () => {
  const preview = { novel_id: "book", profile_id: "editor", profile_name: "主编", model: "local", sources: report().sources,
    capabilities: ["read_chapters"], input_chars: 42000, estimated_tokens: 22000, parts: 2, snapshot: "ca".repeat(32) };
  assert.equal(checkReportPreview(preview, "book", draft), preview);
  for (const invalid of [{ novel_id: "other" }, { profile_id: "other" }, { model: " " }, { sources: [] },
    { sources: [null] }, { capabilities: ["read_world"] }, { parts: 0 }, { parts: 129 }, { input_chars: -1 }, { estimated_tokens: 32001 },
    { input_chars: 100001 }, { estimated_tokens: 1.1 }, { snapshot: "a".repeat(63) }, { snapshot: "z".repeat(64) }]) {
    assert.throws(() => checkReportPreview({ ...preview, ...invalid }, "book", draft));
  }
  assert.throws(() => checkReportDetail(report("first", { source_count: 0 }), "book"));
});
const request = (patch, previous, choices = options()) => reportRequest("book", choices, { ...draft, ...patch }, previous);

test("请求路径只在当前作品下，作品和报告编号单独转义", () => {
  assert.equal(reportBase("书/?"), "/novels/%E4%B9%A6%2F%3F/reports");
  assert.equal(reportPath("a/b", "编号/1?"), "/novels/a%2Fb/reports/%E7%BC%96%E5%8F%B7%2F1%3F");
  assert.equal(reportPath("book", "a#b", "rerun"), "/novels/book/reports/a%23b/rerun");
  for (const invalid of ["", " ", "..", ".", "a\0b"]) {
    assert.throws(() => reportBase(invalid));
    assert.throws(() => reportPath("book", invalid));
  }
});

test("全范围、同目标和分页查询均使用 20 条固定页长，不混用目标", () => {
  assert.equal(reportQuery(allReports), "?scope=&target_id=&limit=20&offset=0");
  assert.equal(reportQuery({ scope: "chapter", target_id: null }, 20), "?scope=chapter&target_id=&limit=20&offset=20");
  assert.equal(reportQuery({ scope: "character", target_id: "p/+&" }), "?scope=character&target_id=p%2F%2B%26&limit=20&offset=0");
  for (const scope of ["", "book", "plot", "world", "constructor"]) assert.throws(() => reportQuery({ scope, target_id: "x" }));
  for (const offset of [-1, 0.5, NaN, 2 ** 53]) assert.throws(() => reportQuery(allReports, offset));
  assert.deepEqual([0, 1, 20, 21, 40, 42].map(reportLastOffset), [0, 0, 0, 20, 20, 40]);
});

test("选项逐书验证，拒绝重复目标、歧义档案、非法能力及范围", () => {
  const choices = options();
  assert.equal(checkReportOptions(choices, "book"), choices);
  assert.throws(() => checkReportOptions(options("other"), "book"));
  for (const change of [
    data => data.targets.push(data.targets[0]), data => data.targets[2].target_id = null,
    data => data.targets[0].target_id = "other", data => data.targets[0].scope = "__proto__",
    data => data.profiles.push(data.profiles[0]), data => data.profiles[0].available = "true",
    data => data.profiles[0].capabilities = [null], data => data.profiles[0].id = " ",
  ]) {
    const data = options();
    change(data);
    assert.throws(() => checkReportOptions(data, "book"));
  }
});

test("原有六种范围仅允许对应读取能力且模型可用，人物附加权限不替代基础读取", () => {
  const data = options();
  data.profiles.push({ id: "only-extra", name: "无基础权限", available: true, capabilities: ["read_character_psychology", "read_relationships"] });
  for (const [scope, profile_id] of Object.entries({ book: "editor", volume: "editor", chapter: "editor", character: "reader", plot: "graph", world: "graph" })) {
    const target = data.targets.find(item => item.scope === scope);
    assert.equal(needsTarget(scope), target.target_id !== null);
    assert.deepEqual(eligibleProfiles(data, scope).map(profile => profile.id), [profile_id]);
    assert.equal(request({ ...target, profile_id }, null, data).body.profile_id, profile_id);
  }
  assert.equal(profileAccess("character", data.profiles[2]), "人物基础信息与知识边界、人物关系");
  assert.equal(profileAccess("character", data.profiles[4]), "人物基础信息与知识边界、心理档案与状态记录、人物关系");
  assert.equal(profileAccess("volume", data.profiles[0]), "卷摘要、章节内容");
  assert.equal(profileAccess("world", data.profiles[3]), "世界观设定");
  assert.equal(profileAccess("book", data.profiles[2]), "章节内容");
  assert.throws(() => request({ scope: "character", target_id: "person", profile_id: "only-extra" }, null, data));
});

test("新建请求白名单只含范围、目标、档案和重点；不附带资料、能力和前序编号", () => {
  const extra = { content: "不提交", novel_id: "other", capabilities: ["read_world"], previous_id: "other", focus: "" };
  assert.deepEqual(request(extra), { path: "/novels/book/reports", body: { ...draft, focus: "" } });
  assert.deepEqual(request({ scope: "chapter", target_id: "next" }).body, { ...draft, scope: "chapter", target_id: "next" });
  assert.throws(() => request({}, null, options("other")));
  for (const data of [{ scope: "chapter" }, { scope: "volume", target_id: "next" }, { target_id: "same" },
    { scope: "other" }, { profile_id: "other" }, { profile_id: "disabled" }, { profile_id: "graph" }, { profile_id: "" }]) {
    assert.throws(() => request(data));
  }
  assert.throws(() => request({}, null, { ...options(), targets: [] }));
  assert.throws(() => request({}, null, { ...options(), profiles: [] }));
});

test("重点按 Unicode 码点限长，保留空白和换行，导航识别所有草稿字段", () => {
  const focus = " 界\n" + "🌙".repeat(997);
  assert.equal(focusLength(focus), 1000);
  assert.equal(request({ focus }).body.focus, focus);
  for (const value of [null, focus + "字", "\0"]) assert.throws(() => request({ focus: value }));
  assert.equal(reportChanged(draft, { ...draft }), false);
  for (const patch of [{ focus }, { target_id: "next" }, { scope: "world" }, { profile_id: "reader" }]) {
    assert.equal(reportChanged(draft, { ...draft, ...patch }), true);
  }
});

test("追踪只传档案 ID，沿用原范围、目标与重点，禁止改写或追踪活动项", () => {
  const previous = report("prior/one");
  assert.deepEqual(request({}, previous), { path: "/novels/book/reports/prior%2Fone/rerun", body: { profile_id: "editor" } });
  for (const patch of [{ focus: "换重点" }, { scope: "volume", target_id: "same" }, { profile_id: "disabled" }]) {
    assert.throws(() => request(patch, previous));
  }
  for (const patch of [{ novel_id: "other" }, { status: "queued" }, { status: "running" }, { status: "unknown" }]) assert.throws(() => request({}, { ...previous, ...patch }));
  assert.throws(() => request({}, previous, { ...options(), targets: [] }));
});

test("仅排队和运行中允许轮询与取消，中断、失败和取消可另建追踪", () => {
  for (const status of ["queued", "running"]) {
    const active = report("r/1", { status });
    assert.ok(isActive(active));
    assert.equal(reportCancelPath("book", active), "/novels/book/reports/r%2F1/cancel");
    assert.throws(() => reportCancelPath("other", active));
  }
  for (const status of ["completed", "failed", "cancelled", "interrupted"]) {
    const item = report("r1", { status });
    assert.equal(isActive(item), false);
    assert.throws(() => reportCancelPath("book", item));
    assert.equal(request({}, item).path, "/novels/book/reports/r1/rerun");
  }
});

test("历史校验当前书、筛选目标、状态、总数、活动任务唯一和重复编号", () => {
  const record = report("a", { scope: "chapter", target_id: "same" });
  const page = pageOf([record], 21);
  assert.equal(checkReportPage(page, "book", record), page);
  assert.throws(() => checkReportPage(page, "book", { scope: "volume", target_id: "same" }));
  assert.throws(() => checkReportPage(page, "book", { scope: "chapter", target_id: "next" }));
  for (const bad of [pageOf([record], 1, "other"), pageOf([record], 0), pageOf([record, record]),
    pageOf([report("other", { novel_id: "else" })]), pageOf([report("a", { status: "pending" })]),
    pageOf([report("a", { status: "running" }), report("b", { status: "queued" })]),
    pageOf(Array.from({ length: 21 }, (_, index) => report(String(index))))]) {
    assert.throws(() => checkReportPage(bad, "book", allReports));
  }
});

test("详情核对书籍和请求编号，来源允许未知修订，不改写不可信文本", () => {
  const detail = report("raw", { content: "<img src=x> [链接](https://example.invalid)" });
  detail.sources[0].revision = null;
  assert.equal(checkReportDetail(detail, "book", "raw"), detail);
  assert.throws(() => checkReportDetail(detail, "book", "other"));
  for (const patch of [{ novel_id: "wrong" }, { previous_id: "raw" }, { source_count: -1 }, { model: null }, { stale: 1 },
    { content: {} }, { sources: null }, { sources: [{ ...detail.sources[0], revision: -1 }] }]) {
    assert.throws(() => checkReportDetail({ ...detail, ...patch }, "book"));
  }
});

test("读取、轮询、取消和对照共用身份检查，同编号不能替换目标、档案或前序", () => {
  const task = report("active", { scope: "chapter", target_id: "same", status: "running", previous_id: "previous" });
  const link = reportLink(task);
  const final = { ...task, status: "completed", stale: true };
  assert.equal(checkReportDetail(final, "book", link), final);
  assert.throws(() => checkReportDetail(final, "book", { ...link, novel_id: "other" }));
  for (const patch of [{ id: "other" }, { scope: "volume" }, { target_id: "next" }, { profile_id: "reader" }, { previous_id: null }]) {
    assert.throws(() => checkReportDetail({ ...final, ...patch }, "book", link));
  }
});

test("创建回执必须匹配本次档案、目标、重点和前序，不将串书、串链当成功", () => {
  const previous = report("old");
  const next = report("new", { status: "queued", previous_id: "old" });
  assert.equal(checkReportCreated(next, "book", draft, previous), next);
  assert.throws(() => checkReportCreated(next, "book", draft));
  for (const patch of [{ id: "old" }, { profile_id: "reader" }, { scope: "world" }, { focus: "另一个重点" }, { previous_id: null }, { novel_id: "other" }]) {
    assert.throws(() => checkReportCreated({ ...next, ...patch }, "book", draft, previous));
  }
});

test("逐级追溯前序，拒绝错链、跨目标、跨书及循环", () => {
  const newest = report("new", { previous_id: "middle" });
  const middle = report("middle", { previous_id: "first" });
  const trail = [reportLink(newest), reportLink(middle)];
  assert.equal("content" in trail[0], false);
  checkReportTrace(middle, trail.slice(0, 1));
  checkReportTrace(report(), trail);
  for (const patch of [{ id: "wrong" }, { scope: "plot" }, { novel_id: "other" }, { previous_id: "new" }, { previous_id: "middle" }]) {
    assert.throws(() => checkReportTrace(report("first", patch), trail));
  }
});

test("任意两份同书同目标的已完成报告均可对照，允许旧依据、不同档案和不同重点", () => {
  const baseline = report("base", { scope: "chapter", target_id: "same", stale: true });
  const current = { ...baseline, id: "current", profile_id: "new", title: "新名字", focus: "冲突", stale: false };
  assert.equal(compareProblem(baseline, current), "");
  assert.match(reportRelation(baseline, current), /非直接/);
  assert.match(reportRelation(baseline, { ...current, previous_id: "base" }), /当前报告追踪自/);
  assert.match(reportRelation({ ...baseline, previous_id: "current" }, current), /基准报告追踪自/);
  assert.match(reportRelation({ ...baseline, previous_id: "older" }, { ...current, previous_id: "older" }), /同一前序/);
  for (const patch of [{ id: "base" }, { novel_id: "other" }, { scope: "volume" }, { target_id: "next" },
    ...["queued", "running", "interrupted", "failed", "cancelled"].map(status => ({ status }))]) {
    assert.ok(compareProblem(baseline, { ...current, ...patch }));
    assert.throws(() => reportRelation(baseline, { ...current, ...patch }));
  }
});

test("来源变化以类型与编号共同识别，标题和修订变化单独计数，不修改输入", () => {
  const old = report().sources[0];
  const previous = [old, { ...old, type: "character" }, { ...old, id: "next" }, { ...old, id: "same-rev" }];
  const next = [{ ...old, id: "same-rev" }, { ...old, type: "world" }, { ...old, revision: null }, { ...old, id: "next", title: "河岸" }];
  const copy = structuredClone({ previous, next });
  assert.deepEqual(sourceChanges(previous, next), { added: 1, removed: 1, changed: 2 });
  assert.deepEqual(sourceChanges(previous, [...previous].reverse()), { added: 0, removed: 0, changed: 0 });
  assert.deepEqual({ previous, next }, copy);
});

const branchDraft = { ...draft, scope: "branch", target_id: "fork", profile_id: "all-grants" };
const branchGrants = ["read_branches", "read_chapters", "read_characters", "read_character_psychology", "read_story_graph"];

function branchOptions() {
  const choices = options();
  choices.targets.push(
    { scope: "branch", target_id: "fork", title: "潮汐 · r7", required_capabilities: [...branchGrants] },
    { scope: "branch", target_id: "same", title: "渡口 · r2", required_capabilities: ["read_branches", "read_chapters"] },
  );
  choices.profiles.push(
    { id: "chapters", name: "章节档案", available: true, capabilities: ["read_chapters", "read_branches"] },
    { id: "all-grants", name: "分支主编", available: true, capabilities: [...branchGrants, "read_relationships"] },
    { id: "offline", name: "不可用", available: false, capabilities: [...branchGrants] },
  );
  return choices;
}

function branchPreview(revision = 7) {
  return {
    novel_id: "book", profile_id: branchDraft.profile_id, profile_name: "分支主编", model: "local",
    capabilities: [...branchGrants, "read_relationships"], snapshot: "af".repeat(32), parts: 1, input_chars: 980, estimated_tokens: 660,
    sources: [
      { type: "branch", id: "fork", title: "潮汐 · r" + revision, revision },
      { type: "branch_chapter", id: "same", title: "渡口", revision },
      { type: "branch_character", id: "same", title: "林越", revision },
      { type: "branch_plot_node", id: "left", title: "风起", revision },
      { type: "branch_plot_node", id: "right", title: "靠岸", revision },
      { type: "branch_plot_edge", id: "bridge", title: "风起 → 靠岸", revision },
    ],
  };
}

function branchReport(id, revision = 7, patch = {}) {
  const { sources, profile_name, model } = branchPreview(revision);
  return report(id, { ...branchDraft, title: sources[0].title, profile_name, model, sources, source_count: sources.length, ...patch });
}

test("分支目标必须在本书选项中，授权清单不能缺少分支权限、人物私有权限或包含未知项", () => {
  const choices = branchOptions();
  assert.equal(needsTarget("branch"), true);
  assert.equal(checkReportOptions(choices, "book"), choices);
  for (const required_capabilities of [undefined, null, "read_branches", [], ["read_branches"], ["read_chapters"],
    ["read_branches", "read_characters"], ["read_branches", "read_character_psychology"],
    ["read_branches", "read_relationships"], ["read_branches", null]]) {
    const invalid = branchOptions();
    invalid.targets.at(-2).required_capabilities = required_capabilities;
    assert.throws(() => checkReportOptions(invalid, "book"));
    assert.deepEqual(eligibleProfiles(invalid, "branch", "fork"), []);
  }
  for (const target_id of [null, "", "person", "foreign", "x\0y"]) {
    assert.throws(() => reportRequest("book", choices, { ...branchDraft, target_id }));
  }
  assert.throws(() => reportRequest("another", choices, branchDraft));
});

test("按分支逐一匹配同一可用档案，不拼接权限，不使章节授权越权访问人物命运", () => {
  const choices = branchOptions();
  const eligible = target => eligibleProfiles(choices, "branch", target).map(profile => profile.id);
  assert.deepEqual(eligible(null), []);
  assert.deepEqual(eligible("missing"), []);
  assert.deepEqual(eligible("same"), ["chapters", "all-grants"]);
  assert.deepEqual(eligible("fork"), ["all-grants"]);
  const label = profileAccess("branch", choices.profiles[5], choices.targets.at(-2));
  assert.match(label, /人物心理档案/);
  assert.doesNotMatch(label, /人物关系/);
  assert.doesNotMatch(profileAccess("branch", choices.profiles[5], choices.targets.at(-1)), /人物|剧情/);
  for (const missing of branchGrants) {
    choices.profiles[5].capabilities = branchGrants.filter(permission => permission !== missing);
    assert.deepEqual(eligible("fork"), []);
    assert.throws(() => reportRequest("book", choices, branchDraft));
  }
});

test("分支预览和提交只传目标、档案、重点与已确认快照，不附加实验稿、基线或正式资料", () => {
  const choices = branchOptions();
  const preview = branchPreview();
  const dirty = { ...branchDraft, draft: "未保存", base: "基线", current: "正式", sources: preview.sources, expected_snapshot: "旧快照" };
  assert.deepEqual(reportRequest("book", choices, dirty).body, branchDraft);
  assert.deepEqual(reportRequest("book", choices, dirty, null, preview), {
    path: "/novels/book/reports", body: { ...branchDraft, expected_snapshot: preview.snapshot },
  });
  assert.throws(() => reportRequest("book", choices, dirty, null, branchPreview(6)));
  assert.throws(() => reportRequest("book", choices, dirty, null, { ...preview, snapshot: "" }));
});

test("预览按来源反核全部档案权限、类别完整性与当前已保存分支版本", () => {
  const preview = branchPreview();
  const target = branchOptions().targets.at(-2);
  const verify = data => checkReportPreview(data, "book", branchDraft, target);
  assert.equal(verify(preview), preview);
  for (const missing of branchGrants) {
    assert.throws(() => verify({ ...preview, capabilities: preview.capabilities.filter(permission => permission !== missing) }));
  }
  assert.throws(() => verify({ ...preview, sources: preview.sources.filter(source => source.type !== "branch_character") }));
  assert.throws(() => verify(branchPreview(8)));
  assert.throws(() => checkReportPreview(preview, "book", branchDraft, { ...target, target_id: "other" }));
  assert.throws(() => checkReportPreview(preview, "book", { ...draft, profile_id: preview.profile_id }));
});

test("纯章节、人物和剧情分支只要求实际所含类别，不额外索取正式关系读取权限", () => {
  for (const [types, permissions] of [
    [["branch_chapter"], ["read_chapters"]],
    [["branch_character"], ["read_characters", "read_character_psychology"]],
    [["branch_plot_node", "branch_plot_edge"], ["read_story_graph"]],
  ]) {
    const choices = branchOptions();
    const target = choices.targets.find(item => item.target_id === "fork");
    const profile = choices.profiles.find(item => item.id === branchDraft.profile_id);
    const preview = branchPreview();
    preview.sources = preview.sources.filter(source => source.type === "branch" || types.includes(source.type));
    preview.capabilities = ["read_branches", ...permissions];
    target.required_capabilities = [...preview.capabilities].reverse();
    profile.capabilities = preview.capabilities;
    assert.equal(reportRequest("book", choices, branchDraft, null, preview).body.expected_snapshot, preview.snapshot);
  }
});

test("分支预览与详情拒绝错分支、混入正式资料、来源缺失、重复和混用修订号", () => {
  const preview = branchPreview();
  const item = branchReport("saved");
  const [header, chapter, ...rest] = preview.sources;
  assert.equal(checkReportDetail(item, "book"), item);
  for (const sources of [[], [header], [chapter, header], [header, header, chapter], [header, chapter, chapter],
    [{ ...header, id: "other" }, chapter], [{ ...header, title: "潮汐 · r4" }, chapter], [{ ...header, revision: null }, chapter],
    [header, { ...chapter, revision: 6 }, ...rest], [header, { ...chapter, revision: null }], [header, rest.at(-1)],
    ...["chapter", "character", "plot_edge", "relationship", "branch_base", "branch_current"].map(type => [header, { ...chapter, type }])]) {
    assert.throws(() => checkReportPreview({ ...preview, sources }, "book", branchDraft));
    assert.throws(() => checkReportDetail({ ...item, sources, source_count: sources.length }, "book"));
  }
  assert.throws(() => checkReportDetail({ ...item, scope: "book", target_id: null }, "book"));
});

test("追踪旧报告需预览新保存版本，创建回执逐项核对同一分支快照和模型", () => {
  const previous = branchReport("before", 3, { stale: true });
  const preview = branchPreview();
  const choices = branchOptions();
  const created = branchReport("after", 7, { previous_id: "before", status: "queued" });
  assert.deepEqual(reportRequest("book", choices, branchDraft, previous, preview), {
    path: "/novels/book/reports/before/rerun", body: { profile_id: branchDraft.profile_id, expected_snapshot: preview.snapshot },
  });
  assert.throws(() => reportRequest("book", choices, branchDraft, previous, branchPreview(3)));
  assert.throws(() => reportRequest("book", choices, { ...branchDraft, target_id: "same" }, previous, preview));
  assert.throws(() => checkReportCreated(created, "book", branchDraft, previous));
  const verify = data => checkReportCreated(data, "book", branchDraft, previous, preview);
  assert.equal(verify(created), created);
  assert.throws(() => verify({ ...created, model: "other" }));
  assert.throws(() => verify({ ...created, sources: branchPreview(8).sources }));
  assert.throws(() => verify({ ...created, sources: created.sources.map(source => source.type === "branch_chapter" ? { ...source, id: "other" } : source) }));
  assert.throws(() => verify({ ...created, sources: created.sources.slice(0, -1), source_count: created.source_count - 1 }));
});

test("轮询和取消沿用已知分支修订，允许任务失败或过期但不可替换原快照", () => {
  const pending = branchReport("running", 7, { status: "running" });
  const link = reportLink(pending);
  assert.equal(link.branch_revision, 7);
  assert.equal("sources" in link, false);
  const failed = branchReport("running", 7, { status: "failed", stale: true });
  assert.equal(checkReportDetail(failed, "book", link), failed);
  assert.throws(() => checkReportDetail(branchReport("running", 8), "book", link));
  assert.equal("branch_revision" in reportLink(report()), false);
});

test("分支历史可按目标分页、跨修订对照和追溯，不允许跨分支或同编号正式报告混入", () => {
  const prior = branchReport("prior", 2, { stale: true });
  const latest = branchReport("current", 7, { previous_id: prior.id });
  const other = { ...prior, target_id: "else" };
  const page = pageOf([latest, prior]);
  assert.equal(reportQuery({ scope: "branch", target_id: null }), "?scope=branch&target_id=&limit=20&offset=0");
  assert.equal(reportQuery(latest, 20), "?scope=branch&target_id=fork&limit=20&offset=20");
  assert.equal(checkReportPage(page, "book", latest), page);
  assert.throws(() => checkReportPage(page, "book", other));
  assert.match(reportRelation(prior, latest), /追踪自/);
  checkReportTrace(prior, [reportLink(latest)]);
  for (const unrelated of [other, { ...prior, scope: "chapter" }, { ...prior, novel_id: "other" }]) {
    assert.ok(compareProblem(unrelated, latest));
    assert.throws(() => checkReportTrace(unrelated, [reportLink(latest)]));
  }
});
