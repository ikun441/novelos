import type { PlotNodeLevel } from "./api";

export type PlotLevelStyle = "plain" | "tinted" | "outline";
export type PlotLevel = { code: PlotNodeLevel; name: string; style: PlotLevelStyle };
export type PlotLevelUpdate = { revision: number; levels: PlotLevel[] };
export type PlotLevelConfig = PlotLevelUpdate & { novel_id: string };

export const plotLevelStyles: { value: PlotLevelStyle; label: string }[] = [
  { value: "plain", label: "简洁" },
  { value: "tinted", label: "着色" },
  { value: "outline", label: "描边" },
];

export function defaultPlotLevels(): PlotLevel[] {
  return [
    { code: "S", name: "决定全书走向", style: "plain" },
    { code: "A", name: "重大转折", style: "plain" },
    { code: "B", name: "重要剧情", style: "plain" },
    { code: "C", name: "普通剧情", style: "plain" },
    { code: "D", name: "补充内容", style: "plain" },
  ];
}

const codes = new Set(defaultPlotLevels().map(level => level.code));

export function movePlotLevel(levels: PlotLevel[], code: PlotNodeLevel, direction: -1 | 1) {
  const position = levels.findIndex(level => level.code === code);
  const target = position + direction;
  if (position < 0 || target < 0 || target >= levels.length) return levels;
  const next = levels.slice();
  next.splice(target, 0, ...next.splice(position, 1));
  return next;
}

function foldedName(name: string) {
  return Array.from(name, character => {
    if (character === "ı") return character;
    if (character === "ẞ") return "ss";
    if (/\p{Script=Cherokee}/u.test(character)) return character.toUpperCase();
    return character.toUpperCase().toLowerCase();
  }).join("");
}

function trimName(name: string) {
  let start = 0;
  let end = name.length;
  while (start < end && /\p{Z}/u.test(name[start])) start++;
  while (end > start && /\p{Z}/u.test(name[end - 1])) end--;
  return name.slice(start, end);
}

export function plotLevelProblem(levels: PlotLevel[]): { codes: PlotNodeLevel[]; message: string } | null {
  if (!Array.isArray(levels) || levels.length !== codes.size || levels.some(level => !level || !codes.has(level.code))
    || new Set(levels.map(level => level.code)).size !== codes.size) {
    return { codes: [], message: "S、A、B、C、D 五个等级必须各出现一次。" };
  }
  const names = new Map<string, PlotNodeLevel>();
  for (const { code, name, style } of levels) {
    if (!plotLevelStyles.some(option => option.value === style)) return { codes: [code], message: code + " 级样式无效。" };
    const trimmed = typeof name === "string" ? trimName(name) : "";
    if (!trimmed || trimmed.length > 32 || Array.from(trimmed).length > 16) {
      return { codes: [code], message: code + " 级名称去除首尾空格后应为 1–16 个字符。" };
    }
    if (/[\p{Cc}\p{Cs}]/u.test(name)) return { codes: [code], message: code + " 级名称不能含控制字符或无效字符。" };
    const key = foldedName(trimmed);
    const other = names.get(key);
    if (other) return { codes: [other, code], message: other + " 级与 " + code + " 级名称重复，不区分大小写。" };
    names.set(key, code);
  }
  return null;
}

export function samePlotLevels(first: PlotLevel[], second: PlotLevel[]) {
  return first.length === second.length && first.every(({ code, name, style }, index) => (
    code === second[index].code && trimName(name) === trimName(second[index].name) && style === second[index].style
  ));
}

function validRevision(value: unknown): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value >= 0;
}

function levelPayload({ revision, levels }: PlotLevelUpdate): PlotLevelUpdate {
  if (!validRevision(revision)) throw new Error("等级配置版本无效。");
  const problem = plotLevelProblem(levels);
  if (problem) throw new Error(problem.message);
  return { revision, levels: levels.map(({ code, name, style }) => ({ code, name: trimName(name), style })) };
}

export class PlotLevelConflict extends Error {}

export async function requestPlotLevels(novelId: string, signal: AbortSignal, update?: PlotLevelUpdate): Promise<PlotLevelConfig> {
  if (!novelId.trim() || novelId.includes("\0") || novelId === "." || novelId === "..") throw new Error("请先选择作品。");
  const payload = update && levelPayload(update);
  const response = await fetch("/api/novels/" + encodeURIComponent(novelId) + "/plot-levels", {
    method: payload ? "PUT" : "GET", cache: "no-store", signal,
    headers: { "Content-Type": "application/json" }, body: payload && JSON.stringify(payload),
  });
  if (payload && response.status === 409) throw new PlotLevelConflict("本书的等级配置已更新。");
  const result = await response.json().catch(() => null);
  if (!response.ok) {
    const message = result?.error?.message ?? result?.detail;
    throw new Error(typeof message === "string" ? message : "无法读写等级配置，请稍后重试。");
  }
  if (result?.novel_id !== novelId) throw new Error("返回的等级配置与当前作品不符。");
  const config = levelPayload(result);
  if (config.revision === 0 && !samePlotLevels(config.levels, defaultPlotLevels())) throw new Error("默认等级配置无效。");
  if (payload && (config.revision !== payload.revision + 1 || !samePlotLevels(config.levels, payload.levels))) {
    throw new Error("保存回执与提交的等级配置不符，请核对后重试。");
  }
  return { novel_id: novelId, ...config };
}
