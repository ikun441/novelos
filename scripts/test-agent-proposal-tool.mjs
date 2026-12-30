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

const editor = { ...writer, name: "设定校对员", role: "world", capabilities: [
  "read_characters", "read_character_psychology", "create_character_proposal", "read_world", "create_world_proposal",
] };
const person = { id: "keeper", name: "青禾", kind: "角色", selected: true, status: "已确认", revision: 3 };
const place = { ...person, id: "port", kind: "地点", name: "旧港" };
const selected = { can_run: true, selected: [...preview.selected, ...[person, place].map(item => ({ type: "entity", id: item.id }))] };
const personDraft = { writerId: editor.id, entityId: person.id, chapterId: "", name: "create_character_proposal" };
function entryState(chosen, { editors = [editor], entities = [person, place], source = selected, group } = {}) {
  return proposalToolState("moon", [writer], group, [chapter], source, chosen, editors, entities);
}
const allowed = { ...personDraft, consent: entryState(personDraft).scope };

test("entity proposals use only matching, unarchived, previewed entries and the world task", () => {
  const state = entryState(allowed);
  assert.deepEqual(state.entityTargets, [person]);
  assert.deepEqual(state.request, { name: "create_character_proposal", profile_id: editor.id, profile_revision: 2,
    entity_id: person.id, target_revision: 3, confirmed: true });
  assert.equal(state.canQuote, false);
  const world = { ...personDraft, name: "create_world_proposal", entityId: place.id };
  assert.deepEqual(entryState(world).entityTargets, [place]);
  assert.equal(entryState({ ...world, consent: entryState(world).scope }).request.entity_id, place.id);
  for (const change of [{ status: "已归档" }, { selected: false }, { revision: 4 }, { revision: 0 }, { kind: "地点" }]) {
    assert.equal(entryState(allowed, { entities: [{ ...person, ...change }] }).request, undefined);
  }
  for (const opts of [{ source: preview }, { source: { ...selected, can_run: false } }, { editors: [] },
    { editors: [{ ...editor, enabled: false }] }, { editors: [{ ...editor, novel_id: "sea" }] }]) {
    assert.equal(entryState(allowed, opts).request, undefined);
  }
  for (const missing of ["read_characters", "read_character_psychology", "create_character_proposal"]) {
    const reduced = { ...editor, capabilities: editor.capabilities.filter(item => item !== missing) };
    assert.equal(entryState(allowed, { editors: [reduced] }).request, undefined);
  }
});

test("cross-type consent cannot be reused even by one dual-role profile", () => {
  assert.equal(entryState({ ...allowed, name: "create_world_proposal", entityId: place.id }).request, undefined);
  assert.equal(entryState({ ...allowed, name: "create_proposal", chapterId: chapter.id }).request, undefined);
  const opts = { group: { ...team, members: [{ profile_id: editor.id, role: "world" }] } };
  const chosen = { ...personDraft, consent: entryState(personDraft, opts).scope };
  assert.equal(entryState(chosen, opts).request.team_revision, 2);
  assert.equal(entryState(chosen, { group: team }).request, undefined);
  assert.equal(entryState(chosen, { group: { ...opts.group, revision: 3 } }).request, undefined);
});

test("entity quotes need chapter read access, exact version and separate confirmation", () => {
  const quotes = [{ chapter_id: chapter.id, revision: chapter.revision }];
  const quoting = { ...allowed, quoteChapters: quotes };
  assert.equal(entryState(quoting).scope, null);
  const opts = { editors: [{ ...editor, capabilities: [...editor.capabilities, "read_chapters"] }] };
  assert.equal(entryState(quoting, opts).request, undefined);
  const next = { ...quoting, consent: entryState(quoting, opts).scope };
  assert.deepEqual(entryState(next, opts).request.quote_chapters, quotes);
  assert.equal(entryState(next).request, undefined);
});

test("receipt checks the exact entry, role, resource type and absence of a chapter target", () => {
  const req = entryState(allowed).request;
  const tool = { name: req.name, task_id: task.id, entity_id: person.id, target_revision: 3, status: "requested" };
  const launched = { ...run, agent_tool: tool, tasks: [{ ...task, role: "world" }] };
  checkProposalReceipt(launched, "moon", undefined, req);
  for (const change of [{ chapter_id: chapter.id }, { name: "create_world_proposal" }, { entity_id: place.id }, { entity_id: undefined }]) {
    assert.throws(() => checkProposalReceipt({ ...launched, agent_tool: { ...tool, ...change } }, "moon", undefined, req));
  }
  assert.throws(() => checkProposalReceipt({ ...launched, tasks: [task] }, "moon", undefined, req));
});
