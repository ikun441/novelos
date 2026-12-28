import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import ts from "typescript";

const source = await readFile(new URL("../src/lib/plot-graph-layout.ts", import.meta.url), "utf8");
const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { checkedPlotLayout, clampPlotPosition, plotGraphCanvasSize } = await import(`data:text/javascript;base64,${Buffer.from(compiled).toString("base64")}`);
const graph = (positions) => ({ nodes: positions.map((position) => ({ position })) });

test("empty graphs use the compact minimum canvas", () => {
  assert.deepEqual(plotGraphCanvasSize(null), { width: 1040, height: 640 });
});

test("repeated coordinates do not expand the unrelated axis", () => {
  assert.deepEqual(plotGraphCanvasSize(graph([{ x: 12, y: 12 }, { x: 12, y: 88 }])), { width: 1040, height: 640 });
});

test("node ordering does not change canvas size", () => {
  const positions = [{ x: 20, y: 20 }, { x: 60, y: 70 }, { x: 40, y: 40 }];
  assert.deepEqual(plotGraphCanvasSize(graph(positions)), plotGraphCanvasSize(graph([...positions].reverse())));
  assert.deepEqual(plotGraphCanvasSize(graph(positions)), { width: 1320, height: 980 });
});

test("dense coordinates keep the canvas bounded", () => {
  const size = plotGraphCanvasSize(graph([{ x: 40, y: 40 }, { x: 40.001, y: 40.001 }]));
  assert.equal(size.width, 44220);
  assert.equal(size.height, 32180);
});

test("nonfinite and off-canvas coordinates are clamped", () => {
  assert.equal(clampPlotPosition(Number.NaN), 50);
  assert.equal(clampPlotPosition(Infinity), 50);
  assert.equal(clampPlotPosition(-200), 12);
  assert.equal(clampPlotPosition(200), 88);
});

function receiptSample() {
  const before = { novel_id: "book", nodes: [
    { id: "first", novel_id: "book", revision: 3, position: { x: 20, y: 30 } },
    { id: "second", novel_id: "book", revision: 5, position: { x: 70, y: 80 } },
  ], edges: [{ id: "edge", novel_id: "book", source: "first", target: "second" }],
  plot_lines: [{ id: "line", novel_id: "book" }] };
  const saved = { ...before, nodes: before.nodes.map(node => ({ ...node, revision: node.revision + 1, position: { x: node.position.x + 1, y: node.position.y + 1 } })) };
  return { before, saved };
}

test("布局回执按节点 ID 核对完整集合、作品与精确下一版本，不依赖返回排序", () => {
  const { before, saved } = receiptSample();
  saved.nodes.reverse();
  assert.equal(checkedPlotLayout(before, saved), saved);
  assert.deepEqual(before.nodes.map(node => node.revision), [3, 5]);
  for (const patch of [null, { novel_id: "other" }, { nodes: null }, { nodes: [] }, { nodes: [saved.nodes[0], saved.nodes[0]] },
    { edges: null }, { edges: [{ ...saved.edges[0], novel_id: "other" }] }, { edges: [{ ...saved.edges[0], target: "missing" }] },
    { plot_lines: null }, { plot_lines: [{ id: "line", novel_id: "other" }] }, { plot_lines: [saved.plot_lines[0], saved.plot_lines[0]] }]) {
    assert.throws(() => checkedPlotLayout(before, patch && { ...saved, ...patch }), /回执/);
  }
  for (const patch of [{ id: "unknown" }, { novel_id: "other" }, { revision: 5 }, { revision: 7 }, { revision: "6" },
    { position: null }, { position: { x: Infinity, y: 20 } }, { position: { x: 1_000_001, y: 20 } }]) {
    assert.throws(() => checkedPlotLayout(before, { ...saved, nodes: [{ ...saved.nodes[0], ...patch }, saved.nodes[1]] }), /回执/);
  }
});

test("拖动和撤销回执严格核对请求位置，仅实际移动节点允许推进一版", () => {
  const { before, saved } = receiptSample();
  const positions = Object.fromEntries(before.nodes.map(node => [node.id, { ...node.position }]));
  positions.first.x += 10;
  saved.nodes = before.nodes.map(node => ({ ...node, revision: node.revision + (node.id === "first" ? 1 : 0), position: positions[node.id] }));
  assert.equal(checkedPlotLayout(before, saved, positions), saved);
  for (const patch of [
    { ...saved, nodes: [{ ...saved.nodes[0], revision: 3 }, saved.nodes[1]] },
    { ...saved, nodes: [saved.nodes[0], { ...saved.nodes[1], revision: 6 }] },
    { ...saved, nodes: [{ ...saved.nodes[0], position: before.nodes[0].position }, saved.nodes[1]] },
  ]) assert.throws(() => checkedPlotLayout(before, patch, positions), /回执/);
  assert.throws(() => checkedPlotLayout(before, saved, { ...positions, extra: { x: 1, y: 1 } }), /回执/);
});
