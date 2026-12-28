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
const { plotNodeEditSnapshot, checkedPlotNodeEdit, plotEdgeEditSnapshot, checkedPlotEdgeEdit, canRetainPlotEdgeHistory, checkedPlotMembership, plotMembershipIds, canRetainPlotMembershipHistory, advancePlotHistory, canRetainPlotHistory } = compile("plot-graph-history.ts", { "./plot-node-notes": notes });
const original = {
  id: "node", novel_id: "book", revision: 4, title: "归航", summary: "旧摘要", kind: "转折", level: "A", status: "草稿",
  position: { x: 20, y: 30 }, author_notes: "私有备注", agent_notes: "", plot_logic: "旧因果", creative_intent: "留白",
  references: [{ id: "reference", target_type: "entity", target_id: "captain", target_name: "船长", relation: "参与", evidence: "旧证据" }],
};
const saved = { ...original, revision: 5, title: "返航", summary: "新摘要", author_notes: "" };
const graph = { novel_id: "book", nodes: [original], edges: [], plot_lines: [{ id: "line", revision: 2 }] };
const fresh = { ...graph, nodes: [saved] };

const edge = { id: "edge", novel_id: "book", revision: 3, source: "node", target: "other", source_title: "归航", target_title: "揭晓", kind: "条件", condition: "天亮后",
  condition_expression: { op: "all", items: [{ op: "equals", field: "node.status", value: "计划中" }, { op: "not", item: { op: "exists", field: "reference.exists" } }] } };
const editedEdge = { ...edge, revision: 4, condition: "重新出发" };
const edgeGraph = { ...graph, nodes: [original, { ...original, id: "other" }], edges: [edge] };

test("连线操作快照只复制端点、类型和条件，嵌套条件深拷贝且不携带显示名", () => {
  const snapshot = plotEdgeEditSnapshot(edge);
  assert.deepEqual(Object.keys(snapshot), ["source", "target", "kind", "condition", "condition_expression"]);
  snapshot.condition_expression.items[0].value = "已完成";
  assert.equal(edge.condition_expression.items[0].value, "计划中");
  assert.equal(plotEdgeEditSnapshot({ ...edge, condition_expression: null }).condition_expression, null);
});

test("连线回执核对书籍、记录、精确下一版、端点、类型与嵌套条件，忽略属性顺序和显示名", () => {
  const value = plotEdgeEditSnapshot(editedEdge);
  checkedPlotEdgeEdit(edge, { ...editedEdge, condition_expression: { op: "all", items: [editedEdge.condition_expression.items[0], { op: "not", item: { op: "exists", field: "reference.exists", value: null } }] } }, value);
  assert.equal(checkedPlotEdgeEdit(edge, editedEdge, value), editedEdge);
  checkedPlotEdgeEdit(edge, { ...editedEdge, source_title: "已改名", condition_expression: { items: editedEdge.condition_expression.items, op: "all" } }, value);
  for (const patch of [null, { id: "foreign" }, { novel_id: "foreign" }, { revision: 3 }, { revision: 5 }, { revision: "4" },
    { source: "other" }, { target: "node" }, { kind: "普通" }, { condition: "伪造条件" }, { condition_expression: null },
    { condition_expression: { op: "all", items: [...edge.condition_expression.items].reverse() } }]) {
    assert.throws(() => checkedPlotEdgeEdit(edge, patch && { ...editedEdge, ...patch }, value), /回执/);
  }
});

