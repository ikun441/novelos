import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { setImmediate as flush } from "node:timers/promises";
import { compileFunction } from "node:vm";
import * as icons from "lucide-react";
import { isValidElement } from "react";
import * as jsxRuntime from "react/jsx-runtime";
import ts from "typescript";

function compile(fileName) {
  const source = readFileSync(new URL("../src/" + fileName, import.meta.url), "utf8");
  const compiled = ts.transpileModule(source, {
    fileName, reportDiagnostics: true,
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX },
  });
  assert.deepEqual(compiled.diagnostics, []);
  const run = compileFunction(compiled.outputText, ["require", "exports", "fetch"]);
  return (dependencies = {}, request = () => assert.fail("意外请求")) => {
    const exports = {};
    run(name => {
      assert.ok(Object.hasOwn(dependencies, name), name);
      return dependencies[name];
    }, exports, request);
    return exports;
  };
}

const library = compile("lib/plot-node-copy.ts");
const workspace = compile("components/plot-graph-workspace.tsx");
const viewport = compile("lib/plot-graph-viewport.ts")();
const layout = compile("lib/plot-graph-layout.ts")();
const notes = compile("lib/plot-node-notes.ts")();
const operations = compile("lib/plot-graph-history.ts")({ "./plot-node-notes": notes });
const edgeOperations = compile("lib/plot-edge-operations.ts")({ "./plot-graph-history": operations });
const lineHistory = compile("lib/plot-line-history.ts")({ "./plot-edge-operations": edgeOperations });
const lineOperations = compile("lib/plot-line-operations.ts")({ "./plot-edge-operations": edgeOperations, "./plot-line-history": lineHistory });
const lineVersions = compile("lib/plot-line-versions.ts")({ "./plot-line-history": lineHistory, "./plot-line-operations": lineOperations });
const nodeOperations = compile("lib/plot-node-operations.ts")({ "./plot-graph-history": operations, "./plot-edge-operations": edgeOperations });
const foreshadowingLinks = compile("lib/foreshadowing-links.ts")();
const lines = ["主线", "悬疑线"].map(name => ({ id: name, novel_id: "北/岸 ?", name, kind: name, description: "原说明", color: "#6B9B83", position: 0, created_at: "created", updated_at: "updated", node_count: 1, revision: 1 }));
const source = {
  novel_id: "北/岸 ?", id: "节点/甲#", revision: 8, title: "归航", summary: "海上相遇", kind: "转折", level: "A", status: "草稿",
  position: { x: 30, y: 40 }, plot_lines: lines,
  references: [{ id: "ref", target_type: "entity", target_id: "captain", target_name: "船长", relation: "关联剧情", evidence: "" }],
  author_notes: "作者", agent_notes: "助手", plot_logic: "因果", creative_intent: "意图", created_at: "node-created", updated_at: "node-updated",
};
const other = { ...source, id: "other", title: "另一节点", plot_lines: [], references: [] };
const copy = { ...source, id: "copy", title: "归航（副本）", revision: 1, position: { x: 42, y: 52 } };
const graph = { novel_id: source.novel_id, nodes: [source, other], edges: [], plot_lines: lines };
const expanded = { ...graph, nodes: [other, copy, source], plot_lines: lines.map(line => ({ ...line, node_count: 2 })) };
const created = () => Response.json(copy, { status: 201 });
const copyReceipt = () => ({ graph: expanded, inverse: { action: "delete", node_id: copy.id } });
const signal = new AbortController().signal;

function deferred() {
  let release, fail;
  const promise = new Promise((resolve, reject) => { release = resolve; fail = reject; });
  return { promise, release, fail };
}

const sourceEdge = { id: "连线/甲#", novel_id: source.novel_id, revision: 3, source: source.id, target: other.id,
  source_title: source.title, target_title: other.title, kind: "条件", condition: "旧条件", created_at: "edge-created", updated_at: "edge-updated",
  condition_expression: { op: "all", items: [{ op: "equals", field: "node.status", value: "计划中" }, { op: "not", item: { op: "exists", field: "reference.exists", value: null } }] } };
const graphWithEdge = { ...graph, edges: [sourceEdge] };
const replaceEdge = (snapshot, saved) => ({ ...snapshot, edges: snapshot.edges.map(edge => edge.id === saved.id ? saved : edge) });
const edgeConditionInput = view => view.render().find(item => item.props.className === "plot-edge-condition")?.props;
function changeEdge(view, condition = "新条件") {
  view.find("编辑剧情连线").onClick();
  edgeConditionInput(view).onChange({ target: { value: condition } });
}

test("连线新建、删除与编辑共享逆操作栈，恢复保持 ID 并使用新墓碑", async () => {
  const createdEdge = { ...sourceEdge, revision: 1, condition: "", condition_expression: null, kind: "普通" };
  const createdGraph = { ...graph, edges: [createdEdge] };
  const deleteCommand = { action: "delete", edge_id: createdEdge.id };
  const recovery = { action: "restore", edge_id: createdEdge.id, version_id: "墓碑1", deleted_revision: 1, value: operations.plotEdgeEditSnapshot(createdEdge) };
  const restored = { ...createdEdge, revision: 2 };
  const restoredGraph = { ...graph, edges: [restored] };
  const edited = { ...restored, condition: "新条件", revision: 3 };
  const editedGraph = { ...graph, edges: [edited] };
  const undoneEdit = { ...restored, revision: 4 };
  const undoneGraph = { ...graph, edges: [undoneEdit] };
  const nextRecovery = { ...recovery, version_id: "墓碑4", deleted_revision: 4 };
  const recoveredGraph = { ...graph, edges: [{ ...createdEdge, revision: 5 }] };
  const view = await board([], [createdGraph, graph, restoredGraph, editedGraph, undoneGraph, graph, recoveredGraph, graph], [], [], [], {
    edgeResponses: [edited, undoneEdit], structureResponses: [
      { graph: createdGraph, inverse: deleteCommand }, { graph, inverse: recovery },
      { graph: restoredGraph, inverse: deleteCommand }, { graph, inverse: nextRecovery },
      { graph: recoveredGraph, inverse: deleteCommand }, { graph, inverse: { ...nextRecovery, version_id: "墓碑5", deleted_revision: 5 } },
    ],
  });
  view.find("添加连线").onClick(); view.find("保存连线").onClick(); await flush();
  assert.equal(view.find("撤销操作").disabled, false);
  assert.match(view.structures[0].path, /edge-operations$/);
  assert.deepEqual(JSON.parse(view.structures[0].body).expected, edgeOperations.plotGraphRevisions(graph));
  view.find("撤销操作").onClick(); await flush();
  assert.deepEqual(JSON.parse(view.structures[1].body).operation, deleteCommand);
  view.find("重做操作").onClick(); await flush();
  assert.deepEqual(JSON.parse(view.structures[2].body).operation, recovery);
  changeEdge(view); view.find("保存连线").onClick(); await flush();
  view.find("撤销操作").onClick(); await flush();
  view.find("删除剧情连线").onClick(); await flush();
  assert.equal(view.find("重做操作").disabled, true);
  assert.equal(view.find("撤销操作").disabled, false);
  assert.deepEqual(JSON.parse(view.structures[3].body).expected.edge_revisions, { [createdEdge.id]: 4 });
  view.find("撤销操作").onClick(); await flush();
  assert.deepEqual(JSON.parse(view.structures[4].body).operation, nextRecovery);
  assert.equal(view.find("重做操作").disabled, false);
  view.find("重做操作").onClick(); await flush();
  assert.deepEqual(JSON.parse(view.structures[5].body).expected.edge_revisions, { [createdEdge.id]: 5 });
});

test("连线结构保存即时互斥、在途禁用，异常回执保留表单和草稿基线", async () => {
  const pending = deferred();
  const createdEdge = { ...sourceEdge, revision: 1, condition: "", condition_expression: null, kind: "普通" };
  const createdGraph = { ...graph, edges: [createdEdge] };
  const view = await board([], [createdGraph], [], [], [], { structureResponses: [pending.promise] });
  view.find("添加连线").onClick();
  const action = view.find("保存连线"); action.onClick(); action.onClick();
  assert.equal(view.structures.length, 1);
  assert.equal(view.find("自动布局").disabled, true);
  assert.equal(view.render().find(item => item.props.className === "plot-edge-form").props.inert, true);
  pending.release({ graph: { ...createdGraph, novel_id: "foreign" }, inverse: { action: "delete", edge_id: createdEdge.id } });
  await flush();
  assert.ok(view.find("保存连线"));
  assert.equal(view.find("撤销操作").disabled, true);
  assert.match(view.messages.at(-1), /回执/);
  view.find("保存连线").onClick(); await flush();
  assert.equal(view.structures.length, 1);
  assert.match(view.messages.at(-1), /取消连线草稿/);
});

test("连线结构 409 清旧历史且保留草稿，不自动重复提交", async () => {
  const pending = deferred();
  const edited = { ...source, revision: 9, title: "先编辑节点" };
  const before = replaceNode(graph, edited);
  const newer = replaceNode(before, { ...edited, revision: 10 });
  const view = await board([], [before, newer], [], [], [edited], { structureResponses: [pending.promise] });
  changeTitle(view, edited.title); view.find("保存节点").onClick(); await flush();
  view.find("添加连线").onClick(); view.find("保存连线").onClick();
  pending.fail(new Error("409 图已变化")); await flush();
  assert.ok(view.find("保存连线"));
  assert.equal(view.find("撤销操作").disabled, true);
  assert.equal(view.find("重做操作").disabled, true);
  view.find("保存连线").onClick(); await flush();
  assert.equal(view.structures.length, 1);
});

test("连线结构确认已写但刷新失败明确已保存，不留可重试草稿", async () => {
  const failed = deferred();
  const createdEdge = { ...sourceEdge, revision: 1, condition: "", condition_expression: null, kind: "普通" };
  const view = await board([], [failed.promise], [], [], [], { structureResponses: [{ graph: { ...graph, edges: [createdEdge] }, inverse: { action: "delete", edge_id: createdEdge.id } }] });
  view.find("添加连线").onClick(); view.find("保存连线").onClick(); await flush();
  failed.fail(new Error("刷新失败")); await flush();
  assert.match(view.messages.at(-1), /已保存.*刷新失败.*无需再次提交/);
  assert.equal(view.find("保存连线"), undefined);
  assert.equal(view.find("撤销操作").disabled, true);
});

test("连线结构写入和刷新期间卸载会取消等待并忽略迟到结果", async () => {
  for (const phase of ["write", "refresh"]) {
    const pending = deferred();
    const createdEdge = { ...sourceEdge, revision: 1, condition: "", condition_expression: null, kind: "普通" };
    const receipt = { graph: { ...graph, edges: [createdEdge] }, inverse: { action: "delete", edge_id: createdEdge.id } };
    const view = await board([], phase === "refresh" ? [pending.promise] : [], [], [], [], { structureResponses: [phase === "write" ? pending.promise : receipt] });
    view.find("添加连线").onClick(); view.find("保存连线").onClick(); await flush();
    const messages = [...view.messages], reads = view.reads.length;
    view.unmount();
    assert.equal(view.structures[0].signal.aborted, true);
    pending.release(phase === "write" ? receipt : receipt.graph); await flush();
    assert.deepEqual(view.messages, messages);
    assert.equal(view.reads.length, reads);
  }
});

test("连线结构在途切书，旧回执不能修改新书或解锁新布局", async () => {
  const pending = deferred(), layoutPending = deferred();
  const newGraph = { ...graph, novel_id: "new-book", plot_lines: [], nodes: [{ ...source, id: "new-node", novel_id: "new-book", plot_lines: [] }] };
  const view = await board([], [newGraph], [], [layoutPending.promise], [], { structureResponses: [pending.promise] });
  view.find("添加连线").onClick(); view.find("保存连线").onClick();
  view.changeBook("new-book"); await flush();
  assert.equal(view.structures[0].signal.aborted, true);
  view.find("自动布局").onClick();
  pending.release({ graph, inverse: { action: "delete", edge_id: "late" } }); await flush();
  assert.equal(view.find("自动布局").disabled, true);
  assert.equal(view.active(), "new-node");
  assert.deepEqual(view.messages, []);
  layoutPending.release(layoutReceipt(newGraph)); await flush();
  assert.equal(view.find("自动布局").disabled, false);
});

test("节点、连线及布局混合撤销按当前 revision 保存，嵌套条件和备注均保留", async () => {
  const editedNode = { ...source, title: "返航", revision: 9 };
  const nodeGraph = replaceNode(graphWithEdge, editedNode);
  const edited = { ...sourceEdge, condition: "新条件", revision: 4 };
  const editedGraph = replaceEdge(nodeGraph, edited);
  const arranged = layoutReceipt(editedGraph);
  const undoneLayout = layoutReceipt(arranged, positionsOf(editedGraph));
  const undoneEdge = { ...sourceEdge, revision: 5 };
  const undoneEdgeGraph = replaceEdge(undoneLayout, undoneEdge);
  const undoneNode = { ...source, revision: 12 };
  const undoneNodeGraph = replaceNode(undoneEdgeGraph, undoneNode);
  const redoneNode = { ...editedNode, revision: 13 };
  const redoneNodeGraph = replaceNode(undoneNodeGraph, redoneNode);
  const redoneEdge = { ...edited, revision: 6 };
  const view = await board([], [nodeGraph, editedGraph, undoneEdgeGraph, undoneNodeGraph, redoneNodeGraph, replaceEdge(redoneNodeGraph, redoneEdge)], [],
    [arranged, undoneLayout], [editedNode, undoneNode, redoneNode], { initialGraph: graphWithEdge, edgeResponses: [edited, undoneEdge, redoneEdge] });
  changeTitle(view, "返航"); view.find("保存节点").onClick(); await flush();
  changeEdge(view); view.find("保存连线").onClick(); await flush();
  assert.deepEqual(JSON.parse(view.edgeEdits[0].body), { ...operations.plotEdgeEditSnapshot(edited), revision: 3 });
  assert.equal(view.edgeEdits[0].path, "/plot-edges/" + encodeURIComponent(sourceEdge.id));
  view.find("自动布局").onClick(); await flush();
  for (let index = 0; index < 3; index++) { view.find("撤销操作").onClick(); await flush(); }
  assert.deepEqual(JSON.parse(view.edgeEdits[1].body), { ...operations.plotEdgeEditSnapshot(sourceEdge), revision: 4 });
  assert.deepEqual(JSON.parse(view.edits[1].body), { ...operations.plotNodeEditSnapshot(source), revision: 11 });
  assert.equal(view.find("撤销操作").disabled, true);
  for (let index = 0; index < 2; index++) { view.find("重做操作").onClick(); await flush(); }
  assert.deepEqual(JSON.parse(view.edgeEdits[2].body), { ...operations.plotEdgeEditSnapshot(edited), revision: 5 });
  assert.equal(view.find("重做操作").disabled, false);
  assert.match(view.messages.at(-1), /已重做连线编辑/);
});

