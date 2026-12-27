import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import ts from "typescript";

const source = await readFile(new URL("../src/lib/knowledge-search.ts", import.meta.url), "utf8");
const compiled = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
}).outputText;
const {
  categoryLabels, checkKnowledgePage, engineLabel, initialSearch, isKnowledgeSource, knowledgeKey, knowledgePath, lastOffset,
  queryLength, queryProblem, resolveSearch, shortExcerpt, sourceFilterLabels, sourceLabels, statusLabel,
} = await import(`data:text/javascript;base64,${Buffer.from(compiled).toString("base64")}`);

const entity = {
  id: "same", type: "entity", title: "夜航禁令", category: "official", status: "已确认", excerpt: "夜间不得驶离港口。", revision: 3, score: null,
};
const research = { ...entity, type: "research", title: "航海资料", category: "external", status: "external" };
const decision = { ...entity, type: "decision", title: "保留航线", category: "pending", status: "rejected" };
const chapter = { ...entity, type: "chapter", title: "第一章 出港", status: "已完成" };
const plotNode = { ...entity, type: "plot_node", title: "夜航", category: "pending", status: "进行中" };
const plotLine = { ...entity, type: "plot_line", title: "归航主线", category: "pending", status: "待确认" };
const allItems = [entity, research, decision, chapter, plotNode, plotLine];
const filters = ["all", "entity", "research", "decision", "chapter", "plot_node", "plot_line"];
function result(patch = {}) {
  return {
    novel_id: "book", query: "", mode: "literal", semantic_available: false, engine: "all", total: 3,
    items: [entity, research, decision], ...patch,
  };
}
const request = patch => ({ ...initialSearch, ...patch });
const check = (patch, params) => checkKnowledgePage(result(patch), "book", request(params));

test("初始请求只检索当前作品，空词、全部类别和来源、字面模式和固定分页", () => {
  assert.equal(knowledgePath("书/?#", initialSearch), "/novels/%E4%B9%A6%2F%3F%23/knowledge/search?q=&category=all&source=all&mode=literal&limit=20&offset=0");
  for (const id of ["", " ", ".", "..", "x\0"]) assert.throws(() => knowledgePath(id, initialSearch));
});

