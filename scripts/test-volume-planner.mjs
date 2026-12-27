import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import ts from "typescript";

const source = await readFile(new URL("../src/lib/volume-planner.ts", import.meta.url), "utf8");
const compiled = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
}).outputText;
const {
  assignChapters, chapterOwners, filterChapters, matchesSavedPlan, mergeVolumeDraft, moveVolume,
  newVolume, pointCount, readVolumePlan, removeVolume, toggleChapters, volumePath, volumePayload,
  volumeProblems, volumesChanged,
} = await import(`data:text/javascript;base64,${Buffer.from(compiled).toString("base64")}`);

function chapter(id, position, title = id) {
  return { id, title, position, revision: 1, status: "草稿" };
}

function volume(id, title, chapter_ids = [], summary = "", novel_id = "book") {
  return { id, novel_id, title, chapter_ids, summary };
}

function snapshot(novel_id = "book", structure_revision = 7) {
  return {
    novel_id, structure_revision,
    chapters: [chapter("c3", 20, "沉钟"), chapter("c4", 27, "回家"), chapter("c1", 0, "雨夜"), chapter("c2", 3, "渡口")],
    volumes: [volume("river", "江上夜航", ["c3", "c1"], "登船、起雾，钟声从江底传来。", novel_id),
      volume("town", "故城", ["c2"], "旧人重逢。", novel_id), volume("last", "潮起", [], "", novel_id)],
  };
}

const read = data => readVolumePlan(data, "book");
const ids = items => items.map(item => item.id);

test("作品路径转义，拒绝其他书的目录和卷、过期或非法版本", () => {
  assert.equal(volumePath("书/a?"), "/novels/%E4%B9%A6%2Fa%3F/volumes");
  assert.throws(() => volumePath(" "));
  assert.throws(() => read(snapshot("other")));
  const bad = snapshot();
  bad.volumes[1].novel_id = "other";
  assert.throws(() => read(bad));
  for (const revision of [0, -1, 1.25, 2 ** 53]) {
    assert.throws(() => read(snapshot("book", revision)));
    assert.throws(() => volumePayload({ ...read(snapshot()), revision }, []));
  }
});

test("排序键从 0 或 1 起且有空洞时按副本排序编号，原数据不变", () => {
  for (const start of [0, 1]) {
    const raw = snapshot();
    raw.chapters[2].position = start;
    const copy = structuredClone(raw);
    const plan = read(raw);
    assert.deepEqual(ids(plan.chapters), ["c1", "c2", "c3", "c4"]);
    assert.deepEqual(plan.chapters.map(item => item.ordinal), [1, 2, 3, 4]);
    assert.deepEqual(plan.volumes[0].chapter_ids, ["c1", "c3"]);
    assert.deepEqual(raw, copy);
  }
});

test("拒绝重复卷、重复章节、跨卷重复归属和不存在的章节", () => {
  for (const change of [
    raw => raw.volumes[1].id = "river", raw => raw.volumes[1].title = "江上夜航",
    raw => raw.chapters[1].id = "c3", raw => raw.chapters[0].position = NaN,
    raw => raw.volumes[0].chapter_ids.push("c3"), raw => raw.volumes[1].chapter_ids.push("c1"),
    raw => raw.volumes[0].chapter_ids.push("foreign"), raw => raw.volumes[0].chapter_ids = null,
  ]) {
    const raw = snapshot();
    change(raw);
    assert.throws(() => read(raw));
  }
});

test("空目录、空卷和所有章节未分卷均合法", () => {
  const blank = read({ novel_id: "book", structure_revision: 1, chapters: [], volumes: [] });
  assert.deepEqual(volumePayload(blank, []), { structure_revision: 1, volumes: [] });
  const created = { ...newVolume([]), title: "  序幕  ", summary: " 前言\r\n " };
  assert.deepEqual(volumePayload(blank, [created]), {
    structure_revision: 1, volumes: [{ title: "序幕", summary: " 前言\r\n ", chapter_ids: [] }],
  });
  const plan = read(snapshot());
  assert.deepEqual(volumePayload(plan, []).volumes, []);
  assert.equal(plan.chapters.length, 4);
});

test("卷名和摘要按 Unicode 码点限长，去首尾空白后卷名唯一", () => {
  const plan = read(snapshot());
  const valid = { ...newVolume(plan.volumes), title: "🌙".repeat(100), summary: "水🌊".repeat(2000) };
  assert.equal(pointCount(valid.summary), 4000);
  assert.equal(volumeProblems([...plan.volumes, valid]).size, 0);
  for (const invalid of [{ title: " \n " }, { title: valid.title + "字" }, { title: "名\0称" }, { summary: "a\0b" }, { summary: valid.summary + "字" }]) {
    assert.throws(() => volumePayload(plan, [{ ...valid, ...invalid }]));
  }
  const duplicate = { ...valid, title: " 江上夜航　" };
  const issues = volumeProblems([...plan.volumes, duplicate]);
  assert.equal(issues.size, 2);
  assert.ok(issues.has(plan.volumes[0].key) && issues.has(valid.key));
  assert.throws(() => volumePayload(plan, [...plan.volumes, duplicate]));
});

