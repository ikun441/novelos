import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import ts from "typescript";

const source = await readFile(new URL("../src/lib/research.ts", import.meta.url), "utf8");
const compiled = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
}).outputText;
const {
  checkResearchDetail, checkResearchPage, checkResearchTargets, citationPayload, draftProblem, draftTags, editResearchText, emptyFilters,
  fileBase64, importFormat, importedDraft, lastOffset, pointCount, quoteFromSelection, quoteLocation, rebaseResearch,
  researchBase, researchChanged, researchDraft, researchFileLimit, researchPayload, researchQuery,
} = await import(`data:text/javascript;base64,${Buffer.from(compiled).toString("base64")}`);

function detail(id = "paper", novel_id = "book", revision = 2) {
  return {
    id, novel_id, revision, title: "渡口与水道", category: "历史资料", status: "external", tags: ["河流", "城镇"], format: "md",
    created_at: "2026-01-01T00:00:00Z", updated_at: "2026-03-01T10:30:00Z", source: "旅行笔记",
    content: "开🌙篇\r\n  渡口🌊\n下一段  ", citations: [],
  };
}

function summary(item) {
  const { content, citations, ...metadata } = item;
  return { ...metadata, excerpt: content.slice(0, 60), citation_count: citations.length };
}

function resultPage(items, novel_id = "book") {
  return { novel_id, items: items.map(summary), total: items.length, categories: ["历史资料"], tags: ["河流", "城镇"], engine: "all" };
}

test("novel scope and filter values use escaped paths and query parameters", () => {
  assert.equal(researchBase("书/a?"), "/novels/%E4%B9%A6%2Fa%3F/research");
  assert.throws(() => researchBase(" "));
  assert.equal(researchQuery(emptyFilters, 0), "?q=&category=&tag=&status=&limit=30&offset=0");
  const filters = { q: "水 & #+?", category: "文献/资料", tag: "a=b", status: "pending" };
  assert.deepEqual(Object.fromEntries(new URLSearchParams(researchQuery(filters, 30))), { ...filters, limit: "30", offset: "30" });
  assert.doesNotThrow(() => researchQuery({ ...filters, q: "🌙".repeat(120) }, 0));
  assert.throws(() => researchQuery({ ...filters, q: "🌙".repeat(121) }, 0));
  assert.throws(() => researchQuery(filters, -1));
  assert.throws(() => researchQuery({ ...filters, q: "word\0" }, 0));
  assert.deepEqual([0, 1, 30, 31, 60, 61].map(lastOffset), [0, 0, 0, 30, 30, 60]);
});

test("payload whitelists writable fields, preserves exact text and only sends format when creating", () => {
  const item = detail();
  const draft = researchDraft(item);
  assert.equal(researchChanged(draft, item), false);
  draft.title = "  新标题  ";
  draft.content = " \r\n[引用](https://example.invalid)\n🌙  ";
  draft.tagInput = "城镇，绘画、远行";
  const expected = { title: "新标题", source: item.source, category: item.category, tags: ["河流", "城镇", "绘画", "远行"], status: "external", content: draft.content };
  assert.deepEqual(researchPayload({ ...draft, id: "extra", citations: [] }), { ...expected, format: "md" });
  assert.deepEqual(researchPayload(draft, 2), { ...expected, revision: 2 });
  assert.equal(researchChanged(draft, item), true);
  assert.deepEqual(item.tags, ["河流", "城镇"]);
});

test("character limits apply to Unicode code points, not UTF-16 units", () => {
  assert.equal(pointCount("甲🪶🌊e\u0301"), 5);
  const valid = researchDraft(detail());
  for (const [field, length] of [["title", 160], ["source", 500], ["category", 60], ["content", 200000]]) {
    const value = "🌊".repeat(length);
    assert.equal(draftProblem({ ...valid, [field]: value }), "");
    assert.throws(() => researchPayload({ ...valid, [field]: value + "x" }));
  }
  for (const field of ["title", "category", "content"]) assert.throws(() => researchPayload({ ...valid, [field]: " \n" }));
  assert.throws(() => researchPayload({ ...valid, status: "official" }));
  assert.throws(() => researchPayload({ ...valid, format: "html" }));
  assert.throws(() => researchPayload({ ...valid, content: "参考\0" }));
  assert.throws(() => researchPayload(valid, 0));
  assert.equal(researchPayload({ ...valid, source: "", status: "pending" }).status, "pending");
});

