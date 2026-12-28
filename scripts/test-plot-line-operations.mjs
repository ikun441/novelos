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
const history = compile("plot-graph-history", { "./plot-node-notes": notes });
const edges = compile("plot-edge-operations", { "./plot-graph-history": history });
const lines = compile("plot-line-history", { "./plot-edge-operations": edges });
const { checkedPlotLineStructure, samePlotLineStructureGraph } = compile("plot-line-operations", { "./plot-edge-operations": edges, "./plot-line-history": lines });

const versions = compile("plot-line-versions", { "./plot-line-history": lines, "./plot-line-operations": { samePlotLineStructureGraph } });

function sample() {
  const line = { id: "line", novel_id: "book", name: "归航", kind: "主线", description: "航路", color: "#6B9B83", position: 2, node_count: 2, revision: 3, created_at: "line-created", updated_at: "line-updated" };
  const other = { ...line, id: "other-line", name: "支线", node_count: 1, revision: 4 };
  const node = { id: "first", novel_id: "book", revision: 8, title: "港口", summary: "说明", kind: "开端", level: "C", status: "草稿", author_notes: "作者保留", agent_notes: "协作保留", plot_logic: "逻辑", creative_intent: "意图", position: { x: 20, y: 30 }, references: [], plot_lines: [line, other], created_at: "node-created", updated_at: "node-updated" };
  const second = { ...node, id: "second", plot_lines: [line] };
  const edge = { id: "edge", novel_id: "book", revision: 2, source: "first", target: "second", kind: "普通", condition: "", condition_expression: null, created_at: "edge-created", updated_at: "edge-updated" };
  const before = structuredClone({ novel_id: "book", nodes: [node, second], edges: [edge], plot_lines: [line, other] });
  const inverse = { action: "restore", line_id: "line", version_id: "line-version", deleted_revision: 3, value: lines.plotLineEditSnapshot(line), members: [{ node_id: "first", version_id: "first-version", created_at: "first-link" }, { node_id: "second", version_id: "second-version", created_at: "second-link" }] };
  const deleted = { graph: { ...structuredClone(before), plot_lines: [other], nodes: before.nodes.map(node => ({ ...structuredClone(node), revision: node.revision + 1, updated_at: "deleted", plot_lines: node.plot_lines.filter(line => line.id !== "line") })) }, inverse };
  return JSON.parse(JSON.stringify({ before, deleted, command: { action: "delete", line_id: "line" }, line, other }));
}
function recoveredSample() {
  const fixture = sample();
  const restoredLine = { ...fixture.line, revision: 4, updated_at: "restored" };
  const restored = { graph: { ...structuredClone(fixture.deleted.graph), plot_lines: [fixture.other, restoredLine], nodes: fixture.deleted.graph.nodes.map(node => ({ ...structuredClone(node), revision: node.revision + 1, updated_at: "restored", plot_lines: [...node.plot_lines, restoredLine] })) }, inverse: fixture.command };
  return JSON.parse(JSON.stringify({ ...fixture, restored }));
}
function rejected(mutator) {
  const { before, deleted, command } = sample();
  mutator(deleted);
  assert.throws(() => checkedPlotLineStructure(before, deleted, command), /回执/);
}

test("剧情线结构删除接受完整成员与精确下一节点版本", () => {
  const { before, deleted, command } = sample();
  assert.deepEqual(checkedPlotLineStructure(before, deleted, command), deleted);
  deleted.graph.nodes.reverse(); deleted.inverse.members.reverse();
  assert.deepEqual(checkedPlotLineStructure(before, deleted, command), deleted);
  assert.equal(before.nodes[0].revision, 8);
});

test("剧情线结构恢复同 ID 及多线归属，不改变内容、备注或连线", () => {
  const { deleted, restored } = recoveredSample();
  assert.deepEqual(checkedPlotLineStructure(deleted.graph, restored, deleted.inverse), restored);
  for (const field of ["author_notes", "agent_notes", "plot_logic", "creative_intent", "title", "summary", "position", "references"]) {
    const changed = structuredClone(restored);
    changed.graph.nodes[0][field] = field === "position" ? { x: 2, y: 2 } : field === "references" ? [{ target_type: "entity", target_id: "unknown" }] : "覆盖";
    assert.throws(() => checkedPlotLineStructure(deleted.graph, changed, deleted.inverse), /回执/);
  }
});

