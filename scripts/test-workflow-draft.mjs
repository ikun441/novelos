import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import ts from "typescript";

const source = await readFile(new URL("../src/lib/workflow-draft.ts", import.meta.url), "utf8");
const compiled = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
}).outputText;
const {
  arrangeWorkflow, checkWorkflow, clampPosition, connectionProblem, createWorkflowNode,
  removeWorkflowNode, workflowDraft, workflowPayload,
} = await import(`data:text/javascript;base64,${Buffer.from(compiled).toString("base64")}`);

const book = "novel";
const local = { id: "local", name: "作者", novel_id: book, enabled: true, capabilities: ["read_chapters"] };
const global = { ...local, id: "global", novel_id: null, capabilities: ["read_world"] };
const profiles = [local, global];
const node = (id, kind = "report", fields = {}) => ({ ...createWorkflowNode([], kind), id, ...fields });
const edge = (source, target, branch = "always") => ({ source, target, branch });
const end = node("end", "end");
const graph = (nodes, edges) => ({ name: "审阅", description: "", nodes, edges });
const single = item => graph([item, end], [edge(item.id, end.id)]);
const issues = (draft, agents = profiles) => checkWorkflow(draft, agents, book).issues.map(problem => problem.message).join("；");

function branching() {
  return graph([
    end, node("review", "approval"), node("check", "condition", { keyword: "冲突" }),
    node("ok"), node("start", "agent", { profile_id: local.id, prompt: "检查情节", retries: 2 }),
  ], [edge("start", "check"), edge("check", "review", "yes"), edge("check", "ok", "no"), edge("review", "end"), edge("ok", "end")]);
}

test("draft snapshots and payloads isolate server metadata, revision and mutable fields", () => {
  const original = { ...branching(), id: "saved", novel_id: book, revision: 4, name: " 审阅 ", updated_at: "then" };
  original.nodes[0].extra = 1;
  original.edges[0].extra = 2;
  const edit = workflowDraft(original);
  edit.nodes[0].title = "  完成  ";
  edit.edges[0].target = "review";
  assert.equal(original.nodes[0].title, "结束");
  assert.equal(original.edges[0].target, "check");
  assert.deepEqual(Object.keys(edit).sort(), ["description", "edges", "name", "nodes"]);
  const payload = workflowPayload(edit);
  assert.equal(payload.name, "审阅");
  assert.equal(payload.nodes[0].title, "完成");
  assert.equal(edit.nodes[0].title, "  完成  ");
  assert.equal("extra" in payload.nodes[0], false);
  assert.equal("extra" in payload.edges[0], false);
  assert.equal("revision" in payload, false);
  assert.deepEqual(workflowPayload(edit, 4), { ...payload, revision: 4 });
  assert.deepEqual(workflowPayload(edit, 0), { ...payload, revision: 0 });
});

test("a named starter is valid; new IDs and positions avoid collisions after removals", () => {
  const starter = workflowDraft();
  assert.match(issues(starter), /名称/);
  starter.name = "自检";
  assert.equal(issues(starter), "");
  const list = Array.from(starter.nodes);
  while (list.length < 50) list.push(createWorkflowNode(list, "agent"));
  list.splice(6, 1);
  list.push(createWorkflowNode(list, "agent"));
  assert.equal(new Set(list.map(item => item.id)).size, 50);
  assert.equal(new Set(list.map(item => [item.x, item.y].join())).size, 50);
  assert.ok(list.every(item => /^[A-Za-z][A-Za-z0-9_-]{0,63}$/.test(item.id)));
  assert.deepEqual([-10, 0, 2.6, 8001].map(clampPosition), [0, 0, 3, 8000]);
});

test("node deletion removes both inbound and outbound edges without mutating the source", () => {
  const draft = branching();
  const next = removeWorkflowNode(draft, "check");
  assert.deepEqual(next.edges, [edge("review", "end"), edge("ok", "end")]);
  assert.equal(next.nodes.length, 4);
  assert.equal(draft.edges.length, 5);
  assert.equal(draft.nodes.length, 5);
  assert.match(issues(next), /连接下游/);
});

