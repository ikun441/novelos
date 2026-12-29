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

const library = await load("lib/research-context.ts");
const { checkResearchRevisions, onlyResearch, researchLimit, researchSelectionProblem, runContextSelection, toggleResearchChoice } = library;
const research = await load("lib/research.ts");
const { ResearchContext } = await load("components/research-context.tsx", {
  react: React, "react/jsx-runtime": jsxRuntime, "@/lib/research": research, "@/lib/research-context": library,
  "@/lib/api": { api: () => assert.fail("未展开不能请求资料") },
  "@/components/liquid-glass/glass-select": { GlassSelect: () => null }, "./research-context.css": {},
});

const recipients = ["文史顾问"];
const document = { novel_id: "book", id: "paper", title: "渡船考", revision: 3, status: "external" };
const next = { ...document, revision: 4, status: "pending", title: "新标题" };
function draft(researchChoices = [], patch = {}) {
  return {
    mode: "current", anchor_chapter_id: "chapter", chapter_ids: [], neighbor_count: 1,
    entity_ids: [], decision_ids: [], plot_line_ids: [], include_plot_graph: false, time_range: null, world_map: null, researchChoices, ...patch,
  };
}
function preview(value) {
  const selection = runContextSelection("book", value);
  const selected = selection.research_documents.map(({ id }) => ({ id, type: "research_document" }));
  return { selection, selected, can_run: true };
}
function render(value, names = recipients) {
  return renderToStaticMarkup(React.createElement(ResearchContext, {
    novelId: "book", recipients: names, draft: value, issue: researchSelectionProblem("book", value, names),
    setDraft: () => assert.fail("渲染不能改变选择"),
  }));
}

test("默认和全书模式均不自动选择研究资料，预览不能增加未勾选的来源", () => {
  for (const mode of ["current", "selected", "adjacent", "full_book"]) {
    const value = draft([], { mode });
    assert.deepEqual(runContextSelection("book", value).research_documents, []);
    assert.equal(researchSelectionProblem("book", value, []), "");
    assert.match(researchSelectionProblem("book", value, [], preview(draft([document]))), /预览/);
  }
});

test("选项按 ID 区分同名资料，只发送锁定的 ID 和修订，不携带标题、正文、附件和引文", () => {
  const row = { ...document, source: "史料", excerpt: "私人摘录", content: "正文", citations: ["关联"], file: "附件" };
  const choices = toggleResearchChoice("book", Object.freeze([]), row, recipients);
  assert.deepEqual(choices, [document]);
  const selected = toggleResearchChoice("book", choices, { ...row, id: "another", status: "pending" }, recipients);
  const original = Object.freeze(draft(selected, { mode: "full_book" }));
  const payload = runContextSelection("book", original);
  assert.deepEqual(payload.research_documents, [{ id: "paper", revision: 3 }, { id: "another", revision: 3 }]);
  assert.ok(!Object.hasOwn(payload, "researchChoices"));
  assert.equal(payload.mode, "full_book");
  assert.equal(researchSelectionProblem("book", original, recipients, preview(original)), "");
  assert.deepEqual(toggleResearchChoice("book", selected, document, []), [selected[1]]);
});

test("仅选研究资料使用手动模式，清除章节及锚点，不改变旧选择", () => {
  const original = draft([document], {
    mode: "full_book", chapter_ids: ["chapter"], entity_ids: ["place"], decision_ids: ["rule"],
    world_map: { map_id: "island", revision: 1, object_ids: ["pier"] },
    plot_line_ids: ["main"], include_plot_graph: true, time_range: { axis: "world", start: -1, end: 8 },
  });
  const value = onlyResearch(original);
  assert.deepEqual(value, draft([document], { mode: "selected", anchor_chapter_id: null }));
  assert.deepEqual(original.chapter_ids, ["chapter"]);
  assert.equal(original.anchor_chapter_id, "chapter");
  const manual = draft([document], { mode: "selected" });
  assert.equal(runContextSelection("book", manual).anchor_chapter_id, null);
  assert.deepEqual(runContextSelection("book", manual).chapter_ids, []);
  assert.equal(researchSelectionProblem("book", manual, recipients, preview(manual)), "");
  for (const patch of [{ anchor_chapter_id: "extra" }, { chapter_ids: ["extra"] }]) {
    const result = preview(manual);
    Object.assign(result.selection, patch);
    assert.match(researchSelectionProblem("book", manual, recipients, result), /章节/);
  }
});

