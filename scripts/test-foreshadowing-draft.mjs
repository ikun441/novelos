import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import ts from "typescript";

const source = await readFile(new URL("../src/lib/foreshadowing-draft.ts", import.meta.url), "utf8");
const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { availableForeshadowLink, foreshadowChanged, foreshadowDraft, foreshadowSaved } = await import("data:text/javascript;base64," + Buffer.from(compiled).toString("base64"));
const record = {
  id: "hint", novel_id: "book", revision: 3, title: "铜铃", description: "线索", setup_chapter_id: "first", setup_paragraph: 1,
  surface_meaning: "饰品", true_meaning: "身份", planned_resolution_chapter_id: "later", actual_resolution_chapter_id: null,
  status: "open", importance: 3, notes: "作者备注", is_overdue: true,
  links: [{ target_type: "entity", target_id: "person", relation: "知晓", target_name: "甲" }],
};

test("编辑草稿只复制可写字段，不附带书籍、版本、计算值或关联显示名", () => {
  const draft = foreshadowDraft(record);
  for (const field of ["id", "novel_id", "revision", "is_overdue"]) assert.equal(Object.hasOwn(draft, field), false);
  assert.deepEqual(draft.links, [{ target_type: "entity", target_id: "person", relation: "知晓" }]);
  draft.links[0].relation = "新关系";
  draft.notes = "新备注";
  assert.equal(record.links[0].relation, "知晓");
  assert.equal(record.notes, "作者备注");
});

test("所有可写字段和关联都参与草稿保护，修订与只读标签变化不抬升编辑基线", () => {
  const initial = foreshadowDraft(record);
  assert.equal(foreshadowChanged(initial, foreshadowDraft(record)), false);
  assert.equal(foreshadowChanged(initial, { ...record, revision: 99, is_overdue: false }), false);
  for (const [field, value] of Object.entries(initial)) {
    const changed = Array.isArray(value) ? [] : value === null ? "changed" : typeof value === "number" ? value + 1 : value + "修订";
    assert.equal(foreshadowChanged(initial, { ...initial, [field]: changed }), true, field);
  }
  assert.equal(foreshadowChanged(initial, { ...initial, links: [{ ...initial.links[0], relation: "揭示" }] }), true);
});

test("保存回执严格匹配本书、原记录和打开编辑时的下一版本", () => {
  assert.equal(foreshadowSaved(record, "book", "hint", 2), record);
  assert.equal(foreshadowSaved({ ...record, revision: 1 }, "book", null, null).revision, 1);
  for (const patch of [{ novel_id: "other" }, { id: "different" }, { id: "" }, { revision: 2 }, { revision: 4 }, { revision: 3.1 }]) {
    assert.throws(() => foreshadowSaved({ ...record, ...patch }, "book", "hint", 2));
  }
  assert.throws(() => foreshadowSaved(record, "book", null, null));
  assert.throws(() => foreshadowSaved(null, "book", "hint", 2));
});

test("新增关联会找到同类型中尚未关联的后续目标，不只尝试第一项", () => {
  const options = { entity: [{ value: "person", label: "甲" }, { value: "second", label: "乙" }], story_event: [], timeline: [] };
  const links = foreshadowDraft(record).links;
  assert.deepEqual(availableForeshadowLink(links, options), { target_type: "entity", target_id: "second", relation: "关联" });
  assert.equal(links.length, 1);
});

test("同编号跨类型是不同目标，优先级稳定且不会复用已有目标", () => {
  const options = { entity: [{ value: "same", label: "甲" }], story_event: [{ value: "same", label: "事件" }], timeline: [{ value: "line", label: "时间线" }] };
  const links = [{ target_type: "entity", target_id: "same", relation: "关联" }];
  assert.equal(availableForeshadowLink(links, options).target_type, "story_event");
  links.push(availableForeshadowLink(links, options));
  assert.equal(availableForeshadowLink(links, options).target_type, "timeline");
  links.push(availableForeshadowLink(links, options));
  assert.equal(availableForeshadowLink(links, options), null);
});

test("无可用资料或已达百条上限时不生成无效关联", () => {
  assert.equal(availableForeshadowLink([], { entity: [], story_event: [], timeline: [] }), null);
  const links = Array.from({ length: 100 }, (_, index) => ({ target_type: "entity", target_id: String(index), relation: "关联" }));
  assert.equal(availableForeshadowLink(links, { entity: [{ value: "next", label: "新目标" }], story_event: [], timeline: [] }), null);
});

test("剧情节点和剧情线按类型区分相同编号，并跳过未提供的类别", () => {
  const options = { plot_node: [{ value: "same", label: "揭晓" }, { value: "second", label: "返航" }], plot_line: [{ value: "same", label: "归港" }] };
  const links = [{ target_type: "entity", target_id: "same", relation: "关联" }];
  for (const expected of [["plot_node", "same"], ["plot_node", "second"], ["plot_line", "same"]]) {
    const link = availableForeshadowLink(links, options);
    assert.deepEqual([link.target_type, link.target_id], expected);
    links.push(link);
  }
  assert.equal(availableForeshadowLink(links, options), null);
  assert.equal(availableForeshadowLink([], {}), null);
  const draft = foreshadowDraft({ ...record, links });
  assert.deepEqual(draft.links, links);
  assert.equal(foreshadowChanged(draft, { ...draft, links: links.slice(0, -1) }), true);
});
