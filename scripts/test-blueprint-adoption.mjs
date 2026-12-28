import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import React from "react";
import * as jsxRuntime from "react/jsx-runtime";
import { renderToStaticMarkup } from "react-dom/server";
import ts from "typescript";

async function compile(fileName, dependencies = {}) {
  const source = await readFile(new URL("../src/" + fileName, import.meta.url), "utf8");
  const result = ts.transpileModule(source, {
    fileName, reportDiagnostics: true,
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX },
  });
  assert.deepEqual(result.diagnostics, []);
  const exports = {};
  new Function("require", "exports", result.outputText)(name => dependencies[name], exports);
  return exports;
}

const library = await compile("lib/blueprint-adoption.ts");
const {
  ADOPTION_LIMIT, AdoptionConflict, adoptionConfirmation, adoptionPath, checkAdoptionPreview, checkAdoptionResult,
  prepareAdoption, readAdoption,
} = library;
const { BlueprintAdoption, AdoptionChoices } = await compile("components/blueprint-adoption.tsx", {
  react: React, "react/jsx-runtime": jsxRuntime, "@/lib/blueprint-adoption": library,
  "lucide-react": { BookCheck: () => null, ChevronDown: () => null, RefreshCw: () => null },
  "@/components/liquid-glass/glass-button": {
    GlassButton: ({ children, disabled }) => React.createElement("button", { disabled }, children),
  },
  "./blueprint-adoption.css": {},
});

function sample() {
  const fields = {
    身份: "学徒", 职业: "领航员", 核心目标: "返乡", 恐惧: "深海", 人物弧光: "学会信任", 荣格八维: "偏向直觉", 大五人格: "开放",
  };
  const items = [
    { key: "world-2", stage: "world", kind: "地点", name: "潮港", content: "  港口\r\n\n<灯塔>  ", fields: {}, blocked: null },
    { key: "characters-1", stage: "characters", kind: "角色", name: "林舟", fields, blocked: null,
      content: Object.entries(fields).map(([label, value]) => label + "：" + value).join("\n") },
    { key: "plot-1", stage: "plot", kind: "支线", name: "归途", content: "越过海峡", fields: {}, blocked: "已有同名剧情线。" },
  ];
  const modules = Object.fromEntries(items.map(item => [item.stage, "## " + item.kind + "｜" + item.name + "\n" + item.content]));
  const source = { novel_id: "book/甲", id: "plan?#", revision: 9, published: { revision: 5, modules } };
  Object.defineProperty(source, "modules", { get() { throw new Error("不能读取新草稿"); } });
  const version = { novel_id: source.novel_id, blueprint_id: source.id, revision: 9, published_revision: 5 };
  const preview = { ...version, items, warnings: ["简介已跳过。"] };
  const change = { kind: "adoption", preview, keys: ["characters-1", "world-2"] };
  const created = items.slice(0, 2).map(({ key, name, kind }, index) => ({ key, name, kind, id: "entry-" + index }));
  return { source, preview, change, result: { ...version, created } };
}

function addRelation({ source, preview }, key, fields, blocked = null, separator = "｜") {
  const content = Object.entries(fields).map(([label, value]) => label + "：" + value).join("\n");
  source.published.modules.characters += "\n\n## 人物关系" + separator + "师徒\n" + content;
  const item = {
    key, stage: "characters", kind: "人物关系", name: "师徒", content, blocked,
    fields: { 关系强度: "50", 是否公开: "否", ...fields },
  };
  preview.items.push(item);
  return item;
}

function addMap({ source, preview }, blocked = null) {
  const content = "区域：北岸\n地点：渡口｜渡船停靠｜绑定地点：潮港\n地点：灯塔";
  source.published.modules.world += "\n## 地图｜海湾\n" + content;
  const item = { key: "map-" + "a".repeat(64), stage: "world", kind: "地图", name: "海湾", content, blocked,
    fields: { 区域数: "1", 地点数: "2", 绑定数: "1" } };
  preview.items.push(item);
  return item;
}

function addNode({ source, preview }, lines, blocked = null) {
  const fields = { 节点类型: "转折", 等级: "A", 说明: "灯塔熄灭，船队失去航向。" };
  if (lines !== undefined) fields.剧情线 = lines;
  const content = Object.entries(fields).map(([label, value]) => label + "：" + value).join("\n");
  source.published.modules.plot += "\n## 剧情节点｜灯塔熄灭\n" + content;
  const item = { key: "node-" + "b".repeat(64), stage: "plot", kind: "剧情节点", name: "灯塔熄灭", content, blocked, fields };
  preview.items.push(item);
  return item;
}

function addEdge({ source, preview }, type = "条件", blocked = null) {
  const fields = { 起点: "灯塔熄灭", 终点: "探索航道" };
  if (type === "条件") fields.条件说明 = "船队选择沿岸前进";
  const content = Object.entries(fields).map(([label, value]) => label + "：" + value).join("\n");
  source.published.modules.plot += "\n## 剧情连线｜" + type + "\n" + content;
  const item = { key: "edge-" + "d".repeat(64), stage: "plot", kind: "剧情连线", name: type, content, blocked, fields };
  preview.items.push(item);
  return item;
}

function addPlotRecord({ source, preview }, key, kind, name, fields, blocked = null) {
  const content = Object.entries(fields).map(([label, value]) => label + "：" + value).join("\n");
  source.published.modules.plot += "\n## " + kind + "｜" + name + "\n" + content;
  const item = { key, stage: "plot", kind, name, content, blocked, fields };
  preview.items.push(item);
  return item;
}

function renderChoices(preview, locked = false) {
  return renderToStaticMarkup(React.createElement(AdoptionChoices, {
    preview, locked, onRequest: () => assert.fail("no automatic writes"),
  }));
}

test("GET uses encoded book and blueprint IDs and shows only untouched published text", async context => {
  const { source, preview } = sample();
  const { signal } = new AbortController();
  const request = context.mock.method(globalThis, "fetch", async () => Response.json(preview));
  const result = await readAdoption(source, signal);
  assert.deepEqual(request.mock.calls[0].arguments, ["/api/novels/book%2F%E7%94%B2/blueprints/plan%3F%23/adoption", { cache: "no-store", signal }]);
  assert.deepEqual(result, preview);
  for (const invalid of [null, "", " ", ".", "..", "bad\0id"]) {
    assert.throws(() => adoptionPath({ ...source, id: invalid }));
    assert.throws(() => adoptionPath({ ...source, novel_id: invalid }));
  }
});

test("no publication is a valid empty preview, never a writable or visible panel", () => {
  const { source, preview, change } = sample();
  source.published = null;
  preview.published_revision = null;
  assert.throws(() => checkAdoptionPreview(preview, source));
  preview.items = [];
  assert.equal(checkAdoptionPreview(preview, source), preview);
  assert.throws(() => prepareAdoption(source, change, true));
  assert.equal(renderToStaticMarkup(React.createElement(BlueprintAdoption, { item: source })), "");
});