test("只有目标连线预期改变才保留逆操作，节点、端点、边或剧情线变动均失效", () => {
  const fresh = { ...edgeGraph, edges: [editedEdge] };
  assert.equal(canRetainPlotEdgeHistory(edgeGraph, fresh, editedEdge), true);
  for (const patch of [null, { novel_id: "other" }, { nodes: [] }, { nodes: [original, original] },
    { nodes: edgeGraph.nodes.map(node => ({ ...node, revision: node.revision + 1 })) }, { edges: [] }, { edges: [editedEdge, editedEdge] },
    { edges: [{ ...editedEdge, revision: 5 }] }, { edges: [{ ...editedEdge, novel_id: "foreign" }] }, { edges: [{ ...editedEdge, target: "missing" }] },
    { edges: [{ ...editedEdge, condition: "外窗改稿" }] }, { plot_lines: [] }]) {
    assert.equal(canRetainPlotEdgeHistory(edgeGraph, patch && { ...fresh, ...patch }, editedEdge), false);
  }
  const otherEdge = { ...edge, id: "another", source: "other", target: "node" };
  const before = { ...edgeGraph, edges: [edge, otherEdge] };
  assert.equal(canRetainPlotEdgeHistory(before, { ...fresh, edges: [otherEdge, editedEdge] }, editedEdge), true);
  assert.equal(canRetainPlotEdgeHistory(before, { ...fresh, edges: [{ ...otherEdge, condition: "另改" }, editedEdge] }, editedEdge), false);
});

test("连线、节点和布局按同一栈顺序往返，条件快照不被外部修改", () => {
  let history = advancePlotHistory({ past: [], future: [] }, { kind: "node", nodeId: original.id, value: plotNodeEditSnapshot(original) });
  const inverse = { kind: "edge", edgeId: edge.id, value: plotEdgeEditSnapshot(edge) };
  history = advancePlotHistory(history, inverse);
  inverse.value.condition_expression.items.length = 0;
  assert.equal(history.past[1].value.condition_expression.items.length, 2);
  history = advancePlotHistory(history, { kind: "edge", edgeId: edge.id, value: plotEdgeEditSnapshot(editedEdge) }, "undo");
  assert.equal(history.past.at(-1).kind, "node");
  assert.equal(history.future.at(-1).kind, "edge");
  history = advancePlotHistory(history, { kind: "layout", positions: {} });
  assert.deepEqual(history.future, []);
});

test("归属回执完整核对节点内容和下一版，只接受同书且恰好匹配的剧情线集合", () => {
  const node = { ...original, plot_lines: [{ id: "main", novel_id: "book" }, { id: "side", novel_id: "book" }] };
  const assigned = { ...node, revision: 5, plot_lines: [node.plot_lines[1]] };
  assert.deepEqual(plotMembershipIds(node), ["main", "side"]);
  assert.equal(checkedPlotMembership(node, assigned, ["side"]), assigned);
  for (const patch of [{ plot_lines: null }, { plot_lines: [] }, { plot_lines: [node.plot_lines[1], node.plot_lines[1]] },
    { plot_lines: [{ id: "side", novel_id: "other" }] }, { revision: 4 }, { author_notes: "不应改备注" }]) {
    assert.throws(() => checkedPlotMembership(node, { ...assigned, ...patch }, ["side"]));
  }
});

test("归属历史只容许目标成员与相应计数变化，其他节点归属或统计异常清空历史", () => {
  const main = { id: "main", novel_id: "book", revision: 2, node_count: 1 };
  const side = { id: "side", novel_id: "book", revision: 3, node_count: 0 };
  const node = { ...original, plot_lines: [main] };
  const another = { ...original, id: "other", plot_lines: [] };
  const before = { ...graph, nodes: [node, another], plot_lines: [main, side] };
  const assigned = { ...node, revision: 5, plot_lines: [side] };
  const current = { ...before, nodes: [assigned, another], plot_lines: [{ ...main, node_count: 0 }, { ...side, node_count: 1 }] };
  assert.equal(canRetainPlotMembershipHistory(before, current, assigned), true);
  for (const patch of [{ nodes: [assigned, { ...another, plot_lines: [main] }] }, { nodes: [node, another] },
    { plot_lines: [main, side] }, { plot_lines: [{ ...main, node_count: 0 }, { ...side, node_count: 2 }] }]) {
    assert.equal(canRetainPlotMembershipHistory(before, { ...current, ...patch }, assigned), false);
  }
});

