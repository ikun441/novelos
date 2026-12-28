import { plotLineEditSnapshot, type PlotLineEdit, type PlotLineRecord } from "./plot-line-history";
import { samePlotLineStructureGraph, type PlotLineStructureGraph } from "./plot-line-operations";

export type PlotLineVersion = PlotLineEdit & {
  id: string; line_id: string; novel_id: string; revision: number;
  source: "update" | "delete" | "restore"; created_at: string;
};

const validId = (value: unknown): value is string => typeof value === "string" && value.length > 0 && value.length <= 120;
const validTime = (value: unknown): value is string => typeof value === "string" && value.length > 0 && value.length <= 64;
const kinds = new Set(["主线", "人物线", "感情线", "阵营线", "悬疑线", "支线", "隐藏线", "自定义"]);

export function checkedPlotLineVersions(novelId: string, records: unknown, current?: PlotLineRecord): PlotLineVersion[] {
  try {
    if (!Array.isArray(records) || (current && current.novel_id !== novelId)) throw new Error("invalid history");
    const versions = records as PlotLineVersion[];
    if (new Set(versions.map(record => record.id)).size !== versions.length
        || new Set(versions.map(record => record.line_id + ":" + record.revision)).size !== versions.length
        || (!current && new Set(versions.map(record => record.line_id)).size !== versions.length)) throw new Error("duplicate history");
    for (const record of versions) {
      if (Object.keys(record).sort().join() !== "color,created_at,description,id,kind,line_id,name,novel_id,position,revision,source"
          || !validId(record.id) || !validId(record.line_id) || record.novel_id !== novelId
          || !Number.isSafeInteger(record.revision) || record.revision < 1 || !validTime(record.created_at)
          || !["update", "delete", "restore"].includes(record.source)
          || typeof record.name !== "string" || !record.name.trim() || record.name.length > 120
          || !kinds.has(record.kind) || typeof record.description !== "string" || record.description.length > 4000
          || !/^#[0-9a-f]{6}$/i.test(record.color) || !Number.isSafeInteger(record.position) || record.position < 0 || record.position > 100000
          || (current ? record.line_id !== current.id || record.revision >= current.revision : record.source !== "delete")) throw new Error("invalid history");
    }
    return structuredClone(versions).sort((first, second) => current ? second.revision - first.revision : second.created_at.localeCompare(first.created_at));
  } catch {
    throw new Error("剧情线历史与本书、身份、元数据或版本不符，请关闭后重新载入核对。");
  }
}

export function checkedPlotLineVersionRestore(before: PlotLineStructureGraph, version: PlotLineVersion, saved: PlotLineRecord): PlotLineStructureGraph {
  try {
    const original = before.plot_lines.find(line => line.id === version.line_id);
    checkedPlotLineVersions(before.novel_id, [version], original);
    if (!samePlotLineStructureGraph(before, before) || !saved || saved.novel_id !== before.novel_id || saved.id !== version.line_id
        || !validTime(saved.created_at) || !validTime(saved.updated_at) || !Number.isSafeInteger(saved.revision)
        || saved.revision !== (original?.revision ?? version.revision) + 1 || saved.node_count !== (original?.node_count ?? 0)
        || (original && saved.created_at !== original.created_at)
        || JSON.stringify(plotLineEditSnapshot(saved)) !== JSON.stringify(plotLineEditSnapshot(version))) throw new Error("invalid receipt");
    const expected = { ...before, plot_lines: original ? before.plot_lines.map(line => line.id === saved.id ? saved : line) : [...before.plot_lines, saved],
      nodes: before.nodes.map(node => ({ ...node, plot_lines: node.plot_lines.map(line => line.id === saved.id ? saved : line) })) };
    if (!samePlotLineStructureGraph(expected, expected)) throw new Error("invalid graph");
    return expected;
  } catch {
    throw new Error("剧情线历史恢复回执异常，请重新载入核对，勿重复提交。");
  }
}