test("来源、类别与模式组合按白名单组装，保留检索词中的字面标点，不能追加参数", () => {
  const keyword = "航线 +&%_/?#=🌙&source=chapter";
  for (const category of ["all", "official", "pending", "external"]) {
    for (const mode of ["literal", "hybrid", "semantic"]) {
      for (const sourceType of filters) {
        const path = knowledgePath("book", request({ q: " " + keyword + " ", category, source: sourceType, mode, offset: 20, limit: 500, other: "ignored" }));
        assert.deepEqual([...new URLSearchParams(path.split("?")[1])], [
          ["q", keyword], ["category", category], ["source", sourceType], ["mode", mode], ["limit", "20"], ["offset", "20"],
        ]);
      }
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

test("全部来源仅作筛选，六类同编号结果各自展示且保留后端顺序", () => {
  assert.deepEqual(Object.keys(sourceFilterLabels), filters);
  assert.deepEqual(Object.keys(sourceLabels), filters.slice(1));
  assert.equal(sourceFilterLabels.all, "全部来源");
  const page = result({ items: allItems, total: allItems.length });
  const original = structuredClone(page);
  assert.equal(checkKnowledgePage(page, "book", initialSearch), page);
  assert.equal(new Set(page.items.map(knowledgeKey)).size, 6);
  assert.deepEqual(page.items.map(item => sourceLabels[item.type]), ["知识实体", "研究资料", "决策记录", "章节", "剧情节点", "剧情线"]);
  assert.deepEqual(page, original);
  assert.throws(() => check({ items: [{ ...chapter, type: "all" }] }));
});

test("无效来源不得发出，分支、历史版本、废弃对象不能作为条目返回", () => {
  for (const sourceType of [null, undefined, "", "constructor", "__proto__", "chapter&source=all", "chapter ", "branch", "branch_chapter",
    "chapter_version", "plot_node_history", "deleted_plot_node", "plot_edge", ["chapter"]]) {
    assert.equal(isKnowledgeSource(sourceType), false);
    assert.throws(() => knowledgePath("book", request({ source: sourceType })));
    assert.throws(() => check({ total: 0, items: [] }, { source: sourceType }));
    assert.throws(() => check({ items: [{ ...chapter, type: sourceType }] }));
  }
});

test("单来源检索拒绝同词同编号的其他来源、混入项和其他作品的旧响应", () => {
  for (const item of allItems) {
    const params = { source: item.type, q: "航" };
    const page = { query: "航", total: 1, items: [item] };
    assert.equal(check(page, params).items[0], item);
    assert.throws(() => check({ ...page, novel_id: "other" }, params));
    for (const other of allItems.filter(candidate => candidate.type !== item.type)) {
      assert.throws(() => check({ ...page, items: [other] }, params));
      assert.throws(() => check({ ...page, total: 2, items: [item, other] }, params));
    }
  }
});

test("章节和剧情节点仅已完成可归正式，剧情线必须为待确认，不能混入外部参考", () => {
  for (const item of [chapter, plotNode]) {
    for (const status of ["已完成", "草稿", "写作中", "计划中", "进行中", "搁置", "已确认"]) {
      const expected = status === "已完成" ? "official" : "pending";
      for (const category of ["official", "pending", "external"]) {
        const page = { total: 1, items: [{ ...item, status, category }] };
        if (category === expected) check(page, { source: item.type, category });
        else assert.throws(() => check(page));
      }
    }
  }
  check({ total: 1, items: [plotLine] }, { source: "plot_line", category: "pending" });
  for (const patch of [{ category: "official" }, { category: "external" }, { status: "已完成" }, { status: "pending" }, { status: "" }]) {
    assert.throws(() => check({ items: [{ ...plotLine, ...patch }] }));
  }
});

test("来源与类别无交集时保留两个条件、正常展示空页，不自动扩大范围", () => {
  for (const [sourceType, category] of [["research", "official"], ["plot_line", "official"], ["plot_line", "external"],
    ["chapter", "external"], ["plot_node", "external"]]) {
    const params = request({ source: sourceType, category });
    const page = check({ total: 0, items: [] }, params);
    assert.deepEqual(resolveSearch(params, page), { request: params, reload: false, notice: "" });
    assert.throws(() => check({ total: 1, items: [allItems.find(item => item.type === sourceType)] }, params));
  }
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
  for (const patch of [{ id: " " }, { type: "unknown" }, { type: "chapter" }, { category: "all" }, { category: "unknown" }, { excerpt: {} }, { title: null },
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

test("末页拒绝溢出和越界旧结果；总数缩减或模式降级重取时不丢失来源", () => {
  const params = request({ source: "plot_node", category: "pending", q: "航", offset: 40 });
  const page = { query: "航", total: 41, items: [plotNode] };
  assert.equal(resolveSearch(params, check(page, params)).reload, false);
  assert.throws(() => check({ ...page, items: [] }, params));
  assert.throws(() => check(page, { ...params, offset: 1 }));
  assert.throws(() => check(page, { ...params, offset: -20 }));
  assert.throws(() => check({ ...page, items: [plotNode, { ...plotNode, id: "extra" }] }, params));
  assert.throws(() => check({ ...page, total: 40 }, params));
  const smaller = check({ ...page, total: 25, items: [] }, params);
  const adjusted = resolveSearch(params, smaller);
  assert.deepEqual(adjusted, { request: { ...params, offset: 20 }, reload: true, notice: "" });
  const semantic = { ...params, mode: "semantic" };
  const fallback = resolveSearch(semantic, check(page, semantic));
  assert.equal(fallback.reload, true);
  assert.deepEqual(fallback.request, { ...params, offset: 0 });
  assert.equal(new URLSearchParams(knowledgePath("book", fallback.request).split("?")[1]).get("source"), "plot_node");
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
