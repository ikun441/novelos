import assert from "node:assert/strict";
import { once } from "node:events";
import { createServer } from "node:http";
import { readSync, writeSync } from "node:fs";
import { createRequire } from "node:module";
import next from "next";

const desktop = { width: 1536, height: 1000 };

const title = "双门夜信";
const original = "林岚用铜钥匙打开南门。";
const suggested = "林岚请守卫从里面打开南门。";
const chapters = [
  ["第一章 接信", "林岚在夜里接到一封信。"],
  ["第二章 交还", "林岚将铜钥匙交还守卫。"],
  ["第三章 南门", original],
];

function role(scope, kind, name) {
  return scope.getByRole(kind, { name, exact: typeof name === "string" });
}

async function choose(page, label, option) {
  await role(page, "combobox", label).click();
  await role(page, "option", option).click();
}

async function submit(page, button, path, method = "POST") {
  const [response] = await Promise.all([
    page.waitForResponse(r => r.request().method() === method && new URL(r.url()).pathname.endsWith(path)),
    button.click(),
  ]);
  assert(response.ok(), method + " " + path + " returned " + response.status());
  return response.json();
}

async function read(page, path) {
  const response = await page.request.get("/api" + path, { maxRedirects: 0 });
  assert(response.ok(), "GET " + path + " returned " + response.status());
  return response.json();
}

async function navigate(page, name) {
  await role(role(page, "navigation", "主导航"), "radio", name).click();
}

async function openThird(page, text, bookTitle = title) {
  await role(page, "button", "打开《" + bookTitle + "》").click();
  await page.locator(".chapter-item").filter({ hasText: chapters[2][0] }).click();
  await role(page, "textbox", "小说正文").getByText(text, { exact: true }).waitFor();
}

async function writeBook(page) {
  await role(page.getByRole("main"), "button", "新建作品").click();
  await choose(page, "创作类型", "自定义题材…");
  await page.getByLabel("自定义创作类型").fill("城门推理");
  await page.getByLabel("作品名称").fill(title);
  await page.getByLabel("一句话简介").fill("信使要在天亮前穿过只有一把钥匙的双门城。");
  const book = await submit(page, role(page, "button", "创建作品"), "/novels");
  assert.equal(book.genre, "城门推理");
  const saved = [];
  const first = (await read(page, "/novels/" + book.id)).chapters[0];
  let chapterId = first.id;
  for (const [name, content] of chapters) {
    if (saved.length) {
      const chapter = await submit(page, role(page, "button", "新增章节"), "/chapters");
      chapterId = chapter.id;
      await page.getByLabel("章节标题").and(page.locator("input[value='" + chapter.title + "']")).waitFor();
    }
    await page.getByLabel("章节标题").fill(name);
    const editor = role(page, "textbox", "小说正文");
    await editor.click();
    await page.keyboard.insertText(content);
    const result = await submit(page, role(page, "button", "手动保存版本"), "/chapters/" + chapterId, "PATCH");
    assert.equal(result.title, name);
    assert.equal(result.content, content);
    saved.push(result);
  }
  await page.reload({ waitUntil: "domcontentloaded" });
  await openThird(page, original);
  await role(page, "button", "返回工作台 · " + title).click();
  console.log("PASS  UI custom genre, book, three chapters, save and reload");
  return { book, third: saved[2] };
}

