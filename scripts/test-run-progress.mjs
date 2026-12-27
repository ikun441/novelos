import assert from "node:assert/strict";
import test from "node:test";
import { readFile } from "node:fs/promises";
import ts from "typescript";

const source = await readFile(new URL("../src/lib/run-progress.ts", import.meta.url), "utf8");
const compiled = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
}).outputText;
const { reconcileRun, summarizeRunTaskProgress } = await import(`data:text/javascript;base64,${Buffer.from(compiled).toString("base64")}`);

const initial = {
  novel_id: "book", id: "first", status: "queued", applied: 0,
  created_at: "2026-12-27T01:02:03.000010+00:00", updated_at: "2026-12-27T01:02:03.000010+00:00",
};

test("bootstrap cannot replace a newer run with a previous or foreign one", () => {
  const newer = { ...initial, id: "next", created_at: "2026-12-27T01:02:03.000011+00:00" };
  assert.equal(reconcileRun(null, initial), initial);
  assert.equal(reconcileRun(initial, newer), newer);
  assert.equal(reconcileRun(newer, initial), newer);
  assert.equal(reconcileRun(initial, { ...newer, novel_id: "other" }), initial);
});

test("out-of-order status reads cannot revive cancelled work or lose adoption", () => {
  const running = { ...initial, status: "running", tasks: [] };
  const cancelled = { ...initial, status: "cancelled" };
  const completed = { ...initial, status: "completed" };
  const applied = { ...completed, applied: 1 };
  assert.equal(reconcileRun(initial, running), running);
  assert.equal(reconcileRun(running, initial), running);
  assert.equal(reconcileRun(cancelled, running), cancelled);
  assert.equal(reconcileRun(running, completed), completed);
  assert.equal(reconcileRun(completed, applied), applied);
  assert.equal(reconcileRun(applied, completed), applied);
});

test("same-run updates keep the newest task progress including sub-millisecond changes", () => {
  const newer = { ...initial, updated_at: "2026-12-27T01:02:03.000011+00:00" };
  assert.equal(reconcileRun(newer, initial), newer);
  assert.equal(reconcileRun(initial, newer), newer);
});

test("task progression is monotone even when the run timestamp stays unchanged", () => {
  const snapshot = status => ({ ...initial, status: "running", tasks: [{ id: "task", status }] });
  const queued = snapshot("queued");
  const running = snapshot("running");
  const finished = snapshot("completed");
  assert.equal(reconcileRun(running, queued), running);
  assert.equal(reconcileRun(running, finished), finished);
  assert.equal(reconcileRun(finished, running), finished);
  assert.equal(reconcileRun(finished, { ...finished, tasks: [] }), finished);
});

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
