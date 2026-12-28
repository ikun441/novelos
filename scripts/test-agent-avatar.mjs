import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import ts from "typescript";

const source = await readFile(new URL("../src/lib/agent-avatar.ts", import.meta.url), "utf8");
const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { checkedAgentAvatar, readAgentAvatar } = await import("data:text/javascript;base64," + Buffer.from(compiled).toString("base64"));
globalThis.FileReader = class {};
const original = { id: "agent", revision: 3 };
const valid = { id: "agent", revision: 4, avatar_url: "data:image/webp;base64,AA==", updated_at: "saved" };

class FakeFileReader {
  static created = [];
  constructor() { FakeFileReader.created.push(this); }
  readAsDataURL(file) { this.file = file; }
  abort() { this.aborted = true; this.onabort?.(); }
}

test("avatar receipt only returns expected writable projection and never server-added profile fields", () => {
  assert.deepEqual(checkedAgentAvatar(original, { ...valid, system_prompt: "not-a-local-write", novel_id: "other" }), valid);
  assert.deepEqual(checkedAgentAvatar(original, { ...valid, avatar_url: null }), { ...valid, avatar_url: null });
  assert.deepEqual(original, { id: "agent", revision: 3 });
});

test("foreign, stale, missing and Boolean revisions cannot replace the selected avatar", () => {
  for (const value of [null, [], {}, { ...valid, id: "other" }, { ...valid, revision: 3 }, { ...valid, revision: 5 }, { ...valid, revision: true }, { ...valid, updated_at: null }]) {
    assert.throws(() => checkedAgentAvatar(original, value));
  }
});

test("only bounded canonical local WebP image receipts are accepted", () => {
  for (const avatar_url of [undefined, 3, "https://example.invalid/image.webp", "data:image/svg+xml;base64,AA==", "data:image/webp;base64,???", "data:image/webp;base64," + "A".repeat(500000)]) {
    assert.throws(() => checkedAgentAvatar(original, { ...valid, avatar_url }));
  }
});

test("unsupported, empty and oversized source files fail before FileReader is constructed", async (context) => {
  context.mock.method(globalThis, "FileReader", function () { return new FakeFileReader(); });
  for (const file of [{ type: "image/svg+xml", size: 10 }, { type: "image/gif", size: 10 }, { type: "image/png", size: 0 }, { type: "image/webp", size: 2 * 1024 * 1024 + 1 }]) {
    const before = FakeFileReader.created.length;
    await assert.rejects(readAgentAvatar(file, new AbortController().signal));
    assert.equal(FakeFileReader.created.length, before);
  }
});

test("all supported source types read data without changing the file", async (context) => {
  context.mock.method(globalThis, "FileReader", function () { return new FakeFileReader(); });
  for (const type of ["image/png", "image/jpeg", "image/webp"]) {
    const file = Object.freeze({ type, size: 20 });
    const result = readAgentAvatar(file, new AbortController().signal);
    const reader = FakeFileReader.created.at(-1);
    assert.equal(reader.file, file);
    reader.result = "data:" + type + ";base64,AA==";
    reader.onload();
    assert.equal(await result, reader.result);
  }
});

test("cancellation before reading never creates a reader", async (context) => {
  context.mock.method(globalThis, "FileReader", function () { return new FakeFileReader(); });
  const controller = new AbortController();
  controller.abort();
  const before = FakeFileReader.created.length;
  await assert.rejects(readAgentAvatar({ type: "image/png", size: 20 }, controller.signal), { name: "AbortError" });
  assert.equal(FakeFileReader.created.length, before);
});

test("book switch or unmount aborts active file reading and ignores a late load", async (context) => {
  context.mock.method(globalThis, "FileReader", function () { return new FakeFileReader(); });
  const controller = new AbortController();
  const result = readAgentAvatar({ type: "image/png", size: 20 }, controller.signal);
  const reader = FakeFileReader.created.at(-1);
  const rejected = assert.rejects(result, { name: "AbortError" });
  controller.abort();
  await rejected;
  assert.equal(reader.aborted, true);
  reader.result = "late-data";
  reader.onload();
});

test("synchronous file reader failure removes the cancellation listener", async (context) => {
  const controller = new AbortController();
  const removed = context.mock.method(controller.signal, "removeEventListener");
  context.mock.method(globalThis, "FileReader", function () {
    return { readAsDataURL() { throw new Error("unreadable source"); } };
  });
  await assert.rejects(readAgentAvatar({ type: "image/png", size: 20 }, controller.signal), /图片读取失败/);
  assert.equal(removed.mock.callCount(), 1);
});

test("failed file reading rejects with a user-facing error", async (context) => {
  context.mock.method(globalThis, "FileReader", function () { return new FakeFileReader(); });
  const result = readAgentAvatar({ type: "image/png", size: 20 }, new AbortController().signal);
  const rejected = assert.rejects(result, /图片读取失败/);
  FakeFileReader.created.at(-1).onerror();
  await rejected;
});
