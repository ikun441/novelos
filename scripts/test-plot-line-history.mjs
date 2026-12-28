import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { compileFunction } from "node:vm";
import ts from "typescript";

function compile(name, dependencies = {}) {
  const source = readFileSync(new URL("../src/lib/" + name + ".ts", import.meta.url), "utf8");
  const compiled = ts.transpileModule(source, { fileName: name + ".ts", reportDiagnostics: true, compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } });
  assert.deepEqual(compiled.diagnostics, []);
  const exports = {};
  compileFunction(compiled.outputText, ["require", "exports"])(key => { assert.ok(Object.hasOwn(dependencies, key), key); return dependencies[key]; }, exports);
  return exports;
}
const notes = compile("plot-node-notes");
const operations = compile("plot-graph-history", { "./plot-node-notes": notes });
const edges = compile("plot-edge-operations", { "./plot-graph-history": operations });
const { plotLineEditSnapshot, checkedPlotLineSave, canRetainPlotLineHistory } = compile("plot-line-history", { "./plot-edge-operations": edges });
const line = { id: "line", novel_id: "book", revision: 3, name: "归航", kind: "主线", description: "线索", color: "#6B9B83", position: 2, node_count: 1, created_at: "created", updated_at: "updated" };
const other = { ...line, id: "other-line", node_count: 0 };
const node = { id: "node", novel_id: "book", revision: 8, title: "港口", summary: "", kind: "开端", level: "C", status: "草稿", position: { x: 20, y: 30 }, references: [], plot_lines: [line] };
const graph = { novel_id: "book", nodes: [node], edges: [], plot_lines: [line, other] };
const value = { ...plotLineEditSnapshot(line), name: "新名", description: "新说明", color: "#ABCDEF", position: 1 };
const saved = { ...line, ...value, revision: 4 };
const updated = { ...graph, plot_lines: [saved, other] };

test("剧情线快照只发送可写字段，名称与颜色规范化且不携带修订计数", () => {
  assert.deepEqual(plotLineEditSnapshot({ ...line, name: "  归航  ", color: "#abcdef" }), { name: "归航", kind: "主线", description: "线索", color: "#ABCDEF", position: 2 });
  checkedPlotLineSave("book", line, saved, value);
  checkedPlotLineSave("book", null, { ...saved, revision: 1, node_count: 0 }, value);
});

test("剧情线回执拒绝跨书、错ID、错误版本、成员计数和内容篡改", () => {
  for (const result of [null, { ...saved, id: "foreign" }, { ...saved, novel_id: "foreign" }, { ...saved, revision: 3 }, { ...saved, revision: "4" }, { ...saved, revision: true }, { ...saved, node_count: 2 }, { ...saved, created_at: "changed" }, { ...saved, name: "changed" }, { ...saved, description: "changed" }, { ...saved, color: "#000000" }, { ...saved, position: 7 }]) {
    assert.throws(() => checkedPlotLineSave("book", line, result, value), /回执/);
  }
  assert.throws(() => checkedPlotLineSave("book", null, saved, value), /回执/);
});

test("仅同一条剧情线的预期更新能保留历史，成员节点标签更新不算节点写入", () => {
  assert.equal(canRetainPlotLineHistory(graph, updated, saved), true);
  assert.equal(canRetainPlotLineHistory(graph, { ...updated, nodes: [{ ...node, plot_lines: [saved] }] }, saved), true);
  for (const current of [null, { ...updated, novel_id: "foreign" }, { ...updated, nodes: [] }, { ...updated, nodes: [{ ...node, revision: 9 }] }, { ...updated, nodes: [{ ...node, plot_lines: [] }] }, { ...updated, plot_lines: [saved] }, { ...updated, plot_lines: [saved, { ...other, description: "无版本篡改" }] }, { ...updated, plot_lines: [{ ...saved, node_count: 0 }, other] }, { ...updated, plot_lines: [{ ...saved, revision: 5 }, other] }]) {
    assert.equal(canRetainPlotLineHistory(graph, current, saved), false);
  }
});

test("剧情线编辑与其他逆操作共用有界栈并深拷贝，不持久化只读元数据", () => {
  const command = { kind: "line", lineId: line.id, value: plotLineEditSnapshot(line) };
  let history = operations.advancePlotHistory({ past: [], future: [] }, command);
  history.past[0].value.name = "不影响原命令"; assert.equal(command.value.name, line.name);
  history = operations.advancePlotHistory(history, { ...command, value }, "undo");
  assert.deepEqual(history.future[0].value, value);
  history = operations.advancePlotHistory(history, command, "redo");
  for (let index = 0; index < 60; index++) history = operations.advancePlotHistory(history, command);
  assert.equal(history.past.length, 50); assert.equal(history.future.length, 0);
});
