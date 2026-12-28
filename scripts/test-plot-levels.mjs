import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import { setImmediate as flush } from "node:timers/promises";
import * as select from "@ui-sdk/react/select";
import * as icons from "lucide-react";
import React from "react";
import * as jsxRuntime from "react/jsx-runtime";
import { renderToStaticMarkup } from "react-dom/server";
import ts from "typescript";

async function compile(fileName) {
  const source = await readFile(new URL("../src/" + fileName, import.meta.url), "utf8");
  const compiled = ts.transpileModule(source, {
    fileName, reportDiagnostics: true,
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX },
  });
  assert.deepEqual(compiled.diagnostics, []);
  const run = new Function("require", "exports", "fetch", compiled.outputText);
  return (dependencies = {}, request = () => assert.fail("意外请求")) => {
    const modules = { react: React, "react/jsx-runtime": jsxRuntime, "lucide-react": icons, ...dependencies };
    const exports = {};
    run(name => {
      assert.ok(Object.hasOwn(modules, name), name);
      return modules[name];
    }, exports, request);
    return exports;
  };
}

const library = await compile("lib/plot-levels.ts");
const components = await compile("components/plot-levels.tsx");
const workspace = await compile("components/plot-graph-workspace.tsx");
const viewport = (await compile("lib/plot-graph-viewport.ts"))();
const layout = (await compile("lib/plot-graph-layout.ts"))();
const copy = (await compile("lib/plot-node-copy.ts"))();
const notes = (await compile("lib/plot-node-notes.ts"))();
const operations = (await compile("lib/plot-graph-history.ts"))({ "./plot-node-notes": notes });
const edgeOperations = (await compile("lib/plot-edge-operations.ts"))({ "./plot-graph-history": operations });
const lineHistory = (await compile("lib/plot-line-history.ts"))({ "./plot-edge-operations": edgeOperations });
const lineOperations = (await compile("lib/plot-line-operations.ts"))({ "./plot-edge-operations": edgeOperations, "./plot-line-history": lineHistory });
const lineVersions = (await compile("lib/plot-line-versions.ts"))({ "./plot-line-history": lineHistory, "./plot-line-operations": lineOperations });
const nodeOperations = (await compile("lib/plot-node-operations.ts"))({ "./plot-graph-history": operations, "./plot-edge-operations": edgeOperations });
const foreshadowingLinks = (await compile("lib/foreshadowing-links.ts"))();
const glass = (await compile("components/liquid-glass/glass-select.tsx"))({
  "@ui-sdk/react/select": select,
  "./glass-popup": { useGlassPopup: () => ({}), GlassPopupAnchor: () => null, GlassPopupSurface: () => null },
});
const base = library();
const { defaultPlotLevels, movePlotLevel, plotLevelProblem, samePlotLevels } = base;
const dependencies = {
  "@/lib/plot-levels": base,
  "@/components/liquid-glass/glass-select": glass,
  "@/components/liquid-glass/glass-dialog": {
    GlassDialog: "dialog", GlassDialogTitle: "h2", GlassDialogContent: "section", GlassDialogTrigger: "div",
    GlassDialogDescription: "p", GlassDialogClose: "button",
  },
  "./plot-levels.css": {},
};
const views = components(dependencies);
const snapshot = (revision = 0, levels = defaultPlotLevels(), novelId = "book") => ({ novel_id: novelId, revision, levels });
const changed = (patch, levels = defaultPlotLevels()) => [{ ...levels[0], ...patch }, ...levels.slice(1)];
const signal = new AbortController().signal;

test("默认五级为独立草稿，升降只移动整项，边界不循环，不按代码重新排序", () => {
  const levels = defaultPlotLevels();
  assert.deepEqual(levels.map(item => [item.code, item.name, item.style]), [
    ["S", "决定全书走向", "plain"], ["A", "重大转折", "plain"], ["B", "重要剧情", "plain"],
    ["C", "普通剧情", "plain"], ["D", "补充内容", "plain"],
  ]);
  levels[1].style = "outline";
  assert.equal(defaultPlotLevels()[1].style, "plain");
  const next = movePlotLevel(Object.freeze(levels), "A", -1);
  assert.equal(next[0], levels[1]);
  assert.equal(samePlotLevels(levels, next), false);
  assert.ok(samePlotLevels(levels, movePlotLevel(next, "A", 1)));
  assert.equal(movePlotLevel(next, "A", -1), next);
  assert.equal(movePlotLevel(next, "D", 1), next);
  assert.equal(movePlotLevel(next, "Z", 1), next);
});