test("空线创建产生删除逆操作，不改变原节点修订或其他剧情线", () => {
  const { deleted, line } = sample();
  const saved = { ...line, id: "new-line", revision: 1, node_count: 0 };
  const result = { graph: { ...structuredClone(deleted.graph), plot_lines: [...deleted.graph.plot_lines, saved] }, inverse: { action: "delete", line_id: saved.id } };
  const command = { action: "create", value: lines.plotLineEditSnapshot(saved) };
  assert.deepEqual(checkedPlotLineStructure(deleted.graph, result, command), result);
  for (const patch of [{ revision: 2 }, { id: "other-line" }, { node_count: 1 }, { name: "篡改" }]) {
    assert.throws(() => checkedPlotLineStructure(deleted.graph, { ...result, graph: { ...result.graph, plot_lines: [result.graph.plot_lines[0], { ...saved, ...patch }] } }, command), /回执/);
  }
});

test("删除回执拒绝跨书或不完整图与未知逆操作", () => {
  rejected(result => { result.graph.novel_id = "foreign"; });
  rejected(result => { result.graph.nodes = []; });
  rejected(result => { result.graph.edges = []; });
  rejected(result => { result.graph.plot_lines = null; });
  rejected(result => { result.inverse.action = "create"; });
  rejected(result => { result.inverse.extra = true; });
  rejected(result => { result.inverse.line_id = "foreign"; });
  rejected(result => { result.inverse.version_id = ""; });
  rejected(result => { result.inverse.deleted_revision = "3"; });
  rejected(result => { result.inverse.value.name = "篡改"; });
});

test("成员凭据拒绝遗漏、增加、重复节点、重复版本或未知字段", () => {
  rejected(result => { result.inverse.members.pop(); });
  rejected(result => { result.inverse.members.push({ ...result.inverse.members[0], node_id: "unknown" }); });
  rejected(result => { result.inverse.members[1].node_id = "first"; });
  rejected(result => { result.inverse.members[1].version_id = "first-version"; });
  rejected(result => { result.inverse.members[0].version_id = ""; });
  rejected(result => { result.inverse.members[0].created_at = ""; });
  rejected(result => { result.inverse.members[0].extra = true; });
  rejected(result => { result.inverse.members = null; });
});

test("删除必须只推进成员节点一版，不改变其创建时间或其他归属", () => {
  rejected(result => { result.graph.nodes[0].revision--; });
  rejected(result => { result.graph.nodes[0].revision++; });
  rejected(result => { result.graph.nodes[0].revision = "9"; });
  rejected(result => { result.graph.nodes[0].created_at = "changed"; });
  rejected(result => { result.graph.nodes[0].updated_at = ""; });
  rejected(result => { result.graph.nodes[0].plot_lines = []; });
  rejected(result => { result.graph.nodes[1].plot_lines.push(result.graph.plot_lines[0]); });
});

test("图校验拒绝成员数、重复成员、跨书成员或不一致的标签元数据", () => {
  const { before } = sample();
  for (const change of [
    graph => { graph.plot_lines[0].node_count = 1; },
    graph => { graph.nodes[0].plot_lines.push(graph.nodes[0].plot_lines[0]); },
    graph => { graph.nodes[0].plot_lines[0].novel_id = "foreign"; },
    graph => { graph.nodes[0].plot_lines[0].name = "伪造标签"; },
    graph => { graph.nodes[0].plot_lines[0].revision++; },
    graph => { graph.nodes[0].plot_lines[0].id = "unknown"; },
  ]) { const modified = structuredClone(before); change(modified); assert.equal(samePlotLineStructureGraph(modified, modified), false); }
});

