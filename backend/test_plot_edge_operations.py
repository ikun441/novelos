import copy
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import main


class PlotEdgeOperationsTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / "edge-operations.sqlite3"
        for target, value in [
            ("backend.main.DATABASE", self.database),
            ("backend.app.core.secrets.LOCAL_ENV_FILE", Path(directory.name) / ".env.local"),
        ]:
            change = patch(target, value)
            change.start()
            self.addCleanup(change.stop)
        environment = patch.dict(os.environ, {
            "OPENAI_API_KEY": "", "OPENAI_BASE_URL": "", "OPENAI_MODEL": "", "OPENAI_API_FORMAT": "",
        })
        environment.start()
        self.addCleanup(environment.stop)
        self.client = TestClient(main.app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        self.novel_id = self.client.post("/api/novels", json={"title": "连线结构操作"}).json()["id"]
        self.nodes = [self.client.post(f"/api/novels/{self.novel_id}/plot-nodes", json={
            "title": title, "author_notes": "不可改变的节点备注",
        }).json() for title in ["启程", "归航"]]
        self.value = {
            "source": self.nodes[0]["id"], "target": self.nodes[1]["id"], "kind": "条件", "condition": "风向已变",
            "condition_expression": {"op": "not", "item": {"op": "exists", "field": "reference.exists"}},
        }

    def graph(self, novel_id=None):
        return self.client.get(f"/api/novels/{novel_id or self.novel_id}/plot-graph").json()

    def request(self, operation, *, graph=None, novel_id=None):
        graph = graph or self.graph(novel_id)
        return {"expected": {
            field: {record["id"]: record["revision"] for record in graph[collection]}
            for field, collection in [("node_revisions", "nodes"), ("edge_revisions", "edges"), ("plot_line_revisions", "plot_lines")]
        }, "operation": operation}

    def apply(self, operation, *, status=200, graph=None, novel_id=None):
        response = self.client.post(f"/api/novels/{novel_id or self.novel_id}/plot-graph/edge-operations",
                                    json=self.request(operation, graph=graph, novel_id=novel_id))
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    def create(self):
        return self.apply({"action": "create", "value": self.value})

    def test_create_delete_restore_repeat_preserves_ids_conditions_nodes_and_increasing_revisions(self):
        original = self.graph()
        created = self.create()
        edge = created["graph"]["edges"][0]
        self.assertEqual(edge["revision"], 1)
        for revision in range(1, 4):
            deleted = self.apply(created["inverse"])
            self.assertEqual(deleted["graph"], original)
            self.assertEqual(deleted["inverse"]["deleted_revision"], revision)
            self.assertEqual(deleted["inverse"]["value"]["condition_expression"], edge["condition_expression"])
            created = self.apply(deleted["inverse"])
            restored = created["graph"]["edges"][0]
            self.assertEqual(restored["id"], edge["id"])
            self.assertEqual(restored["revision"], revision + 1)
            for field in ["source", "target", "kind", "condition", "condition_expression", "created_at"]:
                self.assertEqual(restored[field], edge[field])
            self.assertEqual(created["graph"]["nodes"], original["nodes"])
        history = self.client.get(f"/api/plot-edges/{edge['id']}/history").json()
        self.assertEqual([record["revision"] for record in history], [3, 2, 1])

    def test_exact_manifest_rejects_missing_added_and_stale_records_without_writing(self):
        created = self.create()
        self.client.post(f"/api/novels/{self.novel_id}/plot-lines", json={"name": "支线"})
        graph = self.graph()
        endpoint = f"/api/novels/{self.novel_id}/plot-graph/edge-operations"
        for field in ["node_revisions", "edge_revisions", "plot_line_revisions"]:
            for change in ["missing", "extra", "stale"]:
                with self.subTest(field=field, change=change):
                    payload = self.request(created["inverse"])
                    manifest = payload["expected"][field]
                    identifier = next(iter(manifest))
                    if change == "missing":
                        del manifest[identifier]
                    elif change == "extra":
                        manifest["foreign"] = 1
                    else:
                        manifest[identifier] += 1
                    self.assertEqual(self.client.post(endpoint, json=payload).status_code, 409)
                    self.assertEqual(self.graph(), graph)
                    self.assertEqual(self.client.get(f"/api/plot-edges/{created['inverse']['edge_id']}/history").json(), [])

    def test_strict_input_validation(self):
        request = self.request({"action": "create", "value": self.value})
        for invalid in [True, 0, -1, 1.5, "1", 2**53]:
            with self.subTest(invalid=invalid):
                payload = copy.deepcopy(request)
                payload["expected"]["node_revisions"][self.nodes[0]["id"]] = invalid
                response = self.client.post(f"/api/novels/{self.novel_id}/plot-graph/edge-operations", json=payload)
                self.assertEqual(response.status_code, 422, response.text)
        for extra in ["revision", "novel_id", "version_id"]:
            payload = copy.deepcopy(request)
            payload["operation"][extra] = "unexpected"
            self.assertEqual(self.client.post(f"/api/novels/{self.novel_id}/plot-graph/edge-operations", json=payload).status_code, 422)
        self.assertEqual(self.graph()["edges"], [])

    def test_wrong_book_targets_and_tombstones_are_rejected(self):
        created = self.create()
        deleted = self.apply(created["inverse"])
        other = self.client.post("/api/novels", json={"title": "其他作品"}).json()["id"]
        self.apply({"action": "create", "value": self.value}, novel_id=other, status=422)
        self.apply(created["inverse"], novel_id=other, status=404)
        self.apply(deleted["inverse"], novel_id=other, status=404)
        self.assertEqual(self.graph(other)["edges"], [])
        self.assertEqual(self.graph()["edges"], [])

    def test_restore_checks_contents_revision_and_missing_version_without_writing(self):
        deleted = self.apply(self.create()["inverse"])
        inverse = deleted["inverse"]
        for changes, status in [({"deleted_revision": 2}, 409), ({"version_id": "missing"}, 404),
                                ({"value": {**inverse["value"], "condition": "被篡改"}}, 409)]:
            with self.subTest(changes=changes):
                self.apply({**inverse, **changes}, status=status)
                self.assertEqual(self.graph()["edges"], [])
        self.apply(inverse)
        self.apply(inverse, status=409)

    def test_aba_delete_restore_delete_refuses_old_tombstone_even_with_fresh_graph(self):
        deleted = self.apply(self.create()["inverse"])
        restored = self.apply(deleted["inverse"])
        deleted_again = self.apply(restored["inverse"])
        self.apply(deleted["inverse"], status=409)
        self.assertEqual(self.graph()["edges"], [])
        recovered = self.apply(deleted_again["inverse"])
        self.assertEqual(recovered["graph"]["edges"][0]["revision"], 3)

    def test_removed_endpoint_cannot_be_resurrected_by_edge_undo(self):
        deleted = self.apply(self.create()["inverse"])
        node = self.nodes[1]
        response = self.client.delete(f"/api/plot-nodes/{node['id']}?revision={node['revision']}")
        self.assertEqual(response.status_code, 204, response.text)
        self.apply(deleted["inverse"], status=422)
        self.assertEqual(len(self.graph()["nodes"]), 1)
        self.assertEqual(self.graph()["edges"], [])

    def test_tampered_tombstone_rolls_back_recovery(self):
        deleted = self.apply(self.create()["inverse"])
        with sqlite3.connect(self.database) as connection:
            connection.execute("UPDATE story_plot_edge_versions SET snapshot_json = '{}' WHERE id = ?", (deleted["inverse"]["version_id"],))
        self.apply(deleted["inverse"], status=422)
        self.assertEqual(self.graph()["edges"], [])

    def test_concurrent_create_has_one_winner(self):
        payload = self.request({"action": "create", "value": self.value})
        endpoint = f"/api/novels/{self.novel_id}/plot-graph/edge-operations"
        barrier = Barrier(2)

        def submit():
            barrier.wait(timeout=10)
            return self.client.post(endpoint, json=payload).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(submit) for _ in range(2)]
            self.assertCountEqual([job.result() for job in futures], [200, 409])
        self.assertEqual(len(self.graph()["edges"]), 1)
