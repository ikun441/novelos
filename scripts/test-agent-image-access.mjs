import assert from "node:assert/strict";
import test from "node:test";
import { readFile } from "node:fs/promises";
import ts from "typescript";

const source = await readFile(new URL("../src/lib/agent-image-access.ts", import.meta.url), "utf8");
const compiled = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
}).outputText;
const { resolveImageRecipientNames } = await import(`data:text/javascript;base64,${Buffer.from(compiled).toString("base64")}`);

test("team selection uses authorized team recipients instead of fixed roles", () => {
  assert.deepEqual(resolveImageRecipientNames(true, [], ["视觉审校"]), ["视觉审校"]);
});

test("role selection ignores recipients from an unselected team", () => {
  assert.deepEqual(resolveImageRecipientNames(false, ["文学编辑"], ["视觉审校"]), ["文学编辑"]);
});
