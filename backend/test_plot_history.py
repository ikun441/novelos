import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import main


class PlotHistoryApiTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        for target, value in [
            ("backend.main.DATABASE", Path(directory.name) / "plot-history.sqlite3"),
            ("backend.app.core.secrets.LOCAL_ENV_FILE", Path(directory.name) / ".env.local"),
        ]:
            change = patch(target, value)
            change.start()
            self.addCleanup(change.stop)
        environment = patch.dict(os.environ, {
            "OPENAI_API_KEY": "", "OPENAI_BASE_URL": "",
            "OPENAI_MODEL": "", "OPENAI_API_FORMAT": "",
        })
        environment.start()
        self.addCleanup(environment.stop)
        self.client = TestClient(main.app, raise_server_exceptions=True)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        response = self.client.post("/api/novels", json={"title": "剧情历史测试作品"})
        self.assertEqual(response.status_code, 201, response.text)
        self.novel_id = response.json()["id"]

    def create_node(self, title):
        response = self.client.post(f"/api/novels/{self.novel_id}/plot-nodes", json={"title": title})
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def update_node(self, node, title):
        response = self.client.put(f"/api/plot-nodes/{node['id']}", json={
            "title": title, "summary": node["summary"], "kind": node["kind"],
            "level": node["level"], "position": node["position"],
            "status": node["status"], "references": [], "revision": node["revision"],
        })
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def create_edge(self, source, target):
        response = self.client.post(f"/api/novels/{self.novel_id}/plot-edges", json={
            "source": source, "target": target,
        })
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def update_edge(self, edge, condition):
        response = self.client.put(f"/api/plot-edges/{edge['id']}", json={
            "source": edge["source"], "target": edge["target"],
            "kind": "条件", "condition": condition, "revision": edge["revision"],
        })
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def create_edited_record(self, collection):
        first = self.create_node("最初的节点")
        if collection == "plot-nodes":
            original = first
            updated = self.update_node(original, "第一次修改")
            return original, self.update_node(updated, "第二次修改")
        second = self.create_node("连线终点")
        original = self.create_edge(first["id"], second["id"])
        updated = self.update_edge(original, "第一次条件")
        return original, self.update_edge(updated, "第二次条件")

    def history(self, collection, record_id):
        response = self.client.get(f"/api/{collection}/{record_id}/history")
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def delete_record(self, collection, record):
        response = self.client.delete(f"/api/{collection}/{record['id']}?revision={record['revision']}")
        self.assertEqual(response.status_code, 204, response.text)

    def restore_record(self, collection, record_id, version_id, payload=None):
        return self.client.post(
            f"/api/{collection}/{record_id}/history/{version_id}/restore",
            json={} if payload is None else payload,
        )

    def database_state(self):
        tables = (
            "story_plot_nodes", "story_plot_edges", "story_plot_lines",
            "story_plot_node_references", "story_plot_node_lines",
            "story_plot_node_versions", "story_plot_edge_versions", "audit_events",
        )
        with main.database() as connection:
            return {
                table: [tuple(row) for row in connection.execute(f"SELECT * FROM {table} ORDER BY rowid")]
                for table in tables
            }

    def change_history_snapshot(self, collection, version_id, **changes):
        table = {
            "plot-nodes": "story_plot_node_versions",
            "plot-edges": "story_plot_edge_versions",
        }[collection]
        with main.database() as connection:
            row = connection.execute(f"SELECT snapshot_json FROM {table} WHERE id=?", (version_id,)).fetchone()
            self.assertIsNotNone(row)
            snapshot = json.loads(row["snapshot_json"])
            snapshot.update(changes)
            connection.execute(
                f"UPDATE {table} SET snapshot_json=? WHERE id=?",
                (json.dumps(snapshot, ensure_ascii=False), version_id),
            )

    def test_node_update_history_can_restore_with_revision_guard(self):
        node = self.create_node("旧节点")
        updated = self.update_node(node, "新节点")

        history = self.client.get(f"/api/plot-nodes/{node['id']}/history")
        self.assertEqual(history.status_code, 200, history.text)
        self.assertEqual(len(history.json()), 1)
        version = history.json()[0]
        self.assertEqual((version["revision"], version["source"], version["title"]), (1, "update", "旧节点"))

        stale = self.client.post(f"/api/plot-nodes/{node['id']}/history/{version['id']}/restore", json={"expected_revision": 1})
        self.assertEqual(stale.status_code, 409, stale.text)

        restored = self.client.post(f"/api/plot-nodes/{node['id']}/history/{version['id']}/restore", json={"expected_revision": updated["revision"]})
        self.assertEqual(restored.status_code, 200, restored.text)
        self.assertEqual((restored.json()["title"], restored.json()["revision"]), ("旧节点", 3))
        self.assertEqual(len(self.client.get(f"/api/plot-nodes/{node['id']}/history").json()), 2)

    def test_edge_update_history_can_restore(self):
        first = self.create_node("起点")
        second = self.create_node("终点")
        edge = self.create_edge(first["id"], second["id"])
        updated = self.client.put(f"/api/plot-edges/{edge['id']}", json={
            "source": edge["source"], "target": edge["target"], "kind": "条件",
            "condition": "必须先完成", "revision": edge["revision"],
        })
        self.assertEqual(updated.status_code, 200, updated.text)
        version = self.client.get(f"/api/plot-edges/{edge['id']}/history").json()[0]

        restored = self.client.post(f"/api/plot-edges/{edge['id']}/history/{version['id']}/restore", json={
            "expected_revision": updated.json()["revision"],
        })
        self.assertEqual(restored.status_code, 200, restored.text)
        self.assertEqual((restored.json()["kind"], restored.json()["condition"], restored.json()["revision"]), ("普通", "", 3))

    def test_deleted_node_and_incident_edge_can_be_restored(self):
        first = self.create_node("被删除节点")
        second = self.create_node("保留节点")
        edge = self.create_edge(first["id"], second["id"])

        deleted = self.client.delete(f"/api/plot-nodes/{first['id']}?revision={first['revision']}")
        self.assertEqual(deleted.status_code, 204, deleted.text)
        node_history = self.client.get(f"/api/plot-nodes/{first['id']}/history").json()
        edge_history = self.client.get(f"/api/plot-edges/{edge['id']}/history").json()
        self.assertEqual((node_history[0]["source"], edge_history[0]["source"]), ("delete", "delete"))
        deleted_history = self.client.get(f"/api/novels/{self.novel_id}/plot-graph/deleted-history")
        self.assertEqual(deleted_history.status_code, 200, deleted_history.text)
        self.assertEqual({item["kind"] for item in deleted_history.json()}, {"node", "edge"})
        self.assertEqual({item["id"] for item in deleted_history.json()}, {first["id"], edge["id"]})

        restored_node = self.client.post(f"/api/plot-nodes/{first['id']}/history/{node_history[0]['id']}/restore", json={})
        self.assertEqual(restored_node.status_code, 200, restored_node.text)
        remaining = self.client.get(f"/api/novels/{self.novel_id}/plot-graph/deleted-history")
        self.assertEqual(remaining.status_code, 200, remaining.text)
        self.assertEqual([(item["kind"], item["id"]) for item in remaining.json()], [("edge", edge["id"])])
        self.assertEqual(self.history("plot-nodes", first["id"]), node_history)
        restored_edge = self.client.post(f"/api/plot-edges/{edge['id']}/history/{edge_history[0]['id']}/restore", json={})
        self.assertEqual(restored_edge.status_code, 200, restored_edge.text)
        graph = self.client.get(f"/api/novels/{self.novel_id}/plot-graph").json()
        self.assertEqual({node["id"] for node in graph["nodes"]}, {first["id"], second["id"]})
        self.assertEqual(len(graph["edges"]), 1)
        self.assertEqual(self.client.get(f"/api/novels/{self.novel_id}/plot-graph/deleted-history").json(), [])

    def test_restoring_old_deleted_versions_exceeds_all_history_revisions(self):
        for collection, content_field in (("plot-nodes", "title"), ("plot-edges", "condition")):
            with self.subTest(collection=collection):
                original, current = self.create_edited_record(collection)
                self.delete_record(collection, current)
                versions = self.history(collection, current["id"])
                self.assertEqual([version["revision"] for version in versions], [3, 2, 1])
                oldest = versions[-1]

                response = self.restore_record(collection, current["id"], oldest["id"])
                self.assertEqual(response.status_code, 200, response.text)
                restored = response.json()
                self.assertGreater(restored["revision"], max(version["revision"] for version in versions))
                self.assertEqual(restored[content_field], original[content_field])
                self.assertEqual(restored["id"], original["id"])
                self.assertEqual(self.history(collection, current["id"]), versions)
                deleted = self.client.get(f"/api/novels/{self.novel_id}/plot-graph/deleted-history")
                self.assertEqual(deleted.status_code, 200, deleted.text)
                self.assertNotIn(current["id"], {item["id"] for item in deleted.json()})

    def test_restore_update_delete_cycles_keep_history_revisions_unique(self):
        for collection in ("plot-nodes", "plot-edges"):
            with self.subTest(collection=collection):
                _, current = self.create_edited_record(collection)
                self.delete_record(collection, current)
                for cycle in range(2):
                    with self.subTest(cycle=cycle):
                        previous = self.history(collection, current["id"])
                        response = self.restore_record(collection, current["id"], previous[-1]["id"])
                        self.assertEqual(response.status_code, 200, response.text)
                        restored = response.json()
                        self.assertGreater(restored["revision"], max(version["revision"] for version in previous))
                        current = (
                            self.update_node(restored, f"再次修改节点 {cycle}")
                            if collection == "plot-nodes"
                            else self.update_edge(restored, f"再次修改条件 {cycle}")
                        )
                        self.assertGreater(current["revision"], restored["revision"])
                        self.delete_record(collection, current)
                        versions = self.history(collection, current["id"])
                        revisions = [version["revision"] for version in versions]
                        self.assertEqual(revisions, sorted(set(revisions), reverse=True))
                        self.assertEqual(len(versions), len(previous) + 2)
                        self.assertEqual((versions[0]["revision"], versions[0]["source"]), (current["revision"], "delete"))
                        self.assertEqual(versions[1]["revision"], restored["revision"])
                        deleted = self.client.get(f"/api/novels/{self.novel_id}/plot-graph/deleted-history")
                        self.assertEqual(deleted.status_code, 200, deleted.text)
                        entries = [item for item in deleted.json() if item["id"] == current["id"]]
                        self.assertEqual(len(entries), 1)
                        self.assertEqual(entries[0]["version_id"], versions[0]["id"])

    def test_invalid_expected_revisions_do_not_change_active_or_deleted_records(self):
        invalid_values = (0, -1, True, False, "1", 1.5, [], {})
        for collection in ("plot-nodes", "plot-edges"):
            _, current = self.create_edited_record(collection)
            version = self.history(collection, current["id"])[-1]
            for deleted in (False, True):
                if deleted:
                    self.delete_record(collection, current)
                for value in invalid_values:
                    with self.subTest(collection=collection, deleted=deleted, expected_revision=value):
                        before = self.database_state()
                        response = self.restore_record(collection, current["id"], version["id"], {"expected_revision": value})
                        self.assertEqual(response.status_code, 422, response.text)
                        self.assertEqual(self.database_state(), before)

    def test_active_restore_requires_current_revision_without_partial_history(self):
        for collection in ("plot-nodes", "plot-edges"):
            _, current = self.create_edited_record(collection)
            version = self.history(collection, current["id"])[-1]
            for payload, status in (
                ({}, 422), ({"expected_revision": None}, 422),
                ({"expected_revision": current["revision"] - 1}, 409),
                ({"expected_revision": current["revision"] + 1}, 409),
                ({"expected_revision": current["revision"], "unknown": True}, 422),
            ):
                with self.subTest(collection=collection, payload=payload):
                    before = self.database_state()
                    response = self.restore_record(collection, current["id"], version["id"], payload)
                    self.assertEqual(response.status_code, status, response.text)
                    self.assertEqual(self.database_state(), before)

    def test_deleted_restore_rejects_current_revision_without_partial_data(self):
        for collection in ("plot-nodes", "plot-edges"):
            with self.subTest(collection=collection):
                _, current = self.create_edited_record(collection)
                self.delete_record(collection, current)
                version = self.history(collection, current["id"])[-1]
                before = self.database_state()
                response = self.restore_record(collection, current["id"], version["id"], {"expected_revision": current["revision"]})
                self.assertEqual(response.status_code, 409, response.text)
                self.assertEqual(self.database_state(), before)
                restored = self.restore_record(collection, current["id"], version["id"], {"expected_revision": None})
                self.assertEqual(restored.status_code, 200, restored.text)

    def test_versions_from_another_novel_cannot_restore_target_records(self):
        response = self.client.post("/api/novels", json={"title": "其他作品"})
        self.assertEqual(response.status_code, 201, response.text)
        other_novel_id = response.json()["id"]
        foreign_nodes = []
        for title in ("外部起点", "外部终点"):
            response = self.client.post(f"/api/novels/{other_novel_id}/plot-nodes", json={"title": title})
            self.assertEqual(response.status_code, 201, response.text)
            foreign_nodes.append(response.json())
        response = self.client.post(f"/api/novels/{other_novel_id}/plot-edges", json={
            "source": foreign_nodes[0]["id"], "target": foreign_nodes[1]["id"],
        })
        self.assertEqual(response.status_code, 201, response.text)
        foreign_edge = response.json()
        self.update_node(foreign_nodes[0], "外部节点已修改")
        self.update_edge(foreign_edge, "外部条件已修改")
        for collection, foreign_record in (("plot-nodes", foreign_nodes[0]), ("plot-edges", foreign_edge)):
            _, current = self.create_edited_record(collection)
            version = self.history(collection, foreign_record["id"])[0]
            for deleted in (False, True):
                with self.subTest(collection=collection, deleted=deleted):
                    if deleted:
                        self.delete_record(collection, current)
                    before = self.database_state()
                    payload = {} if deleted else {"expected_revision": current["revision"]}
                    rejected = self.restore_record(collection, current["id"], version["id"], payload)
                    self.assertEqual(rejected.status_code, 404, rejected.text)
                    self.assertEqual(self.database_state(), before)

    def test_cross_novel_node_references_roll_back_active_and_deleted_restore(self):
        response = self.client.post("/api/novels", json={"title": "外部关联作品"})
        self.assertEqual(response.status_code, 201, response.text)
        other_novel_id = response.json()["id"]
        response = self.client.post(f"/api/novels/{other_novel_id}/entities", json={
            "name": "其他作品设定", "kind": "设定", "content": "不得跨作品关联",
        })
        self.assertEqual(response.status_code, 201, response.text)
        foreign_reference = {
            "target_type": "entity", "target_id": response.json()["id"], "relation": "关联设定",
        }
        _, current = self.create_edited_record("plot-nodes")
        version = self.history("plot-nodes", current["id"])[-1]
        self.change_history_snapshot("plot-nodes", version["id"], references=[foreign_reference])
        for deleted in (False, True):
            with self.subTest(deleted=deleted):
                if deleted:
                    self.delete_record("plot-nodes", current)
                before = self.database_state()
                payload = {} if deleted else {"expected_revision": current["revision"]}
                rejected = self.restore_record("plot-nodes", current["id"], version["id"], payload)
                self.assertEqual(rejected.status_code, 422, rejected.text)
                self.assertIn("不属于当前作品", rejected.json()["detail"])
                self.assertEqual(self.database_state(), before)

    def test_cross_novel_plot_lines_roll_back_node_and_reference_changes(self):
        response = self.client.post("/api/novels", json={"title": "外部剧情线作品"})
        self.assertEqual(response.status_code, 201, response.text)
        other_novel_id = response.json()["id"]
        response = self.client.post(f"/api/novels/{other_novel_id}/plot-lines", json={"name": "外部主线"})
        self.assertEqual(response.status_code, 201, response.text)
        foreign_line_id = response.json()["id"]
        response = self.client.post(f"/api/novels/{self.novel_id}/entities", json={
            "name": "本作品设定", "kind": "设定", "content": "合法的先行关联",
        })
        self.assertEqual(response.status_code, 201, response.text)
        reference = {
            "target_type": "entity", "target_id": response.json()["id"], "relation": "关联设定",
        }
        _, current = self.create_edited_record("plot-nodes")
        version = self.history("plot-nodes", current["id"])[-1]
        self.change_history_snapshot(
            "plot-nodes", version["id"], references=[reference], plot_line_ids=[foreign_line_id],
        )
        for deleted in (False, True):
            with self.subTest(deleted=deleted):
                if deleted:
                    self.delete_record("plot-nodes", current)
                before = self.database_state()
                payload = {} if deleted else {"expected_revision": current["revision"]}
                rejected = self.restore_record("plot-nodes", current["id"], version["id"], payload)
                self.assertEqual(rejected.status_code, 409, rejected.text)
                self.assertEqual(self.database_state(), before)

    def test_cross_novel_edge_endpoints_cannot_be_restored(self):
        response = self.client.post("/api/novels", json={"title": "外部端点作品"})
        self.assertEqual(response.status_code, 201, response.text)
        other_novel_id = response.json()["id"]
        response = self.client.post(f"/api/novels/{other_novel_id}/plot-nodes", json={"title": "外部端点"})
        self.assertEqual(response.status_code, 201, response.text)
        foreign_node_id = response.json()["id"]
        for endpoint in ("source", "target"):
            _, current = self.create_edited_record("plot-edges")
            version = self.history("plot-edges", current["id"])[-1]
            self.change_history_snapshot("plot-edges", version["id"], **{endpoint: foreign_node_id})
            for deleted in (False, True):
                with self.subTest(endpoint=endpoint, deleted=deleted):
                    if deleted:
                        self.delete_record("plot-edges", current)
                    before = self.database_state()
                    payload = {} if deleted else {"expected_revision": current["revision"]}
                    rejected = self.restore_record("plot-edges", current["id"], version["id"], payload)
                    self.assertEqual(rejected.status_code, 422, rejected.text)
                    self.assertEqual(self.database_state(), before)

    def test_deleting_plot_line_preserves_node_history_and_failed_restore_is_atomic(self):
        response = self.client.post(f"/api/novels/{self.novel_id}/plot-lines", json={"name": "待删除剧情线"})
        self.assertEqual(response.status_code, 201, response.text)
        line = response.json()
        node = self.create_node("剧情线关联节点")
        response = self.client.put(f"/api/plot-nodes/{node['id']}/plot-lines", json={
            "revision": node["revision"], "plot_line_ids": [line["id"]],
        })
        self.assertEqual(response.status_code, 200, response.text)
        linked = response.json()
        before_history = self.history("plot-nodes", node["id"])
        response = self.client.delete(f"/api/plot-lines/{line['id']}?revision={line['revision']}")
        self.assertEqual(response.status_code, 204, response.text)
        versions = self.history("plot-nodes", node["id"])
        self.assertEqual(len(versions), len(before_history) + 1)
        version = versions[0]
        self.assertEqual(version["revision"], linked["revision"])
        with main.database() as connection:
            row = connection.execute(
                "SELECT snapshot_json FROM story_plot_node_versions WHERE id=?", (version["id"],),
            ).fetchone()
            snapshot = json.loads(row["snapshot_json"])
        self.assertEqual(snapshot["plot_line_ids"], [line["id"]])
        self.assertEqual(snapshot["revision"], linked["revision"])
        response = self.client.get(f"/api/plot-nodes/{node['id']}")
        self.assertEqual(response.status_code, 200, response.text)
        current = response.json()
        self.assertGreater(current["revision"], linked["revision"])
        self.assertEqual(current["plot_lines"], [])
        for deleted in (False, True):
            with self.subTest(deleted=deleted):
                if deleted:
                    self.delete_record("plot-nodes", current)
                before = self.database_state()
                payload = {} if deleted else {"expected_revision": current["revision"]}
                rejected = self.restore_record("plot-nodes", node["id"], version["id"], payload)
                self.assertEqual(rejected.status_code, 409, rejected.text)
                self.assertEqual(self.database_state(), before)

