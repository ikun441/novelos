import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { compileFunction } from "node:vm";
import ts from "typescript";

function compile(name, dependencies = {}) {
  const source = readFileSync(new URL("../src/lib/" + name, import.meta.url), "utf8");
  const output = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const exports = {};
  compileFunction(output, ["exports", "require"])(exports, name => {
    assert.ok(Object.hasOwn(dependencies, name), name);
    return dependencies[name];
  });
  return exports;
}

const notes = compile("plot-node-notes.ts");
const history = compile("plot-graph-history.ts", { "./plot-node-notes": notes });
const { checkedPlotEdgeStructure, samePlotStructureGraph, plotGraphRevisions } = compile("plot-edge-operations.ts", { "./plot-graph-history": history });
const line = { id: "line", novel_id: "book", revision: 1, node_count: 2 };
const node = { id: "node", novel_id: "book", revision: 2, title: "启程", summary: "", kind: "开端", level: "C", status: "草稿",
  position: { x: 25, y: 50 }, author_notes: "不可改动", agent_notes: "", plot_logic: "", creative_intent: "", references: [], plot_lines: [line] };
const edge = { id: "edge", novel_id: "book", revision: 1, source: "node", target: "other", kind: "条件", condition: "海风变了",
  condition_expression: { op: "not", item: { op: "exists", field: "reference.exists", value: null } } };
const graph = { novel_id: "book", nodes: [node, { ...node, id: "other", title: "归航" }], edges: [], plot_lines: [line] };
const created = { ...graph, edges: [edge] };
const remove = { action: "delete", edge_id: "edge" };
const recover = { action: "restore", edge_id: "edge", version_id: "deleted", deleted_revision: 1, value: history.plotEdgeEditSnapshot(edge) };
const insert = { action: "create", value: history.plotEdgeEditSnapshot(edge) };

test("连线结构命令完整复制版本清单，不携带内容或私有备注", () => {
  assert.deepEqual(plotGraphRevisions(created), { node_revisions: { node: 2, other: 2 }, edge_revisions: { edge: 1 }, plot_line_revisions: { line: 1 } });
  assert.doesNotMatch(JSON.stringify(plotGraphRevisions(created)), /不可改动|condition|title/);
});

test("创建、删除和恢复回执只允许预期单条边变化，恢复保持 ID 且推进 revision", () => {
  const result = checkedPlotEdgeStructure(graph, { graph: created, inverse: remove }, insert);
  checkedPlotEdgeStructure(created, { graph, inverse: recover }, remove);
  checkedPlotEdgeStructure(graph, { graph: { ...created, edges: [{ ...edge, revision: 2 }] }, inverse: remove }, recover);
  result.inverse.edge_id = "mutated";
  assert.equal(remove.edge_id, "edge");
  assert.equal(samePlotStructureGraph(created, { ...created, nodes: [...created.nodes].reverse() }), true);
});

test("拒绝错误书籍、记录、下一版本、端点、条件和异常逆操作", () => {
  for (const patch of [{ novel_id: "foreign" }, { id: "" }, { revision: 2 }, { target: "missing" }, { source: "other" }, { condition: "篡改" }, { condition_expression: null }]) {
    assert.throws(() => checkedPlotEdgeStructure(graph, { graph: { ...created, edges: [{ ...edge, ...patch }] }, inverse: remove }, insert), /回执/);
  }
  for (const inverse of [{ ...remove, edge_id: "foreign" }, { ...remove, extra: true }, recover, null]) {
    assert.throws(() => checkedPlotEdgeStructure(graph, { graph: created, inverse }, insert), /回执/);
  }
  for (const inverse of [{ ...recover, edge_id: "foreign" }, { ...recover, version_id: "" }, { ...recover, deleted_revision: 2 },
    { ...recover, value: { ...recover.value, condition: "篡改" } }, { ...recover, extra: true }, remove]) {
    assert.throws(() => checkedPlotEdgeStructure(created, { graph, inverse }, remove), /回执/);
  }
  assert.throws(() => checkedPlotEdgeStructure(graph, { graph: created, inverse: remove }, recover), /回执/);
});

test("创建/删除回执不能夹带其他节点、归属、计数和连线变化", () => {
  const existing = { ...edge, id: "existing" };
  const before = { ...graph, edges: [existing] };
  const after = { ...created, edges: [existing, edge] };
  for (const invalid of [null, { ...after, novel_id: "foreign" }, { ...after, nodes: [] }, { ...after, nodes: [node, node] },
    { ...after, nodes: after.nodes.map(item => ({ ...item, author_notes: "篡改" })) },
    { ...after, nodes: after.nodes.map(item => ({ ...item, plot_lines: [] })) },
    { ...after, plot_lines: [{ ...line, node_count: 3 }] }, { ...after, plot_lines: [{ ...line, revision: 2 }] },
    { ...after, edges: [edge] }, { ...after, edges: [{ ...existing, revision: 2 }, edge] },
    { ...after, edges: [existing, edge, edge] }]) {
    assert.throws(() => checkedPlotEdgeStructure(before, { graph: invalid, inverse: remove }, insert), /回执/);
    assert.equal(samePlotStructureGraph(after, invalid), false);
  }
});

test("删除/恢复混合历史保留墓碑与嵌套条件副本，最多50项", () => {
  let stack = history.advancePlotHistory({ past: [], future: [] }, { kind: "edge-structure", command: recover });
  const original = structuredClone(recover);
  stack.past[0].command.value.condition_expression.item.op = "invalid";
  assert.deepEqual(recover, original);
  stack = history.advancePlotHistory({ past: [], future: [] }, { kind: "edge-structure", command: remove });
  stack = history.advancePlotHistory(stack, { kind: "edge-structure", command: recover }, "undo");
  assert.deepEqual(stack.future[0].command, recover);
  stack = history.advancePlotHistory(stack, { kind: "edge-structure", command: remove }, "redo");
  assert.deepEqual(stack.past[0].command, remove);
  for (let index = 0; index < 60; index++) stack = history.advancePlotHistory(stack, { kind: "edge-structure", command: remove });
  assert.equal(stack.past.length, 50);
});