test("preview, confirmation and receipt verify both owners and safe, exact revision pairs", () => {
  const { source, preview, change, result } = sample();
  for (const mismatch of [
    { novel_id: "other" }, { blueprint_id: "other" }, { revision: 10 }, { published_revision: 6 }, { published_revision: null },
    ...[undefined, "9", 0, -1, 1.1, NaN, 2 ** 53].flatMap(value => [{ revision: value }, { published_revision: value }]),
  ]) {
    const stale = { ...preview, ...mismatch };
    assert.throws(() => checkAdoptionPreview(stale, source));
    assert.throws(() => prepareAdoption(source, { ...change, preview: stale }, true));
    assert.throws(() => checkAdoptionResult({ ...result, ...mismatch }, source, change));
  }
  assert.throws(() => checkAdoptionPreview(preview, { ...source, revision: 10 }), AdoptionConflict);
  assert.throws(() => checkAdoptionPreview(preview, { ...source, published: { ...source.published, revision: 8 } }), AdoptionConflict);
  assert.throws(() => checkAdoptionPreview({ ...preview, published_revision: 10 }, { ...source, published: { ...source.published, revision: 10 } }));
});

test("malformed lists, repeated keys, invalid fields, kinds and unpublished stages cannot be adopted", () => {
  const { source, preview } = sample();
  const [first] = preview.items;
  for (const invalid of [null, { items: null }, { items: [null] }, { items: [first, first] }, { warnings: {} }, { warnings: [3] }]) {
    assert.throws(() => checkAdoptionPreview(invalid && { ...preview, ...invalid }, source));
  }
  for (const invalid of [
    { key: " " }, { key: "bad\0id" }, { key: 3 }, { stage: "concept" }, { stage: "constructor" }, { stage: ["world"] },
    { kind: "主线" }, { name: "" }, { content: " " }, { content: "新草稿" }, { fields: null }, { fields: [] }, { fields: { 身份: 3 } },
    { blocked: false }, { blocked: undefined }, { blocked: "" },
  ]) assert.throws(() => checkAdoptionPreview({ ...preview, items: [{ ...first, ...invalid }] }, source));
  delete source.published.modules.world;
  assert.throws(() => checkAdoptionPreview(preview, source));
});

test("POST is explicit, key-only and refuses duplicates, conflicts, empty and forged selections", () => {
  const { source, change } = sample();
  for (const confirmed of [undefined, false, 1, "true"]) assert.throws(() => prepareAdoption(source, change, confirmed));
  for (const keys of [null, [], Array(1), [""], [3], ["unknown"], ["world-2", "world-2"], ["plot-1"], ["world-2", "plot-1"]]) {
    assert.throws(() => prepareAdoption(source, { ...change, keys }, true));
  }
  const request = prepareAdoption(source, change, true);
  assert.deepEqual(request, {
    method: "POST", path: "/novels/book%2F%E7%94%B2/blueprints/plan%3F%23/adoption",
    body: { revision: 9, published_revision: 5, keys: ["characters-1", "world-2"], confirm_create: true },
  });
  assert.notEqual(request.body.keys, change.keys);
  assert.equal(source.revision, 9);
  assert.equal(source.published.revision, 5);
});

test("a preview may exceed the 50-entry POST limit without silently truncating the selection", () => {
  const { source, preview, change } = sample();
  assert.equal(ADOPTION_LIMIT, 50);
  const template = preview.items[0];
  preview.items = Array.from({ length: 51 }, (_, index) => ({ ...template, key: "key:" + index, name: "港" + index }));
  change.keys = preview.items.map(item => item.key);
  assert.throws(() => prepareAdoption(source, change, true));
  change.keys.pop();
  assert.deepEqual(prepareAdoption(source, change, true).body.keys, change.keys);
});

test("receipt must cover every selected key exactly once with matching names, kinds and distinct IDs", () => {
  const { source, change, result } = sample();
  assert.equal(checkAdoptionResult(result, source, change), result);
  const [first, second] = result.created;
  for (const created of [null, [], [first], [null, second], [first, second, first], [first, { ...first, id: "other" }],
    ...[{ key: "plot-1" }, { name: "另一个" }, { kind: "人物线" }, { id: " " }, { id: second.id }].map(patch => [{ ...first, ...patch }, second]),
  ]) assert.throws(() => checkAdoptionResult({ ...result, created }, source, change));
  assert.throws(() => checkAdoptionResult(result, source, { ...change, keys: ["plot-1", "world-2"] }));
});

test("a late preview is discarded even if transport completes after abort; version conflicts are distinguishable", async context => {
  const { source, preview } = sample();
  const controller = new AbortController();
  const request = context.mock.method(globalThis, "fetch", async () => Response.json(preview));
  const pending = readAdoption(source, controller.signal);
  controller.abort();
  await assert.rejects(pending, { name: "AbortError" });
  const { signal } = new AbortController();
  request.mock.mockImplementation(async () => Response.json({ detail: "版本变化" }, { status: 409 }));
  await assert.rejects(readAdoption(source, signal), AdoptionConflict);
  request.mock.mockImplementation(async () => Response.json({ error: { message: "快照损坏" } }, { status: 422 }));
  await assert.rejects(readAdoption(source, signal), /快照损坏/);
});

test("collapsed panel identifies the snapshot, choices are opt-in and blocked entries stay readable", () => {
  const { source, preview, change } = sample();
  const panel = renderToStaticMarkup(React.createElement(BlueprintAdoption, { item: source }));
  assert.match(panel, /逐项建档 · 正式快照 r5/);
  assert.doesNotMatch(panel, /<details[^>]*open|checkbox/);
  const html = renderChoices(preview);
  assert.match(adoptionConfirmation(change).text, /人物 · 角色｜林舟/);
  assert.doesNotMatch(html + adoptionConfirmation(change).text, /只新增当前关系/);
  assert.equal(html.match(/type="checkbox"/g)?.length, 3);
  assert.equal(html.match(/<input[^>]*disabled/g)?.length, 1);
  assert.equal(html.match(/aria-expanded="false"/g)?.length, 3);
  assert.equal(html.match(/<p[^>]*hidden/g)?.length, 3);
  assert.doesNotMatch(html, /checked=|world-2|characters-1|plot-1|textarea|<灯塔>/);
  assert.match(html, /<button[^>]*disabled[^>]*>为所选项建档/);
  assert.ok(html.includes("  港口\r\n\n&lt;灯塔&gt;  "));
  for (const item of preview.items) {
    assert.ok(html.includes(item.name) && html.includes(item.kind));
    for (const [label, value] of Object.entries(item.fields)) assert.ok(html.includes("<dt>" + label + "</dt><dd>" + value + "</dd>"));
  }
  assert.match(html, /不可建档：已有同名剧情线。/);
  assert.match(html, /简介已跳过。/);
  assert.equal(renderChoices(preview, true).match(/<input[^>]*disabled/g)?.length, 3);
  preview.items = preview.items.slice(-1);
  assert.match(renderChoices(preview), /所有条目均无法建档/);
  preview.items = [];
  assert.match(renderChoices(preview), /没有可建档条目/);
  assert.match(renderChoices(preview), /简介已跳过。/);
});