test("连线编辑即时互斥，回执和整图刷新完成前锁定表单、缩放及其他写入", async () => {
  const pending = deferred(), reload = deferred();
  const edited = { ...sourceEdge, condition: "新条件", revision: 4 };
  const view = await board([], [reload.promise], [], [], [], { initialGraph: graphWithEdge, edgeResponses: [pending.promise] });
  changeEdge(view);
  const action = view.find("保存连线");
  action.onClick(); action.onClick();
  assert.equal(view.edgeEdits.length, 1);
  assert.equal(view.render().find(item => item.props.className === "plot-edge-form").props.inert, true);
  assert.equal(view.find("放大剧情图").disabled, true);
  assert.equal(view.find("编辑剧情连线").disabled, true);
  pending.release(edited); await flush();
  action.onClick(); assert.equal(view.edgeEdits.length, 1);
  assert.deepEqual(view.messages, []);
  reload.release(replaceEdge(graphWithEdge, edited)); await flush();
  assert.equal(view.find("撤销操作").disabled, false);
  assert.equal(edgeConditionInput(view), undefined);
  assert.equal(view.messages.at(-1), "剧情连线已更新。");
});

test("连线异常回执保留草稿，只读刷新后清空历史，不自动重发", async () => {
  for (const patch of [{ novel_id: "foreign" }, { id: "foreign" }, { revision: 5 }, { condition: "错误条件" }, { condition_expression: null }]) {
    const view = await board([], [graphWithEdge], [], [], [], { initialGraph: graphWithEdge, edgeResponses: [{ ...sourceEdge, condition: "新条件", revision: 4, ...patch }] });
    changeEdge(view); view.find("保存连线").onClick(); await flush();
    assert.equal(edgeConditionInput(view).value, "新条件");
    assert.match(view.messages.at(-1), /回执/);
    assert.equal(view.edgeEdits.length, 1);
    assert.equal(view.find("撤销操作").disabled, true);
  }
});

test("连线确认写入但刷新失败时明确已保存，禁止重发且不创建逆操作", async () => {
  const reload = deferred(), edited = { ...sourceEdge, condition: "新条件", revision: 4 };
  const view = await board([], [reload.promise], [], [], [], { initialGraph: graphWithEdge, edgeResponses: [edited] });
  changeEdge(view); view.find("保存连线").onClick(); await flush();
  reload.fail(new Error("读取失败")); await flush();
  assert.equal(view.edgeEdits.length, 1);
  assert.match(view.messages.at(-1), /连线已保存.*刷新失败.*无需再次提交/);
  assert.equal(view.find("撤销操作").disabled, true);
  assert.equal(edgeConditionInput(view), undefined);
});

test("连线写入后其他节点或结构已变化，保存成功但不保留失效混合历史", async () => {
  const edited = { ...sourceEdge, condition: "新条件", revision: 4 };
  const changed = { ...replaceEdge(graphWithEdge, edited), nodes: [{ ...source, revision: 9 }, other] };
  const view = await board([], [changed], [], [], [], { initialGraph: graphWithEdge, edgeResponses: [edited] });
  changeEdge(view); view.find("保存连线").onClick(); await flush();
  assert.match(view.messages.at(-1), /另有变化.*清空/);
  assert.equal(view.find("撤销操作").disabled, true);
});

test("连线撤销遇到外窗改稿冲突，只刷新不重试并清空失效历史", async () => {
  const pending = deferred(), edited = { ...sourceEdge, condition: "新条件", revision: 4 };
  const fresh = replaceEdge(graphWithEdge, edited);
  const newer = replaceEdge(fresh, { ...edited, revision: 5, condition: "外窗条件" });
  const view = await board([], [fresh, newer], [], [], [], { initialGraph: graphWithEdge, edgeResponses: [edited, pending.promise] });
  changeEdge(view); view.find("保存连线").onClick(); await flush();
  view.find("撤销操作").onClick(); pending.fail(new Error("409 版本冲突")); await flush();
  assert.equal(JSON.parse(view.edgeEdits[1].body).revision, 4);
  assert.equal(view.edgeEdits.length, 2);
  assert.match(view.messages.at(-1), /409/);
  assert.equal(view.find("撤销操作").disabled, true);
  assert.equal(view.find("重做操作").disabled, true);
});

test("连线保存与刷新期间卸载，取消请求且丢弃迟到通知和历史", async () => {
  for (const stage of ["write", "refresh"]) {
    const pending = deferred(), edited = { ...sourceEdge, condition: "新条件", revision: 4 };
    const view = await board([], stage === "refresh" ? [pending.promise] : [], [], [], [],
      { initialGraph: graphWithEdge, edgeResponses: [stage === "write" ? pending.promise : edited] });
    changeEdge(view); view.find("保存连线").onClick(); await flush();
    const signal = view.edgeEdits[0].signal;
    view.unmount();
    assert.equal(signal.aborted, true);
    pending.release(stage === "write" ? edited : replaceEdge(graphWithEdge, edited)); await flush();
    assert.deepEqual(view.messages, []);
    assert.equal(view.find("撤销操作").disabled, true);
  }
});

test("节点草稿或未保存剧情线归属阻止打开连线编辑，切书清理连线草稿", async () => {
  const nextGraph = { ...graphWithEdge, novel_id: "next", plot_lines: lines.map(line => ({ ...line, novel_id: "next" })), nodes: graphWithEdge.nodes.map(node => ({ ...node, novel_id: "next" })), edges: [{ ...sourceEdge, novel_id: "next" }] };
  const view = await board([], [nextGraph], [], [], [], { initialGraph: graphWithEdge });
  view.find("编辑节点").onClick();
  assert.equal(view.find("编辑剧情连线"), undefined);
  assert.equal(edgeConditionInput(view), undefined);
  view.find("关闭节点编辑").onClick();
  const check = view.checks()[0]; check.onChange({ target: { checked: !check.checked } });
  view.find("编辑剧情连线").onClick(); assert.equal(edgeConditionInput(view), undefined);
  check.onChange({ target: { checked: check.checked } });
  changeEdge(view); assert.equal(edgeConditionInput(view).value, "新条件");
  view.changeBook("next"); await flush();
  assert.equal(edgeConditionInput(view), undefined);
  assert.equal(view.find("撤销操作").disabled, true);
});

test("切书终止旧连线请求，迟到结果不能覆盖或解除新书布局保存锁", async () => {
  const first = deferred(), second = deferred();
  const edited = { ...sourceEdge, condition: "新条件", revision: 4 };
  const nextGraph = { ...graphWithEdge, novel_id: "next", plot_lines: lines.map(line => ({ ...line, novel_id: "next" })), nodes: graphWithEdge.nodes.map(node => ({ ...node, novel_id: "next" })), edges: [{ ...sourceEdge, novel_id: "next" }] };
  const view = await board([], [nextGraph], [], [second.promise], [], { initialGraph: graphWithEdge, edgeResponses: [first.promise] });
  changeEdge(view); view.find("保存连线").onClick();
  const oldSignal = view.edgeEdits[0].signal;
  view.changeBook("next"); await flush();
  assert.equal(oldSignal.aborted, true);
  assert.equal(edgeConditionInput(view), undefined);
  view.find("自动布局").onClick();
  first.release(edited); await flush();
  assert.equal(view.find("放大剧情图").disabled, true);
  assert.deepEqual(view.messages, []);
  second.release(layoutReceipt(nextGraph)); await flush();
  assert.equal(view.find("放大剧情图").disabled, false, JSON.stringify({ messages: view.messages, layouts: view.layouts }));
  assert.equal(view.find("撤销操作").disabled, false);
  assert.equal(view.messages.length, 1);
});

test("连线草稿发生冲突后保持原 revision，不用只读刷新抬升基线", async () => {
  const pending = deferred();
  const updated = { ...sourceEdge, condition: "外窗条件", revision: 4 };
  const view = await board([], [replaceEdge(graphWithEdge, updated)], [], [], [], { initialGraph: graphWithEdge, edgeResponses: [pending.promise] });
  changeEdge(view); view.find("保存连线").onClick();
  pending.fail(new Error("409 版本冲突")); await flush();
  assert.equal(edgeConditionInput(view).value, "新条件");
  view.find("保存连线").onClick(); await flush();
  assert.equal(view.edgeEdits.length, 1);
  assert.match(view.messages.at(-1), /版本已变化/);
});

function membershipGraph(snapshot, ids) {
  const original = snapshot.nodes.find(node => node.id === source.id);
  const previous = new Set(original.plot_lines.map(line => line.id));
  const next = new Set(ids);
  const saved = { ...original, revision: original.revision + 1, plot_lines: snapshot.plot_lines.filter(line => next.has(line.id)) };
  return { ...replaceNode(snapshot, saved), plot_lines: snapshot.plot_lines.map(line => ({ ...line,
    node_count: line.node_count + Number(next.has(line.id)) - Number(previous.has(line.id)) })) };
}

test("剧情线归属撤销重做使用最新节点版本，新的勾选保存清空重做", async () => {
  const saved = membershipGraph(graph, [lines[1].id]);
  const undone = membershipGraph(saved, lines.map(line => line.id));
  const redone = membershipGraph(undone, [lines[1].id]);
  const back = membershipGraph(redone, lines.map(line => line.id));
  const fork = membershipGraph(back, [lines[0].id]);
  const snapshots = [saved, undone, redone, back, fork];
  const view = await board([], [...snapshots], [], [], snapshots.map(snapshot => snapshot.nodes.find(node => node.id === source.id)));
  view.checks()[0].onChange(); view.find("保存剧情线归属").onClick(); await flush();
  view.find("撤销操作").onClick(); await flush();
  view.find("重做操作").onClick(); await flush();
  assert.deepEqual(JSON.parse(view.edits[2].body), { revision: 10, plot_line_ids: [lines[1].id] });
  view.find("撤销操作").onClick(); await flush();
  view.checks()[1].onChange(); view.find("保存剧情线归属").onClick(); await flush();
  assert.deepEqual(JSON.parse(view.edits[4].body), { revision: 12, plot_line_ids: [lines[0].id] });
  assert.equal(view.find("重做操作").disabled, true);
  assert.deepEqual(view.checks().map(check => check.checked), [true, false]);
});

test("归属保存即时互斥并核对整图刷新，在途请求锁住选择、布局和还原", async () => {
  const pending = deferred(), reload = deferred();
  const saved = membershipGraph(graph, [lines[1].id]);
  const view = await board([], [reload.promise], [], [], [pending.promise]);
  view.checks()[0].onChange();
  const action = view.find("保存剧情线归属"); action.onClick(); action.onClick();
  assert.equal(view.edits.length, 1);
  assert.ok(view.checks().every(check => check.disabled));
  assert.equal(view.find("还原剧情线勾选").disabled, true);
  assert.equal(view.find("自动布局").disabled, true);
  pending.release(saved.nodes.find(node => node.id === source.id)); await flush();
  action.onClick(); assert.equal(view.edits.length, 1);
  assert.deepEqual(view.messages, []);
  reload.release(saved); await flush();
  assert.equal(view.find("撤销操作").disabled, false);
  assert.equal(view.find("还原剧情线勾选"), undefined);
});

test("归属异常回执保留勾选与基线，不重发、不创建逆操作", async () => {
  const saved = membershipGraph(graph, [lines[1].id]).nodes.find(node => node.id === source.id);
  for (const patch of [{ novel_id: "foreign" }, { revision: 8 }, { plot_lines: [] }, { author_notes: "被改写" }]) {
    const view = await board([], [graph], [], [], [{ ...saved, ...patch }]);
    view.checks()[0].onChange(); view.find("保存剧情线归属").onClick(); await flush();
    assert.deepEqual(view.checks().map(check => check.checked), [false, true]);
    assert.equal(view.find("还原剧情线勾选").disabled, false);
    assert.equal(view.find("撤销操作").disabled, true);
    assert.equal(view.edits.length, 1);
    assert.match(view.messages.at(-1), /回执/);
  }
});

test("归属 409 后刷新不抬升草稿基线，明确还原后才使用新节点版本", async () => {
  const pending = deferred();
  const newer = replaceNode(graph, { ...source, title: "外窗改名", revision: 9 });
  const saved = membershipGraph(newer, [lines[1].id]);
  const view = await board([], [newer, saved], [], [], [pending.promise, saved.nodes.find(node => node.id === source.id)]);
  view.checks()[0].onChange(); view.find("保存剧情线归属").onClick();
  pending.fail(new Error("409 节点版本冲突")); await flush();
  assert.deepEqual(view.checks().map(check => check.checked), [false, true]);
  view.find("保存剧情线归属").onClick(); await flush();
  assert.equal(view.edits.length, 1);
  assert.match(view.messages.at(-1), /版本已变化.*还原/);
  view.find("还原剧情线勾选").onClick();
  assert.deepEqual(view.checks().map(check => check.checked), [true, true]);
  view.checks()[0].onChange(); view.find("保存剧情线归属").onClick(); await flush();
  assert.equal(JSON.parse(view.edits[1].body).revision, 9);
  assert.equal(view.find("撤销操作").disabled, false);
});

