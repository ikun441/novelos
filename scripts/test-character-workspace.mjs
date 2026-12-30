import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import ts from "typescript";

async function importSource(name) {
  const source = await readFile(new URL("../src/lib/" + name + ".ts", import.meta.url), "utf8");
  const compiled = ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
  }).outputText;
  return import("data:text/javascript;base64," + Buffer.from(compiled).toString("base64"));
}

const {
  characterFromEntity, characterPayload, characterError, characterSections, characterUpdate,
  createCharacter, jungFunctions, missingProfileFields, oceanTraits,
} = await importSource("character-workspace");
const {
  storyForCharacter, participationUpdate, eventAnchors,
} = await importSource("character-story");

const hero = { id: "hero", name: "明", kind: "角色", novel_id: "book", revision: 3, content: "引路人", relationships: [] };
const chapter = (id, position) => ({ id, position, novel_id: "book", title: id });
const chapters = [chapter("late", 1), chapter("early", 0), chapter("future", 2)];
const reference = (target_type, target_id) => ({ target_type, target_id, relation: "参与", evidence: "现场", target_name: "标签" });
const event = (id, order, references) => ({
  id, title: id, world_time_order: order, world_time: "初春", narrative_time: "回忆", author_time: "草稿",
  narrative_mode: "flashback", narrative_order: 2, revision: 4, novel_id: "book", references,
});
const node = (id, references) => ({ id, references, novel_id: "book", revision: 5, title: id, level: "A",
  status: "草稿", position: { x: 1, y: 2 }, kind: "转折", summary: "港口", author_notes: "旧注", agent_notes: "旧建议",
  creative_intent: "铺垫", plot_logic: "起因" });

test("all required areas are reachable, with birth records independent", () => {
  const sections = characterSections.flatMap(group => group.items);
  assert.deepEqual([...sections].sort(), ["基础档案", "外貌与身份", "心理建模", "动态心理状态", "当前剧情状态",
    "人物关系网络", "出场记录", "参与的剧情节点", "人物时间线", "人物知识边界", "人物弧光", "相关章节",
    "历史修改记录", "Agent 分析报告", "生辰八字"].sort());
});

test("legacy partial JSON stays editable, nulls and zero scores remain distinct", () => {
  const old = characterFromEntity({ ...hero, character_profile: { role: "旅客", external_goal: "回港" },
    jung: { functions: { Ni: { strength: 0, evidence: "证据" } } },
    bazi: { pillars: { day: { stem: "甲" } }, elements: { 火: 0 } }, ocean: { openness: { score: 0 } } });
  assert.equal(characterError(old), "");
  assert.equal(old.bazi.pillars.day.tenGod, "");
  assert.equal(old.jung.functions.Ni.description, "");
  const payload = characterPayload(old);
  assert.equal(payload.bazi.elements.火, 0);
  assert.equal(payload.bazi.elements.水, null);
  assert.equal(payload.bazi.pillars.day.stem, "甲");
  assert.equal(payload.jung.functions.Ni.strength, 0);
  assert.equal(payload.jung.functions.Ni.evidence, "证据");
  assert.equal(payload.jung.functions.Ne.strength, null);
  assert.equal(payload.ocean.openness.score, 0);
  assert.equal(payload.ocean.extraversion.score, null);
  assert.equal(payload.character_profile.external_goal, "回港");
  assert.equal(characterPayload(characterFromEntity(hero)).bazi, null);
});

test("name-only updates omit untouched blocks and preserve unsupported legacy dates", () => {
  const source = { ...hero, bazi: { birthDate: "2001-02-31", calendar: "农历" },
    character_profile: { aliases: [" 旧别名 "], custom_fields: { 旧注: "私注" } }, ocean: null };
  const draft = characterFromEntity(source);
  draft.name = "更名";
  assert.equal(characterError(draft, source), "");
  assert.deepEqual(characterUpdate(draft, source), { name: "更名", content: source.content, kind: "角色", revision: 3 });
  draft.jung.functions.Te.preference = "归纳";
  const body = characterUpdate(draft, source);
  assert.equal(body.jung.functions.Te.preference, "归纳");
  assert.equal("character_profile" in body, false);
  assert.equal("ocean" in body, false);
  assert.equal("bazi" in body, false);
  assert.throws(() => characterUpdate(draft, { ...source, revision: 4 }));
});

test("all profile fields, eight functions, OCEAN, custom keys and birth details round-trip", () => {
  const draft = createCharacter("new", "岚", "主角", "sand", "简介", "岚");
  const fields = ["appearance", "age", "gender", "identity", "occupation", "origin", "family", "growth", "personality",
    "core_goal", "external_goal", "core_desire", "fear", "secret", "abilities", "weaknesses", "arc", "ending", "notes"];
  for (const field of fields) draft.profile[field] = field;
  draft.profile.aliases = ["小岚", "掌柜"];
  draft.profile.custom_fields = { ["__proto__"]: "完整保留", 信物: "铜铃" };
  assert.equal(missingProfileFields(draft), 0);
  assert.equal(jungFunctions.length, 8);
  for (const { key } of jungFunctions) Object.assign(draft.jung.functions[key], {
    strength: "100", description: key + "描述", preference: key + "偏好", evidence: key + "证据", notes: key + "作者注",
  });
  draft.jung.preference = "倾向直觉";
  assert.equal(oceanTraits.length, 5);
  for (const { key } of oceanTraits) Object.assign(draft.ocean[key], { score: "0", evidence: key + "证据", chapter_id: "early" });
  draft.bazi.calendar = "农历";
  draft.bazi.birthDate = "2001-02-30";
  Object.assign(draft.bazi.pillars.year, { stem: "庚", branch: "辰", tenGod: "比肩" });
  assert.equal(characterError(draft), "");
  const payload = characterPayload(draft);
  const roundtrip = characterFromEntity({ ...hero, ...payload });
  for (const key of ["profile", "jung", "ocean", "bazi"]) assert.deepEqual(roundtrip[key], draft[key]);
  assert.equal(payload.bazi.birthTime, "");
  assert.equal(Object.hasOwn(payload.jung, "pillars"), false);
});