async function characters(page, id) {
  await navigate(page, "人物工作台");
  await page.getByText(/还没有人物档案/).waitFor();
  for (const [name, bio] of [["林岚", "跨城送信的信使"], ["阿沉", "北门夜班守卫"]]) {
    await role(page, "button", "新增人物").click();
    await page.getByLabel("人物姓名").fill(name);
    await page.getByLabel("人物简介").fill(bio);
    const saved = await submit(page, role(page, "button", "保存档案"), "/entities");
    assert.equal(saved.name, name);
    await role(page, "heading", name).waitFor();
  }
  await role(page, "radio", "关系与认知").click();
  await role(page, "radio", "人物关系网络").waitFor();
  await role(page, "button", "建立关系").click();
  await page.getByLabel("关系类型").fill("委托");
  await page.getByLabel("阿沉的关系认知").fill("托付家书");
  const relation = await submit(page, role(page, "button", "保存关系"), "/character-relationships");
  const graph = page.locator(".character-relationship-graph");
  await graph.locator("line").waitFor({ state: "attached" });
  const friend = graph.getByTitle("林岚");
  const edge = graph.locator("line");
  assert.notEqual(await edge.evaluate(el => getComputedStyle(el).stroke), "none");
  await friend.click({ timeout: 4000 });
  assert.equal(await page.getByLabel("关系类型").inputValue(), "委托");
  await role(page.locator(".character-relationship-form"), "button", "取消").click();
  await role(page, "button", "编辑档案").click();
  await page.getByLabel("人物姓名").fill("沈默");
  await submit(page, role(page, "button", "保存档案"), "/entities/" + relation.left_character_id, "PUT");
  await role(page, "heading", "沈默").waitFor();
  await graph.getByTitle("沈默").waitFor();
  const network = await read(page, "/novels/" + id + "/character-relationships");
  assert.equal(network.length, 1);
  assert.deepEqual([network[0].left_name, network[0].right_name, network[0].relation_type], ["沈默", "林岚", "委托"]);
  console.log("PASS  UI character creation, relationship data and rename synchronization");
}

async function drawMap(page) {
  await navigate(page, "世界地图");
  await role(page, "heading", "这部作品还没有打开的地图").waitFor();
  await role(page.locator(".wm-heading"), "button", "新建地图").click();
  await page.getByLabel("地图标题").fill("双门城图");
  await role(page, "button", "区域").click();
  const canvas = role(page, "application", "世界地图画布");
  await canvas.scrollIntoViewIfNeeded();
  const box = await canvas.boundingBox();
  for (const [x, y] of [[0.35, 0.42], [0.63, 0.42], [0.5, 0.61]]) {
    await canvas.click({ position: { x: box.width * x, y: box.height * y } });
  }
  await role(page, "button", "完成绘制").click();
  await page.getByLabel("对象名称").fill("南门城区");
  const map = await submit(page, role(page, "button", "保存"), "/maps");
  assert.equal(map.name, "双门城图");
  const area = map.document.objects.find(item => item.name === "南门城区");
  assert.equal(area.kind, "polygon");
  assert.equal(area.points.length, 3);
  await page.locator(".wm-save-state").filter({ hasText: "已保存版本 " + map.revision }).waitFor();
  await navigate(page, "工作台");
  await navigate(page, "世界地图");
  await canvas.locator("polygon").first().waitFor();
  await role(page, "radio", /南门城区/).click();
  await page.getByLabel("对象名称").fill("南门码头");
  const edited = await submit(page, role(page, "button", "保存"), "/maps/" + map.id, "PUT");
  assert.equal(edited.revision, map.revision + 1);
  assert.equal(edited.document.objects.find(item => item.id === area.id).name, "南门码头");
  await page.locator(".wm-save-state").filter({ hasText: "已保存版本 " + edited.revision }).waitFor();
  console.log("PASS  UI map drawing, reopen and region edit");
}

async function plot(page, id) {
  await navigate(page, "剧情与时间线");
  await role(page, "button", "添加首个节点").waitFor();
  const nodes = page.locator("[data-plot-node]");
  for (const name of ["接下委托", "北门交接", "南门鼓声"]) {
    await role(page, "button", "添加节点").click();
    await page.getByLabel("节点名称").fill(name);
    await submit(page, role(page, "button", "保存节点"), "/plot-graph/node-operations");
    await nodes.filter({ hasText: name }).waitFor();
  }
  for (const target of ["北门交接", "南门鼓声"]) {
    await role(page, "button", "添加连线").click();
    await choose(page, "起点节点", "接下委托");
    await choose(page, "终点节点", target);
    await submit(page, role(page, "button", "保存连线"), "/plot-graph/edge-operations");
    await role(page, "button", "添加连线").waitFor();
  }
  const node = nodes.filter({ hasText: "南门鼓声" });
  await node.click();
  const nodeId = await node.getAttribute("data-plot-node");
  await role(page, "button", "编辑节点").click();
  await page.getByLabel("节点名称").fill("南门三声鼓");
  await submit(page, role(page, "button", "保存节点"), "/plot-nodes/" + nodeId, "PUT");
  await nodes.filter({ hasText: "南门三声鼓" }).waitFor();
  assert.equal(await page.locator(".plot-edge-line").count(), 2);
  const graph = await read(page, "/novels/" + id + "/plot-graph");
  assert.equal(graph.nodes.length, 3);
  assert.deepEqual(graph.edges.map(edge => edge.target_title).sort(), ["北门交接", "南门三声鼓"].sort());
  assert(graph.edges.every(edge => edge.source_title === "接下委托"));
  console.log("PASS  UI branching plot, two edges and node edit");
}

