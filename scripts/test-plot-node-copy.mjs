import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { setImmediate as flush } from "node:timers/promises";
import { compileFunction } from "node:vm";
import * as icons from "lucide-react";
import { isValidElement } from "react";
import * as jsxRuntime from "react/jsx-runtime";
import ts from "typescript";

function compile(fileName) {
  const source = readFileSync(new URL("../src/" + fileName, import.meta.url), "utf8");
  const compiled = ts.transpileModule(source, {
    fileName, reportDiagnostics: true,
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX },
  });
  assert.deepEqual(compiled.diagnostics, []);
  const run = compileFunction(compiled.outputText, ["require", "exports", "fetch"]);
  return (dependencies = {}, request = () => assert.fail("意外请求")) => {
    const exports = {};
    run(name => {
      assert.ok(Object.hasOwn(dependencies, name), name);
      return dependencies[name];
    }, exports, request);
    return exports;
  };
}

const library = compile("lib/plot-node-copy.ts");
const workspace = compile("components/plot-graph-workspace.tsx");
const layout = compile("lib/plot-graph-layout.ts")();
const notes = compile("lib/plot-node-notes.ts")();
const foreshadowingLinks = compile("lib/foreshadowing-links.ts")();
const lines = ["主线", "悬疑线"].map(name => ({ id: name, name, kind: name, node_count: 1 }));
const source = {
  novel_id: "北/岸 ?", id: "节点/甲#", revision: 8, title: "归航", summary: "海上相遇", kind: "转折", level: "A", status: "草稿",
  position: { x: 30, y: 40 }, plot_lines: lines,
  references: [{ id: "ref", target_type: "entity", target_id: "captain", target_name: "船长", relation: "关联剧情", evidence: "" }],
  author_notes: "作者", agent_notes: "助手", plot_logic: "因果", creative_intent: "意图",
};
const other = { ...source, id: "other", title: "另一节点", plot_lines: [], references: [] };
const copy = { ...source, id: "copy", title: "归航（副本）", revision: 1, position: { x: 42, y: 52 } };
const graph = { novel_id: source.novel_id, nodes: [source, other], edges: [], plot_lines: lines };
const expanded = { ...graph, nodes: [other, copy, source], plot_lines: lines.map(line => ({ ...line, node_count: 2 })) };
const created = () => Response.json(copy, { status: 201 });
const signal = new AbortController().signal;

function deferred() {
  let release, fail;
  const promise = new Promise((resolve, reject) => { release = resolve; fail = reject; });
  return { promise, release, fail };
}

test("仅对同书已保存节点发起请求，校验路径与版本；不采信串书、原 ID 或残缺回执", async () => {
  let requests = 0;
  const client = library({}, async () => { requests++; return created(); });
  for (const id of ["", " ", ".", "..", "书\0"]) {
    await assert.rejects(client.requestPlotNodeCopy(id, { ...source, novel_id: id }, signal));
    await assert.rejects(client.requestPlotNodeCopy(source.novel_id, { ...source, id }, signal));
  }
  await assert.rejects(client.requestPlotNodeCopy("other", source, signal));
  for (const revision of [0, -1, 2.5, "8", Number.MAX_SAFE_INTEGER + 1]) {
    await assert.rejects(client.requestPlotNodeCopy(source.novel_id, { ...source, revision }, signal), /版本/);
  }
  assert.equal(requests, 0);
  for (const invalid of [null, { ...copy, id: source.id }, { ...copy, novel_id: "other" }, { ...copy, id: "" },
    { ...copy, revision: 0 }, { ...copy, plot_lines: null }]) {
    const { requestPlotNodeCopy } = library({}, async () => Response.json(invalid, { status: 201 }));
    assert.equal((await requestPlotNodeCopy(source.novel_id, source, signal)).status, "unknown");
  }
});

function elements(value) {
  if (Array.isArray(value)) return value.flatMap(elements);
  return isValidElement(value) ? [value, ...elements(value.props.children)] : [];
}

