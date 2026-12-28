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
const edges = compile("plot-edge-operations.ts", { "./plot-graph-history": history });
const { checkedPlotNodeStructure } = compile("plot-node-operations.ts", { "./plot-graph-history": history, "./plot-edge-operations": edges });
const line = { id: "line", novel_id: "book", revision: 1, node_count: 1 };
const node = { id: "node", novel_id: "book", revision: 1, title: "启程", summary: "潮汐", kind: "开端", level: "C", status: "草稿",
  position: { x: 25, y: 50 }, author_notes: "作者备注", agent_notes: "协作备注", plot_logic: "逻辑", creative_intent: "意图", references: [], plot_lines: [line] };
const other = { ...node, id: "other", title: "归航", plot_lines: [] };
const edge = { id: "edge", novel_id: "book", revision: 3, source: "node", target: "other", kind: "条件", condition: "海风变了",
  condition_expression: { op: "not", item: { op: "exists", field: "reference.exists", value: null } } };
const graph = { novel_id: "book", nodes: [node, other], edges: [edge], plot_lines: [line] };
const deleted = { ...graph, nodes: [other], edges: [], plot_lines: [{ ...line, node_count: 0 }] };
const remove = { action: "delete", node_id: "node" };
const recover = { action: "restore", node_id: "node", version_id: "node-tombstone", deleted_revision: 1,
  value: history.plotNodeEditSnapshot(node), plot_line_ids: [line.id], edges: [
    { action: "restore", edge_id: edge.id, version_id: "edge-tombstone", deleted_revision: 3, value: history.plotEdgeEditSnapshot(edge) },
  ] };
const restored = { ...graph, nodes: [{ ...node, revision: 2 }, other], edges: [{ ...edge, revision: 4 }] };
const insert = { action: "create", value: history.plotNodeEditSnapshot(node), plot_line_ids: [line.id] };

test("节点删除与恢复严格保留备注、多线、条件和ID并逐次推进版本", () => {
  const receipt = checkedPlotNodeStructure(graph, { graph: deleted, inverse: recover }, remove);
  checkedPlotNodeStructure(deleted, { graph: restored, inverse: remove }, recover);
  checkedPlotNodeStructure(deleted, { graph: { ...graph, edges: [] }, inverse: remove }, insert);
  receipt.inverse.edges[0].value.condition = "不能污染原始命令";
  assert.equal(recover.edges[0].value.condition, "海风变了");
});

test("恢复必须整批恢复准确的连线、条件和各自下一revision", () => {
  const invalid = [
    { ...restored, edges: [] }, { ...restored, edges: [{ ...edge, revision: 3 }] },
    { ...restored, edges: [{ ...edge, revision: 4, condition: "改变" }] },
    { ...restored, edges: [{ ...edge, revision: 4, id: "other-edge" }] },
    { ...restored, edges: [{ ...edge, revision: 4, source: "other", target: "other" }] },
    { ...restored, nodes: [{ ...node, revision: 1 }, other] },
  ];
  for (const graph of invalid) assert.throws(() => checkedPlotNodeStructure(deleted, { graph, inverse: remove }, recover), /回执/);
});

test("删除逆操作不得遗漏、夹带或重复任何连线墓碑及节点内容", () => {
  const invalid = [
    { ...recover, edges: [] }, { ...recover, edges: [...recover.edges, ...recover.edges] },
    { ...recover, edges: recover.edges.map(edge => ({ ...edge, version_id: "" })) },
    { ...recover, edges: recover.edges.map(edge => ({ ...edge, deleted_revision: 4 })) },
    { ...recover, edges: recover.edges.map(edge => ({ ...edge, value: { ...edge.value, condition: "篡改" } })) },
    { ...recover, node_id: "foreign" }, { ...recover, version_id: "" }, { ...recover, deleted_revision: 2 },
    { ...recover, value: { ...recover.value, author_notes: "篡改" } }, { ...recover, plot_line_ids: [] },
    { ...recover, extra: true }, null,
  ];
  for (const inverse of invalid) assert.throws(() => checkedPlotNodeStructure(graph, { graph: deleted, inverse }, remove), /回执/);
});

