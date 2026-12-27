import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import ts from "typescript";

const source = await readFile(new URL("../src/lib/blueprint-draft.ts", import.meta.url), "utf8");
const compiled = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
}).outputText;
const {
  STAGES, assignmentProblem, availableProfiles, blankBlueprint, briefProblem, checkBlueprint, editedContent,
  moduleBlocks, outdatedRun, prepareChange, publishableStages, rebaseEdit, reviewableStages, runActions, shouldPoll,
} = await import(`data:text/javascript;base64,${Buffer.from(compiled).toString("base64")}`);

function blueprint(status = null) {
  const time = "2026-12-27T09:30:00Z";
  return {
    ...blankBlueprint(), id: "draft", novel_id: "book", revision: 7, created_at: time, updated_at: time,
    name: "规划", idea: "创意", published: null,
    profiles: Object.fromEntries(STAGES.map(stage => [stage, stage === "concept" ? "editor" : "writer"])),
    modules: Object.fromEntries(STAGES.map(stage => [stage, { content: "", decision: "pending", stale: false }])),
    run: status ? { id: "run-1", stage: "world", status, error: "", blueprint_revision: 7 } : null,
  };
}

function blockEdit(original, index, text) {
  return { kind: "edit", stage: "characters", id: "draft", revision: 6, original, block: moduleBlocks(original)[index], text };
}

test("creation has exactly the writable fields, with Unicode limits and a required name and idea", () => {
  const input = blankBlueprint();
  assert.deepEqual(Object.keys(input).sort(), ["characters", "idea", "name", "profiles", "requirements", "synopsis", "world"]);
  assert.deepEqual(Object.keys(input.profiles), ["concept", "world", "characters", "plot", "chapters", "review"]);
  assert.ok(briefProblem(input));
  input.name = "📚".repeat(100);
  input.idea = " \n ";
  assert.ok(briefProblem(input));
  input.idea = "🌊".repeat(3000);
  assert.equal(briefProblem(input), "");
  assert.ok(briefProblem({ ...input, name: input.name + "字" }));
  assert.ok(briefProblem({ ...input, name: "  " }));
  for (const field of ["idea", "synopsis", "world", "characters", "requirements"]) {
    assert.ok(briefProblem({ ...input, [field]: input.idea + "字" }));
  }
});

test("all six stages need enabled profiles from this book or the global scope, with at least two distinct IDs", () => {
  const profiles = availableProfiles([
    { id: "editor", enabled: true, novel_id: null }, { id: "writer", enabled: true, novel_id: "book" },
    { id: "hidden", enabled: false, novel_id: "book" }, { id: "other", enabled: true, novel_id: "other" },
  ], "book");
  assert.deepEqual(profiles.map(profile => profile.id), ["editor", "writer"]);
  const assignments = blueprint().profiles;
  assert.equal(assignmentProblem(assignments, profiles), "");
  assert.ok(assignmentProblem({ ...assignments, concept: "writer" }, profiles));
  assert.ok(assignmentProblem({ ...assignments, plot: "" }, profiles));
  assert.ok(assignmentProblem({ ...assignments, review: "other" }, profiles));
  assert.ok(assignmentProblem(assignments, profiles.slice(0, 1)));
});

test("generation is confirmed, with no stage key for sequential generation and one exact key otherwise", () => {
  const item = blueprint();
  assert.deepEqual(prepareChange(item, { kind: "generate" }), {
    method: "POST", path: "/generate", body: { revision: 7, confirm_run: true },
  });
  for (const stage of STAGES) {
    assert.deepEqual(prepareChange(item, { kind: "generate", stage }).body, { revision: 7, stage, confirm_run: true });
  }
});

