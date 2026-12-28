import json
import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from typing import get_args
from unittest.mock import patch

from sqlalchemy import select

from backend import test_blueprint_adoption
from backend.app.models import StoryPlotEdge
from backend.app.repositories.writing import AuditRepository
from backend.app.schemas.plot import PlotEdgeKind
from backend.app.services.blueprint_entries import parse_entries


def edge(start="离港", end="归航", kind="普通", condition=None):
    body = f"## 剧情连线｜{kind}\n起点：{start}\n终点：{end}"
    return body if condition is None else body + f"\n条件说明：{condition}"


class EdgeEntryTests(unittest.TestCase):
    def test_only_visible_plot_fields_are_parsed_and_other_keys_are_stable(self):
        body = (
            "  起点: 离港 \r\n~~~~示例\r\n## 剧情连线｜普通\r\n终点：假节点\r\n~~~~\r\n"
            "终点： 归航\r\n\r\n条件说明: 等到涨潮"
        )
        items, warnings = parse_entries({"plot": (
            f"## 主线｜普通\n第一条线\n## 剧情连线 | 条件 ###\r\n{body}\r\n## 尾声\n第二条线"
        )})
        self.assertEqual(warnings, [])
        self.assertEqual([item["key"] for item in items], ["plot-1", "plot-2", "plot-3"])
        self.assertEqual(items[1], {
            "stage": "plot", "key": "plot-2", "kind": "剧情连线", "name": "条件", "content": body,
            "fields": {"起点": "离港", "终点": "归航", "条件说明": "等到涨潮"}, "blocked": None,
        })
        for stage in ("world", "characters"):
            items, warnings = parse_entries({stage: edge()})
            self.assertEqual(items, [])
            self.assertTrue(warnings)

    def test_invalid_sections_are_isolated_and_never_become_plot_lines(self):
        invalid = [
            "## 剧情连线\n正文", "## 剧情连线：条件\n正文", "## 普通\n起点：甲\n终点：乙",
            "## 支线｜误标\n- 终点：甲", "## 剧情连线｜普通\n起点：甲\n~~~\n终点：乙\n~~~",
            "## 剧情连线｜条件\n终点：甲", edge(kind=""), edge(kind="主线"), edge(kind="条件｜额外"),
            edge(" "), edge(end="\x00"), edge(" 港口 ", "港口"), edge(" Wharf", "WHARF "),
            edge("离港、终点：故乡"), edge("字" * 161), edge(end="字" * 161), edge(condition="字" * 4001),
            edge(condition="  "), edge(condition="密文\x00"), edge(condition="密文 起点:伪造"),
        ]
        invalid.extend(edge() + "\n" + line for line in (
            "多余密文", "起点：离港", "终点：归航", "条件说明：甲\n条件说明：乙", "### 说明",
            "condition_expression：{}", "声明式条件：{}", "来源ID：外书", "- 条件说明：不支持列表",
        ))
        for section in invalid:
            with self.subTest(section=section[:50]):
                items, warnings = parse_entries({"plot": section + "\n## 归途\n正常的支线"})
                self.assertEqual([(item["kind"], item["name"]) for item in items], [("支线", "归途")])
                self.assertEqual(len(warnings), 1)
                self.assertIn("跳过", warnings[0])
                self.assertNotIn("密文", warnings[0])

    def test_all_edge_types_and_exact_destination_limits(self):
        kinds = get_args(PlotEdgeKind)
        source = "\n".join(edge(kind=kind) for kind in kinds)
        items, warnings = parse_entries({"plot": source + "\n" + edge("甲" * 160, "乙" * 160, "条件", "文" * 4000)})
        self.assertEqual(warnings, [])
        self.assertEqual([item["name"] for item in items[:-1]], list(kinds))
        self.assertTrue(all(item["fields"] == {"起点": "离港", "终点": "归航"} for item in items[:-1]))
        self.assertEqual(items[-1]["fields"], {"起点": "甲" * 160, "终点": "乙" * 160, "条件说明": "文" * 4000})


