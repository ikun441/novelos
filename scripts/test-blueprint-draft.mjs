import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import { setImmediate as flush } from "node:timers/promises";
import * as icons from "lucide-react";
import React from "react";
import * as jsxRuntime from "react/jsx-runtime";
import ts from "typescript";

const source = await readFile(new URL("../src/lib/blueprint-draft.ts", import.meta.url), "utf8");
const compiled = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
}).outputText;
const library = await import(`data:text/javascript;base64,${Buffer.from(compiled).toString("base64")}`);
const {
  STAGES, assignmentConflict, assignmentProblem, availableProfiles, blankBlueprint, briefProblem, checkAssignmentResult,
  checkBlueprint, editAssignments, editedContent, moduleBlocks, outdatedRun, prepareAssignments, prepareChange,
  publishableStages, rebaseAssignments, rebaseEdit, reviewableStages, runActions, sameAssignments, shouldPoll, stageLabels,
} = library;

function blueprint(status = null) {
  const time = "2026-12-27T09:30:00Z";
  return {
    ...blankBlueprint(), id: "draft", novel_id: "book", revision: 7, created_at: time, updated_at: time,
    name: "规划", idea: "创意", published: null,
    profiles: Object.fromEntries(STAGES.map(stage => [stage, stage === "concept" ? "editor" : "writer"])),
    modules: Object.fromEntries(STAGES.map(stage => [stage, { content: "", decision: "pending", stale: false }])),
    run: status ? { id: "run-1", stage: "world", status, error: "", blueprint_revision: 7 } : null,
  };
}

function blockEdit(original, index, text) {
  return { kind: "edit", stage: "characters", id: "draft", revision: 6, original, block: moduleBlocks(original)[index], text };
}

test("creation has exactly the writable fields, with Unicode limits and a required name and idea", () => {
  const input = blankBlueprint();
  assert.deepEqual(Object.keys(input).sort(), ["characters", "idea", "name", "profiles", "requirements", "synopsis", "world"]);
  assert.deepEqual(Object.keys(input.profiles), ["concept", "world", "characters", "plot", "chapters", "review"]);
  assert.ok(briefProblem(input));
  input.name = "📚".repeat(100);
  input.idea = " \n ";
  assert.ok(briefProblem(input));
  input.idea = "🌊".repeat(3000);
  assert.equal(briefProblem(input), "");
  assert.ok(briefProblem({ ...input, name: input.name + "字" }));
  assert.ok(briefProblem({ ...input, name: "  " }));
  for (const field of ["idea", "synopsis", "world", "characters", "requirements"]) {
    assert.ok(briefProblem({ ...input, [field]: input.idea + "字" }));
  }
});

test("all six stages need enabled profiles from this book or the global scope, with at least two distinct IDs", () => {
  const profiles = availableProfiles([
    { id: "editor", enabled: true, novel_id: null }, { id: "writer", enabled: true, novel_id: "book" },
    { id: "hidden", enabled: false, novel_id: "book" }, { id: "other", enabled: true, novel_id: "other" },
  ], "book");
  assert.deepEqual(profiles.map(profile => profile.id), ["editor", "writer"]);
  const assignments = blueprint().profiles;
  assert.equal(assignmentProblem(assignments, profiles), "");
  assert.ok(assignmentProblem({ ...assignments, concept: "writer" }, profiles));
  assert.ok(assignmentProblem({ ...assignments, plot: "" }, profiles));
  assert.ok(assignmentProblem({ ...assignments, review: "other" }, profiles));
  assert.ok(assignmentProblem(assignments, profiles.slice(0, 1)));
});

test("generation is confirmed, with no stage key for sequential generation and one exact key otherwise", () => {
  const item = blueprint();
  assert.deepEqual(prepareChange(item, { kind: "generate" }), {
    method: "POST", path: "/generate", body: { revision: 7, confirm_run: true },
  });
  for (const stage of STAGES) {
    assert.deepEqual(prepareChange(item, { kind: "generate", stage }).body, { revision: 7, stage, confirm_run: true });
  }
});