test("归属确认写入但刷新失败明确已保存，不把旧数据显示为可撤销", async () => {
  const reload = deferred();
  const saved = membershipGraph(graph, [lines[1].id]).nodes.find(node => node.id === source.id);
  const view = await board([], [reload.promise], [], [], [saved]);
  view.checks()[0].onChange(); view.find("保存剧情线归属").onClick(); await flush();
  reload.fail(new Error("刷新失败")); await flush();
  assert.match(view.messages.at(-1), /归属已保存.*刷新失败.*无需再次提交/);
  assert.equal(view.edits.length, 1);
  assert.equal(view.find("撤销操作").disabled, true);
});

test("归属保存及刷新中卸载，取消请求并忽略迟到回调", async () => {
  const saved = membershipGraph(graph, [lines[1].id]);
  for (const stage of ["write", "refresh"]) {
    const pending = deferred();
    const view = await board([], stage === "refresh" ? [pending.promise] : [], [], [], [stage === "write" ? pending.promise : saved.nodes.find(node => node.id === source.id)]);
    view.checks()[0].onChange(); view.find("保存剧情线归属").onClick(); await flush();
    const signal = view.edits[0].signal;
    view.unmount(); assert.equal(signal.aborted, true);
    pending.release(stage === "write" ? saved.nodes.find(node => node.id === source.id) : saved); await flush();
    assert.deepEqual(view.messages, []);
  }
});

test("归属旧请求迟到不能解锁新书在途布局，切书清理原勾选草稿", async () => {
  const first = deferred(), second = deferred();
  const nextGraph = { ...graph, novel_id: "next", plot_lines: [], nodes: [{ ...other, novel_id: "next", plot_lines: [] }] };
  const view = await board([], [nextGraph], [], [second.promise], [first.promise]);
  view.checks()[0].onChange(); view.find("保存剧情线归属").onClick();
  const signal = view.edits[0].signal;
  view.changeBook("next"); await flush();
  assert.equal(signal.aborted, true);
  assert.equal(view.find("还原剧情线勾选"), undefined);
  view.find("自动布局").onClick();
  first.release(membershipGraph(graph, [lines[1].id]).nodes.find(node => node.id === source.id)); await flush();
  assert.equal(view.find("自动布局").disabled, true);
  assert.deepEqual(view.messages, []);
  second.release(layoutReceipt(nextGraph)); await flush();
  assert.equal(view.find("自动布局").disabled, false);
  assert.equal(view.messages.length, 1);
});

test("未保存归属阻止切节点和筛选，显式还原或往返勾选不写 API", async () => {
  const view = await board([]);
  view.checks()[0].onChange();
  view.node(other.id).onClick(); view.filter().onValueChange("悬疑线");
  assert.equal(view.active(), source.id);
  assert.equal(view.filter().value, "all");
  view.find("还原剧情线勾选").onClick();
  view.checks()[0].onChange(); view.checks()[0].onChange();
  assert.equal(view.find("还原剧情线勾选"), undefined);
  assert.equal(view.find("保存剧情线归属").disabled, true);
  assert.deepEqual(view.edits, []);
});

test("未保存归属阻止剧情线编辑和删除图结构，显式还原后恢复入口", async () => {
  const view = await board([], [], [], [], [], { initialGraph: graphWithEdge });
  view.filter().onValueChange("主线");
  view.checks()[0].onChange();
  const labels = ["新增剧情线", "编辑剧情线", "删除剧情线", "删除节点", "删除剧情连线", "编辑剧情连线"];
  for (const label of labels) {
    assert.equal(view.find(label).disabled, true, label);
    view.find(label).onClick();
  }
  await flush();
  assert.equal(view.find("取消编辑"), undefined);
  assert.equal(view.active(), source.id);
  assert.deepEqual(view.edits, []);
  assert.deepEqual(view.edgeEdits, []);
  assert.equal(view.find("还原剧情线勾选").disabled, false);
  view.find("还原剧情线勾选").onClick();
  for (const label of labels) assert.equal(view.find(label).disabled, false, label);
});

test("归属撤销遇到外窗版本冲突，只读刷新后清空两个方向的旧历史", async () => {
  const pending = deferred();
  const saved = membershipGraph(graph, [lines[1].id]);
  const node = saved.nodes.find(node => node.id === source.id);
  const newer = replaceNode(saved, { ...node, revision: node.revision + 1, title: "外窗改稿" });
  const view = await board([], [saved, newer], [], [], [node, pending.promise]);
  view.checks()[0].onChange(); view.find("保存剧情线归属").onClick(); await flush();
  view.find("撤销操作").onClick();
  pending.fail(new Error("409 节点版本冲突")); await flush();
  assert.deepEqual(JSON.parse(view.edits[1].body), { revision: 9, plot_line_ids: operations.plotMembershipIds(source) });
  assert.equal(view.find("撤销操作").disabled, true);
  assert.equal(view.find("重做操作").disabled, true);
  assert.equal(view.edits.length, 2);
  assert.match(view.messages.at(-1), /409/);
});

test("仅对同书已保存节点发起请求，校验路径与版本；不采信串书、原 ID 或残缺回执", async () => {
  let requests = 0;
  const client = library({}, async () => { requests++; return created(); });
  for (const id of ["", " ", ".", "..", "书\0"]) {
    await assert.rejects(client.requestPlotNodeCopy(id, { ...source, novel_id: id }, signal));
    await assert.rejects(client.requestPlotNodeCopy(source.novel_id, { ...source, id }, signal));
  }
  await assert.rejects(client.requestPlotNodeCopy("other", source, signal));
  for (const revision of [0, -1, 2.5, "8", Number.MAX_SAFE_INTEGER + 1]) {
    await assert.rejects(client.requestPlotNodeCopy(source.novel_id, { ...source, revision }, signal), /版本/);
  }
  assert.equal(requests, 0);
  for (const invalid of [null, { ...copy, id: source.id }, { ...copy, novel_id: "other" }, { ...copy, id: "" },
    { ...copy, revision: 0 }, { ...copy, plot_lines: null }]) {
    const { requestPlotNodeCopy } = library({}, async () => Response.json(invalid, { status: 201 }));
    assert.equal((await requestPlotNodeCopy(source.novel_id, source, signal)).status, "unknown");
  }
});

function elements(value) {
  if (Array.isArray(value)) return value.flatMap(elements);
  return isValidElement(value) ? [value, ...elements(value.props.children)] : [];
}

function words(value) {
  if (Array.isArray(value)) return value.map(words).join("");
  return isValidElement(value) ? words(value.props.children) : String(value ?? "");
}

function mount(create) {
  let index = 0;
  const slots = [];
  const effects = [];
  function useState(initial) {
    const slot = index++;
    if (slot === slots.length) slots.push(typeof initial === "function" ? initial() : initial);
    return [slots[slot], next => { slots[slot] = typeof next === "function" ? next(slots[slot]) : next; }];
  }
  function memoize(make, deps) {
    const slot = index++;
    if (!slots[slot] || deps.some((value, position) => !Object.is(slots[slot].deps[position], value))) {
      slots[slot] = { value: make(), deps };
    }
    return slots[slot].value;
  }
  const component = create({
    useState, useMemo: memoize, useId: () => "hint", useRef: initial => useState({ current: initial })[0],
    useCallback: (callback, deps) => memoize(() => callback, deps),
    useEffect(effect, deps) {
      const cleanup = useState({ current: null })[0];
      memoize(() => effects.push(() => { cleanup.current?.(); cleanup.current = effect(); }), deps);
    },
  });
  function render() {
    index = 0;
    const tree = component();
    if (!effects.length) return elements(tree);
    effects.splice(0).forEach(effect => effect());
    return render();
  }
  render();
  return { render, unmount: () => slots.forEach(slot => { if (typeof slot?.current === "function") slot.current(); }) };
}


function startNodeCreation(view) {
  view.find("添加节点").onClick();
  titleInput(view).onChange({ target: { value: "新节点" } });
}

function newNodeFixture() {
  const saved = { ...source, id: "new-node", title: "新节点", summary: "", kind: "自定义", level: "C", status: "草稿", revision: 1,
    position: { x: 60, y: 18 }, references: [], plot_lines: [], ...notes.readPlotNodeNotes() };
  const created = { ...graph, nodes: [...graph.nodes, saved] };
  const remove = { action: "delete", node_id: saved.id };
  const recovery = { action: "restore", node_id: saved.id, version_id: "node-tombstone", deleted_revision: 1,
    value: operations.plotNodeEditSnapshot(saved), plot_line_ids: [], edges: [] };
  return { saved, created, remove, recovery };
}

test("节点创建与删除往返保留结构逆操作，并与节点编辑及布局混合排序", async () => {
  const { saved, created, remove, recovery } = newNodeFixture();
  const edited = { ...saved, revision: 2, title: "返航节点" };
  const editedGraph = replaceNode(created, edited);
  const arranged = layoutReceipt(editedGraph);
  const node = arranged.nodes.find(node => node.id === saved.id);
  const deleted = { ...arranged, nodes: arranged.nodes.filter(node => node.id !== saved.id) };
  const restore = { ...recovery, deleted_revision: node.revision, value: operations.plotNodeEditSnapshot(node) };
  const restored = replaceNode(arranged, { ...node, revision: node.revision + 1 });
  const undoneLayout = layoutReceipt(restored, positionsOf(editedGraph));
  const undoneEdit = { ...saved, revision: node.revision + 3 };
  const undone = replaceNode(undoneLayout, undoneEdit);
  const baseline = { ...undone, nodes: undone.nodes.filter(node => node.id !== saved.id) };
  const view = await board([], [created, editedGraph, deleted, restored, undone, baseline], [], [arranged, undoneLayout], [edited, undoneEdit], {
    nodeStructureResponses: [{ graph: created, inverse: remove }, { graph: deleted, inverse: restore },
      { graph: restored, inverse: remove }, { graph: baseline, inverse: { ...recovery, deleted_revision: undoneEdit.revision } }],
  });
  startNodeCreation(view); view.find("保存节点").onClick(); await flush();
  changeTitle(view, edited.title); view.find("保存节点").onClick(); await flush();
  view.find("自动布局").onClick(); await flush();
  const oldWindow = globalThis.window;
  globalThis.window = { confirm: () => true };
  try { view.find("删除节点").onClick(); await flush(); }
  finally { globalThis.window = oldWindow; }
  for (let index = 0; index < 4; index++) { view.find("撤销操作").onClick(); await flush(); }
  assert.equal(view.find("撤销操作").disabled, true);
  assert.equal(view.find("重做操作").disabled, false, JSON.stringify({ messages: view.messages, nodeStructures: view.nodeStructures, edits: view.edits }));
  assert.deepEqual(JSON.parse(view.nodeStructures[2].body).operation, restore);
  assert.equal(JSON.parse(view.nodeStructures[3].body).expected.node_revisions[saved.id], undoneEdit.revision);
  assert.equal(JSON.parse(view.edits[1].body).revision, undoneEdit.revision - 1);
});

test("节点创建即时互斥并冻结整图基线，409和异常回执后保留草稿且不重复POST", async () => {
  const { created, remove } = newNodeFixture();
  for (const failure of [new Error("409 图发生变化"), { graph: created, inverse: { ...remove, node_id: "wrong" } }]) {
    const pending = deferred();
    const newer = failure instanceof Error ? { ...graph, nodes: graph.nodes.map(node => ({ ...node, revision: node.revision + 1 })) } : created;
    const view = await board([], [newer], [], [], [], { nodeStructureResponses: [pending.promise] });
    startNodeCreation(view);
    const save = view.find("保存节点"); save.onClick(); save.onClick();
    assert.equal(view.nodeStructures.length, 1);
    if (failure instanceof Error) pending.fail(failure); else pending.release(failure);
    await flush();
    assert.equal(titleInput(view).value, "新节点");
    assert.equal(view.find("撤销操作").disabled, true);
    view.find("保存节点").onClick(); await flush();
    assert.equal(view.nodeStructures.length, 1);
  }
});

test("节点结构已确认写入但刷新失败关闭草稿，避免再次提交", async () => {
  const { created, remove } = newNodeFixture();
  const reload = deferred();
  const view = await board([], [reload.promise], [], [], [], { nodeStructureResponses: [{ graph: created, inverse: remove }] });
  startNodeCreation(view); view.find("保存节点").onClick(); await flush();
  reload.fail(new Error("刷新失败")); await flush();
  assert.equal(titleInput(view), undefined);
  assert.match(view.messages.at(-1), /已保存.*刷新失败.*无需再次提交/);
  assert.equal(view.find("撤销操作").disabled, true);
});

test("节点结构提交或刷新期间卸载取消等待，不接纳迟到写入", async () => {
  const { created, remove } = newNodeFixture();
  for (const phase of ["write", "refresh"]) {
    const pending = deferred();
    const receipt = { graph: created, inverse: remove };
    const view = await board([], phase === "refresh" ? [pending.promise] : [], [], [], [], {
      nodeStructureResponses: [phase === "write" ? pending.promise : receipt],
    });
    startNodeCreation(view); view.find("保存节点").onClick(); await flush();
    const messages = [...view.messages], reads = view.reads.length;
    view.unmount();
    assert.equal(view.nodeStructures[0].signal.aborted, true);
    pending.release(phase === "write" ? receipt : created); await flush();
    assert.deepEqual(view.messages, messages);
    assert.equal(view.reads.length, reads);
  }
});

