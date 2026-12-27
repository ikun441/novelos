import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import ts from "typescript";

const source = await readFile(new URL("../src/lib/insights.ts", import.meta.url), "utf8");
const compiled = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
}).outputText;
const {
  chapterEvidence, chapterViews, checkInsights, insightQuery, insightRanges, narrativeStats, offsetLabel,
  percentage, rate, serializeInsights, snapshotTime, writingTrend,
} = await import(`data:text/javascript;base64,${Buffer.from(compiled).toString("base64")}`);

function fixture(days = 7, novel_id = "book", utc_offset = 480) {
  const daily = Array.from({ length: days }, (_, index) => ({
    day: new Date(Date.UTC(2024, 2, 2 - days + index)).toISOString().slice(0, 10),
    words: index === 1 ? 15 : index === 3 ? 20 : 0,
  }));
  return {
    novel_id, days, utc_offset, as_of: "2024-03-01T10:20:00+08:00",
    writing: {
      total_words: 120, target_words: 200, completed_chapters: 1, chapter_count: 2, updated_at: "2024-02-29T17:00:00Z",
      added_words: 35, previous_words: 50, active_days: 2, daily, history_gaps: 1,
    },
    characters: [{
      id: "person", name: "甲", revision: 2, appearances: 3, planned: 1, chapter_ids: ["first"],
      covered_words: 80, relationships: 2, relationship_changes: 3, state_changes: 4, arc: "档案弧光\n第二行",
    }],
    plot: {
      node_count: 3, completed_nodes: 1, branch_points: 1, branch_edges: 2,
      turns: [{ id: "turn", title: "转折", chapter_ids: ["second", "first"] }],
      lines: [
        { id: "main", name: "线一", kind: "主线", node_count: 3, completed: 1, last_activity: "2024-01-31T00:00:00Z", idle_days: 30, stalled: true },
        { id: "other", name: "线二", kind: "支线", node_count: 0, completed: 0, last_activity: null, idle_days: null, stalled: false },
      ],
      foreshadowing: { open: 1, partial: 2, resolved: 3, abandoned: 4, overdue: 1 },
    },
    chapters: [
      { id: "first", title: "开篇", position: 1, revision: 3, status: "已完成", words: 80, paragraphs: 4, dialogue_words: 10, scene_breaks: 1, conflict_nodes: 2, viewpoints: ["甲"] },
      { id: "second", title: "后续", position: 2, revision: 5, status: "草稿", words: 40, paragraphs: 1, dialogue_words: 20, scene_breaks: 2, conflict_nodes: 0, viewpoints: [] },
    ],
    methods: { writing: "正增量", characters: "实际出场", plot: "节点进度", narrative: "视角或 POV 标注" },
  };
}

test("queries encode the novel ID and use only supported windows and fixed offsets", () => {
  assert.deepEqual(insightRanges, [7, 30, 90]);
  assert.deepEqual(insightQuery("书/一?", 30, 480), {
    novelId: "书/一?", days: 30, offset: 480,
    path: "/novels/%E4%B9%A6%2F%E4%B8%80%3F/insights?days=30&utc_offset=480",
  });
  assert.equal(insightQuery("book", 7, -721).offset, -720);
  assert.equal(insightQuery("book", 90, 900).offset, 840);
  assert.equal(insightQuery("book", 7, NaN).offset, 480);
  assert.throws(() => insightQuery(" ", 30, 0));
  assert.throws(() => insightQuery("book", 14, 0));
});

test("times use the requested offset once, including leap days and year boundaries", () => {
  assert.equal(offsetLabel(-210), "UTC-03:30");
  assert.equal(offsetLabel(345), "UTC+05:45");
  assert.equal(offsetLabel(0), "UTC+00:00");
  assert.equal(snapshotTime("2024-03-01T10:20:00+08:00", 480), "2024-03-01 10:20");
  assert.equal(snapshotTime("2024-03-01T00:00:00Z", -210), "2024-02-29 20:30");
  assert.equal(snapshotTime("2023-12-31T23:15:00", 60), "2024-01-01 00:15");
  assert.equal(snapshotTime(null, 480), "—");
  assert.equal(snapshotTime("invalid", 0), "—");
});

test("responses must belong to the selected novel, window and offset", () => {
  for (const days of insightRanges) checkInsights(fixture(days), insightQuery("book", days, 480));
  const data = fixture();
  for (const query of [insightQuery("other", 7, 480), insightQuery("book", 30, 480), insightQuery("book", 7, 0)]) {
    assert.throws(() => checkInsights(data, query), /作品、范围或时区/);
  }
});

test("daily series reject missing days, invalid dates, duplicate dates and reversed order", () => {
  for (const mutate of [
    daily => daily.pop(), daily => daily.reverse(), daily => { daily[2].day = daily[1].day; },
    daily => { daily[0].day = "2024-02-20"; }, daily => { daily[6].day = "2024-02-30"; },
    daily => { daily[0].words = -1; },
  ]) {
    const data = fixture();
    mutate(data.writing.daily);
    assert.throws(() => checkInsights(data, insightQuery("book", 7, 480)), /每日新增/);
  }
});