const agents = [
  { id: "editor", name: "主编甲", novel_id: null, enabled: true },
  { id: "writer", name: "执笔乙", novel_id: "book", enabled: true },
  { id: "reviewer", name: "审稿丙", novel_id: null, enabled: true },
  { id: "disabled", name: "停用", novel_id: "book", enabled: false },
  { id: "foreign", name: "别书", novel_id: "other", enabled: true },
];

test("恢复的六个空分工允许继续审阅和发布，只有确认后才能提交完整的新分工", () => {
  const item = { ...blueprint(), profiles: blankBlueprint().profiles };
  item.modules.plot = { content: "已核对", decision: "accepted", stale: false };
  checkBlueprint(item, "book");
  assert.deepEqual(reviewableStages(item), ["plot"]);
  assert.deepEqual(prepareChange(item, { kind: "publish", stages: ["plot"] }).body.stages, ["plot"]);
  const edit = editAssignments(item);
  const prepare = confirmed => prepareAssignments(item, edit, agents, confirmed);
  assert.throws(() => prepare(true), /每个阶段/);
  Object.assign(edit.profiles, blueprint().profiles, { extra: "不可提交" });
  assert.deepEqual(item.profiles, blankBlueprint().profiles);
  assert.ok(sameAssignments(edit.original, item.profiles));
  for (const invalid of [undefined, false, "true", 1]) assert.throws(() => prepare(invalid), /确认/);
  const request = prepare(true);
  assert.deepEqual(request, { method: "PUT", path: "/profiles", body: {
    revision: 7, profiles: blueprint().profiles, confirm_update: true,
  } });
  edit.profiles.concept = "writer";
  assert.equal(request.body.profiles.concept, "editor");
  assert.throws(() => prepare(true), /不同/);
});

test("分工拒绝未变化、缺项、跨书、停用、过期、不同记录和所有活动任务", () => {
  const item = blueprint();
  const edit = editAssignments(item);
  assert.throws(() => prepareAssignments(item, edit, agents, true), /未变化/);
  edit.profiles.review = "reviewer";
  for (const stage of STAGES) {
    for (const value of [undefined, "", "  ", "disabled", "foreign", "unknown"]) {
      const invalid = { ...edit, profiles: { ...edit.profiles, [stage]: value } };
      assert.throws(() => prepareAssignments(item, invalid, agents, true));
    }
  }
  for (const rows of [null, [], agents.slice(0, 2)]) assert.throws(() => prepareAssignments(item, edit, rows, true));
  for (const changes of [{ novel_id: "other" }, { id: "other" }, { revision: 8 }, { profiles: blankBlueprint().profiles }]) {
    const latest = { ...item, ...changes };
    assert.equal(assignmentConflict(latest, edit), true);
    assert.throws(() => prepareAssignments(latest, edit, agents, true), /核对/);
    if (changes.id || changes.novel_id) assert.throws(() => rebaseAssignments(edit, latest), /原蓝图/);
  }
  for (const status of ["queued", "running", "paused", "interrupted"]) {
    assert.throws(() => prepareAssignments(blueprint(status), edit, agents, true), /结束/);
    assert.throws(() => rebaseAssignments(edit, blueprint(status)), /结束/);
  }
  for (const status of ["failed", "cancelled", "completed"]) {
    assert.equal(prepareAssignments(blueprint(status), edit, agents, true).method, "PUT");
  }
});