test("tag entry deduplicates, retains original embedded punctuation and enforces both limits", () => {
  const draft = { ...researchDraft(detail()), tags: ["A,B"], tagInput: "电影，文学, 历史、电影\n  " };
  assert.deepEqual(draftTags(draft), ["A,B", "电影", "文学", "历史"]);
  const tags = Array.from({ length: 16 }, (_, index) => String(index));
  assert.equal(draftProblem({ ...draft, tags, tagInput: "1" }), "");
  assert.match(draftProblem({ ...draft, tags }), /16/);
  assert.equal(draftProblem({ ...draft, tagInput: "🌊".repeat(40) }), "");
  assert.match(draftProblem({ ...draft, tagInput: "🌊".repeat(41) }), /40/);
});

test("new, edited and extracted drafts have independent navigation protection", () => {
  assert.equal(researchChanged(researchDraft()), false);
  assert.equal(researchChanged({ ...researchDraft(), tagInput: "尚未添加" }), true);
  const item = detail();
  const draft = researchDraft(item);
  draft.tags.pop();
  assert.equal(researchChanged(draft, item), true);
  assert.equal(item.tags.length, 2);
  assert.equal(researchChanged(importedDraft("资料.PDF", { format: "pdf", content: "文本" })), true);
});

test("explicit rebase keeps local changes and pending tags, inheriting untouched fields from the latest revision", () => {
  const original = detail();
  const newest = { ...original, revision: 4, content: "服务器更新", title: "新版标题", status: "pending", tags: ["新标签"] };
  const draft = { ...researchDraft(original), content: "本地更新", tagInput: "补充" };
  const merged = rebaseResearch(draft, original, newest);
  assert.deepEqual(researchPayload(merged, newest.revision), {
    title: "新版标题", content: "本地更新", status: "pending", source: original.source, category: original.category, tags: ["新标签", "补充"], revision: 4,
  });
  assert.equal(newest.content, "服务器更新");
  assert.notEqual(merged.tags, newest.tags);
  assert.throws(() => rebaseResearch(draft, original, original));
  assert.throws(() => rebaseResearch(draft, original, { ...newest, id: "other" }));
  assert.throws(() => rebaseResearch(draft, original, { ...newest, novel_id: "other" }));
});

test("imports accept only supported file types and up to two MiB of raw bytes", () => {
  assert.equal(researchFileLimit, 2097152);
  for (const format of ["md", "txt", "pdf", "docx"]) assert.equal(importFormat("笔记." + format.toUpperCase(), 2097152), format);
  for (const name of [".txt", "../a.md", "a.doc", "a.md.exe", "a.zip", "a\n.txt"]) assert.throws(() => importFormat(name, 50));
  for (const size of [0, 2097153]) assert.throws(() => importFormat("a.md", size));
  assert.throws(() => importFormat("字".repeat(497) + ".txt", 10));
  const bytes = Uint8Array.from({ length: 20000 }, (_, index) => index % 256);
  assert.equal(fileBase64(bytes), Buffer.from(bytes).toString("base64"));
});

test("extraction creates an editable, unsaved plain text draft with the matching format", () => {
  const content = " \n<img src=x>文本\r\n ";
  const draft = importedDraft("参考.手册.MD", { format: "md", content });
  assert.deepEqual(draft, { ...researchDraft(), title: "参考.手册", source: "参考.手册.MD", format: "md", content });
  assert.equal(researchPayload({ ...draft, content: "校订" }).content, "校订");
  assert.throws(() => importedDraft("a.pdf", { format: "txt", content }));
  assert.throws(() => importedDraft("a.txt", { format: "txt", content: " " }));
});

test("editing text retains the original line endings and whitespace outside the modified range", () => {
  const original = "  开篇\r\n🌊第一段\r第二段\n尾声\r\n  ";
  const browser = original.replace(/\r\n?/g, "\n");
  assert.equal(editResearchText(original, browser), original);
  assert.equal(editResearchText(original, browser.replace("🌊第一段", "第一段🪶")), original.replace("🌊第一段", "第一段🪶"));
  assert.equal(editResearchText(original, browser.replace("开篇\n", "")), original.replace("开篇\r\n", ""));
  assert.equal(editResearchText(original, "新\n" + browser), "新\n" + original);
  assert.equal(editResearchText(original, browser + "续"), original + "续");
  assert.equal(editResearchText(original, ""), "");
});

