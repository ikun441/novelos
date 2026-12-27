export const insightRanges = [7, 30, 90] as const;
export type InsightDays = typeof insightRanges[number];
export type InsightSection = "writing" | "characters" | "plot" | "narrative";

export type InsightChapter = {
  id: string;
  title: string;
  position: number;
  revision: number;
  status: string;
  words: number;
  paragraphs: number;
  dialogue_words: number;
  scene_breaks: number;
  conflict_nodes: number;
  viewpoints: string[];
};

export type Insights = {
  novel_id: string;
  days: InsightDays;
  utc_offset: number;
  as_of: string;
  writing: {
    total_words: number; target_words: number; completed_chapters: number; chapter_count: number; updated_at: string;
    added_words: number; previous_words: number; active_days: number; history_gaps: number;
    daily: { day: string; words: number }[];
  };
  characters: {
    id: string; name: string; revision: number; appearances: number; planned: number; chapter_ids: string[];
    covered_words: number; relationships: number; relationship_changes: number; state_changes: number; arc: string;
  }[];
  plot: {
    node_count: number; completed_nodes: number; branch_points: number; branch_edges: number;
    turns: { id: string; title: string; chapter_ids: string[] }[];
    lines: {
      id: string; name: string; kind: string; node_count: number; completed: number;
      last_activity: string | null; idle_days: number | null; stalled: boolean;
    }[];
    foreshadowing: { open: number; partial: number; resolved: number; abandoned: number; overdue: number };
  };
  chapters: InsightChapter[];
  methods: Record<InsightSection, string>;
};

export function insightQuery(novelId: string, days: InsightDays, localOffset: number) {
  if (!novelId.trim() || !insightRanges.includes(days)) throw new Error("请选择作品和统计范围。");
  const offset = Number.isInteger(localOffset) ? Math.min(840, Math.max(-720, localOffset)) : 480;
  return {
    novelId, days, offset,
    path: `/novels/${encodeURIComponent(novelId)}/insights?days=${days}&utc_offset=${offset}`,
  };
}

export function offsetLabel(minutes: number) {
  const absolute = Math.abs(minutes);
  return "UTC" + (minutes < 0 ? "-" : "+") + String(Math.floor(absolute / 60)).padStart(2, "0") + ":" + String(absolute % 60).padStart(2, "0");
}

export function snapshotTime(timestamp: string | null, offset: number) {
  if (!timestamp) return "—";
  const instant = /(?:Z|[+-]\d\d:\d\d)$/i.test(timestamp) ? timestamp : timestamp + "Z";
  const date = new Date(Date.parse(instant) + offset * 60000);
  return Number.isNaN(date.valueOf()) ? "—" : date.toISOString().slice(0, 16).replace("T", " ");
}

const count = (value: number) => Number.isSafeInteger(value) && value >= 0;
const strings = (values: string[]) => Array.isArray(values) && values.every(value => typeof value === "string");
const records = (values: { id: string }[]) => Array.isArray(values) && values.every(value => typeof value?.id === "string" && value.id.trim()) &&
  new Set(values.map(value => value.id)).size === values.length;

export function checkInsights(data: Insights, query: ReturnType<typeof insightQuery>) {
  if (!data || data.novel_id !== query.novelId || data.days !== query.days || data.utc_offset !== query.offset) {
    throw new Error("响应与当前作品、范围或时区不符，请刷新。");
  }
  const { writing, plot, characters, chapters, methods } = data;
  const marks = plot?.foreshadowing;
  if (!writing || !plot || !marks || typeof data.as_of !== "string" || typeof writing.updated_at !== "string" ||
    ![methods?.writing, methods?.characters, methods?.plot, methods?.narrative].every(value => typeof value === "string") ||
    ![writing.total_words, writing.target_words, writing.completed_chapters, writing.chapter_count, writing.added_words,
      writing.previous_words, writing.active_days, writing.history_gaps, plot.node_count, plot.completed_nodes, plot.branch_points,
      plot.branch_edges, marks.open, marks.partial, marks.resolved, marks.abandoned, marks.overdue].every(count) ||
    !records(chapters) || chapters.some(chapter => !strings([chapter.title, chapter.status]) || !strings(chapter.viewpoints) ||
      ![chapter.position, chapter.revision, chapter.words, chapter.paragraphs, chapter.dialogue_words, chapter.scene_breaks, chapter.conflict_nodes].every(count)) ||
    !records(characters) || characters.some(person => !strings([person.name, person.arc]) || !strings(person.chapter_ids) ||
      ![person.revision, person.appearances, person.planned, person.covered_words, person.relationships, person.relationship_changes, person.state_changes].every(count)) ||
    !records(plot.turns) || plot.turns.some(turn => typeof turn.title !== "string" || !strings(turn.chapter_ids)) ||
    !records(plot.lines) || plot.lines.some(line => !strings([line.name, line.kind]) || !count(line.node_count) || !count(line.completed) ||
      (line.idle_days !== null && !count(line.idle_days)) || (line.last_activity !== null && typeof line.last_activity !== "string") || typeof line.stalled !== "boolean")) {
    throw new Error("创作快照不完整，请刷新。");
  }
  const daily = writing.daily;
  if (!Array.isArray(daily) || daily.length !== query.days || daily.some((entry, index) => {
    if (!entry || !count(entry.words) || typeof entry.day !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(entry.day)) return true;
    const date = new Date(entry.day);
    return Number.isNaN(date.valueOf()) || date.toISOString().slice(0, 10) !== entry.day ||
      (index > 0 && date.valueOf() - Date.parse(daily[index - 1].day) !== 86400000);
  })) throw new Error("每日新增记录缺失或日期不连续，请刷新。");
}

