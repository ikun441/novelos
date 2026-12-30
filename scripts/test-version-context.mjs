import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import ts from "typescript";

async function load(file) {
  const source = await readFile(new URL("../src/lib/" + file, import.meta.url), "utf8");
  const exports = {};
  const compiled = ts.transpileModule(source, {
    fileName: file, compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  });
  new Function("exports", compiled.outputText)(exports);
  return exports;
}

const { checkVersionPage, onlyVersions, versionSelectionProblem } = await load("version-context.ts");
const { onlyResearch, runContextSelection } = await load("research-context.ts");
const { contextRecipientsFor, onlyMap } = await load("map-context.ts");
const ref = { id: "old", chapter_id: "chapter", revision: 2 };
const recipients = ["旧稿编辑"];
const draft = { mode: "current", anchor_chapter_id: "current", chapter_ids: ["current"], entity_ids: ["entity"], decision_ids: ["dec"],
  researchChoices: [], world_map: { map_id: "map", revision: 1, object_ids: ["point"] }, chapter_versions: [ref],
  include_plot_graph: true, plot_line_ids: ["plot"], time_range: { start: 1, end: 2 } };
const preview = { can_run: true, version_snapshot: "a".repeat(64), selection: runContextSelection("book", onlyVersions(draft)),
  selected: [{ type: "chapter_version", id: "old" }] };

test("章节历史与研究资料按作品独立重置，不能复用同级键", async () => {
  const page = await readFile(new URL("../src/app/page.tsx", import.meta.url), "utf8");
  const keys = [...page.matchAll(/<(?:Version|Research)Context key=\{(.+?)\} novelId=/g)].map(match => match[1]);
  assert.equal(new Set(keys).size, 2);
  assert.ok(keys.every(key => key.includes("novelId")));
});

test("旧稿目录校验章节、页码、修订排序和唯一标识", () => {
  const newest = { ...ref, title: "旧稿", created_at: "2026-12-29" };
  const older = { ...newest, id: "older", revision: 1 };
  const page = { chapter_id: "chapter", total: 2, offset: 0, items: [newest, older] };
  checkVersionPage(page, "chapter", 0);
  for (const change of [{ chapter_id: "other" }, { total: 1 }, { offset: 1 }, { items: [older, newest] },
    { items: [newest, newest] }, { items: [newest, { ...older, revision: true }] }]) {
    assert.throws(() => checkVersionPage({ ...page, ...change }, "chapter", 0), /历史版本目录/);
  }
});

test("仅选旧稿不发送现稿或其他手选资料，改为仅地图或研究时清空旧稿", () => {
  assert.deepEqual(preview.selection.chapter_versions, [ref]);
  assert.equal(preview.selection.mode, "selected");
  assert.equal(preview.selection.anchor_chapter_id, null);
  for (const idList of ["chapter_ids", "entity_ids", "decision_ids", "research_documents", "plot_line_ids"]) {
    assert.deepEqual(preview.selection[idList], []);
  }
  assert.equal(preview.selection.world_map, null);
  assert.equal(preview.selection.time_range, null);
  assert.deepEqual(onlyResearch(draft).chapter_versions, []);
  assert.deepEqual(onlyMap(draft).chapter_versions, []);
});

test("禁止无接收者、旧预览、跨章同 ID 和未选现稿", () => {
  const selected = onlyVersions(draft);
  assert.equal(versionSelectionProblem(selected, recipients, preview), "");
  assert.match(versionSelectionProblem(selected, [], preview), /参与档案/);
  assert.match(versionSelectionProblem(selected, recipients, { ...preview, version_snapshot: "stale" }), /预览不一致/);
  assert.match(versionSelectionProblem(selected, recipients, { ...preview, selection: { ...preview.selection,
    chapter_versions: [{ ...ref, chapter_id: "other" }] } }), /预览不一致/);
  assert.match(versionSelectionProblem(selected, recipients, { ...preview, selected: [...preview.selected, { type: "chapter" }] }), /未选择的章节现稿/);
  assert.match(versionSelectionProblem({ ...selected, chapter_versions: [] }, recipients, preview), /预览不一致/);
});

test("现稿权限不隐含旧稿权限，排除其他作品及停用档案", () => {
  const authorized = { id: "historian", enabled: true, novel_id: "book", revision: 2, name: recipients[0], capabilities: ["read_versions"] };
  assert.deepEqual(contextRecipientsFor("book", [authorized, authorized, undefined,
    { ...authorized, id: "other-book", novel_id: "elsewhere" }, { ...authorized, id: "disabled", enabled: false },
    { ...authorized, id: "current-only", capabilities: ["read_chapters"] }], "read_versions"), { names: recipients, expected: { historian: 2 } });
});