test("textarea offsets round-trip across astral characters, combining marks, CRLF and blank lines", () => {
  const content = "开🌙篇\r\n  渡口🌊\n\r\n末e\u0301";
  const expected = { start: 5, end: 10, quote: "  渡口🌊" };
  assert.deepEqual(quoteFromSelection(content, 5, 11), expected);
  assert.deepEqual(quoteLocation(content, expected), { from: 5, to: 11 });
  const normalized = content.replace(/\r\n?/g, "\n");
  const all = quoteFromSelection(content, 0, normalized.length);
  assert.deepEqual(all, { start: 0, end: Array.from(content).length, quote: content });
  assert.deepEqual(quoteLocation(content, all), { from: 0, to: normalized.length });
  assert.equal(quoteFromSelection(content, 1, 5).quote, "🌙篇\r\n");
  assert.equal(quoteLocation("改" + content, expected), null);
  for (let start = 0; start < normalized.length; start++) {
    for (let end = start + 1; end <= normalized.length; end++) {
      if ([start, end].some(index => normalized.codePointAt(index - 1) > 0xffff)) continue;
      const part = quoteFromSelection(content, start, end);
      assert.equal(part.quote.replace(/\r\n?/g, "\n"), normalized.slice(start, end));
      assert.equal(Array.from(content).slice(part.start, part.end).join(""), part.quote);
      assert.deepEqual(quoteLocation(content, part), { from: start, to: end });
    }
  }
});

test("empty, split-surrogate, out-of-range and oversized quotes are rejected", () => {
  for (const [from, to] of [[0, 0], [-1, 1], [1, 2], [0, 1], [0, 4]]) assert.throws(() => quoteFromSelection("🌊字", from, to));
  const content = "🌙".repeat(2001);
  assert.equal(quoteFromSelection(content, 0, 4000).end, 2000);
  assert.throws(() => quoteFromSelection(content, 0, 4002));
});

test("citation writes include the exact quote, both target keys or nulls, and latest revision", () => {
  const item = detail();
  const selection = quoteFromSelection(item.content, 5, 11);
  const draft = { ...selection, target: null, note: "🌙".repeat(500) };
  assert.deepEqual(citationPayload(item, draft), { ...selection, note: draft.note, target_id: null, target_type: null, revision: 2 });
  for (const target_type of ["chapter", "entity", "plot_node"]) {
    const target = { target_type, target_id: "ref", kind: "类型", title: "名称" };
    checkResearchTargets([target]);
    assert.deepEqual(citationPayload({ ...item, revision: 8 }, { ...draft, target }), {
      ...selection, note: draft.note, target_id: "ref", target_type, revision: 8,
    });
  }
  assert.throws(() => citationPayload(item, { ...draft, note: draft.note + "🌙" }));
  assert.throws(() => citationPayload(item, { ...draft, note: "备注\x07" }));
  assert.throws(() => citationPayload({ ...item, revision: 0 }, draft));
  assert.throws(() => citationPayload(item, { ...draft, quote: draft.quote.trim() }));
  assert.throws(() => citationPayload({ ...item, content: "改" + item.content }, draft));
  assert.throws(() => citationPayload(item, { ...draft, target: { target_type: "chapter", target_id: "" } }));
});

test("list and detail validation prevent cross-book updates while retaining stale historical citations", () => {
  const item = detail();
  item.citations.push({ id: "old", start: 100, end: 102, quote: "旧文", source_revision: 1, stale: true, note: "",
    target_type: "chapter", target_id: "removed", target_title: null, created_at: item.created_at });
  checkResearchDetail(item, "book", "paper");
  checkResearchPage(resultPage([item]), "book");
  assert.throws(() => checkResearchDetail(item, "other", "paper"));
  assert.throws(() => checkResearchDetail(item, "book", "other"));
  assert.throws(() => checkResearchPage(resultPage([item], "other"), "book"));
  assert.throws(() => checkResearchPage(resultPage([detail("paper", "other")]), "book"));
  assert.throws(() => checkResearchPage(resultPage([item, item]), "book"));
  assert.throws(() => checkResearchPage(resultPage([{ ...item, status: "official" }]), "book"));
  assert.throws(() => checkResearchTargets([{ target_type: "website", target_id: "link", kind: "", title: "" }]));
});