test("节点结构在途切书不会污染新书或解锁新请求", async () => {
  const { created, remove } = newNodeFixture();
  const pending = deferred(), layoutPending = deferred();
  const newGraph = { ...graph, novel_id: "new-book", plot_lines: [], nodes: [{ ...source, id: "new-node", novel_id: "new-book", plot_lines: [] }] };
  const view = await board([], [newGraph], [], [layoutPending.promise], [], { nodeStructureResponses: [pending.promise] });
  startNodeCreation(view); view.find("保存节点").onClick();
  view.changeBook("new-book"); await flush();
  assert.equal(view.nodeStructures[0].signal.aborted, true);
  view.find("自动布局").onClick();
  pending.release({ graph: created, inverse: remove }); await flush();
  assert.equal(view.find("自动布局").disabled, true);
  assert.deepEqual(view.messages, []);
  layoutPending.release(layoutReceipt(newGraph)); await flush();
  assert.equal(view.find("自动布局").disabled, false);
});

async function board(responses, graphs = [], history = [], layoutResponses = [], nodeResponses = [], { initialGraph = graph, edgeResponses = [], structureResponses = [], nodeStructureResponses = [], lineResponses = [], lineStructureResponses = [], lineHistories = [], deletedLines = [], lineHistoryResponses = [] } = {}) {
  const writes = [], reads = [], messages = [], layouts = [], edits = [], edgeEdits = [], structures = [], nodeStructures = [], lineEdits = [], lineStructures = [], lineRestores = [];
  const snapshots = [initialGraph, ...graphs];
  let novelId = source.novel_id;
  async function api(path, options) {
    if (options) {
      if (path.endsWith("/node-operations")) {
        nodeStructures.push({ path, ...options });
        if (JSON.parse(options.body).operation.action === "duplicate") {
          writes.push({ path, ...options });
          const response = responses.shift();
          if (response instanceof Error) throw response;
          return response;
        }
        return nodeStructureResponses.shift();
      }
      if (path.startsWith("/plot-lines/") && path.endsWith("/restore")) { lineRestores.push({ path, ...options }); return lineHistoryResponses.shift(); }
      if (path.endsWith("/line-operations")) { lineStructures.push({ path, ...options }); return lineStructureResponses.shift(); }
      if (path.endsWith("/edge-operations")) { structures.push({ path, ...options }); return structureResponses.shift(); }
      if (path.startsWith("/plot-lines/") || (path.startsWith("/novels/") && path.endsWith("/plot-lines"))) { lineEdits.push({ path, ...options }); return lineResponses.shift(); }
      if (path.startsWith("/plot-nodes/")) { edits.push({ path, ...options }); return nodeResponses.shift(); }
      if (path.startsWith("/plot-edges/")) { edgeEdits.push({ path, ...options }); return edgeResponses.shift(); }
      assert.match(path, /plot-graph\/(layout|positions)$/);
      layouts.push({ path, ...options });
      return layoutResponses.shift();
    }
    reads.push(path);
    if (path.endsWith("/plot-graph")) return snapshots.shift() ?? initialGraph;
    if (path.endsWith("/analysis")) return { unreachable_node_ids: [], cycle_node_ids: [], conditional_edges_without_text: [], invalid_condition_edge_ids: [] };
    if (path.startsWith("/plot-lines/") && path.endsWith("/history")) return lineHistories.shift() ?? [];
    if (path.endsWith("/plot-lines/deleted-history")) return deletedLines;
    if (path.endsWith("/history")) return history;
    return [];
  }
  const view = mount(react => {
    const { PlotGraphWorkspace } = workspace({
      react, "react/jsx-runtime": jsxRuntime, "lucide-react": icons, "@/lib/api": { api },
      "@/lib/foreshadowing-links": foreshadowingLinks, "@/lib/plot-graph-history": operations, "@/lib/plot-edge-operations": edgeOperations, "@/lib/plot-node-operations": nodeOperations, "@/lib/plot-line-history": lineHistory, "@/lib/plot-line-operations": lineOperations, "@/lib/plot-line-versions": lineVersions, "@/lib/plot-graph-layout": layout, "@/lib/plot-graph-viewport": viewport, "./plot-graph-viewport.css": {}, "@/lib/plot-graph-export": {}, "@/lib/plot-node-notes": notes,
      "@/components/create-button": { CreateButton: "button" }, "@/components/liquid-glass/glass-select": { GlassSelect: "select" },
      "@/components/plot-levels": { PlotLevelSettings: "settings", PlotLevelBadge: "badge", PlotLevelSelect: "level" },
      "@/components/plot-node-notes": { PlotNodeNotesPanel: "notes" },
    });
    return () => PlotGraphWorkspace({ novelId, onNotify: message => messages.push(message) });
  });
  await flush();
  const find = label => view.render().find(({ type, props }) => props["aria-label"] === label ||
    (type === "button" && words(props.children) === label) || (type === "select" && words(props.label) === label))?.props;
  const checks = () => view.render().filter(item => item.props.type === "checkbox").map(item => item.props);
  const active = () => view.render().find(item => item.props.className === "plot-node plot-node-live active")?.props["data-plot-node"];
  const filter = () => find("按剧情线筛选");
  const canvas = () => view.render().find(item => item.props.className === "plot-canvas plot-canvas-live")?.props;
  const node = identifier => view.render().find(item => item.props["data-plot-node"] === identifier)?.props;
  return { ...view, find, checks, filter, active, canvas, node, writes, reads, messages, edits, edgeEdits, structures, nodeStructures, lineEdits, lineStructures, lineRestores,
    changeBook: identifier => { novelId = identifier; view.render(); }, copyButton: () => find("复制节点"), layouts };
}

const lineNameInput = view => view.render().find(item => item.props.maxLength === 120)?.props;

function lineStructureFixture() {
  const saved = { ...lines[0], id: "new-line", name: "新线", kind: "主线", description: "", revision: 1, node_count: 0, position: 2 };
  const created = { ...graph, plot_lines: [...lines, saved] };
  const remove = { action: "delete", line_id: saved.id };
  const recover = { action: "restore", line_id: saved.id, version_id: "line-version", deleted_revision: 1,
    value: lineHistory.plotLineEditSnapshot(saved), members: [] };
  return { saved, created, remove, recover };
}
function startLineCreation(view) {
  view.find("新增剧情线").onClick();
  lineNameInput(view).onChange({ target: { value: "新线" } });
}
async function deleteLine(view) {
  const previous = globalThis.window;
  globalThis.window = { confirm: () => true };
  try { view.find("删除剧情线").onClick(); await flush(); }
  finally { globalThis.window = previous; }
}

test("剧情线创建与编辑共用混合栈，撤销重做保留原 ID 并按当前版本编辑", async () => {
  const { saved, created, remove, recover } = lineStructureFixture();
  const edited = { ...saved, name: "新名称", revision: 2 };
  const editedGraph = graphWithLine(created, edited);
  const undone = { ...saved, revision: 3 };
  const undoneGraph = graphWithLine(created, undone);
  const recovery = { ...recover, deleted_revision: 3 };
  const restored = { ...saved, revision: 4 };
  const restoredGraph = graphWithLine(created, restored);
  const redone = { ...edited, revision: 5 };
  const view = await board([], [created, editedGraph, undoneGraph, graph, restoredGraph, graphWithLine(created, redone)], [], [], [], {
    lineStructureResponses: [{ graph: created, inverse: remove }, { graph, inverse: recovery }, { graph: restoredGraph, inverse: remove }],
    lineResponses: [edited, undone, redone],
  });
  startLineCreation(view); view.find("创建剧情线").onClick(); await flush();
  assert.equal(view.find("撤销操作").disabled, false);
  assert.equal(view.filter().value, saved.id);
  assert.equal(lineNameInput(view), undefined);
  assert.deepEqual(JSON.parse(view.lineStructures[0].body).expected, edgeOperations.plotGraphRevisions(graph));
  view.find("编辑剧情线").onClick(); lineNameInput(view).onChange({ target: { value: "新名称" } });
  view.find("保存剧情线").onClick(); await flush();
  view.find("撤销操作").onClick(); await flush();
  assert.equal(JSON.parse(view.lineEdits[1].body).revision, 2);
  view.find("撤销操作").onClick(); await flush();
  assert.deepEqual(JSON.parse(view.lineStructures[1].body).operation, remove);
  assert.equal(view.filter().value, "all");
  view.find("重做操作").onClick(); await flush();
  assert.deepEqual(JSON.parse(view.lineStructures[2].body).operation, recovery);
  view.find("重做操作").onClick(); await flush();
  assert.equal(JSON.parse(view.lineEdits[2].body).revision, 4);
  assert.equal(view.filter().value, saved.id);
  assert.equal(view.find("重做操作").disabled, true);
});

test("删除现有剧情线后撤销恢复成员，重做复用新墓碑", async () => {
  const target = lines[0];
  const deletedGraph = { ...graph, plot_lines: [lines[1]], nodes: graph.nodes.map(node => node.id === source.id
    ? { ...node, revision: node.revision + 1, updated_at: "deleted", plot_lines: [lines[1]] } : node) };
  const recovery = { action: "restore", line_id: target.id, version_id: "deleted-line-v1", deleted_revision: 1,
    value: lineHistory.plotLineEditSnapshot(target), members: [{ node_id: source.id, version_id: "member-v8", created_at: "linked" }] };
  const restoredLine = { ...target, revision: 2, updated_at: "restored" };
  const restoredGraph = graphWithLine({ ...graph, nodes: graph.nodes.map(node => node.id === source.id
    ? { ...node, revision: node.revision + 2, updated_at: "restored" } : node) }, restoredLine);
  const deletedAgain = { ...deletedGraph, nodes: deletedGraph.nodes.map(node => node.id === source.id
    ? { ...node, revision: node.revision + 2, updated_at: "deleted-again" } : node) };
  const view = await board([], [deletedGraph, restoredGraph, deletedAgain], [], [], [], { lineStructureResponses: [
    { graph: deletedGraph, inverse: recovery }, { graph: restoredGraph, inverse: { action: "delete", line_id: target.id } },
    { graph: deletedAgain, inverse: { ...recovery, version_id: "deleted-line-v2", deleted_revision: 2, members: [{ ...recovery.members[0], version_id: "member-v10" }] } },
  ] });
  view.filter().onValueChange(target.id); await deleteLine(view);
  assert.equal(view.find("撤销操作").disabled, false);
  assert.equal(view.filter().value, "all");
  view.find("撤销操作").onClick(); await flush();
  assert.deepEqual(JSON.parse(view.lineStructures[1].body).operation, recovery);
  assert.equal(view.filter().value, target.id);
  assert.match(view.messages.at(-1), /已撤销剧情线结构/);
  view.find("重做操作").onClick(); await flush();
  assert.deepEqual(JSON.parse(view.lineStructures[2].body).operation, { action: "delete", line_id: target.id });
  assert.equal(view.find("重做操作").disabled, true);
  assert.equal(view.find("撤销操作").disabled, false);
});

test("剧情线结构写入和刷新即时互斥，重复点击不增加命令", async () => {
  const { created, remove } = lineStructureFixture();
  const pending = deferred(), reload = deferred();
  const view = await board([], [reload.promise], [], [], [], { lineStructureResponses: [pending.promise] });
  startLineCreation(view); const submit = view.find("创建剧情线"); submit.onClick(); submit.onClick();
  assert.equal(view.lineStructures.length, 1);
  assert.equal(view.render().find(item => item.props.className === "plot-line-form").props.inert, true);
  assert.equal(view.find("自动布局").disabled, true);
  pending.release({ graph: created, inverse: remove }); await flush();
  assert.equal(view.find("新增剧情线").disabled, true);
  submit.onClick(); assert.equal(view.lineStructures.length, 1);
  reload.release(created); await flush();
  assert.equal(view.find("撤销操作").disabled, false);
});

test("剧情线结构异常回执或409保留草稿且只读刷新不抬升创建基线", async () => {
  for (const failure of ["receipt", "conflict"]) {
    const { created, remove } = lineStructureFixture();
    const pending = deferred();
    const view = await board([], [created], [], [], [], { lineStructureResponses: [pending.promise] });
    startLineCreation(view); view.find("创建剧情线").onClick();
    if (failure === "receipt") pending.release({ graph: created, inverse: { ...remove, line_id: "wrong" } });
    else pending.fail(new Error("409 清单已变化"));
    await flush();
    assert.equal(lineNameInput(view).value, "新线");
    assert.equal(view.find("撤销操作").disabled, true);
    view.find("创建剧情线").onClick(); await flush();
    assert.equal(view.lineStructures.length, 1);
    assert.match(view.messages.at(-1), /取消剧情线草稿/);
  }
});

test("确认结构写入后刷新失败不会保留错误逆操作或允许重复创建", async () => {
  const { created, remove } = lineStructureFixture();
  const failed = deferred();
  const view = await board([], [failed.promise], [], [], [], { lineStructureResponses: [{ graph: created, inverse: remove }] });
  startLineCreation(view); view.find("创建剧情线").onClick(); await flush();
  failed.fail(new Error("刷新失败")); await flush();
  assert.equal(lineNameInput(view), undefined);
  assert.equal(view.find("撤销操作").disabled, true);
  assert.match(view.messages.at(-1), /已保存.*刷新失败.*无需再次提交/);
  assert.equal(view.lineStructures.length, 1);
});

test("剧情线结构刷新若另有无版本元数据变化则清空会话历史", async () => {
  const { created, remove } = lineStructureFixture();
  const changed = { ...created, plot_lines: created.plot_lines.map(line => line.id === "new-line" ? { ...line, description: "外窗变化" } : line) };
  const view = await board([], [changed], [], [], [], { lineStructureResponses: [{ graph: created, inverse: remove }] });
  startLineCreation(view); view.find("创建剧情线").onClick(); await flush();
  assert.equal(view.find("撤销操作").disabled, true);
  assert.match(view.messages.at(-1), /另有变化.*已清空/);
});