test("无接收者禁止添加和启动，仍可移除；最多八份，重复或越限请求整批拒绝", () => {
  const empty = [];
  assert.equal(toggleResearchChoice("book", empty, document, []), empty);
  assert.match(researchSelectionProblem("book", draft([document]), []), /模型.*获准/);
  assert.deepEqual(toggleResearchChoice("book", [document], next, []), []);
  assert.equal(researchLimit, 8);
  const full = Array.from({ length: 8 }, (_, index) => ({ ...document, id: "item-" + index }));
  assert.equal(toggleResearchChoice("book", full, document, recipients), full);
  const reduced = toggleResearchChoice("book", full, full[0], recipients);
  assert.deepEqual(toggleResearchChoice("book", reduced, document, recipients), [...full.slice(1), document]);
  for (const invalid of [[document, next], [...full, document]]) {
    assert.match(researchSelectionProblem("book", draft(invalid), recipients), /重复|8/);
    assert.deepEqual(runContextSelection("book", draft(invalid)).research_documents, []);
  }
});

test("跨书、空标识、非法版本和伪造正式状态不能选入或出现在其他作品请求中", () => {
  const empty = [];
  for (const patch of [{ novel_id: "other" }, { status: "official" }, { id: " " }, { id: "a\0b" }, { id: "字".repeat(121) },
    ...[0, -1, 1.5, NaN, Infinity, 2 ** 53, "3", null, true].map(revision => ({ revision }))]) {
    const item = { ...document, ...patch };
    assert.equal(toggleResearchChoice("book", empty, item, recipients), empty);
    assert.match(researchSelectionProblem("book", draft([item]), recipients), /无效/);
  }
  assert.deepEqual(runContextSelection("other", draft([document])).research_documents, []);
  assert.doesNotMatch(render(draft([{ ...document, novel_id: "other" }])), /渡船考/);
});

test("筛选或分页导致不可见不视为删除，刷新发现已改版或确已删除时保留原修订并阻止提交", () => {
  const value = draft([document]);
  const emptyPage = { novel_id: "book", items: [], total: 0 };
  assert.equal(checkResearchRevisions(value, emptyPage, false), value);
  assert.equal(checkResearchRevisions(value, { ...emptyPage, total: 31 }, true), value);
  assert.equal(checkResearchRevisions(value, { ...emptyPage, novel_id: "other" }, true), value);
  assert.equal(checkResearchRevisions(value, { ...emptyPage, items: [document], total: 1 }, true), value);
  for (const page of [emptyPage, { ...emptyPage, items: [next], total: 31 }]) {
    const stale = checkResearchRevisions(value, page, true);
    assert.deepEqual(stale.researchChoices, [{ ...document, stale: true }]);
    assert.match(researchSelectionProblem("book", stale, recipients, preview(value)), /过期.*重新勾选/);
    assert.deepEqual(runContextSelection("book", stale).research_documents, []);
    assert.equal(checkResearchRevisions(stale, { ...emptyPage, items: [document], total: 1 }, true), stale);
    const removed = toggleResearchChoice("book", stale.researchChoices, next, recipients);
    assert.deepEqual(removed, []);
    assert.deepEqual(toggleResearchChoice("book", removed, next, recipients), [next]);
  }
});

test("预览缺失或替换已选来源、修订不符均禁止启动，不覆盖已有容量提示", () => {
  const value = draft([document]);
  for (const result of [preview(draft([next])), preview(draft()), { ...preview(value), selected: [] },
    { ...preview(value), selected: [{ id: document.id, type: "decision" }] },
    { ...preview(value), selected: [{ id: "other", type: "research_document" }] }]) {
    assert.match(researchSelectionProblem("book", value, recipients, result), /预览/);
  }
  assert.equal(researchSelectionProblem("book", value, recipients, { ...preview(value), can_run: false, selected: [] }), "");
});

test("折叠区标明正文接收者、非正式属性、过期项、移除与仅选资料操作", () => {
  const html = render(draft([document, { ...next, id: "other" }]));
  assert.match(html, /正文将发送给：文史顾问/);
  assert.match(html, /外部参考 · r3/);
  assert.match(html, /待确认 · r4/);
  assert.match(html, /不作为正式设定/);
  assert.match(html, /不含引文关联或附件/);
  assert.match(html, /清空研究资料/);
  assert.match(html, /仅选研究资料/);
  const stale = render(draft([{ ...document, stale: true }]), []);
  assert.match(stale, /已过期/);
  assert.match(stale, /移除研究资料「渡船考」/);
  assert.doesNotMatch(stale, /正文将发送给/);
  assert.match(render(onlyResearch(draft([document]))), /不带章节/);
});