test("冲突后只重放作者改动的阶段，回执须为同书同蓝图的完整下一版和相同分工", () => {
  const edit = editAssignments(blueprint());
  edit.profiles.review = "reviewer";
  const latest = { ...blueprint(), revision: 10 };
  latest.profiles.plot = "editor";
  latest.profiles.review = "editor";
  const next = rebaseAssignments(edit, latest);
  assert.deepEqual(next.original, latest.profiles);
  assert.deepEqual(next.profiles, { ...latest.profiles, review: "reviewer" });
  assert.equal(edit.profiles.plot, "writer");
  assert.equal(prepareAssignments(latest, next, agents, true).body.revision, 10);
  assert.throws(() => prepareAssignments(latest, next, agents, false));
  const result = { ...latest, revision: 11, profiles: next.profiles };
  checkAssignmentResult(result, next, 200);
  assert.throws(() => checkAssignmentResult(result, next, 201));
  for (const patch of [{ novel_id: "other" }, { id: "other" }, { revision: 10 }, { revision: 12 },
    { modules: {} }, { profiles: latest.profiles }, { run: undefined }]) {
    assert.throws(() => checkAssignmentResult({ ...result, ...patch }, next, 200));
  }
});

test("module changes preserve whitespace, validate the full Unicode text and allow explicit stale acceptance", () => {
  const item = blueprint();
  const content = "  标题\r\n\r\n正文  \r\n";
  item.modules.plot = { content, stale: true, decision: "pending" };
  const accept = { kind: "modules", stage: "plot", decision: "accepted", content };
  assert.deepEqual(prepareChange(item, accept), { method: "PUT", path: "/modules/plot", body: { revision: 7, decision: "accepted", content } });
  assert.equal(item.modules.plot.stale, true);
  const maximum = "🌊".repeat(32000);
  assert.equal(prepareChange(item, { ...accept, content: maximum }).body.content, maximum);
  for (const invalid of ["", " \r\n ", maximum + "字"]) assert.throws(() => prepareChange(item, { ...accept, content: invalid }));
});

test("accept-all skips rejected, stale and blank modules, and publishing is a separate explicit selection", () => {
  const item = blueprint();
  assert.throws(() => prepareChange(item, { kind: "accept-all" }));
  item.modules.world = { content: "拒绝", stale: false, decision: "rejected" };
  item.modules.plot = { content: "复核", stale: true, decision: "accepted" };
  item.modules.review.content = "  ";
  assert.throws(() => prepareChange(item, { kind: "accept-all" }));
  item.modules.concept = { content: "主旨", stale: false, decision: "accepted" };
  item.modules.chapters.content = "章纲";
  assert.deepEqual(reviewableStages(item), ["concept", "chapters"]);
  assert.deepEqual(publishableStages(item), ["concept"]);
  assert.deepEqual(prepareChange(item, { kind: "accept-all" }), { method: "POST", path: "/accept-all", body: { revision: 7 } });
  for (const stages of [[], ["world"], ["plot"], ["chapters"], ["review"], ["concept", "concept"], ["concept", "plot"]]) {
    assert.throws(() => prepareChange(item, { kind: "publish", stages }));
  }
  item.modules.chapters.decision = "accepted";
  item.published = { revision: 5, created_at: item.created_at, modules: { chapters: "原稿" } };
  assert.deepEqual(prepareChange(item, { kind: "publish", stages: ["concept"] }), {
    method: "POST", path: "/publish", body: { revision: 7, stages: ["concept"], confirm_publish: true },
  });
  assert.deepEqual(item.published.modules, { chapters: "原稿" });
});