test("结构请求中切书中止等待，旧回执不污染新书或解除新请求互斥", async () => {
  const { created, remove } = lineStructureFixture();
  const pending = deferred(), layoutPending = deferred();
  const newGraph = { ...graph, novel_id: "new-book", plot_lines: [], nodes: [{ ...source, id: "new-node", novel_id: "new-book", plot_lines: [] }] };
  const view = await board([], [newGraph], [], [layoutPending.promise], [], { lineStructureResponses: [pending.promise] });
  startLineCreation(view); view.find("创建剧情线").onClick();
  view.changeBook("new-book"); await flush();
  assert.equal(view.lineStructures[0].signal.aborted, true);
  assert.equal(lineNameInput(view), undefined);
  view.find("自动布局").onClick();
  pending.release({ graph: created, inverse: remove }); await flush();
  assert.deepEqual(view.messages, []);
  assert.equal(view.find("自动布局").disabled, true);
  layoutPending.release(layoutReceipt(newGraph)); await flush();
  assert.equal(view.find("自动布局").disabled, false);
});

test("结构写入或刷新中离页忽略迟到结果", async () => {
  for (const phase of ["write", "refresh"]) {
    const { created, remove } = lineStructureFixture();
    const pending = deferred(), reload = deferred();
    const view = await board([], [reload.promise], [], [], [], { lineStructureResponses: [pending.promise] });
    startLineCreation(view); view.find("创建剧情线").onClick();
    if (phase === "refresh") { pending.release({ graph: created, inverse: remove }); await flush(); }
    view.unmount();
    assert.equal(view.lineStructures[0].signal.aborted, true);
    pending.release({ graph: created, inverse: remove }); reload.release(created); await flush();
    assert.deepEqual(view.messages, []);
  }
});
function changeLine(view, name = "主线新名") {
  view.filter().onValueChange(lines[0].id);
  view.find("编辑剧情线").onClick();
  lineNameInput(view).onChange({ target: { value: name } });
}
function graphWithLine(snapshot, saved) {
  return { ...snapshot, plot_lines: snapshot.plot_lines.map(line => line.id === saved.id ? saved : line),
    nodes: snapshot.nodes.map(node => ({ ...node, plot_lines: node.plot_lines.map(line => line.id === saved.id ? saved : line) })) };
}

test("剧情线编辑与布局共享顺序，撤销重做按当前版本保留节点及归属", async () => {
  const saved = { ...lines[0], name: "主线新名", revision: 2 };
  const editedGraph = graphWithLine(graph, saved);
  const arranged = layoutReceipt(editedGraph);
  const restoredLayout = layoutReceipt(arranged, positionsOf(graph));
  const undone = { ...lines[0], revision: 3 };
  const undoneGraph = graphWithLine(restoredLayout, undone);
  const redone = { ...saved, revision: 4 };
  const view = await board([], [editedGraph, undoneGraph, graphWithLine(undoneGraph, redone)], [], [arranged, restoredLayout], [], { lineResponses: [saved, undone, redone] });
  changeLine(view); view.find("保存剧情线").onClick(); await flush();
  assert.equal(view.find("撤销操作").disabled, false);
  assert.deepEqual(JSON.parse(view.lineEdits[0].body), { ...lineHistory.plotLineEditSnapshot(saved), revision: 1 });
  view.find("自动布局").onClick(); await flush();
  view.find("撤销操作").onClick(); await flush();
  view.find("撤销操作").onClick(); await flush();
  assert.deepEqual(JSON.parse(view.lineEdits[1].body), { ...lineHistory.plotLineEditSnapshot(lines[0]), revision: 2 });
  assert.equal(view.find("重做操作").disabled, false);
  view.find("重做操作").onClick(); await flush();
  assert.equal(JSON.parse(view.lineEdits[2].body).revision, 3);
  assert.equal(view.filter().value, lines[0].id);
  assert.match(view.messages.at(-1), /重做剧情线编辑/);
});

test("剧情线保存和刷新都即时互斥，表单inert且筛选删除和二次保存被锁定", async () => {
  const pending = deferred(), reload = deferred();
  const saved = { ...lines[0], name: "主线新名", revision: 2 };
  const view = await board([], [reload.promise], [], [], [], { lineResponses: [pending.promise] });
  changeLine(view); const action = view.find("保存剧情线"); action.onClick(); action.onClick();
  assert.equal(view.lineEdits.length, 1);
  assert.equal(view.filter().disabled, true);
  assert.equal(view.find("删除剧情线").disabled, true);
  assert.equal(view.render().find(item => item.props.className === "plot-line-form").props.inert, true);
  pending.release(saved); await flush();
  assert.equal(view.find("自动布局").disabled, true);
  action.onClick(); assert.equal(view.lineEdits.length, 1);
  reload.release(graphWithLine(graph, saved)); await flush();
  assert.equal(view.find("自动布局").disabled, false);
});

test("剧情线异常回执与409保留草稿并冻结原版本，刷新不会把更新变成新建", async () => {
  for (const failure of ["receipt", "conflict", "deleted"]) {
    const pending = deferred();
    const newer = failure === "deleted" ? { ...graph, plot_lines: [lines[1]], nodes: graph.nodes.map(node => ({ ...node, plot_lines: [] })) }
      : graphWithLine(graph, { ...lines[0], revision: 2, name: "外窗名称" });
    const view = await board([], [newer], [], [], [], { lineResponses: [pending.promise] });
    changeLine(view); view.find("保存剧情线").onClick();
    if (failure === "receipt") pending.release({ ...lines[0], revision: 2, name: "错误名称" });
    else pending.fail(new Error(failure === "deleted" ? "404 目标已删除" : "409 版本冲突"));
    await flush();
    assert.equal(lineNameInput(view).value, "主线新名");
    assert.equal(view.find("撤销操作").disabled, true);
    view.find("保存剧情线").onClick(); await flush();
    assert.equal(view.lineEdits.length, 1);
    assert.match(view.messages.at(-1), /取消剧情线草稿/);
  }
});

test("剧情线确认已写但刷新失败关闭草稿，未知结果且刷新失败禁止重复新建", async () => {
  const failed = deferred();
  const saved = { ...lines[0], name: "主线新名", revision: 2 };
  const view = await board([], [failed.promise], [], [], [], { lineResponses: [saved] });
  changeLine(view); view.find("保存剧情线").onClick(); await flush();
  failed.fail(new Error("刷新失败")); await flush();
  assert.equal(lineNameInput(view), undefined);
  assert.match(view.messages.at(-1), /已保存.*刷新失败.*无需再次提交/);
  assert.equal(view.find("撤销操作").disabled, true);
  const post = deferred(), reload = deferred();
  const creation = await board([], [reload.promise], [], [], [], { lineStructureResponses: [post.promise] });
  creation.find("新增剧情线").onClick(); lineNameInput(creation).onChange({ target: { value: "新线" } });
  creation.find("创建剧情线").onClick(); post.fail(new Error("回执丢失")); await flush();
  reload.fail(new Error("仍不可读")); await flush();
  creation.find("创建剧情线").onClick(); await flush();
  assert.equal(creation.lineStructures.length, 1);
  assert.equal(lineNameInput(creation).value, "新线");
  assert.match(creation.messages.at(-1), /重新载入.*勿重复提交/);
});

test("剧情线编辑写入或刷新中卸载会中止等待，迟到回执不能改草稿或通知", async () => {
  for (const phase of ["write", "refresh"]) {
    const pending = deferred(), saved = { ...lines[0], name: "主线新名", revision: 2 };
    const view = await board([], phase === "refresh" ? [pending.promise] : [], [], [], [], { lineResponses: [phase === "write" ? pending.promise : saved] });
    changeLine(view); view.find("保存剧情线").onClick(); await flush();
    const messages = [...view.messages], reads = view.reads.length;
    view.unmount(); assert.equal(view.lineEdits[0].signal.aborted, true);
    pending.release(phase === "write" ? saved : graphWithLine(graph, saved)); await flush();
    assert.deepEqual(view.messages, messages); assert.equal(view.reads.length, reads);
  }
});

test("切书清空剧情线草稿，旧请求迟到不能解除新书保存锁", async () => {
  const pending = deferred(), layoutPending = deferred();
  const newGraph = { ...graph, novel_id: "new-book", plot_lines: [], nodes: [{ ...source, id: "new-node", novel_id: "new-book", plot_lines: [] }] };
  const view = await board([], [newGraph], [], [layoutPending.promise], [], { lineResponses: [pending.promise] });
  changeLine(view); view.find("保存剧情线").onClick(); view.changeBook("new-book"); await flush();
  assert.equal(lineNameInput(view), undefined); assert.equal(view.lineEdits[0].signal.aborted, true);
  view.find("自动布局").onClick(); pending.release({ ...lines[0], revision: 2, name: "主线新名" }); await flush();
  assert.equal(view.find("自动布局").disabled, true); assert.deepEqual(view.messages, []);
  layoutPending.release(layoutReceipt(newGraph)); await flush();
  assert.equal(view.find("自动布局").disabled, false);
});

test("复制与节点编辑共享撤销顺序，重做恢复原副本而不是再次复制源节点", async () => {
  const edited = { ...copy, title: "副本新标题", revision: 2 };
  const editedGraph = { ...expanded, nodes: expanded.nodes.map(node => node.id === copy.id ? edited : node) };
  const undone = { ...copy, revision: 3 };
  const undoneGraph = { ...expanded, nodes: expanded.nodes.map(node => node.id === copy.id ? undone : node) };
  const restored = { ...undone, revision: 4 };
  const restoredGraph = { ...expanded, nodes: expanded.nodes.map(node => node.id === copy.id ? restored : node) };
  const recovery = { action: "restore", node_id: copy.id, version_id: "copy-tombstone", deleted_revision: 3,
    value: operations.plotNodeEditSnapshot(copy), plot_line_ids: lines.map(line => line.id), edges: [] };
  const view = await board([copyReceipt()], [expanded, editedGraph, undoneGraph, graph, restoredGraph], [], [], [edited, undone], {
    nodeStructureResponses: [{ graph, inverse: recovery }, { graph: restoredGraph, inverse: { action: "delete", node_id: copy.id } }],
  });
  view.copyButton().onClick({ detail: 1 }); await flush();
  assert.equal(view.find("撤销操作").disabled, false);
  changeTitle(view, edited.title); view.find("保存节点").onClick(); await flush();
  view.find("撤销操作").onClick(); await flush();
  assert.equal(JSON.parse(view.edits[1].body).revision, 2);
  view.find("撤销操作").onClick(); await flush();
  assert.deepEqual(JSON.parse(view.nodeStructures[1].body).operation, { action: "delete", node_id: copy.id });
  assert.equal(view.active(), source.id);
  view.find("重做操作").onClick(); await flush();
  assert.deepEqual(JSON.parse(view.nodeStructures[2].body).operation, recovery);
  assert.equal(view.active(), copy.id);
  assert.equal(view.writes.length, 1);
  assert.deepEqual(JSON.parse(view.nodeStructures[2].body).expected, edgeOperations.plotGraphRevisions(graph));
  assert.equal(view.find("重做操作").disabled, false);
});

test("外窗写入后复制只清失效历史，不自动重发；切书迟到回执不能解锁新书", async () => {
  const pending = deferred(), layoutPending = deferred();
  const newGraph = { ...graph, novel_id: "new-book", plot_lines: [], nodes: [{ ...source, id: "new-node", novel_id: "new-book", plot_lines: [] }] };
  const view = await board([pending.promise], [newGraph], [], [layoutPending.promise]);
  view.copyButton().onClick({ detail: 1 });
  view.changeBook("new-book"); await flush();
  assert.equal(view.writes[0].signal.aborted, true);
  view.find("自动布局").onClick();
  pending.release(copyReceipt()); await flush();
  assert.equal(view.find("自动布局").disabled, true);
  assert.deepEqual(view.messages, []);
  layoutPending.release(layoutReceipt(newGraph)); await flush();
  assert.equal(view.find("自动布局").disabled, false);
});

test("按源版本单次提交，等待整图与统计刷新，按 ID 选中多线副本且清除迟到的源历史", async () => {
  const posting = deferred(), reload = deferred(), history = deferred();
  const view = await board([posting.promise], [reload.promise], history.promise);
  view.filter().onValueChange("悬疑线");
  view.find("节点历史").onClick();
  const action = view.copyButton();
  assert.equal(action.disabled, false);
  assert.match(action.title, /四项备注.*剧情线.*引用.*不复制连线和历史/);
  assert.equal(view.render().find(item => item.props.id === action["aria-describedby"]).props.children, action.title);
  action.onClick({ detail: 1 });
  action.onClick({ detail: 1 });
  assert.equal(view.writes.length, 1);
  const request = view.writes[0];
  assert.equal(request.path, "/novels/" + encodeURIComponent(source.novel_id) + "/plot-graph/node-operations");
  assert.equal(request.method, "POST");
  assert.equal(request.signal.aborted, false);
  assert.deepEqual(JSON.parse(request.body), { expected: edgeOperations.plotGraphRevisions(graph), operation: { action: "duplicate", node_id: source.id } });
  assert.equal(view.copyButton().disabled, true);
  assert.ok(view.checks().every(item => item.disabled));
  assert.equal(view.filter().disabled, true);
  posting.release(copyReceipt());
  await flush();
  assert.equal(view.copyButton()["aria-busy"], true);
  assert.equal(view.active(), source.id);
  assert.deepEqual(view.messages, []);
  action.onClick({ detail: 1 });
  reload.release(expanded);
  await flush();
  history.release([{ id: "v7", revision: 7, title: "源节点的历史" }]);
  await flush();
  assert.equal(view.active(), copy.id);
  assert.equal(view.filter().value, "悬疑线");
  assert.deepEqual(view.checks().map(item => item.checked), [true, true]);
  assert.equal(view.find("保存剧情线归属").disabled, true);
  const text = words(view.render()[0]);
  assert.match(text, /2 \/ 3 个节点 · 0 \/ 0 条连线/);
  assert.match(text, /主线.*2 节点.*悬疑线.*2 节点/);
  assert.match(text, /船长/);
  assert.doesNotMatch(text, /源节点的历史|正在载入历史记录/);
  assert.equal(view.render().find(item => item.type === "notes").key, copy.id);
  for (const suffix of ["", "/analysis", "/consistency", "/evaluation"]) {
    assert.equal(view.reads.filter(path => path === "/novels/" + encodeURIComponent(source.novel_id) + "/plot-graph" + suffix).length, 2);
  }
  assert.match(view.messages[0], /已复制.*副本/);
  assert.equal(view.copyButton().disabled, false);
  view.copyButton().onClick({ detail: 2 });
  action.onClick({ detail: 1 });
  assert.equal(view.writes.length, 1);
});

