import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import ts from "typescript";

const source = await readFile(new URL("../src/lib/agent-proposal-tool.ts", import.meta.url), "utf8");
const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } });
const { proposalToolState, checkProposalReceipt } = await import("data:text/javascript;base64," + Buffer.from(compiled.outputText).toString("base64"));
const writer = { id: "author", name: "写作", role: "writer", revision: 2, enabled: true, novel_id: null,
  capabilities: ["read_chapters", "create_proposal"] };
const chapter = { id: "first", revision: 3, title: "起", selected: true, position: 0 };
const preview = { can_run: true, selected: [{ type: "chapter", id: "first" }] };
const team = { id: "team", revision: 2, novel_id: "moon", members: [{ profile_id: writer.id, role: "writer" }] };
const draft = { writerId: "author", chapterId: "first" };
const state = (options = {}) => proposalToolState(options.book ?? "moon", options.profiles ?? [writer], options.team,
  options.chapters ?? [chapter], options.preview ?? preview, options.draft === undefined ? draft : options.draft);
const confirmed = { ...draft, consent: state().scope };
const request = { name: "create_proposal", profile_id: "author", profile_revision: 2, chapter_id: "first", target_revision: 3, confirmed: true };
const receipt = { name: "create_proposal", task_id: "task", chapter_id: "first", target_revision: 3, status: "requested" };
const task = { id: "task", agent_profile: { id: "author", revision: 2 }, role: "writer" };
const run = { id: "run", mode: "model", novel_id: "moon", can_resume: false, is_proposal_review: false, tasks: [task], agent_tool: receipt };

test("tool access defaults off; an incomplete selection cannot silently start", () => {
  assert.equal(state({ draft: null }).issue, "");
  assert.equal(state({ draft: null }).request, undefined);
  assert.ok(state().issue);
  assert.equal(state().request, undefined);
  assert.deepEqual(state({ draft: confirmed }).request, request);
});

test("only enabled in-scope profiles with both permissions are eligible", () => {
  for (const diff of [{ enabled: false }, { novel_id: "sea" }, { revision: 0 }, { capabilities: ["read_chapters"] },
    { capabilities: ["create_proposal"] }]) {
    const result = state({ profiles: [{ ...writer, ...diff }], draft: confirmed });
    assert.equal(result.writers.length, 0);
    assert.ok(result.issue);
    assert.equal(result.request, undefined);
  }
});

test("only included, revisioned chapters are selectable", () => {
  for (const diff of [{ chapters: [{ ...chapter, selected: false }] }, { chapters: [{ ...chapter, revision: true }] },
    { preview: { ...preview, can_run: false } }, { preview: { can_run: true, selected: [{ type: "entity", id: "first" }] } }]) {
    const result = state({ ...diff, draft: confirmed });
    assert.equal(result.targets.length, 0);
    assert.ok(result.issue);
    assert.equal(result.request, undefined);
  }
});

test("changing book, profile, chapter, scope or revision invalidates consent", () => {
  for (const diff of [{ book: "sea" }, { profiles: [{ ...writer, revision: 3 }] }, { profiles: [] },
    { chapters: [{ ...chapter, revision: 4 }] }, { team }, { chapters: [] }]) {
    assert.equal(state({ ...diff, draft: confirmed }).request, undefined);
  }
});

test("team permission requires current team version and writer membership", () => {
  const chosen = { ...draft, consent: state({ team }).scope };
  assert.deepEqual(state({ team, draft: chosen }).request, { ...request, team_revision: 2 });
  for (const diff of [{ revision: 3 }, { novel_id: "sea" }, { id: "other" }, { members: [] },
    { members: [{ profile_id: writer.id, role: "planner" }] }]) {
    assert.equal(state({ team: { ...team, ...diff }, draft: chosen }).request, undefined);
  }
  assert.equal(state({ team, profiles: [{ ...writer, role: "planner" }], draft: chosen }).request, undefined);
});