test("节点操作快照只复制可写字段，四项备注、坐标与关联独立保留", () => {
  const snapshot = plotNodeEditSnapshot(original);
  assert.deepEqual(Object.keys(snapshot), ["title", "summary", "kind", "level", "status", "position", "author_notes", "agent_notes", "plot_logic", "creative_intent", "references"]);
  assert.deepEqual(snapshot.references, [{ target_type: "entity", target_id: "captain", relation: "参与", evidence: "旧证据" }]);
  snapshot.position.x = 80; snapshot.references[0].evidence = "新证据";
  assert.equal(original.position.x, 20);
  assert.equal(original.references[0].evidence, "旧证据");
  const legacy = { ...original };
  delete legacy.author_notes;
  assert.equal(plotNodeEditSnapshot(legacy).author_notes, "");
});

test("节点回执核对同书同记录、精确下一版与全部可写字段，忽略目标显示名", () => {
  const expected = plotNodeEditSnapshot(saved);
  assert.equal(checkedPlotNodeEdit(original, saved, expected), saved);
  checkedPlotNodeEdit(original, { ...saved, references: saved.references.map(reference => ({ ...reference, target_name: "已改名" })) }, expected);
  for (const patch of [null, { id: "other" }, { novel_id: "other" }, { revision: 4 }, { revision: 6 }, { revision: "5" },
    { title: "伪造标题" }, { author_notes: "伪造备注" }, { position: { x: 21, y: 30 } }, { references: [] }, { references: null }]) {
    assert.throws(() => checkedPlotNodeEdit(original, patch && { ...saved, ...patch }, expected), /回执/);
  }
});

test("混合操作历史按顺序最多 50 项，撤销重做保存逆操作，新操作清除重做", () => {
  const move = { kind: "layout", positions: { node: { x: 10, y: 20 } } };
  const edit = { kind: "node", nodeId: original.id, value: plotNodeEditSnapshot(original) };
  let history = advancePlotHistory({ past: [], future: [] }, move);
  history = advancePlotHistory(history, edit);
  edit.value.title = "修改外部对象";
  assert.equal(history.past[1].value.title, "归航");
  const inverse = { ...edit, value: plotNodeEditSnapshot(saved) };
  history = advancePlotHistory(history, inverse, "undo");
  assert.equal(history.past[0].kind, "layout");
  assert.equal(history.future[0].value.title, "返航");
  history = advancePlotHistory(history, edit, "redo");
  assert.equal(history.past.length, 2);
  assert.deepEqual(history.future, []);
  history = advancePlotHistory({ ...history, future: [inverse] }, move);
  assert.deepEqual(history.future, []);
  for (let index = 0; index < 70; index++) history = advancePlotHistory(history, move);
  assert.equal(history.past.length, 50);
});

test("刷新只有目标节点预期改变时保留混合历史，异书、版本、结构或其他节点变化均清空", () => {
  assert.equal(canRetainPlotHistory(graph, fresh, saved), true);
  for (const patch of [null, { novel_id: "other" }, { nodes: [] }, { nodes: [saved, saved] },
    { nodes: [{ ...saved, revision: 6 }] }, { nodes: [{ ...saved, summary: "外窗改稿" }] },
    { plot_lines: [] }, { plot_lines: [{ id: "line", revision: 3 }] }, { edges: [{ id: "edge", revision: 1 }] }]) {
    assert.equal(canRetainPlotHistory(graph, patch && { ...fresh, ...patch }, saved), false);
  }
  const other = { ...original, id: "other" };
  const before = { ...graph, nodes: [original, other] };
  assert.equal(canRetainPlotHistory(before, { ...fresh, nodes: [other, saved] }, saved), true);
  assert.equal(canRetainPlotHistory(before, { ...fresh, nodes: [{ ...other, revision: 5 }, saved] }, saved), false);
});