async function agents(page, id) {
  await navigate(page, "Agent 协作");
  await role(page, "radio", "团队工作室").click();
  const grants = {
    "章节内容": "read_chapters", "创建正文提案": "create_proposal", "人物基础信息": "read_characters",
    "人物档案与心理": "read_character_psychology", "世界观与地点": "read_world", "剧情图与人物出场": "read_story_graph",
  };
  const profiles = [
    ["连续性主编", "editor", ["章节内容"]],
    ["人物分析", "character", ["人物基础信息", "人物档案与心理"]],
    ["世界构建", "world", ["世界观与地点"]],
    ["剧情架构", "planner", ["剧情图与人物出场"]],
    ["修订执笔", "writer", ["章节内容", "创建正文提案"]],
  ];
  for (const [name, key, permissions] of profiles) {
    await role(page, "button", "新增 Agent").click();
    await role(page, "textbox", "名称").fill(name);
    await role(page, "textbox", "角色标识").fill(key);
    await role(page, "textbox", "系统指令").fill("按" + name + "职责处理双门夜信，使用离线验收样例。");
    await role(page, "textbox", "模型覆盖（可留空）").fill("offline-" + key);
    for (const permission of permissions) {
      await page.locator(".agent-capability-option").filter({ has: page.getByText(permission, { exact: true }) }).getByRole("checkbox").check();
    }
    const saved = await submit(page, role(page, "button", "保存配置"), "/agent-studio/agents");
    assert.equal(saved.novel_id, id);
    assert.equal(saved.name, name);
    assert.equal(saved.role, key);
    assert.deepEqual(saved.capabilities.sort(), permissions.map(label => grants[label]).sort());
    await role(page, "heading", name).waitFor();
  }
  await role(page, "radio", "团队管理").click();
  await role(page, "button", "新建团队").click();
  await page.getByLabel("团队名称").fill("夜信修订组");
  await choose(page, "添加团队成员", /连续性主编/);
  await choose(page, "添加团队成员", /修订执笔/);
  await choose(page, "负责人", /连续性主编/);
  await page.locator("summary").filter({ hasText: "修订执笔的" }).click();
  await role(page, "checkbox", /连续性主编/).check();
  const team = await submit(page, role(page, "button", "创建团队"), "/agent-studio/teams");
  assert.equal(team.novel_id, id);
  assert.deepEqual(team.members[1].depends_on, [team.members[0].profile_id]);
  await role(page, "heading", "夜信修订组").waitFor();
  console.log("PASS  UI five Agent profiles, scoped capabilities and two-member team with dependency");
}

