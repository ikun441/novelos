import json
import os
import tempfile
import time
import unittest
from contextlib import ExitStack
from difflib import unified_diff
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from backend import main
from backend.test_project_journey import package_ids


IDEA = "林岚必须在天亮前穿过只有一把钥匙的双门城。"
REQUIREMENTS = "分三章推进，交代钥匙的唯一性和去向。"
MEMBERSHIPS = {
    "接下委托": ["双门送信", "守卫的信"], "交还钥匙": ["双门送信"],
    "听见鼓声": ["南门的鼓"], "叩响南门": ["双门送信", "南门的鼓"],
}
ROUTES = [
    ("接下委托", "交还钥匙", "条件", "守卫索回钥匙"), ("接下委托", "听见鼓声", "平行", ""),
    ("交还钥匙", "叩响南门", "普通", ""), ("听见鼓声", "叩响南门", "普通", ""),
]
BLUEPRINT = {
    "concept": ("editor", "双门城的唯一钥匙不能同时出现在两座城门。"),
    "world": (
        "world", "## 地点｜南门\n南门可由守卫从内侧开启，外侧需要青铜钥匙。\n"
        "## 地图｜双门城\n区域：南城\n地点：南门岗｜守城｜绑定地点：南门",
    ),
    "characters": (
        "character", "## 小岚\n职业：信使\n恐惧：辜负守卫的信任\n荣格八维：建议关注 Si\n大五人格：尽责性偏高，待作者核实\n"
        "## 沈默\n职业：守卫\n## 人物关系｜委托\n人物甲：小岚\n人物乙：沈默\n甲方认知：可以托付家书\n乙方认知：来意仍有疑点\n关系强度：72",
    ),
    "plot": (
        "planner", "## 主线｜双门送信\n信使在北门交还钥匙，随后赶到南门。\n## 支线｜守卫的信\n信里藏着另一个秘密。\n"
        "## 支线｜南门的鼓\n鼓声比约定的时辰早了一刻。\n"
        "## 剧情节点｜接下委托\n节点类型：开端\n等级：B\n说明：信使接到家书。\n剧情线：双门送信、守卫的信\n"
        "## 剧情节点｜交还钥匙\n节点类型：转折\n等级：A\n说明：北门守卫收下钥匙。\n剧情线：双门送信\n"
        "## 剧情节点｜听见鼓声\n节点类型：线索\n等级：C\n说明：南门的鼓声提前。\n剧情线：南门的鼓\n"
        "## 剧情节点｜叩响南门\n节点类型：高潮\n等级：S\n说明：必须取得守卫信任。\n剧情线：双门送信、南门的鼓\n"
        "## 剧情连线｜条件\n起点：接下委托\n终点：交还钥匙\n条件说明：守卫索回钥匙\n"
        "## 剧情连线｜平行\n起点：接下委托\n终点：听见鼓声\n"
        "## 剧情连线｜普通\n起点：交还钥匙\n终点：叩响南门\n"
        "## 剧情连线｜普通\n起点：听见鼓声\n终点：叩响南门\n"
        "## 故事事件｜北门交接\n世界时间：三更\n顺序：2\n说明：信使将钥匙交还北门守卫。\n人物：小岚\n"
        "叙事时间：第二章\n叙事顺序：2\n作者时间：初稿\n"
        "## 故事事件｜抵达南门\n世界时间：四更\n顺序：3\n说明：信使赶到南门。\n人物：小岚\n地点：南门\n"
        "叙事时间：第三章\n叙事顺序：3\n作者时间：初稿\n"
        "## 时间线｜双门之夜\n类型：全局\n事件：北门交接、抵达南门\n"
        "## 时间线｜信使行程\n类型：人物\n范围：小岚\n事件：北门交接、抵达南门\n"
        "## 伏笔｜钥匙上的缺口\n描述：钥匙缺了半齿。\n表层含义：年久磨损\n真实含义：失踪守卫的识别印记\n重要程度：5\n"
        "关联人物：小岚\n关联事件：北门交接\n关联时间线：信使行程\n埋设章节：第二章 交钥匙\n计划回收章节：第三章 南门",
    ),
    "chapters": (
        "planner", "## 分卷｜双门夜信\n摘要：送信人与失踪的守卫。\n"
        "## 章节｜第一章 · 故事的开始\n所属卷：双门夜信\n摘要：接下委托。\n"
        "## 章节｜第二章 交钥匙\n所属卷：双门夜信\n摘要：小岚在北门交还钥匙。\n"
        "## 章节｜第三章 南门\n所属卷：双门夜信\n摘要：信使赶到南门，听见鼓声。\n"
        "## 章节分配｜第二章 交钥匙\n剧情节点：交还钥匙\n人物出场：小岚、沈默\n故事事件：北门交接\n"
        "## 章节分配｜第三章 南门\n剧情节点：听见鼓声、叩响南门\n人物出场：小岚\n故事事件：抵达南门",
    ),
    "review": ("editor", "建议复核第三章开门方式。"),
}
PRIVATE = "林岚暗中替守卫保管家书。"
OTHER_BOOK = "外书专属的星河灯塔"
FIRST = "信封背面有一枚未选入审查的旧邮戳。"
SECOND = "林岚把唯一的青铜钥匙交还北门守卫。"
ORIGINAL = "城头响起三声鼓。\n\n林岚用青铜钥匙打开南门。\n天还没亮。"
SUGGESTED = "城头响起三声鼓。\n\n林岚请守卫从内侧打开南门。\n天还没亮。"
AUTHOR_EDIT = "雨落在石阶上。\n" + ORIGINAL
REANALYSED = "雨落在石阶上。\n" + SUGGESTED
REVIEW = "第二章已交还唯一钥匙，第三章不能再持钥开门，应请守卫从内侧开门。"
PROMPT = "审查第三章与上一章的道具连续性，主编指出矛盾，执笔仅输出修正后的第三章全文。"
APPROVAL = "接受守卫开门，保留北门交接。"
AGENTS = {
    "character": ("人物分析", ["read_characters", "read_character_psychology"], []),
    "world": ("世界观", ["read_world"], []),
    "planner": ("剧情规划", ["read_story_graph"], []),
    "editor": ("连续性主编", ["read_chapters", "read_world", "read_story_graph"], ["character", "world", "planner"]),
    "writer": ("执笔", ["read_project", "read_chapters", "read_characters", "read_world", "read_story_graph",
                      "read_world_map", "create_proposal"], ["editor"]),
}
OUTPUTS = {
    "character": "人物私密动机：" + PRIVATE,
    "world": "南门内侧开闩不需要钥匙。",
    "planner": "北门交接发生在抵达南门之前。",
    "editor": REVIEW,
    "writer": SUGGESTED,
}
PROVIDER_URL = "https://journey.invalid/v1"


class AgentJourneyTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.root = root
        database = root / "agent-journey.sqlite3"
        stack.enter_context(patch.dict(os.environ, {
            "NOVELOS_DATABASE": str(database), "OPENAI_API_KEY": "", "OPENAI_BASE_URL": "",
            "OPENAI_MODEL": "", "OPENAI_API_FORMAT": "",
        }))
        stack.enter_context(patch.object(main, "DATABASE", database))
        stack.enter_context(patch.object(main, "NOVELS", ()))
        stack.enter_context(patch.object(main, "NOTES", ()))
        stack.enter_context(patch.object(main, "WORKERS", set()))
        stack.enter_context(patch.object(main, "REPORT_WORKERS", {}))
        stack.enter_context(patch("backend.app.core.secrets.LOCAL_ENV_FILE", root / "unused"))
        self.provider_reference: str | None = None
        stack.enter_context(patch.object(main.SECRET_STORE, "get_for_reference", side_effect=self.lookup))
        for owner, method in (
            (main.SECRET_STORE, "set_for_reference"), (main.SECRET_STORE, "delete_for_reference"),
            (httpx.HTTPTransport, "handle_request"),
        ):
            guard = stack.enter_context(patch.object(owner, method, side_effect=AssertionError(method)))
            stack.callback(guard.assert_not_called)
        self.calls: list[dict] = []
        transport = httpx.MockTransport(self.respond)
        stack.enter_context(patch.object(httpx.AsyncHTTPTransport, "handle_async_request", new=transport.handle_async_request))
        self.lifespan = stack.enter_context(ExitStack())
        self.client = self.lifespan.enter_context(TestClient(main.app))
        novel = self.create("/novels", title="双门夜信", description=IDEA, genre="城门推理")
        self.novel_id = novel["id"]
        self.book = "/novels/" + self.novel_id
        self.other = self.create("/novels", title=OTHER_BOOK)
        self.other_book = "/novels/" + self.other["id"]
        self.other_before = self.get(self.other_book)
        self.create_team()

    def lookup(self, reference):
        return "in-memory-placeholder" if self.provider_reference and reference == self.provider_reference else ""

    def respond(self, request: httpx.Request) -> httpx.Response:
        if request.method != "POST" or str(request.url) != PROVIDER_URL + "/responses":
            raise AssertionError("未预期的模型请求")
        payload = json.loads(request.content)
        self.calls.append(payload)
        prompt = payload["input"][0]["content"]
        if prompt.startswith("阶段："):
            stage = prompt.removeprefix("阶段：").split("。", 1)[0]
            output = BLUEPRINT[stage][1]
        elif "previous_suggestion" in prompt:
            output = REANALYSED
        elif payload["model"] == "mock-writer" and "tool_target" in prompt:
            material = json.loads(prompt.split("参考材料：", 1)[1])
            reference, = material["tool_target"]["quote_chapters"]
            chapter = next(item["content"] for item in material["selected_sources"]
                           if item["type"] == "chapter" and item["id"] == reference["chapter_id"])
            review, = material["previous_agents"]
            output = json.dumps({
                "tool": "create_proposal", "title": "修正南门开锁方式", "reason": review["output"],
                "suggested_content": SUGGESTED,
                "chapter_quotes": [{"chapter_id": chapter["id"], "excerpt": chapter["content"]}],
            }, ensure_ascii=False)
        else:
            output = OUTPUTS[payload["model"].removeprefix("mock-")]
        return httpx.Response(200, json={"output_text": output})

    def request(self, method, path, expected=200, **options):
        response = self.client.request(method, "/api" + path, **options)
        if response.status_code != expected:
            self.fail(f"{method} {path}: expected {expected}, got {response.status_code}: {response.text[:500]}")
        return response.json()

    def get(self, path, **params):
        return self.request("GET", path, params=params)

    def create(self, path, **payload):
        return self.request("POST", path, 201, json=payload)

    def assert_fields(self, record, **expected):
        self.assertEqual({key: record[key] for key in expected}, expected)

    def wait_completed(self, path, *, blueprint=False):
        deadline = time.monotonic() + 15
        while True:
            result = self.get(path)
            run = result["run"] if blueprint else result
            if run["status"] not in ("queued", "running"):
                self.assertEqual(run["status"], "completed", run)
                return result
            if time.monotonic() >= deadline:
                self.fail(f"任务未结束：{path} {run['status']}")
            time.sleep(0.01)

    def create_team(self):
        provider = self.create("/agent-studio/providers", name="本地 Mock Provider", base_url=PROVIDER_URL,
                               model="mock-default", api_format="responses", streaming=False)
        self.assertFalse(provider["has_api_key"])
        self.provider_reference = "agent-provider-" + provider["id"]
        self.assertTrue(self.get("/agent-studio/providers/" + provider["id"])["has_api_key"])
        self.profiles = {}
        members = []
        for role, (name, capabilities, dependencies) in AGENTS.items():
            profile = self.create("/agent-studio/agents", novel_id=self.novel_id, provider_id=provider["id"],
                                  name=name, role=role, model="mock-" + role, system_prompt=f"按{name}职责核对材料。",
                                  capabilities=capabilities)
            self.assertCountEqual(profile["capabilities"], capabilities)
            self.profiles[role] = profile
            members.append({"profile_id": profile["id"], "responsibility": f"{name}核查双门夜信",
                            "depends_on": [self.profiles[parent]["id"] for parent in dependencies]})
        self.team = self.create("/agent-studio/teams", novel_id=self.novel_id, name="夜信审稿组",
                                members=members[-2:] + members[:-2],
                                leader_profile_id=self.profiles["editor"]["id"])
        self.assertEqual(self.get("/agent-studio/teams", novel_id=self.novel_id), [self.team])
        self.assertEqual(self.get("/agent-studio/teams", novel_id=self.other["id"]), [])

    def materials(self, payload, role):
        self.assert_fields(payload, model="mock-" + role, stream=False, store=False)
        self.assertIn(self.profiles[role]["system_prompt"], payload["instructions"])
        message, = payload["input"]
        self.assertEqual(message["role"], "user")
        self.assertNotIn(OTHER_BOOK, message["content"])
        return json.loads(message["content"].split("参考材料：", 1)[1])

    def review_blueprint(self):
        before = self.get(self.book)
        self.assertEqual(len(before["chapters"]), 1)
        self.assertEqual(before["entities"], [])
        profiles = {stage: self.profiles[assignment[0]]["id"] for stage, assignment in BLUEPRINT.items()}
        base = self.book + "/blueprints"
        draft = self.create(base, name="夜信全书框架", idea=IDEA, requirements=REQUIREMENTS, profiles=profiles)
        path = base + "/" + draft["id"]
        start = {"revision": draft["revision"], "confirm_run": True}
        self.request("POST", path + "/generate", 422, json=start | {"confirm_run": False})
        self.assertEqual(self.calls, [])
        queued = self.request("POST", path + "/generate", 202, json=start)
        self.assertEqual(queued["run"]["status"], "queued")
        generated = self.wait_completed(path, blueprint=True)
        self.assert_fields(generated["run"], id=queued["run"]["id"], in_flight=False, stage=None)
        self.assertIsNone(generated["published"])
        previous: dict[str, str] = {}
        for call, (stage, (role, output)) in zip(self.calls, BLUEPRINT.items(), strict=True):
            materials = self.materials(call, role)
            self.assertTrue(call["input"][0]["content"].startswith(f"阶段：{stage}。"))
            self.assert_fields(materials["作者输入"], 核心创意=IDEA, 创作要求=REQUIREMENTS)
            self.assertEqual(materials["上游草稿"], previous)
            self.assert_fields(generated["modules"][stage], content=output, decision="pending", stale=False)
            previous[stage] = output
        publish = {"stages": list(BLUEPRINT), "confirm_publish": True}
        self.request("POST", path + "/publish", 409, json=publish | {"revision": generated["revision"]})
        previous["review"] = "作者修订：保留北门交接，南门改由守卫开门。"
        edited = self.request("PUT", path + "/modules/review", json={
            "revision": generated["revision"], "content": previous["review"], "decision": "accepted",
        })
        accepted = self.request("POST", path + "/accept-all", json={"revision": edited["revision"]})
        self.assertTrue(all(module["decision"] == "accepted" for module in accepted["modules"].values()))
        publish["revision"] = accepted["revision"]
        self.request("POST", path + "/publish", 422, json=publish | {"confirm_publish": False})
        published = self.request("POST", path + "/publish", json=publish)
        self.assertEqual(published["published"]["modules"], previous)
        self.assertEqual(self.get(path), published)
        self.assert_fields(self.get(self.book), chapters=before["chapters"], entities=[])
        self.assertEqual(len(self.calls), len(BLUEPRINT))
        return published

    def assert_routes(self, book):
        graph = self.get(book + "/plot-graph")
        nodes = {node["title"]: node for node in graph["nodes"]}
        self.assertEqual(set(nodes), set(MEMBERSHIPS))
        for title, node in nodes.items():
            self.assertCountEqual([line["name"] for line in node["plot_lines"]], MEMBERSHIPS[title])
        self.assertCountEqual([(edge["source"], edge["target"], edge["kind"], edge["condition"]) for edge in graph["edges"]],
                              [(nodes[start]["id"], nodes[end]["id"], kind, note) for start, end, kind, note in ROUTES])
        self.assertTrue(all(edge["condition_expression"] is None and edge["revision"] == 1 for edge in graph["edges"]))
        self.assert_fields(self.get(book + "/plot-graph/analysis"), node_count=4, edge_count=4,
                           root_node_ids=[nodes["接下委托"]["id"]], terminal_node_ids=[nodes["叩响南门"]["id"]],
                           unreachable_node_ids=[], cycle_node_ids=[], conditional_edges_without_text=[])
        return nodes

    def assert_assignments(self, book, hero, guard):
        _, second, third = self.get(book)["chapters"]
        for person, chapters in ((hero, [second, third]), (guard, [second])):
            rows = self.get("/characters/" + person["id"] + "/appearances")
            self.assertCountEqual([row["chapter_id"] for row in rows], [chapter["id"] for chapter in chapters])
            for row in rows:
                self.assert_fields(row, appearance_type="planned", event_entity_id=None, summary="", revision=1)
        nodes = self.assert_routes(book)
        self.assertEqual(nodes["接下委托"]["references"], [])
        for title, chapter in (("交还钥匙", second), ("听见鼓声", third), ("叩响南门", third)):
            reference, = nodes[title]["references"]
            self.assert_fields(reference, target_type="chapter", target_id=chapter["id"], target_name=chapter["title"],
                               relation="计划章节", evidence="")
        return nodes

    def assert_chronology(self, book, hero, gate, assigned=True):
        events = {event["title"]: event for event in self.get(book + "/story-events")}
        self.assertEqual(set(events), {"北门交接", "抵达南门"})
        handoff, arrival = events["北门交接"], events["抵达南门"]
        self.assert_fields(handoff, world_time="三更", world_time_order=2, narrative_time="第二章", narrative_order=2,
                           author_time="初稿", narrative_mode="linear", description="信使将钥匙交还北门守卫。")
        self.assert_fields(arrival, world_time="四更", world_time_order=3, narrative_time="第三章", narrative_order=3)
        _, second, third = self.get(book)["chapters"]
        for event, chapter in ((handoff, second), (arrival, third)):
            targets = [(hero["id"], hero["name"], "参与人物")]
            self.assertEqual(event["revision"], 2 if assigned else 1)
            if assigned:
                targets.append((chapter["id"], chapter["title"], "计划章节"))
            if event is arrival:
                targets.append((gate["id"], gate["name"], "发生地点"))
            self.assertCountEqual([(ref["target_id"], ref["target_name"], ref["relation"]) for ref in event["references"]], targets)
        lines = {line["name"]: line for line in self.get(book + "/timelines")}
        self.assertEqual(set(lines), {"双门之夜", "信使行程"})
        self.assert_fields(lines["双门之夜"], kind="global", scope_id=None)
        self.assert_fields(lines["信使行程"], kind="character", scope_id=hero["id"])
        for line in lines.values():
            self.assertEqual([row["id"] for row in line["events"]], [handoff["id"], arrival["id"]])
        self.assertEqual(self.get(book + "/timeline-conflicts")["summary"]["errors"], 0)
        return handoff

    def assert_clue(self, book, hero):
        clue, = self.get(book + "/foreshadowing")
        self.assert_fields(clue, title="钥匙上的缺口", revision=1, status="open", importance=5, notes="",
                           description="钥匙缺了半齿。", surface_meaning="年久磨损", true_meaning="失踪守卫的识别印记",
                           actual_resolution_chapter_id=None)
        _, setup, resolution = self.get(book)["chapters"]
        self.assert_fields(clue, setup_chapter_id=setup["id"], planned_resolution_chapter_id=resolution["id"],
                           setup_chapter_title="第二章 交钥匙", planned_resolution_chapter_title="第三章 南门")
        event, = [row for row in self.get(book + "/story-events") if row["title"] == "北门交接"]
        line, = [row for row in self.get(book + "/timelines") if row["name"] == "信使行程"]
        self.assertCountEqual(clue["links"], [
            {"target_type": kind, "target_id": target["id"], "target_name": name, "relation": "关联"}
            for kind, target, name in (("entity", hero, hero["name"]), ("story_event", event, event["title"]),
                                       ("timeline", line, line["name"]))
        ])
        return clue["id"]

    def assert_outline(self, book):
        directory = self.get(book + "/volumes")
        first, second, third = directory["chapters"]
        volume, = directory["volumes"]
        self.assert_fields(volume, title="双门夜信", summary="送信人与失踪的守卫。", chapter_ids=[second["id"], third["id"]])
        for chapter, title, summary in ((second, "第二章 交钥匙", "小岚在北门交还钥匙。"),
                                        (third, "第三章 南门", "信使赶到南门，听见鼓声。")):
            version = self.get("/chapters/" + chapter["id"] + "/history")[-1]
            self.assert_fields(version, title=title, revision=1, summary=summary, content="", status="草稿", source="manual")
        self.assertNotIn(first["id"], volume["chapter_ids"])
        return volume

    def adopt_blueprint(self, blueprint):
        path = self.book + "/blueprints/" + blueprint["id"] + "/adoption"
        preview = self.get(path)
        self.assertEqual(len(preview["warnings"]), 1)
        self.assertIn("不写入正文", preview["warnings"][0])
        original, = self.get(self.book)["chapters"]
        pending = [item for item in preview["items"] if item["kind"] == "章节分配"]
        self.assertEqual(len(pending), 2)
        self.assertTrue(all("先建档" in item["blocked"] for item in pending))
        initial = [item for item in preview["items"] if item["kind"] not in ("剧情连线", "章节分配")]
        self.assertEqual([item["name"] for item in initial if not item["blocked"]],
                         ["南门", "小岚", "沈默", "双门送信", "守卫的信", "南门的鼓", "双门夜信"])
        blocked = {item["name"]: item["key"] for item in initial if item["blocked"]}
        self.assertEqual(set(blocked), {"双门城", "委托", *MEMBERSHIPS, "北门交接", "抵达南门", "双门之夜", "信使行程",
                                        "钥匙上的缺口", original["title"], "第二章 交钥匙", "第三章 南门"})
        blocked_edges = [item for item in preview["items"] if item["kind"] == "剧情连线"]
        self.assertEqual(len(blocked_edges), len(ROUTES))
        self.assertTrue(all(item["blocked"] for item in blocked_edges))
        self.assertEqual(self.get(self.book)["entities"], [])
        self.assertEqual(self.get(self.book + "/plot-lines"), [])
        self.assertEqual(self.get(self.book + "/maps"), [])
        payload = {"revision": blueprint["revision"], "published_revision": blueprint["published"]["revision"],
                   "keys": [item["key"] for item in preview["items"] if not item["blocked"]], "confirm_create": True}
        result = self.request("POST", path, json=payload)
        self.request("POST", path, 409, json=payload)
        created = {item["name"]: item["id"] for item in result["created"]}
        entities = {item["name"]: item for item in self.get(self.book)["entities"]}
        gate, hero = entities["南门"], entities["小岚"]
        self.assert_fields(gate, id=created["南门"], status="待确认", kind="地点")
        self.assert_fields(hero, id=created["小岚"], status="待确认", kind="角色")
        self.assert_fields(hero["character_profile"], occupation="信使", fear="辜负守卫的信任")
        self.assertEqual(hero["jung"]["notes"], "建议关注 Si")
        self.assertEqual(hero["ocean"]["notes"], "尽责性偏高，待作者核实")
        lines = {line["name"]: line for line in self.get(self.book + "/plot-lines")}
        self.assertEqual(len(lines), 3)
        for name in ("双门送信", "守卫的信", "南门的鼓"):
            self.assert_fields(lines[name], id=created[name], kind="主线" if name == "双门送信" else "支线")
        volume, = self.get(self.book + "/volumes")["volumes"]
        self.assert_fields(volume, id=created["双门夜信"], chapter_ids=[])
        self.assertEqual(self.get(self.book)["chapters"], [original])
        network = self.book + "/character-relationships"
        self.assertEqual(self.get(network), [])
        available = [item for item in self.get(path)["items"] if not item["blocked"]]
        self.assertCountEqual([item["kind"] for item in available], ["地图", "人物关系", "故事事件", "故事事件", "章节", "章节",
                                                                  *(["剧情节点"] * len(MEMBERSHIPS))])
        for item in available:
            self.assertNotEqual(item["key"], blocked[item["name"]])
        confirmed = self.request("POST", path, json=payload | {"keys": [item["key"] for item in available]})
        by_name = {row["name"]: row for row in confirmed["created"]}
        created_map, created_relation = by_name["双门城"], by_name["委托"]
        first, second, third = self.get(self.book)["chapters"]
        self.assertEqual(first, original)
        self.assertEqual(self.assert_outline(self.book)["id"], volume["id"])
        for chapter in (second, third):
            self.assert_fields(chapter, id=by_name[chapter["title"]]["id"], status="草稿", revision=1, content="")
        created_nodes = [by_name[name] for name in MEMBERSHIPS]
        self.assertEqual(self.get(self.book + "/timelines"), [])
        self.assertCountEqual([event["id"] for event in self.get(self.book + "/story-events")],
                              [by_name[title]["id"] for title in ("北门交接", "抵达南门")])
        graph = self.get(self.book + "/plot-graph")
        self.assertEqual(graph["edges"], [])
        self.assertEqual({line["name"]: line["node_count"] for line in graph["plot_lines"]},
                         {"双门送信": 3, "守卫的信": 1, "南门的鼓": 2})
        nodes = {node["title"]: node for node in graph["nodes"]}
        self.assertEqual(set(nodes), set(MEMBERSHIPS))
        self.assertEqual(len({tuple(node["position"].values()) for node in nodes.values()}), len(nodes))
        for row in created_nodes:
            node = nodes[row["name"]]
            self.assert_fields(node, id=row["id"], status="草稿", revision=1)
            self.assertCountEqual([line["id"] for line in node["plot_lines"]], [created[line] for line in MEMBERSHIPS[row["name"]]])
            self.assertEqual(self.get("/plot-nodes/" + node["id"] + "/history"), [])
        routes = [item for item in self.get(path)["items"] if not item["blocked"] and item["kind"] != "章节分配"]
        self.assertCountEqual([item["kind"] for item in routes], ["剧情连线"] * len(ROUTES) + ["时间线", "时间线"])
        selection = payload | {"keys": [item["key"] for item in routes]}
        result = self.request("POST", path, json=selection)
        self.assertEqual([row["key"] for row in result["created"]], selection["keys"])
        self.request("POST", path, 409, json=selection)
        self.assertEqual(self.assert_routes(self.book), nodes)
        self.assert_chronology(self.book, hero, gate, assigned=False)
        self.assertEqual(self.get(self.book + "/foreshadowing"), [])
        clue, = [item for item in self.get(path)["items"] if not item["blocked"] and item["kind"] != "章节分配"]
        self.assert_fields(clue, name="钥匙上的缺口", kind="伏笔")
        self.assertNotEqual(clue["key"], blocked[clue["name"]])
        selection = payload | {"keys": [clue["key"]]}
        receipt, = self.request("POST", path, json=selection)["created"]
        self.request("POST", path, 409, json=selection)
        self.assertEqual(self.assert_clue(self.book, hero), receipt["id"])
        assignments = [item for item in self.get(path)["items"] if not item["blocked"]]
        self.assertEqual([(item["kind"], item["name"]) for item in assignments],
                         [("章节分配", chapter["title"]) for chapter in (second, third)])
        selection = payload | {"keys": [item["key"] for item in assignments]}
        self.request("POST", path, 422, json=selection)
        self.assertEqual(self.get("/characters/" + hero["id"] + "/appearances"), [])
        selection["confirm_assignments"] = True
        applied = self.request("POST", path, json=selection)["created"]
        self.assertEqual([item["id"] for item in applied], [second["id"], third["id"]])
        self.request("POST", path, 409, json=selection)
        self.assertEqual(self.get(self.book)["chapters"], [first, second, third])
        nodes = self.assert_assignments(self.book, hero, entities["沈默"])
        chart = self.get("/maps/" + created_map["id"])
        self.assert_fields(chart, name="双门城", novel_id=self.novel_id, revision=1)
        document = chart["document"]
        layers = {layer["name"]: layer["id"] for layer in document["layers"] if not layer["locked"]}
        self.assertEqual(len(set(layers.values())), 3)
        region, label, marker, caption = document["objects"]
        self.assert_fields(region, name="南城", kind="polygon", layer_id=layers["区域"])
        self.assert_fields(marker, name="南门岗", kind="marker", layer_id=layers["地点"], notes="守城")
        self.assert_fields(label, text="南城", kind="label", layer_id=layers["标注"])
        self.assert_fields(caption, text="南门岗", kind="label", layer_id=layers["标注"])
        binding, = marker["bindings"]
        self.assert_fields(binding, target_type="entity", target_id=gate["id"])
        original, = self.get(network)
        self.assert_fields(original, id=created_relation["id"], left_character_id=hero["id"], right_character_id=created["沈默"],
                           left_name="小岚", right_name="沈默", left_perception="可以托付家书", right_perception="来意仍有疑点",
                           relation_type="委托", strength=72, is_public=False, status="active")
        edited = self.request("PUT", "/entities/" + hero["id"], json={
            "revision": hero["revision"], "kind": hero["kind"], "name": "林岚", "content": hero["content"],
            "status": "已确认", "character_profile": hero["character_profile"] | {"secret": PRIVATE},
            "relationships": [{"target_type": "entity", "target_id": gate["id"], "relation": "秘密据点"}],
        })
        self.assert_fields(edited, revision=2, status="已确认", jung=hero["jung"], ocean=hero["ocean"])
        for endpoint in (hero["id"], created["沈默"]):
            self.assertEqual(self.get(network, character_id=endpoint), [original | {"left_name": "林岚"}])
        map_path = "/maps/" + chart["id"]
        region["notes"] = "入夜封锁，凭信通行。"
        updated = self.request("PUT", map_path, json={"revision": 1, "name": chart["name"], "document": document})
        self.assert_fields(updated, revision=2, document=document)
        self.request("PUT", map_path, 409, json={"revision": 1, "name": chart["name"], "document": document})
        turn = nodes["交还钥匙"]
        node_path = "/plot-nodes/" + turn["id"]
        changes = {key: turn[key] for key in ("title", "kind", "level", "status", "position", "revision")}
        changes["references"] = [{key: ref[key] for key in ("target_type", "target_id", "relation", "evidence")}
                                 for ref in turn["references"]]
        revised = self.request("PUT", node_path, json=changes | {"summary": SECOND})
        self.assert_fields(revised, summary=SECOND, revision=3, plot_lines=turn["plot_lines"])
        self.request("PUT", node_path, 409, json=changes | {"summary": "旧窗口的修改"})
        assigned, history = self.get(node_path + "/history")
        self.assert_fields(assigned, revision=2, summary=turn["summary"], source="update")
        self.assert_fields(history, revision=1, summary=turn["summary"], source="update")
        self.assertEqual(self.get(node_path), revised)
        self.assertEqual(self.assert_clue(self.book, edited), receipt["id"])
        return gate, edited, self.assert_chronology(self.book, edited, gate)

    def write_manuscript(self, blueprint):
        gate, hero, event = self.adopt_blueprint(blueprint)
        initial, middle, ending = self.get(self.book)["chapters"]
        first = self.request("PATCH", "/chapters/" + initial["id"], json={
            "revision": initial["revision"], "title": "第一章 接信", "content": FIRST, "status": "已完成",
        })
        second, third = [self.request("PATCH", "/chapters/" + draft["id"], json={
            "revision": draft["revision"], "title": draft["title"], "content": text, "source": "manual",
        }) for draft, text in ((middle, SECOND), (ending, ORIGINAL))]
        self.assertEqual([chapter["id"] for chapter in self.get(self.book)["chapters"]],
                         [first["id"], second["id"], third["id"]])
        return first, second, third, gate, hero, event

    def run_review(self, first, second, third, gate, hero, event, *, use_tool=False):
        context = {"mode": "adjacent", "anchor_chapter_id": third["id"], "neighbor_count": 1,
                   "entity_ids": [hero["id"], gate["id"]], "time_range": {"axis": "world", "start": 2, "end": 2}}
        included = [self.novel_id, second["id"], third["id"], gate["id"], hero["id"], event["id"]]
        if use_tool:
            chart, = self.get(self.book + "/maps")
            catalog = self.get(self.book + "/maps/" + chart["id"] + "/context-objects", revision=2)
            self.assertEqual([item["name"] for item in catalog["items"]], ["南城", "南门岗"])
            context["world_map"] = {"map_id": chart["id"], "revision": chart["revision"],
                                    "object_ids": [item["id"] for item in catalog["items"]]}
            included.append(chart["id"])
        options = self.request("POST", self.book + "/context-preview", json=context)
        preview = options["preview"]
        self.assertTrue(preview["can_run"])
        self.assertEqual(preview["selection"]["chapter_ids"], [second["id"], third["id"]])
        guard, = [entity for entity in self.get(self.book)["entities"] if entity["name"] == "沈默"]
        self.assertCountEqual([item["id"] for item in preview["excluded"]], [first["id"], guard["id"]])
        self.assertCountEqual([item["id"] for item in preview["selected"]], included)
        self.assertNotIn(PRIVATE, json.dumps(preview, ensure_ascii=False))
        payload = {"novel_id": self.novel_id, "prompt": PROMPT, "context": context}
        writer = self.profiles["writer"]
        if use_tool:
            self.assertEqual(preview["map_snapshot"], preview["story_snapshot"])
            payload.update(expected_map_snapshot=preview["map_snapshot"],
                           expected_map_recipients={writer["id"]: writer["revision"]})
        start = len(self.calls)
        self.request("POST", "/runs", 404, json={
            "novel_id": self.other["id"], "prompt": PROMPT, "team_id": self.team["id"],
        })
        self.request("POST", "/runs", 409, json=payload | {"team_id": self.team["id"]})
        payload["expected_story_snapshot"] = preview["story_snapshot"]
        self.request("POST", "/runs", 403, json=payload | {
            "roles": ["world"], "agent_profile_ids": {"world": self.profiles["world"]["id"]},
        })
        self.assertEqual(len(self.calls), start)
        if use_tool:
            payload["expected_story_recipients"] = {profile["id"]: profile["revision"]
                                                    for profile in self.profiles.values()
                                                    if "read_story_graph" in profile["capabilities"]}
            payload["tool_request"] = {
                "name": "create_proposal", "profile_id": writer["id"], "profile_revision": writer["revision"],
                "team_revision": self.team["revision"], "chapter_id": third["id"], "target_revision": third["revision"],
                "quote_chapters": [{"chapter_id": second["id"], "revision": second["revision"]}], "confirmed": True,
            }
        queued = self.create("/runs", team_id=self.team["id"], **payload)
        run = self.wait_completed("/runs/" + queued["id"])
        self.assert_fields(run, mode="model", novel_id=self.novel_id, context=preview)
        self.assertFalse(run["applied"])
        self.assert_fields(run["agent_team"], id=self.team["id"], revision=self.team["revision"],
                           leader_profile_id=self.profiles["editor"]["id"])
        self.assertEqual([member["role"] for member in run["agent_team"]["members"]], list(AGENTS))
        self.assertNotIn("in-memory-placeholder", json.dumps(run))
        allowed = {
            "character": [hero], "world": [gate], "planner": [event],
            "editor": [second, third, gate, event],
            "writer": [{"id": self.novel_id}, second, third, gate, hero, event],
        }
        dependencies = {"editor": ["world", "planner"], "writer": ["editor"]}
        for role, task, call in zip(AGENTS, run["tasks"], self.calls[start:], strict=True):
            self.assert_fields(task, role=role, status="completed", output=OUTPUTS[role])
            profile = self.profiles[role]
            self.assert_fields(task["agent_profile"], id=profile["id"], name=profile["name"], revision=profile["revision"])
            self.assertIn(PROMPT, call["input"][0]["content"])
            self.assertIn(profile["name"] + "核查双门夜信", call["instructions"])
            materials = self.materials(call, role)
            maps = [source for source in materials["selected_sources"] if source["type"] == "world_map"]
            if use_tool and role == "writer":
                self.assertEqual(maps, [{"type": "world_map", "content": options["available"]["map_selection"]}])
                self.assertNotIn("入夜封锁", str(maps))
                self.assertEqual(materials["tool_target"], {key: payload["tool_request"][key]
                                                           for key in ("name", "chapter_id", "target_revision", "quote_chapters")})
            else:
                self.assertNotIn("tool_target", materials)
                self.assertEqual(maps, [])
            ordinary = [source for source in materials["selected_sources"] if source["type"] != "world_map"]
            self.assertCountEqual([source["id"] for source in ordinary], [record["id"] for record in allowed[role]])
            sources = {source["id"]: source["content"] for source in ordinary}
            if event["id"] in sources:
                self.assertEqual(sources[event["id"]]["description"], event["description"])
            if gate["id"] in sources:
                self.assertEqual(sources[gate["id"]]["content"], gate["content"])
            self.assertEqual(materials["previous_agents"], [
                {"agent": self.profiles[parent]["name"], "output": OUTPUTS[parent]} for parent in dependencies.get(role, [])
            ])
            encoded = json.dumps(materials, ensure_ascii=False)
            self.assertNotIn("失踪守卫的识别印记", encoded)
            self.assertNotIn(FIRST, encoded)
            self.assertNotIn("秘密据点", encoded)
            self.assertNotIn(guard["id"], encoded)
            self.assertNotIn("来意仍有疑点", encoded)
            if role == "character":
                self.assertEqual(sources[hero["id"]]["character_profile"]["secret"], PRIVATE)
            else:
                self.assertNotIn(PRIVATE, encoded)
                self.assertNotIn(hero["jung"]["notes"], encoded)
                self.assertNotIn(hero["ocean"]["notes"], encoded)
                self.assertNotIn(hero["content"], encoded)
            if role in ("editor", "writer"):
                self.assertEqual(sources[second["id"]]["content"], SECOND)
                self.assertEqual(sources[third["id"]]["content"], ORIGINAL)
            if role == "writer":
                self.assertEqual(materials["novel"]["description"], IDEA)
                self.assertEqual(sources[hero["id"]]["name"], "林岚")
                self.assertTrue({"character_profile", "content", "relationships"}.isdisjoint(sources[hero["id"]]))
            else:
                self.assertEqual(materials["novel"], {})
        return run

    def submit_proposal(self, run, second, third):
        editor, writer = run["tasks"][-2:]
        source, = self.get(self.book + "/proposal-sources")
        self.assert_fields(source, task_id=writer["id"], run_id=run["id"], output_preview=SUGGESTED,
                           agent_name=self.profiles["writer"]["name"])
        self.assertEqual(self.get(self.other_book + "/proposal-sources"), [])
        path = self.book + "/chapters/" + third["id"] + "/proposals"
        evidence = [
            {"source_type": "chapter", "source_id": second["id"], "label": second["title"], "excerpt": SECOND},
            {"source_type": "task", "source_id": editor["id"], "label": "连续性审查", "excerpt": editor["output"]},
        ]
        payload = {"task_id": source["task_id"], "target_revision": third["revision"], "title": "修正南门开锁方式",
                   "reason": editor["output"], "suggested_content": writer["output"], "evidence": evidence}
        self.request("POST", path, 409, json=payload | {"task_id": editor["id"]})
        self.request("POST", path, 422, json=payload | {"evidence": [evidence[0] | {"excerpt": "林岚还留有备用钥匙。"}]})
        self.request("POST", path, 422, json=payload | {"evidence": [evidence[0] | {
            "source_id": self.other_before["chapters"][0]["id"], "excerpt": "",
        }]})
        self.assertEqual(self.get(self.book + "/proposal-inbox")["total"], 0)
        created = self.create(path, **payload)
        return self.check_proposal(created["id"], writer, third, evidence)

    def tool_proposal(self, run, second, third):
        writer = run["tasks"][-1]
        receipt = run["agent_tool"]
        self.assert_fields(receipt, status="created", chapter_id=third["id"], task_id=writer["id"], target_revision=2,
                           quote_chapters=[{"chapter_id": second["id"], "revision": second["revision"]}])
        self.assertFalse(run["can_resume"])
        self.request("POST", "/runs/" + run["id"] + "/apply", 409)
        evidence = [
            {"source_type": "chapter", "source_id": third["id"], "label": "目标章节", "excerpt": ""},
            {"source_type": "task", "source_id": writer["id"], "label": "写作任务产物", "excerpt": ""},
            {"source_type": "chapter", "source_id": second["id"], "label": "第 2 章 · v2 · 第二章 交钥匙", "excerpt": SECOND},
        ]
        return self.check_proposal(receipt["proposal_id"], writer, third, evidence)

    def check_proposal(self, proposal_id, writer, third, evidence):
        inbox = self.get(self.book + "/proposal-inbox", status="pending")
        self.assert_fields(inbox, pending_count=1, total=1)
        item, = inbox["items"]
        self.assert_fields(item, id=proposal_id, status="pending", agent_name=self.profiles["writer"]["name"])
        self.assertTrue({"original_content", "suggested_content"}.isdisjoint(item))
        detail_path = "/proposals/" + proposal_id
        self.request("GET", self.other_book + detail_path, 404)
        detail = self.get(self.book + detail_path)
        self.assert_fields(detail, chapter_id=third["id"], chapter_title=third["title"], task_id=writer["id"],
                           agent_profile_id=self.profiles["writer"]["id"], reason=REVIEW, evidence=evidence,
                           original_content=ORIGINAL, suggested_content=SUGGESTED, base_revision=2,
                           current_revision=2, status="pending", is_stale=False)
        difference = unified_diff(detail["original_content"].splitlines(keepends=True),
                                  detail["suggested_content"].splitlines(keepends=True), n=0)
        self.assertEqual(list(difference)[2:], [
            "@@ -3 +3 @@\n", "-林岚用青铜钥匙打开南门。\n", "+林岚请守卫从内侧打开南门。\n",
        ])
        return detail

    def assert_audit(self, blueprint, run, proposal, chapter, decision):
        events = self.get("/audit-events", novel_id=self.novel_id, limit=200)
        for event in events:
            self.assertEqual(event["details"]["novel_id"], self.novel_id)
            self.assertTrue(all(type(value) is int for key, value in event["details"].items() if key != "novel_id"))
        profiles = [(event["target_id"], event["details"]["revision"]) for event in events
                    if event["action"] == "agent_profile.created"]
        self.assertCountEqual(profiles, [(profile["id"], profile["revision"]) for profile in self.profiles.values()])
        generated_revision = blueprint["run"]["blueprint_revision"]
        start_revision = generated_revision - len(BLUEPRINT)
        updates = [(event["target_id"], event["details"]["revision"]) for event in events
                   if event["action"] == "blueprint.module_updated"]
        revisions = range(start_revision + 1, generated_revision + 2)
        self.assertCountEqual(updates, [(blueprint["id"], revision) for revision in revisions])
        adoptions = [event for event in events if event["action"] == "blueprint.adopted"]
        self.assertEqual(len(adoptions), 5)
        summaries = {entry["id"] for entry in adoptions}
        batches = [event for event in self.get("/audit-events", limit=200) if event["id"] in summaries]
        self.assertCountEqual([entry["details"]["count"] for entry in batches], [7, 10, 6, 1, 2])
        for entry in adoptions:
            self.assertNotIn("count", entry["details"])
            self.assertEqual(entry["target_id"], blueprint["id"])
            self.assert_fields(entry["details"], published_revision=blueprint["published"]["revision"])
        for action, target, metadata in (
            ("agent_team.created", self.team, {"revision": self.team["revision"]}),
            ("blueprint.created", blueprint, {}),
            ("blueprint_run.started", blueprint["run"], {"revision": start_revision}),
            ("blueprint_run.completed", blueprint["run"], {"revision": generated_revision}),
            ("blueprint.accepted_all", blueprint, {"revision": generated_revision + 2}),
            ("blueprint.published", blueprint, {"revision": blueprint["revision"]}),
            ("run.created", run, {}), ("run.completed", run, {}),
            ("proposal.created", proposal, {"base_revision": 2}), ("proposal.applied", chapter, {"revision": 3}),
            ("proposal.approve", proposal, {"base_revision": 2, "result_revision": 3}),
            ("decision.proposal_recorded", decision, {"revision": 1}), ("chapter.restored", chapter, {"revision": 4}),
        ):
            with self.subTest(action=action):
                matches = [event for event in events if event["action"] == action]
                self.assertEqual(len(matches), 1)
                self.assertEqual(matches[0]["target_id"], target["id"])
                self.assert_fields(matches[0]["details"], **metadata)
        tool_events = [(item["action"], item["target_id"]) for item in events if item["action"].startswith("agent_tool.")]
        self.assertCountEqual(tool_events, [(action, run["tasks"][-1]["id"])
                                            for action in ("agent_tool.authorized", "agent_tool.created")]
                              if "agent_tool" in run else [])
        encoded = json.dumps(events, ensure_ascii=False)
        for private in (OTHER_BOOK, PRIVATE, SECOND, "失踪守卫的识别印记", "林岚用青铜钥匙", "林岚请守卫", REVIEW, APPROVAL, PROMPT,
                        "可以托付家书", "来意仍有疑点", "守卫索回钥匙", "in-memory-placeholder", blueprint["published"]["modules"]["review"]):
            self.assertNotIn(private, encoded)
        self.assertNotIn("run.applied", [event["action"] for event in events])

    def pending_review(self, *, use_tool=False):
        blueprint = self.review_blueprint()
        manuscript = self.write_manuscript(blueprint)
        second, third = manuscript[1:3]
        history = "/chapters/" + third["id"] + "/history"
        original, outline = self.get(history)
        self.assert_fields(original, source="manual", revision=2, content=ORIGINAL)
        self.assert_fields(outline, revision=1, content="", summary="信使赶到南门，听见鼓声。")
        before = self.get(self.book)
        run = self.run_review(*manuscript, use_tool=use_tool)
        self.assertEqual(self.get(self.book)["chapters"], before["chapters"])
        proposal = self.tool_proposal(run, second, third) if use_tool else self.submit_proposal(run, second, third)
        self.assertEqual(self.get(history), [original, outline])
        self.assert_fields(self.get(self.book), chapters=before["chapters"], entities=before["entities"])
        return blueprint, run, proposal, before, original, outline

    def assert_restored_story(self, book, blueprint, copied):
        restored = self.get(book)
        copy, = self.get(book + "/blueprints")
        self.assert_fields(copy, modules=blueprint["modules"], published=blueprint["published"],
                           profiles=dict.fromkeys(BLUEPRINT, ""), run=None)
        self.assertEqual(self.get(book + "/proposals"), [])
        team, = self.get("/agent-studio/teams", novel_id=restored["id"])
        self.assert_fields(team, name=self.team["name"], novel_id=restored["id"])
        member_ids = {old["profile_id"]: new["profile_id"]
                      for old, new in zip(self.team["members"], team["members"], strict=True)}
        self.assertEqual(team["leader_profile_id"], member_ids[self.team["leader_profile_id"]])
        self.assertEqual(team["members"], [member | {
            "profile_id": member_ids[member["profile_id"]],
            "depends_on": [member_ids[parent] for parent in member["depends_on"]],
        } for member in self.team["members"]])
        profiles = self.get("/agent-studio/agents", novel_id=restored["id"])
        self.assertCountEqual([member["profile_id"] for member in team["members"]], [p["id"] for p in profiles])
        for profile in profiles:
            self.assert_fields(profile, enabled=False, capabilities=[], model=None, provider_id=None,
                               session_memory_enabled=False)
        first, second, third = restored["chapters"]
        self.assert_outline(book)
        self.assertEqual([first["content"], second["content"], third["content"]], [FIRST, SECOND, ORIGINAL])
        versions = self.get("/chapters/" + third["id"] + "/history")
        self.assertEqual([(item["revision"], item["source"], item["content"]) for item in versions], [
            (4, "restore", ORIGINAL), (3, "agent", SUGGESTED), (2, "manual", ORIGINAL), (1, "manual", ""),
        ])
        summary, = self.get(book + "/decisions")["items"]
        decision = self.get(book + "/decisions/" + summary["id"])
        self.assert_fields(decision, status="accepted", author_decision=APPROVAL, original_content=ORIGINAL,
                           suggested_content=SUGGESTED, reason=REVIEW)
        chapter_link, = [link for link in decision["links"] if link["target_type"] == "chapter"]
        self.assertEqual(chapter_link["target_id"], third["id"])
        snapshot, = copied["decision_records"]
        self.assertNotEqual(snapshot["id"], decision["id"])
        self.assert_fields(snapshot, title=decision["title"], author_decision=APPROVAL, suggested_content=SUGGESTED)
        self.assertTrue(all(link["decision_id"] == snapshot["id"] for link in copied["decision_links"]))
        proof, = [entry for entry in snapshot["evidence"] if entry["source_type"] == "chapter" and entry["excerpt"]]
        self.assert_fields(proof, source_id=second["id"], excerpt=SECOND)
        entities = {item["name"]: item for item in restored["entities"]}
        hero, guard, gate = entities["林岚"], entities["沈默"], entities["南门"]
        self.assert_chronology(book, hero, gate)
        self.assert_clue(book, hero)
        self.assertEqual(hero["jung"]["notes"], "建议关注 Si")
        self.assertEqual(hero["ocean"]["notes"], "尽责性偏高，待作者核实")
        relation, = self.get(book + "/character-relationships")
        self.assert_fields(relation, left_character_id=hero["id"], right_character_id=guard["id"],
                           left_perception="可以托付家书", right_perception="来意仍有疑点")
        chart, = self.get(book + "/maps")
        self.assert_fields(chart, revision=2, name="双门城")
        path = "/maps/" + chart["id"]
        previous, = self.get(path + "/versions")
        self.assert_fields(previous, revision=1, map_id=chart["id"])
        for url, notes in ((path, "入夜封锁，凭信通行。"), (path + "/versions/" + previous["id"], "")):
            region, _, marker, _ = self.get(url)["document"]["objects"]
            self.assert_fields(region, name="南城", notes=notes)
            binding, = marker["bindings"]
            self.assert_fields(binding, target_type="entity", target_id=gate["id"])
        turn = self.assert_assignments(book, hero, guard)["交还钥匙"]
        self.assert_fields(turn, revision=3, summary=SECOND)
        assigned, history = self.get("/plot-nodes/" + turn["id"] + "/history")
        self.assert_fields(assigned, revision=2, summary="北门守卫收下钥匙。")
        self.assert_fields(history, revision=1, summary="北门守卫收下钥匙。")

    def round_trip(self, blueprint, proposal, run):
        exports = {}
        for kind in ("json", "zip"):
            response = self.client.get("/api" + self.book + "/backup", params={"format": kind})
            self.assertEqual(response.status_code, 200, response.content[:250])
            exports[kind] = response.content
        source = json.loads(exports["json"])
        self.assertEqual(len(source["story_event_references"]), 5)
        self.assertEqual(len(source["plot_node_references"]), 3)
        self.assertEqual(len(source["character_appearances"]), 3)
        self.assertEqual(len(source["story_timeline_events"]), 4)
        self.assertEqual(len(source["foreshadowing_links"]), 3)
        seen = package_ids(source)
        for private in (self.other["id"], proposal["id"], run["id"], "in-memory-placeholder", "profiles_json",
                        "grants_json", PROVIDER_URL, "system_prompt", "provider_id", "model_params"):
            self.assertNotIn(private.encode(), exports["json"])
        self.lifespan.close()
        for kind, raw in exports.items():
            with self.subTest(archive=kind), ExitStack() as stack:
                database = self.root / f"restored-{kind}.sqlite3"
                stack.enter_context(patch.object(main, "DATABASE", database))
                stack.enter_context(patch.dict(os.environ, {"NOVELOS_DATABASE": str(database)}))
                self.client = stack.enter_context(TestClient(main.app))
                options = {"content": raw, "headers": {"Content-Type": "application/" + kind}}
                preview = self.request("POST", "/backups/preview", **options)
                self.assert_fields(preview, blueprints=1, chapters=3, chapter_versions=8, volumes=1, entities=3, world_maps=1,
                                   world_map_versions=1, plot_nodes=4, plot_edges=4, plot_lines=3, plot_node_lines=6,
                                   story_events=2, story_timelines=2, foreshadowings=1,
                                   plot_node_versions=4, decision_records=1, decision_links=2, same_title_count=0)
                with main.database() as connection:
                    self.assertEqual(connection.execute("SELECT count(*) FROM novels").fetchone()[0], 0)
                copy_id = self.request("POST", "/backups/restore", 201, **options)["id"]
                book = "/novels/" + copy_id
                copied = self.get(book + "/backup")
                self.assert_restored_story(book, blueprint, copied)
                fresh = package_ids(copied)
                self.assertEqual(len(fresh), len(package_ids(source)))
                self.assertTrue(seen.isdisjoint(fresh))
                encoded = json.dumps(copied)
                for identifier in seen:
                    self.assertNotIn(identifier, encoded)
                seen.update(fresh)
                with main.database() as connection:
                    self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
                    self.assertEqual([row[0] for row in connection.execute("SELECT id FROM novels")], [copy_id])

    def test_author_reviews_blueprint_then_approves_and_restores_third_chapter(self):
        self.approve_and_restore(use_tool=False)

    def test_author_journey_through_actual_proposal_tool_and_cited_chapter(self):
        self.approve_and_restore(use_tool=True)

    def approve_and_restore(self, *, use_tool):
        blueprint, run, proposal, before, original, outline = self.pending_review(use_tool=use_tool)
        third = before["chapters"][2]
        history = "/chapters/" + third["id"] + "/history"
        approval = {"decision": "approve", "target_revision": proposal["base_revision"], "reason": APPROVAL}
        path = "/proposals/" + proposal["id"]
        self.request("POST", path + "/decision", 409, json=approval | {"target_revision": 1})
        self.request("POST", path + "/decision", 422, json=approval | {"content": "未审阅的另一份稿件"})
        self.assertEqual(self.get(self.book + "/decisions")["total"], 0)
        self.assertEqual(self.get(self.book + path), proposal)
        self.assertEqual(self.get(history), [original, outline])
        self.assert_fields(self.get(self.book), chapters=before["chapters"], entities=before["entities"])
        approved = self.request("POST", path + "/decision", json=approval)
        self.assert_fields(approved, status="approved", decision_type="approve", decision_reason=APPROVAL,
                           accepted_content=SUGGESTED, current_revision=3)
        self.request("POST", path + "/decision", 409, json=approval)
        self.assert_fields(self.get(self.book + "/proposal-inbox"), pending_count=0, total=1)
        chapters = self.get(self.book)["chapters"]
        self.assertEqual(chapters[:2], before["chapters"][:2])
        self.assert_fields(chapters[2], id=third["id"], revision=3, content=SUGGESTED,
                           title=third["title"], status=third["status"])
        applied, previous, plan = self.get(history)
        self.assertEqual([previous, plan], [original, outline])
        self.assert_fields(applied, source="agent", revision=3, content=SUGGESTED)
        decisions = self.get(self.book + "/decisions", target_type="proposal", target_id=proposal["id"])
        self.assertEqual(decisions["total"], 1)
        decision_path = self.book + "/decisions/" + decisions["items"][0]["id"]
        decision = self.get(decision_path)
        self.assert_fields(decision, origin="proposal", status="accepted", author_decision=APPROVAL,
                           original_content=ORIGINAL, suggested_content=SUGGESTED, reason=REVIEW)
        self.assertCountEqual([(link["target_type"], link["target_id"]) for link in decision["links"]],
                              [("chapter", third["id"]), ("proposal", proposal["id"])])
        restore = f"/chapters/{third['id']}/versions/{original['id']}/restore"
        self.request("POST", restore, 409, json={"revision": 2})
        restored = self.request("POST", restore, json={"revision": 3})
        self.assert_fields(restored, content=ORIGINAL, revision=4, id=third["id"])
        self.assertFalse(main.WORKERS)
        self.lifespan.close()
        self.client = self.lifespan.enter_context(TestClient(main.app))
        self.assertEqual(self.get(self.book + "/blueprints"), [blueprint])
        self.assertEqual(self.get("/runs/" + run["id"]), run)
        current, accepted, initial, plan = self.get(history)
        self.assert_fields(current, source="restore", revision=4, content=ORIGINAL)
        self.assertEqual([accepted, initial, plan], [applied, original, outline])
        self.assertEqual(len({current["id"], accepted["id"], initial["id"], plan["id"]}), 4)
        self.assert_fields(self.get(self.book + path), status="approved", accepted_content=SUGGESTED,
                           current_revision=4, evidence=proposal["evidence"], decision_reason=APPROVAL)
        self.assertEqual(self.get(decision_path), decision)
        final = self.get(self.book)
        self.assertEqual(final["chapters"][:2], before["chapters"][:2])
        self.assert_fields(final["chapters"][2], revision=4, content=ORIGINAL)
        self.assertEqual(final["entities"], before["entities"])
        self.assertEqual(self.get(self.other_book), self.other_before)
        self.assertEqual(self.get(self.other_book + "/decisions")["total"], 0)
        self.assertEqual(self.get(self.other_book + "/proposal-inbox")["total"], 0)
        self.assert_audit(blueprint, run, proposal, third, decision)
        self.round_trip(blueprint, proposal, run)
        self.assertEqual(len(self.calls), len(BLUEPRINT) + len(AGENTS))
        self.assertFalse(main.WORKERS)
        self.assertFalse(main.REPORT_WORKERS)

    def test_new_author_text_blocks_stale_approval_and_review_stays_a_proposal(self):
        blueprint, run, proposal, before, original, outline = self.pending_review()
        chapter = before["chapters"][2]
        chapter_path = "/chapters/" + chapter["id"]
        path = "/proposals/" + proposal["id"]
        edited = self.request("PATCH", chapter_path, json={
            "title": chapter["title"], "revision": chapter["revision"], "content": AUTHOR_EDIT, "source": "manual",
        })
        self.assert_fields(edited, content=AUTHOR_EDIT, revision=3)
        stale = self.get(self.book + path)
        self.assert_fields(stale, status="pending", is_stale=True, base_revision=2, current_revision=3,
                           original_content=ORIGINAL, suggested_content=SUGGESTED, current_content=AUTHOR_EDIT)
        for revision in (stale["base_revision"], stale["current_revision"]):
            self.request("POST", path + "/decision", 409, json={"decision": "approve", "target_revision": revision})
        review_path = path + "/reanalyses"
        target = {"novel_id": self.novel_id, "target_revision": edited["revision"]}
        reason = "按最新稿复核，保留作者新增的雨景。"
        self.request("POST", review_path, 409, json=target | {"target_revision": 1})
        self.request("POST", review_path, 404, json=target | {"novel_id": self.other["id"]})
        queued = self.request("POST", review_path, 202, json=target | {"reason": reason})
        review = self.wait_completed("/runs/" + queued["id"])
        self.assert_fields(review, is_proposal_review=True, mode="model", agent_team=None)
        task, = review["tasks"]
        self.assert_fields(task, role="writer", output=REANALYSED, status="completed")
        self.assertEqual(task["agent_profile"], run["tasks"][-1]["agent_profile"])
        self.assertEqual(len(self.calls), len(BLUEPRINT) + len(AGENTS) + 1)
        self.assertIn(reason, self.calls[-1]["input"][0]["content"])
        materials = self.materials(self.calls[-1], "writer")
        self.assert_fields(materials, novel={}, previous_agents=[])
        source, = materials["selected_sources"]
        self.assert_fields(source, type="chapter", id=chapter["id"])
        self.assert_fields(source["content"], content=AUTHOR_EDIT, previous_suggestion=SUGGESTED)
        self.assert_fields(self.get(self.book + path)["reanalysis"], run_id=review["id"], status="completed",
                           target_revision=3, output=REANALYSED, replacement_id=None)
        self.assert_fields(self.get(self.book + "/proposal-inbox"), pending_count=1, total=1)
        self.assertEqual(self.get(self.book + "/decisions")["total"], 0)
        self.assertEqual([item["run_id"] for item in self.get(self.book + "/proposal-sources")], [run["id"]])
        promote = review_path + "/" + review["id"] + "/replacement"
        new_proposal = self.create(promote, **target)
        self.request("POST", promote, 409, json=target)
        self.assert_fields(new_proposal, status="pending", task_id=task["id"], base_revision=3,
                           original_content=AUTHOR_EDIT, suggested_content=REANALYSED, reason=reason)
        replaced = self.get(self.book + path)
        self.assert_fields(replaced, status="superseded", original_content=ORIGINAL, suggested_content=SUGGESTED)
        self.assertEqual(replaced["reanalysis"]["replacement_id"], new_proposal["id"])
        self.assert_fields(self.get(self.book + "/proposal-inbox"), pending_count=1, total=2)
        rejected = self.request("POST", "/proposals/" + new_proposal["id"] + "/actions", json={
            "decision": "reject", "reason": "保留原有悬念，另补交接场景。",
        })
        self.assert_fields(rejected, status="rejected", accepted_content=None)
        self.assert_fields(self.get(self.book + "/proposal-inbox"), pending_count=0, total=2)
        self.assertCountEqual([item["status"] for item in self.get(self.book + "/decisions")["items"]],
                              ["superseded", "rejected"])
        latest, initial, plan = self.get(chapter_path + "/history")
        self.assertEqual(plan, outline)
        self.assert_fields(latest, source="manual", revision=3, content=AUTHOR_EDIT)
        self.assertEqual(initial, original)
        self.assert_fields(self.get(self.book)["chapters"][2], revision=3, content=AUTHOR_EDIT)
        self.assertEqual(self.get(self.book + "/blueprints"), [blueprint])
        actions = [event["action"] for event in self.get("/audit-events", novel_id=self.novel_id, limit=200)]
        self.assertNotIn("proposal.applied", actions)
        self.assertNotIn("proposal.approve", actions)
        self.assertEqual(actions.count("proposal.reanalysis_completed"), 1)
        self.assertEqual(actions.count("proposal.reject"), 1)
        self.assertFalse(main.WORKERS)
