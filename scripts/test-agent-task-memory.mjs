import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import ts from "typescript";

async function loadModule(name) {
  const source = await readFile(new URL(`../src/lib/${name}.ts`, import.meta.url), "utf8");
  const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
  return import("data:text/javascript;base64," + Buffer.from(compiled).toString("base64"));
}

const { checkTaskReceipt, taskIdentity, taskVersion, taskMemoryProblem, taskMemoryRequest, taskMemorySize, taskPreference } = await loadModule("agent-task-memory");
const { checkedMemoryDestination, memoryRecipientPath, checkedLongTermMemory, longTermMemoryPath, longTermProblem, longTermUpdate } = await loadModule("agent-project-memory");
const scope = { novelId: "book/?", profileId: "agent:writer", profileRevision: 2, label: "作者", shared: true };
const role = { ...scope, role: "writer" };
const team = { ...scope, teamId: "team-1", teamRevision: 3 };
const recipient = { origin: "https://model.invalid", model: "writer", api_format: "responses", digest: "f".repeat(64) };
const receipt = { novel_id: scope.novelId, profile_id: scope.profileId, profile_revision: 2, recipient };
const draft = { target: role, content: "  仅限本任务  ", confirmed: true, recipient };
const stored = { ...receipt, shared: true, revision: 3, content: "日常习惯 📝", digest: "e".repeat(64) };
const task = { role: "writer", agent_profile: { id: scope.profileId, revision: 2 } };
const run = { id: "run", novel_id: scope.novelId, mode: "model", task_memory_requested: true, is_proposal_review: false,
  can_resume: false, tasks: [task], agent_team: null };

test("the task route never loads a private project note", () => {
  assert.equal(memoryRecipientPath(scope), "/agent-studio/agents/agent%3Awriter/memory-recipient?novel_id=book%2F%3F");
  assert.deepEqual(checkedMemoryDestination(scope, { ...receipt, content: "private" }), recipient);
  for (const patch of [{ novel_id: "other" }, { profile_id: "other" }, { profile_revision: 1 },
    { recipient: undefined }, { recipient: { ...recipient, origin: "https://other.invalid/path" } }]) {
    assert.throws(() => checkedMemoryDestination(scope, { ...receipt, ...patch }));
  }
});

test("task identity survives a renamed profile but never moves between books, roles, teams or members", () => {
  assert.equal(taskIdentity(role), taskIdentity({ ...role, label: "renamed" }));
  assert.notEqual(taskVersion(role), taskVersion({ ...role, profileRevision: 3 }));
  assert.notEqual(taskVersion(team), taskVersion({ ...team, teamRevision: 4 }));
  for (const other of [team, { ...role, novelId: "other" }, { ...role, role: "planner" }, { ...role, profileId: "other" }]) {
    assert.notEqual(taskIdentity(role), taskIdentity(other));
  }
  assert.notEqual(taskIdentity(team), taskIdentity({ ...team, teamId: "other" }));
});

test("empty submissions add nothing and missing, reassigned or stale targets block the run", () => {
  assert.deepEqual(taskMemoryRequest([], []), []);
  for (const targets of [[], [team], [{ ...role, role: "world" }], [{ ...role, profileRevision: 3 }], [{ ...role, novelId: "else" }]]) {
    assert.throws(() => taskMemoryRequest([draft], targets));
  }
  assert.throws(() => taskMemoryRequest([{ ...draft, target: team }], [{ ...team, teamRevision: 4 }]));
  assert.throws(() => taskMemoryRequest([draft, draft], [role]));
});

test("each item requires nonempty valid text and explicit consent to a verified recipient", () => {
  for (const change of [{ recipient: null }, { confirmed: false }, { content: " \n " }, { content: "\0x" }, { content: "字".repeat(2001) }]) {
    assert.throws(() => taskMemoryRequest([{ ...draft, ...change }], [role]));
  }
  assert.equal(taskMemoryProblem([{ ...draft, content: "🌙".repeat(2000) }], [role]), "");
});

test("task payload includes only scoped input and versioned consent, never endpoint metadata", () => {
  const expected = { profile_id: scope.profileId, profile_revision: 2, content: "仅限本任务", recipient_digest: recipient.digest };
  assert.deepEqual(taskMemoryRequest([draft], [role]), [{ ...expected, role: "writer" }]);
  assert.deepEqual(taskMemoryRequest([{ ...draft, target: team }], [team]), [{ ...expected, team_revision: 3 }]);
  const planner = { ...role, role: "planner" };
  assert.deepEqual(taskMemoryRequest([draft, { ...draft, target: planner, content: "其他" }], [role, planner]),
    [{ ...expected, role: "writer" }, { ...expected, role: "planner", content: "其他" }]);
});

test("team notes enforce total character and member limits", () => {
  const targets = Array.from({ length: 65 }, (_, index) => ({ ...team, profileId: String(index) }));
  const notes = targets.map(target => ({ ...draft, target, content: "🌙".repeat(2000) }));
  assert.equal(taskMemoryRequest(notes.slice(0, 4), targets).length, 4);
  assert.throws(() => taskMemoryRequest(notes.slice(0, 5), targets));
  assert.throws(() => taskMemoryRequest(notes.map(note => ({ ...note, content: "字" })), targets));
});

