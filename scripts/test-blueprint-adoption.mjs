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
  ADOPTION_LIMIT, AdoptionConflict, adoptionPath, checkAdoptionPreview, checkAdoptionResult, prepareAdoption, readAdoption,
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
  const { source, preview } = sample();
  const panel = renderToStaticMarkup(React.createElement(BlueprintAdoption, { item: source }));
  assert.match(panel, /逐项建档 · 正式快照 r5/);
  assert.doesNotMatch(panel, /<details[^>]*open|checkbox/);
  const render = (locked = false) => renderToStaticMarkup(React.createElement(AdoptionChoices, {
    preview, locked, onRequest: () => assert.fail("no automatic writes"),
  }));
  const html = render();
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
  assert.equal(render(true).match(/<input[^>]*disabled/g)?.length, 3);
  preview.items = preview.items.slice(-1);
  assert.match(render(), /所有条目均无法建档/);
  preview.items = [];
  assert.match(render(), /没有可建档条目/);
  assert.match(render(), /简介已跳过。/);
});
