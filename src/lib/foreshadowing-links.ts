import type { ForeshadowingRecord, PlotNodeRecord } from "./api";

export function foreshadowingPlotLinks(record: ForeshadowingRecord, nodes: PlotNodeRecord[]) {
  const directIds = new Set(record.links.filter(link => link.target_type === "plot_node").map(link => link.target_id));
  return {
    nodes: nodes.filter(node => node.novel_id === record.novel_id && (directIds.has(node.id) ||
      node.references.some(reference => reference.target_type === "foreshadowing" && reference.target_id === record.id))),
    lineNames: [...new Set(record.links.filter(link => link.target_type === "plot_line").map(link => link.target_name))],
  };
}