test("actions are bound to the current run, with explicit confirmation for interrupted resume and failed retry", () => {
  const matrix = {
    queued: ["pause", "cancel"], running: ["pause", "cancel"], paused: ["resume", "cancel"],
    interrupted: ["resume", "cancel"], completed: [], cancelled: [], failed: ["retry"],
  };
  for (const [status, allowed] of Object.entries(matrix)) {
    const item = blueprint(status);
    assert.deepEqual(runActions(item.run), allowed);
    assert.equal(shouldPoll(item.run), ["queued", "running"].includes(status));
    if (allowed.includes("cancel")) {
      assert.throws(() => prepareChange(item, { kind: "generate" }));
      assert.throws(() => prepareChange(item, { kind: "modules", stage: "world", content: "内容", decision: "pending" }));
    }
    for (const action of ["pause", "resume", "cancel", "retry"]) {
      const request = () => prepareChange(item, { kind: "actions", action });
      if (!allowed.includes(action)) assert.throws(request);
      else {
        const body = { revision: 7, run_id: "run-1", action };
        if (action === "retry" || (action === "resume" && status === "interrupted")) body.confirm_retry = true;
        assert.deepEqual(request(), { method: "POST", path: "/actions", body });
      }
    }
  }
  assert.deepEqual(runActions(null), []);
  assert.throws(() => prepareChange(blueprint(), { kind: "actions", action: "cancel" }));
});

test("an in-flight pause keeps polling and resumes the same request without a new generation or retry", () => {
  const item = blueprint("paused");
  item.run.in_flight = true;
  assert.equal(shouldPoll(item.run), true);
  assert.deepEqual(prepareChange(item, { kind: "actions", action: "resume" }), {
    method: "POST", path: "/actions", body: { revision: 7, run_id: "run-1", action: "resume" },
  });
  item.run.in_flight = false;
  assert.equal(shouldPoll(item.run), false);
});

test("editing after failure disables retry but permits fresh generation on the new revision", () => {
  const item = blueprint("failed");
  assert.equal(outdatedRun(item), false);
  item.revision++;
  assert.equal(outdatedRun(item), true);
  assert.throws(() => prepareChange(item, { kind: "actions", action: "retry" }), /重新生成/);
  assert.equal(prepareChange(item, { kind: "generate", stage: "world" }).body.revision, 8);
  item.run.status = "interrupted";
  assert.throws(() => prepareChange(item, { kind: "actions", action: "resume" }));
  assert.equal(prepareChange(item, { kind: "actions", action: "cancel" }).body.run_id, "run-1");
});

test("book, record, revision, module, task and published snapshot are validated before applying responses", () => {
  const item = blueprint("paused");
  item.published = { revision: 3, created_at: item.created_at, modules: { plot: "剧情" } };
  checkBlueprint(item, "book", "draft");
  assert.throws(() => checkBlueprint(item, "other"));
  assert.throws(() => checkBlueprint(item, "book", "other"));
  for (const bad of [{ revision: 0 }, { modules: {} }, { profiles: {} }, { published: { ...item.published, modules: { unknown: "" } } },
    ...[{ id: "" }, { status: "unexpected" }, { blueprint_revision: 0 }, { in_flight: "true" }, { stage: "unknown" }]
      .map(fields => ({ run: { ...item.run, ...fields } }))]) {
    assert.throws(() => checkBlueprint({ ...item, ...bad }, "book"));
  }
});

test("level-two names keep paragraphs, lists, subheadings and fenced code in one editable block", () => {
  const first = "## 同名\r\n\r\n### 动机\r\n- 寻路\r\n- 回家\r\n\r\n~~~md\r\n## 示例\r\n~~~";
  const second = "## 同名\r\n另一人物";
  const original = "\r\n前言\r\n\r\n" + first + "\r\n\r\n" + second + "\r\n";
  assert.deepEqual(moduleBlocks(original).map(block => original.slice(block.start, block.end)), ["前言", first, second]);
  const edit = blockEdit(original, 2, "## 改名\n新动机");
  assert.equal(editedContent(edit), original.replace(second, edit.text));
  assert.equal(editedContent({ ...edit, block: null }), edit.text);
  assert.equal(moduleBlocks("## 主线\n\n铺垫\n\n回收\n## 支线\n冲突").length, 2);
  assert.equal(moduleBlocks("第一段\n续行\n\n第二段\n- 列表").length, 3);
  assert.deepEqual(moduleBlocks("  \n"), []);
});