class BlueprintEdgeTests(unittest.TestCase):
    def setUp(self):
        self.api = test_blueprint_adoption.BlueprintAdoptionTests()
        self.addCleanup(self.api.doCleanups)
        self.api.setUp()
        self.url = self.api.adoption
        self.edges = self.api.book + "/plot-edges"

    def node(self, title, book=None):
        return self.api.post((book or self.api.book) + "/plot-nodes", {"title": title}, 201)["id"]

    def delete(self, path, revision=1):
        response = self.api.client.delete(f"{path}?revision={revision}")
        self.assertEqual(response.status_code, 204, response.text)

    def test_confirmed_subset_creates_directed_branches_and_merge_without_implicit_records(self):
        titles = ["离港", "避风", "追船", "归航"]
        nodes = {title: self.node(title) for title in titles}
        condition = '私密条件 {"op":"exists","field":"node.status"}'
        routes = [
            ("离港", "避风", "条件", condition), ("离港", "追船", "互斥", None),
            ("避风", "归航", "平行", None), ("追船", "归航", "普通", None),
            ("归航", "离港", "自定义", None),
        ]
        preview = self.api.publish(plot="\n".join(edge(*route) for route in routes) + "\n## 主线｜普通\n另选")
        self.assertEqual(preview, self.api.preview())
        self.assertEqual(preview["warnings"], [])
        self.assertTrue(all(item["blocked"] is None for item in preview["items"]))
        keys = [item["key"] for item in preview["items"][:-1]]
        for key in keys:
            self.assertLessEqual(len(key), 80)
            for value in (*nodes.values(), *titles, condition):
                self.assertNotIn(value, key)
        self.assertEqual(self.api.get(self.edges), [])
        request = self.api.selection(preview, *keys[:4])
        for invalid in ({"keys": ["plot-1"]}, {"keys": [keys[0]] * 2}, {"confirm_create": False},
                        {"source": nodes["归航"]}, {"fields": {"条件说明": "覆盖"}},
                        {"condition_expression": {"op": "exists", "field": "node.status"}}):
            self.api.post(self.url, request | invalid, 422)
        result = self.api.post(self.url, request)
        rows = {row["id"]: row for row in self.api.get(self.edges)}
        self.assertEqual(len(rows), 4)
        self.assertEqual([item["key"] for item in result["created"]], keys[:4])
        for created, (start, end, kind, text) in zip(result["created"], routes):
            record = rows[created["id"]]
            self.assertEqual((created["kind"], created["name"]), ("剧情连线", kind))
            self.assertEqual((record["source"], record["target"], record["kind"]), (nodes[start], nodes[end], kind))
            self.assertEqual((record["condition"], record["condition_expression"], record["revision"]), (text or "", None, 1))
        graph = self.api.get(self.api.book + "/plot-graph")
        self.assertCountEqual([node["id"] for node in graph["nodes"]], nodes.values())
        self.assertTrue(all(node["revision"] == 1 for node in graph["nodes"]))
        self.assertEqual(self.api.records(), ([], []))
        self.assertEqual(self.api.get(self.api.url), self.api.blueprint)
        evaluation = self.api.get(self.api.book + "/plot-graph/evaluation")
        self.assertTrue(all(item["satisfied"] is None for item in evaluation["evaluations"]))
        audit = self.api.audit()
        self.assertEqual(sum(event["action"] == "story_plot_edge.created" for event in audit), 4)
        adopted, = [event for event in audit if event["action"] == "blueprint.adopted"]
        self.assertEqual(adopted["details"], {"novel_id": self.api.novel, "count": 4, "revision": preview["revision"],
                                              "published_revision": preview["published_revision"]})
        for events in (audit, self.api.get("/api/audit-events")):
            self.assertNotIn("私密条件", json.dumps(events, ensure_ascii=False))
        self.api.post(self.url, request, 409)
        self.assertEqual(self.api.audit(), audit)
        self.api.post(self.url, self.api.selection(preview, keys[4]))
        self.assertEqual(len(self.api.get(self.edges)), 5)

    def test_missing_foreign_and_ambiguous_endpoints_block_the_entire_selection(self):
        other = self.api.post("/api/novels", {"title": "外书"}, 201)["id"]
        book = f"/api/novels/{other}"
        self.node("离港", book)
        self.node("终点A", book)
        self.node("离港")
        preview = self.api.publish(plot="## 主线｜终点A\n不是节点\n" + edge(end="终点A"))
        line, missing = preview["items"]
        for detail in ("终点", "先建档", "刷新"):
            self.assertIn(detail, missing["blocked"])
        request = self.api.selection(preview, line["key"], missing["key"])
        self.api.post(self.url.replace(self.api.book, book), request, 404)
        self.api.post(self.url, request, 409)
        self.assertEqual(len(self.api.get(self.api.book + "/plot-nodes")), 1)
        self.node(" 终点a ")
        available = self.api.preview()["items"][1]
        self.assertIsNone(available["blocked"])
        self.api.post(self.url, request, 409)
        self.node("终点A")
        ambiguous = self.api.preview()["items"][1]
        self.assertIn("同名", ambiguous["blocked"])
        for item in (available, ambiguous):
            self.api.post(self.url, self.api.selection(preview, line["key"], item["key"]), 409)
        self.assertEqual(self.api.get(self.edges), [])
        self.assertEqual(self.api.get(book + "/plot-edges"), [])
        self.assertEqual(self.api.records(), ([], []))

    def test_duplicates_ignore_condition_but_respect_direction_and_type(self):
        start, end = self.node("Port"), self.node("归航")
        current = self.api.post(self.edges, {"source": start, "target": end, "kind": "条件", "condition": "旧条件"}, 201)
        preview = self.api.publish(plot="\n".join([
            edge(" PORT ", kind="条件", condition="新条件"), edge("Port"), edge("port", condition="附加说明"),
            edge("归航", "PORT", "条件", "返程"), edge("Port", kind="平行"),
        ]))
        existing, first, second, reverse, parallel = preview["items"]
        self.assertIn("已有", existing["blocked"])
        for item in (first, second):
            self.assertIn("重复", item["blocked"])
        for item in (existing, first, second):
            self.api.post(self.url, self.api.selection(preview, reverse["key"], item["key"]), 409)
        self.assertEqual(self.api.get(self.edges), [current])
        self.api.post(self.url, self.api.selection(preview, parallel["key"], reverse["key"]))
        rows = self.api.get(self.edges)
        self.assertIn(current, rows)
        self.assertCountEqual([(row["source"], row["target"], row["kind"]) for row in rows], [
            (start, end, "条件"), (end, start, "条件"), (start, end, "平行"),
        ])

    def test_node_edit_delete_and_same_title_replacement_expire_prior_preview(self):
        start, end = self.node("离港"), self.node("归航")
        preview = self.api.publish(world="## 雾岛\n不应写入", plot=edge())
        place, item = preview["items"]
        old = self.api.selection(preview, place["key"], item["key"])
        response = self.api.client.put(f"/api/plot-nodes/{start}", json={
            "title": "离港", "revision": 1, "summary": "只修改摘要",
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.api.post(self.url, old, 409)
        current = self.api.preview()["items"][1]
        changed = self.api.selection(preview, place["key"], current["key"])
        self.delete(f"/api/plot-nodes/{end}")
        self.api.post(self.url, changed, 409)
        replacement = self.node("归航")
        self.api.post(self.url, changed, 409)
        self.assertEqual(self.api.records(), ([], []))
        self.assertEqual(self.api.get(self.edges), [])
        fresh = self.api.preview()["items"][1]
        self.api.post(self.url, self.api.selection(preview, fresh["key"]))
        self.assertEqual(self.api.get(self.edges)[0]["target"], replacement)

    def test_keys_bind_both_draft_and_publication_revisions(self):
        self.node("离港")
        self.node("归航")
        preview = self.api.publish(plot=edge())
        key = preview["items"][0]["key"]
        self.api.edit("plot", edge("归航", "离港"))
        latest = self.api.preview()
        self.assertEqual(latest["items"][0]["fields"], preview["items"][0]["fields"])
        self.api.post(self.url, self.api.selection(preview, key), 409)
        self.api.post(self.url, self.api.selection(latest, key), 409)
        current = latest["items"][0]["key"]
        self.api.post(self.url, self.api.selection(latest, current) | {"published_revision": latest["revision"]}, 409)
        republished = self.api.publish(plot=edge())
        self.api.post(self.url, self.api.selection(republished, current), 409)
        self.assertEqual(self.api.get(self.edges), [])

    def test_identical_publications_in_one_book_cannot_exchange_keys(self):
        self.node("离港")
        self.node("归航")
        preview = self.api.publish(plot=edge())
        request = self.api.selection(preview, preview["items"][0]["key"])
        other = self.api.post(self.api.book + "/blueprints", {
            "name": "同书另一方案", "idea": "同一段旅程", "profiles": self.api.blueprint["profiles"],
        }, 201)
        url = f"{self.api.book}/blueprints/{other['id']}"
        response = self.api.client.put(url + "/modules/plot", json={
            "revision": other["revision"], "content": edge(), "decision": "accepted",
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.api.post(url + "/publish", {
            "revision": response.json()["revision"], "stages": ["plot"], "confirm_publish": True,
        })
        second = self.api.get(url + "/adoption")
        self.assertEqual(self.api.selection(second, *request["keys"]), request)
        self.api.post(url + "/adoption", request, 409)
        self.assertEqual(self.api.get(self.edges), [])
        self.api.post(self.url, request)
        self.api.post(url + "/adoption", self.api.selection(second, second["items"][0]["key"]), 409)
        self.assertEqual(len(self.api.get(self.edges)), 1)

    def test_transient_conflict_and_replay_after_delete_or_redirect_require_fresh_keys(self):
        start, end = self.node("离港"), self.node("归航")
        self.node("避风")
        preview = self.api.publish(plot=edge() + "\n" + edge(end="避风"))
        original, other = preview["items"]
        request = self.api.selection(preview, other["key"], original["key"])
        manual = self.api.post(self.edges, {"source": start, "target": end}, 201)
        blocked = self.api.preview()["items"][0]
        self.api.post(self.url, request, 409)
        self.assertEqual(self.api.get(self.edges), [manual])
        self.delete(f"/api/plot-edges/{manual['id']}")
        self.api.post(self.url, request, 409)
        self.api.post(self.url, self.api.selection(preview, blocked["key"]), 409)
        fresh = self.api.selection(preview, self.api.preview()["items"][0]["key"])
        created, = self.api.post(self.url, fresh)["created"]
        path = f"/api/plot-edges/{created['id']}"
        self.delete(path)
        version, = self.api.get(path + "/history")
        self.assertEqual((version["source_node"], version["target_node"], version["source"]), (start, end, "delete"))
        self.api.post(self.url, fresh, 409)
        next_request = self.api.selection(preview, self.api.preview()["items"][0]["key"])
        restored = self.api.post(path + f"/history/{version['id']}/restore", {})
        response = self.api.client.put(path, json={"source": end, "target": start, "revision": restored["revision"]})
        self.assertEqual(response.status_code, 200, response.text)
        self.api.post(self.url, next_request, 409)
        self.api.post(self.url, self.api.selection(preview, other["key"]))
        self.assertEqual(len(self.api.get(self.edges)), 2)

    def test_concurrent_batches_create_one_edge_and_only_the_winning_line(self):
        self.node("离港")
        self.node("归航")
        preview = self.api.publish(plot="## 东线\n东\n## 西线\n西\n" + edge())
        east, west, item = preview["items"]
        barrier = Barrier(2)

        def submit(line):
            payload = self.api.selection(preview, line["key"], item["key"])
            barrier.wait(timeout=10)
            return self.api.client.post(self.url, json=payload)

        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(submit, (east, west)))
        self.assertCountEqual([response.status_code for response in responses], [200, 409])
        winner, = [response.json() for response in responses if response.is_success]
        self.assertEqual([row["name"] for row in self.api.records()[1]], [winner["created"][0]["name"]])
        self.assertEqual(len(self.api.get(self.edges)), 1)
        for action in ("story_plot_edge.created", "blueprint.adopted"):
            self.assertEqual(sum(event["action"] == action for event in self.api.audit()), 1)

    def test_late_failure_rolls_back_mixed_batch_and_all_audit_events(self):
        self.node("离港")
        self.node("归航")
        self.node("避风")
        preview = self.api.publish(world="## 海湾\n海湾", plot="## 主线｜追逐\n追逐\n" + edge() + "\n" + edge(end="避风"))
        request = self.api.selection(preview, *(item["key"] for item in preview["items"]))
        before = self.api.state()
        original = AuditRepository.record

        def fail_after_flush(repository, action, *args, **kwargs):
            original(repository, action, *args, **kwargs)
            if action == "blueprint.adopted":
                repository.session.flush()
                rows = repository.session.scalars(select(StoryPlotEdge).where(StoryPlotEdge.novel_id == self.api.novel))
                self.assertEqual(len(rows.all()), 2)
                raise sqlite3.OperationalError("模拟整批审计失败")

        with patch.object(AuditRepository, "record", fail_after_flush):
            self.api.post(self.url, request, 503)
        self.assertEqual(self.api.state(), before)
        self.assertEqual(self.api.get(self.edges), [])
        self.assertEqual(self.api.preview(), preview)
        self.assertEqual(len(self.api.post(self.url, request)["created"]), 4)