async function review(page, book, third) {
  await role(page, "radio", "协作运行").click();
  await page.getByLabel("协作目标").fill("核查第二章与第三章的铜钥匙去向，主编复核后由执笔提交修订稿。");
  await choose(page, "选择 Agent 团队", /夜信修订组/);
  await role(page, "radio", /手动选择/).check();
  const list = page.locator('[aria-label="选择章节"]');
  for (const [i, [name]] of chapters.entries()) {
    await list.locator("label").filter({ hasText: name }).getByRole("checkbox").setChecked(i > 0);
  }
  await choose(page, "提案类型与档案", /章节正文 · 修订执笔/);
  await choose(page, "提案目标章节", /第三章 南门/);
  await role(page, "checkbox", /本轮仅允许「修订执笔」/).check();
  const history = "/chapters/" + third.id + "/history";
  const before = await read(page, history);
  assert.equal(before[0].content, original);
  assert.equal(before[0].revision, third.revision);
  const receipt = await submit(page, role(page, "button", "启动协作"), "/runs");
  assert.equal(receipt.agent_tool.chapter_id, third.id);
  await role(page, "button", "审阅提案").click({ timeout: 20000 });
  const run = await read(page, "/runs/" + receipt.id);
  assert.equal(run.status, "completed");
  assert.equal(run.agent_tool.status, "created");
  const proposalId = run.agent_tool.proposal_id;
  await role(page, "heading", "修正南门开锁方式").waitFor();
  await role(page, "button", "保留原文").waitFor();
  await role(page, "radio", "全文对照").click();
  assert.equal(await role(page, "region", "原文").innerText(), original);
  assert.equal(await role(page, "region", "建议").innerText(), suggested);
  assert.deepEqual(await read(page, history), before);
  assert.equal((await read(page, "/novels/" + book.id)).chapters[2].content, original);
  await page.getByPlaceholder("记录审批依据或希望 Agent 复核的问题…").fill("保留第二章交还铜钥匙的事实。");
  const approval = await submit(page, role(page, "button", "批准并生成新版本"), "/proposals/" + proposalId + "/decision");
  assert.equal(approval.status, "approved");
  assert.equal(approval.accepted_content, suggested);
  const approved = await read(page, history);
  assert.deepEqual(approved.slice(1), before);
  assert.equal(approved[0].revision, third.revision + 1);
  assert.equal(approved[0].source, "agent");
  assert.equal(approved[0].content, suggested);
  console.log("PASS  UI offline review, proposal consent, before/after comparison and approval");

  await page.reload({ waitUntil: "domcontentloaded" });
  await openThird(page, suggested);
  await role(page, "button", "版本历史").click();
  const dialog = role(page, "dialog", "版本历史");
  await dialog.getByText("v" + approved[0].revision + " · Agent · " + third.title).waitFor();
  await dialog.getByText("v" + third.revision + " · 手动保存 · " + third.title).click();
  await role(dialog, "button", "与当前版本对比").click();
  for (const value of [original, suggested]) {
    await dialog.locator(".version-diff").getByText(value, { exact: true }).waitFor();
  }
  const restored = await submit(page, role(dialog, "button", "恢复为新版本"), "/versions/" + before[0].id + "/restore");
  assert.equal(restored.revision, third.revision + 2);
  assert.equal(restored.content, original);
  await dialog.getByText("v" + restored.revision + " · 恢复 · " + third.title).waitFor();
  const after = await read(page, history);
  assert.deepEqual(after.slice(1), approved);
  assert.equal(after[0].source, "restore");
  assert.equal(after[0].content, original);
  const audit = await read(page, "/audit-events?novel_id=" + book.id + "&limit=200");
  for (const [action, target] of [
    ["run.completed", run.id], ["proposal.created", proposalId], ["proposal.approve", proposalId],
    ["proposal.applied", third.id], ["chapter.restored", third.id],
  ]) {
    assert.equal(audit.filter(event => event.action === action && event.target_id === target).length, 1, action);
  }
  await role(dialog, "button", "关闭版本历史").click();
  await role(page, "textbox", "小说正文").getByText(original, { exact: true }).waitFor();
  await role(page, "button", "返回工作台 · " + title).click();
  console.log("PASS  UI version comparison, restore, retained history and read-only audit verification");
}