test("module changes preserve whitespace, validate the full Unicode text and allow explicit stale acceptance", () => {
  const item = blueprint();
  const content = "  标题\r\n\r\n正文  \r\n";
  item.modules.plot = { content, stale: true, decision: "pending" };
  const accept = { kind: "modules", stage: "plot", decision: "accepted", content };
  assert.deepEqual(prepareChange(item, accept), { method: "PUT", path: "/modules/plot", body: { revision: 7, decision: "accepted", content } });
  assert.equal(item.modules.plot.stale, true);
  const maximum = "🌊".repeat(32000);
  assert.equal(prepareChange(item, { ...accept, content: maximum }).body.content, maximum);
  for (const invalid of ["", " \r\n ", maximum + "字"]) assert.throws(() => prepareChange(item, { ...accept, content: invalid }));
});

test("accept-all skips rejected, stale and blank modules, and publishing is a separate explicit selection", () => {
  const item = blueprint();
  assert.throws(() => prepareChange(item, { kind: "accept-all" }));
  item.modules.world = { content: "拒绝", stale: false, decision: "rejected" };
  item.modules.plot = { content: "复核", stale: true, decision: "accepted" };
  item.modules.review.content = "  ";
  assert.throws(() => prepareChange(item, { kind: "accept-all" }));
  item.modules.concept = { content: "主旨", stale: false, decision: "accepted" };
  item.modules.chapters.content = "章纲";
  assert.deepEqual(reviewableStages(item), ["concept", "chapters"]);
  assert.deepEqual(publishableStages(item), ["concept"]);
  assert.deepEqual(prepareChange(item, { kind: "accept-all" }), { method: "POST", path: "/accept-all", body: { revision: 7 } });
  for (const stages of [[], ["world"], ["plot"], ["chapters"], ["review"], ["concept", "concept"], ["concept", "plot"]]) {
    assert.throws(() => prepareChange(item, { kind: "publish", stages }));
  }
  item.modules.chapters.decision = "accepted";
  item.published = { revision: 5, created_at: item.created_at, modules: { chapters: "原稿" } };
  assert.deepEqual(prepareChange(item, { kind: "publish", stages: ["concept"] }), {
    method: "POST", path: "/publish", body: { revision: 7, stages: ["concept"], confirm_publish: true },
  });
  assert.deepEqual(item.published.modules, { chapters: "原稿" });
});

test("actions are bound to the current run, with explicit confirmation for interrupted resume and failed retry", () => {
  const matrix = {
    queued: ["pause", "cancel"], running: ["pause", "cancel"], paused: ["resume", "cancel"],
    interrupted: ["resume", "cancel"], completed: [], cancelled: [], failed: ["retry"],
  };
  for (const [status, allowed] of Object.entries(matrix)) {
    const item = blueprint(status);
    assert.deepEqual(runActions(item.run), allowed);
    assert.equal(shouldPoll(item.run), ["queued", "running"].includes(status));
    if (allowed.includes("cancel")) {
      assert.throws(() => prepareChange(item, { kind: "generate" }));
      assert.throws(() => prepareChange(item, { kind: "modules", stage: "world", content: "内容", decision: "pending" }));
    }
    for (const action of ["pause", "resume", "cancel", "retry"]) {
      const request = () => prepareChange(item, { kind: "actions", action });
      if (!allowed.includes(action)) assert.throws(request);
      else {
        const body = { revision: 7, run_id: "run-1", action };
        if (action === "retry" || (action === "resume" && status === "interrupted")) body.confirm_retry = true;
        assert.deepEqual(request(), { method: "POST", path: "/actions", body });
      }
    }
  }
  assert.deepEqual(runActions(null), []);
  assert.throws(() => prepareChange(blueprint(), { kind: "actions", action: "cancel" }));
});

test("an in-flight pause keeps polling and resumes the same request without a new generation or retry", () => {
  const item = blueprint("paused");
  item.run.in_flight = true;
  assert.equal(shouldPoll(item.run), true);
  assert.deepEqual(prepareChange(item, { kind: "actions", action: "resume" }), {
    method: "POST", path: "/actions", body: { revision: 7, run_id: "run-1", action: "resume" },
  });
  item.run.in_flight = false;
  assert.equal(shouldPoll(item.run), false);
});