test("multiple roots, parallel fan-out and merge fan-in give dependency order, not array order", () => {
  const draft = graph([end, node("join", "merge"), node("left"), node("right"), node("fork", "parallel"), node("extra")], [
    edge("fork", "left"), edge("fork", "right"), edge("left", "join"), edge("right", "join"), edge("join", "end"), edge("extra", "end"),
  ]);
  assert.deepEqual(checkWorkflow(draft, profiles, book), { issues: [], order: ["fork", "extra", "left", "right", "join", "end"] });
  const layout = arrangeWorkflow(draft);
  const positions = new Map(layout.nodes.map(item => [item.id, item]));
  assert.ok(draft.edges.every(item => positions.get(item.source).y < positions.get(item.target).y));
  assert.equal(positions.get("left").y, positions.get("right").y);
  assert.notEqual(positions.get("left").x, positions.get("right").x);
  assert.ok(draft.nodes.every(item => item.x === 0 && item.y === 0));
  assert.deepEqual(arrangeWorkflow(layout), layout);
  assert.match(issues(single(node("fork", "parallel"))), /两个下游/);
  assert.match(issues(single(node("join", "merge"))), /两个上游/);
});

test("rejects missing endpoints, loops, duplicate edges, stray sinks and extra or missing ends", () => {
  const draft = branching();
  for (const [item, pattern] of [
    [edge("ok", "missing"), /不存在/], [edge("missing", "ok"), /不存在/], [edge("ok", "ok"), /自己/],
    [edge("end", "start"), /结束节点/], [edge("ok", "end"), /重复/], [edge("ok", "start"), /循环/],
    [edge("start", "ok", "yes"), /始终/], [edge("check", "end"), /是或否/], [edge("check", "end", "yes"), /已有连线/],
  ]) {
    assert.match(connectionProblem(draft, item), pattern);
    const invalid = { ...draft, edges: [...draft.edges, item] };
    assert.match(issues(invalid), pattern);
    assert.deepEqual(checkWorkflow(invalid, profiles, book).order, []);
  }
  assert.match(issues(graph([], [])), /结束节点/);
  assert.match(issues(graph([end, node("more", "end")], [])), /只有一个/);
  assert.match(issues(graph([node("alone"), end], [])), /连接下游/);
  assert.match(issues(graph([node("a"), node("a"), end], [edge("a", "end")])), /标识重复/);
});

test("condition requires upstream input, two distinct branches and keywords except for nonempty", () => {
  const draft = branching();
  assert.equal(issues(draft), "");
  const condition = draft.nodes.find(item => item.kind === "condition");
  condition.keyword = "  ";
  for (const value of ["contains", "not_contains"]) {
    condition.condition = value;
    assert.match(issues(draft), /关键词/);
  }
  condition.condition = null;
  assert.match(issues(draft), /判断方式/);
  condition.condition = "nonempty";
  assert.equal(issues(draft), "");
  assert.match(issues({ ...draft, edges: draft.edges.slice(1) }), /直接上游/);
  assert.match(issues({ ...draft, edges: draft.edges.filter(item => item.branch !== "yes") }), /各连接/);
  draft.edges[2].target = "review";
  assert.match(issues(draft), /不同节点/);
});

test("正式知识与设定检索分别授权，必须指定关键词", () => {
  const reader = { ...local, capabilities: ["read_knowledge"] };
  const lookup = node("lookup", "canon", { profile_id: reader.id, keyword: "雾笛" });
  assert.equal(issues(single(lookup), [reader]), "");
  assert.match(issues(single({ ...lookup, keyword: " " }), [reader]), /关键词/);
  assert.match(issues(single({ ...lookup, profile_id: global.id })), /正式知识/);
  assert.match(issues(single({ ...lookup, kind: "knowledge" }), [reader]), /设定/);
});

