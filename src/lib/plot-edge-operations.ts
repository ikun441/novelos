import type { PlotGraphRecord, PlotNodeRecord } from "./api";
import { plotEdgeEditSnapshot, plotNodeEditSnapshot, type PlotEdgeEdit } from "./plot-graph-history";

export type PlotEdgeCommand =
  | { action: "create"; value: PlotEdgeEdit }
  | { action: "delete"; edge_id: string }
  | { action: "restore"; edge_id: string; version_id: string; deleted_revision: number; value: PlotEdgeEdit };
type Line = { id: string; novel_id: string; revision: number; node_count: number };
export type PlotStructureGraph = Omit<PlotGraphRecord, "nodes"> & { nodes: (PlotNodeRecord & { plot_lines: Line[] })[]; plot_lines: Line[] };
export type PlotEdgeStructureResult = { graph: PlotStructureGraph; inverse: Exclude<PlotEdgeCommand, { action: "create" }> };

const validId = (value: unknown): value is string => typeof value === "string" && value.length > 0 && value.length <= 120;
const validRevision = (value: number) => Number.isSafeInteger(value) && value >= 1;
const byId = <Record extends { id: string }>(records: Record[]) => [...records].sort((first, second) => first.id.localeCompare(second.id));

export function plotGraphRevisions(graph: PlotStructureGraph) {
  return {
    node_revisions: Object.fromEntries(graph.nodes.map(node => [node.id, node.revision])),
    edge_revisions: Object.fromEntries(graph.edges.map(edge => [edge.id, edge.revision])),
    plot_line_revisions: Object.fromEntries(graph.plot_lines.map(line => [line.id, line.revision])),
  };
}

function snapshot(graph: PlotStructureGraph, exceptEdge?: string) {
  for (const records of [graph.nodes, graph.edges, graph.plot_lines]) {
    if (!Array.isArray(records) || new Set(records.map(record => record.id)).size !== records.length
        || records.some(record => !validId(record.id) || record.novel_id !== graph.novel_id || !validRevision(record.revision))) throw new Error("invalid graph");
  }
  const nodeIds = new Set(graph.nodes.map(node => node.id));
  if (graph.edges.some(edge => !nodeIds.has(edge.source) || !nodeIds.has(edge.target))) throw new Error("invalid endpoints");
  return JSON.stringify({
    novel_id: graph.novel_id,
    nodes: byId(graph.nodes).map(node => ({ id: node.id, revision: node.revision, value: plotNodeEditSnapshot(node),
      memberships: node.plot_lines.map(line => {
        if (line.novel_id !== graph.novel_id) throw new Error("invalid membership");
        return line.id;
      }).sort() })),
    edges: byId(graph.edges.filter(edge => edge.id !== exceptEdge)).map(edge => ({ id: edge.id, revision: edge.revision, value: plotEdgeEditSnapshot(edge) })),
    lines: byId(graph.plot_lines).map(line => ({ id: line.id, revision: line.revision, node_count: line.node_count })),
  });
}

export function samePlotStructureGraph(first: PlotStructureGraph, second: PlotStructureGraph | null): boolean {
  try { return !!second && snapshot(first) === snapshot(second); }
  catch { return false; }
}

export function checkedPlotEdgeStructure(before: PlotStructureGraph, receipt: PlotEdgeStructureResult, command: PlotEdgeCommand): PlotEdgeStructureResult {
  try {
    const after = receipt.graph;
    if (after.novel_id !== before.novel_id) throw new Error("wrong book");
    const added = after.edges.filter(edge => !before.edges.some(original => original.id === edge.id));
    const removed = before.edges.filter(edge => !after.edges.some(saved => saved.id === edge.id));
    const inverse = receipt.inverse;
    if (command.action === "delete") {
      const original = before.edges.find(edge => edge.id === command.edge_id);
      if (!original || added.length || removed.length !== 1 || removed[0].id !== original.id
          || inverse.action !== "restore" || inverse.edge_id !== original.id || !validId(inverse.version_id)
          || inverse.deleted_revision !== original.revision
          || Object.keys(inverse).sort().join() !== "action,deleted_revision,edge_id,value,version_id"
          || JSON.stringify(plotEdgeEditSnapshot(inverse.value)) !== JSON.stringify(plotEdgeEditSnapshot(original))) throw new Error("invalid deletion");
    } else {
      const saved = added[0];
      if (added.length !== 1 || removed.length || !saved || inverse.action !== "delete" || inverse.edge_id !== saved.id
          || Object.keys(inverse).sort().join() !== "action,edge_id"
          || saved.revision !== (command.action === "create" ? 1 : command.deleted_revision + 1)
          || (command.action === "restore" && saved.id !== command.edge_id)
          || JSON.stringify(plotEdgeEditSnapshot(saved)) !== JSON.stringify(plotEdgeEditSnapshot(command.value))) throw new Error("invalid creation");
    }
    const identifier = command.action === "delete" ? command.edge_id : added[0].id;
    if (snapshot(before, identifier) !== snapshot(after, identifier)) throw new Error("unexpected graph change");
    return { graph: after, inverse: structuredClone(inverse) };
  } catch {
    throw new Error("连线操作回执与本书、内容或图版本不符，请重新载入核对，勿重复提交。");
  }
}
