import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import ts from "typescript";

async function load(name) {
  const source = await readFile(new URL(`../src/lib/${name}.ts`, import.meta.url), "utf8");
  const compiled = ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
  }).outputText;
  return import(`data:text/javascript;base64,${Buffer.from(compiled).toString("base64")}`);
}

const {
  canSupersede, checkDecisionCreated, checkDecisionDetail, checkDecisionPage, decisionBase, decisionChanged, decisionDraft,
  decisionPath, decisionProblem, decisionQuery, decisionRequest, decisionTargets, emptyFilters, filterTargets, highlightChange,
  lastOffset, linkKey, linkLabel, pointCount, showWhitespace, toggleLink,
} = await load("decision-log");
const { buildProposalDiff, editProposalText } = await load("proposal-diff");

function link(target_type = "chapter", target_id = "same", title = "旧渡口") {
  return { target_type, target_id, title };
}

function detail(id = "first", novel_id = "book", revision = 2) {
  return {
    id, novel_id, revision, title: "更改渡口的开放时间", status: "rejected", original_status: "rejected", origin: "proposal",
    created_at: "2026-12-12T04:30:00Z", updated_at: "2026-12-12T04:30:00Z", reason: "潮水退去，渡船需要提前返航。",
    author_decision: "保留旧时刻，让船夫等待涨潮。", original_content: "天色暗了。\r\n渡口在戌时关闭。\n天边有光。",
    suggested_content: "天色暗了。\r\n渡口在酉时关闭。\n天边有光。", supersedes_id: null, superseded_by_id: null,
    links: [link(), link("character", "same", "林越"), link("plot_node", "removed", null)],
  };
}

function resultPage(items, novel_id = "book", total = items.length) {
  const summaries = items.map(item => {
    const summary = { ...item };
    delete summary.original_content;
    delete summary.suggested_content;
    return summary;
  });
  return { novel_id, total, items: summaries };
}

function validDraft() {
  return { ...decisionDraft(), title: " 标题 ", reason: " 时序冲突 ", author_decision: " 维持原设定 ",
    original_content: " \r\n🌙保留首尾空格  ", status: "rejected", links: [link(), link("character")] };
}

test("按作品转义路径，检索词和关联编号作为字面参数发送", () => {
  assert.equal(decisionBase("书/a?"), "/novels/%E4%B9%A6%2Fa%3F/decisions");
  assert.equal(decisionPath("book", "a/b?x"), "/novels/book/decisions/a%2Fb%3Fx");
  assert.throws(() => decisionBase("  "));
  assert.throws(() => decisionPath("book", ""));
  assert.equal(decisionQuery(emptyFilters, 0), "?q=&status=&target_type=&target_id=&limit=30&offset=0");
  for (const status of ["accepted", "rejected", "revised", "superseded"]) {
    const q = "落日 &?#=%_+";
    const query = decisionQuery({ q, status, target: link("proposal", "a/1 &?", null) }, 60);
    assert.deepEqual(Object.fromEntries(new URLSearchParams(query)), {
      q, status, target_type: "proposal", target_id: "a/1 &?", limit: "30", offset: "60",
    });
  }
});

test("搜索限制按码点计数，分页不超出最后一页", () => {
  assert.doesNotThrow(() => decisionQuery({ ...emptyFilters, q: "🌙".repeat(120) }, 0));
  for (const changes of [{ q: "🌙".repeat(121) }, { q: "\0" }, { status: "toString" }, { target: link("unknown") }]) {
    assert.throws(() => decisionQuery({ ...emptyFilters, ...changes }, 0));
  }
  for (const offset of [-1, 1.5, NaN]) assert.throws(() => decisionQuery(emptyFilters, offset));
  assert.deepEqual([0, 1, 30, 31, 60, 61].map(total => lastOffset(total)), [0, 0, 0, 30, 30, 60]);
  assert.equal(lastOffset(11, 10), 10);
});

test("新增只发送可写字段，保留设定原文，关联不带标题或作品信息", () => {
  const draft = { ...validDraft(), origin: "proposal", revision: 8, id: "extra", supersedes_id: "ignored" };
  assert.deepEqual(decisionRequest("book", draft, null), {
    path: "/novels/book/decisions",
    body: { title: "标题", reason: "时序冲突", author_decision: "维持原设定", original_content: draft.original_content,
      suggested_content: "", status: "rejected", links: [{ target_type: "chapter", target_id: "same" }, { target_type: "character", target_id: "same" }] },
  });
  for (const status of ["accepted", "rejected", "revised"]) assert.equal(decisionProblem({ ...draft, links: [], status }), "");
  assert.throws(() => decisionRequest("book", { ...draft, status: "superseded" }, null));
});

