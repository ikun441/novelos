import type { PlotGraphRecord } from "./api";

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