test("409 reconciliation reuses only a unique, unchanged whole block and keeps both texts for manual review", () => {
  const original = "## 甲\n旧稿\n\n## 乙\n初稿";
  const edit = blockEdit(original, 1, "## 乙\n本地改稿");
  const item = blueprint();
  item.modules.characters.content = original.replace("旧稿", "服务器改稿");
  const merged = rebaseEdit(edit, item);
  assert.equal(merged.revision, 7);
  assert.equal(merged.original, item.modules.characters.content);
  assert.equal(merged.text, "## 甲\n服务器改稿\n\n## 乙\n本地改稿");
  assert.equal(merged.block, null);
  assert.equal(merged.compare, true);
  for (const changed of [original + "被续写", original + "\n## 乙\n初稿", "## 乙\n不同版本"]) {
    item.modules.characters.content = changed;
    const manual = rebaseEdit(edit, item);
    assert.equal(manual.original, changed);
    assert.equal(manual.text, editedContent(edit));
  }
  assert.throws(() => rebaseEdit(edit, { ...item, id: "another" }));
  assert.equal(edit.original, original);
});

async function component(name) {
  const fileName = name + ".tsx";
  const source = await readFile(new URL("../src/components/" + fileName, import.meta.url), "utf8");
  const result = ts.transpileModule(source, {
    fileName, reportDiagnostics: true,
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX },
  });
  assert.deepEqual(result.diagnostics, []);
  return new Function("require", "exports", "fetch", "window", result.outputText);
}

const assignments = await component("blueprint-assignments");
const studio = await component("blueprint-studio");

function words(node) {
  if (Array.isArray(node)) return node.map(words).join("");
  return React.isValidElement(node) ? words(node.props.children) : String(node ?? "");
}

function elements(node) {
  if (Array.isArray(node)) return node.flatMap(elements);
  if (!React.isValidElement(node)) return [];
  const children = typeof node.type === "function" ? node.type(node.props) : node.props.children;
  return [node, ...elements(children)];
}

async function workspace(records, ...responses) {
  const writes = [];
  const notices = [];
  const guard = { current: null };
  const page = { confirm: () => false, addEventListener() {}, removeEventListener() {} };
  const state = [];
  const effects = [];
  let index = 0;
  function stateSlot(initial) {
    const slot = index++;
    if (slot === state.length) state.push(typeof initial === "function" ? initial() : initial);
    return [state[slot], next => { state[slot] = typeof next === "function" ? next(state[slot]) : next; }];
  }
  function memoize(factory, deps) {
    const [slot] = stateSlot({});
    if (!slot.deps || deps.some((value, position) => value !== slot.deps[position])) {
      slot.deps = deps;
      slot.value = factory();
    }
    return slot.value;
  }
  function useEffect(effect, deps) {
    const [slot] = stateSlot({});
    memoize(() => effects.push(() => { slot.cleanup?.(); slot.cleanup = effect(); }), deps);
  }
  const modules = {
    react: { useState: stateSlot, useMemo: memoize, useEffect, useRef: initial => stateSlot({ current: initial })[0],
      useCallback: (callback, deps) => memoize(() => callback, deps) },
    "react/jsx-runtime": jsxRuntime, "lucide-react": icons, "@/lib/blueprint-draft": library,
    "@/lib/api": { api: async path => structuredClone(path.startsWith("/agent-studio/") ? agents : records) },
    "@/components/liquid-glass/glass-select": { GlassSelect: "select" },
    "@/components/liquid-glass/glass-button": { GlassButton: "button" },
    "@/components/liquid-glass/glass-tabs": { GlassTabs: "tabs" },
    "@/components/liquid-glass/glass-dialog": {
      GlassDialog: "dialog", GlassDialogContent: "section", GlassDialogDescription: "p",
      GlassDialogTitle: "h2", GlassDialogFooter: "footer", GlassDialogClose: "button",
    },
    "@/components/create-button": { CreateButton: "button" }, "@/components/markdown-content": { MarkdownContent: "article" },
    "@/components/blueprint-adoption": { BlueprintAdoption: "adoption" }, "@/lib/blueprint-adoption": {},
    "./blueprint-studio.css": {}, "./blueprint-assignments.css": {},
  };
  const views = {};
  const require = name => { assert.ok(Object.hasOwn(modules, name), name); return modules[name]; };
  assignments(require, views);
  modules["@/components/blueprint-assignments"] = views;
  const exports = {};
  studio(require, exports, async (path, options) => {
    writes.push({ path, ...options });
    return responses.shift();
  }, page);
  function render() {
    index = 0;
    const nodes = elements(exports.BlueprintStudio({ novelId: "book", novelTitle: "书名", guard, onNotify: text => notices.push(text) }));
    effects.splice(0).forEach(effect => effect());
    return nodes;
  }
  render();
  await flush();
  const parts = type => render().filter(node => node.type === type).map(node => node.props);
  const button = text => {
    const control = parts("button").find(props => words(props.children) === text);
    assert.ok(control, text);
    return control;
  };
  const stage = key => parts("select").find(props => words(props.label).includes(stageLabels[key]));
  return { parts, button, stage, guard, writes, notices, unmount: () => state.forEach(slot => slot?.cleanup?.()) };
}