test("图对比核对未改版元数据和全部时间戳，不只比较修订清单", () => {
  const { before } = sample();
  for (const change of [
    graph => { graph.plot_lines[0].description = "篡改"; graph.nodes.forEach(node => { node.plot_lines[0].description = "篡改"; }); },
    graph => { graph.nodes[0].created_at = "changed"; },
    graph => { graph.nodes[0].updated_at = "changed"; },
    graph => { graph.edges[0].created_at = "changed"; },
    graph => { graph.edges[0].updated_at = "changed"; },
  ]) { const modified = structuredClone(before); change(modified); assert.equal(samePlotLineStructureGraph(before, modified), false); }
  assert.equal(samePlotLineStructureGraph(before, null), false);
});

test("空线或受影响线必须具有合法元数据、颜色、排序与时间", () => {
  for (const patch of [{ name: "" }, { name: "x".repeat(121) }, { description: null }, { description: "x".repeat(4001) }, { kind: "伪造" }, { color: "purple" }, { position: -1 }, { position: true }, { position: 100001 }, { node_count: -1 }, { created_at: null }, { updated_at: "" }]) {
    const { before } = sample();
    before.plot_lines[0] = { ...before.plot_lines[0], ...patch };
    assert.equal(samePlotLineStructureGraph(before, before), false);
  }
});

test("恢复回执拒绝错误身份、修订、成员和逆操作字段", () => {
  const { deleted, restored } = recoveredSample();
  for (const change of [
    result => { result.inverse.line_id = "wrong"; },
    result => { result.inverse.extra = true; },
    result => { result.graph.plot_lines[1].revision = 5; },
    result => { result.graph.plot_lines[1].node_count = 1; },
    result => { result.graph.nodes[0].revision = 100; },
    result => { result.graph.nodes.pop(); },
  ]) { const modified = structuredClone(restored); change(modified); assert.throws(() => checkedPlotLineStructure(deleted.graph, modified, deleted.inverse), /回执/); }
});

test("空线删除携带显式空成员列表", () => {
  const { before, line } = sample();
  before.nodes = before.nodes.map(node => ({ ...node, plot_lines: [] }));
  before.plot_lines = [{ ...line, node_count: 0 }];
  const result = { graph: { ...structuredClone(before), plot_lines: [] }, inverse: { action: "restore", line_id: "line", version_id: "version", deleted_revision: 3, value: lines.plotLineEditSnapshot(line), members: [] } };
  checkedPlotLineStructure(before, result, { action: "delete", line_id: "line" });
  const malformed = structuredClone(result); delete malformed.inverse.members;
  assert.throws(() => checkedPlotLineStructure(before, malformed, { action: "delete", line_id: "line" }), /回执/);
});

test("回执命令和有界混合历史深拷贝成员凭据", () => {
  const { before, deleted, command } = sample();
  const checked = checkedPlotLineStructure(before, deleted, command);
  checked.inverse.members[0].version_id = "local";
  assert.equal(deleted.inverse.members[0].version_id, "first-version");
  let stack = history.advancePlotHistory({ past: [], future: [] }, { kind: "line-structure", command: deleted.inverse });
  stack.past[0].command.members[0].created_at = "local";
  assert.equal(deleted.inverse.members[0].created_at, "first-link");
  stack = history.advancePlotHistory(stack, { kind: "line", lineId: "line", value: lines.plotLineEditSnapshot(before.plot_lines[0]) });
  stack = history.advancePlotHistory(stack, { kind: "line-structure", command }, "undo");
  assert.equal(stack.future[0].kind, "line-structure");
  for (let index = 0; index < 55; index++) stack = history.advancePlotHistory(stack, { kind: "line-structure", command });
  assert.equal(stack.past.length, 50);
  assert.equal(stack.future.length, 0);
});

function versionSample() {
  const { before, line, deleted } = sample();
  const version = { ...lines.plotLineEditSnapshot(line), novel_id: line.novel_id, created_at: "archived", id: "history", line_id: line.id, revision: 2, name: "旧名称", source: "update" };
  return { before, line, version, deleted, saved: { ...line, name: version.name, revision: 4, updated_at: "restored" } };
}

