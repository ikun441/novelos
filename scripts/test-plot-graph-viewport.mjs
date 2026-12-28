import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import ts from "typescript";

const source = await readFile(new URL("../src/lib/plot-graph-viewport.ts", import.meta.url), "utf8");
const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { clampPlotZoom, fitPlotZoom, plotZoomScroll } = await import("data:text/javascript;base64," + Buffer.from(compiled).toString("base64"));

test("剧情图缩放按整数百分比限制在 1–200%，无效值恢复原始倍率", () => {
  assert.equal(clampPlotZoom(0), 0.01);
  assert.equal(clampPlotZoom(-10), 0.01);
  assert.equal(clampPlotZoom(8), 2);
  assert.equal(clampPlotZoom(1.234567), 1.23);
  for (const invalid of [NaN, Infinity, -Infinity]) assert.equal(clampPlotZoom(invalid), 1);
});

test("适应画布同时考虑宽高与留白，不放大小图且支持稠密大画布", () => {
  assert.equal(fitPlotZoom({ width: 1040, height: 640 }, { width: 1000, height: 600 }), 0.91);
  assert.equal(fitPlotZoom({ width: 1040, height: 640 }, { width: 350, height: 380 }), 0.32);
  assert.equal(fitPlotZoom({ width: 100, height: 100 }, { width: 1000, height: 1000 }), 1);
  assert.equal(fitPlotZoom({ width: 50000, height: 50000 }, { width: 1000, height: 1000 }), 0.01);
  for (const invalid of [0, -1, NaN, Infinity]) assert.equal(fitPlotZoom({ width: invalid, height: 640 }, { width: 1000, height: 600 }), 1);
});

test("缩放以当前可见中心为锚点，缩小后滚动不得成为负值", () => {
  const viewport = { width: 600, height: 400, scrollLeft: 200, scrollTop: 100 };
  assert.deepEqual(plotZoomScroll(viewport, 1, 1.5), { left: 450, top: 250 });
  assert.deepEqual(plotZoomScroll(viewport, 1, 0.1), { left: 0, top: 0 });
  assert.deepEqual(viewport, { width: 600, height: 400, scrollLeft: 200, scrollTop: 100 });
});
