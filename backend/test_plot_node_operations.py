import copy
import json
import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

from backend import test_plot_edge_operations as fixtures
from backend.app.repositories.plot import StoryPlotRepository
from backend.app.schemas.plot import PlotNodeCreate


class PlotNodeOperationsTests(unittest.TestCase):
    def setUp(self):
        fixtures.PlotEdgeOperationsTests.setUp(self)
        self.edge_value = self.value
        self.value = {field: self.nodes[0][field] for field in PlotNodeCreate.model_fields}
        chapter = self.client.get(f"/api/novels/{self.novel_id}").json()["chapters"][0]
        self.value["references"] = [{"target_type": "chapter", "target_id": chapter["id"], "relation": "发生于", "evidence": "章节关联"}]
        self.value.update(title="新节点", author_notes="作者备注", agent_notes="协作备注", plot_logic="逻辑备注", creative_intent="创作意图")

    graph = fixtures.PlotEdgeOperationsTests.graph
    request = fixtures.PlotEdgeOperationsTests.request

    def apply(self, operation, *, status=200, graph=None, novel_id=None):
        response = self.client.post(f"/api/novels/{novel_id or self.novel_id}/plot-graph/node-operations",
                                    json=self.request(operation, graph=graph, novel_id=novel_id))
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    def create(self, **extra):
        return self.apply({"action": "create", "value": self.value, **extra})

    def test_duplicate_undo_redo_preserves_copy_identity_and_source_history(self):
        created, before = self.fixture_with_edges()
        source_id = created["inverse"]["node_id"]
        source = next(node for node in before["nodes"] if node["id"] == source_id)
        duplicated = self.apply({"action": "duplicate", "node_id": source_id})
        copy_id = duplicated["inverse"]["node_id"]
        saved = next(node for node in duplicated["graph"]["nodes"] if node["id"] == copy_id)
        self.assertNotEqual(copy_id, source_id)
        self.assertEqual(saved["title"], source["title"] + "（副本）")
        self.assertEqual(saved["revision"], 1)
        self.assertNotEqual(saved["position"], source["position"])
        for field in ["summary", "kind", "level", "status", "author_notes", "agent_notes", "plot_logic", "creative_intent"]:
            self.assertEqual(saved[field], source[field])
        self.assertEqual([line["id"] for line in saved["plot_lines"]], [line["id"] for line in source["plot_lines"]])
        self.assertEqual(saved["plot_lines"][0]["node_count"], 2)
        for original, reference in zip(source["references"], saved["references"], strict=True):
            self.assertNotEqual(original["id"], reference["id"])
            for field in ["target_type", "target_id", "relation", "evidence"]:
                self.assertEqual(original[field], reference[field])
        self.assertEqual(duplicated["graph"]["edges"], before["edges"])
        for revision in range(2, 5):
            deleted = self.apply(duplicated["inverse"])
            self.assertEqual(deleted["inverse"]["edges"], [])
            duplicated = self.apply(deleted["inverse"])
            recovered = next(node for node in duplicated["graph"]["nodes"] if node["id"] == copy_id)
            self.assertEqual(recovered["revision"], revision)
            self.assertEqual(recovered["created_at"], saved["created_at"])
            for field in [*PlotNodeCreate.model_fields, "plot_lines"]:
                if field != "references":
                    self.assertEqual(recovered[field], saved[field])
            self.assertEqual(next(node for node in duplicated["graph"]["nodes"] if node["id"] == source_id),
                             next(node for node in self.graph()["nodes"] if node["id"] == source_id))
        with sqlite3.connect(self.database) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM story_plot_node_versions WHERE node_id=?", (source_id,)).fetchone()[0], 0)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM audit_events WHERE action='story_plot_node.duplicated' AND target_id=?", (copy_id,)).fetchone()[0], 1)

    def test_duplicate_manifest_checks_all_collections_and_never_copies_a_foreign_source(self):
        created, before = self.fixture_with_edges()
        operation = {"action": "duplicate", "node_id": created["inverse"]["node_id"]}
        for field in ["node_revisions", "edge_revisions", "plot_line_revisions"]:
            request = self.request(operation)
            request["expected"][field].clear()
            response = self.client.post(f"/api/novels/{self.novel_id}/plot-graph/node-operations", json=request)
            self.assertEqual(response.status_code, 409, response.text)
            self.assertEqual(self.graph(), before)
        other = self.client.post("/api/novels", json={"title": "其他作品"}).json()["id"]
        self.apply(operation, novel_id=other, status=404)
        self.apply({"action": "duplicate", "node_id": "missing"}, status=404)
        for extra in [{"revision": 1}, {"value": self.value}, {"plot_line_ids": []}]:
            self.apply({**operation, **extra}, status=422)
        self.assertEqual(self.graph(), before)
        self.assertEqual(self.graph(other)["nodes"], [])

    def test_duplicate_rolls_back_insert_references_memberships_and_audit_after_late_failure(self):
        created, before = self.fixture_with_edges()
        original = StoryPlotRepository.duplicate_node
        with sqlite3.connect(self.database) as connection:
            counts = [connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in
                      ["audit_events", "story_plot_nodes", "story_plot_node_references", "story_plot_node_lines"]]

        def failing(repository, *args):
            original(repository, *args)
            from fastapi import HTTPException
            raise HTTPException(409, "模拟复制末步失败")

        with patch.object(StoryPlotRepository, "duplicate_node", failing):
            self.apply({"action": "duplicate", "node_id": created["inverse"]["node_id"]}, status=409)
        self.assertEqual(self.graph(), before)
        with sqlite3.connect(self.database) as connection:
            self.assertEqual(counts, [connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in
                                    ["audit_events", "story_plot_nodes", "story_plot_node_references", "story_plot_node_lines"]])

    def test_duplicate_race_has_one_copy_and_stale_baseline_cannot_repeat(self):
        before = self.graph()
        request = self.request({"action": "duplicate", "node_id": self.nodes[0]["id"]})
        barrier = Barrier(2)

        def submit():
            barrier.wait(timeout=10)
            return self.client.post(f"/api/novels/{self.novel_id}/plot-graph/node-operations", json=request).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(submit) for _ in range(2)]
            self.assertCountEqual([job.result() for job in futures], [200, 409])
        self.assertEqual(len(self.graph()["nodes"]), len(before["nodes"]) + 1)
        self.assertEqual(self.client.post(f"/api/novels/{self.novel_id}/plot-graph/node-operations", json=request).status_code, 409)

    def fixture_with_edges(self):
        line = self.client.post(f"/api/novels/{self.novel_id}/plot-lines", json={"name": f"归航主线{len(self.graph()['plot_lines'])}"}).json()
        created = self.create(plot_line_ids=[line["id"]])
        node_id = created["inverse"]["node_id"]
        for source, target in [(self.nodes[0]["id"], node_id), (node_id, self.nodes[1]["id"]), (self.nodes[0]["id"], self.nodes[1]["id"])]:
            response = self.client.post(f"/api/novels/{self.novel_id}/plot-edges", json={**self.edge_value, "source": source, "target": target})
            self.assertEqual(response.status_code, 201, response.text)
        return created, self.graph()

    def test_create_delete_restore_repeats_preserve_id_notes_lines_references_and_edges(self):
        created, before = self.fixture_with_edges()
        node_id = created["inverse"]["node_id"]
        original = next(node for node in before["nodes"] if node["id"] == node_id)
        for revision in range(1, 4):
            deleted = self.apply(created["inverse"])
            self.assertEqual(len(deleted["inverse"]["edges"]), 2)
            self.assertEqual(len(deleted["graph"]["edges"]), 1)
            self.assertEqual(deleted["graph"]["plot_lines"][0]["node_count"], 0)
            created = self.apply(deleted["inverse"])
            saved = next(node for node in created["graph"]["nodes"] if node["id"] == node_id)
            self.assertEqual(saved["revision"], revision + 1)
            for field in [*PlotNodeCreate.model_fields, "created_at"]:
                if field != "references":
                    self.assertEqual(saved[field], original[field])
            self.assertEqual([{key: reference[key] for key in self.value["references"][0]} for reference in saved["references"]], self.value["references"])
            self.assertEqual(saved["plot_lines"][0]["id"], original["plot_lines"][0]["id"])
            old_edges = {edge["id"]: edge for edge in before["edges"]}
            for edge in created["graph"]["edges"]:
                for field in ["source", "target", "kind", "condition", "condition_expression", "created_at"]:
                    self.assertEqual(edge[field], old_edges[edge["id"]][field])
                self.assertEqual(edge["revision"], 1 if node_id not in (edge["source"], edge["target"]) else revision + 1)

    def test_exact_manifest_rejects_external_changes_and_missing_or_extra_records(self):
        created, before = self.fixture_with_edges()
        for field in ["node_revisions", "edge_revisions", "plot_line_revisions"]:
            for mutation in ["missing", "extra", "revision"]:
                with self.subTest(field=field, mutation=mutation):
                    request = self.request(created["inverse"])
                    manifest = request["expected"][field]
                    first = next(iter(manifest))
                    if mutation == "missing":
                        del manifest[first]
                    elif mutation == "extra":
                        manifest["missing"] = 1
                    else:
                        manifest[first] += 1
                    response = self.client.post(f"/api/novels/{self.novel_id}/plot-graph/node-operations", json=request)
                    self.assertEqual(response.status_code, 409, response.text)
                    self.assertEqual(self.graph(), before)
        self.client.post(f"/api/novels/{self.novel_id}/plot-lines", json={"name": "外窗支线"})
        self.apply(created["inverse"], graph=before, status=409)

    def test_strict_validation_and_wrong_book_are_non_mutating(self):
        other = self.client.post("/api/novels", json={"title": "其他作品"}).json()["id"]
        created, before = self.fixture_with_edges()
        self.apply(created["inverse"], novel_id=other, status=404)
        deleted = self.apply(created["inverse"])
        self.apply(deleted["inverse"], novel_id=other, status=404)
        for changes in [{"plot_line_ids": ["missing"]}, {"plot_line_ids": ["same", "same"]}, {"revision": 1}]:
            self.apply({"action": "create", "value": self.value, **changes}, status=409 if changes == {"plot_line_ids": ["missing"]} else 422)
        for invalid in [True, "1", 0, -1, 2**53]:
            request = self.request({"action": "create", "value": self.value})
            request["expected"]["node_revisions"][self.nodes[0]["id"]] = invalid
            self.assertEqual(self.client.post(f"/api/novels/{self.novel_id}/plot-graph/node-operations", json=request).status_code, 422)
        self.assertEqual(self.graph(), deleted["graph"])
        self.assertEqual(self.graph(other)["nodes"], [])

    def test_restore_rejects_omitted_extra_changed_or_duplicate_edges_and_notes(self):
        created, before = self.fixture_with_edges()
        deleted = self.apply(created["inverse"])
        inverse = deleted["inverse"]
        for mutation in ["omit", "extra", "duplicate", "condition", "notes", "revision", "line", "version"]:
            with self.subTest(mutation=mutation):
                command = copy.deepcopy(inverse)
                if mutation == "omit":
                    command["edges"].pop()
                elif mutation in ["extra", "duplicate"]:
                    command["edges"].append(copy.deepcopy(command["edges"][0]))
                    if mutation == "extra":
                        command["edges"][-1]["edge_id"] = "foreign"
                elif mutation == "condition":
                    command["edges"][0]["value"]["condition"] = "篡改条件"
                elif mutation == "notes":
                    command["value"]["author_notes"] = "篡改备注"
                elif mutation == "revision":
                    command["deleted_revision"] += 1
                elif mutation == "line":
                    command["plot_line_ids"] = []
                else:
                    command["version_id"] = "missing"
                self.apply(command, status=422 if mutation == "duplicate" else 404 if mutation == "version" else 409)
                self.assertEqual(self.graph(), deleted["graph"])

    def test_old_node_tombstone_cannot_restore_after_delete_restore_delete(self):
        created, before = self.fixture_with_edges()
        deleted = self.apply(created["inverse"])
        restored = self.apply(deleted["inverse"])
        newer = self.apply(restored["inverse"])
        self.apply(deleted["inverse"], status=409)
        self.assertEqual(self.graph(), newer["graph"])
        self.apply(newer["inverse"])

    def test_old_edge_tombstone_and_missing_endpoint_roll_back_entire_restore(self):
        for mutation in ["edge_aba", "endpoint"]:
            with self.subTest(mutation=mutation):
                created, before = self.fixture_with_edges()
                deleted = self.apply(created["inverse"])
                edge = deleted["inverse"]["edges"][0]
                if mutation == "edge_aba":
                    with sqlite3.connect(self.database) as connection:
                        connection.execute("UPDATE story_plot_edge_versions SET source='update' WHERE id=?", (edge["version_id"],))
                else:
                    endpoint = self.nodes[0]
                    self.assertEqual(self.client.delete(f"/api/plot-nodes/{endpoint['id']}?revision={endpoint['revision']}").status_code, 204)
                baseline = self.graph()
                self.apply(deleted["inverse"], status=409 if mutation == "edge_aba" else 422)
                self.assertEqual(self.graph(), baseline)
                if mutation == "endpoint":
                    break

    def test_late_failure_rolls_back_restored_node_edges_audit_and_history(self):
        created, before = self.fixture_with_edges()
        deleted = self.apply(created["inverse"])
        original = StoryPlotRepository.restore_edge
        calls = []

        def failing(repository, *args):
            calls.append(args)
            if len(calls) == 2:
                from fastapi import HTTPException
                raise HTTPException(409, "模拟第二条连线恢复失败")
            return original(repository, *args)

        with sqlite3.connect(self.database) as connection:
            counts = [connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in ["audit_events", "story_plot_node_versions", "story_plot_edge_versions"]]
        with patch.object(StoryPlotRepository, "restore_edge", failing):
            self.apply(deleted["inverse"], status=409)
        self.assertEqual(self.graph(), deleted["graph"])
        with sqlite3.connect(self.database) as connection:
            self.assertEqual(counts, [connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in ["audit_events", "story_plot_node_versions", "story_plot_edge_versions"]])

    def test_missing_membership_blocks_whole_recovery_and_foreshadowing_blocks_delete(self):
        created, before = self.fixture_with_edges()
        deleted = self.apply(created["inverse"])
        line_id = deleted["inverse"]["plot_line_ids"][0]
        response = self.client.delete(f"/api/plot-lines/{line_id}?revision=1")
        self.assertEqual(response.status_code, 204, response.text)
        baseline = self.graph()
        self.apply(deleted["inverse"], status=409)
        self.assertEqual(self.graph(), baseline)
        clue = self.client.post(f"/api/novels/{self.novel_id}/foreshadowing", json={
            "title": "受保护伏笔", "links": [{"target_type": "plot_node", "target_id": self.nodes[0]["id"]}],
        })
        self.assertEqual(clue.status_code, 201, clue.text)
        self.apply({"action": "delete", "node_id": self.nodes[0]["id"]}, status=409)
        self.assertEqual(self.graph(), baseline)

    def test_json_zip_backup_excludes_session_tombstones_and_roundtrips_canonical_history(self):
        created, before = self.fixture_with_edges()
        deleted = self.apply(created["inverse"])
        for format in ["json", "zip"]:
            with self.subTest(format=format):
                package = self.client.get(f"/api/novels/{self.novel_id}/backup?format={format}")
                self.assertEqual(package.status_code, 200, package.text if format == "json" else "zip export failed")
                headers = {"Content-Type": "application/json" if format == "json" else "application/zip"}
                preview = self.client.post("/api/backups/preview", content=package.content, headers=headers)
                self.assertEqual(preview.status_code, 200, preview.text)
                restored = self.client.post("/api/backups/restore", content=package.content, headers=headers)
                self.assertEqual(restored.status_code, 201, restored.text)
                if format == "json":
                    data = package.json()
                    self.assertNotIn("_deleted_edge_versions", json.dumps(data))
                    self.assertEqual(len(data["plot_node_versions"]), 1)
                    snapshot = json.loads(data["plot_node_versions"][0]["snapshot_json"])
                    self.assertEqual(snapshot["author_notes"], self.value["author_notes"])
                    self.assertEqual(len(data["plot_edge_versions"]), 2)
        self.apply(deleted["inverse"])

    def test_tampered_node_tombstone_is_non_mutating(self):
        deleted = self.apply(self.create()["inverse"])
        with sqlite3.connect(self.database) as connection:
            connection.execute("UPDATE story_plot_node_versions SET snapshot_json='{}' WHERE id=?", (deleted["inverse"]["version_id"],))
        self.apply(deleted["inverse"], status=422)
        self.assertEqual(self.graph(), deleted["graph"])

    def test_concurrent_create_has_one_winner(self):
        request = self.request({"action": "create", "value": self.value})
        barrier = Barrier(2)

        def submit():
            barrier.wait(timeout=10)
            return self.client.post(f"/api/novels/{self.novel_id}/plot-graph/node-operations", json=request).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(submit) for _ in range(2)]
            self.assertCountEqual([job.result() for job in futures], [200, 409])
        self.assertEqual(len(self.graph()["nodes"]), 3)
