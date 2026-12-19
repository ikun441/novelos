import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import ts from "typescript";

const source = await readFile(new URL("../src/lib/plot-graph-layout.ts", import.meta.url), "utf8");
const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { clampPlotPosition, plotGraphCanvasSize } = await import(`data:text/javascript;base64,${Buffer.from(compiled).toString("base64")}`);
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