function words(value) {
  if (Array.isArray(value)) return value.map(words).join("");
  return isValidElement(value) ? words(value.props.children) : String(value ?? "");
}

function mount(create) {
  let index = 0;
  const slots = [];
  const effects = [];
  function useState(initial) {
    const slot = index++;
    if (slot === slots.length) slots.push(typeof initial === "function" ? initial() : initial);
    return [slots[slot], next => { slots[slot] = typeof next === "function" ? next(slots[slot]) : next; }];
  }
  function memoize(make, deps) {
    const slot = index++;
    if (!slots[slot] || deps.some((value, position) => !Object.is(slots[slot].deps[position], value))) {
      slots[slot] = { value: make(), deps };
    }
    return slots[slot].value;
  }
  const component = create({
    useState, useMemo: memoize, useId: () => "hint", useRef: initial => useState({ current: initial })[0],
    useCallback: (callback, deps) => memoize(() => callback, deps),
    useEffect(effect, deps) {
      const cleanup = useState({ current: null })[0];
      memoize(() => effects.push(() => { cleanup.current?.(); cleanup.current = effect(); }), deps);
    },
  });
  function render() {
    index = 0;
    const tree = component();
    if (!effects.length) return elements(tree);
    effects.splice(0).forEach(effect => effect());
    return render();
  }
  render();
  return { render, unmount: () => slots.forEach(slot => { if (typeof slot?.current === "function") slot.current(); }) };
}

async function board(responses, graphs = [], history = []) {
  const writes = [], reads = [], messages = [];
  const snapshots = [graph, ...graphs];
  async function api(path, options) {
    assert.equal(options, undefined);
    reads.push(path);
    if (path.endsWith("/plot-graph")) return snapshots.shift() ?? graph;
    if (path.endsWith("/analysis")) return { unreachable_node_ids: [], cycle_node_ids: [], conditional_edges_without_text: [], invalid_condition_edge_ids: [] };
    if (path.endsWith("/history")) return history;
    return [];
  }
  const client = library({}, async (path, options) => {
    writes.push({ path, ...options });
    return responses.shift();
  });
  const view = mount(react => {
    const { PlotGraphWorkspace } = workspace({
      react, "react/jsx-runtime": jsxRuntime, "lucide-react": icons, "@/lib/api": { api },
      "@/lib/foreshadowing-links": foreshadowingLinks, "@/lib/plot-node-copy": client, "@/lib/plot-graph-layout": layout, "@/lib/plot-graph-export": {}, "@/lib/plot-node-notes": notes,
      "@/components/create-button": { CreateButton: "button" }, "@/components/liquid-glass/glass-select": { GlassSelect: "select" },
      "@/components/plot-levels": { PlotLevelSettings: "settings", PlotLevelBadge: "badge", PlotLevelSelect: "level" },
      "@/components/plot-node-notes": { PlotNodeNotesPanel: "notes" },
    });
    return () => PlotGraphWorkspace({ novelId: source.novel_id, onNotify: message => messages.push(message) });
  });
  await flush();
  const find = label => view.render().find(({ type, props }) => props["aria-label"] === label ||
    (type === "button" && words(props.children) === label) || (type === "select" && words(props.label) === label))?.props;
  const checks = () => view.render().filter(item => item.props.type === "checkbox").map(item => item.props);
  const active = () => view.render().find(item => item.props.className === "plot-node plot-node-live active")?.props["data-plot-node"];
  const filter = () => find("按剧情线筛选");
  return { ...view, find, checks, filter, active, writes, reads, messages, copyButton: () => find("复制节点") };
}