test("创建与删除不能改动无关节点、边、书籍、归属或剧情线计数", () => {
  for (const graph of [null, { ...deleted, novel_id: "foreign" }, { ...deleted, nodes: [] },
    { ...deleted, nodes: [{ ...other, author_notes: "篡改" }] }, { ...deleted, nodes: [other, other] },
    { ...deleted, plot_lines: [line] }, { ...deleted, plot_lines: [{ ...line, revision: 2, node_count: 0 }] },
    { ...deleted, edges: [edge] }]) {
    assert.throws(() => checkedPlotNodeStructure({ ...restored, nodes: [node, other], edges: [edge] }, { graph, inverse: recover }, remove), /回执/);
  }
  assert.throws(() => checkedPlotNodeStructure(deleted, { graph, inverse: remove }, insert), /回执/);
  assert.throws(() => checkedPlotNodeStructure(deleted, { graph: { ...graph, edges: [] }, inverse: { ...remove, node_id: "wrong" } }, insert), /回执/);
});

test("复制只增加一个独立节点并保留源备注、多线和引用，不夹带连线", () => {
  const duplicate = { ...node, id: "copy", title: node.title + "（副本）", position: { x: 47, y: 50 } };
  const after = { ...graph, nodes: [...graph.nodes, duplicate], plot_lines: [{ ...line, node_count: 2 }] };
  const command = { action: "duplicate", node_id: node.id };
  const inverse = { action: "delete", node_id: duplicate.id };
  checkedPlotNodeStructure(graph, { graph: after, inverse }, command);
  const invalid = [
    { ...duplicate, author_notes: "泄漏替换" }, { ...duplicate, title: node.title }, { ...duplicate, plot_lines: [] },
    { ...duplicate, revision: 2 }, { ...duplicate, position: node.position }, { ...duplicate, position: { x: 100, y: 30 } },
    { ...duplicate, position: { x: NaN, y: 30 } }, { ...duplicate, id: node.id }, { ...duplicate, references: [{ target_type: "entity", target_id: "foreign", relation: "关联", evidence: "" }] },
  ];
  for (const invalidNode of invalid) assert.throws(() => checkedPlotNodeStructure(graph, { graph: { ...after, nodes: [...graph.nodes, invalidNode] }, inverse }, command), /回执/);
  assert.throws(() => checkedPlotNodeStructure(graph, { graph: { ...after, edges: [...graph.edges, { ...edge, id: "extra", source: duplicate.id }] }, inverse }, command), /回执/);
  assert.throws(() => checkedPlotNodeStructure(graph, { graph: after, inverse }, { ...command, node_id: "missing" }), /回执/);
});

test("副本命名跳过已有名称并按Unicode码点截断，不因emoji截断半字符", () => {
  for (const title of ["归航", "🚢".repeat(160)]) {
    const source = { ...node, title };
    const prefix = Array.from(title).slice(0, 156).join("");
    const occupied = { ...other, title: prefix + "（副本）" };
    const before = { ...graph, nodes: [source, occupied] };
    const copied = { ...source, id: "copy", title: Array.from(title).slice(0, 154).join("") + "（副本 2）", position: { x: 47, y: 50 } };
    const after = { ...before, nodes: [...before.nodes, copied], plot_lines: [{ ...line, node_count: 2 }] };
    checkedPlotNodeStructure(before, { graph: after, inverse: { action: "delete", node_id: copied.id } }, { action: "duplicate", node_id: node.id });
  }
});

test("节点结构逆操作与编辑布局共享50项历史且复制墓碑和嵌套值", () => {
  let stack = history.advancePlotHistory({ past: [], future: [] }, { kind: "node-structure", command: recover });
  stack.past[0].command.value.position.x = 0;
  assert.equal(recover.value.position.x, 25);
  stack = history.advancePlotHistory(stack, { kind: "node-structure", command: remove }, "undo");
  assert.deepEqual(stack.future[0].command, remove);
  stack = history.advancePlotHistory(stack, { kind: "node-structure", command: recover }, "redo");
  for (let index = 0; index < 60; index++) stack = history.advancePlotHistory(stack, { kind: "node-structure", command: recover });
  assert.equal(stack.past.length, 50);
  assert.equal(stack.future.length, 0);
});
