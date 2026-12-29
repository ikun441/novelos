import copy
import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from alembic import command
from alembic.config import Config

from backend import main, test_plot_node_notes
from backend.app.core.database import BACKEND_DIRECTORY, database_connection, upgrade_database
from backend.app.repositories.writing import AuditRepository
from backend.app.services.backups import build_archive, build_backup, parse_import_document, restore_backup


class PlotLineHistoryTests(unittest.TestCase):
    def setUp(self):
        self.api = test_plot_node_notes.PlotNodeNotesApiTests()
        self.addCleanup(self.api.doCleanups)
        self.api.setUp()
        self.request = self.api.request
        self.book = self.api.book
        self.line = self.request("POST", self.book + "/plot-lines", 201, json={"name": "归港主线"})
        self.url = f"/api/plot-lines/{self.line['id']}"

    def update(self, line=None, **changes):
        current = line or self.line
        payload = {key: current[key] for key in ("name", "kind", "description", "color", "position", "revision")}
        return self.request("PUT", self.url, json=payload | changes)

    def history(self):
        return self.request("GET", self.url + "/history")

    def deleted(self, book=None):
        return self.request("GET", (book or self.book) + "/plot-lines/deleted-history")

    def restore(self, version, expected=200, revision=None, url=None):
        return self.request("POST", (url or self.url) + f"/history/{version['id']}/restore", expected,
                            json={} if revision is None else {"expected_revision": revision})

    def delete(self, line=None):
        current = line or self.line
        return self.request("DELETE", self.url + f"?revision={current['revision']}", 204)

    def state(self):
        with main.database() as connection:
            return {table: [tuple(row) for row in connection.execute(f"SELECT * FROM {table} ORDER BY rowid")]
                    for table in ("story_plot_lines", "story_plot_line_versions", "story_plot_nodes",
                                  "story_plot_node_lines", "story_plot_node_versions", "audit_events")}

    @staticmethod
    def books():
        with main.database() as connection:
            return [tuple(row) for row in connection.execute("SELECT * FROM novels ORDER BY id")]

    def replace_snapshot(self, version, snapshot):
        with main.database() as connection:
            connection.execute("PRAGMA ignore_check_constraints=ON")
            connection.execute("UPDATE story_plot_line_versions SET snapshot_json=? WHERE id=?",
                               (snapshot, version["id"]))

    def test_update_history_restores_metadata_and_keeps_live_membership(self):
        node = self.api.node
        self.request("PUT", f"/api/plot-nodes/{node['id']}/plot-lines",
                     json={"revision": node["revision"], "plot_line_ids": [self.line["id"]]})
        updated = self.update(name="命运支线", kind="人物线", description="记录船长的选择", color="#abcdef", position=7)
        history = self.history()
        self.assertEqual(len(history), 1)
        self.assertEqual((history[0]["line_id"], history[0]["source"], history[0]["name"]),
                         (self.line["id"], "update", "归港主线"))
        before_node = self.request("GET", f"/api/plot-nodes/{node['id']}")
        restored = self.restore(history[0], revision=updated["revision"])
        self.assertEqual((restored["name"], restored["kind"], restored["revision"], restored["node_count"]),
                         (self.line["name"], self.line["kind"], 3, 1))
        after_node = self.request("GET", f"/api/plot-nodes/{node['id']}")
        self.assertEqual({key: value for key, value in after_node.items() if key != "plot_lines"},
                         {key: value for key, value in before_node.items() if key != "plot_lines"})
        self.assertEqual([item["id"] for item in after_node["plot_lines"]], [self.line["id"]])
        self.assertEqual([item["source"] for item in self.history()], ["restore", "update"])
        self.assertEqual(self.deleted(), [])

    def test_deleted_line_restores_empty_metadata_and_never_relinks_nodes(self):
        node = self.request("PUT", f"/api/plot-nodes/{self.api.node['id']}/plot-lines",
                            json={"revision": self.api.node["revision"], "plot_line_ids": [self.line["id"]]})
        updated = self.update(name="新主线")
        first = self.history()[0]
        self.delete(updated)
        tombstone = self.deleted()[0]
        self.assertEqual((tombstone["line_id"], tombstone["revision"]), (self.line["id"], 2))
        detached = self.request("GET", f"/api/plot-nodes/{node['id']}")
        self.assertEqual((detached["revision"], detached["plot_lines"]), (node["revision"] + 1, []))
        restored = self.restore(first)
        self.assertEqual((restored["revision"], restored["name"], restored["node_count"]), (3, "归港主线", 0))
        self.assertEqual(restored["created_at"], self.line["created_at"])
        self.assertEqual(self.request("GET", f"/api/plot-nodes/{node['id']}"), detached)
        self.assertEqual(self.deleted(), [])
        self.delete(restored)
        self.assertEqual(self.restore(self.deleted()[0])["revision"], 4)
        self.assertEqual([item["revision"] for item in self.history()], [3, 2, 1])

    def test_stale_updates_deletes_and_restores_are_atomic(self):
        current = self.update(name="更新")
        version = self.history()[0]
        before = self.state()
        original_payload = {key: self.line[key] for key in ("name", "kind", "description", "color", "position", "revision")}
        self.request("PUT", self.url, 409, json=original_payload)
        self.request("DELETE", self.url + "?revision=1", 409)
        self.restore(version, expected=409, revision=1)
        self.restore(version, expected=422)
        for invalid in (True, False, "2", 2.0, 0):
            self.restore(version, expected=422, revision=invalid)
        self.assertEqual(self.state(), before)
        self.delete(current)
        before = self.state()
        self.restore(version, expected=409, revision=current["revision"])
        self.assertEqual(self.state(), before)

    def test_same_name_conflict_rolls_back_archive_and_audit(self):
        current = self.update(name="更名")
        version = self.history()[0]
        self.request("POST", self.book + "/plot-lines", 201, json={"name": "归港主线"})
        before = self.state()
        self.restore(version, expected=409, revision=current["revision"])
        self.assertEqual(self.state(), before)
        self.delete(current)
        before = self.state()
        self.restore(version, expected=409)
        self.assertEqual(self.state(), before)

    def test_protected_line_delete_does_not_create_history(self):
        self.request("POST", self.book + "/timelines", 201,
                     json={"name": "主线时间", "kind": "plotline", "scope_id": self.line["id"]})
        before = self.state()
        self.request("DELETE", self.url + "?revision=1", 409)
        self.assertEqual(self.state(), before)

    def test_history_and_restore_reject_cross_line_version_and_cross_book_identity(self):
        other_book = self.request("POST", "/api/novels", 201, json={"title": "另一作品"})
        other = self.request("POST", f"/api/novels/{other_book['id']}/plot-lines", 201, json={"name": "归港主线"})
        self.update(name="更新")
        version = self.history()[0]
        self.assertEqual(self.deleted(f"/api/novels/{other_book['id']}"), [])
        before = self.state()
        self.restore(version, expected=404, url=f"/api/plot-lines/{other['id']}")
        self.assertEqual(self.state(), before)
        with main.database() as connection:
            connection.execute("UPDATE story_plot_lines SET novel_id=? WHERE id=?", (other_book["id"], self.line["id"]))
        before = self.state()
        self.request("GET", self.url + "/history", 409)
        self.restore(version, expected=409, revision=2)
        self.assertEqual(self.state(), before)

    def test_missing_line_and_version_are_not_successful_empty_histories(self):
        self.assertEqual(self.history(), [])
        self.request("GET", "/api/plot-lines/missing/history", 404)
        self.request("GET", "/api/novels/missing/plot-lines/deleted-history", 404)
        self.restore({"id": "missing"}, expected=404)

    def test_corrupt_history_fails_closed_without_partial_writes(self):
        current = self.update(name="更新")
        version = self.history()[0]
        snapshot = {key: self.line[key] for key in self.line if key != "node_count"}
        invalid = ["{}", "[]", '{"id":"first","id":"second"}',
                   json.dumps(snapshot | {"id": "another"}), json.dumps(snapshot | {"novel_id": "foreign"}),
                   json.dumps(snapshot | {"revision": 7}), json.dumps(snapshot | {"position": True}),
                   json.dumps(snapshot | {"name": "  "}), json.dumps(snapshot | {"color": "purple"}),
                   json.dumps(snapshot | {"description": 7}), json.dumps(snapshot | {"unexpected": "field"})]
        invalid.append(json.dumps(snapshot)[:-1] + ',"name":"duplicate"}')
        invalid.append('{"unexpected":' + "[" * 1200 + "0" + "]" * 1200 + "}")
        for value in invalid:
            with self.subTest(snapshot=value):
                self.replace_snapshot(version, value)
                before = self.state()
                self.request("GET", self.url + "/history", 422)
                self.restore(version, expected=422, revision=current["revision"])
                self.assertEqual(self.state(), before)

    def test_failed_audit_rolls_back_metadata_and_snapshot(self):
        before = self.state()
        original = AuditRepository.record
        def reject(repository, action, *args, **kwargs):
            if action == "story_plot_line.updated":
                raise RuntimeError("offline audit failure")
            return original(repository, action, *args, **kwargs)
        with patch.object(AuditRepository, "record", reject):
            payload = {key: self.line[key] for key in ("name", "kind", "description", "color", "position", "revision")}
            self.request("PUT", self.url, 500, json=payload | {"name": "不能保存"})
        self.assertEqual(self.state(), before)

    def test_restore_and_delete_audit_failures_are_atomic(self):
        current = self.update(name="更新")
        version = self.history()[0]
        original = AuditRepository.record
        for action in ("story_plot_line.deleted", "story_plot_line.restored"):
            before = self.state()
            def reject(repository, recorded_action, *args, **kwargs):
                if recorded_action == action:
                    raise RuntimeError("offline audit failure")
                return original(repository, recorded_action, *args, **kwargs)
            with self.subTest(action=action), patch.object(AuditRepository, "record", reject):
                if action.endswith("deleted"):
                    self.request("DELETE", self.url + f"?revision={current['revision']}", 500)
                else:
                    self.restore(version, expected=500, revision=current["revision"])
            self.assertEqual(self.state(), before)

    def test_future_history_revision_and_damaged_tombstone_block_restore(self):
        current = self.update(name="更新")
        version = self.history()[0]
        self.delete(current)
        tombstone = self.deleted()[0]
        self.replace_snapshot(tombstone, "{}")
        before = self.state()
        self.restore(version, expected=422)
        self.assertEqual(self.state(), before)
        with main.database() as connection:
            connection.execute("DELETE FROM story_plot_line_versions WHERE id=?", (tombstone["id"],))
            connection.execute("INSERT INTO story_plot_lines(id,novel_id,name,kind,description,color,position,revision,created_at,updated_at) "
                               "VALUES (?,?,?,?,?,?,?,?,?,?)",
                               tuple(self.line[key] for key in ("id", "novel_id", "name", "kind", "description", "color", "position", "revision", "created_at", "updated_at")))
        before = self.state()
        self.request("GET", self.url + "/history", 422)
        self.restore(version, expected=422, revision=1)
        self.assertEqual(self.state(), before)

    def test_parallel_restore_only_accepts_one_current_revision(self):
        current = self.update(name="更新")
        version = self.history()[0]
        barrier = Barrier(2)
        def restore_once():
            barrier.wait(timeout=5)
            return self.api.client.post(self.url + f"/history/{version['id']}/restore",
                                        json={"expected_revision": current["revision"]}).status_code
        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(restore_once) for _ in range(2)]
            statuses = sorted(future.result(timeout=20) for future in futures)
        self.assertEqual(statuses, [200, 409])
        self.assertEqual([item["revision"] for item in self.history()], [2, 1])

    def package_with_history(self):
        current = self.update(name="已删除线")
        self.request("PUT", f"/api/plot-nodes/{self.api.node['id']}/plot-lines",
                     json={"revision": self.api.node["revision"], "plot_line_ids": [self.line["id"]]})
        self.delete(current)
        active = self.request("POST", self.book + "/plot-lines", 201, json={"name": "活动线"})
        payload = {key: active[key] for key in ("name", "kind", "description", "color", "position", "revision")}
        self.request("PUT", f"/api/plot-lines/{active['id']}", json=payload | {"name": "活动线改名"})
        return self.request("GET", self.book + "/backup")

    def test_json_and_zip_roundtrip_remap_deleted_line_and_node_history_ids(self):
        package = self.package_with_history()
        self.assertEqual((package["version"], len(package["plot_line_versions"])), (29, 3))
        for options in ({"json": package}, {"content": build_archive(package), "headers": {"Content-Type": "application/zip"}}):
            with self.subTest(format="json" if "json" in options else "zip"):
                preview = self.request("POST", "/api/backups/preview", **options)
                self.assertEqual(preview["plot_line_versions"], 3)
                restored = self.request("POST", "/api/backups/restore", 201, **options)
                restored_book = f"/api/novels/{restored['id']}"
                exported = self.request("GET", restored_book + "/backup")
                self.assertEqual(len(exported["plot_line_versions"]), 3)
                tombstone = self.deleted(restored_book)[0]
                self.assertNotEqual(tombstone["line_id"], self.line["id"])
                self.assertNotIn(tombstone["id"], {item["id"] for item in package["plot_line_versions"]})
                archived_node = next(json.loads(item["snapshot_json"]) for item in exported["plot_node_versions"]
                                     if json.loads(item["snapshot_json"])["plot_line_ids"])
                self.assertEqual(archived_node["plot_line_ids"], [tombstone["line_id"]])
                before = self.state()
                line = self.restore(tombstone, url=f"/api/plot-lines/{tombstone['line_id']}")
                self.assertEqual((line["novel_id"], line["node_count"], line["revision"]), (restored["id"], 0, 3))
                self.assertEqual(self.deleted()[0]["line_id"], self.line["id"])
                self.assertGreater(len(self.state()["audit_events"]), len(before["audit_events"]))

    def test_json_and_zip_restore_to_empty_database_and_keep_history_after_source_delete(self):
        package = self.package_with_history()
        for content_type, raw in (("application/json", json.dumps(package).encode()),
                                  ("application/zip", build_archive(package))):
            with self.subTest(content_type=content_type), tempfile.TemporaryDirectory() as directory:
                database = Path(directory) / "restored.sqlite3"
                upgrade_database(database)
                with database_connection(database) as connection:
                    self.assertEqual(connection.execute("SELECT count(*) FROM novels").fetchone()[0], 0)
                    restored = restore_backup(connection, parse_import_document(raw, content_type))
                    exported = build_backup(connection, restored["id"])
                    self.assertEqual(len(exported["plot_line_versions"]), 3)
                    self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
                    original_ids = {item["line_id"] for item in package["plot_line_versions"]}
                    for version in exported["plot_line_versions"]:
                        snapshot = json.loads(version["snapshot_json"])
                        self.assertEqual((snapshot["novel_id"], snapshot["id"]), (restored["id"], version["line_id"]))
                        self.assertNotIn(version["line_id"], original_ids)
        self.request("DELETE", self.book, 204)
        self.request("GET", self.url + "/history", 404)
        with main.database() as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM story_plot_line_versions WHERE novel_id=?",
                                                (self.api.novel_id,)).fetchone()[0], 0)

    def test_v28_and_v1_backups_still_restore_without_inventing_line_history(self):
        package = self.request("GET", self.book + "/backup")
        for version in (1, 28):
            legacy = copy.deepcopy(package)
            legacy["version"] = version
            legacy.pop("plot_line_versions")
            if version == 1:
                for field in ("volumes", "research_documents", "research_citations", "story_branches", "story_branch_versions",
                              "decision_records", "decision_links", "plot_levels", "blueprints", "plot_nodes", "plot_lines",
                              "plot_node_lines", "plot_node_references", "plot_edges", "plot_node_versions", "plot_edge_versions"):
                    legacy.pop(field, None)
            with self.subTest(version=version):
                restored = self.request("POST", "/api/backups/restore", 201, json=legacy)
                exported = self.request("GET", f"/api/novels/{restored['id']}/backup")
                self.assertEqual(exported["plot_line_versions"], [])

    def test_invalid_backup_history_and_tampered_version_leave_no_copy(self):
        package = self.package_with_history()
        invalid_packages = []
        missing = copy.deepcopy(package)
        missing.pop("plot_line_versions")
        invalid_packages.append(missing)
        for version in (1, 28):
            invalid_packages.append(package | {"version": version})
        original = package["plot_line_versions"][0]
        for changes in ({"novel_id": "foreign"}, {"line_id": self.api.node["id"]}, {"revision": 10},
                        {"id": self.api.node["id"]}, {"snapshot_json": "{}"}):
            invalid = copy.deepcopy(package)
            invalid["plot_line_versions"][0] = original | changes
            invalid_packages.append(invalid)
        duplicate = copy.deepcopy(package)
        duplicate["plot_line_versions"].append(original | {"id": "duplicate-version"})
        invalid_packages.append(duplicate)
        for invalid in invalid_packages:
            with self.subTest(history=invalid.get("plot_line_versions")):
                before = self.books()
                self.request("POST", "/api/backups/preview", 422, json=invalid)
                self.request("POST", "/api/backups/restore", 422, json=invalid)
                self.assertEqual(self.books(), before)

    def test_orphaned_non_delete_history_is_not_resurrected_or_exported(self):
        self.update(name="修改后")
        version = self.history()[0]
        with main.database() as connection:
            connection.execute("DELETE FROM story_plot_lines WHERE id=?", (self.line["id"],))
        before = self.state()
        self.restore(version, expected=409)
        self.assertEqual(self.state(), before)
        self.assertEqual(self.deleted(), [])
        self.request("GET", self.book + "/backup", 409)

    def test_damaged_snapshot_and_identity_collision_cannot_be_exported(self):
        self.update(name="修改后")
        version = self.history()[0]
        self.replace_snapshot(version, "{}")
        self.request("GET", self.book + "/backup", 409)
        self.replace_snapshot(version, json.dumps({key: value for key, value in self.line.items() if key != "node_count"}))
        package = self.request("GET", self.book + "/backup")
        invalid = copy.deepcopy(package)
        history = invalid["plot_line_versions"][0]
        snapshot = json.loads(history["snapshot_json"])
        history["line_id"] = self.api.node["id"]
        snapshot["id"] = self.api.node["id"]
        history["snapshot_json"] = json.dumps(snapshot)
        self.request("POST", "/api/backups/restore", 422, json=invalid)

    def test_missing_history_table_blocks_new_backup_and_v29_restore(self):
        package = self.request("GET", self.book + "/backup")
        with main.database() as connection:
            connection.execute("DROP TABLE story_plot_line_versions")
        self.request("GET", self.book + "/backup", 503)
        self.request("POST", "/api/backups/restore", 503, json=package)