test("numeric, calendar, aliases and evidence checks run before serialization", () => {
  for (const mutate of [
    draft => { draft.jung.functions.Se.strength = "100.5"; },
    draft => { draft.ocean.openness.score = "-1"; },
    draft => { draft.ocean.agreeableness.chapter_id = "early"; },
    draft => { draft.bazi.elements.金 = "Infinity"; },
    draft => { draft.bazi.elements.水 = "1001"; },
    draft => { draft.bazi.birthDate = "2001-02-29"; draft.bazi.calendar = "公历"; },
    draft => { draft.bazi.birthDate = "2001-02-31"; draft.bazi.calendar = "农历"; },
    draft => { draft.profile.aliases = Array(51).fill("多"); },
    draft => { draft.profile.role = " "; },
    draft => { draft.name = " "; },
  ]) {
    const draft = characterFromEntity(hero);
    mutate(draft);
    assert.ok(characterError(draft));
  }
});

test("scope, timeline memberships and explicit references yield an ordered, deduplicated chapter index", () => {
  const late = event("last", 3, [reference("entity", "hero"), reference("chapter", "late")]);
  const early = event("first", 0, [reference("chapter", "early")]);
  const foreign = { ...late, id: "foreign", novel_id: "another" };
  const directory = {
    events: [foreign, late, early, event("other", 2, [])],
    timelines: [{ id: "scope", scope_id: "hero", novel_id: "book", name: "航行", kind: "character", events: [late, early] },
      { id: "wrong", scope_id: "hero", novel_id: "book", name: "并行", kind: "location", events: [event("other", 2, [])] }],
    nodes: [node("direct", [reference("entity", "hero"), reference("chapter", "early")]),
      node("indirect", [reference("story_event", "last")]), node("line", [reference("timeline", "scope")]),
      node("not-actor", [reference("chapter", "late")])],
  };
  const workspace = {
    character: { ...hero, relationships: [reference("chapter", "late")], ocean: { openness: { chapter_id: "early" } } },
    state: { revision: 2, next_appearance_chapter_id: "future", trigger_chapter_id: "late", recent_event_entity_id: "event" },
    knowledge: [{ title: "身份", source_chapter_id: "early" }], appearances: [{ chapter_id: "late", appearance_type: "actual" }],
    history: [{ record_type: "state", revision: 1, snapshot: { trigger_chapter_id: "early" } }],
    relationships: [{ relation_type: "伙伴", event_entity_id: "event" }],
  };
  const result = storyForCharacter(workspace, directory, chapters);
  assert.deepEqual(result.events.map(item => item.id), ["first", "last"]);
  assert.deepEqual(result.lines[0].events.map(item => item.id), ["last", "first"]);
  assert.deepEqual(result.nodes.map(item => item.id), ["direct", "indirect", "line"]);
  assert.deepEqual(result.related.map(row => row.chapter.id), ["early", "late", "future"]);
  assert.ok(result.related[0].reasons.includes("开放性证据"));
  assert.ok(result.related[0].reasons.includes("状态 v1"));
  assert.ok(result.related[0].reasons.includes("信息来源 · 身份"));
  assert.ok(result.entityLinks.get("event").has("关系变化 · 伙伴"));
});

test("state and appearance picker will not guess ambiguous or foreign anchors", () => {
  const entries = [{ id: "battle", kind: "事件", novel_id: "book" }, { id: "snow", kind: "剧情节点", novel_id: "book" },
    { id: "foreign", kind: "事件", novel_id: "another" }, hero];
  const source = event("event", 1, [reference("entity", "hero"), reference("chapter", "early"),
    reference("entity", "battle"), reference("entity", "foreign")]);
  assert.deepEqual(eventAnchors(source, entries, chapters), { story_time: "初春", chapter_id: "early", event_entity_id: "battle" });
  source.references.push(reference("chapter", "late"), reference("entity", "snow"));
  source.world_time = "春".repeat(121);
  assert.deepEqual(eventAnchors(source, entries, chapters), { story_time: "", chapter_id: null, event_entity_id: null });
});

test("link changes preserve source revision and evidence without copying private character data", () => {
  const record = { ...hero, character_profile: { secret: "私密" }, jung: { notes: "私密" }, content: "私密" };
  for (const source of [node("node", [reference("chapter", "early")]), event("story", 6, [reference("chapter", "early")])]) {
    const body = participationUpdate(source, record, true);
    assert.equal(body.revision, source.revision);
    assert.equal(body.references.length, 2);
    assert.equal(body.references[0].evidence, "现场");
    assert.ok(!Object.hasOwn(body.references[0], "target_name"));
    assert.deepEqual(body.references[1], { target_type: "entity", target_id: hero.id, relation: "参与人物", evidence: "" });
    assert.ok(!JSON.stringify(body).includes("私密"));
    assert.equal(body.plot_logic, source.plot_logic);
    assert.equal(body.narrative_mode, source.narrative_mode);
    const saved = { ...source, ...body };
    assert.throws(() => participationUpdate(saved, record, true));
    assert.equal(participationUpdate(saved, record, false).references.length, 1);
    assert.equal(source.references.length, 1);
    assert.throws(() => participationUpdate(source, { ...record, novel_id: "another" }, true));
  }
  assert.throws(() => participationUpdate(node("full", Array(50).fill(reference("chapter", "early"))), record, true));
});
