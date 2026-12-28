import type { PlotGraphRecord } from "./api";
import { clampPlotPosition, plotGraphCanvasSize } from "./plot-graph-layout";
import { withoutPlotNodeNotes } from "./plot-node-notes";

function xmlText(value: string): string {
  return Array.from(value).filter((character) => {
    const point = character.codePointAt(0)!;
    return point === 9 || point === 10 || point === 13 || point >= 32 && point <= 0xD7FF || point >= 0xE000 && point <= 0xFFFD || point >= 0x10000 && point <= 0x10FFFF;
  }).join("").replace(/[&<>"']/g, (character) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&apos;" })[character]!);
}

export function exportPlotGraphJson(graph: PlotGraphRecord): string {
  const publicGraph = { ...graph, nodes: graph.nodes.map(withoutPlotNodeNotes) };
  return JSON.stringify({ format: "novelos-plot-graph", version: 1, exported_at: new Date().toISOString(), graph: publicGraph }, null, 2);
}

export function exportPlotGraphSvg(graph: PlotGraphRecord): string {
  const { width, height } = plotGraphCanvasSize(graph);
  const point = (position: { x: number; y: number }) => ({
    x: clampPlotPosition(position.x) * width / 100,
    y: clampPlotPosition(position.y) * height / 100,
  });
  const nodeById = new Map(graph.nodes.map((node) => [node.id, node]));
  const lines = graph.edges.flatMap((edge) => {
    const source = nodeById.get(edge.source);
    const target = nodeById.get(edge.target);
    if (!source || !target) return [];
    const start = point(source.position);
    const end = point(target.position);
    const differenceX = end.x - start.x;
    const differenceY = end.y - start.y;
    const scale = Math.min(Math.abs(differenceX) ? 88 / Math.abs(differenceX) : Infinity, Math.abs(differenceY) ? 60 / Math.abs(differenceY) : Infinity, 0.45);
    const title = `${source.title} → ${target.title} · ${edge.kind}${edge.condition ? ` · ${edge.condition}` : ""}${edge.condition_expression ? ` · ${JSON.stringify(edge.condition_expression)}` : ""}`;
    return [`<line x1="${start.x + differenceX * scale}" y1="${start.y + differenceY * scale}" x2="${end.x - differenceX * scale}" y2="${end.y - differenceY * scale}" stroke="#64748b" stroke-width="2"${edge.kind === "条件" ? ' stroke-dasharray="6 4"' : ""} marker-end="url(#plot-export-arrow)"><title>${xmlText(title)}</title></line>`];
  });
  const nodes = graph.nodes.map((node) => {
    const { x: centerX, y: centerY } = point(node.position);
    const left = centerX - 88;
    const top = centerY - 60;
    const title = Array.from(node.title);
    const firstLine = title.slice(0, 12).join("");
    const secondLine = title.slice(12, 23).join("") + (title.length > 23 ? "…" : "");
    const summary = Array.from(node.summary.replace(/\s+/g, " ")).slice(0, 15).join("");
    return `<g><title>${xmlText(node.title + "\n" + node.summary)}</title><rect x="${left}" y="${top}" width="176" height="120" rx="12" fill="#ffffff" stroke="#94a3b8"/><text x="${left + 12}" y="${top + 20}" font-size="10" fill="#475569">${xmlText(node.kind + " · " + node.level)}</text><text x="${left + 12}" y="${top + 42}" font-size="12" fill="#0f172a">${xmlText(firstLine)}</text><text x="${left + 12}" y="${top + 58}" font-size="12" fill="#0f172a">${xmlText(secondLine)}</text><text x="${left + 12}" y="${top + 80}" font-size="10" fill="#475569">${xmlText(summary)}</text><text x="${left + 12}" y="${top + 103}" font-size="10" fill="#475569">${xmlText(node.status)}</text></g>`;
  });
  return `<?xml version="1.0" encoding="UTF-8"?><svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" role="img"><title>NovelOS 剧情图</title><defs><marker id="plot-export-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto"><path d="M0 0 L10 5 L0 10 z" fill="#64748b"/></marker></defs><rect width="${width}" height="${height}" fill="#f8fafc"/>${lines.join("")}${nodes.join("")}</svg>`;
}

export function downloadPlotGraph(graph: PlotGraphRecord, format: "json" | "svg"): void {
  const content = format === "json" ? exportPlotGraphJson(graph) : exportPlotGraphSvg(graph);
  const blob = new Blob([content], { type: format === "json" ? "application/json;charset=utf-8" : "image/svg+xml;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = `novelos-plot-${graph.novel_id.replace(/[^a-zA-Z0-9_-]/g, "_").slice(0, 100)}.${format}`;
  document.body.appendChild(anchor);
  try { anchor.click(); } finally { anchor.remove(); window.setTimeout(() => URL.revokeObjectURL(url), 1000); }
}