test("map summaries are compact, retain source text and need an explicit key-only confirmation", () => {
  const fixture = sample();
  const { preview, source, change, result } = fixture;
  const item = addMap(fixture);
  const html = renderChoices(checkAdoptionPreview(preview, source));
  const detail = "1 个区域 · 2 个地点 · 1 处绑定";
  assert.ok(html.includes("<strong>海湾</strong><small>" + detail + "</small>"));
  assert.ok(html.includes(item.content));
  assert.doesNotMatch(html, /<dt>区域数|<dt>地点数|<dt>绑定数|checked=|map-aaaa/);
  assert.doesNotMatch(adoptionConfirmation(change).text, /可编辑地图|海湾/);
  change.keys = [item.key];
  const dialog = adoptionConfirmation(change);
  assert.ok(dialog.text.includes("地图｜海湾 · " + detail));
  assert.match(dialog.text, /新建一张可编辑地图，不覆盖原图/);
  assert.doesNotMatch(dialog.text, /渡船停靠|map-aaaa|只新增当前关系/);
  assert.throws(() => prepareAdoption(source, change, false));
  assert.deepEqual(prepareAdoption(source, change, true).body, {
    revision: 9, published_revision: 5, keys: [item.key], confirm_create: true,
  });
  result.created = [{ key: item.key, name: item.name, kind: item.kind, id: "chart" }];
  assert.equal(checkAdoptionResult(result, source, change), result);
  result.created[0].kind = "地点";
  assert.throws(() => checkAdoptionResult(result, source, change));
});

test("maps require three bounded counts, no extra fields and the published world module", () => {
  const fixture = sample();
  const { preview, source } = fixture;
  const item = addMap(fixture);
  const check = patch => checkAdoptionPreview({ ...preview, items: [{ ...item, ...patch }] }, source);
  for (const fields of [{ 区域数: "0", 地点数: "50", 绑定数: "50" }, { 区域数: "1", 地点数: "0", 绑定数: "0" }]) check({ fields });
  for (const fields of [{}, { 区域数: "1", 地点数: "2" }, { ...item.fields, 备注: "未知" },
    { 区域数: "0", 地点数: "0", 绑定数: "0" }, { ...item.fields, 地点数: "50" }, { ...item.fields, 绑定数: "4" },
    ...[0, "-1", "09", "1.5", " 1", "0\n", "", "1e0", "NaN", "一"].map(区域数 => ({ ...item.fields, 区域数 })),
  ]) assert.throws(() => check({ fields }));
  assert.throws(() => check({ kind: "设定" }));
  assert.throws(() => check({ stage: "plot", content: preview.items[2].content }));
});

test("a missing binding blocks the entire map and a refresh requires the new map key", () => {
  const fixture = sample();
  const { preview, source, change } = fixture;
  const item = addMap(fixture, "本书缺少绑定地点，请先建档，再刷新预览。");
  const html = renderChoices(checkAdoptionPreview(preview, source));
  assert.match(html, /先为对应地点建档，再刷新列表勾选地图/);
  assert.match(html, /不可建档：本书缺少绑定地点/);
  assert.equal(html.match(/<input[^>]*disabled/g)?.length, 2);
  change.keys = ["world-2", item.key];
  assert.throws(() => prepareAdoption(source, change, true));
  const replacement = { ...item, blocked: null, key: "map-" + "b".repeat(64) };
  change.preview = { ...preview, items: [preview.items[0], replacement] };
  assert.throws(() => prepareAdoption(source, change, true));
  change.keys = [replacement.key];
  assert.deepEqual(prepareAdoption(source, change, true).body.keys, change.keys);
});

test("plot nodes disclose their type, level and memberships before a key-only submission", () => {
  for (const lines of [undefined, "归途", "归途、失踪之谜"]) {
    const fixture = sample();
    const { preview, change, source, result } = fixture;
    const item = addNode(fixture, lines);
    const html = renderChoices(checkAdoptionPreview(preview, source));
    const detail = "转折 · A 级 · " + (lines || "未归入剧情线");
    assert.ok(html.includes("<strong>灯塔熄灭</strong><small>" + detail + "</small>"));
    assert.ok(html.includes(item.content));
    assert.doesNotMatch(html, /<dt>等级|<dt>节点类型|node-bbbb|checked=/);
    assert.doesNotMatch(adoptionConfirmation(change).text, /节点以草稿/);
    change.keys = [item.key];
    const dialog = adoptionConfirmation(change);
    assert.ok(dialog.text.includes("剧情节点｜灯塔熄灭 · " + detail));
    assert.match(dialog.text, /剧情节点以草稿新建，不自动连线/);
    assert.doesNotMatch(dialog.text, /船队失去航向|node-bbbb/);
    assert.deepEqual(prepareAdoption(source, change, true).body, {
      revision: 9, published_revision: 5, keys: [item.key], confirm_create: true,
    });
    result.created = [{ key: item.key, name: item.name, kind: item.kind, id: "turn" }];
    assert.equal(checkAdoptionResult(result, source, change), result);
    result.created[0].kind = "支线";
    assert.throws(() => checkAdoptionResult(result, source, change));
  }
});

test("invalid plot node fields, misplaced nodes and duplicate or malformed line memberships are refused", () => {
  const fixture = sample();
  const { source, preview } = fixture;
  const item = addNode(fixture, "归途、失踪之谜");
  const check = patch => checkAdoptionPreview({ ...preview, items: [{ ...item, ...patch }] }, source);
  for (const kind of ["开端", "转折", "冲突", "揭示", "高潮", "伏笔", "回收", "结局", "线索", "自定义"]) {
    for (const level of "SABCD") check({ fields: { ...item.fields, 节点类型: kind, 等级: level } });
  }
  for (const label of ["节点类型", "等级", "说明"]) {
    const fields = { ...item.fields };
    delete fields[label];
    assert.throws(() => check({ fields }));
  }
  for (const patch of [{ 等级: "E" }, { 等级: "S级" }, { 节点类型: "主线" }, { 说明: " " }, { 说明: "文".repeat(12001) },
    { 说明: "一\n二" }, { 作者备注: "不可写" }, { 状态: "已完成" },
    ...[" ", "甲、", "甲、甲", "甲，乙", "甲、 乙", "One、ONE", "名".repeat(121), Array.from({ length: 101 }, (_, index) => index).join("、")]
      .map(剧情线 => ({ 剧情线 })),
  ]) assert.throws(() => check({ fields: { ...item.fields, ...patch } }));
  assert.throws(() => check({ name: "名".repeat(161) }));
  assert.throws(() => check({ kind: "支线" }));
  assert.throws(() => check({ stage: "world", content: preview.items[0].content }));
});

