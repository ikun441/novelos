import type { PlotCondition, PlotEdgeRecord, PlotGraphRecord, PlotNodeNotes, PlotNodeRecord, PlotNodeReferenceInput } from "./api";
import { readPlotNodeNotes } from "./plot-node-notes";

export type PlotPositions = Record<string, { x: number; y: number }>;
export type PlotNodeEdit = Pick<PlotNodeRecord, "title" | "summary" | "kind" | "level" | "status" | "position"> & PlotNodeNotes & {
  references: PlotNodeReferenceInput[];
};
export type PlotEdgeEdit = Pick<PlotEdgeRecord, "source" | "target" | "kind" | "condition" | "condition_expression">;
export type PlotOperation = { kind: "layout"; positions: PlotPositions } | { kind: "node"; nodeId: string; value: PlotNodeEdit } | { kind: "edge"; edgeId: string; value: PlotEdgeEdit };
export type PlotOperationHistory = { past: PlotOperation[]; future: PlotOperation[] };

export function plotNodeEditSnapshot(node: PlotNodeEdit | PlotNodeRecord): PlotNodeEdit {
  return {
    title: node.title, summary: node.summary, kind: node.kind, level: node.level, status: node.status,
    position: { ...node.position }, ...readPlotNodeNotes(node),
    references: node.references.map(reference => ({
      target_type: reference.target_type, target_id: reference.target_id,
      relation: reference.relation, evidence: reference.evidence,
    })).sort((first, second) => first.target_type.localeCompare(second.target_type) || first.target_id.localeCompare(second.target_id)),
  };
}

function samePlotNodeEdits(first: PlotNodeEdit | PlotNodeRecord, second: PlotNodeEdit | PlotNodeRecord): boolean {
  try { return JSON.stringify(plotNodeEditSnapshot(first)) === JSON.stringify(plotNodeEditSnapshot(second)); }
  catch { return false; }
}

export function checkedPlotNodeEdit(before: PlotNodeRecord, saved: PlotNodeRecord, requested: PlotNodeEdit): PlotNodeRecord {
  if (!saved || saved.id !== before.id || saved.novel_id !== before.novel_id || !Number.isSafeInteger(saved.revision)
      || saved.revision !== before.revision + 1 || !Array.isArray(saved.references)
      || !samePlotNodeEdits(saved, requested)) {
    throw new Error("节点保存回执与本书、内容或版本不符，请重新载入核对，勿重复提交。");
  }
  return saved;
}

function plotConditionSnapshot(condition: PlotCondition | null): PlotCondition | null {
  if (condition == null) return null;
  if (condition.op === "all" || condition.op === "any") return { op: condition.op, items: condition.items.map(item => plotConditionSnapshot(item)!) };
  if (condition.op === "not") return { op: "not", item: plotConditionSnapshot(condition.item)! };
  if (condition.op === "exists") return { op: "exists", field: condition.field };
  if (condition.op === "equals" || condition.op === "contains") return { op: condition.op, field: condition.field, value: condition.value };
  throw new Error("连线条件格式无效，请重新载入核对。");
}

export function plotEdgeEditSnapshot(edge: PlotEdgeEdit | PlotEdgeRecord): PlotEdgeEdit {
  return { source: edge.source, target: edge.target, kind: edge.kind, condition: edge.condition,
    condition_expression: plotConditionSnapshot(edge.condition_expression) };
}

function samePlotEdgeEdits(first: PlotEdgeEdit | PlotEdgeRecord, second: PlotEdgeEdit | PlotEdgeRecord): boolean {
  try { return JSON.stringify(plotEdgeEditSnapshot(first)) === JSON.stringify(plotEdgeEditSnapshot(second)); }
  catch { return false; }
}

