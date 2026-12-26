import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import ts from "typescript";

const source = await readFile(new URL("../src/lib/agent-team-draft.ts", import.meta.url), "utf8");
const compiled = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
}).outputText;
const { teamDraft, teamPayload, teamSchedule, removeTeamMember, moveTeamMember } =
  await import(`data:text/javascript;base64,${Buffer.from(compiled).toString("base64")}`);

function member(id, dependencies = [], position = 0) {
  return { profile_id: id, name: id, role: "writer", responsibility: " 写作 ", depends_on: dependencies, position };
}

function draft(...members) {
  return { ...teamDraft(), name: " 章节协作 ", members };
}

test("create only sends writable fields, update retains the original revision and position order", () => {
  const original = {
    id: "team-1", revision: 7, name: " 章节协作 ", description: " 初稿 ", leader_profile_id: "策划",
    members: [member("写手", ["策划"], 1), member("策划")],
  };
  const edit = teamDraft(original);
  const create = { ...edit, source: null };
  const payload = {
    name: "章节协作", description: "初稿", novel_id: "作品", leader_profile_id: "策划",
    members: [
      { profile_id: "策划", responsibility: "写作", depends_on: [] },
      { profile_id: "写手", responsibility: "写作", depends_on: ["策划"] },
    ],
  };
  assert.deepEqual(teamPayload("作品", create), payload);
  assert.deepEqual(teamPayload("作品", edit), { ...payload, revision: 7 });
  edit.members[1].depends_on.pop();
  assert.deepEqual(original.members[0].depends_on, ["策划"]);
});

test("the first ready member wins after each step, without reordering the saved list", () => {
  const team = draft(member("写手", ["策划"]), member("策划"), member("美术"), member("终审", ["写手", "美术"]));
  assert.deepEqual(teamSchedule(team).order.map(item => item.name), ["策划", "写手", "美术", "终审"]);
  const moved = moveTeamMember(team, 2, -1);
  assert.deepEqual(teamSchedule(moved).order.map(item => item.name), ["美术", "策划", "写手", "终审"]);
  assert.deepEqual(teamPayload("作品", moved).members.map(item => item.profile_id), ["写手", "美术", "策划", "终审"]);
  assert.equal(team.members[1].name, "策划");
  assert.equal(moveTeamMember(team, 0, -1), team);
  assert.equal(moveTeamMember(team, 3, 1), team);
});

test("removing a leader clears only its inbound references and leaves the draft snapshot intact", () => {
  const team = { ...draft(member("甲"), member("乙", ["甲"]), member("丙", ["甲", "乙"])), leader_profile_id: "甲" };
  const next = removeTeamMember(team, "甲");
  assert.equal(next.leader_profile_id, null);
  assert.deepEqual(next.members.map(item => item.depends_on), [[], ["乙"]]);
  assert.deepEqual(team.members[2].depends_on, ["甲", "乙"]);
  assert.equal(removeTeamMember(team, "乙").leader_profile_id, "甲");
  assert.equal(teamSchedule(next).error, "");
});

test("cycles identify the actual loop, not a downstream member, and suppress partial previews", () => {
  const cycle = draft(member("下游", ["甲"]), member("独立"), member("甲", ["独立", "乙"]), member("乙", ["丙"]), member("丙", ["甲"]));
  const result = teamSchedule(cycle);
  assert.match(result.error, /循环依赖：甲 → 乙 → 丙 → 甲/);
  assert.deepEqual(result.order, []);
  assert.match(teamSchedule(draft(member("甲", ["乙"]), member("乙", ["甲"]))).error, /循环/);
});

test("invalid rosters and references are rejected before submission", () => {
  assert.match(teamSchedule(draft()).error, /至少/);
  assert.match(teamSchedule(draft(member("甲"), member("甲"))).error, /重复/);
  assert.match(teamSchedule({ ...draft(member("甲")), leader_profile_id: "乙" }).error, /负责人/);
  assert.match(teamSchedule(draft(member("甲", ["甲"]))).error, /自己/);
  assert.match(teamSchedule(draft(member("甲", ["乙"]))).error, /团队成员/);
  assert.match(teamSchedule(draft(member("甲"), member("乙", ["甲", "甲"]))).error, /重复/);
  const members = Array.from({ length: 64 }, (_, index) => member(String(index)));
  assert.equal(teamSchedule(draft(...members)).error, "");
  assert.match(teamSchedule(draft(...members, member("溢出"))).error, /64/);
});