test("blocked plot nodes cannot be mixed with lines and refreshed nodes need fresh consent", () => {
  const fixture = sample();
  const { preview, change, source } = fixture;
  const item = addNode(fixture, "归途", "本书缺少剧情线「归途」，请先建档，再刷新预览。");
  preview.items[2].blocked = null;
  const html = renderChoices(checkAdoptionPreview(preview, source));
  assert.match(html, /先建立对应剧情线，再刷新列表勾选节点/);
  assert.match(html, /不可建档：本书缺少剧情线/);
  assert.equal(html.match(/<input[^>]*disabled/g)?.length, 1);
  change.keys = ["plot-1", item.key];
  assert.throws(() => prepareAdoption(source, change, true));
  const current = { ...item, key: "node-" + "c".repeat(64), blocked: null };
  change.preview = { ...preview, items: [current] };
  change.keys = [item.key];
  assert.throws(() => prepareAdoption(source, change, true));
  change.keys = [current.key];
  assert.deepEqual(prepareAdoption(source, change, true).body.keys, change.keys);
});

test("directed plot edges show endpoints and optional text before explicit key-only adoption", () => {
  for (const type of ["普通", "条件", "互斥", "平行", "自定义"]) {
    const fixture = sample();
    const { source, preview, change, result } = fixture;
    const item = addEdge(fixture, type);
    const html = renderChoices(checkAdoptionPreview(preview, source));
    assert.ok(html.includes("<strong>灯塔熄灭 → 探索航道</strong><small>" + type));
    assert.equal(html.includes("<dt>条件说明</dt><dd>船队选择沿岸前进</dd>"), type === "条件");
    assert.doesNotMatch(html, /<dt>起点|<dt>终点|edge-dddd|checked=/);
    assert.doesNotMatch(adoptionConfirmation(change).text, /条件说明/);
    change.keys = [item.key];
    const dialog = adoptionConfirmation(change);
    assert.ok(dialog.text.includes("剧情连线｜灯塔熄灭 → 探索航道 · " + type));
    assert.match(dialog.text, /条件说明只保存文字，不会执行/);
    assert.doesNotMatch(dialog.text, /船队选择沿岸前进|edge-dddd/);
    assert.throws(() => prepareAdoption(source, change, false));
    assert.deepEqual(prepareAdoption(source, change, true).body, {
      revision: 9, published_revision: 5, keys: [item.key], confirm_create: true,
    });
    result.created = [{ key: item.key, name: type, kind: item.kind, id: "route" }];
    assert.equal(checkAdoptionResult(result, source, change), result);
    result.created[0].name = "支线";
    assert.throws(() => checkAdoptionResult(result, source, change));
  }
});

test("plot edge previews reject invalid directions, unsafe expression fields and misplaced sources", () => {
  const fixture = sample();
  const { source, preview } = fixture;
  const item = addEdge(fixture);
  const check = patch => checkAdoptionPreview({ ...preview, items: [{ ...item, ...patch }] }, source);
  for (const fields of [{}, { 起点: "甲" }, { 终点: "乙" }, { 起点: "One", 终点: "ONE" }]) {
    assert.throws(() => check({ fields }));
  }
  for (const patch of [{ 起点: " " }, { 终点: " 甲" }, { 起点: "甲\n乙" }, { 终点: "名".repeat(161) },
    { 条件说明: "" }, { 条件说明: "文".repeat(4001) }, { condition_expression: "{}" }, { 类型: "普通" }]) {
    assert.throws(() => check({ fields: { ...item.fields, ...patch } }));
  }
  assert.throws(() => check({ name: "主线" }));
  assert.throws(() => check({ kind: "剧情节点" }));
  assert.throws(() => check({ stage: "world", content: preview.items[0].content }));
});

test("unavailable edges cannot be submitted with valid entries or by reusing stale keys", () => {
  const fixture = sample();
  const { source, preview, change } = fixture;
  const item = addEdge(fixture, "普通", "本书缺少起点节点，请先建档，再刷新预览。");
  const html = renderChoices(checkAdoptionPreview(preview, source));
  assert.match(html, /不可建档：本书缺少起点节点/);
  assert.equal(html.match(/<input[^>]*disabled/g)?.length, 2);
  change.keys.push(item.key);
  assert.throws(() => prepareAdoption(source, change, true));
  const current = { ...item, key: "edge-" + "a".repeat(64), blocked: null };
  change.preview = { ...preview, items: [current] };
  change.keys = [item.key];
  assert.throws(() => prepareAdoption(source, change, true));
  change.keys = [current.key];
  assert.deepEqual(prepareAdoption(source, change, true).body.keys, change.keys);
});

test("events and ordered timelines show scoped, compact summaries and require explicit approval", () => {
  const fixture = sample();
  const { source, preview, change, result } = fixture;
  addMap(fixture);
  const event = addPlotRecord(fixture, "event-1", "故事事件", "启航", {
    世界时间: "初冬", 顺序: "-3", 说明: "船队离开雾港。", 人物: "林舟、叶舟", 地点: "雾港",
    叙事模式: "闪回", 叙事时间: "第二章", 叙事顺序: "0", 作者时间: "初稿",
  });
  const timeline = addPlotRecord(fixture, "timeline-1", "时间线", "回港", { 类型: "人物", 范围: "叶舟", 事件: "启航、灯灭" });
  const html = renderChoices(checkAdoptionPreview(preview, source));
  assert.match(html, /分批建档顺序与说明/);
  assert.equal(html.match(/先建立相关人物和地点/g)?.length, 1);
  assert.match(html, /启航<\/strong><small>初冬 · 顺序 -3 · 闪回/);
  assert.match(html, /<dt>人物<\/dt><dd>林舟、叶舟/);
  assert.match(html, /回港<\/strong><small>人物 · 叶舟 · 2 个事件/);
  assert.match(html, /<dt>事件顺序<\/dt><dd>启航 → 灯灭/);
  assert.doesNotMatch(adoptionConfirmation(change).text, /按所列顺序/);
  change.keys = [event.key, timeline.key];
  const dialog = adoptionConfirmation(change);
  assert.match(dialog.text, /故事事件｜启航 · 初冬 · 顺序 -3 · 闪回/);
  assert.match(dialog.text, /时间线｜回港 · 人物 · 叶舟 · 2 个事件/);
  assert.doesNotMatch(dialog.text, /初稿|船队离开|可编辑地图|timeline-1/);
  assert.throws(() => prepareAdoption(source, change, false));
  assert.deepEqual(prepareAdoption(source, change, true).body, {
    revision: 9, published_revision: 5, keys: change.keys, confirm_create: true,
  });
  result.created = [event, timeline].map(({ key, kind, name }) => ({ key, kind, name, id: key + "-id" }));
  assert.equal(checkAdoptionResult(result, source, change), result);
});

