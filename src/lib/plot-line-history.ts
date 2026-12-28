import { samePlotStructureGraph, type PlotStructureGraph } from "./plot-edge-operations";

export type PlotLineEdit = {
  name: string; kind: "主线" | "人物线" | "感情线" | "阵营线" | "悬疑线" | "支线" | "隐藏线" | "自定义";
  description: string; color: string; position: number;
};
export type PlotLineRecord = PlotLineEdit & {
  id: string; novel_id: string; revision: number; node_count: number; created_at: string; updated_at: string;
};
type LineGraph = Omit<PlotStructureGraph, "plot_lines"> & { plot_lines: PlotLineRecord[] };

export function plotLineEditSnapshot(line: PlotLineEdit): PlotLineEdit {
  return { name: line.name.trim(), kind: line.kind, description: line.description, color: line.color.toUpperCase(), position: line.position };
}

export function checkedPlotLineSave(novelId: string, original: PlotLineRecord | null, saved: PlotLineRecord, requested: PlotLineEdit): PlotLineRecord {
  try {
    if (!saved || saved.novel_id !== novelId || typeof saved.id !== "string" || !saved.id.length || saved.id.length > 120
        || (original && (original.novel_id !== novelId || saved.id !== original.id || saved.created_at !== original.created_at))
        || !Number.isSafeInteger(saved.revision) || saved.revision !== (original ? original.revision + 1 : 1)
        || saved.node_count !== (original?.node_count ?? 0)
        || JSON.stringify(plotLineEditSnapshot(saved)) !== JSON.stringify(plotLineEditSnapshot(requested))) throw new Error("invalid line");
    return saved;
  } catch {
    throw new Error("剧情线回执与本书、内容、节点计数或版本不符，请重新载入核对，勿重复提交。");
  }
}

export function canRetainPlotLineHistory(before: LineGraph, current: LineGraph | null, saved: PlotLineRecord): boolean {
  try {
    const original = before.plot_lines.find(line => line.id === saved.id);
    if (!original || !current || saved.revision !== original.revision + 1) return false;
    const expected = { ...before, plot_lines: before.plot_lines.map(line => line.id === saved.id ? saved : line) };
    return samePlotStructureGraph(expected, current) && expected.plot_lines.every(line => {
      const actual = current.plot_lines.find(candidate => candidate.id === line.id);
      return actual && actual.created_at === line.created_at && JSON.stringify(plotLineEditSnapshot(actual)) === JSON.stringify(plotLineEditSnapshot(line));
    });
  } catch { return false; }
}
