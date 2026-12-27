import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import ts from "typescript";

const source = await readFile(new URL("../src/lib/knowledge-search.ts", import.meta.url), "utf8");
const compiled = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
}).outputText;
const {
  categoryLabels, checkKnowledgePage, engineLabel, initialSearch, knowledgeKey, knowledgePath, lastOffset,
  queryLength, queryProblem, resolveSearch, shortExcerpt, sourceLabels, statusLabel,
} = await import(`data:text/javascript;base64,${Buffer.from(compiled).toString("base64")}`);

const entity = {
  id: "same", type: "entity", title: "夜航禁令", category: "official", status: "已确认", excerpt: "夜间不得驶离港口。", revision: 3, score: null,
};
const research = { ...entity, type: "research", title: "航海资料", category: "external", status: "external" };
const decision = { ...entity, type: "decision", title: "保留航线", category: "pending", status: "rejected" };
function result(patch = {}) {
  return {
    novel_id: "book", query: "", mode: "literal", semantic_available: false, engine: "all", total: 3,
    items: [entity, research, decision], ...patch,
  };
}
const request = patch => ({ ...initialSearch, ...patch });
const check = (patch, params) => checkKnowledgePage(result(patch), "book", request(params));

test("初始请求只检索当前作品，空词、全部类别、字面模式和固定分页", () => {
  assert.equal(knowledgePath("书/?#", initialSearch), "/novels/%E4%B9%A6%2F%3F%23/knowledge/search?q=&category=all&mode=literal&limit=20&offset=0");
  for (const id of ["", " ", ".", "..", "x\0"]) assert.throws(() => knowledgePath(id, initialSearch));
});

test("类别与模式组合按白名单组装，保留检索词中的字面标点，不能追加参数", () => {
  const q = "航线 +&%_/?#=🌙";
  for (const category of ["all", "official", "pending", "external"]) {
    for (const mode of ["literal", "hybrid", "semantic"]) {
      const path = knowledgePath("book", request({ q: " " + q + " ", category, mode, offset: 20, limit: 500, other: "ignored" }));
      assert.deepEqual([...new URLSearchParams(path.split("?")[1])], [
        ["q", q], ["category", category], ["mode", mode], ["limit", "20"], ["offset", "20"],
      ]);
    }
  }
});

test("检索词按 Unicode 码点计数，超限、空字符、非法模式和分页不发送", () => {
  const q = "海🌙".repeat(60);
  assert.equal(queryLength(q), 120);
  assert.equal(queryProblem(q), "");
  assert.equal(new URLSearchParams(knowledgePath("book", request({ q })).split("?")[1]).get("q"), q);
  for (const patch of [{ q: q + "🌧" }, { q: q + " " }, { q: "a\0b" }, { q: null }, { category: "constructor" }, { category: "" },
    { mode: "__proto__" }, { mode: "auto" }, ...[-20, 1, 2.5, Infinity, NaN, 2 ** 53].map(offset => ({ offset }))]) {
    assert.throws(() => knowledgePath("book", request(patch)));
  }
});

test("同编号不同来源可同页展示，类别不从状态、来源或匹配分推断", () => {
  const page = result({ items: [entity, { ...research, score: 0.99 }, { ...decision, score: 0 }] });
  const original = structuredClone(page);
  assert.equal(checkKnowledgePage(page, "book", initialSearch), page);
  assert.equal(new Set(page.items.map(knowledgeKey)).size, 3);
  assert.deepEqual(page.items.map(item => sourceLabels[item.type]), ["知识实体", "研究资料", "决策记录"]);
  assert.deepEqual(page.items.map(item => categoryLabels[item.category]), ["正式设定", "外部参考", "待确认"]);
  assert.deepEqual(page, original);
});

test("作品、检索词、类别和模式不匹配时不展示，研究资料不能冒充正式设定", () => {
  check({ query: "航线", items: [research] }, { q: " 航线 ", category: "external" });
  assert.throws(() => check({ novel_id: "different" }));
  assert.throws(() => check({ query: "旧词" }, { q: "新词" }));
  assert.throws(() => check({ items: [decision] }, { category: "official" }));
  assert.throws(() => check({ items: [{ ...research, category: "official" }] }));
  assert.throws(() => check({ mode: "semantic", semantic_available: true }));
});

