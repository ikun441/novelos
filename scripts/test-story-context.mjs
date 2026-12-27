import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import ts from "typescript";

const source = await readFile(new URL("../src/lib/story-context.ts", import.meta.url), "utf8");
const compiled = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
}).outputText;
const {
  cleanStorySelection, emptyStorySelection, initialStoryRange, parseStoryRange, storyLineLimit,
  storyRangeProblem, storySelectionProblem, toggleStoryLine,
} = await import("data:text/javascript;base64," + Buffer.from(compiled).toString("base64"));

const recipients = ["主编"];
const lines = Array.from({ length: 31 }, (_, index) => ({ id: "line-" + index, name: "同名", kind: "支线", revision: index + 1 }));
const options = { plot_lines: lines, ranges: { world: { min: -8, max: 0 }, narrative: { min: 5, max: 18 } } };
const world = { axis: "world", start: -8, end: 0 };
const narrative = { axis: "narrative", start: 5, end: 18 };
const selection = { plot_line_ids: ["line-0", "line-1"], time_range: world };

test("默认不携带故事资料，整本作品与预览选项均不触发自动选择", () => {
  const empty = emptyStorySelection();
  assert.deepEqual(empty, { plot_line_ids: [], time_range: null });
  assert.equal(storySelectionProblem(empty, undefined, []), "");
  assert.deepEqual(cleanStorySelection({ ...empty, mode: "full_book", entity_ids: ["line-1"] }, options), empty);
  empty.plot_line_ids.push("line-0");
  assert.deepEqual(emptyStorySelection().plot_line_ids, []);
});

test("逐条手选按 ID 区分同名项、保序去重，切换不影响时间段或源数组", () => {
  const value = Object.freeze({ plot_line_ids: Object.freeze(["line-1", "line-0", "line-1"]), time_range: world });
  const next = toggleStoryLine(value, "line-2", options, recipients);
  assert.deepEqual(next, { plot_line_ids: ["line-1", "line-0", "line-2"], time_range: world });
  assert.deepEqual(toggleStoryLine(value, "line-1", options, recipients), { plot_line_ids: ["line-0"], time_range: world });
  assert.equal(storySelectionProblem(next, options, recipients), "");
});

test("最多 30 条，到达上限仍可移除后换选，拒绝越限请求", () => {
  assert.equal(storyLineLimit, 30);
  const ids = lines.map(line => line.id);
  const full = { plot_line_ids: ids.slice(0, 30), time_range: null };
  assert.equal(storySelectionProblem(full, options, recipients), "");
  assert.equal(toggleStoryLine(full, ids[30], options, recipients), full);
  const removed = toggleStoryLine(full, ids[0], options, recipients);
  assert.deepEqual(toggleStoryLine(removed, ids[30], options, recipients).plot_line_ids, ids.slice(1));
  assert.match(storySelectionProblem({ ...full, plot_line_ids: ids }, options, recipients), /30/);
});

test("无接收权限不能添加剧情线或使用已选时间段，但可移除选择", () => {
  const empty = emptyStorySelection();
  assert.equal(toggleStoryLine(empty, "line-0", options, []), empty);
  assert.match(storySelectionProblem({ ...empty, time_range: world }, options, []), /档案/);
  assert.match(storySelectionProblem({ ...selection, time_range: null }, options, []), /档案/);
  assert.deepEqual(toggleStoryLine(selection, "line-1", options, []), { plot_line_ids: ["line-0"], time_range: world });
});

test("预览未就绪时禁止添加，不把暂时未知的条目误判为已删除", () => {
  assert.equal(initialStoryRange(undefined), null);
  assert.equal(toggleStoryLine(selection, "line-2", undefined, recipients), selection);
  assert.match(storySelectionProblem(selection, undefined, recipients), /预览/);
  assert.deepEqual(cleanStorySelection(selection, undefined), selection);
  assert.deepEqual(toggleStoryLine(selection, "line-0", undefined, []).plot_line_ids, ["line-1"]);
});