test("标题、原因和作者决定拒绝空白、空字符与越界码点", () => {
  for (const [key, max] of [["title", 160], ["reason", 4000], ["author_decision", 4000]]) {
    assert.equal(decisionProblem({ ...validDraft(), [key]: "🌙".repeat(max) }), "");
    for (const text of ["", " \n\t ", "字\0符", "🌙".repeat(max + 1)]) assert.ok(decisionProblem({ ...validDraft(), [key]: text }));
  }
});

test("前后设定至少有一项有效，两侧各自支持 20 万码点", () => {
  const text = "🌙".repeat(200000);
  assert.equal(pointCount(text), 200000);
  assert.ok(decisionProblem({ ...validDraft(), original_content: " \n", suggested_content: "\t" }));
  assert.equal(decisionProblem({ ...validDraft(), original_content: "", suggested_content: text }), "");
  assert.equal(decisionProblem({ ...validDraft(), original_content: text, suggested_content: text }), "");
  for (const key of ["original_content", "suggested_content"]) {
    assert.ok(decisionProblem({ ...validDraft(), [key]: text + "字" }));
    assert.ok(decisionProblem({ ...validDraft(), [key]: "a\0b" }));
  }
});

test("替代草稿沿用设定和有效关联，须重新给出决定且不改变历史", () => {
  const item = detail("first/one");
  const snapshot = structuredClone(item);
  const draft = decisionDraft(item);
  assert.equal(draft.status, "revised");
  assert.equal(draft.original_content, item.original_content);
  assert.equal(draft.suggested_content, item.suggested_content);
  assert.equal(draft.reason, "");
  assert.equal(draft.author_decision, "");
  assert.equal(draft.links.length, 2);
  assert.ok(decisionProblem(draft));
  draft.links[0].title = "编辑中的名称";
  draft.author_decision = "另设夜航";
  draft.reason = "新增证据";
  const request = decisionRequest("book", draft, item);
  assert.equal(request.path, "/novels/book/decisions/first%2Fone/supersede");
  assert.equal(request.body.revision, 2);
  assert.equal(request.body.status, "revised");
  assert.ok(!("supersedes_id" in request.body));
  assert.deepEqual(item, snapshot);
});

test("旧决策、跨作品记录和无效版本不能作为替代基准", () => {
  const item = detail();
  assert.ok(canSupersede(item));
  for (const changed of [{ status: "superseded" }, { superseded_by_id: "later" }]) {
    const stale = { ...item, ...changed };
    assert.equal(canSupersede(stale), false);
    assert.throws(() => decisionDraft(stale));
    assert.throws(() => decisionRequest("book", validDraft(), stale));
  }
  for (const revision of [0, -1, 1.5, NaN, 2 ** 53]) assert.throws(() => decisionRequest("book", validDraft(), detail("first", "book", revision)));
  assert.throws(() => decisionRequest("other", validDraft(), item));
});

test("草稿保护覆盖所有字段、状态和关联变动，不把初始化视为修改", () => {
  const initial = decisionDraft(detail());
  assert.equal(decisionChanged(decisionDraft(detail()), initial), false);
  for (const key of ["title", "original_content", "suggested_content", "reason", "author_decision", "status"]) {
    assert.ok(decisionChanged({ ...initial, [key]: "accepted" }, initial));
  }
  assert.ok(decisionChanged({ ...initial, links: initial.links.slice(1) }, initial));
  assert.ok(decisionChanged({ ...initial, links: [link("proposal"), initial.links[1]] }, initial));
  assert.ok(decisionChanged(validDraft(), decisionDraft()));
});

test("关联类型和编号联合去重，已删除对象可标识、不可重新选择", () => {
  const chapter = link();
  const character = link("character", "same", "林越");
  const deleted = link("plot_node", "old", null);
  assert.notEqual(linkKey(chapter), linkKey(character));
  assert.match(linkLabel(deleted), /已删除.*old/);
  assert.deepEqual(decisionTargets({ items: [chapter, character, chapter, deleted] }), [chapter, character]);
  assert.deepEqual(toggleLink([chapter], deleted), [chapter]);
  assert.throws(() => decisionTargets({ items: [link("entity")] }));
  for (const links of [[chapter, chapter], [chapter, link("chapter", " same ")], [deleted], [link("character", " ")], [link("proposal", "x".repeat(121))]]) {
    assert.ok(decisionProblem({ ...validDraft(), links }));
  }
});

