import json
import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from typing import get_args
from unittest.mock import patch

from sqlalchemy import select

from backend import test_blueprint_adoption
from backend.app.models import StoryPlotNodePlotLine
from backend.app.repositories.writing import AuditRepository
from backend.app.schemas.plot import PlotNodeKind, PlotNodeLevel
from backend.app.services.blueprint_entries import parse_entries


def node_section(name="灯灭", lines=None, kind="转折", level="A", summary="灯塔突然熄灭。"):
    body = f"## 剧情节点｜{name}\n节点类型：{kind}\n等级：{level}\n说明：{summary}"
    return body if lines is None else body + f"\n剧情线：{lines}"


class NodeEntryTests(unittest.TestCase):
    def test_node_fields_are_distinct_from_plot_lines_and_ignore_fences(self):
        body = (
            "  节点类型 : 转折 \r\n~~~~示例\r\n## 支线｜伪造\r\n等级：D\r\n~~~~\r\n"
            "等级：A\r\n说明： 灯塔熄灭，时间是 22:10。 \r\n\r\n剧情线: 归港 、 迷案, 失踪，旧梦"
        )
        source = f"## 主线｜归港\n说明：返航。\n## 剧情节点 | 灯灭\r\n{body}\n## 旧梦\n支线正文"
        items, warnings = parse_entries({"plot": source})
        self.assertEqual(warnings, [])
        self.assertEqual([(item["key"], item["kind"]) for item in items], [
            ("plot-1", "主线"), ("plot-2", "剧情节点"), ("plot-3", "支线"),
        ])
        self.assertEqual(items[1], {
            "key": "plot-2", "stage": "plot", "kind": "剧情节点", "name": "灯灭", "content": body, "blocked": None,
            "fields": {"节点类型": "转折", "等级": "A", "说明": "灯塔熄灭，时间是 22:10。", "剧情线": "归港、迷案、失踪、旧梦"},
        })
        for stage in ("characters", "world"):
            self.assertEqual(parse_entries({stage: node_section()})[0], [])

    def test_invalid_sections_warn_in_isolation_and_never_fall_back_to_lines(self):
        invalid = [
            "## 剧情节点\n正文", "## 剧情节点：灯灭\n正文", "## 剧情节点｜灯灭｜后续\n正文",
            "## 灯灭\n节点类型：转折\n等级：A\n说明：灯灭", "## 支线｜误标\n- 节点类型：开端",
            "## 剧情节点｜灯灭\n节点类型：冲突\n等级：B\n~~~\n说明：藏在围栏中\n~~~",
            "## 剧情节点｜灯灭\n说明：无类型\n等级：S", "## 剧情节点｜灯灭\n节点类型：转折\n说明：无等级",
            node_section(""), node_section("灯\x00灭"), node_section("名" * 161), node_section(summary="文" * 12001),
            node_section(kind="主线"), node_section(level="a"), node_section(level="S级"), node_section(summary=" "),
            node_section(summary="标题\x00错误"), node_section(summary="灯灭 剧情线：偷渡"),
        ]
        invalid.extend(node_section(lines=value) for value in (
            "", "甲、", "甲，，乙", "甲、 甲", "One, ONE", "线" * 121, "、".join(map(str, range(101))),
        ))
        invalid.extend(node_section(lines="归港") + "\n" + extra for extra in (
            "多余文字", "节点类型：转折", "等级：B", "说明：灯灭", "剧情线：另一条", "连线：出海", "作者备注：保留",
        ))
        for source in invalid:
            with self.subTest(source=source[:50]):
                items, warnings = parse_entries({"plot": source + "\n## 支线｜有效\n保留"})
                self.assertEqual([(item["key"], item["name"]) for item in items], [("plot-2", "有效")])
                self.assertEqual(len(warnings), 1)
                self.assertIn("跳过", warnings[0])

    def test_schema_kinds_levels_and_exact_limits(self):
        sections = [node_section(kind=kind, level=level) for kind in get_args(PlotNodeKind) for level in get_args(PlotNodeLevel)]
        items, warnings = parse_entries({"plot": "\n".join(sections)})
        self.assertEqual(warnings, [])
        self.assertEqual(len(items), len(sections))
        names = "、".join("线" * 118 + f"{index:02}" for index in range(100))
        source = node_section("节" * 160, names, summary="字" * 12000)
        items, warnings = parse_entries({"plot": source})
        self.assertEqual(warnings, [])
        self.assertEqual(items[0]["fields"]["剧情线"], names)