test("quoting needs separate selection and confirmation, scoped to the included revisions", () => {
  const second = { ...chapter, id: "second", position: 1, revision: 7 };
  const options = { chapters: [chapter, second], preview: { can_run: true, selected: [...preview.selected, { type: "chapter", id: "second" }] } };
  const quoteChapters = [{ chapter_id: "second", revision: 7 }];
  const pending = { ...confirmed, quoteChapters };
  const next = state({ ...options, draft: pending });
  assert.equal(next.request, undefined);
  assert.equal(next.invalidQuotes, false);
  const authorized = { ...pending, consent: next.scope };
  assert.deepEqual(state({ ...options, draft: authorized }).request, { ...request, quote_chapters: quoteChapters });
  assert.equal(state({ ...options, draft: { ...authorized, quoteChapters: [] } }).request, undefined);
  for (const change of [{ preview }, { chapters: [chapter, { ...second, revision: 8 }] }, { chapters: [chapter] },
    { draft: { ...authorized, quoteChapters: [...quoteChapters, ...quoteChapters] } }]) {
    const invalid = state({ ...options, draft: authorized, ...change });
    assert.equal(invalid.invalidQuotes, true);
    assert.equal(invalid.scope, null);
    assert.equal(invalid.request, undefined);
  }
});

test("quote selection caps at eight without silently dropping an extra chapter", () => {
  const chapters = Array.from({ length: 9 }, (_, index) => ({ ...chapter, id: index ? "ch-" + index : chapter.id, position: index }));
  const selected = chapters.map(item => ({ type: "chapter", id: item.id }));
  const options = { chapters, preview: { can_run: true, selected } };
  const quoteChapters = chapters.map(item => ({ chapter_id: item.id, revision: item.revision }));
  const chosen = { ...draft, quoteChapters: quoteChapters.slice(0, 8) };
  const consent = state({ ...options, draft: chosen }).scope;
  assert.equal(state({ ...options, draft: { ...chosen, consent } }).request.quote_chapters.length, 8);
  assert.equal(state({ ...options, draft: { ...chosen, consent, quoteChapters } }).scope, null);
});

test("a tool receipt must match the approved quote chapter list and revisions", () => {
  const source = { chapter_id: "second", revision: 4 };
  const accepted = { ...request, quote_chapters: [source] };
  const received = { ...run, agent_tool: { ...receipt, quote_chapters: [source] } };
  checkProposalReceipt(received, "moon", undefined, accepted);
  assert.throws(() => checkProposalReceipt(received, "moon", undefined, request));
  for (const quote_chapters of [undefined, [], [source, source], [null], [{ ...source, revision: 5 }], [{ ...source, chapter_id: "other" }]]) {
    assert.throws(() => checkProposalReceipt({ ...run, agent_tool: { ...receipt, quote_chapters } }, "moon", undefined, accepted));
  }
});

test("receipt must match run, writer task, exact chapter, grant and model mode", () => {
  checkProposalReceipt(run, "moon", undefined, request);
  checkProposalReceipt({ ...run, agent_team: team }, "moon", team.id, { ...request, team_revision: 2 });
  checkProposalReceipt({ ...run, agent_tool: undefined }, "moon");
  assert.throws(() => checkProposalReceipt(run, "moon"));
  for (const diff of [{ novel_id: "sea" }, { agent_team: team }, { is_proposal_review: true }, { mode: "local" },
    { can_resume: true }, { agent_tool: null }, { tasks: [{ ...task, role: "planner" }] }, { tasks: [] },
    ...[{ name: "unknown" }, { task_id: "wrong" }, { chapter_id: "wrong" }, { target_revision: 4 }, { status: "created" }]
      .map(change => ({ agent_tool: { ...receipt, ...change } }))]) {
    assert.throws(() => checkProposalReceipt({ ...run, ...diff }, "moon", undefined, request));
  }
});
