import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import ts from "typescript";

const source = await readFile(new URL("../src/lib/timeline-audit.ts", import.meta.url), "utf8");
const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { timelineReferenceRoles, orderedTimelineConflicts, timelineConflictTargets } = await import("data:text/javascript;base64," + Buffer.from(compiled).toString("base64"));
const roles = (type, kind) => timelineReferenceRoles(type, kind).map((option) => option.value);

test("角色关系显式可选，章节与一般设定不接受人物语义", () => {
  assert.deepEqual(roles("entity", "角色"), ["关联", "参与人物", "出生人物", "死亡人物", "移动人物"]);
  for (const kind of [undefined, "角色", "地点", "设定", "组织"]) assert.deepEqual(roles("chapter", kind), ["关联"]);
  for (const kind of [undefined, "设定", "组织", "事件", "角色备注"]) assert.deepEqual(roles("entity", kind), ["关联"]);
});

test("地点使用独立语义，返回值互不共享或改写", () => {
  for (const kind of ["地理", "地点", "区域", "国家", "城市"]) assert.deepEqual(roles("entity", kind), ["关联", "发生地点", "出发地点", "到达地点"]);
  const first = timelineReferenceRoles("entity", "角色");
  first[0].value = "不应保存";
  assert.equal(roles("entity", "角色")[0], "关联");
});

test("稳定优先显示错误，其次警告与信息，不改源列表或对象", () => {
  const input = Object.freeze(["info", "warning", "error", "error", "info", "warning"].map((severity, index) => Object.freeze({ severity, index })));
  const sorted = orderedTimelineConflicts(input);
  assert.deepEqual(sorted.map((item) => item.index), [2, 3, 1, 5, 0, 4]);
  assert.equal(sorted[0], input[2]);
  assert.equal(input[0].severity, "info");
  assert.deepEqual(orderedTimelineConflicts([]), []);
});

test("冲突跳转仅开放当前作品中存在的事件，过滤外书、失效与重复 ID", () => {
  const events = Object.freeze([{ id: "first", title: "出生", novel_id: "book" }, { id: "second", title: "行动", novel_id: "other" }]);
  const issue = Object.freeze({ event_ids: Object.freeze(["first", "second", "missing", "first"]) });
  assert.deepEqual(timelineConflictTargets(issue, events, "book"), [events[0]]);
  assert.deepEqual(timelineConflictTargets(issue, [], "book"), []);
  assert.deepEqual(timelineConflictTargets(issue, events, "unknown"), []);
  assert.deepEqual(issue.event_ids, ["first", "second", "missing", "first"]);
});