class BlueprintNodeTests(unittest.TestCase):
    def setUp(self):
        self.api = test_blueprint_adoption.BlueprintAdoptionTests()
        self.addCleanup(self.api.doCleanups)
        self.api.setUp()
        self.url = self.api.adoption
        self.graph = self.api.book + "/plot-graph"

    def line(self, name, book=None):
        return self.api.post((book or self.api.book) + "/plot-lines", {"name": name}, 201)

    def test_explicit_selection_creates_only_r1_nodes_with_initial_memberships_and_no_history(self):
        lines = [self.line(name) for name in ("迷案", "返航")]
        sections = [node_section(lines="返航、迷案", summary="私人密文"), node_section("孤岛"), node_section("未选")]
        preview = self.api.publish(plot="\n".join(sections))
        self.assertEqual(self.api.preview(), preview)
        first, second, ignored = preview["items"]
        self.assertTrue(all(item["blocked"] is None for item in preview["items"]))
        self.assertEqual(first["fields"], {"节点类型": "转折", "等级": "A", "说明": "私人密文", "剧情线": "返航、迷案"})
        self.assertNotIn("剧情线", second["fields"])
        for item in preview["items"]:
            self.assertRegex(item["key"], r"^node-[0-9a-f]{64}$")
        request = self.api.selection(preview, second["key"], first["key"])
        for invalid in ({"keys": ["plot-1"]}, {"confirm_create": False}, {"keys": [first["key"], first["key"]]},
                        {"fields": first["fields"]}, {"plot_line_ids": [lines[0]["id"]]}):
            self.api.post(self.url, request | invalid, 422)
        self.assertEqual(self.api.get(self.graph)["nodes"], [])
        receipt = self.api.post(self.url, request)["created"]
        graph = self.api.get(self.graph)
        self.assertEqual(graph["edges"], [])
        self.assertEqual(len(graph["nodes"]), 2)
        nodes = {node["title"]: node for node in graph["nodes"]}
        self.assertEqual(receipt, [
            {"id": nodes[item["name"]]["id"], "key": item["key"], "kind": "剧情节点", "name": item["name"]}
            for item in (second, first)
        ])
        self.assertNotIn(ignored["name"], nodes)
        self.assertNotEqual(nodes["孤岛"]["position"], nodes["灯灭"]["position"])
        self.assertEqual(nodes["孤岛"]["plot_lines"], [])
        self.assertEqual(nodes["灯灭"]["summary"], "私人密文")
        self.assertCountEqual(nodes["灯灭"]["plot_lines"], [line | {"node_count": 1} for line in lines])
        self.assertEqual(graph["plot_lines"], nodes["灯灭"]["plot_lines"])
        for node in nodes.values():
            self.assertEqual((node["revision"], node["kind"], node["level"], node["status"]), (1, "转折", "A", "草稿"))
            self.assertEqual(node["references"], [])
            self.assertEqual(self.api.get(f"/api/plot-nodes/{node['id']}/history"), [])
        self.assertEqual(self.api.get(self.api.url), self.api.blueprint)
        audit = self.api.audit()
        self.assertNotIn("私人密文", json.dumps(audit, ensure_ascii=False))
        self.assertCountEqual([event["action"] for event in audit if event["action"].startswith("story_plot_node.")],
                              ["story_plot_node.created"] * 2)
        self.api.post(self.url, request, 409)
        self.assertEqual(self.api.audit(), audit)

    def test_lines_must_exist_locally_before_refresh_and_only_local_ids_are_bound(self):
        other = self.api.post("/api/novels", {"title": "异书"}, 201)["id"]
        foreign = f"/api/novels/{other}"
        self.line("归港", foreign)
        self.api.post(foreign + "/plot-nodes", {"title": "归港"}, 201)
        before = self.api.get(foreign + "/plot-graph")
        preview = self.api.publish(plot="## 主线｜归港\n主线正文\n" + node_section("归港", "归港") + "\n## 支线｜返航\n支线正文")
        main, blocked, sub = preview["items"]
        self.assertEqual([main["key"], sub["key"]], ["plot-1", "plot-3"])
        self.assertIn("先建档", blocked["blocked"])
        self.assertIn("刷新", blocked["blocked"])
        self.api.post(self.url, self.api.selection(preview, main["key"], blocked["key"]), 409)
        self.assertEqual(self.api.records(), ([], []))
        created = self.api.post(self.url, self.api.selection(preview, main["key"], sub["key"]))["created"]
        self.assertEqual([row["kind"] for row in created], ["主线", "支线"])
        self.api.post(self.url, self.api.selection(preview, blocked["key"]), 409)
        refreshed = self.api.preview()
        item = refreshed["items"][1]
        self.assertIsNone(item["blocked"])
        self.api.post(self.url, self.api.selection(refreshed, item["key"]))
        node, = self.api.get(self.graph)["nodes"]
        self.assertEqual([line["id"] for line in node["plot_lines"]], [created[0]["id"]])
        self.assertEqual(self.api.get(foreign + "/plot-graph"), before)

    def test_ambiguous_lines_and_duplicate_titles_block_only_affected_candidates(self):
        self.line("Pier")
        self.line("PIER")
        manual = self.api.post(self.api.book + "/plot-nodes", {"title": "Port", "summary": "人工稿"}, 201)
        preview = self.api.publish(plot="\n".join([
            node_section(lines="pier"), node_section("PORT"), node_section("One"), node_section("one"),
            node_section("合法", kind="无效"), node_section("合法"),
        ]))
        self.assertEqual(len(preview["warnings"]), 1)
        *blocked, valid = preview["items"]
        self.assertEqual(len(blocked), 4)
        for item in blocked:
            self.assertIn("同名", item["blocked"])
            self.api.post(self.url, self.api.selection(preview, valid["key"], item["key"]), 409)
        self.assertEqual(self.api.get(self.graph)["nodes"], [manual])
        self.api.post(self.url, self.api.selection(preview, valid["key"]))
        self.assertEqual(self.api.get(f"/api/plot-nodes/{manual['id']}"), manual)

    def test_every_target_revision_and_id_is_bound_but_unrelated_lines_are_not(self):
        first, second = self.line("东岸"), self.line("西岸")
        preview = self.api.publish(plot=node_section(lines="东岸、西岸") + "\n" + node_section("独立", "东岸"))
        linked, independent = preview["items"]
        request = self.api.selection(preview, linked["key"])
        self.line("不相关")
        self.assertEqual(preview, self.api.preview())
        path = f"/api/plot-lines/{second['id']}"
        updated = self.api.client.put(path, json={"revision": 1, "name": "西岸", "description": "只改正文"})
        self.assertEqual(updated.status_code, 200, updated.text)
        current = self.api.preview()
        self.assertEqual(current["items"][1], independent)
        self.api.post(self.url, request, 409)
        self.assertEqual(self.api.client.delete(path + "?revision=2").status_code, 204)
        self.api.post(self.url, request, 409)
        replacement = self.line("西岸")
        self.assertNotEqual(second["id"], replacement["id"])
        self.api.post(self.url, request, 409)
        self.api.post(self.url, self.api.selection(current, current["items"][0]["key"]), 409)
        self.assertEqual(self.api.get(self.graph)["nodes"], [])
        fresh = self.api.preview()
        self.api.post(self.url, self.api.selection(fresh, fresh["items"][0]["key"]))
        node, = self.api.get(self.graph)["nodes"]
        self.assertCountEqual([line["id"] for line in node["plot_lines"]], [first["id"], replacement["id"]])

    def test_draft_publication_and_late_title_conflicts_expire_even_unassigned_keys(self):
        preview = self.api.publish(plot=node_section())
        request = self.api.selection(preview, preview["items"][0]["key"])
        self.api.edit("plot", node_section("草稿"))
        self.api.post(self.url, request, 409)
        current = self.api.preview()
        self.api.post(self.url, self.api.selection(current, request["keys"][0]), 409)
        key = current["items"][0]["key"]
        self.api.post(self.url, self.api.selection(current, key) | {"published_revision": current["revision"]}, 409)
        latest = self.api.publish(plot=node_section())
        self.api.post(self.url, self.api.selection(latest, key), 409)
        before = self.api.selection(latest, latest["items"][0]["key"])
        manual = self.api.post(self.api.book + "/plot-nodes", {"title": "灯灭"}, 201)
        self.api.post(self.url, before, 409)
        self.assertEqual(self.api.client.delete(f"/api/plot-nodes/{manual['id']}?revision=1").status_code, 204)
        self.api.post(self.url, before, 409)
        fresh = self.api.preview()
        request = self.api.selection(fresh, fresh["items"][0]["key"])
        created, = self.api.post(self.url, request)["created"]
        self.assertEqual(self.api.client.delete(f"/api/plot-nodes/{created['id']}?revision=1").status_code, 204)
        self.api.post(self.url, request, 409)
        self.assertEqual(self.api.get(self.graph)["nodes"], [])

    def test_identical_publications_in_one_book_cannot_exchange_keys(self):
        self.line("归港")
        source = node_section(lines="归港")
        preview = self.api.publish(plot=source)
        key = preview["items"][0]["key"]
        other = self.api.post(self.api.book + "/blueprints", {
            "name": "另一份蓝图", "idea": "同一剧情", "profiles": self.api.blueprint["profiles"],
        }, 201)
        url = f"{self.api.book}/blueprints/{other['id']}"
        edited = self.api.client.put(url + "/modules/plot", json={
            "revision": other["revision"], "content": source, "decision": "accepted",
        })
        self.assertEqual(edited.status_code, 200, edited.text)
        self.api.post(url + "/publish", {"revision": edited.json()["revision"], "stages": ["plot"], "confirm_publish": True})
        other_preview = self.api.get(url + "/adoption")
        self.assertEqual(self.api.selection(preview, key), self.api.selection(other_preview, key))
        self.api.post(url + "/adoption", self.api.selection(preview, key), 409)
        self.assertEqual(self.api.get(self.graph)["nodes"], [])

    def test_sibling_keys_stay_valid_and_renaming_the_first_node_does_not_permit_replay(self):
        self.line("归港")
        preview = self.api.publish(plot=node_section(lines="归港") + "\n" + node_section("灯亮", "归港"))
        first, second = preview["items"]
        original = self.api.selection(preview, first["key"])
        added, = self.api.post(self.url, original)["created"]
        self.assertEqual(self.api.preview()["items"][1], second)
        self.api.post(self.url, self.api.selection(preview, second["key"]))
        path = f"/api/plot-nodes/{added['id']}"
        renamed = self.api.client.put(path, json={"revision": 1, "title": "作者改名"})
        self.assertEqual(renamed.status_code, 200, renamed.text)
        history, = self.api.get(path + "/history")
        self.assertEqual((history["revision"], history["source"], history["title"]), (1, "update", "灯灭"))
        self.api.post(self.url, original, 409)
        self.assertCountEqual([row["title"] for row in self.api.get(self.graph)["nodes"]], ["作者改名", "灯亮"])

    def test_an_intermediate_title_also_expires_after_the_node_is_renamed_away(self):
        preview = self.api.publish(plot=node_section())
        request = self.api.selection(preview, preview["items"][0]["key"])
        manual = self.api.post(self.api.book + "/plot-nodes", {"title": "初名"}, 201)
        path = "/api/plot-nodes/" + manual["id"]
        for revision, title in enumerate(("灯灭", "终名"), start=1):
            changed = self.api.client.put(path, json={"revision": revision, "title": title})
            self.assertEqual(changed.status_code, 200, changed.text)
        self.api.post(self.url, request, 409)
        fresh, = self.api.preview()["items"]
        self.assertIsNone(fresh["blocked"])
        self.api.post(self.url, self.api.selection(preview, fresh["key"]))
        self.assertCountEqual([row["title"] for row in self.api.get(self.graph)["nodes"]], ["终名", "灯灭"])

    def test_concurrent_batches_only_create_the_winning_node_membership_and_line(self):
        self.line("归港")
        preview = self.api.publish(plot="## 东岸\n东\n## 西岸\n西\n" + node_section(lines="归港"))
        east, west, node = preview["items"]
        barrier = Barrier(2)

        def submit(line):
            request = self.api.selection(preview, line["key"], node["key"])
            barrier.wait(timeout=10)
            return self.api.client.post(self.url, json=request)

        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(submit, (east, west)))
        self.assertCountEqual([response.status_code for response in responses], [200, 409])
        winner, = [response.json() for response in responses if response.is_success]
        graph = self.api.get(self.graph)
        self.assertCountEqual([line["name"] for line in graph["plot_lines"]], ["归港", winner["created"][0]["name"]])
        created, = graph["nodes"]
        self.assertEqual(created["id"], winner["created"][1]["id"])
        self.assertEqual([line["name"] for line in created["plot_lines"]], ["归港"])
        for action in ("story_plot_node.created", "blueprint.adopted"):
            self.assertEqual(sum(event["action"] == action for event in self.api.audit()), 1)

    def test_late_failure_rolls_back_mixed_rows_memberships_and_audits_and_allows_retry(self):
        self.line("归港")
        preview = self.api.publish(world="## 岛屿\n地点", plot="## 支线｜追凶\n追查\n" + node_section(lines="归港"))
        request = self.api.selection(preview, *(item["key"] for item in preview["items"]))
        before = self.api.state(), self.api.get(self.graph)
        original = AuditRepository.record

        def fail_after_flush(repository, action, *args, **kwargs):
            original(repository, action, *args, **kwargs)
            if action == "blueprint.adopted":
                session = repository.session
                session.flush()
                self.assertEqual(len(session.scalars(select(StoryPlotNodePlotLine).where(
                    StoryPlotNodePlotLine.novel_id == self.api.novel,
                )).all()), 1)
                raise sqlite3.OperationalError("模拟审计失败")

        with patch.object(AuditRepository, "record", fail_after_flush):
            self.api.post(self.url, request, 503)
        self.assertEqual((self.api.state(), self.api.get(self.graph)), before)
        self.assertEqual(self.api.preview(), preview)
        self.assertEqual(len(self.api.post(self.url, request)["created"]), 3)