test("严格拒绝缺级、重复代码、未知样式、控制字符和超长名称；长度按去空格后的码点数", () => {
  const levels = defaultPlotLevels();
  for (const invalid of [[], levels.slice(1), [...levels, levels[0]], changed({ code: "A" }), changed({ code: "s" }),
    changed({ style: "red" }), [null, ...levels.slice(1)]]) assert.ok(plotLevelProblem(invalid));
  for (const name of ["", "　 ", "甲\0乙", "\t甲", "乙\n", "甲\u0085", "\u007f", "\ud800", null, "🌒".repeat(17)]) {
    assert.deepEqual(plotLevelProblem(changed({ name })).codes, ["S"]);
  }
  assert.equal(plotLevelProblem(changed({ name: "　" + "🌒".repeat(16) + "  " })), null);
  assert.ok(samePlotLevels(levels, changed({ name: "　决定全书走向  " })));
});

test("名称按 Unicode 大小写折叠判重，保留不同的点号、重音与全角字符", () => {
  const pair = (first, second) => {
    const levels = defaultPlotLevels();
    levels[0].name = first;
    levels[1].name = second;
    return plotLevelProblem(levels);
  };
  for (const [first, second] of [[" Note ", "NOTE"], ["Straße", "STRASSE"], ["ẞ", "ss"], ["ΟΣ", "ος"],
    ["ﬃ", "FFI"], ["Ꭰ", "ꭰ"], ["İ", "i\u0307"]]) assert.deepEqual(pair(first, second).codes, ["S", "A"]);
  for (const [first, second] of [["ı", "I"], ["İ", "i"], ["é", "e"], ["Ａ", "a"]]) assert.equal(pair(first, second), null);
});

test("读写按作品编码路径，仅提交 revision 与有序代码、去空格名称和样式", async () => {
  const novelId = "北/岸 ?";
  const calls = [];
  const draft = changed({ name: "  海风　", style: "tinted", note: "本地备注" }, movePlotLevel(defaultPlotLevels(), "A", -1));
  const expected = changed({ name: "海风", style: "tinted" }, movePlotLevel(defaultPlotLevels(), "A", -1));
  const { requestPlotLevels } = library({}, async (path, options) => {
    calls.push({ path, ...options });
    return Response.json(snapshot(calls.length - 1, calls.length === 1 ? defaultPlotLevels() : expected, novelId));
  });
  assert.equal((await requestPlotLevels(novelId, signal)).revision, 0);
  const result = await requestPlotLevels(novelId, signal, { novel_id: "other", revision: 0, levels: draft });
  assert.deepEqual(result, snapshot(1, expected, novelId));
  assert.equal(draft[0].name, "  海风　");
  assert.deepEqual(calls.map(call => call.method), ["GET", "PUT"]);
  assert.equal(calls[0].body, undefined);
  for (const call of calls) {
    assert.equal(call.path, "/api/novels/" + encodeURIComponent(novelId) + "/plot-levels");
    assert.equal(call.signal, signal);
    assert.equal(call.cache, "no-store");
  }
  assert.deepEqual(JSON.parse(calls[1].body), { revision: 0, levels: expected });
});

test("拒绝串书、非法版本、损坏的配置和与提交内容不一致的回执", async () => {
  for (const novelId of ["", " ", ".", "..", "书\0"]) await assert.rejects(base.requestPlotLevels(novelId, signal), /作品/);
  for (const revision of [-1, "0", 1.5, Number.MAX_SAFE_INTEGER + 1]) {
    await assert.rejects(base.requestPlotLevels("book", signal, { revision, levels: defaultPlotLevels() }), /版本/);
  }
  await assert.rejects(base.requestPlotLevels("book", signal, { revision: 1, levels: changed({ code: "B" }) }), /各出现一次/);
  for (const result of [null, snapshot(0, undefined, "other"), snapshot("1"), snapshot(-1), snapshot(1, []),
    snapshot(2, changed({ name: "重大转折" })), snapshot(0, changed({ style: "outline" }))]) {
    await assert.rejects(library({}, async () => Response.json(result)).requestPlotLevels("book", signal));
  }
  const draft = changed({ name: "归航" });
  for (const result of [snapshot(1, draft), snapshot(3, draft), snapshot(2), snapshot(2, draft, "other")]) {
    const { requestPlotLevels } = library({}, async () => Response.json(result));
    await assert.rejects(requestPlotLevels("book", signal, { revision: 1, levels: draft }));
  }
});