test("持久剧情线历史按版本排序、深拷贝且不接受越书和异常身份", () => {
  const { line, version } = versionSample();
  const older = { ...version, id: "older", revision: 1 };
  const result = versions.checkedPlotLineVersions("book", [older, version], line);
  assert.deepEqual(result.map(item => item.revision), [2, 1]);
  result[0].name = "local";
  assert.equal(version.name, "旧名称");
  for (const change of [{ novel_id: "other" }, { line_id: "unknown" }, { revision: 3 }, { revision: true }, { source: "unknown" }, { members: [] }]) {
    assert.throws(() => versions.checkedPlotLineVersions("book", [{ ...version, ...change }], line), /历史/);
  }
});

test("持久剧情线历史拒绝重复版本、非法元数据与不完整记录", () => {
  const { line, version } = versionSample();
  assert.throws(() => versions.checkedPlotLineVersions("book", [version, version], line), /历史/);
  assert.throws(() => versions.checkedPlotLineVersions("book", [version, { ...version, id: "another" }], line), /历史/);
  for (const change of [{ name: " " }, { kind: "bogus" }, { color: "red" }, { position: -1 }, { position: 0.5 }, { description: null }, { created_at: "" }]) {
    assert.throws(() => versions.checkedPlotLineVersions("book", [{ ...version, ...change }], line), /历史/);
  }
  assert.throws(() => versions.checkedPlotLineVersions("book", [null], line), /历史/);
  assert.throws(() => versions.checkedPlotLineVersions("book", {}), /历史/);
});

test("已删剧情线列表只接受唯一剧情线的删除版本", () => {
  const { version } = versionSample();
  const deleted = { ...version, source: "delete" };
  assert.deepEqual(versions.checkedPlotLineVersions("book", [deleted]), [deleted]);
  assert.throws(() => versions.checkedPlotLineVersions("book", [version]), /历史/);
  assert.throws(() => versions.checkedPlotLineVersions("book", [deleted, { ...deleted, id: "other", revision: 1 }]), /历史/);
});

test("恢复活动剧情线只改变元数据，保持全部节点和当前多线归属", () => {
  const { before, version, saved } = versionSample();
  const expected = versions.checkedPlotLineVersionRestore(before, version, saved);
  assert.equal(expected.plot_lines[0].name, "旧名称");
  assert.equal(expected.nodes[0].plot_lines[0].name, "旧名称");
  assert.equal(expected.nodes[0].revision, before.nodes[0].revision);
  assert.equal(expected.nodes[0].author_notes, before.nodes[0].author_notes);
  assert.equal(expected.nodes[0].plot_lines.length, 2);
  assert.equal(before.plot_lines[0].name, "归航");
});

test("恢复已删剧情线为空线，不能混入成员或假修订", () => {
  const { deleted, version, line } = versionSample();
  const tombstone = { ...version, source: "delete", revision: 3 };
  const saved = { ...line, name: version.name, revision: 4, node_count: 0 };
  const expected = versions.checkedPlotLineVersionRestore(deleted.graph, tombstone, saved);
  assert.deepEqual(expected.nodes, deleted.graph.nodes);
  for (const change of [{ revision: 3 }, { revision: 5 }, { node_count: 1 }, { id: "other" }, { novel_id: "other" }]) {
    assert.throws(() => versions.checkedPlotLineVersionRestore(deleted.graph, tombstone, { ...saved, ...change }), /回执/);
  }
});

test("持久恢复核对当前创建时间、元数据、计数和完整图", () => {
  const { before, version, saved } = versionSample();
  for (const change of [{ name: "意外修改" }, { kind: "人物线" }, { description: "其他说明" }, { color: "#abcdef" }, { position: 99 }, { node_count: 0 }, { created_at: "other" }, { updated_at: "" }]) {
    assert.throws(() => versions.checkedPlotLineVersionRestore(before, version, { ...saved, ...change }), /回执/);
  }
  const invalid = structuredClone(before);
  invalid.nodes[0].plot_lines[0].name = "未同步名称";
  assert.throws(() => versions.checkedPlotLineVersionRestore(invalid, version, saved), /回执/);
});
