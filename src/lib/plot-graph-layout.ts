import type { PlotGraphRecord } from "./api";

type Positions = Record<string, { x: number; y: number }>;

export function checkedPlotLayout<Graph extends PlotGraphRecord & { plot_lines?: { id: string; novel_id: string }[] }>(before: Graph, saved: Graph, positions?: Positions): Graph {
  function invalid(): never { throw new Error("布局回执与本书、节点或版本不符，请重新载入核对，勿重复提交。"); }
  if (!saved || saved.novel_id !== before.novel_id || !Array.isArray(saved.nodes) || !Array.isArray(saved.edges)) invalid();
  const originals = new Map(before.nodes.map(node => [node.id, node]));
  const identifiers = new Set<string>();
  if (originals.size !== before.nodes.length || saved.nodes.length !== originals.size ||
      (positions && Object.keys(positions).length !== originals.size)) invalid();
  for (const node of saved.nodes) {
    const original = node && originals.get(node.id);
    if (!original || node.novel_id !== before.novel_id || identifiers.has(node.id)) invalid();
    identifiers.add(node.id);
    if (!node.position || ![node.position.x, node.position.y].every(value => Number.isFinite(value) && Math.abs(value) <= 1_000_000)) invalid();
    const expected = positions?.[node.id];
    if (positions && (!expected || node.position.x !== expected.x || node.position.y !== expected.y)) invalid();
    const changed = !positions || expected?.x !== original.position.x || expected?.y !== original.position.y;
    if (!Number.isSafeInteger(node.revision) || node.revision !== original.revision + (changed ? 1 : 0)) invalid();
  }
  const edges = new Set<string>();
  for (const edge of saved.edges) {
    if (!edge || !edge.id || edge.novel_id !== before.novel_id || edges.has(edge.id) || !identifiers.has(edge.source) || !identifiers.has(edge.target)) invalid();
    edges.add(edge.id);
  }
  if (before.plot_lines) {
    if (!Array.isArray(saved.plot_lines)) invalid();
    const lines = new Set<string>();
    for (const line of saved.plot_lines) {
      if (!line || !line.id || line.novel_id !== before.novel_id || lines.has(line.id)) invalid();
      lines.add(line.id);
    }
  }
  return saved;
}

export function clampPlotPosition(value: number): number {
  return Math.max(12, Math.min(88, Number.isFinite(value) ? value : 50));
}

export function plotGraphCanvasSize(graph: PlotGraphRecord | null) {
  const positions = graph?.nodes.map((node) => node.position) ?? [];
  function extent(axis: "x" | "y", minimum: number, spacing: number, padding: number) {
    const coordinates = [...new Set(positions.map((position) => clampPlotPosition(position[axis])))].sort((first, second) => first - second);
    let gap = 100;
    for (let index = 1; index < coordinates.length; index += 1) {
      gap = Math.min(gap, coordinates[index] - coordinates[index - 1]);
    }
    return Math.min(50_000, Math.max(minimum, Math.ceil(spacing * 100 / Math.max(gap, 0.5)) + padding * 2));
  }
  return { width: extent("x", 1040, 220, 110), height: extent("y", 640, 160, 90) };
}