test("候选筛选支持名称、编号和类型，分页多选最多 50 项，仍可移除", () => {
  const choices = Array.from({ length: 51 }, (_, index) => link("proposal", "doc-" + index, "方案 " + index));
  assert.deepEqual(filterTargets(choices, "proposal", " DOC-50 "), [choices[50]]);
  assert.deepEqual(filterTargets(choices, "", "方案 49"), [choices[49]]);
  assert.deepEqual(filterTargets(choices, "chapter", ""), []);
  const selected = choices.slice(0, 50);
  assert.equal(decisionProblem({ ...validDraft(), links: selected }), "");
  assert.ok(decisionProblem({ ...validDraft(), links: choices }));
  assert.equal(toggleLink(selected, choices[50]), selected);
  assert.deepEqual(toggleLink(toggleLink(selected, choices[0]), choices[50]), choices.slice(1));
  assert.equal(selected.length, 50);
});

test("摘要与详情校验作品归属、所选编号、前后序和响应字段", () => {
  const item = { ...detail(), status: "superseded", supersedes_id: "older", superseded_by_id: "newer" };
  assert.doesNotThrow(() => checkDecisionPage(resultPage([item]), "book"));
  assert.doesNotThrow(() => checkDecisionDetail(item, "book", "first"));
  assert.throws(() => checkDecisionPage(resultPage([item], "other"), "book"));
  assert.throws(() => checkDecisionPage(resultPage([item, detail("foreign", "other")]), "book"));
  assert.throws(() => checkDecisionPage(resultPage([item, item]), "book"));
  assert.throws(() => checkDecisionPage(resultPage([item], "book", -1), "book"));
  assert.throws(() => checkDecisionDetail(item, "book", "different"));
  assert.throws(() => checkDecisionDetail(item, "other"));
  assert.throws(() => checkDecisionDetail(resultPage([item]).items[0], "book"));
  for (const invalid of [{ supersedes_id: item.id }, { superseded_by_id: item.id }, { revision: 0 }, { original_status: "superseded" }, { links: null }]) {
    assert.throws(() => checkDecisionDetail({ ...item, ...invalid }, "book"));
  }
});

test("写入回执必须是本书新记录并指向正确前序，不把原记录当成成功回执", () => {
  const previous = detail();
  const item = { ...detail("new"), origin: "author" };
  assert.doesNotThrow(() => checkDecisionCreated(item, "book", null));
  assert.throws(() => checkDecisionCreated(item, "book", previous));
  const next = { ...item, supersedes_id: previous.id };
  assert.doesNotThrow(() => checkDecisionCreated(next, "book", previous));
  assert.throws(() => checkDecisionCreated(next, "book", null));
  assert.throws(() => checkDecisionCreated(next, "other", previous));
  assert.throws(() => checkDecisionCreated({ ...next, id: previous.id }, "book", previous));
  assert.throws(() => checkDecisionCreated({ ...next, origin: "proposal" }, "book", previous));
});

test("逐处差异保留 Unicode、共同上下文与 CRLF，整段增删也可对照", () => {
  const before = "🌙第1行\r\n旧🌊岸\n末行";
  const after = "🌙第1行\r\n旧🌅岸\n末行";
  const diff = buildProposalDiff(before, after);
  assert.deepEqual(diff.counts, { add: 0, remove: 0, replace: 1 });
  const change = diff.changes[0];
  assert.equal(change.originalLine, 2);
  assert.deepEqual(highlightChange(change.original, change.suggested), [
    { prefix: "旧", change: "🌊", suffix: "岸\n" }, { prefix: "旧", change: "🌅", suffix: "岸\n" },
  ]);
  assert.equal(highlightChange("文\r\n", "文\n")[0].change, "\r\n");
  assert.equal(showWhitespace(" \t　\r\n\r\n\n"), "·⇥□⟨CRLF⟩\n⟨CRLF⟩\n⟨LF⟩\n");
  assert.equal(editProposalText(before, after.replace(/\r\n/g, "\n")), after);
  assert.equal(buildProposalDiff(before, "").counts.remove, 3);
  assert.equal(buildProposalDiff("", after).counts.add, 3);
  assert.equal(buildProposalDiff(before, before).changes.length, 0);
});

test("长文末尾变化不丢失，差异分段可逐字还原两侧", () => {
  const prefix = "字".repeat(199999);
  const examples = [[prefix + "🌙", prefix + "🌊"], ["", "新增"], ["删除", ""], ["相同", "相同"], ["ab", "a\tb"]];
  for (const pair of examples) {
    const parts = highlightChange(...pair);
    assert.deepEqual(parts.map(part => part.prefix + part.change + part.suffix), pair);
  }
});