test("event validation checks normalized times, participant lists and unsupported node references", () => {
  const fixture = sample();
  const { source, preview, change } = fixture;
  const event = addPlotRecord(fixture, "event-a", "故事事件", "启航", {
    世界时间: "初冬", 顺序: "-10000000", 叙事模式: "线性", 说明: "船队离开。",
  });
  const check = patch => checkAdoptionPreview({ ...preview, items: [{ ...event, fields: { ...event.fields, ...patch } }] }, source);
  for (const 叙事模式 of ["线性", "闪回", "预叙", "时间跳跃", "平行叙事"]) check({ 叙事模式, 叙事顺序: "10000000" });
  for (const patch of [{ 世界时间: " " }, { 说明: "文".repeat(12001) }, { 作者时间: "字".repeat(201) }, { 叙事时间: "A\nB" },
    { 叙事模式: "未知" }, { 叙事顺序: "-1" }, { 叙事顺序: "" }, { 人物: "A、a" }, { 地点: "港，岸" }, { 人物: "叶舟、" },
    { 人物: Array.from({ length: 200 }, (_, index) => String(index)).join("、"), 地点: "雾港" },
    { 剧情节点: "熄灯" }, { 目标: "伪造" }, ...["01", "-0", "1e2", "-10000001", "2.1", "10000001"].map(顺序 => ({ 顺序 }))]) {
    assert.throws(() => check(patch));
  }
  event.blocked = "请从剧情节点侧关联。";
  event.fields.剧情节点 = "熄灯";
  assert.match(renderChoices(checkAdoptionPreview(preview, source)), /不可建档：请从剧情节点侧关联/);
  change.keys = [event.key];
  assert.throws(() => prepareAdoption(source, change, true));
});

test("six timeline kinds validate their single scope and unique members and discard stale choices", () => {
  const fixture = sample();
  const { source, preview, change } = fixture;
  const item = addPlotRecord(fixture, "timeline-a", "时间线", "归港", { 类型: "全局", 事件: "启航、熄灯" });
  const check = patch => checkAdoptionPreview({ ...preview, items: [{ ...item, fields: { ...item.fields, ...patch } }] }, source);
  for (const 类型 of ["人物", "地点", "事件", "剧情线"]) {
    check({ 类型, 范围: "目标" });
    assert.throws(() => check({ 类型 }));
    assert.throws(() => check({ 类型, 范围: "甲、乙" }));
  }
  for (const 类型 of ["全局", "平行"]) {
    check({ 类型 });
    assert.throws(() => check({ 类型, 范围: "目标" }));
  }
  for (const patch of [{ 类型: "未知" }, { 事件: "" }, { 事件: "甲、甲" }, { 事件: "甲、 乙" }, { 顺序: "1" },
    { 事件: "名".repeat(161) }, { 说明: "字".repeat(4001) }]) assert.throws(() => check(patch));
  change.keys = [item.key];
  item.blocked = "本书缺少事件，请先确认建档。";
  assert.throws(() => prepareAdoption(source, change, true));
  change.preview = { ...preview, items: [{ ...item, blocked: null, key: "timeline-b" }] };
  assert.throws(() => prepareAdoption(source, change, true));
  change.keys = ["timeline-b"];
  assert.deepEqual(prepareAdoption(source, change, true).body.keys, change.keys);
});

test("clue previews show chapter and link context but keep the reveal out of the confirmation", () => {
  const fixture = sample();
  const { source, preview, change, result } = fixture;
  const item = addPlotRecord(fixture, "clue-a", "伏笔", "半枚蓝印", {
    描述: "灯座上留有半枚蓝印。", 重要程度: "4", 表层含义: "旧票印记", 真实含义: "失踪者的暗号",
    关联人物: "叶舟、陈星", 关联事件: "熄灯", 关联时间线: "归航", 关联剧情节点: "揭晓、返航", 关联剧情线: "归港", 埋设章节: "入港", 计划回收章节: "退潮",
  });
  const html = renderChoices(checkAdoptionPreview(preview, source));
  assert.match(html, /半枚蓝印<\/strong><small>未回收 · 重要度 4\/5 · 计划回收：退潮/);
  assert.match(html, /<dt>埋设章节<\/dt><dd>入港/);
  assert.match(html, /<dt>关联人物<\/dt><dd>叶舟、陈星/);
  assert.doesNotMatch(html, /<dt>真实含义/);
  assert.ok(html.includes("<dt>关联剧情节点</dt><dd>揭晓、返航"));
  assert.ok(html.includes("<dt>关联剧情线</dt><dd>归港"));
  assert.doesNotMatch(adoptionConfirmation(change).text, /正式回收须由作者/);
  change.keys = [item.key];
  const dialog = adoptionConfirmation(change);
  assert.match(dialog.text, /正式回收须由作者/);
  assert.match(dialog.text, /剧情节点、剧情线/);
  assert.match(dialog.text, /伏笔｜半枚蓝印 · 未回收 · 重要度 4\/5 · 计划回收：退潮/);
  assert.doesNotMatch(dialog.text, /失踪者的暗号|旧票印记|clue-a/);
  assert.throws(() => prepareAdoption(source, change, false));
  assert.deepEqual(prepareAdoption(source, change, true).body, {
    revision: 9, published_revision: 5, keys: [item.key], confirm_create: true,
  });
  result.created = [{ id: "clue-id", key: item.key, kind: item.kind, name: item.name }];
  assert.equal(checkAdoptionResult(result, source, change), result);
});

