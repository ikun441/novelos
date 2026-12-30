import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import React from "react";
import * as jsxRuntime from "react/jsx-runtime";
import { renderToStaticMarkup } from "react-dom/server";
import ts from "typescript";

async function load(fileName, dependencies = {}) {
  const source = await readFile(new URL("../src/" + fileName, import.meta.url), "utf8");
  const compiled = ts.transpileModule(source, {
    fileName, reportDiagnostics: true,
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX },
  });
  assert.deepEqual(compiled.diagnostics, []);
  const exports = {};
  new Function("require", "exports", compiled.outputText)(name => dependencies[name], exports);
  return exports;
}

const maps = await load("lib/map-context.ts");
const { runContextSelection } = await load("lib/research-context.ts");
const components = {
  react: React, "react/jsx-runtime": jsxRuntime, "@/lib/map-context": maps,
  "@/lib/api": { api: () => assert.fail("折叠时不请求资料") },
  "@/components/liquid-glass/glass-select": { GlassSelect: () => null }, "./research-context.css": {},
};
const { MapContext } = await load("components/map-context.tsx", components);
const { ContextPreview, isEmptySelection } = await load("components/run-context-preview.tsx", components);
const { checkMapDirectory, checkMapPage, mapRecipientsFor, mapSelectionProblem, onlyMap, removeMapObject, toggleMapObject } = maps;
const map = { id: "island", name: "海图", novel_id: "book", revision: 3 };
const place = { name: "白沙湾", kind: "marker", x: 7.5, y: 0 };
const area = { name: "河岸", kind: "polygon", bounds: { left: 1, top: 3, right: 19, bottom: 20 } };
const material = { name: map.name, revision: 3, width: 1200, height: 800, objects: [place, area] };
const page = { novel_id: "book", map_id: map.id, name: map.name, revision: 3, total: 2, offset: 0, width: 1200, height: 800,
  items: [{ id: "bay", ...place }, { id: "shore", ...area }] };
const empty = { mode: "selected", anchor_chapter_id: null, chapter_ids: [], entity_ids: [], decision_ids: [],
  plot_line_ids: [], include_plot_graph: false, time_range: null, researchChoices: [], neighbor_count: 1, world_map: null };
const reference = { map_id: map.id, revision: 3, object_ids: ["bay", "shore"] };
const draft = { ...empty, world_map: reference };
const recipients = ["制图师"];
const preview = { can_run: true, map_snapshot: "a".repeat(64), selection: runContextSelection("book", draft),
  selected: [{ type: "world_map", id: map.id, title: map.name }] };

test("地图名单按档案 ID 合并，排除未授权、停用、跨书或失效版本的档案", () => {
  const reader = { id: "local", novel_id: "book", enabled: true, revision: 5, name: "制图师", capabilities: ["read_world_map"] };
  const people = [reader, undefined, reader, { ...reader, id: "global", novel_id: null, revision: 2, name: "主编" },
    { ...reader, id: "other", novel_id: "other" }, { ...reader, id: "stale", revision: true },
    { ...reader, id: "world", capabilities: ["read_world"] }, { ...reader, id: "disabled", enabled: false }];
  assert.deepEqual(mapRecipientsFor("book", people), { names: ["制图师", "主编"], expected: { local: 5, global: 2 } });
  assert.deepEqual(mapRecipientsFor("", people), { names: [], expected: {} });
});

test("地图目录及分页校验所属书、地图、修订、唯一 ID 和画布内坐标", () => {
  checkMapDirectory([map], "book");
  checkMapPage(page, map, 0);
  for (const rows of [[map, map], [{ ...map, novel_id: "other" }], [{ ...map, revision: 0 }], [{ ...map, id: "x\0" }], null]) {
    assert.throws(() => checkMapDirectory(rows, "book"), /地图目录/);
  }
  for (const change of [{ novel_id: "other" }, { revision: 2 }, { map_id: "other" }, { offset: 20 }, { total: 3 },
    { width: 20 }, { items: [page.items[0], page.items[0]] }, { items: [] }]) {
    assert.throws(() => checkMapPage({ ...page, ...change }, map, 0), /地图对象/);
  }
  for (const invalid of [{ kind: "path" }, { x: -1 }, { y: Infinity }, { name: "  " }, { id: "" }, { kind: "polygon" },
    { kind: "polygon", bounds: { ...area.bounds, left: 20 } }, { kind: "polygon", bounds: { ...area.bounds, bottom: 801 } }]) {
    assert.throws(() => checkMapPage({ ...page, items: [{ ...page.items[0], ...invalid }, page.items[1]] }, map, 0));
  }
});

