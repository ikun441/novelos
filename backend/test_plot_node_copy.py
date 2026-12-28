import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

from backend import main, test_plot_node_notes
from backend.app.repositories.writing import AuditRepository


class PlotNodeCopyTests(unittest.TestCase):
    def setUp(self):
        self.api = test_plot_node_notes.PlotNodeNotesApiTests()
        self.addCleanup(self.api.doCleanups)
        self.api.setUp()
        self.request = self.api.request
        self.source = self.api.node["id"]
        self.url = self.api.nodes + "/" + self.source + "/duplicate"

    def copy(self, revision=1, expected=201):
        return self.request("POST", self.url, expected, json={"revision": revision})

    def assign(self):
        lines = [self.request("POST", self.api.book + "/plot-lines", 201, json={
            "name": name, "kind": name, "position": index,
        }) for index, name in enumerate(("主线", "支线"))]
        return self.request("PUT", self.api.url + "/plot-lines", json={
            "revision": 1, "plot_line_ids": [line["id"] for line in lines],
        })

    def test_copies_saved_data_with_new_reference_ids_no_history_or_incident_edges(self):
        self.assign()
        actor = self.request("POST", self.api.book + "/entities", 201, json={
            "kind": "角色", "name": "易桐", "content": "引路人", "status": "已确认",
        })
        references = self.api.payload["references"] + [{
            "target_type": "entity", "target_id": actor["id"], "relation": "引路", "evidence": "站在岸上",
        }]
        original = self.request("PUT", self.api.url, json=self.api.payload | {
            "revision": 2, "level": "S", "kind": "高潮", "status": "计划中", "references": references,
            "position": {"x": 34, "y": 40},
        })
        linked = self.request("POST", self.api.nodes, 201, json={"title": "分歧", "position": {"x": 56, "y": 40}})
        edges = self.api.book + "/plot-edges"
        for start, end in ((linked["id"], self.source), (self.source, linked["id"])):
            self.request("POST", edges, 201, json={"source": start, "target": end})
        original_edges = self.request("GET", edges)
        original_history = self.request("GET", self.api.url + "/history")
        self.assertEqual(len(original_history), 2)
        duplicate = self.copy(3)
        self.assertNotEqual(duplicate["id"], self.source)
        self.assertEqual(duplicate["title"], "归港（副本）")
        self.assertNotIn(duplicate["position"], [node["position"] for node in (linked, original)])
        self.assertEqual(duplicate["revision"], 1)
        for field in ("novel_id", "level", "kind", "status", "summary", *test_plot_node_notes.NOTES):
            self.assertEqual(duplicate[field], original[field])
        self.assertEqual([line["id"] for line in duplicate["plot_lines"]], [line["id"] for line in original["plot_lines"]])
        self.assertEqual([line["node_count"] for line in duplicate["plot_lines"]], [2, 2])
        graph = self.request("GET", self.api.graph)
        self.assertEqual(graph["plot_lines"], duplicate["plot_lines"])
        for node in graph["nodes"]:
            self.assertEqual(node["plot_lines"], [] if node["id"] == linked["id"] else graph["plot_lines"])
        self.assertEqual(len(duplicate["references"]), 2)
        for before, after in zip(original["references"], duplicate["references"], strict=True):
            self.assertNotEqual(before["id"], after["id"])
            for field in ("target_type", "target_id", "target_name", "relation", "evidence"):
                self.assertEqual(before[field], after[field])
        destination = "/api/plot-nodes/" + duplicate["id"]
        self.assertEqual(self.request("GET", destination), duplicate)
        self.assertEqual(self.request("GET", destination + "/history"), [])
        self.assertEqual(self.request("GET", edges), original_edges)
        self.assertEqual(self.request("GET", self.api.url + "/history"), original_history)
        self.request("DELETE", destination + "?revision=1", 204)
        self.assertEqual(self.request("GET", self.api.url), original)
        self.assertEqual(self.request("GET", edges), original_edges)

    def test_strict_revision_only_missing_wrong_book_and_stale_are_nonmutating(self):
        foreign = self.request("POST", "/api/novels", 201, json={"title": "异书"})
        before = self.api.state()
        for revision in (None, True, "1", 0, -1, 1.0, 2**53):
            with self.subTest(revision=revision):
                self.copy(revision, 422)
        for extra in ({}, {"revision": 1, "title": "代填"}, {"revision": 1, "references": []}):
            self.request("POST", self.url, 422, json=extra)
        for url in (self.url.replace(self.source, "missing"), self.url.replace(self.api.novel_id, foreign["id"])):
            self.request("POST", url, 404, json={"revision": 1})
        self.copy(2, 409)
        self.assertEqual(self.api.state(), before)
        self.assign()
        before = self.api.state()
        self.copy(1, 409)
        self.assertEqual(self.api.state(), before)
        self.request("DELETE", self.api.url + "?revision=2", 204)
        self.copy(2, 404)
        self.assertEqual(self.request("GET", self.api.nodes), [])

    def test_maximum_unicode_title_and_clamped_visible_positions(self):
        for index, coord in enumerate((-1_000_000, 1_000_000), start=1):
            title = "🌙" * 159 + str(index)
            self.request("PUT", self.api.url, json={"revision": index, "title": title, "position": {"x": coord, "y": coord}})
            duplicate = self.copy(index + 1)
            self.assertLessEqual(len(duplicate["title"]), 160)
            self.assertTrue(duplicate["title"].endswith("（副本）" if index == 1 else "（副本 2）"))
            self.assertTrue(all(12 <= value <= 88 for value in duplicate["position"].values()))
            self.assertNotEqual(list(duplicate["position"].values()), [12 if coord < 0 else 88] * 2)

    def test_parallel_requests_place_distinct_copies_and_audit_only_metadata(self):
        barrier = Barrier(3)

        def submit():
            barrier.wait(timeout=10)
            return self.copy()

        with ThreadPoolExecutor(max_workers=3) as pool:
            futures = [pool.submit(submit) for _ in range(3)]
            copies = [job.result() for job in futures]
        self.assertEqual(len({item["id"] for item in copies}), 3)
        self.assertCountEqual([item["title"] for item in copies], ["归港（副本）", "归港（副本 2）", "归港（副本 3）"])
        self.assertEqual(len({tuple(item["position"].values()) for item in copies}), 3)
        self.assertEqual(self.request("GET", self.api.url), self.api.node)
        for query in ("", "?novel_id=" + self.api.novel_id):
            events = [event for event in self.request("GET", "/api/audit-events" + query)
                      if event["action"] == "story_plot_node.duplicated"]
            self.assertCountEqual([event["target_id"] for event in events], [item["id"] for item in copies])
            self.api.assert_private(events)
            for event in events:
                metadata = {"novel_id": self.api.novel_id, "revision": 1, "source_revision": 1}
                self.assertEqual(event["details"], metadata if query else metadata | {"node_id": self.source})

    def test_missing_reference_cannot_be_silently_copied(self):
        with main.database() as connection:
            connection.execute("UPDATE story_plot_node_references SET target_id='missing' WHERE node_id=?", (self.source,))
        before = self.api.state()
        self.copy(1, 422)
        self.assertEqual(self.api.state(), before)

    def test_late_audit_failure_rolls_back_node_references_and_line_memberships(self):
        self.assign()
        before = self.api.state()
        original = AuditRepository.record

        def fail_after_flush(repository, action, *args):
            original(repository, action, *args)
            if action == "story_plot_node.duplicated":
                repository.session.flush()
                raise sqlite3.OperationalError("模拟写入失败")

        with patch.object(AuditRepository, "record", fail_after_flush):
            self.copy(2, 503)
        self.assertEqual(self.api.state(), before)
        self.assertEqual(self.copy(2)["title"], "归港（副本）")
