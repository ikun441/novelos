import copy
import json
import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

from fastapi import HTTPException

from backend import test_plot_edge_operations as fixtures
from backend.app.repositories.plot import StoryPlotRepository
from backend.app.repositories.writing import AuditRepository


class PlotLineOperationsTests(unittest.TestCase):
    def setUp(self):
        fixtures.PlotEdgeOperationsTests.setUp(self)
        self.value = {"name": "归港主线", "kind": "主线", "description": "回家的航路", "color": "#AABBCC", "position": 3}

    graph = fixtures.PlotEdgeOperationsTests.graph
    request = fixtures.PlotEdgeOperationsTests.request

    def apply(self, operation, *, status=200, graph=None, novel_id=None):
        response = self.client.post(f"/api/novels/{novel_id or self.novel_id}/plot-graph/line-operations",
                                    json=self.request(operation, graph=graph, novel_id=novel_id))
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    def create(self):
        return self.apply({"action": "create", "value": self.value})

    def state(self):
        with sqlite3.connect(self.database) as connection:
            return {table: list(connection.execute(f"SELECT * FROM {table} ORDER BY rowid")) for table in [
                "story_plot_lines", "story_plot_nodes", "story_plot_node_lines", "story_plot_line_versions",
                "story_plot_node_versions", "audit_events",
            ]}

    def fixture_with_members(self):
        created = self.create()
        line_id = created["inverse"]["line_id"]
        other = self.client.post(f"/api/novels/{self.novel_id}/plot-lines", json={"name": "人物支线"}).json()
        for node in self.nodes:
            response = self.client.put(f"/api/plot-nodes/{node['id']}/plot-lines",
                                       json={"revision": node["revision"], "plot_line_ids": [line_id, other["id"]]})
            self.assertEqual(response.status_code, 200, response.text)
        return created["inverse"], self.graph()

    def test_empty_create_delete_restore_repeats_preserve_identity_and_metadata(self):
        before = self.graph()
        created = self.create()
        saved = created["graph"]["plot_lines"][0]
        for revision in range(1, 4):
            deleted = self.apply(created["inverse"])
            self.assertEqual(deleted["inverse"]["members"], [])
            self.assertEqual(deleted["graph"], before)
            created = self.apply(deleted["inverse"])
            restored = created["graph"]["plot_lines"][0]
            self.assertEqual(restored["revision"], revision + 1)
            for field in ["id", "created_at", *self.value]:
                self.assertEqual(restored[field], saved[field])
        self.assertEqual(created["graph"]["nodes"], before["nodes"])
        self.assertEqual(created["graph"]["edges"], before["edges"])

    def test_delete_restores_exact_memberships_and_preserves_other_links_notes_and_timestamps(self):
        operation, before = self.fixture_with_members()
        line_id = operation["line_id"]
        with sqlite3.connect(self.database) as connection:
            original_links = list(connection.execute("SELECT node_id,plot_line_id,created_at FROM story_plot_node_lines ORDER BY node_id,plot_line_id"))
        deleted = self.apply(operation)
        self.assertEqual(len(deleted["inverse"]["members"]), 2)
        restored = self.apply(deleted["inverse"])
        self.assertEqual(restored["graph"]["edges"], before["edges"])
        self.assertEqual(next(line for line in restored["graph"]["plot_lines"] if line["id"] == line_id)["node_count"], 2)
        for original in before["nodes"]:
            current = next(node for node in restored["graph"]["nodes"] if node["id"] == original["id"])
            self.assertEqual(current["revision"], original["revision"] + 2)
            self.assertEqual({key: value for key, value in current.items() if key not in {"revision", "updated_at", "plot_lines"}},
                             {key: value for key, value in original.items() if key not in {"revision", "updated_at", "plot_lines"}})
            self.assertEqual([line["id"] for line in current["plot_lines"]], [line["id"] for line in original["plot_lines"]])
        with sqlite3.connect(self.database) as connection:
            self.assertEqual(list(connection.execute("SELECT node_id,plot_line_id,created_at FROM story_plot_node_lines ORDER BY node_id,plot_line_id")), original_links)
            details = json.loads(connection.execute("SELECT details FROM audit_events WHERE action='story_plot_line.restored'").fetchone()[0])
            self.assertFalse(details["metadata_only"])

    def test_restore_preserves_intervening_node_content_without_replacing_memberships(self):
        operation, _ = self.fixture_with_members()
        deleted = self.apply(operation)
        node = deleted["graph"]["nodes"][0]
        from backend.app.schemas.plot import PlotNodeCreate
        value = {field: node[field] for field in PlotNodeCreate.model_fields}
        value["references"] = [{key: reference[key] for key in ["target_type", "target_id", "relation", "evidence"]}
                               for reference in node["references"]]
        response = self.client.put(f"/api/plot-nodes/{node['id']}", json=value | {"revision": node["revision"], "title": "新标题", "author_notes": "保留新备注"})
        self.assertEqual(response.status_code, 200, response.text)
        restored = self.apply(deleted["inverse"])
        result = next(item for item in restored["graph"]["nodes"] if item["id"] == node["id"])
        self.assertEqual((result["title"], result["author_notes"]), ("新标题", "保留新备注"))

    def test_all_graph_collections_are_checked_before_writing(self):
        operation, _ = self.fixture_with_members()
        edge = self.client.post(f"/api/novels/{self.novel_id}/plot-edges", json={"source": self.nodes[0]["id"], "target": self.nodes[1]["id"]})
        self.assertEqual(edge.status_code, 201, edge.text)
        before = self.state()
        for field in ["node_revisions", "edge_revisions", "plot_line_revisions"]:
            for kind in ["missing", "extra", "stale"]:
                payload = self.request(operation)
                entries = payload["expected"][field]
                identifier = next(iter(entries))
                if kind == "missing":
                    del entries[identifier]
                elif kind == "extra":
                    entries["foreign"] = 1
                else:
                    entries[identifier] += 1
                response = self.client.post(f"/api/novels/{self.novel_id}/plot-graph/line-operations", json=payload)
                self.assertEqual(response.status_code, 409, response.text)
                self.assertEqual(self.state(), before)

    def test_restore_rejects_omitted_extra_and_forged_members_without_partial_writes(self):
        operation, _ = self.fixture_with_members()
        deleted = self.apply(operation)
        before = self.state()
        for change in ["omit", "replace", "timestamp", "value", "version", "revision"]:
            inverse = copy.deepcopy(deleted["inverse"])
            if change == "omit":
                inverse["members"].pop()
            elif change == "replace":
                inverse["members"][0]["version_id"] = inverse["members"][1]["version_id"]
            elif change == "timestamp":
                inverse["members"][0]["created_at"] = "伪造时间"
            elif change == "value":
                inverse["value"]["name"] = "伪造名称"
            elif change == "version":
                inverse["version_id"] = "missing"
            else:
                inverse["deleted_revision"] += 1
            self.apply(inverse, status=404 if change == "version" else 409)
            self.assertEqual(self.state(), before)
        self.apply(deleted["inverse"])

    def test_changed_memberships_refuse_restore_and_keep_the_deleted_line_absent(self):
        operation, _ = self.fixture_with_members()
        deleted = self.apply(operation)
        node = deleted["graph"]["nodes"][0]
        self.client.put(f"/api/plot-nodes/{node['id']}/plot-lines", json={"revision": node["revision"], "plot_line_ids": []}).raise_for_status()
        before = self.state()
        self.apply(deleted["inverse"], status=409)
        self.assertEqual(self.state(), before)

    def test_old_inverse_cannot_revive_a_restored_and_redeleted_line(self):
        created = self.create()
        deleted = self.apply(created["inverse"])
        restored = self.apply(deleted["inverse"])
        self.apply(deleted["inverse"], status=409)
        current_deleted = self.apply(restored["inverse"])
        before = self.state()
        self.apply(deleted["inverse"], status=409)
        self.assertEqual(self.state(), before)
        self.apply(current_deleted["inverse"])

    def test_cross_book_targets_and_history_are_rejected(self):
        created = self.create()
        other = self.client.post("/api/novels", json={"title": "其他作品"}).json()["id"]
        self.apply(created["inverse"], novel_id=other, status=404)
        deleted = self.apply(created["inverse"])
        before = self.state()
        self.apply(deleted["inverse"], novel_id=other, status=404)
        self.assertEqual(self.state(), before)
        self.apply({"action": "delete", "line_id": "missing"}, status=404)

    def test_strict_requests_reject_boolean_revisions_duplicate_members_and_unknown_fields(self):
        operation, _ = self.fixture_with_members()
        deleted = self.apply(operation)
        before = self.state()
        invalid = []
        for revision in [True, False, 1.0, "1", 0]:
            invalid.append(deleted["inverse"] | {"deleted_revision": revision})
        invalid.extend([
            deleted["inverse"] | {"members": deleted["inverse"]["members"] * 2},
            deleted["inverse"] | {"unexpected": True},
            {key: value for key, value in deleted["inverse"].items() if key != "members"},
            {"action": "create", "value": self.value, "members": []},
        ])
        for inverse in invalid:
            self.apply(inverse, status=422)
            self.assertEqual(self.state(), before)

    def test_same_name_and_timeline_protection_are_transactional(self):
        operation, _ = self.fixture_with_members()
        timeline = self.client.post(f"/api/novels/{self.novel_id}/timelines", json={"name": "主线时序", "kind": "plotline", "scope_id": operation["line_id"]}).json()
        before = self.state()
        self.apply(operation, status=409)
        self.assertEqual(self.state(), before)
        self.client.delete(f"/api/timelines/{timeline['id']}?revision={timeline['revision']}").raise_for_status()
        deleted = self.apply(operation)
        self.create()
        before = self.state()
        self.apply(deleted["inverse"], status=409)
        self.assertEqual(self.state(), before)

    def test_late_audit_failure_rolls_back_all_restored_members_and_versions(self):
        operation, _ = self.fixture_with_members()
        deleted = self.apply(operation)
        before = self.state()
        original = AuditRepository.record

        def failing(repository, action, *args, **kwargs):
            original(repository, action, *args, **kwargs)
            if action == "story_plot_line.members_restored":
                raise HTTPException(409, "模拟整批恢复末步失败")

        with patch.object(AuditRepository, "record", failing):
            self.apply(deleted["inverse"], status=409)
        self.assertEqual(self.state(), before)
        self.apply(deleted["inverse"])

    def test_deletion_failure_rolls_back_line_members_versions_and_audit(self):
        operation, _ = self.fixture_with_members()
        before = self.state()
        original = StoryPlotRepository.delete_plot_line

        def failing(repository, *args):
            original(repository, *args)
            raise HTTPException(409, "模拟删除末步失败")

        with patch.object(StoryPlotRepository, "delete_plot_line", failing):
            self.apply(operation, status=409)
        self.assertEqual(self.state(), before)
    def test_concurrent_restore_has_one_winner(self):
        operation, _ = self.fixture_with_members()
        deleted = self.apply(operation)
        payload = self.request(deleted["inverse"])
        barrier = Barrier(2)

        def request():
            barrier.wait()
            return self.client.post(f"/api/novels/{self.novel_id}/plot-graph/line-operations", json=payload).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(lambda _: request(), range(2))), [200, 409])
        self.assertEqual(len(self.graph()["plot_lines"]), 2)

    def test_backup_strips_session_credentials_and_import_only_allows_empty_metadata_restore(self):
        operation, _ = self.fixture_with_members()
        deleted = self.apply(operation)
        package = self.client.get(f"/api/novels/{self.novel_id}/backup").raise_for_status().json()
        self.assertEqual(package["version"], 30)
        for version in package["plot_line_versions"]:
            self.assertNotIn("_deleted_node_versions", json.loads(version["snapshot_json"]))
        restored = self.client.post("/api/backups/restore", json=package).raise_for_status().json()
        imported = self.client.get(f"/api/novels/{restored['id']}/plot-lines/deleted-history").raise_for_status().json()[0]
        inverse = copy.deepcopy(deleted["inverse"])
        inverse.update(line_id=imported["line_id"], version_id=imported["id"], members=[])
        self.apply(inverse, novel_id=restored["id"], status=409)
        response = self.client.post(f"/api/plot-lines/{imported['line_id']}/history/{imported['id']}/restore", json={})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["node_count"], 0)

    def test_normal_delete_has_no_structural_credential_but_metadata_recovery_still_works(self):
        created = self.create()
        line_id = created["inverse"]["line_id"]
        self.client.delete(f"/api/plot-lines/{line_id}?revision=1").raise_for_status()
        version = self.client.get(f"/api/plot-lines/{line_id}/history").json()[0]
        self.apply({"action": "restore", "line_id": line_id, "version_id": version["id"], "deleted_revision": 1, "value": self.value, "members": []}, status=409)
        self.client.post(f"/api/plot-lines/{line_id}/history/{version['id']}/restore", json={}).raise_for_status()

    def test_corrupted_member_index_is_rejected_without_partial_restore(self):
        operation, _ = self.fixture_with_members()
        deleted = self.apply(operation)
        version_id = deleted["inverse"]["version_id"]
        with sqlite3.connect(self.database) as connection:
            original = connection.execute("SELECT snapshot_json FROM story_plot_line_versions WHERE id=?", (version_id,)).fetchone()[0]
        for marker in [None, "invalid", deleted["inverse"]["members"] * 2, [{"node_id": "missing"}]]:
            snapshot = json.loads(original)
            snapshot["_deleted_node_versions"] = marker
            with sqlite3.connect(self.database) as connection:
                connection.execute("UPDATE story_plot_line_versions SET snapshot_json=? WHERE id=?", (json.dumps(snapshot), version_id))
            before = self.state()
            self.apply(deleted["inverse"], status=422)
            self.assertEqual(self.state(), before)
            response = self.client.get(f"/api/novels/{self.novel_id}/backup")
            self.assertEqual(response.status_code, 409, response.text)
        with sqlite3.connect(self.database) as connection:
            connection.execute("UPDATE story_plot_line_versions SET snapshot_json=? WHERE id=?", (original, version_id))
        self.apply(deleted["inverse"])

    def test_missing_member_history_rejects_restore_without_recreating_line(self):
        operation, _ = self.fixture_with_members()
        deleted = self.apply(operation)
        with sqlite3.connect(self.database) as connection:
            connection.execute("DELETE FROM story_plot_node_versions WHERE id=?", (deleted["inverse"]["members"][0]["version_id"],))
        before = self.state()
        self.apply(deleted["inverse"], status=409)
        self.assertEqual(self.state(), before)

    def test_member_history_identity_and_membership_corruption_is_rejected(self):
        operation, _ = self.fixture_with_members()
        deleted = self.apply(operation)
        member_id = deleted["inverse"]["members"][0]["version_id"]
        with sqlite3.connect(self.database) as connection:
            original = json.loads(connection.execute("SELECT snapshot_json FROM story_plot_node_versions WHERE id=?", (member_id,)).fetchone()[0])
        for changes in [{"id": "foreign"}, {"novel_id": "foreign"}, {"revision": 100},
                        {"plot_line_ids": []}, {"plot_line_ids": [operation["line_id"]] * 2},
                        {"plot_line_ids": [False, operation["line_id"]]}]:
            with sqlite3.connect(self.database) as connection:
                connection.execute("UPDATE story_plot_node_versions SET snapshot_json=? WHERE id=?", (json.dumps(original | changes), member_id))
            before = self.state()
            self.apply(deleted["inverse"], status=422)
            self.assertEqual(self.state(), before)
        with sqlite3.connect(self.database) as connection:
            connection.execute("UPDATE story_plot_node_versions SET snapshot_json=? WHERE id=?", (json.dumps(original), member_id))
        self.apply(deleted["inverse"])

    def test_recover_does_not_recreate_a_deleted_member_node(self):
        operation, _ = self.fixture_with_members()
        deleted = self.apply(operation)
        node = deleted["graph"]["nodes"][0]
        self.client.delete(f"/api/plot-nodes/{node['id']}?revision={node['revision']}").raise_for_status()
        before = self.state()
        self.apply(deleted["inverse"], status=409)
        self.assertEqual(self.state(), before)

    def test_revision_limit_rejects_reversible_delete_before_writes(self):
        operation, _ = self.fixture_with_members()
        with sqlite3.connect(self.database) as connection:
            connection.execute("UPDATE story_plot_nodes SET revision=? WHERE id=?", (2**53 - 1, self.nodes[0]["id"]))
        before = self.state()
        self.apply(operation, status=409)
        self.assertEqual(self.state(), before)