test("a missing or inconsistent run receipt cannot clear unsent changes", () => {
  checkTaskReceipt(run, [draft]);
  for (const change of [{ id: "" }, { mode: "local" }, { novel_id: "other" }, { task_memory_requested: undefined },
    { is_proposal_review: true }, { can_resume: true }, { tasks: [] }, { tasks: [task, task] },
    { tasks: [{ ...task, role: "world" }] }, { tasks: [{ ...task, agent_profile: { ...task.agent_profile, revision: 1 } }] }]) {
    assert.throws(() => checkTaskReceipt({ ...run, ...change }, [draft]));
  }
});

test("a team receipt must confirm both team and recipient revisions", () => {
  const member = { ...draft, target: team };
  const agentTeam = { id: team.teamId, revision: team.teamRevision };
  checkTaskReceipt({ ...run, agent_team: agentTeam }, [member]);
  for (const agent_team of [null, { ...agentTeam, revision: 2 }, { ...agentTeam, id: "other" }]) {
    assert.throws(() => checkTaskReceipt({ ...run, agent_team }, [member]));
  }
});

test("long-term content is loaded separately and checked for profile scope, shared flag and revision", () => {
  assert.equal(longTermMemoryPath(scope), "/agent-studio/agents/agent%3Awriter/long-term-memory?novel_id=book%2F%3F");
  assert.deepEqual(checkedLongTermMemory(scope, stored), { revision: 3, content: stored.content, digest: stored.digest, shared: true });
  for (const bad of [{ novel_id: "other" }, { profile_id: "other" }, { profile_revision: 3 }, { shared: false },
    { shared: 1 }, { revision: -1 }, { revision: 0 }, { revision: 1.5 }, { revision: Number.MAX_SAFE_INTEGER + 1 },
    { content: "" }, { content: "\0" }, { content: " padded" }, { content: "🌙".repeat(2001) },
    { digest: null }, { digest: "x".repeat(64) }, { digest: 1 }]) {
    assert.throws(() => checkedLongTermMemory(scope, { ...stored, ...bad }));
  }
});

test("local writes never grant model access and inconsistent save receipts are rejected", () => {
  const update = longTermUpdate("  " + stored.content + "  ", 2, scope);
  assert.deepEqual(update, { profile_revision: 2, revision: 2, content: stored.content, shared: true });
  assert.equal(checkedLongTermMemory(scope, stored, update).revision, 3);
  for (const bad of [{ content: "版本差异" }, { revision: 3 }, { shared: false }, { profile_revision: 3 }]) {
    assert.throws(() => checkedLongTermMemory(scope, stored, { ...update, ...bad }));
  }
  assert.equal(longTermProblem("🌙".repeat(2000)), "");
  assert.ok(longTermProblem("🌙".repeat(2001)));
});

test("empty or cleared content has no reference and cannot be selected", () => {
  for (const revision of [0, 4]) {
    const empty = checkedLongTermMemory(scope, { ...stored, revision, digest: null, content: "" });
    assert.throws(() => taskPreference(role, empty));
  }
  assert.throws(() => taskPreference({ ...role, shared: false }, stored));
});

test("a long-term selection sends its reference, not the author's text, alone or with a temporary note", () => {
  const preference = taskPreference(role, stored);
  const only = { ...draft, content: "", preference };
  const expected = { profile_id: scope.profileId, profile_revision: 2, role: "writer", recipient_digest: recipient.digest,
    long_term: { revision: 3, digest: stored.digest } };
  assert.deepEqual(taskMemoryRequest([only], [role]), [expected]);
  assert.deepEqual(taskMemoryRequest([{ ...draft, preference }], [role]), [{ ...expected, content: draft.content.trim() }]);
  assert.equal(taskMemorySize([only]), 6);
  assert.ok(!JSON.stringify(preference).includes(stored.content));
  assert.throws(() => taskMemoryRequest([{ ...only, confirmed: false }], [role]));
  assert.throws(() => taskMemoryRequest([{ ...only, recipient: null }], [role]));
});

test("a selected preference is never retargeted to a new task or stale profile", () => {
  const preference = taskPreference(role, stored);
  for (const target of [team, { ...role, shared: false }, { ...role, profileRevision: 3 },
    { ...role, novelId: "other" }, { ...role, profileId: "other" }, { ...role, role: "world" }]) {
    assert.throws(() => taskMemoryRequest([{ ...draft, target, preference }], [target]));
  }
  for (const bad of [{ digest: "x" }, { size: -1 }, { size: 2001 }, { revision: 0 }, { revision: 1.5 }]) {
    assert.throws(() => taskMemoryRequest([{ ...draft, preference: { ...preference, ...bad } }], [role]));
  }
});

test("combined budgets count repeated preferences once per selected task", () => {
  const targets = [role, { ...role, role: "planner" }, { ...role, role: "editor" }];
  const notes = targets.map(target => ({ ...draft, target, content: "🌙".repeat(2000),
    preference: taskPreference(target, { ...stored, content: "日".repeat(2000) }) }));
  assert.equal(taskMemorySize(notes.slice(0, 2)), 8000);
  assert.equal(taskMemoryRequest(notes.slice(0, 2), targets).length, 2);
  assert.throws(() => taskMemoryRequest(notes, targets));
});