class PlotLineHistoryMigrationTests(unittest.TestCase):
    def test_upgrade_from_v46_keeps_live_lines_and_does_not_fabricate_history(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "before.sqlite3"
            configuration = Config(str(BACKEND_DIRECTORY / "alembic.ini"))
            configuration.set_main_option("sqlalchemy.url", f"sqlite:///{database}")
            command.upgrade(configuration, "0046_foreshadow_plot_links")
            with sqlite3.connect(database) as connection:
                connection.execute("PRAGMA foreign_keys=ON")
                connection.execute("INSERT INTO novels(id,title,genre,cover,target,created_at,updated_at) "
                                   "VALUES('book','旧作','幻想','moon',10000,'created','updated')")
                connection.execute("INSERT INTO story_plot_lines(id,novel_id,name,kind,description,color,position,revision,created_at,updated_at) "
                                   "VALUES('line','book','主线','主线','保留','#ABCDEF',3,8,'created','updated')")
                before = connection.execute("SELECT * FROM story_plot_lines").fetchall()
            for _ in range(2):
                upgrade_database(database)
                with sqlite3.connect(database) as connection:
                    self.assertEqual(connection.execute("SELECT version_num FROM alembic_version").fetchone()[0], "0053_agent_long_term_memory")
                    self.assertEqual(connection.execute("SELECT * FROM story_plot_lines").fetchall(), before)
                    self.assertEqual(connection.execute("SELECT * FROM story_plot_line_versions").fetchall(), [])
                    self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
            backups = list((database.parent / "backups").glob("*.pre-migration.*.sqlite3"))
            self.assertEqual(len(backups), 1)
            with sqlite3.connect(backups[0]) as connection:
                self.assertEqual(connection.execute("SELECT version_num FROM alembic_version").fetchone()[0], "0046_foreshadow_plot_links")
            with self.assertRaisesRegex(RuntimeError, "downgrade is disabled"):
                command.downgrade(configuration, "0046_foreshadow_plot_links")
