import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import ts from "typescript";

const source = await readFile(new URL("../src/lib/agent-project-memory.ts", import.meta.url), "utf8");
const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { checkedProjectMemory, memoryProblem, projectMemoryPath } = await import("data:text/javascript;base64," + Buffer.from(compiled).toString("base64"));

const scope = { novelId: "书/1", profileId: "编辑?2", profileRevision: 3 };
const saved = { novel_id: "书/1", profile_id: "编辑?2", profile_revision: 3, content: "书内笔记", enabled: true, revision: 2 };

test("project memory requires two independently encoded scope identifiers", () => {
  assert.equal(projectMemoryPath(scope), "/agent-studio/agents/%E7%BC%96%E8%BE%91%3F2/project-memory?novel_id=%E4%B9%A6%2F1");
  for (const key of ["novelId", "profileId"]) assert.throws(() => projectMemoryPath({ ...scope, [key]: "" }));
});

test("only verified memory fields are accepted, never additional configuration", () => {
  assert.deepEqual(checkedProjectMemory(scope, { ...saved, system_prompt: "no" }), { content: "书内笔记", enabled: true, revision: 2 });
  assert.deepEqual(checkedProjectMemory(scope, { ...saved, content: "", enabled: false, revision: 0 }), { content: "", enabled: false, revision: 0 });
});

test("foreign books, profiles and stale profile versions cannot populate a draft", () => {
  for (const change of [{ novel_id: "other" }, { profile_id: "other" }, { profile_revision: 2 }, { profile_revision: "3" }]) {
    assert.throws(() => checkedProjectMemory(scope, { ...saved, ...change }));
  }
});

test("malformed revisions, invalid toggles, zero-version notes and oversized values are rejected", () => {
  for (const change of [{ revision: -1 }, { revision: 0 }, { revision: true }, { revision: 1.5 }, { revision: Number.MAX_SAFE_INTEGER + 1 },
    { enabled: "false" }, { content: 2 }, { content: " " }, { content: "字".repeat(4001) }]) {
    assert.throws(() => checkedProjectMemory(scope, { ...saved, ...change }));
  }
  assert.throws(() => checkedProjectMemory(scope, null));
});

test("an update must confirm the next revision, exact note and consent", () => {
  const expected = { revision: 1, enabled: true, content: "  书内笔记  " };
  assert.equal(checkedProjectMemory(scope, saved, expected).revision, 2);
  for (const change of [{ revision: 1 }, { revision: 3 }, { enabled: false }, { content: "其他笔记" }]) {
    assert.throws(() => checkedProjectMemory(scope, { ...saved, ...change }, expected));
  }
});

test("saving and clearing locally is allowed without a grant; sending requires a nonempty authorized note", () => {
  assert.equal(memoryProblem({ content: "草稿", enabled: false }, false), "");
  assert.equal(memoryProblem({ content: "", enabled: false }, false), "");
  assert.ok(memoryProblem(saved, false));
  assert.ok(memoryProblem({ content: "  \n", enabled: true }, true));
  assert.ok(memoryProblem({ content: "a\u0000b", enabled: false }, true));
});

test("character limits match the backend for supplementary Unicode characters", () => {
  assert.equal(memoryProblem({ content: "📖".repeat(4000), enabled: true }, true), "");
  assert.ok(memoryProblem({ content: "📖".repeat(4001), enabled: false }, true));
});
