import type { PlotNodeEdit } from "./plot-graph-history";
import { plotEdgeEditSnapshot, plotMembershipIds, plotNodeEditSnapshot } from "./plot-graph-history";
import { samePlotStructureGraph, type PlotEdgeCommand, type PlotStructureGraph } from "./plot-edge-operations";

type EdgeRecovery = Extract<PlotEdgeCommand, { action: "restore" }>;
export type PlotNodeCommand =
  | { action: "create"; value: PlotNodeEdit; plot_line_ids: string[] }
  | { action: "duplicate"; node_id: string }
  | { action: "delete"; node_id: string }
  | { action: "restore"; node_id: string; version_id: string; deleted_revision: number; value: PlotNodeEdit; plot_line_ids: string[]; edges: EdgeRecovery[] };
export type PlotNodeStructureResult = { graph: PlotStructureGraph; inverse: Extract<PlotNodeCommand, { action: "delete" | "restore" }> };

const validId = (value: unknown): value is string => typeof value === "string" && value.length > 0 && value.length <= 120;
const sameNode = (first: Parameters<typeof plotNodeEditSnapshot>[0], second: Parameters<typeof plotNodeEditSnapshot>[0]) => JSON.stringify(plotNodeEditSnapshot(first)) === JSON.stringify(plotNodeEditSnapshot(second));
const sameEdge = (first: EdgeRecovery["value"], second: EdgeRecovery["value"]) => JSON.stringify(plotEdgeEditSnapshot(first)) === JSON.stringify(plotEdgeEditSnapshot(second));
const sameIds = (first: string[], second: string[]) => first.every(validId) && new Set(first).size === first.length
  && JSON.stringify([...first].sort()) === JSON.stringify([...second].sort());

export function checkedPlotNodeStructure(before: PlotStructureGraph, receipt: PlotNodeStructureResult, command: PlotNodeCommand): PlotNodeStructureResult {
  try {
    const after = receipt.graph, inverse = receipt.inverse;
    if (!samePlotStructureGraph(before, before) || !samePlotStructureGraph(after, after) || after.novel_id !== before.novel_id) throw new Error("invalid graph");
    const removed = before.nodes.filter(node => !after.nodes.some(saved => saved.id === node.id));
    const added = after.nodes.filter(node => !before.nodes.some(original => original.id === node.id));
    const node = command.action === "delete" ? removed[0] : added[0];
    if (!node) throw new Error("missing node");
    const incident = before.edges.filter(edge => edge.source === node.id || edge.target === node.id);
    const recoveries = command.action === "restore" ? command.edges : [];
    if (command.action === "delete") {
      if (added.length || removed.length !== 1 || node.id !== command.node_id || inverse.action !== "restore"
          || Object.keys(inverse).sort().join() !== "action,deleted_revision,edges,node_id,plot_line_ids,value,version_id"
          || inverse.node_id !== node.id || !validId(inverse.version_id) || inverse.deleted_revision !== node.revision
          || !sameNode(inverse.value, node) || !sameIds(inverse.plot_line_ids, plotMembershipIds(node))
          || inverse.edges.length !== incident.length || !sameIds(inverse.edges.map(edge => edge.edge_id), incident.map(edge => edge.id))) throw new Error("invalid deletion");
      for (const recovery of inverse.edges) {
        const edge = incident.find(edge => edge.id === recovery.edge_id)!;
        if (Object.keys(recovery).sort().join() !== "action,deleted_revision,edge_id,value,version_id"
            || recovery.action !== "restore" || !validId(recovery.version_id) || recovery.deleted_revision !== edge.revision
            || !sameEdge(recovery.value, edge)) throw new Error("invalid edge recovery");
      }
    } else {
      if (removed.length || added.length !== 1 || inverse.action !== "delete" || inverse.node_id !== node.id
          || Object.keys(inverse).sort().join() !== "action,node_id"
          || node.revision !== (command.action === "restore" ? command.deleted_revision + 1 : 1)
          || (command.action === "restore" && node.id !== command.node_id)) throw new Error("invalid creation");
      if (command.action === "duplicate") {
        const source = before.nodes.find(original => original.id === command.node_id);
        if (!source || source.id === node.id || !sameIds(plotMembershipIds(source), plotMembershipIds(node))) throw new Error("invalid copy source");
        const titles = new Set(before.nodes.map(original => original.title));
        let title = "";
        for (let number = 1; number <= titles.size + 1; number++) {
          const suffix = number === 1 ? "（副本）" : "（副本 " + number + "）";
          title = Array.from(source.title).slice(0, 160 - suffix.length).join("").trimEnd() + suffix;
          if (!titles.has(title)) break;
        }
        if (![node.position.x, node.position.y].every(axis => Number.isFinite(axis) && axis >= 12 && axis <= 88)
            || before.nodes.some(original => original.position.x === node.position.x && original.position.y === node.position.y)
            || !sameNode(node, { ...plotNodeEditSnapshot(source), title, position: node.position })) throw new Error("invalid copy content");
      } else if (!sameNode(node, command.value) || !sameIds(command.plot_line_ids, plotMembershipIds(node))) throw new Error("invalid creation content");
      if (!sameIds(recoveries.map(edge => edge.edge_id), recoveries.map(edge => edge.edge_id))) throw new Error("duplicate recovery");
      for (const recovery of recoveries) {
        const edge = after.edges.find(edge => edge.id === recovery.edge_id);
        if (!edge || before.edges.some(original => original.id === edge.id) || edge.revision !== recovery.deleted_revision + 1
            || (edge.source !== node.id && edge.target !== node.id) || !sameEdge(edge, recovery.value)) throw new Error("invalid restored edge");
      }
    }
    const memberships = new Set(plotMembershipIds(node));
    const factor = command.action === "delete" ? -1 : 1;
    const expected: PlotStructureGraph = {
      ...before,
      nodes: command.action === "delete" ? before.nodes.filter(original => original.id !== node.id) : [...before.nodes, node],
      edges: command.action === "delete" ? before.edges.filter(edge => !incident.some(removed => removed.id === edge.id))
        : [...before.edges, ...recoveries.map(recovery => after.edges.find(edge => edge.id === recovery.edge_id)!)],
      plot_lines: before.plot_lines.map(line => ({ ...line, node_count: line.node_count + (memberships.has(line.id) ? factor : 0) })),
    };
    if (!samePlotStructureGraph(expected, after)) throw new Error("unexpected graph change");
    return { graph: after, inverse: structuredClone(inverse) };
  } catch {
    throw new Error("节点操作回执与本书、内容、关联连线或图版本不符，请重新载入核对，勿重复提交。");
  }
}
