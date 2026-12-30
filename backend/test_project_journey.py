import hashlib
import io
import json
import os
import tempfile
import unittest
import zipfile
from contextlib import ExitStack, contextmanager
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from backend import main
from backend.app.schemas.blueprints import STAGES


PROJECT = {
    "title": "潮声测绘局", "genre": "潮汐测绘推理", "cover": "sea", "target": 93000,
    "description": "一名测绘员必须赶在退潮前找出被人从地图上抹去的码头。",
}
CHAPTERS = (
    ("一 · 暗号", "  雾里传来三次钟响。\n\n旧图的东南角有一枚蓝印。  \n"),
    ("二 · 逆流", "阿岚逐一比对潮位，沿着暗渠向北。\n渡船却向南开。"),
    ("三 · 蓝印", "🌊 水落了。\n\n蓝印下的旧码头露出石阶。\n"),
)
ALTERNATE = "潮水没有退，渡船驶出了海湾。"
OTHER_TITLE = "另一本书专有的浮岛档案"
JUNG = {
    function: {"strength": score, "evidence": evidence}
    for function, score, evidence in (
        ("Ni", 87, "预判落潮"), ("Ne", 69, "提出两条路线"), ("Si", 71, "记住钟声"), ("Se", 52, "留意蓝印"),
        ("Ti", 80, "比对潮位"), ("Te", 63, "分配船只"), ("Fi", 57, "守住承诺"), ("Fe", 39, "安抚乘客"),
    )
}
OCEAN = {"openness": 82, "conscientiousness": 91, "extraversion": 32, "agreeableness": 65, "neuroticism": 49}
RELATIONSHIP = {
    "relation_type": "秘密搭档", "strength": 73, "is_public": False,
    "left_perception": "把对方当作向导", "right_perception": "怀疑她隐瞒航线",
}
LINE_NAMES = ("寻找码头", "北岸查验", "南岸寻船")
NODE_NOTES = {
    "author_notes": "  第二章留一处回声。\n", "agent_notes": "核实潮位",
    "plot_logic": "钟声先于暗号", "creative_intent": "保留误读的可能性",
}
EDGES = (("辨认暗号", "走暗渠"), ("辨认暗号", "追渡船"), ("走暗渠", "露出石阶"), ("追渡船", "露出石阶"))


def reference(kind, record, relation):
    return {"target_type": kind, "target_id": record["id"], "relation": relation}


def fields(record, *names):
    return {name: record[name] for name in names}


def package_ids(package):
    identifiers = {package["novel"]["id"]}
    for collection in package.values():
        if isinstance(collection, list):
            identifiers.update(item["id"] for item in collection if "id" in item)
    for world_map in package["world_maps"]:
        for group in ("layers", "objects"):
            identifiers.update(item["id"] for item in world_map["document"][group])
    return identifiers


class ProjectJourneyTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(main, "NOVELS", ()))
        stack.enter_context(patch.object(main, "NOTES", ()))
        stack.enter_context(patch.object(main, "WORKERS", set()))
        stack.enter_context(patch.object(main, "REPORT_WORKERS", {}))
        stack.enter_context(patch("backend.app.core.secrets.LOCAL_ENV_FILE", self.root / "unused"))
        for owner, method in (
            (main.SECRET_STORE, "get_for_reference"), (main.SECRET_STORE, "has_for_reference"),
            (main.SECRET_STORE, "set_for_reference"), (main.SECRET_STORE, "delete_for_reference"),
            (main, "generate_text"), (httpx.HTTPTransport, "handle_request"),
            (httpx.AsyncHTTPTransport, "handle_async_request"),
        ):
            guard = stack.enter_context(patch.object(owner, method, side_effect=AssertionError(method)))
            stack.callback(guard.assert_not_called)

    @contextmanager
    def application(self, name):
        path = self.root / f"{name}.sqlite3"
        with ExitStack() as stack:
            stack.enter_context(patch.object(main, "DATABASE", path))
            stack.enter_context(patch.dict(os.environ, {
                "NOVELOS_DATABASE": str(path), "OPENAI_API_KEY": "", "OPENAI_BASE_URL": "",
                "OPENAI_MODEL": "", "OPENAI_API_FORMAT": "",
            }))
            self.client = stack.enter_context(TestClient(main.app))
            yield
            self.assertFalse(main.WORKERS)
            self.assertFalse(main.REPORT_WORKERS)

    def assert_database(self, *novel_ids):
        with main.database() as connection:
            self.assertEqual(connection.execute("PRAGMA foreign_keys").fetchone()[0], 1)
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
            self.assertCountEqual([row[0] for row in connection.execute("SELECT id FROM novels")], novel_ids)

    def request(self, method, path, expected=200, **options):
        response = self.client.request(method, "/api" + path, **options)
        if response.status_code != expected:
            self.fail(f"{method} {path}: expected {expected}, got {response.status_code}: {response.text[:500]}")
        return response.json()

    def get(self, path, **params):
        return self.request("GET", path, params=params)

    def create(self, path, **payload):
        return self.request("POST", path, 201, json=payload)

    def put(self, path, **payload):
        return self.request("PUT", path, json=payload)

    def assert_fields(self, record, **expected):
        self.assertEqual(fields(record, *expected), expected)

    def plan_book(self, novel_id):
        profiles = {}
        for role, name, capabilities in (
            ("editor", "主编", ["read_project", "read_chapters"]),
            ("character", "人物分析", ["read_characters", "read_character_psychology", "read_relationships"]),
            ("world", "世界观", ["read_world"]),
            ("planner", "剧情架构", ["read_story_graph"]),
        ):
            profile = self.create("/agent-studio/agents", novel_id=novel_id, role=role, name=name,
                                  system_prompt="仅用于离线分工：" + name, capabilities=capabilities)
            self.assertCountEqual(profile["capabilities"], capabilities)
            profiles[role] = profile["id"]
        members = [
            {"profile_id": identifier, "responsibility": role,
             "depends_on": [] if role == "editor" else [profiles["editor"]]}
            for role, identifier in profiles.items()
        ]
        team = self.create("/agent-studio/teams", novel_id=novel_id, name="测绘组",
                           leader_profile_id=profiles["editor"], members=members)
        saved, = self.get("/agent-studio/teams", novel_id=novel_id)
        self.assertEqual(saved, team)
        self.assertEqual([fields(member, *members[0]) for member in saved["members"]], members)
        path = f"/novels/{novel_id}/blueprints"
        assignments = {
            "concept": profiles["editor"], "world": profiles["world"], "characters": profiles["character"],
            "plot": profiles["planner"], "chapters": profiles["planner"], "review": profiles["editor"],
        }
        draft = self.create(path, name="测绘方案", idea=PROJECT["description"], profiles=assignments)
        path += "/" + draft["id"]
        self.assert_fields(self.get(path), idea=PROJECT["description"], profiles=assignments, run=None, published=None)
        outline = "作者分章：发现蓝印、兵分两路、潮落会合。"
        drafted = self.put(path + "/modules/chapters", revision=draft["revision"], content=outline, decision="pending")
        publication = {"stages": ["chapters"], "confirm_publish": True}
        self.request("POST", path + "/publish", 409, json=publication | {"revision": drafted["revision"]})
        accepted = self.request("POST", path + "/accept-all", json={"revision": drafted["revision"]})
        published = self.request("POST", path + "/publish", json=publication | {"revision": accepted["revision"]})
        self.assertEqual(published["published"]["modules"], {"chapters": outline})
        self.assertIsNone(published["run"])

    def write_chapters(self, book):
        first, = self.get(book)["chapters"]
        first = self.request("PATCH", f"/chapters/{first['id']}", json={
            "revision": first["revision"], "title": CHAPTERS[0][0], "content": CHAPTERS[0][1], "status": "已完成",
        })
        second, third = [self.create(book + "/chapters", title=title, content=content, source="manual")
                         for title, content in CHAPTERS[1:]]
        path = f"/chapters/{third['id']}"
        original, = self.get(path + "/history")
        version = f"{path}/versions/{original['id']}"
        self.put(version + "/mark", label="退潮结局", revision=third["revision"])
        change = {"title": third["title"], "revision": third["revision"], "content": ALTERNATE, "summary": "另试涨潮"}
        revised = self.request("PATCH", path, json=change)
        self.request("POST", version + "/restore", 409, json={"revision": third["revision"]})
        restored = self.request("POST", version + "/restore", json={"revision": revised["revision"]})
        self.assert_fields(restored, content=CHAPTERS[2][1], revision=3)
        return first, second, restored

    def create_cast(self, book, chapters):
        first, second, third = chapters
        pier = self.create(book + "/entities", kind="地点", name="旧码头", content="退潮才可见的石阶")
        guide = self.create(book + "/entities", kind="角色", name="周砚", content="摆渡人",
                            character_profile={"occupation": "船长", "role": "向导"})
        hero = self.create(
            book + "/entities", name="阿岚", kind="角色", content="试绘员", status="已确认", tags=["测绘局"],
            character_profile={"occupation": "学徒", "role": "主角", "secret": "偷藏蓝印", "aliases": ["小岚"]},
            relationships=[reference("entity", pier, "故乡"), reference("chapter", first, "初登场")],
            jung={"functions": JUNG, "preference": "先观察后行动"},
            ocean={trait: {"score": score, "evidence": "逐一比对潮位", "chapter_id": second["id"]}
                   for trait, score in OCEAN.items()},
        )
        path = f"/characters/{hero['id']}"
        self.put(path + "/state", revision=0, mental_state="戒备", location_entity_id=pier["id"],
                 trigger_chapter_id=second["id"], next_appearance_chapter_id=third["id"])
        self.create(path + "/knowledge", title="向导知道暗渠", target_type="entity", target_id=guide["id"],
                    awareness="suspected", certainty=65, source_chapter_id=first["id"])
        self.create(path + "/appearances", chapter_id=second["id"], role_in_scene="领路", summary="测量潮位")
        relation = self.create(book + "/character-relationships", left_character_id=hero["id"],
                               right_character_id=guide["id"], **RELATIONSHIP)
        self.assert_fields(relation, left_name="阿岚", right_name="周砚")
        return hero, pier

    def draw_map(self, book, hero, pier, first):
        marker = {
            "id": "marker-pier", "name": "潮位点", "kind": "marker", "x": 120, "y": 80, "layer_id": "layer-bay",
            "bindings": [reference("entity", pier, "坐标"), reference("entity", hero, "勘察者"),
                         reference("chapter", first, "首次标注")],
        }
        document = {"width": 1200, "height": 800, "objects": [marker],
                    "layers": [{"id": "layer-bay", "name": "海湾", "kind": "geography"}]}
        return self.create(book + "/maps", name="旧海图", document=document)

    def outline_plot(self, book, hero, pier, chapters):
        first, second, third = chapters
        lines = [self.create(book + "/plot-lines", name=name, position=position, kind="支线" if position else "主线")
                 for position, name in enumerate(LINE_NAMES)]
        bell = self.create(book + "/story-events", title="钟响", world_time="落潮前", world_time_order=1,
                           narrative_order=2, narrative_mode="flashback", author_time="修订日",
                           references=[reference("entity", hero, "听见"), reference("chapter", first, "记述")])
        landing = self.create(book + "/story-events", title="靠岸", world_time="退潮时", world_time_order=2,
                              narrative_order=1, references=[reference("entity", pier, "发生地"),
                                                             reference("chapter", third, "记述")])
        timeline = self.create(book + "/timelines", name="潮汐线", kind="plotline", scope_id=lines[0]["id"])
        self.put(f"/timelines/{timeline['id']}/events", revision=timeline["revision"], event_ids=[bell["id"], landing["id"]])
        clue = self.create(book + "/foreshadowing", title="蓝印", setup_chapter_id=first["id"], setup_paragraph=2,
                           planned_resolution_chapter_id=third["id"], true_meaning="旧码头的位置", importance=5,
                           links=[reference("entity", hero, "保管"), reference("story_event", bell, "提示"),
                                  reference("timeline", timeline, "回收顺序")])
        references = [reference("entity", hero, "发现者"), reference("chapter", first, "开篇"),
                      reference("story_event", bell, "触发"), reference("timeline", timeline, "时序"),
                      reference("foreshadowing", clue, "埋设")]
        opening = {"title": "听见暗号", "summary": "只有钟响", "kind": "开端", "references": references, **NODE_NOTES}
        nodes = []
        for payload, memberships in (
            (opening, lines[:1]),
            ({"title": "走暗渠", "kind": "转折", "references": [reference("chapter", second, "北上")]}, lines[:2]),
            ({"title": "追渡船", "kind": "冲突", "references": [reference("entity", pier, "南下")]}, lines[::2]),
            ({"title": "露出石阶", "kind": "结局", "references": [reference("chapter", third, "汇合")]}, lines[:1]),
        ):
            node = self.create(book + "/plot-nodes", **payload)
            nodes.append(self.put(f"/plot-nodes/{node['id']}/plot-lines", revision=node["revision"],
                                  plot_line_ids=[line["id"] for line in memberships]))
        root, north, south, end = nodes
        condition = {"op": "equals", "field": "reference.target_id", "value": hero["id"]}
        route = {"source": root["id"], "target": north["id"], "kind": "条件", "condition_expression": condition}
        edge = self.create(book + "/plot-edges", **route, condition="测绘员在场")
        for source, target in ((root, south), (north, end), (south, end)):
            self.create(book + "/plot-edges", source=source["id"], target=target["id"])
        route["condition_expression"] = {"op": "all", "items": [
            condition, {"op": "equals", "field": "node.status", "value": "已完成"},
        ]}
        self.put(f"/plot-edges/{edge['id']}", **route, revision=edge["revision"], condition="测绘员找到蓝印")
        self.assert_condition(book, edge, False)
        return root, opening

    def assert_condition(self, book, edge, expected):
        evaluations = self.get(book + "/plot-graph/evaluation")["evaluations"]
        conditional, = [item for item in evaluations if item["has_condition"]]
        self.assert_fields(conditional, edge_id=edge["id"], source=edge["source"], target=edge["target"])
        self.assertIs(conditional["satisfied"], expected)

    def build_project(self):
        novel = self.create("/novels", **PROJECT)
        self.assert_fields(novel, **PROJECT, chapter_count=1)
        book = f"/novels/{novel['id']}"
        self.plan_book(novel["id"])
        chapters = self.write_chapters(book)
        hero, pier = self.create_cast(book, chapters)
        chart = self.draw_map(book, hero, pier, chapters[0])
        root, opening = self.outline_plot(book, hero, pier, chapters)
        edit = {
            "name": "林岚", "kind": "角色", "content": "独立测绘员", "revision": hero["revision"],
            "character_profile": hero["character_profile"] | {"occupation": "测绘师"},
        }
        changed = self.put(f"/entities/{hero['id']}", **edit)
        self.assert_fields(changed, id=hero["id"], revision=2, name="林岚")
        relation, = self.get(book + "/character-relationships")
        self.assert_fields(relation, left_name="林岚", left_character_id=hero["id"], **RELATIONSHIP)
        path = f"/plot-nodes/{root['id']}"
        linked = self.get(path)
        self.assertEqual([item["target_name"] for item in linked["references"] if item["target_type"] == "entity"], ["林岚"])
        map_path = f"/maps/{chart['id']}"
        document = self.get(map_path)["document"]
        marker, = document["objects"]
        marker["x"] = 245
        marker["bindings"].append(reference("chapter", chapters[2], "复测"))
        self.put(map_path, revision=chart["revision"], name="校订海图", document=document)
        update = opening | {"title": "辨认暗号", "summary": "钟响后林岚发现蓝印", "status": "已完成",
                            "plot_logic": "蓝印证实暗号",
                            "revision": root["revision"], "position": {"x": 110, "y": 230}}
        changed = self.put(path, **update)
        self.assert_fields(changed, id=root["id"], revision=root["revision"] + 1)
        self.request("PUT", path, 409, json=update | {"title": "过期稿"})
        other = self.create("/novels", title=OTHER_TITLE)
        foreign = self.create(f"/novels/{other['id']}/entities", kind="角色", name="另一位测绘员", content=OTHER_TITLE)
        self.request("PUT", path, 422, json=update | {
            "revision": changed["revision"], "references": [reference("entity", foreign, "误接")],
        })
        self.assertEqual(self.get(path), changed)
        self.assert_database(novel["id"], other["id"])
        return novel["id"], other["id"]

    def assert_chapters(self, novel):
        chapters = novel["chapters"]
        self.assertEqual([(chapter["title"], chapter["content"]) for chapter in chapters], list(CHAPTERS))
        self.assertEqual([chapter["status"] for chapter in chapters], ["已完成", "草稿", "草稿"])
        for position, (chapter, revision) in enumerate(zip(chapters, (2, 1, 3), strict=True)):
            self.assert_fields(chapter, novel_id=novel["id"], position=position, revision=revision)
            versions = self.get(f"/chapters/{chapter['id']}/history")
            self.assertEqual([item["revision"] for item in versions], list(range(revision, 0, -1)))
            self.assertTrue(all(item["chapter_id"] == chapter["id"] for item in versions))
            self.assert_fields(versions[0], **fields(chapter, "title", "content", "status"))
            if position == 2:
                self.assert_fields(versions[0], source="restore", content=CHAPTERS[2][1])
                self.assert_fields(versions[1], content=ALTERNATE, summary="另试涨潮", source="editor")
                self.assert_fields(versions[2], content=CHAPTERS[2][1], label="退潮结局", source="manual")

    def assert_cast(self, book, novel):
        first, second, third = novel["chapters"]
        self.assertCountEqual([item["name"] for item in novel["entities"]], ["林岚", "周砚", "旧码头"])
        entities = {item["name"]: item for item in novel["entities"]}
        hero, guide, pier = entities["林岚"], entities["周砚"], entities["旧码头"]
        self.assert_fields(guide["character_profile"], role="向导", occupation="船长")
        self.assert_fields(pier, kind="地点", content="退潮才可见的石阶")
        self.assert_fields(hero, content="独立测绘员", kind="角色", revision=2, tags=["测绘局"], status="已确认")
        version, = self.get(f"/entities/{hero['id']}/versions")
        previous = version["snapshot"]
        self.assert_fields(previous, id=hero["id"], revision=1, name="阿岚", content="试绘员")
        for person, occupation in ((hero, "测绘师"), (previous, "学徒")):
            self.assert_fields(person, novel_id=novel["id"], relationships=[
                reference("entity", pier, "故乡") | {"evidence": ""}, reference("chapter", first, "初登场") | {"evidence": ""},
            ])
            self.assert_fields(person["character_profile"], role="主角", occupation=occupation, secret="偷藏蓝印", aliases=["小岚"])
            self.assert_fields(person["jung"], functions=JUNG, preference="先观察后行动")
            for trait, score in OCEAN.items():
                self.assert_fields(person["ocean"][trait], score=score, evidence="逐一比对潮位", chapter_id=second["id"])
        relation, = self.get(book + "/character-relationships")
        self.assert_fields(relation, novel_id=novel["id"], left_character_id=hero["id"], right_character_id=guide["id"],
                           left_name="林岚", right_name="周砚", revision=1, **RELATIONSHIP)
        workspace = self.get(f"/characters/{hero['id']}/workspace")
        self.assert_fields(workspace, character=hero, relationships=[relation], reports=[])
        self.assertEqual(self.get(f"/characters/{guide['id']}/workspace")["relationships"], [relation])
        state = workspace["state"]
        knowledge, = workspace["knowledge"]
        appearance, = workspace["appearances"]
        self.assert_fields(state, mental_state="戒备", location_entity_id=pier["id"], trigger_chapter_id=second["id"],
                           next_appearance_chapter_id=third["id"])
        self.assert_fields(knowledge, target_type="entity", target_id=guide["id"], source_chapter_id=first["id"],
                           title="向导知道暗渠", awareness="suspected", certainty=65)
        self.assert_fields(appearance, chapter_id=second["id"], role_in_scene="领路", summary="测量潮位")
        records = {"knowledge": knowledge, "appearance": appearance, "relationship": relation, "state": state}
        self.assertCountEqual([item["record_type"] for item in workspace["history"]], records.keys())
        for item in workspace["history"]:
            current = records[item["record_type"]]
            self.assert_fields(item, record_id=current["id"], revision=1)
            self.assert_fields(item["snapshot"], id=current["id"], revision=1)
            self.assert_fields(current, **item["snapshot"])
        return hero, pier

    def assert_map(self, book, hero, pier, chapters):
        summary, = self.get(book + "/maps")
        self.assert_fields(summary, novel_id=hero["novel_id"], name="校订海图", revision=2, object_count=1, layer_count=1)
        path = f"/maps/{summary['id']}"
        current = self.get(path)["document"]
        version, = self.get(path + "/versions")
        self.assert_fields(version, revision=1, name="旧海图", map_id=summary["id"], source="update")
        previous = self.get(f"{path}/versions/{version['id']}")["document"]
        layer, = current["layers"]
        marker, = current["objects"]
        self.assert_fields(layer, kind="geography", name="海湾")
        self.assert_fields(marker, name="潮位点", layer_id=layer["id"], kind="marker", x=245, y=80)
        bindings = [reference("entity", pier, "坐标"), reference("entity", hero, "勘察者"),
                    reference("chapter", chapters[0], "首次标注"), reference("chapter", chapters[2], "复测")]
        self.assertEqual(marker["bindings"], [binding | {"evidence": ""} for binding in bindings])
        old_marker = marker | {"x": 120, "bindings": marker["bindings"][:3]}
        self.assertEqual(previous, current | {"objects": [old_marker]})
        for entity, relation in ((hero, "勘察者"), (pier, "坐标")):
            impact = self.get(f"/entities/{entity['id']}/impact")
            link, = impact["map_references"]
            self.assert_fields(link, map_id=summary["id"], object_id=marker["id"], relation=relation, source_revision=2)

    def assert_events(self, book, hero, pier, chapters, main_line):
        timeline, = self.get(book + "/timelines")
        self.assert_fields(timeline, novel_id=hero["novel_id"], name="潮汐线", kind="plotline", scope_id=main_line["id"], revision=2)
        bell, landing = timeline["events"]
        self.assertCountEqual(self.get(book + "/story-events"), [bell, landing])
        self.assert_fields(bell, title="钟响", world_time="落潮前", world_time_order=1, narrative_order=2,
                           narrative_mode="flashback", author_time="修订日")
        self.assert_fields(landing, title="靠岸", world_time="退潮时", world_time_order=2, narrative_order=1)
        for event, entity, chapter, relation in ((bell, hero, chapters[0], "听见"), (landing, pier, chapters[2], "发生地")):
            self.assert_fields(event, novel_id=hero["novel_id"], revision=1)
            self.assertCountEqual(event["references"], [
                reference("entity", entity, relation) | {"target_name": entity["name"], "evidence": ""},
                reference("chapter", chapter, "记述") | {"target_name": chapter["title"], "evidence": ""},
            ])
        clue, = self.get(book + "/foreshadowing")
        self.assert_fields(clue, novel_id=hero["novel_id"], revision=1, setup_chapter_title=chapters[0]["title"])
        self.assert_fields(clue, title="蓝印", true_meaning="旧码头的位置", importance=5, setup_chapter_id=chapters[0]["id"],
                           setup_paragraph=2, planned_resolution_chapter_id=chapters[2]["id"],
                           planned_resolution_chapter_title=chapters[2]["title"], status="open", is_overdue=False)
        self.assertCountEqual(clue["links"], [
            reference("entity", hero, "保管") | {"target_name": "林岚"},
            reference("story_event", bell, "提示") | {"target_name": "钟响"},
            reference("timeline", timeline, "回收顺序") | {"target_name": "潮汐线"},
        ])
        return bell, timeline, clue

    def assert_project(self, novel_id, title):
        book = f"/novels/{novel_id}"
        novel = self.get(book)
        self.assert_fields(novel, **(PROJECT | {"title": title}), id=novel_id, chapter_count=3, completed_chapters=1)
        self.assert_chapters(novel)
        hero, pier = self.assert_cast(book, novel)
        chapters = novel["chapters"]
        self.assert_map(book, hero, pier, chapters)
        graph = self.get(book + "/plot-graph")
        self.assertEqual(graph["novel_id"], novel_id)
        lines = graph["plot_lines"]
        self.assertEqual([line["name"] for line in lines], list(LINE_NAMES))
        for position, line in enumerate(lines):
            self.assert_fields(line, novel_id=novel_id, position=position, kind="支线" if position else "主线",
                               node_count=1 if position else 4)
        bell, timeline, clue = self.assert_events(book, hero, pier, chapters, lines[0])
        nodes = {node["title"]: node for node in graph["nodes"]}
        self.assertCountEqual([node["title"] for node in graph["nodes"]], ["辨认暗号", "走暗渠", "追渡船", "露出石阶"])
        root = nodes["辨认暗号"]
        self.assert_fields(root, **(NODE_NOTES | {"plot_logic": "蓝印证实暗号"}))
        self.assert_fields(root, summary="钟响后林岚发现蓝印", position={"x": 110, "y": 230}, status="已完成", kind="开端")
        for node, memberships, targets in (
            (root, lines[:1], [("entity", hero, "发现者"), ("chapter", chapters[0], "开篇"),
                               ("story_event", bell, "触发"), ("timeline", timeline, "时序"), ("foreshadowing", clue, "埋设")]),
            (nodes["走暗渠"], lines[:2], [("chapter", chapters[1], "北上")]),
            (nodes["追渡船"], lines[::2], [("entity", pier, "南下")]),
            (nodes["露出石阶"], lines[:1], [("chapter", chapters[2], "汇合")]),
        ):
            self.assert_fields(node, novel_id=novel_id, revision=3 if node is root else 2)
            self.assertEqual([line["id"] for line in node["plot_lines"]], [line["id"] for line in memberships])
            self.assertCountEqual(
                [fields(item, "target_type", "target_id", "relation", "target_name") for item in node["references"]],
                [reference(kind, target, relation) | {"target_name": target.get("name") or target["title"]}
                 for kind, target, relation in targets],
            )
        self.assertCountEqual([(edge["source_title"], edge["target_title"]) for edge in graph["edges"]], EDGES)
        for edge in graph["edges"]:
            self.assert_fields(edge, novel_id=novel_id, source=nodes[edge["source_title"]]["id"],
                               target=nodes[edge["target_title"]]["id"])
        route, = [edge for edge in graph["edges"] if edge["kind"] == "条件"]
        self.assert_fields(route, source=root["id"], target=nodes["走暗渠"]["id"], revision=2, condition="测绘员找到蓝印",
                           condition_expression={"op": "all", "items": [
                               {"op": "equals", "field": "reference.target_id", "value": hero["id"]},
                               {"op": "equals", "field": "node.status", "value": "已完成"},
                           ]})
        self.assert_condition(book, route, True)
        self.assert_fields(self.get(book + "/plot-graph/analysis"), root_node_ids=[root["id"]],
                           terminal_node_ids=[nodes["露出石阶"]["id"]], unreachable_node_ids=[], cycle_node_ids=[])
        history = self.get(f"/plot-nodes/{root['id']}/history")
        self.assertEqual([item["revision"] for item in history], [2, 1])
        for item in history:
            self.assert_fields(item, novel_id=novel_id, node_id=root["id"], title="听见暗号", summary="只有钟响", status="草稿")
        prior, = self.get(f"/plot-edges/{route['id']}/history")
        self.assert_fields(prior, novel_id=novel_id, edge_id=route["id"], revision=1, condition="测绘员在场",
                           source_node=root["id"], target_node=nodes["走暗渠"]["id"])
        return root, route, hero

    def download(self, novel_id, kind):
        response = self.client.get(f"/api/novels/{novel_id}/backup", params={"format": kind})
        self.assertEqual(response.status_code, 200, response.content[:240])
        self.assertEqual(response.headers["content-type"], "application/" + kind)
        self.assertIn("attachment", response.headers["content-disposition"])
        return response.content

    def check_archive(self, raw, project):
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            archived = json.loads(archive.read("project.json"))
            self.assert_fields(manifest, format="novelos-project-archive", schema_version=1,
                               project_version=project["version"], project_format=project["format"],
                               exported_at=archived["exported_at"])
            self.assertEqual(archived, project | {"exported_at": archived["exported_at"]})
            self.assertCountEqual(archive.namelist(), ["manifest.json", *manifest["files"]])
            self.assertIn("project.json", manifest["files"])
            for path, metadata in manifest["files"].items():
                data = archive.read(path)
                self.assert_fields(metadata, size=len(data), sha256=hashlib.sha256(data).hexdigest())
            paths = sorted(set(manifest["files"]) - {"project.json"})
            self.assertEqual(len(paths), len(CHAPTERS))
            for number, (path, (title, content)) in enumerate(zip(paths, CHAPTERS, strict=True), 1):
                self.assertTrue(path.startswith(f"chapters/{number:04d}-") and path.endswith(".md"))
                self.assertEqual(archive.read(path).decode("utf-8"), f"## {title}\n\n{content}\n")

    def restore_history(self, book, root, edge, hero):
        node_path = f"/plot-nodes/{root['id']}/history"
        versions = self.get(node_path)
        restored = self.request("POST", f"{node_path}/{versions[0]['id']}/restore",
                                json={"expected_revision": root["revision"]})
        self.assert_fields(restored, id=root["id"], title="听见暗号", summary="只有钟响", revision=4,
                           status="草稿", plot_lines=root["plot_lines"], **NODE_NOTES)
        keys = ("target_id", "target_type", "target_name", "relation")
        self.assertCountEqual([fields(item, *keys) for item in restored["references"]],
                              [fields(item, *keys) for item in root["references"]])
        self.assertEqual(self.get(node_path)[1:], versions)
        self.assert_condition(book, edge, False)
        edge_path = f"/plot-edges/{edge['id']}/history"
        prior, = self.get(edge_path)
        changed = self.request("POST", f"{edge_path}/{prior['id']}/restore", json={"expected_revision": edge["revision"]})
        self.assert_fields(changed, id=edge["id"], revision=3, source=root["id"], target=edge["target"],
                           condition="测绘员在场", source_title="听见暗号",
                           condition_expression={"op": "equals", "field": "reference.target_id", "value": hero["id"]})
        self.assertEqual(self.get(edge_path)[1:], [prior])
        self.assert_condition(book, changed, True)
        third = self.get(book)["chapters"][2]
        path = f"/chapters/{third['id']}"
        versions = self.get(path + "/history")
        self.request("POST", f"{path}/versions/{versions[1]['id']}/restore", json={"revision": third["revision"]})
        self.assert_fields(self.get(book)["chapters"][2], id=third["id"], revision=4, content=ALTERNATE)
        latest, *retained = self.get(path + "/history")
        self.assert_fields(latest, revision=4, content=ALTERNATE, source="restore")
        self.assertEqual(retained, versions)

    def restore_character_and_map(self, book, root, hero):
        path = f"/entities/{hero['id']}/versions"
        original, = self.get(path)
        restored = self.request("POST", f"{path}/{original['id']}/restore", json={"revision": hero["revision"]})
        self.assert_fields(restored, id=hero["id"], revision=3, name="阿岚", content="试绘员", jung=hero["jung"],
                           ocean=hero["ocean"], relationships=hero["relationships"])
        displaced, retained = self.get(path)
        self.assertEqual(retained, original)
        self.assertEqual(displaced["snapshot"], hero)
        relation, = self.get(book + "/character-relationships")
        self.assert_fields(relation, left_character_id=hero["id"], left_name="阿岚", right_name="周砚", **RELATIONSHIP)
        node = self.get(f"/plot-nodes/{root['id']}")
        link, = [item for item in node["references"] if item["target_type"] == "entity"]
        self.assert_fields(link, target_id=hero["id"], target_name="阿岚", relation="发现者")

        chart, = self.get(book + "/maps")
        path = f"/maps/{chart['id']}/versions"
        original, = self.get(path)
        previous = self.get(f"{path}/{original['id']}")
        restored = self.request("POST", f"{path}/{original['id']}/restore", json={"revision": chart["revision"]})
        self.assert_fields(restored, revision=3, name="旧海图", document=previous["document"])
        displaced, retained = self.get(path)
        self.assertEqual(retained, original)
        self.assert_fields(displaced, revision=2, name="校订海图", source="restore", restored_from_revision=1)
        marker, = restored["document"]["objects"]
        impact, = self.get(f"/entities/{hero['id']}/impact")["map_references"]
        self.assert_fields(impact, map_id=chart["id"], object_id=marker["id"], relation="勘察者", source_revision=3)

    def assert_source_audit(self, project, root, hero):
        novel_id = project["novel"]["id"]
        events = self.get("/audit-events", novel_id=novel_id, limit=200)
        self.assertTrue(all(item["details"]["novel_id"] == novel_id for item in events))
        actions = [(item["action"], item["target_id"], item["details"].get("revision")) for item in events]
        self.assertEqual(actions.count(("backup.exported", novel_id, None)), 2)
        for action, target in (
            ("chapter.restored", project["chapters"][2]), ("worldbuilding.updated", hero),
            ("world_map.updated", project["world_maps"][0]), ("story_plot_node.updated", root),
        ):
            self.assertEqual(actions.count((action, target["id"], target["revision"])), 1)
        return events

    def test_project_journey_from_blank_book_to_independent_json_and_zip_restores(self):
        counts = {
            "blueprints": 1, "chapters": 3, "chapter_versions": 6, "entities": 3, "entity_versions": 1,
            "world_maps": 1, "world_map_versions": 1, "story_events": 2, "story_timelines": 1,
            "plot_nodes": 4, "plot_lines": 3, "plot_node_lines": 6, "plot_node_references": 8,
            "plot_edges": 4, "plot_node_versions": 5, "plot_edge_versions": 1, "foreshadowings": 1,
            "agent_profiles": 4, "agent_teams": 1, "agent_placeholders": 0, "workflows": 0,
        }
        with self.application("source"):
            self.assert_database()
            novel_id, other_id = self.build_project()
            root, edge, hero = self.assert_project(novel_id, PROJECT["title"])
            exports = {kind: self.download(novel_id, kind) for kind in ("json", "zip")}
            project = json.loads(exports["json"])
            self.assert_fields(project, format="novelos-project-backup", version=31)
            self.assert_fields(project["novel"], id=novel_id, title=PROJECT["title"])
            self.check_archive(exports["zip"], project)
            for excluded in (other_id, OTHER_TITLE, "另一位测绘员", "仅用于离线分工", "profiles_json", "grants_json"):
                self.assertNotIn(excluded.encode(), exports["json"])
            sizes = {key: len(value) for key, value in project.items() if isinstance(value, list)}
            self.assert_fields(sizes, **counts, character_states=1, character_knowledge=1, character_appearances=1,
                               character_relationships=1, character_domain_versions=5, story_event_references=4,
                               story_timeline_events=2, foreshadowing_links=3)
            audit = self.assert_source_audit(project, root, hero)
            for private in (other_id, "偷藏蓝印", "预判落潮", "雾里传来三次钟响", ALTERNATE, "钟响后林岚发现蓝印"):
                self.assertNotIn(private, json.dumps(audit, ensure_ascii=False))

        used_ids = package_ids(project)
        copies = []
        for kind, raw in exports.items():
            with self.subTest(format=kind), self.application(kind):
                self.assert_database()
                options = {"content": raw, "headers": {"Content-Type": "application/" + kind}}
                preview = self.request("POST", "/backups/preview", **options)
                self.assert_fields(preview, **counts, title=PROJECT["title"], version=31, same_title_count=0,
                                   same_title_projects=[], restore_mode="new_copy")
                self.assert_database()
                restored = self.request("POST", "/backups/restore", 201, **options)
                copy_id = restored["id"]
                copies.append(copy_id)
                self.assertEqual(restored["title"], f"{PROJECT['title']}（恢复副本）")
                self.assert_database(copy_id)
                for path in (f"/novels/{novel_id}", f"/plot-nodes/{root['id']}", f"/plot-edges/{edge['id']}",
                             f"/characters/{hero['id']}/workspace", f"/maps/{project['world_maps'][0]['id']}"):
                    self.request("GET", path, 404)
                book = f"/novels/{copy_id}"
                draft, = self.get(book + "/blueprints")
                original, = project["blueprints"]
                self.assertNotIn(draft["id"], used_ids)
                self.assertEqual(draft, original | {
                    "id": draft["id"], "novel_id": copy_id, "profiles": dict.fromkeys(STAGES, ""), "run": None,
                })
                self.assertTrue(draft["published"]["modules"]["chapters"].startswith("作者分章："))
                self.request("POST", f"{book}/blueprints/{draft['id']}/generate", 409,
                             json={"revision": draft["revision"], "confirm_run": True})
                team, = self.get("/agent-studio/teams", novel_id=copy_id)
                self.assert_fields(team, name="测绘组", novel_id=copy_id)
                leader, *members = team["members"]
                self.assertEqual(leader["profile_id"], team["leader_profile_id"])
                self.assertEqual([member["depends_on"] for member in members], [[leader["profile_id"]]] * 3)
                profiles = self.get("/agent-studio/agents", novel_id=copy_id)
                self.assertCountEqual([member["profile_id"] for member in team["members"]], [p["id"] for p in profiles])
                self.assertFalse(any(p["enabled"] or p["capabilities"] or p["session_memory_enabled"] for p in profiles))
                imported, = self.get("/audit-events", novel_id=copy_id)
                self.assert_fields(imported, action="backup.restored", target_id=copy_id)
                copy_root, copy_edge, copy_hero = self.assert_project(copy_id, restored["title"])
                backup = self.get(book + "/backup")
                self.assertEqual({key: len(value) for key, value in backup.items() if isinstance(value, list)}, sizes)
                fresh_ids = package_ids(backup)
                self.assertEqual(len(fresh_ids), len(package_ids(project)))
                self.assertTrue(fresh_ids.isdisjoint(used_ids))
                encoded = json.dumps(backup, ensure_ascii=False)
                for identifier in used_ids:
                    self.assertNotIn(identifier, encoded)
                used_ids.update(fresh_ids)
                self.restore_history(book, copy_root, copy_edge, copy_hero)
                self.restore_character_and_map(book, copy_root, copy_hero)
                self.assert_database(copy_id)

        with self.application("source"):
            self.assert_database(novel_id, other_id)
            self.assertEqual(self.assert_project(novel_id, PROJECT["title"]), (root, edge, hero))
            self.assertEqual(self.get("/audit-events", novel_id=novel_id, limit=200), audit)
            for copy_id in copies:
                self.request("GET", f"/novels/{copy_id}", 404)
            unchanged = json.loads(self.download(novel_id, "json"))
            self.assertEqual(unchanged, project | {"exported_at": unchanged["exported_at"]})