test("clues reject private author fields, malformed chapter names and excessive combined links", () => {
  const fixture = sample();
  const { source, preview } = fixture;
  const item = addPlotRecord(fixture, "clue-a", "伏笔", "蓝印", { 描述: "暗号", 重要程度: "3" });
  const check = patch => checkAdoptionPreview({ ...preview, items: [{ ...item, fields: { ...item.fields, ...patch } }] }, source);
  const names = Array.from({ length: 100 }, (_, index) => String(index)).join("、");
  check({ 关联人物: names, 表层含义: "印记", 重要程度: "1" });
  check({ 重要程度: "5", 描述: "字".repeat(12000), 计划回收章节: "第三章，退潮" });
  check({ 关联剧情节点: "节".repeat(160), 关联剧情线: "线".repeat(120) });
  check({ 关联剧情节点: names });
  for (const patch of [{ 描述: " " }, { 描述: "字".repeat(12001) }, { 真实含义: "字".repeat(4001) }, { 重要程度: "0" },
    { 重要程度: "6" }, { 重要程度: "03" }, { 作者备注: "私有" }, { 实际回收章节: "退潮" }, { 状态: "resolved" },
    { 关联人物: names, 关联时间线: "潮汐" }, { 关联人物: "甲，乙" }, { 关联时间线: "潮汐、" }, { 关联事件: "A、a" },
    { 关联人物: "人".repeat(81) }, { 埋设章节: "甲\n乙" }, { 计划回收章节: "章".repeat(121) }]) assert.throws(() => check(patch));
  for (const bad of [{ name: "题".repeat(161) }, { fields: { 重要程度: "2" } }, { fields: { 描述: "暗号" } }]) {
    assert.throws(() => checkAdoptionPreview({ ...preview, items: [{ ...item, ...bad }] }, source));
  }
  for (const patch of [{ 关联剧情节点: "节".repeat(161) }, { 关联剧情线: "线".repeat(121) }, { 关联剧情节点: "A、a" },
    { 关联剧情线: "甲，乙" }, { 关联剧情节点: "甲、" }, { 关联剧情节点: names, 关联剧情线: "归港" }]) assert.throws(() => check(patch));
});

test("clue dependencies block mixed submissions and refreshed bindings require new consent", () => {
  const fixture = sample();
  const { source, preview, change } = fixture;
  const item = addPlotRecord(fixture, "clue-old", "伏笔", "蓝印", { 描述: "印记", 重要程度: "3", 关联人物: "叶舟" }, "缺少人物。");
  assert.match(renderChoices(checkAdoptionPreview(preview, source)), /不可建档：缺少人物/);
  change.keys.push(item.key);
  assert.throws(() => prepareAdoption(source, change, true));
  item.key = "clue-new";
  item.blocked = null;
  assert.throws(() => prepareAdoption(source, change, true));
  change.keys = [item.key];
  assert.deepEqual(prepareAdoption(source, change, true).body.keys, ["clue-new"]);
});

function outlineSample() {
  const fixture = sample();
  const { source, preview } = fixture;
  const volume = { key: "volume-a", stage: "chapters", kind: "分卷", name: "潮汐", blocked: null,
    content: "  ## 分卷 | 潮汐 ###", fields: {} };
  const chapter = { key: "chapter-b", stage: "chapters", kind: "章节", name: "第二章 夜航", blocked: null,
    content: "所属卷：潮汐\n章节摘要：灯塔突然熄灭。", fields: { 所属卷: "潮汐", 摘要: "灯塔突然熄灭。" } };
  source.published.modules.chapters = volume.content + "\n## 章节｜第二章 夜航\n" + chapter.content;
  preview.items.push(volume, chapter);
  return { ...fixture, volume, chapter };
}

test("volumes without summaries use the exact heading and chapters disclose their empty first draft", () => {
  const { source, preview, volume, chapter, change, result } = outlineSample();
  const html = renderChoices(checkAdoptionPreview(preview, source));
  assert.match(html, /潮汐<\/strong><small>新增空卷/);
  assert.match(html, /第二章 夜航<\/strong><small>潮汐 · 空白草稿/);
  assert.match(html, /<dt>摘要<\/dt><dd>灯塔突然熄灭。/);
  assert.doesNotMatch(adoptionConfirmation(change).text, /空白草稿|新增空卷/);
  change.keys = [volume.key];
  assert.match(adoptionConfirmation(change).text, /分卷｜潮汐 · 新增空卷/);
  change.keys = [chapter.key];
  const dialog = adoptionConfirmation(change);
  assert.match(dialog.text, /首个版本，不写入正文/);
  assert.match(dialog.text, /章节｜第二章 夜航 · 潮汐 · 空白草稿/);
  assert.doesNotMatch(dialog.text, /灯塔突然熄灭|chapter-b/);
  assert.throws(() => prepareAdoption(source, change, false));
  assert.deepEqual(prepareAdoption(source, change, true).body, {
    revision: 9, published_revision: 5, keys: [chapter.key], confirm_create: true,
  });
  result.created = [{ id: "chapter-id", key: chapter.key, kind: chapter.kind, name: chapter.name }];
  assert.equal(checkAdoptionResult(result, source, change), result);
});

test("chapter and volume records reject unpublished, missing, overlong and non-outline fields", () => {
  const { source, preview, volume, chapter } = outlineSample();
  const check = item => checkAdoptionPreview({ ...preview, items: [item] }, source);
  for (const invalid of [{ ...volume, name: "假卷" }, { ...volume, content: "" }, { ...volume, fields: { 所属卷: "潮汐" } },
    { ...chapter, fields: {} }, { ...chapter, stage: "plot" }, { ...chapter, kind: "分卷" }, { ...chapter, name: "章".repeat(121) }]) {
    assert.throws(() => check(invalid));
  }
  for (const patch of [{ 摘要: "假摘要" }, { 所属卷: "别卷" }, { 正文: "不应写入" }, { 状态: "已完成" },
    { 剧情节点: "灯灭" }, { 所属卷: "\n" }]) assert.throws(() => check({ ...chapter, fields: { ...chapter.fields, ...patch } }));
  for (const [item, limit] of [[volume, 4000], [chapter, 500]]) {
    const summary = "文".repeat(limit);
    const content = "摘要：" + summary + "字";
    source.published.modules.chapters += "\n" + content;
    assert.throws(() => check({ ...item, content, fields: { 摘要: summary + "字" } }));
    check({ ...item, content: content.slice(0, -1), fields: { 摘要: summary } });
  }
  delete source.published.modules.chapters;
  assert.throws(() => check(volume));
});

test("a missing volume or changed directory cancels prior chapter consent", () => {
  const { source, preview, volume, chapter, change } = outlineSample();
  chapter.blocked = "请先为所属卷建档。";
  change.keys = [volume.key, chapter.key];
  assert.throws(() => prepareAdoption(source, change, true));
  change.keys = [volume.key];
  assert.deepEqual(prepareAdoption(source, change, true).body.keys, [volume.key]);
  change.keys = [chapter.key];
  volume.blocked = "已有同名分卷。";
  chapter.key = "chapter-updated";
  chapter.blocked = null;
  assert.throws(() => prepareAdoption(source, change, true));
  change.keys = [chapter.key];
  assert.deepEqual(prepareAdoption(source, change, true).body.keys, [chapter.key]);
  const standalone = { ...chapter, fields: { 摘要: chapter.fields.摘要 }, content: "章节摘要：灯塔突然熄灭。" };
  assert.match(renderChoices(checkAdoptionPreview({ ...preview, items: [standalone] }, source)), /未分卷 · 空白草稿/);
});