export function checkedPlotEdgeEdit(before: PlotEdgeRecord, saved: PlotEdgeRecord, requested: PlotEdgeEdit): PlotEdgeRecord {
  if (!saved || saved.id !== before.id || saved.novel_id !== before.novel_id || !Number.isSafeInteger(saved.revision)
      || saved.revision !== before.revision + 1 || !samePlotEdgeEdits(saved, requested)) {
    throw new Error("连线保存回执与本书、内容或版本不符，请重新载入核对，勿重复提交。");
  }
  return saved;
}

export function advancePlotHistory(history: PlotOperationHistory, inverse: PlotOperation, direction?: "undo" | "redo"): PlotOperationHistory {
  const saved = structuredClone(inverse);
  return direction === "undo"
    ? { past: history.past.slice(0, -1), future: [...history.future, saved].slice(-50) }
    : { past: [...history.past, saved].slice(-50), future: direction === "redo" ? history.future.slice(0, -1) : [] };
}

type HistoryGraph = PlotGraphRecord & { plot_lines?: { id: string; revision: number }[] };

export function canRetainPlotEdgeHistory(before: HistoryGraph, current: HistoryGraph | null, saved: PlotEdgeRecord): boolean {
  if (!current || saved.novel_id !== before.novel_id || current.novel_id !== before.novel_id || !Array.isArray(current.nodes) || !Array.isArray(current.edges)
      || current.nodes.length !== before.nodes.length || current.edges.length !== before.edges.length) return false;
  const originalNodes = new Map(before.nodes.map(node => [node.id, node]));
  const nodeIds = new Set<string>();
  for (const node of current.nodes) {
    const original = node && originalNodes.get(node.id);
    if (!original || node.novel_id !== before.novel_id || nodeIds.has(node.id) || node.revision !== original.revision || !samePlotNodeEdits(node, original)) return false;
    nodeIds.add(node.id);
  }
  const originalEdges = new Map(before.edges.map(edge => [edge.id, edge]));
  const edgeIds = new Set<string>();
  for (const edge of current.edges) {
    const original = edge && originalEdges.get(edge.id);
    if (!original || edge.novel_id !== before.novel_id || edgeIds.has(edge.id) || !nodeIds.has(edge.source) || !nodeIds.has(edge.target)) return false;
    edgeIds.add(edge.id);
    const expected = edge.id === saved.id ? saved : original;
    if (edge.revision !== expected.revision || !samePlotEdgeEdits(edge, expected)) return false;
  }
  const manifest = (records: { id: string; revision: number }[]) => JSON.stringify(records.map(record => [record.id, record.revision]).sort(([first], [second]) => String(first).localeCompare(String(second))));
  return edgeIds.has(saved.id) && manifest(before.plot_lines ?? []) === manifest(current.plot_lines ?? []);
}

export function canRetainPlotHistory(before: HistoryGraph, current: HistoryGraph | null, saved: PlotNodeRecord): boolean {
  if (!current || saved.novel_id !== before.novel_id || current.novel_id !== before.novel_id || !Array.isArray(current.nodes) || !Array.isArray(current.edges) || current.nodes.length !== before.nodes.length || current.edges.length !== before.edges.length) return false;
  const originals = new Map(before.nodes.map(node => [node.id, node]));
  const identifiers = new Set<string>();
  for (const node of current.nodes) {
    const original = node && originals.get(node.id);
    if (!original || node.novel_id !== before.novel_id || identifiers.has(node.id)) return false;
    identifiers.add(node.id);
    const expected = node.id === saved.id ? saved : original;
    if (node.revision !== expected.revision || !samePlotNodeEdits(node, expected)) return false;
  }
  const manifest = (records: { id: string; revision: number }[]) => JSON.stringify(records.map(record => [record.id, record.revision]).sort(([first], [second]) => String(first).localeCompare(String(second))));
  return identifiers.has(saved.id) && manifest(before.edges) === manifest(current.edges)
    && manifest(before.plot_lines ?? []) === manifest(current.plot_lines ?? []);
}