test("editing after failure disables retry but permits fresh generation on the new revision", () => {
  const item = blueprint("failed");
  assert.equal(outdatedRun(item), false);
  item.revision++;
  assert.equal(outdatedRun(item), true);
  assert.throws(() => prepareChange(item, { kind: "actions", action: "retry" }), /重新生成/);
  assert.equal(prepareChange(item, { kind: "generate", stage: "world" }).body.revision, 8);
  item.run.status = "interrupted";
  assert.throws(() => prepareChange(item, { kind: "actions", action: "resume" }));
  assert.equal(prepareChange(item, { kind: "actions", action: "cancel" }).body.run_id, "run-1");
});

test("book, record, revision, module, task and published snapshot are validated before applying responses", () => {
  const item = blueprint("paused");
  item.published = { revision: 3, created_at: item.created_at, modules: { plot: "剧情" } };
  checkBlueprint(item, "book", "draft");
  assert.throws(() => checkBlueprint(item, "other"));
  assert.throws(() => checkBlueprint(item, "book", "other"));
  for (const bad of [{ revision: 0 }, { modules: {} }, { profiles: {} }, { published: { ...item.published, modules: { unknown: "" } } },
    ...[{ id: "" }, { status: "unexpected" }, { blueprint_revision: 0 }, { in_flight: "true" }, { stage: "unknown" }]
      .map(fields => ({ run: { ...item.run, ...fields } }))]) {
    assert.throws(() => checkBlueprint({ ...item, ...bad }, "book"));
  }
});

test("level-two names keep paragraphs, lists, subheadings and fenced code in one editable block", () => {
  const first = "## 同名\r\n\r\n### 动机\r\n- 寻路\r\n- 回家\r\n\r\n~~~md\r\n## 示例\r\n~~~";
  const second = "## 同名\r\n另一人物";
  const original = "\r\n前言\r\n\r\n" + first + "\r\n\r\n" + second + "\r\n";
  assert.deepEqual(moduleBlocks(original).map(block => original.slice(block.start, block.end)), ["前言", first, second]);
  const edit = blockEdit(original, 2, "## 改名\n新动机");
  assert.equal(editedContent(edit), original.replace(second, edit.text));
  assert.equal(editedContent({ ...edit, block: null }), edit.text);
  assert.equal(moduleBlocks("## 主线\n\n铺垫\n\n回收\n## 支线\n冲突").length, 2);
  assert.equal(moduleBlocks("第一段\n续行\n\n第二段\n- 列表").length, 3);
  assert.deepEqual(moduleBlocks("  \n"), []);
});

test("409 reconciliation reuses only a unique, unchanged whole block and keeps both texts for manual review", () => {
  const original = "## 甲\n旧稿\n\n## 乙\n初稿";
  const edit = blockEdit(original, 1, "## 乙\n本地改稿");
  const item = blueprint();
  item.modules.characters.content = original.replace("旧稿", "服务器改稿");
  const merged = rebaseEdit(edit, item);
  assert.equal(merged.revision, 7);
  assert.equal(merged.original, item.modules.characters.content);
  assert.equal(merged.text, "## 甲\n服务器改稿\n\n## 乙\n本地改稿");
  assert.equal(merged.block, null);
  assert.equal(merged.compare, true);
  for (const changed of [original + "被续写", original + "\n## 乙\n初稿", "## 乙\n不同版本"]) {
    item.modules.characters.content = changed;
    const manual = rebaseEdit(edit, item);
    assert.equal(manual.original, changed);
    assert.equal(manual.text, editedContent(edit));
  }
  assert.throws(() => rebaseEdit(edit, { ...item, id: "another" }));
  assert.equal(edit.original, original);
});