function assignmentSample(fields = { 人物出场: "叶舟、陈星", 剧情节点: "迷航", 故事事件: "灯灭" }, body) {
  const fixture = outlineSample();
  const { source, preview } = fixture;
  const content = body ?? Object.entries(fields).map(([label, names]) => label + "：" + names).join("\n");
  const assignment = { key: "assignment-" + "f".repeat(64), kind: "章节分配", name: "第二章 夜航", stage: "chapters",
    content, fields, blocked: null };
  source.published.modules.chapters += "\n  ## 章节分配 | 第二章 夜航 ##\r\n\r\n" + content + "\r\n\n# 其他说明\n人物出场：无关人员";
  preview.items.push(assignment);
  return { ...fixture, assignment };
}

test("chapter assignment consent names the chosen chapter and each target, never unselected or fenced text", () => {
  const { source, preview, assignment, change, result } = assignmentSample(undefined,
    "  剧情节点 : 迷航\r\n~~~md\n## 章节分配｜错误章节\n人物出场：隐藏示例\n~~~~\n人物出场：叶舟、 陈星\n故事事件：灯灭");
  const html = renderChoices(checkAdoptionPreview(preview, source));
  assert.match(html, /第二章 夜航<\/strong><small>2 人计划出场 · 1 个节点 · 1 个事件/);
  for (const [label, value] of Object.entries(assignment.fields)) assert.ok(html.includes("<dt>" + label + "</dt><dd>" + value));
  assert.doesNotMatch(adoptionConfirmation(change).text, /章节分配|计划出场|陈星/);
  assert.equal(Object.hasOwn(prepareAdoption(source, change, true).body, "confirm_assignments"), false);
  change.keys = [assignment.key];
  const dialog = adoptionConfirmation(change);
  assert.equal(dialog.submit, "确认分配");
  assert.match(dialog.text, /章节分配｜第二章 夜航\n人物出场：叶舟、陈星\n剧情节点：迷航\n故事事件：灯灭/);
  assert.match(dialog.text, /追加「计划章节」关联并更新版本/);
  assert.match(dialog.text, /不记为实际出场/);
  assert.doesNotMatch(dialog.text, /隐藏示例|错误章节|无关人员|assignment-/);
  assert.throws(() => prepareAdoption(source, change, false));
  assert.deepEqual(prepareAdoption(source, change, true).body, {
    revision: 9, published_revision: 5, keys: [assignment.key], confirm_create: true, confirm_assignments: true,
  });
  const receipt = { key: assignment.key, kind: "章节分配", name: assignment.name, id: "original-chapter" };
  result.created = [receipt];
  assert.equal(checkAdoptionResult(result, source, change), result);
  assert.throws(() => checkAdoptionResult({ ...result, created: [{ ...receipt, kind: "章节" }] }, source, change));
  change.keys.push("world-2");
  assert.equal(adoptionConfirmation(change).submit, "确认建档与分配");
  assert.equal(prepareAdoption(source, change, true).body.confirm_assignments, true);
});

test("assignment fields must match the exact published section, not another chapter or a code sample", () => {
  const { source, preview, assignment, change } = assignmentSample({ 人物出场: "叶舟" }, "~~~\n人物出场：陈星\n~~~\n人物出场：叶舟");
  source.published.modules.chapters += "\n~~~\n## 章节分配｜空白章\n人物出场：陈星\n~~~\n## 章节分配｜前章\n人物出场：沈默";
  checkAdoptionPreview(preview, source);
  for (const patch of [{ name: "前章" }, { name: "空白章", content: "人物出场：陈星", fields: { 人物出场: "陈星" } },
    { fields: { 人物出场: "陈星" } }, { content: "人物出场：沈默", fields: { 人物出场: "沈默" } },
    { content: "人物出场：叶舟" }, { fields: {} }, { fields: { 剧情节点: "叶舟" } }, { stage: "plot" }]) {
    const invalid = { ...preview, items: [{ ...assignment, ...patch }] };
    assert.throws(() => checkAdoptionPreview(invalid, source));
    assert.throws(() => prepareAdoption(source, { ...change, preview: invalid, keys: [assignment.key] }, true));
  }
});

test("assignment limits count all kinds, reject duplicates, inline fields, and non-planning data", () => {
  const names = Array.from({ length: 48 }, (_, index) => String(index)).join("、");
  const valid = { 剧情节点: names, 人物出场: "人".repeat(80), 故事事件: "事".repeat(160) };
  const { preview, source } = assignmentSample(valid);
  checkAdoptionPreview(preview, source);
  for (const fields of [{ ...valid, 故事事件: "甲、乙" }, { 人物出场: "甲、甲" }, { 剧情节点: "A、a" },
    { 人物出场: "甲，乙" }, { 人物出场: "甲、" }, { 人物出场: "甲 正文：乙" }, { 人物出场: "甲", 状态: "已完成" },
    { 实际出场: "甲" }, { 人物出场: "人".repeat(81) }, { 剧情节点: "点".repeat(161) }, { 故事事件: "事".repeat(161) }]) {
    const fixture = assignmentSample(fields);
    assert.throws(() => checkAdoptionPreview(fixture.preview, fixture.source));
  }
});

test("blocked or refreshed chapter assignments cannot inherit an older confirmation", () => {
  const { preview, source, assignment, change } = assignmentSample({ 故事事件: "灯灭" });
  change.keys = [assignment.key];
  assignment.blocked = "事件已有此章。";
  assert.match(renderChoices(checkAdoptionPreview(preview, source)), /不可建档：事件已有此章/);
  assert.throws(() => prepareAdoption(source, change, true));
  assignment.key = "assignment-" + "e".repeat(64);
  assignment.blocked = null;
  assert.throws(() => prepareAdoption(source, change, true));
  change.keys = [assignment.key];
  assert.deepEqual(prepareAdoption(source, change, true).body.keys, change.keys);
});

test("a fenced relationship example inside a normal character does not become an adoption candidate", () => {
  const { source, preview, change } = sample();
  const role = preview.items[1];
  const example = "\n~~~\n## 人物关系|师徒\n人物甲：叶舟\n人物乙：陈星\n~~~";
  source.published.modules.characters += example;
  role.content += example;
  const html = renderChoices(checkAdoptionPreview(preview, source));
  assert.equal(html.match(/type="checkbox"/g)?.length, 3);
  assert.doesNotMatch(adoptionConfirmation(change).text, /叶舟|陈星|师徒/);
  assert.deepEqual(prepareAdoption(source, change, true).body.keys, change.keys);
});