test("选择只保留引用；跨页可累积，换图和改版不能混入，撤权后仍可移除", () => {
  const first = toggleMapObject(Object.freeze(empty), "book", page, "bay", true);
  for (const options of [{ ...page, revision: 4 }, { ...page, map_id: "other" }, { ...page, novel_id: "other" }]) {
    assert.equal(toggleMapObject(first, "book", options, "shore", true), first);
  }
  assert.equal(toggleMapObject(first, "book", page, "missing", true), first);
  assert.equal(toggleMapObject(first, "book", page, "shore", false), first);
  const both = toggleMapObject(first, "book", { ...page, offset: 20, items: [page.items[1]] }, "shore", true);
  assert.deepEqual(both, draft);
  assert.deepEqual(toggleMapObject(both, "book", page, "shore", false), first);
  assert.deepEqual(removeMapObject(first, "bay"), empty);
  assert.deepEqual(runContextSelection("book", both).world_map, reference);
  assert.match(mapSelectionProblem(both, []), /获准读取世界地图/);
});

test("上限 32 项，拒绝重复/超长标识与无效修订", () => {
  const full = Array.from({ length: maps.mapObjectLimit }, (_, index) => String(index));
  const selected = { ...draft, world_map: { ...reference, object_ids: full } };
  assert.equal(full.length, 32);
  assert.equal(toggleMapObject(selected, "book", page, "shore", true), selected);
  assert.equal(mapSelectionProblem(selected, recipients), "");
  for (const change of [{ revision: 0 }, { revision: true }, { map_id: " " }, { object_ids: [] }, { object_ids: ["a", "a"] },
    { object_ids: ["a".repeat(121)] }, { object_ids: [...full, "more"] }]) {
    assert.match(mapSelectionProblem({ ...draft, world_map: { ...reference, ...change } }, recipients), /32/);
  }
});

test("仅选地图清除其他取材和锚点；全书不默认带图", () => {
  const original = Object.freeze({ ...draft, mode: "full_book", anchor_chapter_id: "ch", chapter_ids: ["ch"], entity_ids: ["entry"],
    decision_ids: ["one"], plot_line_ids: ["case"], include_plot_graph: true, time_range: { axis: "world", start: 1, end: 3 },
    researchChoices: [{ id: "study" }] });
  assert.deepEqual(onlyMap(original), draft);
  assert.equal(original.chapter_ids.length, 1);
  assert.equal(runContextSelection("book", { ...draft, anchor_chapter_id: "ch" }).anchor_chapter_id, null);
  assert.equal(runContextSelection("book", { ...empty, mode: "full_book" }).world_map, null);
  assert.equal(onlyMap(empty), empty);
});

test("预览必须包含同一修订、顺序、合法脱敏位置与摘要，禁止隐式增加章节", () => {
  assert.equal(mapSelectionProblem(draft, recipients, preview, material), "");
  assert.match(mapSelectionProblem(empty, recipients, preview, material), /预览/);
  for (const fields of [{ selected: [] }, { selected: [...preview.selected, ...preview.selected] }, { map_snapshot: "bad" },
    { selected: [{ ...preview.selected[0], id: "other" }] }, ...[null, { ...reference, revision: 4 },
      { ...reference, object_ids: ["shore", "bay"] }].map(world_map => ({ selection: { ...preview.selection, world_map } }))]) {
    assert.match(mapSelectionProblem(draft, recipients, { ...preview, ...fields }, material), /预览/);
  }
  for (const value of [null, { ...material, revision: 4 }, { ...material, objects: [area] },
    { ...material, objects: [{ ...place, kind: "label" }, area] }]) {
    assert.match(mapSelectionProblem(draft, recipients, preview, value), /预览/);
  }
  assert.match(mapSelectionProblem(draft, recipients, { ...preview, selected: [...preview.selected, { type: "chapter" }] }, material), /章节/);
});

test("折叠区展示脱敏坐标与接收者，失效后不显示上次的名称", () => {
  const render = options => renderToStaticMarkup(React.createElement(MapContext, {
    novelId: "book", recipients, draft, material, disabled: false, ...options,
  }));
  const html = render({});
  for (const phrase of ["将发送给：制图师", "地点 · (7.5, 0)", "区域 · (1, 3) 至 (19, 20)", "不带章节", "不发送底图", "清空地图选择"]) {
    assert.ok(html.includes(phrase), phrase);
  }
  assert.doesNotMatch(render({ issue: "修订已变化" }), /白沙湾|河岸/);
  assert.match(render({ draft: { ...draft, mode: "current" } }), /仅选地图/);
});

test("仅地图运行清空后展示待选提示，不提交空预览或擅自恢复章节", () => {
  const value = runContextSelection("book", empty);
  assert.equal(isEmptySelection(value), true);
  for (const fields of [{ mode: "current" }, { mode: "full_book" }, { world_map: reference }, { research_documents: [{}] },
    { time_range: {} }, { plot_line_ids: ["case"] }, { chapter_ids: ["chapter"] }, { decision_ids: ["one"] }, { entity_ids: ["person"] }]) {
    assert.equal(isEmptySelection({ ...value, ...fields }), false);
  }
  const html = renderToStaticMarkup(React.createElement(ContextPreview, { empty: true }));
  assert.match(html, /上轮的地图、研究资料与章节历史不会自动附带/);
  assert.doesNotMatch(html, /role="alert"/);
});