test("允许最多 500 卷，新卷标识与已有编号隔离，删除后可继续创建", () => {
  const plan = read({ ...snapshot(), volumes: Array.from({ length: 500 }, (_, index) => volume("new:" + index, "卷" + index)) });
  assert.equal(volumePayload(plan, plan.volumes).volumes.length, 500);
  assert.throws(() => newVolume(plan.volumes));
  const draft = plan.volumes.slice(2);
  const first = { ...newVolume(draft), title: "前传" };
  const second = { ...newVolume([...draft, first]), title: "后记" };
  assert.notEqual(first.key, second.key);
  assert.equal(volumePayload(plan, [...draft, first, second]).volumes.length, 500);
  assert.throws(() => volumePayload(plan, [...plan.volumes, first]));
});

test("排序和删除只改变卷目录，不移动或删除章节，不污染基线", () => {
  const plan = read(snapshot());
  const copy = structuredClone(plan);
  const key = plan.volumes[0].key;
  const moved = moveVolume(plan.volumes, key, 2);
  assert.deepEqual(ids(moved), ["town", "last", "river"]);
  assert.equal(moveVolume(moved, key, -1), moved);
  assert.equal(moveVolume(moved, key, 3), moved);
  const deleted = removeVolume(moved, key);
  assert.deepEqual(ids(deleted), ["town", "last"]);
  assert.deepEqual(ids(filterChapters(plan.chapters, chapterOwners(deleted), "unassigned", null, new Set(), "")), ["c1", "c3", "c4"]);
  assert.deepEqual(plan, copy);
});

test("分配覆盖原归属，移出不删章节，顺序由全书而非勾选顺序决定", () => {
  const { volumes, chapters } = read(snapshot());
  const picked = new Set(["c4", "c1", "c2"]);
  const assigned = assignChapters(volumes, chapters, picked, volumes[1].key);
  assert.deepEqual(assigned.map(item => item.chapter_ids), [["c3"], ["c1", "c2", "c4"], []]);
  const released = assignChapters(assigned, chapters, new Set(["c3", "c2"]), null);
  assert.deepEqual(released.map(item => item.chapter_ids), [[], ["c1", "c4"], []]);
  assert.deepEqual(volumes[0].chapter_ids, ["c1", "c3"]);
  assert.deepEqual(ids(chapters), ["c1", "c2", "c3", "c4"]);
  assert.throws(() => assignChapters(volumes, chapters, new Set(["bad"]), null));
  assert.throws(() => assignChapters(volumes, chapters, picked, "foreign"));
});

test("检索支持章序、标题、当前卷、未分卷和已选范围，跨页选择互不覆盖", () => {
  const plan = read(snapshot());
  const owners = chapterOwners(plan.volumes);
  const selected = toggleChapters(new Set(["c4"]), plan.chapters.slice(0, 2), true);
  const next = toggleChapters(selected, plan.chapters.slice(1, 2), false);
  assert.deepEqual([...selected], ["c4", "c1", "c2"]);
  const search = (scope, query = "") => ids(filterChapters(plan.chapters, owners, scope, plan.volumes[0].key, next, query));
  assert.deepEqual(search("current"), ["c1", "c3"]);
  assert.deepEqual(search("current", "渡口"), []);
  assert.deepEqual(search("all", "第 2 章"), ["c2"]);
  assert.deepEqual(search("all", "渡口"), ["c2"]);
  assert.deepEqual(search("unassigned"), ["c4"]);
  assert.deepEqual(search("selected"), ["c1", "c4"]);
});

test("全量 PUT 白名单只含结构版本、卷及归属，保留旧 ID 且新卷不传 ID", () => {
  const base = read(snapshot());
  const retained = { ...base.volumes[0], title: "  船  ", chapter_ids: ["c3", "c1"], novel_id: "ignored", content: "ignored" };
  const added = { ...newVolume(base.volumes), title: "后记", chapter_ids: ["c2"], position: 0 };
  const payload = volumePayload(base, [retained, added]);
  assert.deepEqual(payload, { structure_revision: 7, volumes: [
    { id: "river", title: "船", summary: retained.summary, chapter_ids: ["c1", "c3"] },
    { title: "后记", summary: "", chapter_ids: ["c2"] },
  ] });
  assert.throws(() => volumePayload(base, [{ ...retained, id: "other" }]));
  assert.throws(() => volumePayload(base, [{ ...added, id: "river" }]));
  assert.throws(() => volumePayload(base, [retained, { ...added, chapter_ids: ["c1"] }]));
  assert.throws(() => volumePayload(base, [{ ...added, chapter_ids: ["foreign"] }]));
});