test("agents and scoped searches enforce role, capability, prompt and retry limits", () => {
  const agent = node("writer", "agent", { prompt: "写概要", profile_id: local.id, retries: 3 });
  assert.equal(issues(single(agent)), "");
  assert.equal(issues(single({ ...agent, profile_id: global.id })), "");
  assert.match(issues(single(agent), [{ ...local, enabled: false }]), /停用/);
  assert.match(issues(single(agent), [{ ...local, novel_id: "other" }]), /本书/);
  assert.match(issues(single({ ...agent, prompt: "  " })), /提示词/);
  for (const [kind, allowed, denied, pattern] of [["search", local, global, /章节/], ["knowledge", global, local, /设定/]]) {
    const search = node("lookup", kind, { keyword: "旧城", profile_id: allowed.id });
    assert.equal(issues(single(search)), "");
    assert.match(issues(single({ ...search, keyword: "" })), /关键词/);
    assert.match(issues(single({ ...search, profile_id: denied.id })), pattern);
    assert.match(issues(single({ ...search, retries: 1 })), /重试/);
  }
  assert.match(issues(single(node("review", "approval", { profile_id: local.id }))), /不能绑定/);
  assert.match(issues(single(node("report", "report", { retries: 1 }))), /重试/);
});

test("field bounds include limits and reject invalid identifiers, whitespace, fractions and non-finite coordinates", () => {
  const agent = node("Z" + "_".repeat(63), "agent", {
    title: "文".repeat(100), prompt: "稿".repeat(4000), profile_id: local.id,
    keyword: "字".repeat(200), timeout_seconds: 900, retries: 3, x: 8000, y: 0,
  });
  const valid = { ...single(agent), name: "名".repeat(100), description: "述".repeat(1000) };
  assert.equal(issues(valid), "");
  assert.equal(issues(single({ ...agent, timeout_seconds: 5, retries: 0 })), "");
  assert.match(issues({ ...valid, name: " " }), /名称/);
  assert.match(issues({ ...valid, name: valid.name + "!" }), /名称/);
  assert.match(issues({ ...valid, description: valid.description + "!" }), /说明/);
  for (const [field, values, pattern] of [
    ["id", ["", "9step", "节", "a b", agent.id + "a"], /标识/], ["title", [" ", agent.title + "!"], /标题/],
    ["prompt", [agent.prompt + "!"], /提示词/], ["keyword", [agent.keyword + "!"], /关键词/],
    ["x", [NaN, -1, 8001], /坐标/], ["y", [Infinity, -1, 8001], /坐标/],
    ["retries", [-1, 1.5, 4], /重试/], ["timeout_seconds", [4, 5.5, 901, NaN], /超时/],
  ]) for (const value of values) assert.match(issues(single({ ...agent, [field]: value })), pattern);
});

test("maximum graph sizes are accepted and layout remains inside the canvas", () => {
  const nodes = [...Array.from({ length: 49 }, (_, index) => node("n" + index)), end];
  const edges = nodes.slice(1).map((item, index) => edge(nodes[index].id, item.id));
  const chain = graph(nodes, edges);
  assert.equal(issues(chain), "");
  assert.ok(arrangeWorkflow(chain).nodes.every(item => item.x <= 8000 && item.y <= 8000));
  const wide = arrangeWorkflow(graph(nodes, nodes.slice(0, -1).map(item => edge(item.id, "end"))));
  assert.equal(issues(wide), "");
  assert.equal(new Set(wide.nodes.map(item => [item.x, item.y].join())).size, 50);
  for (let start = 0; start < nodes.length && edges.length < 150; start++) {
    for (let next = start + 2; next < nodes.length && edges.length < 150; next++) edges.push(edge(nodes[start].id, nodes[next].id));
  }
  assert.equal(edges.length, 150);
  assert.equal(issues(chain), "");
  assert.match(issues({ ...chain, nodes: [...nodes, node("extra")] }), /50/);
  assert.match(issues({ ...chain, edges: [...edges, edge("n20", "end")] }), /150/);
});
