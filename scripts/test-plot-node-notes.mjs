import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";
import { compileFunction } from "node:vm";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import ts from "typescript";

function loadSource(fileName, dependencies = {}) {
  const url = new URL("../" + fileName, import.meta.url);
  const load = createRequire(url);
  const { outputText } = ts.transpileModule(readFileSync(url, "utf8"), {
    fileName,
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX },
  });
  const exports = {};
  compileFunction(outputText, ["require", "exports"])((name) => dependencies[name] ?? load(name), exports);
  return exports;
}

const notes = loadSource("src/lib/plot-node-notes.ts");
const { PlotNodeNotesPanel } = loadSource("src/components/plot-node-notes.tsx", {
  "@/lib/plot-node-notes": notes,
  "./plot-node-notes.css": {},
});
const empty = { author_notes: "", agent_notes: "", plot_logic: "", creative_intent: "" };
const filled = { author_notes: "  留白\n\t", agent_notes: "手记🌙", plot_logic: "原因\n结果", creative_intent: "　" };

function renderPanel(values, editing = false) {
  const fields = notes.describePlotNodeNotes(notes.readPlotNodeNotes(values));
  return renderToStaticMarkup(createElement(PlotNodeNotesPanel, { fields, onChange: editing ? () => {} : undefined }));
}

test("创建时四项默认空，旧节点缺字段按空，不混入其他属性", () => {
  assert.deepEqual(notes.readPlotNodeNotes(), empty);
  assert.deepEqual(notes.readPlotNodeNotes({ id: "old", title: "旧节点" }), empty);
  assert.deepEqual(notes.readPlotNodeNotes({ plot_logic: "因果" }), { ...empty, plot_logic: "因果" });
  assert.deepEqual(notes.plotNodeNotesForSave(empty, null), empty);
  assert.deepEqual(notes.plotNodeNotesForSave({ ...filled, id: "private" }, null), filled);
});

test("普通 PUT 只写变动项，区分未修改、显式清空和空白", () => {
  assert.deepEqual(notes.plotNodeNotesForSave(empty, { id: "old" }), {});
  assert.deepEqual(notes.plotNodeNotesForSave(filled, { ...filled, revision: 4 }), {});
  for (const key of Object.keys(empty)) {
    assert.deepEqual(notes.plotNodeNotesForSave({ ...filled, [key]: "" }, filled), { [key]: "" });
    assert.deepEqual(notes.plotNodeNotesForSave({ ...empty, [key]: " \n\t " }, {}), { [key]: " \n\t " });
  }
});

test("四项分别按 Unicode 码点计数，不按 UTF-16 长度或字形簇计数", () => {
  const boundary = "🪐".repeat(3998) + "e\u0301";
  const values = Object.fromEntries(Object.keys(empty).map((key) => [key, boundary]));
  const fields = notes.describePlotNodeNotes(values);
  assert.deepEqual(fields.map((field) => field.key), Object.keys(empty));
  for (const field of fields) {
    assert.equal(field.count, 4000);
    assert.equal(field.error, "");
    const changed = notes.describePlotNodeNotes({ ...values, [field.key]: boundary + " " });
    assert.deepEqual(changed.filter((item) => item.error).map((item) => item.key), [field.key]);
    assert.equal(changed.find((item) => item.key === field.key).count, 4001);
  }
});

test("拒绝 NUL 和非字符串，不将无效值强转为文本", () => {
  for (const key of Object.keys(empty)) {
    for (const invalid of [false, 0, null, undefined, [], {}, "前\u0000后"]) {
      const field = notes.describePlotNodeNotes({ ...empty, [key]: invalid }).find((item) => item.key === key);
      assert.match(field.error, typeof invalid === "string" ? /NUL/ : /字符串/);
    }
  }
});

test("布局回包按节点 ID 补齐遗漏备注，使用新坐标和版本，尊重显式空值", () => {
  const before = [{ id: "one", ...filled, revision: 2 }, { id: "two", author_notes: "另一个节点" }];
  const saved = [{ id: "two", position: { x: 20, y: 30 } }, { id: "one", revision: 3, agent_notes: "" }];
  const merged = notes.preserveLayoutNotes(before, saved);
  assert.deepEqual(merged[0], { ...empty, ...saved[0], author_notes: "另一个节点" });
  assert.deepEqual(merged[1], { ...filled, ...saved[1] });
  assert.equal(before[0].agent_notes, filled.agent_notes);
  assert.equal("author_notes" in saved[1], false);
});

test("剧情图 JSON 和 SVG 导出均不含备注键或正文，也不修改原图", () => {
  const { exportPlotGraphJson, exportPlotGraphSvg } = loadSource("src/lib/plot-graph-export.ts", {
    "./plot-graph-layout": loadSource("src/lib/plot-graph-layout.ts"), "./plot-node-notes": notes,
  });
  const publicNode = { id: "one", title: "转折", summary: "说明", kind: "转折", level: "B", status: "草稿", references: [], plot_lines: [{ id: "line" }] };
  const privateFields = Object.fromEntries(Object.keys(empty).map((key) => [key, "私有文字" + key]));
  const position = { x: 30, y: 50 };
  const node = Object.freeze({ ...publicNode, position, ...privateFields });
  const graph = { novel_id: "book", nodes: [node], edges: [], plot_lines: [] };
  const json = exportPlotGraphJson(graph);
  assert.deepEqual(JSON.parse(json).graph.nodes, [{ ...publicNode, position }]);
  for (const content of [json, exportPlotGraphSvg(graph)]) {
    assert.match(content, /转折/);
    assert.doesNotMatch(content, /私有文字|author_notes|agent_notes|plot_logic|creative_intent/);
  }
  assert.deepEqual(notes.readPlotNodeNotes(node), privateFields);
});

test("查看时隐藏空面板，折叠展示非空项，保留空白并转义正文", () => {
  assert.equal(renderPanel({}), "");
  const html = renderPanel({ author_notes: "  <em>原文</em>\n ", creative_intent: "　" });
  assert.match(html, /<details class="plot-node-notes">/);
  assert.match(html, /作者备注/);
  assert.match(html, /  &lt;em&gt;原文&lt;\/em&gt;\n /);
  assert.match(html, /创作意图/);
  assert.doesNotMatch(html, /Agent 备注|剧情逻辑|textarea/);
});

test("编辑时四项都可手填，不用原生 maxlength 截断，折叠时也有错误提示", () => {
  const html = renderPanel({ agent_notes: "🌱".repeat(4001), plot_logic: "\u0000" }, true);
  assert.equal(html.match(/<textarea\b/g)?.length, 4);
  assert.doesNotMatch(html, /maxlength=|readonly=|disabled=/i);
  assert.match(html, /Agent 备注/);
  assert.match(html, /4001 \/ 4000/);
  assert.match(html, /NUL/);
  assert.equal(html.match(/aria-invalid="true"/g)?.length, 2);
  assert.match(html, /<summary>[\s\S]*2 项需修改[\s\S]*<\/summary>/);
});