test("导航草稿判定覆盖排序、增删、摘要、改名和归属，撤销后恢复干净状态", () => {
  const base = read(snapshot());
  const { volumes } = base;
  assert.equal(volumesChanged(base, structuredClone(volumes)), false);
  for (const draft of [volumes.slice(1), [...volumes, newVolume(volumes)], moveVolume(volumes, volumes[0].key, 1),
    ...[{ title: "甲" }, { summary: "新摘要" }, { chapter_ids: [] }].map(change => [{ ...volumes[0], ...change }, ...volumes.slice(1)])]) {
    assert.ok(volumesChanged(base, draft));
  }
  const same = assignChapters(volumes, base.chapters, new Set(["c1"]), volumes[0].key);
  assert.equal(volumesChanged(base, same), false);
});

test("冲突合并按字段处理，沿用服务器新增卷、章节和最新章序，保留本地归属调整", () => {
  const base = read(snapshot());
  const draft = assignChapters(base.volumes, base.chapters, new Set(["c2"]), base.volumes[0].key);
  draft[0].title = "本地新卷名";
  const raw = snapshot("book", 9);
  raw.chapters[1].position = 2;
  raw.chapters.push(chapter("c5", 8, "远方"));
  raw.volumes = [raw.volumes[1], volume("river", "远端新卷名", ["c1", "c4", "c3"], "同步到本地的摘要"),
    volume("remote", "远端新增", ["c5"]), raw.volumes[2]];
  const latest = read(raw);
  const copy = structuredClone({ base, draft, latest });
  const merged = mergeVolumeDraft(base, draft, latest);
  assert.deepEqual(ids(merged), ["town", "river", "remote", "last"]);
  assert.equal(merged[1].title, "本地新卷名");
  assert.equal(merged[1].summary, "同步到本地的摘要");
  assert.deepEqual(merged.map(item => item.chapter_ids), [[], ["c1", "c4", "c2", "c3"], ["c5"], []]);
  assert.equal(volumePayload(latest, merged).structure_revision, 9);
  assert.deepEqual({ base, draft, latest }, copy);
});

test("冲突中已删除章节不复活，编辑过的已删除卷以新卷保留，不恢复本地删除的卷", () => {
  const base = read(snapshot());
  const draft = [{ ...base.volumes[1], summary: "本地摘要" }, base.volumes[0], { ...newVolume(base.volumes), title: "附录", chapter_ids: ["c4"] }];
  const raw = snapshot("book", 8);
  raw.chapters = raw.chapters.filter(item => item.id !== "c4");
  raw.volumes.splice(1, 1);
  const latest = read(raw);
  const merged = mergeVolumeDraft(base, draft, latest);
  assert.deepEqual(ids(merged), [undefined, "river", undefined]);
  assert.equal(merged[0].summary, "本地摘要");
  assert.deepEqual(merged[2].chapter_ids, []);
  assert.equal("id" in volumePayload(latest, merged).volumes[0], false);
  assert.throws(() => mergeVolumeDraft(base, draft, base));
  assert.throws(() => mergeVolumeDraft(base, draft, readVolumePlan(snapshot("else", 8), "else")));
});

test("本地只插入新卷时沿用新版卷序；本地调序时不丢失远端新增卷", () => {
  const base = read(snapshot());
  const draft = [...base.volumes, { ...newVolume(base.volumes), title: "附录" }];
  const raw = snapshot("book", 8);
  raw.volumes = [raw.volumes[1], volume("extra", "序曲"), raw.volumes[0], raw.volumes[2]];
  const latest = read(raw);
  const merge = local => volumePayload(latest, mergeVolumeDraft(base, local, latest)).volumes.map(item => item.title);
  assert.deepEqual(merge(draft), ["故城", "序曲", "江上夜航", "潮起", "附录"]);
  assert.deepEqual(merge(moveVolume(draft, draft[3].key, 1)), ["附录", "故城", "序曲", "江上夜航", "潮起"]);
  assert.deepEqual(merge(moveVolume(draft, draft[2].key, 0)), ["潮起", "序曲", "江上夜航", "故城", "附录"]);
});

test("服务器已接收新卷但回执中断时，核对不会重复创建同一卷", () => {
  const base = read(snapshot());
  const draft = [...base.volumes, { ...newVolume(base.volumes), title: " 附录 " }];
  const raw = snapshot("book", 8);
  raw.volumes.push(volume("server-id", "附录"));
  const latest = read(raw);
  assert.ok(matchesSavedPlan(latest, draft));
  assert.equal(mergeVolumeDraft(base, draft, latest), latest.volumes);
  assert.equal(matchesSavedPlan(latest, base.volumes), false);
  assert.equal(matchesSavedPlan(latest, [{ ...draft[0], id: "wrong" }, ...draft.slice(1)]), false);
});