test("真实 GlassSelect 的收起值可读、选项按作者顺序且只回传代码；徽标安全显示长名称", () => {
  const name = "<终章>" + "海".repeat(12);
  const levels = changed({ name, style: "outline" }, movePlotLevel(defaultPlotLevels(), "A", -1));
  const choices = [];
  const props = { code: "A", levels, onChange: value => choices.push(value) };
  const markup = renderToStaticMarkup(React.createElement(views.PlotLevelSelect, props));
  assert.match(markup, /data-style="outline"/);
  assert.match(markup, /data-slot="select-value"[^>]*>A · &lt;终章&gt;海{12}</);
  const control = views.PlotLevelSelect(props).props.children.props;
  assert.deepEqual(control.options.map(option => option.value), ["A", "S", "B", "C", "D"]);
  assert.equal(control.options[0].label.props["data-style"], "outline");
  for (const value of [null, name, "Z", "B"]) control.onValueChange(value);
  assert.deepEqual(choices, ["B"]);
  const badge = renderToStaticMarkup(React.createElement(views.PlotLevelBadge, props));
  assert.match(badge, /title="A 级 · &lt;终章&gt;海{12}"/);
  assert.doesNotMatch(badge, /<终章>/);
  const fallback = renderToStaticMarkup(React.createElement(views.PlotLevelBadge, { code: "A" }));
  assert.doesNotMatch(fallback, /终章|重大转折/);
});

function elements(value) {
  if (Array.isArray(value)) return value.flatMap(elements);
  return React.isValidElement(value) ? [value, ...elements(value.props.children)] : [];
}

function words(value) {
  if (Array.isArray(value)) return value.map(words).join("");
  return React.isValidElement(value) ? words(value.props.children) : String(value ?? "");
}

function mount(create) {
  let index = 0;
  const state = [];
  const effects = [];
  function useState(initial) {
    const slot = index++;
    if (slot === state.length) state.push(typeof initial === "function" ? initial() : initial);
    return [state[slot], next => { state[slot] = typeof next === "function" ? next(state[slot]) : next; }];
  }
  const component = create({
    useState, useRef: initial => useState({ current: initial })[0], useId: () => "problem",
    useCallback: callback => callback, useMemo: callback => callback(), useEffect: effect => effects.push(effect),
  });
  function render() {
    index = 0;
    effects.length = 0;
    return component();
  }
  render();
  const dispose = effects.map(effect => effect());
  function find(label) {
    const control = elements(render()).find(({ type, props }) => props["aria-label"] === label ||
      (type === "button" && words(props.children) === label) || (type === glass.GlassSelect && words(props.label) === label));
    assert.ok(control, label);
    return control.props;
  }
  return { find, render, unmount: () => dispose.forEach(cleanup => cleanup?.()) };
}

function settings(...responses) {
  const calls = [];
  let saved = null;
  const client = library({}, async (path, options) => {
    calls.push({ path, ...options });
    const next = responses.shift();
    assert.ok(next, options.method);
    return next;
  });
  const editor = mount(react => {
    const { PlotLevelSettings } = components({ ...dependencies, react, "@/lib/plot-levels": client });
    return () => PlotLevelSettings({ novelId: "book", saved, onSaved: next => { saved = next; } });
  });
  return { ...editor, calls, saved: () => saved };
}