test("invalid nested fields and ambiguous record IDs cannot become exportable snapshots", () => {
  for (const mutate of [
    data => { delete data.methods.narrative; }, data => { data.characters[0].chapter_ids = null; },
    data => { data.chapters[0].viewpoints = [1]; }, data => { data.plot.lines[0].stalled = "false"; },
    data => { data.plot.foreshadowing.overdue = -1; }, data => { data.chapters.push(data.chapters[0]); },
  ]) {
    const data = fixture();
    mutate(data);
    assert.throws(() => checkInsights(data, insightQuery("book", 7, 480)), /快照不完整/);
  }
});

test("unavailable rates are not zero and targets can exceed 100 percent", () => {
  assert.equal(percentage(0, 0), "—");
  assert.equal(rate(3, 0, 1000), "—");
  assert.equal(percentage(0, 50), "0%");
  assert.equal(percentage(1, 30000), "<0.01%");
  assert.equal(percentage(29999, 30000), ">99.99%");
  assert.equal(percentage(120, 100), "120%");
  assert.equal(rate(2, 120, 1000), "16.67");
});

test("writing averages include inactive dates and comparisons never divide by zero", () => {
  const { writing } = fixture();
  assert.deepEqual(writingTrend(writing), { delta: -15, change: "30%", average: "5", peak: 20 });
  assert.deepEqual(writingTrend({ ...writing, previous_words: 0 }), { delta: 35, change: null, average: "5", peak: 20 });
  assert.equal(writingTrend({ ...writing, previous_words: 35 }).change, "0%");
});

test("chapter numbers are consecutive after sorting zero-based, sparse or imported positions without changing export", () => {
  for (const positions of [[0, 1], [0, 42], [1, 2], [1, 30], [12, 87]]) {
    const data = fixture();
    data.chapters[0].position = positions[0];
    data.chapters[1].position = positions[1];
    data.chapters.reverse();
    const original = structuredClone(data);
    const views = chapterViews(data.chapters);
    assert.deepEqual(views.map(chapter => [chapter.id, chapter.ordinal, chapter.label]), [
      ["first", 1, "第 1 章 · 开篇"], ["second", 2, "第 2 章 · 后续"],
    ]);
    assert.notEqual(views[0], data.chapters[1]);
    const index = new Map(views.map(chapter => [chapter.id, chapter]));
    assert.equal(chapterEvidence(data.characters[0].chapter_ids, index).found[0].ordinal, 1);
    assert.deepEqual(chapterEvidence(data.plot.turns[0].chapter_ids, index).found, views);
    assert.equal(narrativeStats(views).unmarked[0].label, "第 2 章 · 后续");
    assert.deepEqual(data, original);
    assert.deepEqual(JSON.parse(serializeInsights(data)), original);
  }
  assert.deepEqual(chapterViews([]), []);
});

test("chapter evidence deduplicates, sorts by displayed order and preserves unresolved IDs", () => {
  const chapters = chapterViews(fixture().chapters);
  const index = new Map(chapters.map(chapter => [chapter.id, chapter]));
  assert.deepEqual(chapterEvidence(["second", "missing", "first", "second", "missing"], index), { found: chapters, missing: ["missing"] });
  assert.deepEqual(chapterEvidence([], index), { found: [], missing: [] });
});

test("narrative rates use raw totals and viewpoints count explicit names once per chapter", () => {
  const { chapters } = fixture();
  chapters[0].viewpoints = [" 甲", "甲", "乙", ""];
  chapters[1].viewpoints = [" "];
  const extra = { ...chapters[1], id: "third", viewpoints: ["乙"] };
  const views = chapterViews([...chapters, extra]);
  const stats = narrativeStats(views);
  assert.deepEqual(stats.totals, { words: 160, paragraphs: 6, dialogue_words: 50, scene_breaks: 5, conflict_nodes: 2 });
  assert.deepEqual(stats.unmarked, [views[1]]);
  assert.deepEqual(stats.viewpoints, [{ name: "乙", chapters: [views[0], views[2]] }, { name: "甲", chapters: [views[0]] }]);
  assert.deepEqual(narrativeStats([]).viewpoints, []);
});

test("a valid empty snapshot retains the complete zero-growth window without inventing data", () => {
  const data = fixture();
  data.chapters = [];
  data.characters = [];
  data.plot = { node_count: 0, completed_nodes: 0, branch_points: 0, branch_edges: 0, turns: [], lines: [],
    foreshadowing: { open: 0, partial: 0, resolved: 0, abandoned: 0, overdue: 0 } };
  Object.assign(data.writing, { total_words: 0, target_words: 0, chapter_count: 0, completed_chapters: 0, added_words: 0, previous_words: 0, active_days: 0, history_gaps: 0 });
  for (const day of data.writing.daily) day.words = 0;
  checkInsights(data, insightQuery("book", 7, 480));
  assert.deepEqual(writingTrend(data.writing), { delta: 0, change: null, average: "0", peak: 0 });
  assert.deepEqual(JSON.parse(serializeInsights(data)), data);
});

test("JSON export retains the loaded contract including evidence and methods but excludes chapter text", () => {
  const expected = fixture(90);
  const data = structuredClone(expected);
  data.chapters[0].content = "不应导出的章节正文";
  data.characters[0].profile_json = "不应导出的其他档案字段";
  data.plot.lines[0].notes = "不应导出的备注";
  data.manuscript = "不应导出的原文";
  checkInsights(data, insightQuery("book", 90, 480));
  assert.deepEqual(JSON.parse(serializeInsights(data)), expected);
  assert.equal(data.chapters[0].content, "不应导出的章节正文");
});