test("节点草稿中隐藏入口，剧情线或连线草稿及未保存勾选阻止复制，还原后解锁", async () => {
  const view = await board([]);
  view.find("编辑节点").onClick();
  assert.equal(view.copyButton(), undefined);
  view.find("关闭节点编辑").onClick();
  for (const label of ["新增剧情线", "添加连线"]) {
    view.find(label).onClick();
    assert.equal(view.copyButton().disabled, true);
    view.copyButton().onClick({ detail: 1 });
    view.find("取消编辑").onClick();
  }
  view.checks()[0].onChange();
  assert.equal(view.copyButton().disabled, true);
  assert.match(view.copyButton().title, /勾选/);
  view.copyButton().onClick({ detail: 1 });
  assert.deepEqual(view.checks().map(item => item.checked), [false, true]);
  view.checks()[0].onChange();
  assert.equal(view.copyButton().disabled, false);
  assert.deepEqual(view.writes, []);
});

test("409 不自动重发；刷新保留当前剧情线，用户再次复制只用新版本", async () => {
  const latest = { ...source, revision: 12, title: "最新标题" };
  const view = await board([new Error("409 剧情图版本已变化"), new Error("引用失效")],
    [{ ...graph, nodes: [other, latest] }]);
  view.filter().onValueChange("主线");
  view.copyButton().onClick({ detail: 0 });
  await flush();
  assert.equal(view.writes.length, 1);
  assert.match(view.messages[0], /409.*版本/);
  assert.equal(view.active(), source.id);
  assert.equal(view.filter().value, "主线");
  assert.match(words(view.render()[0]), /最新标题/);
  view.copyButton().onClick({ detail: 0 });
  await flush();
  assert.deepEqual(JSON.parse(view.writes[1].body).expected.node_revisions, { [source.id]: 12, [other.id]: other.revision });
  assert.equal(view.messages[1], "引用失效");
  assert.equal(view.copyButton().disabled, false);
  assert.equal(view.active(), source.id);
});

test("复制确认后刷新失败不会误报复制失败，重新载入只读并定位本次副本", async () => {
  const reload = deferred();
  const view = await board([copyReceipt()], [reload.promise, expanded]);
  view.filter().onValueChange("主线");
  view.copyButton().onClick({ detail: 1 });
  await flush();
  reload.fail(new Error("暂不可读"));
  await flush();
  assert.match(view.messages[0], /已复制.*刷新失败.*无需再次复制/);
  view.find("重新载入").onClick();
  await flush();
  assert.equal(view.active(), copy.id);
  assert.equal(view.filter().value, "主线");
  assert.equal(view.writes.length, 1);
});

test("复制确认后第一次读到旧图时不选错节点，允许只读重载找到副本", async () => {
  const view = await board([copyReceipt()], [graph, expanded]);
  view.copyButton().onClick({ detail: 1 });
  await flush();
  assert.match(words(view.render()[0]), /暂未读到新副本/);
  assert.equal(view.copyButton(), undefined);
  view.find("重新载入").onClick();
  await flush();
  assert.equal(view.active(), copy.id);
  assert.equal(view.writes.length, 1);
});

test("409 后无法刷新时保留筛选并禁止再次复制，直到读到最新版本", async () => {
  const reload = deferred();
  const latest = { ...graph, nodes: [{ ...source, title: "新版本", revision: 9 }, other] };
  const view = await board([new Error("409 剧情图版本已变化")], [reload.promise, latest]);
  view.filter().onValueChange("悬疑线");
  view.copyButton().onClick({ detail: 1 });
  await flush();
  reload.fail(new Error("暂不可读"));
  await flush();
  assert.match(view.messages[0], /409.*版本/);
  assert.equal(view.copyButton().disabled, true);
  view.find("重新载入").onClick();
  await flush();
  assert.equal(view.filter().value, "悬疑线");
  assert.match(words(view.render()[0]), /新版本/);
  assert.equal(view.copyButton().disabled, false);
  assert.equal(view.writes.length, 1);
});

test("无法核对回执时只刷新，不冒领已有节点，不触发第二次写入", async () => {
  for (const response of [{ graph: expanded, inverse: { action: "delete", node_id: other.id } }, null, { graph: { ...expanded, novel_id: "foreign" }, inverse: { action: "delete", node_id: copy.id } }]) {
    const view = await board([response], [graph]);
    view.copyButton().onClick({ detail: 1 });
    await flush();
    assert.equal(view.active(), source.id);
    assert.equal(view.writes.length, 1);
    assert.match(view.messages[0], /回执.*核对/);
    assert.equal(view.reads.filter(path => path.endsWith("/plot-graph")).length, 2);
  }
});

test("切书卸载使复制和后续刷新失效，即使请求忽略中止也不回写或通知", async () => {
  for (const stage of ["POST", "refresh"]) {
    const pending = deferred();
    const view = await board([stage === "POST" ? pending.promise : copyReceipt()], [pending.promise]);
    view.copyButton().onClick({ detail: 1 });
    await flush();
    const reads = view.reads.length;
    view.unmount();
    assert.equal(view.writes[0].signal.aborted, true);
    pending.release(stage === "POST" ? copyReceipt() : expanded);
    await flush();
    assert.equal(view.reads.length, reads);
    assert.deepEqual(view.messages, []);
    assert.equal(view.active(), source.id);
    assert.doesNotMatch(words(view.render()[0]), /归航（副本）/);
  }
});

function positionsOf(snapshot) {
  return Object.fromEntries(snapshot.nodes.map(node => [node.id, { ...node.position }]));
}

function layoutReceipt(snapshot, positions) {
  return { ...snapshot, nodes: snapshot.nodes.map(node => {
    const position = positions?.[node.id] ?? { x: node.position.x + 10, y: node.position.y + 10 };
    const changed = !positions || position.x !== node.position.x || position.y !== node.position.y;
    return { ...node, revision: node.revision + Number(changed), position };
  }) };
}

test("自动布局即时互斥，撤销重做按最新版本整批保存并维护历史", async () => {
  const pending = deferred();
  const arranged = layoutReceipt(graph);
  const undone = layoutReceipt(arranged, positionsOf(graph));
  const redone = layoutReceipt(undone, positionsOf(arranged));
  const view = await board([], [], [], [pending.promise, undone, redone]);
  assert.equal(view.find("撤销操作").disabled, true);
  const action = view.find("自动布局");
  action.onClick(); action.onClick();
  assert.equal(view.layouts.length, 1);
  assert.equal(view.find("自动布局").disabled, true);
  assert.equal(view.copyButton().disabled, true);
  assert.ok(view.checks().every(item => item.disabled));
  assert.equal(view.layouts[0].path, "/novels/" + encodeURIComponent(source.novel_id) + "/plot-graph/layout");
  assert.equal(view.layouts[0].method, "PUT");
  assert.equal(view.layouts[0].signal.aborted, false);
  assert.deepEqual(JSON.parse(view.layouts[0].body), {
    algorithm: "layered", node_revisions: Object.fromEntries(graph.nodes.map(node => [node.id, node.revision])),
  });
  pending.release(arranged);
  await flush();
  assert.equal(view.find("撤销操作").disabled, false);
  assert.equal(view.find("重做操作").disabled, true);
  view.find("撤销操作").onClick();
  await flush();
  assert.deepEqual(JSON.parse(view.layouts[1].body), {
    positions: positionsOf(graph), node_revisions: Object.fromEntries(arranged.nodes.map(node => [node.id, node.revision])),
  });
  assert.equal(view.find("撤销操作").disabled, true);
  assert.equal(view.find("重做操作").disabled, false);
  view.find("重做操作").onClick();
  await flush();
  assert.deepEqual(JSON.parse(view.layouts[2].body), {
    positions: positionsOf(arranged), node_revisions: Object.fromEntries(undone.nodes.map(node => [node.id, node.revision])),
  });
  assert.equal(view.find("撤销操作").disabled, false);
  assert.equal(view.find("重做操作").disabled, true);
  assert.equal(view.reads.filter(path => path.endsWith("/plot-graph")).length, 1);
  assert.deepEqual(view.messages, ["剧情图已自动布局并整批保存。", "已撤销布局调整并保存。", "已重做布局调整并保存。"]);
});

test("异常布局回执只读刷新，不进入撤销历史或自动重发", async () => {
  const arranged = layoutReceipt(graph);
  for (const patch of [{ novel_id: "other" }, { nodes: [] }, { nodes: graph.nodes },
    { nodes: [{ ...arranged.nodes[0], position: { x: NaN, y: 30 } }, arranged.nodes[1]] }]) {
    const view = await board([], [graph], [], [{ ...arranged, ...patch }]);
    view.find("自动布局").onClick();
    await flush();
    assert.equal(view.layouts.length, 1);
    assert.equal(view.reads.filter(path => path.endsWith("/plot-graph")).length, 2);
    assert.equal(view.find("撤销操作").disabled, true);
    assert.equal(view.find("重做操作").disabled, true);
    assert.equal(view.find("自动布局").disabled, false);
    assert.match(view.messages[0], /回执.*勿重复提交/);
  }
});

test("撤销冲突刷新期间保持互斥，失败读图禁止继续写入，重载后清空旧历史", async () => {
  const pending = deferred(), reload = deferred();
  const arranged = layoutReceipt(graph);
  const view = await board([], [reload.promise, arranged], [], [arranged, pending.promise]);
  view.find("自动布局").onClick();
  await flush();
  const undo = view.find("撤销操作");
  undo.onClick();
  pending.fail(new Error("409：节点已由其他窗口更新"));
  await flush();
  assert.equal(view.find("自动布局").disabled, true);
  undo.onClick();
  assert.equal(view.layouts.length, 2);
  reload.fail(new Error("暂时无法读图"));
  await flush();
  assert.equal(view.find("撤销操作").disabled, true);
  assert.equal(view.find("重做操作").disabled, true);
  assert.equal(view.find("自动布局").disabled, true);
  assert.match(view.messages[1], /409/);
  view.find("重新载入").onClick();
  await flush();
  assert.equal(view.find("自动布局").disabled, false);
  assert.equal(view.find("撤销操作").disabled, true);
  assert.equal(view.layouts.length, 2);
});

test("剧情线草稿、未保存归属与连线草稿阻止布局和布局快捷键", async () => {
  const arranged = layoutReceipt(graph);
  const view = await board([], [], [], [arranged]);
  view.find("自动布局").onClick();
  await flush();
  for (const label of ["新增剧情线", "添加连线", "编辑节点"]) {
    view.find(label).onClick();
    assert.equal(view.find("自动布局").disabled, true);
    assert.equal(view.find("撤销操作").disabled, true);
    view.find("自动布局").onClick();
    view.find("撤销操作").onClick();
    if (label === "编辑节点") view.find("关闭节点编辑").onClick();
    else view.find("取消编辑").onClick();
  }
  view.checks()[0].onChange();
  assert.equal(view.find("自动布局").disabled, true);
  assert.equal(view.find("撤销操作").disabled, true);
  view.find("自动布局").onClick();
  view.find("撤销操作").onClick();
  assert.equal(view.layouts.length, 1);
  view.checks()[0].onChange();
  assert.equal(view.find("自动布局").disabled, false);
  assert.equal(view.find("撤销操作").disabled, false);
});

test("布局快捷键保留输入框原生撤销，画布支持撤销与重做", async () => {
  const arranged = layoutReceipt(graph);
  const undone = layoutReceipt(arranged, positionsOf(graph));
  const view = await board([], [], [], [arranged, undone, layoutReceipt(undone, positionsOf(arranged))]);
  view.find("自动布局").onClick();
  await flush();
  let prevented = 0;
  const event = { ctrlKey: true, key: "z", preventDefault: () => prevented++ };
  view.render()[0].props.onKeyDown({ ...event, target: { closest: () => ({}) } });
  await flush();
  assert.equal(prevented, 0);
  assert.equal(view.layouts.length, 1);
  view.render()[0].props.onKeyDown({ ...event, target: { closest: () => null } });
  await flush();
  assert.equal(prevented, 1);
  assert.equal(view.layouts.length, 2);
  view.render()[0].props.onKeyDown({ ...event, ctrlKey: false, metaKey: true, shiftKey: true, target: { closest: () => null } });
  await flush();
  assert.equal(view.layouts.length, 3);
});

test("自动布局、撤销与重做卸载会中止请求，忽略迟到成功或失败", async () => {
  const arranged = layoutReceipt(graph);
  const undone = layoutReceipt(arranged, positionsOf(graph));
  const redone = layoutReceipt(undone, positionsOf(arranged));
  for (const stage of ["自动布局", "撤销操作", "重做操作"]) {
    for (const success of [true, false]) {
      const pending = deferred();
      const initial = stage === "自动布局" ? [] : stage === "撤销操作" ? [arranged] : [arranged, undone];
      const view = await board([], [], [], [...initial, pending.promise]);
      for (const label of ["自动布局", "撤销操作"].slice(0, initial.length)) {
        view.find(label).onClick();
        await flush();
      }
      view.find(stage).onClick();
      const before = words(view.render()[0]);
      const messages = [...view.messages], reads = view.reads.length;
      view.unmount();
      assert.equal(view.layouts.at(-1).signal.aborted, true);
      if (success) pending.release(stage === "自动布局" ? arranged : stage === "撤销操作" ? undone : redone);
      else pending.fail(new Error("迟到的写入错误"));
      await flush();
      assert.equal(words(view.render()[0]), before);
      assert.equal(view.reads.length, reads);
      assert.deepEqual(view.messages, messages);
    }
  }
});

