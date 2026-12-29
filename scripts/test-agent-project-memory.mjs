import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import ts from "typescript";

const source = await readFile(new URL("../src/lib/agent-project-memory.ts", import.meta.url), "utf8");
const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { checkedProjectMemory, memoryProblem, memoryUpdate, projectMemoryPath } = await import("data:text/javascript;base64," + Buffer.from(compiled).toString("base64"));

const scope = { novelId: "书/1", profileId: "编辑?2", profileRevision: 3 };
const recipient = { origin: "https://model.invalid:8443", model: "writer", api_format: "responses", digest: "a".repeat(64) };
const saved = { novel_id: "书/1", profile_id: "编辑?2", profile_revision: 3, content: "书内笔记", enabled: true, revision: 2, recipient };

test("project memory requires two independently encoded scope identifiers", () => {
  assert.equal(projectMemoryPath(scope), "/agent-studio/agents/%E7%BC%96%E8%BE%91%3F2/project-memory?novel_id=%E4%B9%A6%2F1");
  for (const key of ["novelId", "profileId"]) assert.throws(() => projectMemoryPath({ ...scope, [key]: "" }));
});

test("only verified memory fields are accepted, never additional configuration", () => {
  assert.deepEqual(checkedProjectMemory(scope, { ...saved, system_prompt: "no", recipient: { ...recipient, extra: "no" } }),
    { content: "书内笔记", enabled: true, revision: 2, recipient });
  assert.deepEqual(checkedProjectMemory(scope, { ...saved, content: "", enabled: false, revision: 0, recipient: null }),
    { content: "", enabled: false, revision: 0, recipient: null });
});

test("recipient projection accepts only a safe origin, model, supported format and valid binding", () => {
  for (const origin of ["", "https://", "https://host/path", "https://host?query", "https://host#fragment", "https://user@host",
    "https://host:99999", "https://host:0", "https://%68ost", "file://host", "https://host\\path", "https://host\u0000"]) {
    assert.throws(() => checkedProjectMemory(scope, { ...saved, recipient: { ...recipient, origin } }));
  }
  for (const change of [{ model: " " }, { model: 1 }, { model: "a".repeat(121) }, { model: "text\nmodel" },
    { api_format: "messages" }, { digest: "0".repeat(63) }, { digest: "A".repeat(64) }, { digest: 1 }]) {
    assert.throws(() => checkedProjectMemory(scope, { ...saved, recipient: { ...recipient, ...change } }));
  }
  const local = { ...recipient, origin: "http://[::1]:8888", api_format: "chat_completions" };
  assert.deepEqual(checkedProjectMemory(scope, { ...saved, recipient: local }).recipient, local);
});

test("an unavailable recipient permits local notes only and legacy responses never imply consent", () => {
  assert.throws(() => checkedProjectMemory(scope, { ...saved, recipient: null }));
  assert.throws(() => checkedProjectMemory(scope, { ...saved, recipient: undefined, enabled: false }));
  const local = checkedProjectMemory(scope, { ...saved, recipient: null, enabled: false });
  assert.throws(() => memoryUpdate(saved, local, 3));
  assert.deepEqual(memoryUpdate(local, local, 3), { content: "书内笔记", enabled: false, revision: 2, profile_revision: 3 });
});

test("consent sends just the verified digest; withdrawing it never transmits a stale binding", () => {
  const draft = { content: "  新的约定  ", enabled: true, recipient_digest: "wrong", extra: "not sent" };
  assert.deepEqual(memoryUpdate(draft, saved, 3), {
    content: "新的约定", enabled: true, revision: 2, profile_revision: 3, recipient_digest: recipient.digest,
  });
  assert.deepEqual(memoryUpdate({ ...draft, enabled: false }, saved, 3), {
    content: "新的约定", enabled: false, revision: 2, profile_revision: 3,
  });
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
  const expected = memoryUpdate({ content: "  书内笔记  ", enabled: true }, { ...saved, revision: 1 }, 3);
  assert.equal(checkedProjectMemory(scope, saved, expected).revision, 2);
  for (const change of [{ revision: 1 }, { revision: 3 }, { enabled: false }, { content: "其他笔记" },
    { recipient: { ...recipient, digest: "b".repeat(64) } }]) {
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