test("按源版本单次提交，等待整图与统计刷新，按 ID 选中多线副本且清除迟到的源历史", async () => {
  const posting = deferred(), reload = deferred(), history = deferred();
  const view = await board([posting.promise], [reload.promise], history.promise);
  view.filter().onValueChange("悬疑线");
  view.find("节点历史").onClick();
  const action = view.copyButton();
  assert.equal(action.disabled, false);
  assert.match(action.title, /四项备注.*剧情线.*引用.*不复制连线和历史/);
  assert.equal(view.render().find(item => item.props.id === action["aria-describedby"]).props.children, action.title);
  action.onClick({ detail: 1 });
  action.onClick({ detail: 1 });
  assert.equal(view.writes.length, 1);
  const request = view.writes[0];
  assert.equal(request.path, "/api/novels/" + encodeURIComponent(source.novel_id) + "/plot-nodes/" + encodeURIComponent(source.id) + "/duplicate");
  assert.equal(request.method, "POST");
  assert.equal(request.headers["Content-Type"], "application/json");
  assert.deepEqual(JSON.parse(request.body), { revision: source.revision });
  assert.equal(view.copyButton().disabled, true);
  assert.ok(view.checks().every(item => item.disabled));
  assert.equal(view.filter().disabled, true);
  posting.release(created());
  await flush();
  assert.equal(view.copyButton()["aria-busy"], true);
  assert.equal(view.active(), source.id);
  assert.deepEqual(view.messages, []);
  action.onClick({ detail: 1 });
  reload.release(expanded);
  await flush();
  history.release([{ id: "v7", revision: 7, title: "源节点的历史" }]);
  await flush();
  assert.equal(view.active(), copy.id);
  assert.equal(view.filter().value, "悬疑线");
  assert.deepEqual(view.checks().map(item => item.checked), [true, true]);
  assert.equal(view.find("保存剧情线归属").disabled, true);
  const text = words(view.render()[0]);
  assert.match(text, /2 \/ 3 个节点 · 0 \/ 0 条连线/);
  assert.match(text, /主线.*2 节点.*悬疑线.*2 节点/);
  assert.match(text, /船长/);
  assert.doesNotMatch(text, /源节点的历史|正在载入历史记录/);
  assert.equal(view.render().find(item => item.type === "notes").key, copy.id);
  for (const suffix of ["", "/analysis", "/consistency", "/evaluation"]) {
    assert.equal(view.reads.filter(path => path === "/novels/" + encodeURIComponent(source.novel_id) + "/plot-graph" + suffix).length, 2);
  }
  assert.match(view.messages[0], /已复制.*副本/);
  assert.equal(view.copyButton().disabled, false);
  view.copyButton().onClick({ detail: 2 });
  action.onClick({ detail: 1 });
  assert.equal(view.writes.length, 1);
});

test("节点草稿中隐藏入口，剧情线或连线草稿及未保存勾选阻止复制，还原后解锁", async () => {
  const view = await board([]);
  view.find("编辑节点").onClick();
  assert.equal(view.copyButton(), undefined);
  view.find("关闭节点编辑").onClick();
  for (const label of ["新增剧情线", "添加连线"]) {
    view.find(label).onClick();
    assert.equal(view.copyButton().disabled, true);
    view.copyButton().onClick({ detail: 1 });
    view.find("取消编辑").onClick();
  }
  view.checks()[0].onChange();
  assert.equal(view.copyButton().disabled, true);
  assert.match(view.copyButton().title, /勾选/);
  view.copyButton().onClick({ detail: 1 });
  assert.deepEqual(view.checks().map(item => item.checked), [false, true]);
  view.checks()[0].onChange();
  assert.equal(view.copyButton().disabled, false);
  assert.deepEqual(view.writes, []);
});