test("拖动单节点仅推进该节点版本，撤销发送拖前快照", async () => {
  const movedPositions = positionsOf(graph);
  movedPositions[source.id] = { x: 50, y: 65 };
  const moved = layoutReceipt(graph, movedPositions);
  const view = await board([], [], [], [moved, layoutReceipt(moved, positionsOf(graph))]);
  view.canvas().ref.current = { getBoundingClientRect: () => ({ left: 0, top: 0, width: 100, height: 100 }) };
  const target = {
    dataset: { plotNode: source.id }, closest: () => target,
    setPointerCapture() {}, hasPointerCapture: () => true, releasePointerCapture() {},
  };
  const event = { button: 0, pointerId: 1, target, clientX: 50, clientY: 65 };
  view.canvas().onPointerDown(event);
  view.canvas().onPointerMove(event);
  view.canvas().onPointerUp(event);
  await flush();
  assert.equal(view.layouts.length, 1);
  assert.match(view.layouts[0].path, /positions$/);
  assert.deepEqual(JSON.parse(view.layouts[0].body).positions, movedPositions);
  assert.deepEqual(view.messages, []);
  assert.equal(view.find("撤销操作").disabled, false);
  view.find("撤销操作").onClick();
  await flush();
  assert.deepEqual(JSON.parse(view.layouts[1].body).positions, positionsOf(graph));
  assert.deepEqual(JSON.parse(view.layouts[1].body).node_revisions, { [source.id]: 9, other: 8 });
});

test("切书终止旧布局，旧请求迟到不能覆盖或解锁新书在途保存", async () => {
  const first = deferred(), second = deferred();
  const newGraph = { ...graph, novel_id: "new-book", plot_lines: [],
    nodes: [{ ...source, id: "new-node", novel_id: "new-book", plot_lines: [] }] };
  const view = await board([], [newGraph], [], [first.promise, second.promise]);
  view.find("自动布局").onClick();
  view.changeBook("new-book");
  await flush();
  assert.equal(view.layouts[0].signal.aborted, true);
  assert.equal(view.find("自动布局").disabled, false);
  view.find("自动布局").onClick();
  assert.match(view.layouts[1].path, /new-book/);
  first.release(layoutReceipt(graph));
  await flush();
  assert.equal(view.find("自动布局").disabled, true);
  assert.equal(view.active(), "new-node");
  assert.deepEqual(view.messages, []);
  second.release(layoutReceipt(newGraph));
  await flush();
  assert.equal(view.find("自动布局").disabled, false);
  assert.equal(view.find("撤销操作").disabled, false);
  assert.equal(view.messages.length, 1);
});

test("拖动中切书清理手势，松手不把旧位置写入新书", async () => {
  const newGraph = { ...graph, novel_id: "new-book", plot_lines: [],
    nodes: [{ ...source, id: "new-node", novel_id: "new-book", plot_lines: [] }] };
  const view = await board([], [newGraph]);
  view.canvas().ref.current = { getBoundingClientRect: () => ({ left: 0, top: 0, width: 100, height: 100 }) };
  const target = { dataset: { plotNode: source.id }, closest: () => target, setPointerCapture() {} };
  const event = { button: 0, pointerId: 1, target, clientX: 50, clientY: 65 };
  view.canvas().onPointerDown(event);
  view.canvas().onPointerMove(event);
  view.changeBook("new-book");
  await flush();
  view.canvas().onPointerUp(event);
  await flush();
  assert.equal(view.active(), "new-node");
  assert.equal(view.find("自动布局").disabled, false);
  assert.deepEqual(view.layouts, []);
});

function titleInput(view) {
  return view.render().find(item => item.type === "input" && item.props.maxLength === 160)?.props;
}

function changeTitle(view, title) {
  view.find("编辑节点").onClick();
  titleInput(view).onChange({ target: { value: title } });
}

function replaceNode(snapshot, saved) {
  return { ...snapshot, nodes: snapshot.nodes.map(node => node.id === saved.id ? saved : node) };
}

test("节点编辑、布局、撤销和重做共享顺序，四项备注与关联使用最新版本保存", async () => {
  const edited = { ...source, title: "返航", revision: 9 };
  const editedGraph = replaceNode(graph, edited);
  const arranged = layoutReceipt(editedGraph);
  const undoneLayout = layoutReceipt(arranged, positionsOf(editedGraph));
  const undoneNode = { ...source, revision: 12 };
  const undoneGraph = replaceNode(undoneLayout, undoneNode);
  const redoneNode = { ...edited, revision: 13 };
  const redoneGraph = replaceNode(undoneGraph, redoneNode);
  const view = await board([], [editedGraph, undoneGraph, redoneGraph], [], [arranged, undoneLayout], [edited, undoneNode, redoneNode]);
  changeTitle(view, "返航");
  view.find("保存节点").onClick();
  await flush();
  assert.equal(view.edits.length, 1);
  assert.equal(view.edits[0].path, "/plot-nodes/" + encodeURIComponent(source.id));
  assert.deepEqual(JSON.parse(view.edits[0].body), { ...operations.plotNodeEditSnapshot(edited), revision: 8 });
  assert.equal(view.find("撤销操作").disabled, false);
  assert.equal(view.find("关闭节点编辑"), undefined);
  view.find("自动布局").onClick();
  await flush();
  view.find("撤销操作").onClick();
  await flush();
  assert.equal(view.edits.length, 1);
  view.find("撤销操作").onClick();
  await flush();
  assert.deepEqual(JSON.parse(view.edits[1].body), { ...operations.plotNodeEditSnapshot(source), revision: 11 });
  assert.equal(view.find("撤销操作").disabled, true);
  assert.equal(view.find("重做操作").disabled, false);
  view.find("重做操作").onClick();
  await flush();
  assert.deepEqual(JSON.parse(view.edits[2].body), { ...operations.plotNodeEditSnapshot(edited), revision: 12 });
  assert.equal(view.find("重做操作").disabled, false);
  assert.equal(view.find("撤销操作").disabled, false);
  assert.match(view.messages.at(-1), /已重做节点编辑/);
});

test("节点编辑即时互斥，保存回执与全图刷新完成前不允许二次写入", async () => {
  const pending = deferred(), reload = deferred();
  const edited = { ...source, title: "返航", revision: 9 };
  const view = await board([], [reload.promise], [], [], [pending.promise]);
  changeTitle(view, "返航");
  const save = view.find("保存节点");
  save.onClick(); save.onClick();
  assert.equal(view.edits.length, 1);
  assert.equal(view.find("关闭节点编辑").disabled, true);
  assert.equal(view.render().find(item => item.type === "aside").props.inert, true);
  pending.release(edited);
  await flush();
  assert.equal(view.find("自动布局").disabled, true);
  save.onClick();
  assert.equal(view.edits.length, 1);
  reload.release(replaceNode(graph, edited));
  await flush();
  assert.equal(view.find("撤销操作").disabled, false);
  assert.deepEqual(view.messages, ["剧情节点已更新。"]);
});

test("节点异常回执保留草稿并只读刷新，已确认保存后的刷新失败不鼓励重发", async () => {
  const edited = { ...source, title: "返航", revision: 9 };
  const view = await board([], [graph], [], [], [{ ...edited, novel_id: "foreign" }]);
  changeTitle(view, "返航");
  view.find("保存节点").onClick();
  await flush();
  assert.equal(titleInput(view).value, "返航");
  assert.match(view.messages[0], /回执.*勿重复提交/);
  assert.equal(view.find("撤销操作").disabled, true);
  const reload = deferred();
  const second = await board([], [reload.promise, replaceNode(graph, edited)], [], [], [edited]);
  changeTitle(second, "返航");
  second.find("保存节点").onClick();
  await flush();
  reload.fail(new Error("暂不可读"));
  await flush();
  assert.equal(titleInput(second), undefined);
  assert.match(second.messages[0], /已保存.*刷新失败.*无需再次提交/);
  second.find("重新载入").onClick();
  await flush();
  assert.equal(second.edits.length, 1);
  assert.equal(second.find("撤销操作").disabled, true);
});

test("节点撤销遇到 409 不自动重发，刷新后清空重做与旧历史", async () => {
  const pending = deferred();
  const edited = { ...source, title: "返航", revision: 9 };
  const newer = { ...edited, title: "外窗新稿", revision: 10 };
  const view = await board([], [replaceNode(graph, edited), replaceNode(graph, newer)], [], [], [edited, pending.promise]);
  changeTitle(view, "返航");
  view.find("保存节点").onClick();
  await flush();
  view.find("撤销操作").onClick();
  pending.fail(new Error("409：剧情节点已在其他窗口更新"));
  await flush();
  assert.equal(view.edits.length, 2);
  assert.equal(view.find("撤销操作").disabled, true);
  assert.equal(view.find("重做操作").disabled, true);
  assert.match(words(view.render()[0]), /外窗新稿/);
  assert.match(view.messages.at(-1), /409/);
});

test("刷新读到其他节点的新修订时不保留可误撤销的会话历史", async () => {
  const edited = { ...source, title: "返航", revision: 9 };
  const changed = { ...graph, nodes: [edited, { ...other, revision: 9 }] };
  const view = await board([], [changed], [], [], [edited]);
  changeTitle(view, "返航");
  view.find("保存节点").onClick();
  await flush();
  assert.equal(view.find("撤销操作").disabled, true);
  assert.match(view.messages[0], /已保存.*另有变化.*历史已清空/);
});

test("节点保存或刷新中卸载中止并忽略迟到成功和错误", async () => {
  const edited = { ...source, title: "返航", revision: 9 };
  for (const stage of ["write", "refresh"]) {
    for (const success of [true, false]) {
      const pending = deferred();
      const view = await board([], stage === "refresh" ? [pending.promise] : [], [], [], [stage === "write" ? pending.promise : edited]);
      changeTitle(view, "返航");
      view.find("保存节点").onClick();
      await flush();
      const before = words(view.render()[0]), reads = view.reads.length;
      view.unmount();
      assert.equal(view.edits[0].signal.aborted, true);
      if (success) pending.release(stage === "write" ? edited : replaceNode(graph, edited));
      else pending.fail(new Error("迟到的错误"));
      await flush();
      assert.equal(words(view.render()[0]), before);
      assert.equal(view.reads.length, reads);
      assert.deepEqual(view.messages, []);
    }
  }
});

test("切书中止旧节点编辑请求，旧回调不能解除新书布局保存锁", async () => {
  const first = deferred(), second = deferred();
  const newGraph = { ...graph, novel_id: "new-book", plot_lines: [],
    nodes: [{ ...source, id: "new-node", novel_id: "new-book", plot_lines: [] }] };
  const view = await board([], [newGraph], [], [second.promise], [first.promise]);
  changeTitle(view, "返航");
  view.find("保存节点").onClick();
  view.changeBook("new-book");
  await flush();
  assert.equal(view.edits[0].signal.aborted, true);
  assert.equal(titleInput(view), undefined);
  view.find("自动布局").onClick();
  first.release({ ...source, title: "返航", revision: 9 });
  await flush();
  assert.equal(view.find("自动布局").disabled, true);
  assert.equal(view.active(), "new-node");
  assert.deepEqual(view.messages, []);
  second.release(layoutReceipt(newGraph));
  await flush();
  assert.equal(view.find("自动布局").disabled, false);
  assert.equal(view.messages.length, 1);
});

test("撤销后新的节点编辑清空重做，草稿改动不写入只读显示名", async () => {
  const edited = { ...source, title: "返航", revision: 9 };
  const undone = { ...source, revision: 10 };
  const changed = { ...source, title: "新的岔路", revision: 11 };
  const view = await board([], [replaceNode(graph, edited), replaceNode(graph, undone), replaceNode(graph, changed)], [], [], [edited, undone, changed]);
  changeTitle(view, "返航");
  view.find("保存节点").onClick();
  await flush();
  view.find("撤销操作").onClick();
  await flush();
  assert.equal(view.find("重做操作").disabled, false);
  changeTitle(view, "新的岔路");
  view.find("保存节点").onClick();
  await flush();
  assert.equal(view.find("重做操作").disabled, true);
  const payload = JSON.parse(view.edits[2].body);
  assert.equal(payload.revision, 10);
  assert.equal(payload.references[0].target_name, undefined);
  assert.equal(payload.references[0].id, undefined);
});

test("节点编辑和归属加入同一历史，撤销归属后仍可撤销此前节点编辑", async () => {
  const edited = { ...source, title: "返航", revision: 9 };
  const assigned = { ...edited, revision: 10, plot_lines: [lines[1]] };
  const assignedGraph = { ...replaceNode(graph, assigned), plot_lines: lines.map((line, index) => ({ ...line, node_count: index ? 1 : 0 })) };
  const unassigned = { ...edited, revision: 11 };
  const undone = { ...source, revision: 12 };
  const view = await board([], [replaceNode(graph, edited), assignedGraph, replaceNode(graph, unassigned), replaceNode(graph, undone)], [], [], [edited, assigned, unassigned, undone]);
  changeTitle(view, "返航");
  view.find("保存节点").onClick();
  await flush();
  assert.equal(view.find("撤销操作").disabled, false);
  view.checks()[0].onChange();
  view.find("保存剧情线归属").onClick();
  await flush();
  assert.equal(view.find("撤销操作").disabled, false);
  assert.equal(view.find("重做操作").disabled, true);
  assert.deepEqual(view.checks().map(check => check.checked), [false, true]);
  view.find("撤销操作").onClick(); await flush();
  assert.deepEqual(JSON.parse(view.edits[2].body), { revision: 10, plot_line_ids: operations.plotMembershipIds(source) });
  assert.equal(view.find("撤销操作").disabled, false);
  view.find("撤销操作").onClick(); await flush();
  assert.equal(JSON.parse(view.edits[3].body).revision, 11);
  assert.equal(JSON.parse(view.edits[3].body).title, source.title);
  assert.equal(view.find("撤销操作").disabled, true);
});