async function blueprint(page, book) {
  await navigate(page, "整书蓝图");
  await page.getByPlaceholder("为这份规划命名").fill("双门夜信框架");
  await page.getByLabel(/核心创意/).fill(book.description);
  const assignments = ["连续性主编", "世界构建", "人物分析", "剧情架构", "剧情架构", "连续性主编"];
  for (const [i, name] of assignments.entries()) {
    await choose(page, new RegExp("^" + (i + 1) + " · "), name + " · 本书");
  }
  const draft = await submit(page, role(page, "button", "创建蓝图草稿"), "/blueprints");
  assert.equal(draft.novel_id, book.id);
  await role(page, "button", "生成全部阶段").click();
  await submit(page, role(page, "button", "确认生成"), "/generate");
  await page.locator(".bp-state[data-tone=completed]").filter({ hasText: "已完成" }).waitFor({ timeout: 20000 });
  await role(page, "radio", /^作者确认/).click();
  const rows = page.locator(".bp-review-row p");
  assert.equal(await rows.count(), 6);
  assert.match(await rows.nth(2).innerText(), /荣格八维.*大五人格/s);
  await role(page, "button", "接受全部可审阅模块").click();
  const accepted = await submit(page, role(page, "button", "全部接受"), "/accept-all");
  assert.equal(accepted.published, null);
  await role(page, "button", "全选可发布").click();
  await role(page, "button", "发布为正式框架").click();
  const published = await submit(page, role(page, "button", "确认发布"), "/publish");
  assert.equal(Object.keys(published.published.modules).length, 6);
  await page.locator("summary").filter({ hasText: "逐项建档" }).click();
  const choices = role(page, "group", "选择要新增的条目");
  for (const batch of [
    ["南门", "守夜人", "送达家书", "失踪的信使", "提前的鼓声", "交还铜钥匙", "抵达南门", "钥匙缺口"],
    ["城防图", "双门之夜"],
  ]) {
    for (const name of batch) {
      await choices.locator("label").filter({ has: page.getByText(name, { exact: true }) }).getByRole("checkbox").check();
    }
    await role(page, "button", "为所选项建档").click();
    const result = await submit(page, role(page, "button", "确认建档"), "/adoption");
    assert.deepEqual(result.created.map(item => item.name).sort(), batch.sort());
  }
  const base = "/novels/" + book.id;
  const nightWatch = (await read(page, base)).entities.find(entity => entity.name === "守夜人");
  assert.equal(nightWatch.jung.notes, "留意 Si");
  assert.equal(nightWatch.ocean.notes, "尽责性偏高，待核实");
  const [timeline] = await read(page, base + "/timelines");
  assert.equal(timeline.name, "双门之夜");
  assert.deepEqual(timeline.events.map(e => e.title), ["交还铜钥匙", "抵达南门"]);
  assert.equal((await read(page, base + "/foreshadowing"))[0].title, "钥匙缺口");
  console.log("PASS  UI six-stage offline blueprint, review, publish and adoption of ten entries");
}

async function snapshot(page, id) {
  const path = "/novels/" + id;
  const novel = await read(page, path);
  const history = await read(page, "/chapters/" + novel.chapters[2].id + "/history");
  const relations = await read(page, path + "/character-relationships");
  const graph = await read(page, path + "/plot-graph");
  const maps = [];
  for (const item of await read(page, path + "/maps")) {
    const map = await read(page, "/maps/" + item.id);
    maps.push([map.name, map.revision, map.document.objects.map(obj => [obj.kind, obj.name, obj.points, obj.x, obj.y])]);
  }
  const [plan] = await read(page, path + "/blueprints");
  return {
    title: novel.title, genre: novel.genre, description: novel.description,
    chapters: novel.chapters.map(c => [c.title, c.content]),
    thirdHistory: history.map(h => [h.revision, h.source, h.content]),
    entities: novel.entities.map(e => [e.name, e.kind, e.content, e.jung?.notes, e.ocean?.notes]).sort(),
    relationships: relations.map(r => [r.left_name, r.right_name, r.relation_type, r.left_perception]),
    maps: maps.sort(),
    lines: (await read(page, path + "/plot-lines")).map(l => [l.name, l.kind]).sort(),
    nodes: graph.nodes.map(n => n.title).sort(),
    edges: graph.edges.map(e => [e.source_title, e.target_title, e.kind]).sort(),
    timelines: (await read(page, path + "/timelines")).map(t => [t.name, t.events.map(e => e.title)]),
    clues: (await read(page, path + "/foreshadowing")).map(c => c.title),
    published: plan.published.modules,
  };
}