test("relations require two distinct people, valid strength and visibility, and never fall back to a role", () => {
  const fixture = sample();
  const { source, preview, change } = fixture;
  const relation = addRelation(fixture, "opaque:pair", { 关系强度: "0", 人物甲: "叶舟", 人物乙: "陈星" });
  change.keys = [relation.key];
  assert.equal(checkAdoptionPreview(preview, source), preview);
  const reject = patch => {
    const invalid = { ...preview, items: [{ ...relation, ...patch }] };
    assert.throws(() => checkAdoptionPreview(invalid, source));
    assert.throws(() => prepareAdoption(source, { ...change, preview: invalid }, true));
  };
  for (const required of ["人物甲", "人物乙", "关系强度", "是否公开"]) {
    const fields = { ...relation.fields };
    delete fields[required];
    reject({ fields });
  }
  for (const invalid of [
    { 人物甲: " " }, { 人物乙: " 叶舟 " }, { 人物乙: "陈\n星" }, { 甲方认知: "" }, { 乙方认知: 1 },
    { 开始时间: "今\0日" }, { 变化原因: "一\r二" }, { 身份: "学徒" },
    ...["-1", "101", "1.5", " 50", "五十", "", 50].map(关系强度 => ({ 关系强度 })),
    ...["公开", "隐藏", "true", "", false].map(是否公开 => ({ 是否公开 })),
  ]) reject({ fields: { ...relation.fields, ...invalid } });
  reject({ kind: "角色" });
  reject({ kind: "角色", fields: {} });
  for (const name of ["人物关系｜师徒", "人物关系|师徒"]) {
    reject({ kind: "角色", name, fields: {}, content: preview.items[1].content });
  }
  reject({ key: "x".repeat(81) });
});

test("same-type pairs have distinct previews and confirmations and keep opaque keys through POST and receipt", async context => {
  const fixture = sample();
  const { source, preview, change, result } = fixture;
  const first = addRelation(fixture, "opaque_A:".padEnd(80, "x"), {
    人物甲: "叶舟", 人物乙: "陈星", 甲方认知: "视为恩师", 乙方认知: "只当棋子", 开始时间: "初春", 变化原因: "拜师",
  });
  const second = addRelation(fixture, "opaque_B:2", { 人物甲: "叶舟", 人物乙: "沈月", 关系强度: "100", 是否公开: "是" }, null, "|");
  context.mock.method(globalThis, "fetch", async () => Response.json(preview));
  change.preview = await readAdoption(source, new AbortController().signal);
  change.keys = [second.key, first.key];
  const html = renderChoices(change.preview);
  assert.match(html, /先完成人物建档或处理重名，刷新建档列表后再勾选并确认关系/);
  assert.match(html, /人物 · 角色/);
  assert.doesNotMatch(html, /checked=|opaque_|人物 · 角色[^<]*师徒/);
  for (const label of ["甲方认知", "乙方认知", "开始时间", "变化原因"]) {
    assert.ok(html.includes("<dt>" + label + "</dt><dd>" + first.fields[label] + "</dd>"));
  }
  for (const [title, detail] of [["师徒 · 甲：叶舟 · 乙：陈星", "强度 50 · 隐藏"], ["师徒 · 甲：叶舟 · 乙：沈月", "强度 100 · 公开"]]) {
    assert.ok(html.includes("<strong>" + title + "</strong><small>" + detail + "</small>"));
    assert.ok(html.includes('aria-label="条目原文：' + title + '"'));
    assert.ok(adoptionConfirmation(change).text.includes("人物关系｜" + title + " · " + detail));
  }
  const dialog = adoptionConfirmation(change);
  assert.match(dialog.title, /所选 2 项/);
  assert.match(dialog.text, /只新增当前关系/);
  assert.doesNotMatch(dialog.text, /opaque_|林舟|潮港/);
  assert.doesNotMatch(adoptionConfirmation({ ...change, keys: [first.key] }).text, /沈月/);
  assert.throws(() => prepareAdoption(source, change, false));
  assert.deepEqual(prepareAdoption(source, change, true).body, {
    revision: 9, published_revision: 5, keys: [second.key, first.key], confirm_create: true,
  });
  result.created = [first, second].map(({ key, kind, name }, index) => ({ key, kind, name, id: "pair-" + index }));
  assert.equal(checkAdoptionResult(result, source, change), result);
  for (const patch of [{ key: "expired" }, { kind: "角色" }, { name: "叶舟与陈星" }]) {
    const created = [{ ...result.created[0], ...patch }, result.created[1]];
    assert.throws(() => checkAdoptionResult({ ...result, created }, source, change));
  }
});

test("a refreshed preview cannot reuse old keys even when both names and blueprint revisions are unchanged", () => {
  const fixture = sample();
  const { source, preview, change, result } = fixture;
  const original = addRelation(fixture, "old:binding", { 人物甲: "叶舟", 人物乙: "陈星" });
  const replacement = { ...original, key: "new:binding" };
  const refreshed = { ...preview, items: [preview.items[1], replacement] };
  const stale = { ...change, preview: refreshed, keys: ["characters-1", original.key] };
  assert.throws(() => prepareAdoption(source, stale, true), /无法建档/);
  const current = { ...stale, keys: ["characters-1", replacement.key] };
  assert.deepEqual(prepareAdoption(source, current, true).body.keys, current.keys);
  const dialog = adoptionConfirmation(current);
  assert.match(dialog.text, /人物 · 角色｜林舟/);
  assert.match(dialog.text, /人物关系｜师徒 · 甲：叶舟 · 乙：陈星/);
  const late = { key: original.key, name: original.name, kind: original.kind, id: "late" };
  assert.throws(() => checkAdoptionResult({ ...result, created: [result.created[1], late] }, source, current), /不符/);
});

test("missing, ambiguous, active and reversed duplicate relations stay blocked even alongside a selected character", () => {
  const fixture = sample();
  const { source, preview, change } = fixture;
  const blocked = [
    ["林舟", "陈星", "请先为林舟建档再刷新。"], ["沈月", "陈星", "沈月有同名人物。"],
    ["陈星", "赵云", "已有当前关系。"], ["叶舟", "陈星", "同批关系重复。"], ["陈星", "叶舟", "同批关系重复。"],
  ];
  for (const [index, [人物甲, 人物乙, reason]] of blocked.entries()) {
    const relation = addRelation(fixture, "blocked:" + index, { 人物甲, 人物乙 }, reason);
    assert.throws(() => prepareAdoption(source, { ...change, keys: ["characters-1", relation.key] }, true), /无法建档/);
  }
  const html = renderChoices(checkAdoptionPreview(preview, source));
  assert.equal(html.match(/<input[^>]*disabled/g)?.length, blocked.length + 1);
  assert.match(html, /可选 2 项/);
  for (const [, , reason] of blocked) assert.ok(html.includes("不可建档：" + reason));
  assert.deepEqual(prepareAdoption(source, change, true).body.keys, change.keys);
});
