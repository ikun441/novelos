import assert from "node:assert/strict";
import test from "node:test";
import { readFile } from "node:fs/promises";
import ts from "typescript";

const source = await readFile(new URL("../src/lib/run-progress.ts", import.meta.url), "utf8");
const compiled = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
}).outputText;
const { summarizeRunTaskProgress } = await import(`data:text/javascript;base64,${Buffer.from(compiled).toString("base64")}`);

test("skipped team tasks finish the progress bar without counting as completed", () => {
  assert.deepEqual(summarizeRunTaskProgress(["completed", "completed", "skipped", "skipped"]), {
    completed: 2, failed: 0, skipped: 2, cancelled: 0, terminal: 4, remaining: 0,
  });
});

test("failed, cancelled, queued and running tasks have distinct progress counts", () => {
  assert.deepEqual(summarizeRunTaskProgress(["completed", "failed", "cancelled", "queued", "running"]), {
    completed: 1, failed: 1, skipped: 0, cancelled: 1, terminal: 3, remaining: 2,
  });
});