test("拒绝无效总数、重复、超页、错误能力标记及未知条目类型", () => {
  for (const patch of [{ total: -1 }, { total: 2 }, { total: 3.5 }, { items: null }, { items: [null] }, { engine: 1 },
    { semantic_available: "false" }, { mode: "vector" }, { items: [entity, entity] },
    { total: 21, items: Array.from({ length: 21 }, (_, index) => ({ ...entity, id: String(index) })) }]) {
    assert.throws(() => check(patch));
  }
  for (const patch of [{ id: " " }, { type: "chapter" }, { category: "all" }, { category: "unknown" }, { excerpt: {} }, { title: null },
    { status: [] }, { revision: -1 }, { revision: 3.5 }, { score: "0.5" }, { score: NaN }, { score: Infinity }]) {
    assert.throws(() => check({ items: [{ ...entity, ...patch }] }));
  }
});

test("语义可用时沿用实际模式、原始分数和页码，不把匹配分当置信度", () => {
  for (const mode of ["hybrid", "semantic"]) {
    const params = request({ q: "海", mode, offset: 20 });
    const page = check({ query: "海", mode, engine: "index-2", semantic_available: true, total: 23, items: [{ ...research, score: -1.2 }] }, params);
    assert.equal(page.items[0].score, -1.2);
    assert.deepEqual(resolveSearch(params, page), { request: params, reload: false, notice: "" });
  }
});

test("服务端明确回退字面时提示原模式，第一页复用回执，跨页降级回到首页", () => {
  for (const mode of ["hybrid", "semantic"]) {
    const params = request({ q: "夜", category: "official", mode });
    const page = check({ query: "夜", engine: "substring", items: [entity], total: 45 }, params);
    const fallback = resolveSearch(params, page);
    assert.equal(fallback.reload, false);
    assert.match(fallback.notice, /已切换到字面检索/);
    assert.deepEqual(fallback.request, { ...params, mode: "literal" });
    const later = resolveSearch({ ...params, offset: 40 }, page);
    assert.equal(later.reload, true);
    assert.deepEqual(later.request, fallback.request);
  }
});

test("能力失效但回执仍标为语义时重取字面结果，不把语义页直接改名", () => {
  const params = request({ q: "潮汐", mode: "semantic" });
  const next = resolveSearch(params, check({ query: "潮汐", mode: "semantic", semantic_available: false }, params));
  assert.equal(next.reload, true);
  assert.equal(next.request.mode, "literal");
  const final = resolveSearch(next.request, check({ query: "潮汐" }, next.request));
  assert.equal(final.reload, false);
  assert.equal(final.notice, "");
});

test("翻页时总数缩减，修正到最后有效页并保持已提交的筛选条件", () => {
  assert.deepEqual([0, 1, 20, 21, 40, 41].map(lastOffset), [0, 0, 0, 20, 20, 40]);
  const params = request({ q: "资料", category: "external", offset: 60 });
  for (const total of [0, 7, 39]) {
    const page = check({ query: "资料", items: [], total }, params);
    assert.deepEqual(resolveSearch(params, page), { request: { ...params, offset: lastOffset(total) }, reload: true, notice: "" });
  }
});

test("保留实际检索引擎与来源状态，未知标记按文本展示", () => {
  assert.match(engineLabel("fts5"), /FTS5/);
  assert.match(engineLabel("substring"), /子串匹配/);
  assert.equal(engineLabel("fts5+vector"), "fts5+vector");
  assert.equal(statusLabel("superseded"), "已替代");
  assert.equal(statusLabel("rejected"), "已否决");
  assert.equal(statusLabel("已归档"), "已归档");
  assert.equal(statusLabel("__proto__"), "__proto__");
  assert.equal(statusLabel(""), "未标注");
});

test("摘要以纯文本截取，优先保留命中位置，不拆分非 BMP 字符", () => {
  const raw = "<img src=x> [链接](https://example.invalid)";
  assert.equal(shortExcerpt(raw, "<img"), raw);
  assert.equal(shortExcerpt(" \n ", ""), "");
  const q = "🌙".repeat(120);
  const text = "🌅".repeat(220) + q + "海".repeat(160);
  const excerpt = shortExcerpt(text, q);
  assert.ok(excerpt.includes(q));
  assert.equal(queryLength(excerpt), 182);
  assert.equal(excerpt, "…" + "🌅".repeat(30) + q + "海".repeat(30) + "…");
  assert.equal(shortExcerpt(text, ""), "🌅".repeat(180) + "…");
  assert.equal(shortExcerpt(text + "尽头", "尽头"), "…" + "🌙".repeat(18) + "海".repeat(160) + "尽头");
});