async function restoreBackup(page, { buffer, expected, id, format }) {
  await page.goto("/", { waitUntil: "domcontentloaded" });
  await role(page, "heading", "最近作品").waitFor();
  assert.deepEqual((await read(page, "/bootstrap")).novels, []);
  await role(page, "button", "工作区设置").click();
  await role(page, "radio", "备份").click();
  await page.getByLabel("选择要导入的作品文件").setInputFiles({
    name: title + "." + format, mimeType: "application/" + format, buffer,
  });
  await page.locator(".backup-preview").getByText(title, { exact: true }).waitFor();
  await page.locator(".backup-preview").getByText(/5 份本书 Agent 档案.*1 个团队/).waitFor();
  const [receipt] = await Promise.all([
    page.waitForResponse(r => r.request().method() === "POST" && new URL(r.url()).pathname === "/api/backups/restore"),
    role(page, "button", "确认恢复为新副本").click(),
  ]);
  assert.equal(receipt.status(), 201);
  await page.locator(".backup-preview").waitFor({ state: "detached" });
  const { novels } = await read(page, "/bootstrap");
  assert.equal(novels.length, 1);
  const [copy] = novels;
  assert.notEqual(copy.id, id);
  assert.equal(copy.title, title + "（恢复副本）");
  const imported = await read(page, "/agent-studio/agents?novel_id=" + copy.id);
  assert.equal(imported.length, 5);
  assert(imported.every(profile => !profile.enabled && !profile.capabilities.length && !profile.provider_id));
  const [team] = await read(page, "/agent-studio/teams?novel_id=" + copy.id);
  assert.deepEqual(team.members[1].depends_on, [team.members[0].profile_id]);
  assert(team.members.every(member => imported.some(profile => profile.id === member.profile_id)));
  assert.deepEqual(await snapshot(page, copy.id), { ...expected, title: copy.title });
  await page.reload({ waitUntil: "domcontentloaded" });
  await openThird(page, original, copy.title);
  console.log("PASS  UI " + format + " export, preview, fresh-database restore, disabled agents and content checks");
}

async function journey(page) {
  await page.goto("/", { waitUntil: "domcontentloaded", timeout: 90000 });
  await role(page, "heading", "最近作品").waitFor({ timeout: 30000 });
  assert.deepEqual((await read(page, "/bootstrap")).novels, []);
  const { book, third } = await writeBook(page);
  await characters(page, book.id);
  await drawMap(page);
  await plot(page, book.id);
  await agents(page, book.id);
  await blueprint(page, book);
  await navigate(page, "Agent 协作");
  await review(page, book, third);
  const expected = await snapshot(page, book.id);
  assert.deepEqual(expected.chapters, chapters);
  assert.equal(expected.maps.length, 2);
  assert.equal(expected.lines.length, 3);
  assert.deepEqual(expected.relationships, [["沈默", "林岚", "委托", "托付家书"]]);
  await role(page, "button", "工作区设置").click();
  await role(page, "radio", "备份").click();
  const packages = [];
  for (const format of ["json", "zip"]) {
    if (format === "zip") await choose(page, "文件格式", "ZIP 作品包");
    const [download] = await Promise.all([
      page.waitForEvent("download"), role(page, "button", "下载文件").click(),
    ]);
    assert.equal(download.suggestedFilename(), title + "." + format);
    const stream = await download.createReadStream();
    const buffer = Buffer.concat(await stream.toArray());
    if (format === "json") assert.equal(JSON.parse(buffer).chapters.length, 3);
    packages.push({ format, buffer, expected, id: book.id });
  }
  return packages;
}

function configure(control, operation) {
  writeSync(control, operation);
  const ack = Buffer.alloc(1);
  assert.equal(readSync(control, ack), 1);
  assert.equal(ack.toString(), "Y");
}

async function accountJourney(page, control) {
  const login = async (username, password) => {
    await role(page, "heading", "登录本机工作区").waitFor();
    await page.getByLabel("账号", { exact: true }).fill(username);
    await page.getByLabel("密码", { exact: true }).fill(password);
    const result = await submit(page, role(page, "button", "登录"), "/auth/login");
    assert.equal(result.user.username, username);
    assert.equal(result.enabled, true);
  };
  configure(control, "A");
  await page.goto("/", { waitUntil: "domcontentloaded" });
  await login("离线作者", "fictional owner for desktop");
  await role(page, "heading", "最近作品").waitFor();
  await page.reload({ waitUntil: "domcontentloaded" });
  await role(page.getByRole("main"), "button", "新建作品").click();
  await page.getByLabel("作品名称").fill("仅作者可见");
  const book = await submit(page, role(page, "button", "创建作品"), "/novels");
  await role(page, "button", "返回工作台 · " + book.title).click();
  await role(page, "button", "退出登录").click();
  await submit(page, role(page, "button", "确认退出"), "/auth/logout");
  assert.equal((await page.request.get("/api/bootstrap")).status(), 401);
  await login("离线读者", "fictional reader for desktop");
  const library = role(page, "navigation", "授权作品与章节");
  await role(library, "button", chapters[2][0]).click();
  await page.getByRole("article").getByText(original, { exact: true }).waitFor();
  assert.equal(await library.getByRole("heading").count(), 1);
  assert.equal(await page.getByText(book.title, { exact: true }).count(), 0);
  assert.equal((await page.request.get("/api/bootstrap")).status(), 403);
  configure(control, "X");
  await page.reload({ waitUntil: "domcontentloaded" });
  await login("离线读者", "fictional reader for desktop");
  await page.getByText(/还没有可阅读的作品/).waitFor();
  assert.equal(await library.getByRole("heading").count(), 0);
  console.log("PASS  Owner login, refresh, write, logout, reader isolation and revocation");
}