function attachViewport(view) {
  const outer = view.render().find(item => item.props.className === "plot-viewport").props;
  const element = { clientWidth: 600, clientHeight: 400, scrollLeft: 200, scrollTop: 100 };
  outer.ref.current = element;
  return element;
}

test("紧凑缩放保留可见中心与操作历史，不提交位置，不劫持输入撤销", async () => {
  const arranged = layoutReceipt(graph);
  const view = await board([], [], [], [arranged]);
  const outer = attachViewport(view);
  view.find("自动布局").onClick();
  await flush();
  assert.equal(view.find("撤销操作").disabled, false);
  assert.equal(view.find("恢复剧情图原始缩放").disabled, true);
  view.find("放大剧情图").onClick();
  assert.equal(view.canvas().style.transform, "scale(1.1)");
  assert.equal(outer.scrollLeft, 250);
  assert.equal(outer.scrollTop, 130);
  assert.equal(view.find("撤销操作").disabled, false);
  assert.equal(view.layouts.length, 1);
  assert.equal(view.edits.length, 0);
  const zoom = view.find("放大剧情图");
  zoom.onClick(); zoom.onClick();
  assert.equal(view.canvas().style.transform, "scale(1.3)");
  view.find("恢复剧情图原始缩放").onClick();
  assert.equal(view.canvas().style.transform, "scale(1)");
  view.find("适应剧情图画布").onClick();
  assert.equal(view.canvas().style.transform, "scale(0.56)");
  assert.deepEqual({ left: outer.scrollLeft, top: outer.scrollTop }, { left: 0, top: 0 });
});

test("缩放边界、生效中的保存和切书隔离，空图禁用视口控件", async () => {
  const pending = deferred();
  const empty = { novel_id: "empty", nodes: [], edges: [], plot_lines: [] };
  const view = await board([], [empty], [], [pending.promise]);
  const outer = attachViewport(view);
  for (let count = 0; count < 25; count++) view.find("放大剧情图").onClick();
  assert.equal(view.canvas().style.transform, "scale(2)");
  assert.equal(view.find("放大剧情图").disabled, true);
  for (let count = 0; count < 25; count++) view.find("缩小剧情图").onClick();
  assert.equal(view.canvas().style.transform, "scale(0.01)");
  assert.equal(view.find("缩小剧情图").disabled, true);
  view.find("自动布局").onClick();
  const before = view.canvas().style.transform;
  view.find("恢复剧情图原始缩放").onClick();
  assert.equal(view.canvas().style.transform, before);
  assert.equal(view.find("适应剧情图画布").disabled, true);
  view.changeBook("empty");
  await flush();
  assert.equal(view.layouts[0].signal.aborted, true);
  assert.equal(outer.scrollLeft, 0);
  assert.equal(outer.scrollTop, 0);
  assert.equal(view.canvas().style.transform, undefined);
  assert.equal(view.find("放大剧情图").disabled, true);
  pending.release(empty);
  await flush();
  assert.equal(view.find("放大剧情图").disabled, true);
});

test("缩放后的拖动使用画布实际屏幕边界还原模型位置", async () => {
  const positions = positionsOf(graph);
  positions[source.id] = { x: 60, y: 70 };
  const view = await board([], [], [], [layoutReceipt(graph, positions)]);
  attachViewport(view);
  view.find("放大剧情图").onClick();
  view.canvas().ref.current = { getBoundingClientRect: () => ({ left: -100, top: -50, width: 1100, height: 660 }) };
  const target = { dataset: { plotNode: source.id }, closest: () => target, setPointerCapture() {},
    hasPointerCapture: () => true, releasePointerCapture() {} };
  const event = { button: 0, pointerId: 1, target, clientX: 560, clientY: 412 };
  view.canvas().onPointerDown(event);
  view.canvas().onPointerMove(event);
  view.canvas().onPointerUp(event);
  await flush();
  assert.deepEqual(JSON.parse(view.layouts[0].body).positions, positions);
  assert.equal(view.find("撤销操作").disabled, false);
});

function lineVersionFixture() {
  const current = { ...lines[0], name: "现在线", revision: 3 };
  const version = { ...lineHistory.plotLineEditSnapshot(current), id: "历史/1 ?", line_id: current.id, novel_id: current.novel_id,
    revision: 1, source: "update", created_at: "archived", name: "旧线", description: "历史说明" };
  const saved = { ...current, ...lineHistory.plotLineEditSnapshot(version), revision: 4, updated_at: "restored" };
  const initial = versionGraphWithLine(graph, current);
  return { current, version, saved, initial, restored: versionGraphWithLine(initial, saved) };
}
function versionGraphWithLine(snapshot, saved) {
  return { ...snapshot, plot_lines: snapshot.plot_lines.map(line => line.id === saved.id ? saved : line),
    nodes: snapshot.nodes.map(node => ({ ...node, plot_lines: node.plot_lines.map(line => line.id === saved.id ? saved : line) })) };
}
async function openLineVersions(view) {
  view.filter().onValueChange(lines[0].id);
  view.find("剧情线历史").onClick();
  await flush();
}
function requestLineRestore(view, name = "恢复剧情线旧线第1版", accepted = true) {
  const previous = globalThis.window;
  globalThis.window = { confirm: () => accepted };
  try { view.find(name).onClick(); }
  finally { globalThis.window = previous; }
}

test("剧情线持久历史可查看元数据并按打开时版本恢复，保留当前成员", async () => {
  const { current, version, saved, initial, restored } = lineVersionFixture();
  const view = await board([], [restored], [], [], [], { initialGraph: initial, lineHistories: [[version]], lineHistoryResponses: [saved] });
  await openLineVersions(view);
  assert.match(words(view.render()), /历史说明/);
  assert.match(view.reads.at(-1), new RegExp("/plot-lines/" + encodeURIComponent(current.id) + "/history$"));
  requestLineRestore(view); await flush();
  assert.deepEqual(JSON.parse(view.lineRestores[0].body), { expected_revision: 3 });
  assert.ok(view.lineRestores[0].path.includes(encodeURIComponent(version.id)));
  assert.match(view.messages.at(-1), /归属不变/);
  assert.equal(view.find("撤销操作").disabled, true);
  assert.equal(view.checks()[0].checked, true);
});

test("已删除列表合并剧情线，以删除凭据恢复空线而不重连成员", async () => {
  const { current, version, saved, initial } = lineVersionFixture();
  const tombstone = { ...version, source: "delete", revision: 3 };
  const empty = { ...saved, node_count: 0 };
  const absent = { ...initial, plot_lines: initial.plot_lines.filter(line => line.id !== current.id),
    nodes: initial.nodes.map(node => ({ ...node, plot_lines: node.plot_lines.filter(line => line.id !== current.id) })) };
  const restored = { ...absent, plot_lines: [...absent.plot_lines, empty] };
  const view = await board([], [restored], [], [], [], { initialGraph: absent, deletedLines: [tombstone], lineHistoryResponses: [empty] });
  view.find("已删除").onClick(); await flush();
  assert.ok(view.reads.some(path => path.endsWith("/plot-graph/deleted-history")));
  assert.ok(view.reads.some(path => path.endsWith("/plot-lines/deleted-history")));
  requestLineRestore(view, "恢复剧情线旧线第3版"); await flush();
  assert.deepEqual(JSON.parse(view.lineRestores[0].body), { expected_revision: null, expected_deleted_version_id: version.id });
  assert.equal(view.checks().at(-1).checked, false);
  assert.equal(view.checks()[0].checked, true);
  assert.match(view.messages.at(-1), /空剧情线.*未重连/);
});

test("取消持久历史恢复不发请求，草稿入口不会被历史按钮绕过", async () => {
  const { version, initial } = lineVersionFixture();
  const view = await board([], [], [], [], [], { initialGraph: initial, lineHistories: [[version]] });
  await openLineVersions(view);
  requestLineRestore(view, undefined, false); await flush();
  assert.equal(view.lineRestores.length, 0);
  view.find("编辑剧情线").onClick();
  assert.equal(view.find("恢复剧情线旧线第1版").disabled, true);
  requestLineRestore(view); await flush();
  assert.equal(view.lineRestores.length, 0);
});

test("持久历史冻结整图基线，不使用之后自动布局的版本冒充确认", async () => {
  const { version, initial } = lineVersionFixture();
  const arranged = layoutReceipt(initial);
  const view = await board([], [], [], [arranged], [], { initialGraph: initial, lineHistories: [[version]] });
  await openLineVersions(view);
  view.find("自动布局").onClick(); await flush();
  requestLineRestore(view); await flush();
  assert.equal(view.lineRestores.length, 0);
  assert.match(words(view.render()), /剧情图已变化/);
});

test("迟到的剧情线历史不会覆盖后来打开的节点历史或其他作品", async () => {
  const { version, initial } = lineVersionFixture();
  const pending = deferred();
  const view = await board([], [], [], [], [], { initialGraph: initial, lineHistories: [pending.promise] });
  view.filter().onValueChange(lines[0].id);
  view.find("剧情线历史").onClick();
  view.find("节点历史").onClick(); await flush();
  pending.release([version]); await flush();
  assert.equal(view.find("恢复剧情线旧线第1版"), undefined);
  assert.match(words(view.render()), /还没有可恢复/);
  const anotherRead = deferred();
  const anotherView = await board([], [], [], [], [], { initialGraph: initial, lineHistories: [anotherRead.promise] });
  anotherView.filter().onValueChange(lines[0].id);
  anotherView.find("剧情线历史").onClick();
  anotherView.changeBook("another-book"); await flush();
  anotherRead.release([version]); await flush();
  assert.equal(anotherView.find("恢复剧情线旧线第1版"), undefined);
  assert.equal(anotherView.find("关闭历史记录"), undefined);
});

test("持久历史恢复保存和刷新即时互斥，快速多击仅一次写入", async () => {
  const { version, saved, initial, restored } = lineVersionFixture();
  const pending = deferred(), reload = deferred();
  const view = await board([], [reload.promise], [], [], [], { initialGraph: initial, lineHistories: [[version]], lineHistoryResponses: [pending.promise] });
  await openLineVersions(view);
  requestLineRestore(view); requestLineRestore(view);
  assert.equal(view.lineRestores.length, 1);
  assert.equal(view.find("自动布局").disabled, true);
  pending.release(saved); await flush();
  assert.equal(view.find("自动布局").disabled, true);
  assert.equal(view.find("关闭历史记录"), undefined);
  reload.release(restored); await flush();
  assert.equal(view.find("自动布局").disabled, false);
  assert.match(view.messages.at(-1), /元数据已恢复/);
});

test("异常恢复回执与 409 保留错误核对提示，不提供旧凭据重试", async () => {
  for (const conflict of [false, true]) {
    const { version, saved, initial } = lineVersionFixture();
    const pending = deferred();
    const view = await board([], [], [], [], [], { initialGraph: initial, lineHistories: [[version]], lineHistoryResponses: [pending.promise] });
    await openLineVersions(view);
    requestLineRestore(view);
    if (conflict) pending.fail(new Error("409 版本已变化"));
    else pending.release({ ...saved, novel_id: "other" });
    await flush();
    assert.equal(view.find("恢复剧情线旧线第1版"), undefined);
    assert.match(words(view.render()), /重新载入核对/);
    assert.equal(view.lineRestores.length, 1);
    assert.equal(view.find("撤销操作").disabled, true);
  }
});

test("已写持久恢复遇刷新失败提示已恢复，不重复提交", async () => {
  const { version, saved, initial } = lineVersionFixture();
  const pending = deferred();
  const view = await board([], [pending.promise], [], [], [], { initialGraph: initial, lineHistories: [[version]], lineHistoryResponses: [saved] });
  await openLineVersions(view);
  requestLineRestore(view);
  pending.fail(new Error("离线")); await flush();
  assert.equal(view.find("恢复剧情线旧线第1版"), undefined);
  assert.match(view.messages.at(-1), /已恢复.*刷新失败/);
  assert.equal(view.lineRestores.length, 1);
});

test("切书或卸载取消持久历史写入和刷新，迟到回调不污染新页面", async () => {
  for (const phase of ["write", "refresh"]) {
    for (const unmount of [false, true]) {
      const { version, saved, initial, restored } = lineVersionFixture();
      const pending = deferred();
      const view = await board([], phase === "refresh" ? [pending.promise] : [], [], [], [], { initialGraph: initial, lineHistories: [[version]], lineHistoryResponses: [phase === "write" ? pending.promise : saved] });
      await openLineVersions(view);
      requestLineRestore(view); await flush();
      if (unmount) view.unmount(); else view.changeBook("another");
      assert.equal(view.lineRestores[0].signal.aborted, true);
      pending.release(phase === "write" ? saved : restored); await flush();
      assert.deepEqual(view.messages, []);
    }
  }
});

test("剧情线历史没有记录时保留说明，异常记录不可恢复", async () => {
  const { version, initial } = lineVersionFixture();
  for (const records of [[], [{ ...version, novel_id: "foreign" }]]) {
    const view = await board([], [], [], [], [], { initialGraph: initial, lineHistories: [records] });
    await openLineVersions(view);
    assert.equal(view.find("恢复剧情线旧线第1版"), undefined);
    assert.match(words(view.render()), records.length ? /本书.*版本不符/ : /还没有可恢复/);
    assert.equal(view.lineRestores.length, 0);
  }
});