test("恢复后手动审阅与建档入口可用；修改、返回不写入，确认仅发一次 PUT 且不生成", async () => {
  const item = { ...blueprint(), id: "规划/?", profiles: blankBlueprint().profiles };
  item.published = { revision: 4, created_at: item.created_at, modules: { plot: "已发布" } };
  const result = { ...item, revision: 8, profiles: blueprint().profiles };
  const view = await workspace([item], Response.json(result));
  assert.equal(view.button("生成全部阶段").disabled, true);
  assert.equal(view.button("手动填写").disabled, false);
  assert.equal(view.parts("adoption")[0].locked, false);
  view.button("重新分配 Agent").onClick();
  assert.equal(view.button("保存分工").disabled, true);
  assert.equal(view.button("手动填写").disabled, true);
  for (const key of STAGES) {
    const field = view.stage(key);
    assert.equal(field.value, null);
    assert.deepEqual(field.options.map(option => option.value), ["editor", "writer", "reviewer"]);
    field.onValueChange(result.profiles[key]);
  }
  assert.equal(view.button("保存分工").disabled, false);
  assert.equal(view.guard.current(), false);
  view.button("保存分工").onClick();
  const dialog = view.parts("dialog")[0];
  assert.match(words(dialog.children), /不会自动生成或调用模型/);
  assert.match(words(dialog.children), /创意分析：主编甲 · 全局/);
  assert.match(words(dialog.children), /一致性审查：执笔乙 · 本书/);
  dialog.onOpenChange(false);
  assert.equal(view.parts("dialog").length, 0);
  assert.equal(view.writes.length, 0);
  view.button("保存分工").onClick();
  const confirm = view.button("确认保存分工");
  confirm.onClick();
  confirm.onClick();
  assert.equal(view.stage("plot").disabled, true);
  await flush();
  assert.equal(view.writes.length, 1);
  const [request] = view.writes;
  assert.equal(request.path, "/api/novels/book/blueprints/" + encodeURIComponent(item.id) + "/profiles");
  assert.equal(request.method, "PUT");
  assert.deepEqual(JSON.parse(request.body), { revision: 7, profiles: result.profiles, confirm_update: true });
  assert.equal(view.parts("adoption")[0].item.revision, 8);
  assert.equal(view.button("生成全部阶段").disabled, false);
  assert.equal(view.guard.current(), true);
  assert.match(view.notices[0], /未启动生成/);
  view.unmount();
});