test("不可选外书或无效标识，按码点检查上限，清理仅移除失效部分", () => {
  const invalid = ["foreign", "", "  ", "a\0b", "字".repeat(121)];
  const longest = "😀".repeat(120);
  const available = { ...options, plot_lines: [...lines, ...[...invalid.slice(1), longest].map(id => ({ ...lines[0], id }))] };
  for (const id of invalid) assert.equal(toggleStoryLine(selection, id, available, recipients), selection);
  const stale = { plot_line_ids: ["line-1", ...invalid, longest, "line-1"], time_range: world };
  assert.match(storySelectionProblem(stale, available, recipients), /失效/);
  assert.deepEqual(cleanStorySelection(stale, available), { plot_line_ids: ["line-1", longest], time_range: world });
});

test("按轴自动填入端点，世界轴无值时回退到叙事轴，单点 0 仍可选", () => {
  assert.deepEqual(initialStoryRange(options), world);
  assert.deepEqual(initialStoryRange(options, "narrative"), narrative);
  assert.deepEqual(initialStoryRange(options, "world"), world);
  const only = { ...options, ranges: { world: null, narrative: { min: 0, max: 0 } } };
  assert.deepEqual(initialStoryRange(only), { axis: "narrative", start: 0, end: 0 });
  assert.equal(initialStoryRange(only, "world"), null);
  assert.equal(initialStoryRange({ ...options, ranges: { world: null, narrative: null } }), null);
});

test("允许显式正负号、零、同点和正负十亿边界，草稿不改动已选值", () => {
  const draft = Object.freeze({ axis: "world", start: "-1000000000", end: "+1000000000" });
  assert.deepEqual(parseStoryRange(draft, options), { range: { axis: "world", start: -1e9, end: 1e9 }, problem: "" });
  assert.deepEqual(parseStoryRange({ ...draft, start: "0", end: "0" }, options).range, { axis: "world", start: 0, end: 0 });
  assert.deepEqual(parseStoryRange({ axis: "narrative", start: "5", end: "18" }, options).range, narrative);
});

test("拒绝空白、部分输入、非十进制、科学计数、浮点、越界与非法时间轴", () => {
  for (const text of ["", " 0", "1 ", "1\n", "-", "+", "1.0", "1e3", "0x10", "１２", "-1000000001", "+1000000001", "9".repeat(500)]) {
    const parsed = parseStoryRange({ axis: "world", start: text, end: text });
    assert.equal(parsed.range, null, text);
    assert.match(parsed.problem, /整数/, text);
  }
  for (const point of [true, null, "5", NaN, Infinity, 0.1, -1_000_000_001, 1_000_000_001]) {
    assert.match(storyRangeProblem({ ...world, end: point }), /整数/);
  }
  assert.ok(storyRangeProblem({ ...world, axis: "unknown" }, options));
  assert.match(parseStoryRange({ axis: "world", start: "0", end: "-1" }, options).problem, /晚于/);
});

test("按所选轴判断闭区间交集，不裁剪用户输入，保留可能含事件的区间", () => {
  for (const [start, end] of [[-14, -8], [0, 9], [-5, -4]]) {
    const range = { axis: "world", start, end };
    assert.equal(storyRangeProblem(range, options), "");
    assert.deepEqual(cleanStorySelection({ ...selection, time_range: range }, options).time_range, range);
  }
  assert.match(storyRangeProblem({ ...world, start: 1, end: 5 }, options), /交集/);
  assert.match(storyRangeProblem({ ...world, axis: "narrative" }, options), /交集/);
  assert.match(storyRangeProblem({ ...world, start: -12, end: -9 }, options), /交集/);
});

test("预览更新后时间轴或剧情线失效，可显式清理而不替换轴、不引入新选择", () => {
  const refreshed = { plot_lines: [lines[0], lines[9]], ranges: { ...options.ranges, world: null } };
  assert.match(storySelectionProblem(selection, refreshed, recipients), /暂无/);
  const cleaned = cleanStorySelection(selection, refreshed);
  assert.deepEqual(cleaned, { plot_line_ids: ["line-0"], time_range: null });
  assert.equal(storySelectionProblem(cleaned, refreshed, recipients), "");
  assert.deepEqual(selection.time_range, world);
});
