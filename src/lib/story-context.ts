export type StoryAxis = "world" | "narrative";
export type StoryRange = { axis: StoryAxis; start: number; end: number };
export type StoryRangeDraft = { axis: StoryAxis; start: string; end: string };
export type StorySelection = { plot_line_ids: string[]; include_plot_graph: boolean; time_range: StoryRange | null };
type StoryProfile = {
  id: string; name: string; novel_id: string | null; enabled: boolean; revision: number; capabilities: string[];
};
export type StoryRecipients = { lines: string[]; graph: string[]; events: string[]; expected: Record<string, number> };
export type StoryOptions = {
  plot_lines: { id: string; name: string; kind: string; revision: number }[];
  ranges: Record<StoryAxis, { min: number; max: number } | null>;
};

export const storyLineLimit = 30;
const timeLimit = 1_000_000_000;
const timeError = "起点和终点须为 -1,000,000,000 至 1,000,000,000 的整数。";

export function emptyStorySelection(): StorySelection {
  return { plot_line_ids: [], include_plot_graph: false, time_range: null };
}

export function storyRecipientsFor(novelId: string, models: (StoryProfile | undefined)[], selection: StorySelection): StoryRecipients {
  const profiles = new Map<string, StoryProfile>();
  for (const profile of models) {
    if (profile?.enabled && profile.id && (profile.novel_id === null || profile.novel_id === novelId)
      && Number.isSafeInteger(profile.revision) && profile.revision > 0) profiles.set(profile.id, profile);
  }
  const lines: string[] = [], graph: string[] = [], events: string[] = [];
  const versions = new Map<string, number>();
  for (const profile of profiles.values()) {
    const full = profile.capabilities.includes("read_story_graph");
    const overview = full || profile.capabilities.includes("read_plotlines");
    const timeline = full || profile.capabilities.includes("read_timeline");
    if (full) graph.push(profile.name);
    if (overview) lines.push(profile.name);
    if (timeline) events.push(profile.name);
    if ((overview && selection.plot_line_ids.length) || (timeline && selection.time_range)) {
      versions.set(profile.id, profile.revision);
    }
  }
  return { lines, graph, events, expected: Object.fromEntries(versions) };
}

function validLineId(id: string) {
  return typeof id === "string" && id.trim() !== "" && !id.includes("\0") && Array.from(id).length <= 120;
}

export function toggleStoryLine(value: StorySelection, id: string, options: StoryOptions | undefined, recipients: string[]): StorySelection {
  const ids = new Set(value.plot_line_ids);
  if (!ids.delete(id)) {
    if (!recipients.length || ids.size >= storyLineLimit || !validLineId(id) || !options?.plot_lines.some(line => line.id === id)) return value;
    ids.add(id);
  }
  return { plot_line_ids: [...ids], include_plot_graph: ids.size > 0 && value.include_plot_graph, time_range: value.time_range };
}

export function storyRangeProblem(range: StoryRange, options?: StoryOptions): string {
  if (range.axis !== "world" && range.axis !== "narrative") return "请选择世界时间或叙事顺序。";
  if (![range.start, range.end].every(point => Number.isInteger(point) && Math.abs(point) <= timeLimit)) return timeError;
  if (range.start > range.end) return "时间段起点不能晚于终点。";
  if (options) {
    const bounds = options.ranges[range.axis];
    if (!bounds) return "该时间轴暂无已排序的故事事件。";
    if (range.end < bounds.min || range.start > bounds.max) return "时间段与本书事件范围没有交集。";
  }
  return "";
}

export function initialStoryRange(options: StoryOptions | undefined, axis?: StoryAxis): StoryRange | null {
  if (!options) return null;
  const chosen = axis ?? (options.ranges.world ? "world" : "narrative");
  const bounds = options.ranges[chosen];
  if (!bounds) return null;
  const range = { axis: chosen, start: bounds.min, end: bounds.max };
  return storyRangeProblem(range) ? null : range;
}

export function parseStoryRange(draft: StoryRangeDraft, options?: StoryOptions) {
  if (![draft.start, draft.end].every(text => typeof text === "string" && /^[+-]?[0-9]+$/.test(text))) {
    return { range: null, problem: timeError };
  }
  const range = { axis: draft.axis, start: Number(draft.start), end: Number(draft.end) };
  const problem = storyRangeProblem(range, options);
  return { range: problem ? null : range, problem };
}

export function cleanStorySelection(value: StorySelection, options: StoryOptions | undefined): StorySelection {
  const available = options && new Set(options.plot_lines.map(line => line.id));
  const ids = [...new Set(value.plot_line_ids)].filter(id => validLineId(id) && (!available || available.has(id)));
  return {
    plot_line_ids: ids,
    include_plot_graph: ids.length > 0 && value.include_plot_graph,
    time_range: value.time_range && !storyRangeProblem(value.time_range, options) ? value.time_range : null,
  };
}

export function storySelectionProblem(value: StorySelection, options: StoryOptions | undefined, recipients: StoryRecipients): string {
  if (!value.plot_line_ids.length && value.time_range === null) return "";
  if (value.plot_line_ids.length && !recipients.lines.length) return "没有可接收剧情线概览的档案，请移除剧情线或更换档案。";
  if (value.plot_line_ids.length && value.include_plot_graph && !recipients.graph.length)
    return "没有可接收剧情图的档案，请取消附带节点与连线或更换档案。";
  if (value.time_range && !recipients.events.length) return "没有可接收时段事件的档案，请移除时间段或更换档案。";
  if (value.plot_line_ids.length > storyLineLimit) return "最多选择 30 条剧情线。";
  if (value.time_range) {
    const problem = storyRangeProblem(value.time_range, options);
    if (problem) return problem;
  }
  if (!options) return "暂时无法核对剧情线与时间段，请等待预览或清空选择。";
  if (cleanStorySelection(value, options).plot_line_ids.length !== new Set(value.plot_line_ids).size) {
    return "所选剧情线已失效或不属于本书。";
  }
  return "";
}