async function checkBrowser(origin, chromium, control) {
  const browser = await chromium.launch({
    headless: true, args: ["--no-proxy-server", "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"],
  });
  const errors = [];
  async function openPage() {
    const context = await browser.newContext({
      baseURL: origin, viewport: desktop, locale: "zh-CN", serviceWorkers: "block",
    });
    await context.route("**/*", route => {
      if (new URL(route.request().url()).origin === origin) return route.continue();
      errors.push("Blocked non-local request");
      return route.abort();
    });
    await context.routeWebSocket("**/*", socket => {
      if (new URL(socket.url()).origin === origin.replace("http:", "ws:")) socket.connectToServer();
      else {
        errors.push("Blocked non-local WebSocket");
        return socket.close();
      }
    });
    const page = await context.newPage();
    page.on("dialog", async dialog => {
      errors.push("Unexpected dialog: " + dialog.message().slice(0, 200));
      await dialog.dismiss();
    });
    page.setDefaultTimeout(30000);
    page.on("pageerror", error => errors.push("pageerror: " + error.message));
    page.on("crash", () => errors.push("Renderer crashed"));
    page.on("console", msg => {
      if (msg.type() === "error") errors.push("console: " + msg.text().slice(0, 400));
    });
    page.on("response", response => {
      if (response.status() >= 400) errors.push(response.status() + " " + new URL(response.url()).pathname);
    });
    page.on("requestfailed", request => {
      const error = request.failure()?.errorText;
      if (error !== "net::ERR_ABORTED") errors.push(error + " " + new URL(request.url()).pathname);
    });
    return page;
  }
  try {
    const author = await openPage();
    const packages = await journey(author);
    await author.context().close();
    for (const backup of packages) {
      configure(control, "R");
      const reader = await openPage();
      await restoreBackup(reader, backup);
      await reader.context().close();
    }
    const account = await openPage();
    await accountJourney(account, control);
    await account.context().close();
    if (!errors.length) console.log("PASS  No Chromium page, console or HTTP errors");
    if (errors.length) throw new Error("Desktop acceptance failures:\n" + errors.join("\n"));
    console.log("PASS  Desktop browser acceptance");
  } finally {
    await browser.close();
  }
}

async function main() {
  const [fd, port, library, control] = process.argv.slice(2);
  assert(Number(fd) >= 3 && Number.isInteger(Number(fd)), "Use browser-acceptance.py");
  const server = createServer();
  server.listen({ fd: Number(fd) });
  await once(server, "listening");
  const address = server.address();
  assert.equal(address.address, "127.0.0.1");
  assert.equal(address.port, Number(port));
  const origin = "http://127.0.0.1:" + port;
  const local = new Set([origin, process.env.NOVELOS_API_URL]);
  const fetchLocal = globalThis.fetch;
  globalThis.fetch = async (input, init) => {
    const url = new URL(input instanceof Request ? input.url : input);
    if (!local.has(url.origin)) throw new Error("Non-local fetch disabled for acceptance");
    return fetchLocal(input, { ...init, redirect: "error" });
  };
  const app = next({ dev: process.env.NODE_ENV === "development", hostname: address.address,
    port: address.port, httpServer: server });
  try {
    await app.prepare();
    server.on("request", app.getRequestHandler());
    const { chromium } = createRequire(import.meta.url)(library);
    await checkBrowser(origin, chromium, Number(control));
  } finally {
    server.close();
    server.closeAllConnections();
    await app.close();
  }
}

main().then(() => process.exit(0), error => {
  console.error(error);
  process.exit(1);
});