test("409 不自动重发；刷新保留当前剧情线，用户再次复制只用新版本", async () => {
  const latest = { ...source, revision: 12, title: "最新标题" };
  const view = await board([new Response(null, { status: 409 }), Response.json({ detail: "引用失效" }, { status: 422 })],
    [{ ...graph, nodes: [other, latest] }]);
  view.filter().onValueChange("主线");
  view.copyButton().onClick({ detail: 0 });
  await flush();
  assert.equal(view.writes.length, 1);
  assert.match(view.messages[0], /版本.*未复制.*已刷新/);
  assert.equal(view.active(), source.id);
  assert.equal(view.filter().value, "主线");
  assert.match(words(view.render()[0]), /最新标题/);
  view.copyButton().onClick({ detail: 0 });
  await flush();
  assert.deepEqual(JSON.parse(view.writes[1].body), { revision: 12 });
  assert.equal(view.messages[1], "引用失效");
  assert.equal(view.copyButton().disabled, false);
  assert.equal(view.active(), source.id);
});

test("201 后刷新失败不会误报复制失败，重新载入只读并定位本次副本", async () => {
  const reload = deferred();
  const view = await board([created()], [reload.promise, expanded]);
  view.filter().onValueChange("主线");
  view.copyButton().onClick({ detail: 1 });
  await flush();
  reload.fail(new Error("暂不可读"));
  await flush();
  assert.match(view.messages[0], /已复制.*刷新失败.*无需再次复制/);
  view.find("重新载入").onClick();
  await flush();
  assert.equal(view.active(), copy.id);
  assert.equal(view.filter().value, "主线");
  assert.equal(view.writes.length, 1);
});

test("201 后第一次读到旧图时不选错节点，允许只读重载找到副本", async () => {
  const view = await board([created()], [graph, expanded]);
  view.copyButton().onClick({ detail: 1 });
  await flush();
  assert.match(words(view.render()[0]), /暂未读到新副本/);
  assert.equal(view.copyButton(), undefined);
  view.find("重新载入").onClick();
  await flush();
  assert.equal(view.active(), copy.id);
  assert.equal(view.writes.length, 1);
});

test("409 后无法刷新时保留筛选并禁止再次复制，直到读到最新版本", async () => {
  const reload = deferred();
  const latest = { ...graph, nodes: [{ ...source, title: "新版本", revision: 9 }, other] };
  const view = await board([new Response(null, { status: 409 })], [reload.promise, latest]);
  view.filter().onValueChange("悬疑线");
  view.copyButton().onClick({ detail: 1 });
  await flush();
  reload.fail(new Error("暂不可读"));
  await flush();
  assert.match(view.messages[0], /版本.*未复制.*重新载入/);
  assert.equal(view.copyButton().disabled, true);
  view.find("重新载入").onClick();
  await flush();
  assert.equal(view.filter().value, "悬疑线");
  assert.match(words(view.render()[0]), /新版本/);
  assert.equal(view.copyButton().disabled, false);
  assert.equal(view.writes.length, 1);
});

test("无法核对回执时只刷新，不冒领已有节点，不触发第二次写入", async () => {
  for (const response of [Response.json(other, { status: 201 }), new Response("not JSON", { status: 201 }), Response.json(copy)]) {
    const view = await board([response], [graph]);
    view.copyButton().onClick({ detail: 1 });
    await flush();
    assert.equal(view.active(), source.id);
    assert.equal(view.writes.length, 1);
    assert.match(view.messages[0], /核对剧情图/);
    assert.equal(view.reads.filter(path => path.endsWith("/plot-graph")).length, 2);
  }
});

test("切书卸载使复制和后续刷新失效，即使请求忽略中止也不回写或通知", async () => {
  for (const stage of ["POST", "refresh"]) {
    const pending = deferred();
    const view = await board([stage === "POST" ? pending.promise : created()], [pending.promise]);
    view.copyButton().onClick({ detail: 1 });
    await flush();
    const reads = view.reads.length;
    view.unmount();
    assert.equal(view.writes[0].signal.aborted, true);
    pending.release(stage === "POST" ? created() : expanded);
    await flush();
    assert.equal(view.reads.length, reads);
    assert.deepEqual(view.messages, []);
    assert.equal(view.active(), source.id);
    assert.doesNotMatch(words(view.render()[0]), /归航（副本）/);
  }
});