test("409 和切换不丢选择，刷新后须核对并再次确认，迟到的响应不覆盖新页面", async () => {
  const item = blueprint();
  const records = [item, { ...item, id: "other" }];
  const latest = { ...item, revision: 8, profiles: { ...item.profiles, plot: "editor" } };
  const view = await workspace(records, new Response(null, { status: 409 }),
    Response.json({ ...latest, revision: 9, profiles: { ...latest.profiles, review: "reviewer" } }));
  view.button("重新分配 Agent").onClick();
  assert.equal(view.button("保存分工").disabled, true);
  view.stage("review").onValueChange("reviewer");
  view.parts("select")[0].onValueChange("other");
  assert.equal(view.stage("review").value, "reviewer");
  view.button("保存分工").onClick();
  view.button("确认保存分工").onClick();
  await flush();
  assert.equal(view.button("保存分工").disabled, true);
  assert.equal(view.stage("review").value, "reviewer");
  records[0] = latest;
  view.button("刷新并核对").onClick();
  await flush();
  assert.equal(view.button("保存分工").disabled, true);
  assert.equal(view.parts("dialog").length, 0);
  view.button("保留改动，按新版核对").onClick();
  assert.equal(view.stage("plot").value, "editor");
  assert.equal(view.stage("review").value, "reviewer");
  view.button("保存分工").onClick();
  assert.equal(view.writes.length, 1);
  view.button("确认保存分工").onClick();
  view.unmount();
  await flush();
  assert.equal(view.writes.length, 2);
  assert.equal(JSON.parse(view.writes[1].body).revision, 8);
  assert.equal(view.writes[1].signal.aborted, true);
  assert.deepEqual(view.notices, []);
});

test("旧模块草稿和活动任务不能被分工编辑挤掉，刷新发现活动任务时也禁止保存", async () => {
  const writing = await workspace([blueprint()]);
  writing.button("手动填写").onClick();
  writing.parts("textarea")[0].onChange({ target: { value: "仍在修订" } });
  const open = writing.button("重新分配 Agent");
  assert.equal(open.disabled, true);
  open.onClick();
  assert.equal(writing.parts("textarea")[0].value, "仍在修订");
  assert.equal(writing.stage("concept"), undefined);
  writing.unmount();

  const records = [blueprint("paused")];
  const view = await workspace(records);
  assert.equal(view.button("重新分配 Agent").disabled, true);
  records[0] = blueprint("cancelled");
  view.button("刷新蓝图与档案").onClick();
  await flush();
  view.button("重新分配 Agent").onClick();
  view.stage("plot").onValueChange("editor");
  records[0] = blueprint("interrupted");
  view.button("刷新蓝图与档案").onClick();
  await flush();
  assert.equal(view.stage("plot").disabled, true);
  assert.equal(view.stage("plot").value, "editor");
  assert.equal(view.button("保存分工").disabled, true);
  assert.equal(view.button("取消生成").disabled, false);
  assert.equal(view.writes.length, 0);
  view.unmount();
});

test("失效分工不默认替换，确认期间外部刷新会撤销确认，原蓝图消失不会套用到别处", async () => {
  const item = blueprint();
  item.profiles.characters = "disabled";
  item.published = { revision: 3, created_at: item.created_at, modules: { plot: "剧情" } };
  const records = [item];
  const view = await workspace(records);
  view.button("重新分配 Agent").onClick();
  assert.equal(view.stage("characters").value, null);
  assert.match(view.stage("characters").placeholder, /不可用/);
  assert.equal(view.button("保存分工").disabled, true);
  view.stage("characters").onValueChange("reviewer");
  view.button("保存分工").onClick();
  assert.equal(view.parts("dialog").length, 1);
  records[0] = { ...blueprint(), id: "other" };
  view.parts("adoption")[0].onReload();
  await flush();
  assert.equal(view.parts("dialog").length, 0);
  assert.equal(view.parts("select")[0].value, null);
  assert.match(view.parts("textarea")[0].value, /人物搭建：审稿丙/);
  assert.equal(view.guard.current(), false);
  assert.equal(view.writes.length, 0);
  view.unmount();
});