const decimal = new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 2 });

export function rate(numerator: number, denominator: number, scale = 1) {
  if (denominator <= 0) return "—";
  const result = numerator / denominator * scale;
  if (result > 0 && result < 0.01) return "<0.01";
  if (scale === 100 && numerator < denominator && result > 99.99) return ">99.99";
  return decimal.format(result);
}

export function percentage(part: number, total: number) {
  return total > 0 ? rate(part, total, 100) + "%" : "—";
}

export function writingTrend(writing: Insights["writing"]) {
  const delta = writing.added_words - writing.previous_words;
  return {
    delta,
    change: writing.previous_words ? percentage(Math.abs(delta), writing.previous_words) : null,
    average: rate(writing.added_words, writing.daily.length),
    peak: writing.daily.reduce((highest, entry) => Math.max(highest, entry.words), 0),
  };
}

export type InsightChapterView = InsightChapter & { ordinal: number; label: string };

export function chapterViews(chapters: readonly InsightChapter[]): InsightChapterView[] {
  return [...chapters].sort((left, right) => left.position - right.position).map((chapter, index) => {
    const ordinal = index + 1;
    return { ...chapter, ordinal, label: `第 ${ordinal} 章 · ${chapter.title.trim() || "未命名章节"}` };
  });
}

export function narrativeStats(chapters: InsightChapterView[]) {
  const totals = { words: 0, paragraphs: 0, dialogue_words: 0, conflict_nodes: 0, scene_breaks: 0 };
  const viewpoints = new Map<string, InsightChapterView[]>();
  const unmarked: InsightChapterView[] = [];
  for (const chapter of chapters) {
    totals.words += chapter.words;
    totals.paragraphs += chapter.paragraphs;
    totals.dialogue_words += chapter.dialogue_words;
    totals.conflict_nodes += chapter.conflict_nodes;
    totals.scene_breaks += chapter.scene_breaks;
    const names = new Set(chapter.viewpoints.map(name => name.trim()).filter(Boolean));
    if (!names.size) unmarked.push(chapter);
    for (const name of names) {
      const group = viewpoints.get(name) ?? [];
      group.push(chapter);
      viewpoints.set(name, group);
    }
  }
  return {
    totals, unmarked,
    viewpoints: Array.from(viewpoints, ([name, entries]) => ({ name, chapters: entries }))
      .sort((left, right) => right.chapters.length - left.chapters.length),
  };
}

export function chapterEvidence(ids: string[], chapters: ReadonlyMap<string, InsightChapterView>) {
  const found: InsightChapterView[] = [];
  const missing: string[] = [];
  for (const id of new Set(ids)) {
    const chapter = chapters.get(id);
    if (chapter) found.push(chapter);
    else missing.push(id);
  }
  return { found: found.sort((left, right) => left.ordinal - right.ordinal), missing };
}

export function serializeInsights(data: Insights) {
  return JSON.stringify(data, [
    "novel_id", "days", "utc_offset", "as_of", "writing", "characters", "plot", "chapters", "methods", "narrative",
    "total_words", "target_words", "completed_chapters", "chapter_count", "updated_at", "added_words", "previous_words",
    "active_days", "daily", "day", "words", "history_gaps", "id", "name", "revision", "appearances", "planned", "chapter_ids",
    "covered_words", "relationships", "relationship_changes", "state_changes", "arc", "node_count", "completed_nodes",
    "branch_points", "branch_edges", "turns", "title", "lines", "kind", "completed", "last_activity", "idle_days", "stalled",
    "foreshadowing", "open", "partial", "resolved", "abandoned", "overdue", "position", "status", "paragraphs", "dialogue_words",
    "scene_breaks", "conflict_nodes", "viewpoints",
  ], 2);
}