test("改名、选样式和键盘按钮调序不写入；恢复默认也必须显式保存且不能重复提交", async () => {
  const original = snapshot(4, changed({ name: "结尾", style: "outline" }));
  const editor = settings(Response.json(original), Response.json(snapshot(5)));
  await flush();
  assert.equal(editor.find("保存等级").disabled, true);
  assert.equal(editor.find("上移 S 级")["aria-disabled"], true);
  assert.equal(editor.find("下移 D 级")["aria-disabled"], true);
  editor.find("S 级名称").onChange({ target: { value: "重大转折" } });
  assert.equal(editor.find("S 级名称")["aria-invalid"], true);
  assert.equal(editor.find("A 级名称")["aria-describedby"], "problem");
  assert.equal(editor.find("保存等级").disabled, true);
  editor.find("S 级名称").onChange({ target: { value: "伏线" } });
  editor.find("S 级样式").onValueChange("tinted");
  editor.find("下移 S 级").onClick();
  assert.equal(editor.find("S 级样式").value, "tinted");
  assert.match(words(editor.render()), /优先级：A、S、B、C、D/);
  assert.deepEqual(editor.saved(), original);
  editor.find("撤销修改").onClick();
  assert.equal(editor.find("S 级名称").value, "结尾");
  editor.find("恢复默认").onClick();
  assert.equal(editor.find("S 级名称").value, "决定全书走向");
  assert.equal(editor.find("S 级样式").value, "plain");
  assert.equal(editor.calls.length, 1);
  const save = editor.find("保存等级");
  assert.equal(save.disabled, false);
  save.onClick();
  save.onClick();
  assert.equal(editor.find("S 级名称").disabled, true);
  await flush();
  assert.deepEqual(editor.calls.map(call => call.method), ["GET", "PUT"]);
  assert.deepEqual(JSON.parse(editor.calls[1].body), { revision: 4, levels: defaultPlotLevels() });
  assert.deepEqual(editor.saved(), snapshot(5));
  assert.equal(editor.find("保存等级").disabled, true);
});

test("409 后核对新版失败也保留草稿，不允许静默覆盖；显式保留后再提交新版修订号", async () => {
  const latest = snapshot(2, changed({ name: "其他窗口" }));
  const local = changed({ name: "我的改名", style: "tinted" });
  const editor = settings(Response.json(snapshot()), new Response(null, { status: 409 }), Response.json(snapshot()),
    Response.json(latest), Response.json(snapshot(3, local)));
  await flush();
  editor.find("S 级名称").onChange({ target: { value: "  我的改名　" } });
  editor.find("S 级样式").onValueChange("tinted");
  editor.find("保存等级").onClick();
  await flush();
  assert.match(words(editor.render()), /保存冲突.*尚未读到新版/);
  assert.equal(editor.find("保存等级").disabled, true);
  assert.equal(editor.find("S 级名称").value, "  我的改名　");
  editor.find("重新读取等级").onClick();
  await flush();
  assert.deepEqual(editor.saved(), latest);
  assert.match(words(editor.render()), /其他窗口/);
  assert.equal(editor.find("保存等级").disabled, true);
  editor.find("保留草稿，继续编辑").onClick();
  assert.deepEqual(editor.calls.map(call => call.method), ["GET", "PUT", "GET", "GET"]);
  assert.equal(editor.find("S 级样式").value, "tinted");
  assert.equal(editor.find("保存等级").disabled, false);
  editor.find("保存等级").onClick();
  await flush();
  assert.deepEqual(JSON.parse(editor.calls[4].body), { revision: 2, levels: local });
  assert.deepEqual(editor.saved(), snapshot(3, local));
});

test("读写失败可重试，只有明确放弃才采用冲突新版，不额外写入", async () => {
  const latest = snapshot(1, changed({ name: "远端" }));
  const editor = settings(Response.json(snapshot(4, undefined, "other")), Response.json(snapshot()),
    Response.json({ detail: "服务忙" }, { status: 503 }), new Response(null, { status: 409 }), Response.json(latest));
  await flush();
  assert.equal(editor.saved(), null);
  editor.find("重新读取等级").onClick();
  await flush();
  editor.find("S 级名称").onChange({ target: { value: "本地" } });
  editor.find("保存等级").onClick();
  await flush();
  assert.match(words(editor.render()), /服务忙.*草稿已保留/);
  assert.equal(editor.find("S 级名称").value, "本地");
  editor.find("保存等级").onClick();
  await flush();
  assert.equal(editor.find("S 级名称").value, "本地");
  editor.find("放弃草稿，采用新版").onClick();
  assert.equal(editor.find("S 级名称").value, "远端");
  assert.equal(editor.find("保存等级").disabled, true);
  assert.deepEqual(editor.calls.map(call => call.method), ["GET", "GET", "PUT", "PUT", "GET"]);
});

