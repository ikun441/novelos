import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import ts from "typescript";

const source = await readFile(new URL("../src/lib/agent-profile-draft.ts", import.meta.url), "utf8");
const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { agentProfileUpdate } = await import("data:text/javascript;base64," + Buffer.from(compiled).toString("base64"));

const profile = {
  id: "agent", novel_id: "book", name: "证据核对员", role: "writer", description: "描述", system_prompt: "原指令",
  work_goal: "寻找证据", behavior_constraints: "不推断", output_format: "Markdown", session_memory_enabled: false,
  model: null, provider_id: null, model_params: { max_output_tokens: 200 }, capabilities: [],
  avatar_url: "data:image/webp;base64,AA==", failure_policy: "stop", enabled: true, revision: 7, created_at: "created", updated_at: "updated",
};

test("toggle payload excludes read-only timestamps, identity and unexpected server fields", () => {
  const payload = agentProfileUpdate({ ...profile, extra_server_field: "not-writable" }, false);
  for (const field of ["id", "created_at", "updated_at", "avatar_url", "extra_server_field"]) assert.equal(field in payload, false);
  assert.equal(payload.enabled, false);
  assert.equal(payload.revision, 7);
});

test("all writable fields including separate behavior are retained without granting new capabilities", () => {
  const { id, created_at, updated_at, avatar_url, ...expected } = profile;
  assert.deepEqual(agentProfileUpdate(profile), expected);
  assert.equal(id, "agent");
  assert.equal(created_at, "created");
  assert.equal(updated_at, "updated");
  assert.equal(avatar_url, profile.avatar_url);
  assert.deepEqual(agentProfileUpdate(profile).capabilities, []);
});

test("changing enabled only changes enabled and retains optimistic revision", () => {
  const initial = agentProfileUpdate(profile);
  assert.deepEqual(agentProfileUpdate(profile, false), { ...initial, enabled: false });
  assert.deepEqual(agentProfileUpdate({ ...profile, enabled: false, revision: 8 }, true), { ...initial, revision: 8 });
});

test("explicit empty behavior remains a writable clear request", () => {
  const payload = agentProfileUpdate({ ...profile, work_goal: "", behavior_constraints: "", output_format: "" });
  assert.equal(payload.work_goal, "");
  assert.equal(payload.behavior_constraints, "");
  assert.equal(payload.output_format, "");
});

test("older responses never synthesize omitted behavior and accidentally clear it", () => {
  const { work_goal, behavior_constraints, output_format, ...legacy } = profile;
  const payload = agentProfileUpdate(legacy);
  for (const field of ["work_goal", "behavior_constraints", "output_format"]) assert.equal(field in payload, false);
  assert.ok(work_goal && behavior_constraints && output_format);
});

test("session memory opt-out is preserved by enable toggles without being coerced", () => {
  assert.equal(agentProfileUpdate(profile, false).session_memory_enabled, false);
  assert.equal(agentProfileUpdate({ ...profile, session_memory_enabled: true }, false).session_memory_enabled, true);
});

test("older responses do not re-enable omitted session memory preferences", () => {
  const { session_memory_enabled, ...legacy } = profile;
  assert.equal(session_memory_enabled, false);
  assert.equal("session_memory_enabled" in agentProfileUpdate(legacy), false);
});

test("building an update does not mutate the loaded profile", () => {
  const frozen = Object.freeze({ ...profile, model_params: Object.freeze({ temperature: 0.2 }), capabilities: Object.freeze([]) });
  const payload = agentProfileUpdate(frozen, false);
  assert.equal(frozen.enabled, true);
  assert.equal(payload.enabled, false);
  assert.deepEqual(payload.model_params, { temperature: 0.2 });
});
