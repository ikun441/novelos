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
const { plotNodeEditSnapshot, checkedPlotNodeEdit, advancePlotHistory, canRetainPlotHistory } = compile("plot-graph-history.ts", { "./plot-node-notes": notes });
const original = {
  id: "node", novel_id: "book", revision: 4, title: "归航", summary: "旧摘要", kind: "转折", level: "A", status: "草稿",
  position: { x: 20, y: 30 }, author_notes: "私有备注", agent_notes: "", plot_logic: "旧因果", creative_intent: "留白",
  references: [{ id: "reference", target_type: "entity", target_id: "captain", target_name: "船长", relation: "参与", evidence: "旧证据" }],
};
const saved = { ...original, revision: 5, title: "返航", summary: "新摘要", author_notes: "" };
const graph = { novel_id: "book", nodes: [original], edges: [], plot_lines: [{ id: "line", revision: 2 }] };
const fresh = { ...graph, nodes: [saved] };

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