test("切书卸载后中断读取和保存，即使旧请求迟到也不应用回执", async () => {
  const reading = settings(Response.json(snapshot()));
  reading.unmount();
  await flush();
  assert.ok(reading.calls[0].signal.aborted);
  assert.equal(reading.saved(), null);
  const writing = settings(Response.json(snapshot()), Response.json(snapshot(1, changed({ name: "甲书" }))));
  await flush();
  writing.find("S 级名称").onChange({ target: { value: "甲书" } });
  writing.find("保存等级").onClick();
  writing.unmount();
  await flush();
  assert.ok(writing.calls[1].signal.aborted);
  assert.deepEqual(writing.saved(), snapshot());
});

test("剧情图和检查器仅显示同书配置，换等级不重置节点草稿，保存节点只提交稳定代码", async () => {
  const node = { id: "node", novel_id: "book", kind: "冲突", title: "旧标题", summary: "原文", level: "A", status: "草稿",
    position: { x: 42, y: 33 }, references: [], plot_lines: [], revision: 8 };
  const writes = [], messages = [];
  let stored = node;
  async function api(path, options) {
    if (options) {
      const body = JSON.parse(options.body);
      writes.push({ path, method: options.method, body });
      stored = { ...stored, ...body, revision: stored.revision + 1 };
      return stored;
    }
    if (path.endsWith("/plot-graph")) return { novel_id: "book", nodes: [stored], edges: [], plot_lines: [] };
    if (path.endsWith("/analysis")) return { unreachable_node_ids: [], cycle_node_ids: [], conditional_edges_without_text: [], invalid_condition_edge_ids: [] };
    return [];
  }
  const board = mount(react => {
    const { PlotGraphWorkspace } = workspace({
      ...dependencies, react, "@/lib/api": { api }, "@/lib/plot-graph-layout": layout, "@/lib/plot-graph-viewport": viewport, "./plot-graph-viewport.css": {}, "@/lib/plot-graph-export": {},
      "@/lib/foreshadowing-links": foreshadowingLinks, "@/lib/plot-node-copy": copy, "@/lib/plot-graph-history": operations, "@/lib/plot-edge-operations": edgeOperations, "@/lib/plot-node-operations": nodeOperations, "@/lib/plot-line-history": lineHistory, "@/lib/plot-line-operations": lineOperations, "@/lib/plot-line-versions": lineVersions,
      "@/lib/plot-node-notes": notes, "@/components/plot-node-notes": { PlotNodeNotesPanel: "details" },
      "@/components/plot-levels": views, "@/components/create-button": { CreateButton: "button" },
    });
    return () => PlotGraphWorkspace({ novelId: "book", onNotify: message => messages.push(message) });
  });
  await flush();
  const parts = type => elements(board.render()).filter(item => item.type === type);
  const settingsView = parts(views.PlotLevelSettings)[0];
  assert.equal(settingsView.key, "book");
  const levels = changed({ name: "第一转折", style: "outline" }, movePlotLevel(defaultPlotLevels(), "A", -1));
  settingsView.props.onSaved(snapshot(2, levels, "other"));
  assert.ok(parts(views.PlotLevelBadge).every(item => !item.props.levels));
  settingsView.props.onSaved(snapshot(2, levels));
  assert.deepEqual(parts(views.PlotLevelBadge).map(item => item.props), [{ code: "A", levels }, { code: "A", levels }]);
  board.find("编辑节点").onClick();
  parts("input").find(item => item.props.value === "旧标题").props.onChange({ target: { value: "作者草稿" } });
  settingsView.props.onSaved(snapshot(3));
  const control = parts(views.PlotLevelSelect)[0];
  assert.equal(control.props.code, "A");
  assert.deepEqual(control.props.levels, defaultPlotLevels());
  assert.equal(writes.length, 0);
  control.props.onChange("B");
  board.find("保存节点").onClick();
  await flush();
  assert.deepEqual(writes, [{ path: "/plot-nodes/node", method: "PUT", body: {
    title: "作者草稿", kind: "冲突", summary: "原文", level: "B", status: "草稿", position: node.position, references: [], revision: 8,
    author_notes: "", agent_notes: "", plot_logic: "", creative_intent: "",
  } }]);
  assert.deepEqual(messages, ["剧情节点已更新。"]);
});
