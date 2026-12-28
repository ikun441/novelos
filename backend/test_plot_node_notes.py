import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from threading import Barrier
from typing import Any
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from backend import main
from backend.app.repositories.writing import AuditRepository
from backend.app.schemas.story_context import StoryContextSelection
from backend.app.services.report_sources import report_materials
from backend.app.services.story_context import story_candidates


NOTES = {
    "author_notes": "　私记：作者 🌊 \r\n",
    "agent_notes": "\t私记：Agent 手稿\n第二行  ",
    "plot_logic": " 私记：潮汐与航期 e\u0301 ",
    "creative_intent": "\n私记：留白　",
}
EMPTY = dict.fromkeys(NOTES, "")


class PlotNodeNotesApiTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        database = root / "plot-notes.sqlite3"
        stack.enter_context(patch.dict(os.environ, {
            "NOVELOS_DATABASE": str(database), "OPENAI_API_KEY": "", "OPENAI_BASE_URL": "",
            "OPENAI_MODEL": "", "OPENAI_API_FORMAT": "",
        }))
        stack.enter_context(patch.multiple(main, DATABASE=database, NOVELS=(), NOTES=(), WORKERS=set(), REPORT_WORKERS={}))
        stack.enter_context(patch("backend.app.core.secrets.LOCAL_ENV_FILE", root / "unused"))
        for owner, method in (
            (main, "generate_text"), (main.SECRET_STORE, "get"), (main.SECRET_STORE, "get_for_reference"),
            (httpx.HTTPTransport, "handle_request"), (httpx.AsyncHTTPTransport, "handle_async_request"),
        ):
            guard = stack.enter_context(patch.object(owner, method, side_effect=AssertionError("禁止模型或外部请求")))
            stack.callback(guard.assert_not_called)
        self.client = stack.enter_context(TestClient(main.app, raise_server_exceptions=False))
        self.novel_id = self.request("POST", "/api/novels", 201, json={"title": "潮汐"})["id"]
        self.book = f"/api/novels/{self.novel_id}"
        self.graph = self.book + "/plot-graph"
        self.nodes = self.book + "/plot-nodes"
        chapter = self.request("GET", self.book)["chapters"][0]
        self.payload: dict[str, Any] = {
            "title": "归港", "summary": "船只抵达港口",
            "references": [{"target_type": "chapter", "target_id": chapter["id"], "relation": "发生于"}],
        }
        self.node = self.request("POST", self.nodes, 201, json=self.payload | NOTES)
        self.url = f"/api/plot-nodes/{self.node['id']}"

    def request(self, method, url, expected=200, **options):
        response = self.client.request(method, url, **options)
        self.assertEqual(response.status_code, expected, response.text[:400])
        if expected != 204:
            return response.json()

    def assert_notes(self, record, expected=NOTES):
        self.assertEqual({name: record[name] for name in NOTES}, expected)

    def assert_private(self, data):
        text = json.dumps(data, ensure_ascii=False)
        for token in (*NOTES, "私记"):
            self.assertNotIn(token, text)

    def snapshot(self, revision):
        with main.database() as connection:
            row = connection.execute(
                "SELECT snapshot_json FROM story_plot_node_versions WHERE node_id=? AND revision=?",
                (self.node["id"], revision),
            ).fetchone()
            return json.loads(row[0])

    def replace_snapshot(self, version_id, snapshot):
        with main.database() as connection:
            connection.execute("UPDATE story_plot_node_versions SET snapshot_json=? WHERE id=?",
                               (json.dumps(snapshot), version_id))

    def state(self):
        tables = ("story_plot_nodes", "story_plot_node_versions", "story_plot_node_references",
                  "story_plot_node_lines", "audit_events")
        with main.database() as connection:
            return {table: [tuple(row) for row in connection.execute(f"SELECT * FROM {table} ORDER BY rowid")]
                    for table in tables}

    def test_round_trip_defaults_legacy_put_partial_edit_and_explicit_clear(self):
        self.assert_notes(self.node)
        self.assertEqual(self.request("GET", self.url), self.node)
        self.assertEqual(self.request("GET", self.nodes), [self.node])
        self.assertEqual(self.request("GET", self.graph)["nodes"], [self.node])
        self.assert_notes(self.request("POST", self.nodes, 201, json={"title": "无备注"}), EMPTY)
        legacy = self.request("PUT", self.url, json=self.payload | {"revision": 1, "title": "靠岸"})
        self.assert_notes(legacy)
        edits = {"agent_notes": "", "creative_intent": " \t\n　"}
        updated = self.request("PUT", self.url, json=self.payload | edits | {"revision": 2})
        self.assert_notes(updated, NOTES | edits)
        self.assertEqual(self.request("GET", self.url), updated)
        cleared = self.request("PUT", self.url, json=self.payload | EMPTY | {"revision": 3})
        self.assert_notes(cleared, EMPTY)
        self.assertEqual(cleared["revision"], 4)
        self.assert_notes(self.snapshot(3), NOTES | edits)

    def test_strict_unicode_boundaries_for_create_and_update(self):
        limit = "🌊" * 3996 + "e\u0301 \n"
        maximum = dict.fromkeys(NOTES, limit)
        self.assert_notes(self.request("POST", self.nodes, 201, json=self.payload | maximum), maximum)
        self.assert_notes(self.request("PUT", self.url, json=self.payload | maximum | {"revision": 1}), maximum)
        before = self.state()
        invalid_notes: tuple[object, ...] = (None, False, 1, 0.5, [], {}, "私记\x00后", limit + " ")
        for name in NOTES:
            for value in invalid_notes:
                with self.subTest(name=name, value_type=type(value)):
                    invalid = self.payload | {name: value}
                    self.request("POST", self.nodes, 422, json=invalid)
                    self.request("PUT", self.url, 422, json=invalid | {"revision": 2})
        self.assertEqual(self.state(), before)

    def test_competing_note_edits_save_one_complete_revision(self):
        barrier = Barrier(2)

        def save(label):
            notes = {name: label + value for name, value in NOTES.items()}
            barrier.wait(timeout=5)
            return notes, self.client.put(self.url, json=self.payload | notes | {"revision": 1})

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(save, ("甲", "乙")))
        self.assertEqual(sorted(response.status_code for _, response in results), [200, 409])
        winner = next(notes for notes, response in results if response.status_code == 200)
        current = self.request("GET", self.url)
        self.assertEqual(current["revision"], 2)
        self.assert_notes(current, winner)
        self.assertEqual(len(self.request("GET", self.url + "/history")), 1)
        self.assert_notes(self.snapshot(1))

    def test_version_guards_restore_delete_and_private_summaries(self):
        changed = {name: value + "新版" for name, value in NOTES.items()}
        self.request("PUT", self.url, json=self.payload | changed | {"revision": 1})
        self.assert_notes(self.snapshot(1))
        version, = self.request("GET", self.url + "/history")
        self.assertEqual(set(version), {"id", "node_id", "novel_id", "revision", "source", "title", "summary",
                                        "kind", "level", "status", "created_at"})
        self.assertEqual(version["summary"], self.payload["summary"])
        restore = f"{self.url}/history/{version['id']}/restore"
        before = self.state()
        self.request("PUT", self.url, 409, json=self.payload | EMPTY | {"revision": 1})
        self.request("DELETE", self.url + "?revision=1", 409)
        self.request("POST", restore, 409, json={"expected_revision": 1})
        self.assertEqual(self.state(), before)
        restored = self.request("POST", restore, json={"expected_revision": 2})
        self.assert_notes(restored)
        self.assert_notes(self.snapshot(2), changed)
        self.request("DELETE", self.url + "?revision=3", 204)
        self.assert_notes(self.snapshot(3))
        history = self.request("GET", self.url + "/history")
        deleted, = self.request("GET", self.graph + "/deleted-history")
        self.assertEqual([item["source"] for item in history], ["delete", "restore", "update"])
        self.assert_private([history, deleted])
        recovered = self.request("POST", f"{self.url}/history/{deleted['version_id']}/restore", json={})
        self.assertEqual(recovered["revision"], 4)
        self.assert_notes(recovered)
        self.assertEqual(recovered["references"][0]["target_id"], self.payload["references"][0]["target_id"])
        with main.database() as connection:
            details = [json.loads(row[0]) for row in connection.execute("SELECT details FROM audit_events")]
        self.assert_private(details)

    def test_legacy_and_corrupt_snapshots_for_active_and_deleted_nodes(self):
        self.request("PUT", self.url, json=self.payload | {"revision": 1})
        version, = self.request("GET", self.url + "/history")
        restore = f"{self.url}/history/{version['id']}/restore"
        legacy = {key: value for key, value in self.snapshot(1).items() if key not in NOTES}
        for payload in ({"expected_revision": 2}, {}):
            for name, invalid in zip(NOTES, (None, 42, "私记\x00", "🌊" * 4001)):
                self.replace_snapshot(version["id"], legacy | {name: invalid})
                before = self.state()
                self.assert_private(self.request("POST", restore, 422, json=payload))
                self.assertEqual(self.state(), before)
            self.replace_snapshot(version["id"], legacy)
            restored = self.request("POST", restore, json=payload)
            self.assert_notes(restored, EMPTY)
            if payload:
                self.assert_notes(self.snapshot(2))
                self.request("DELETE", self.url + "?revision=3", 204)
        self.assertEqual(restored["revision"], 4)

    def link_line(self):
        line = self.request("POST", self.book + "/plot-lines", 201, json={"name": "航线"})
        linked = self.request("PUT", self.url + "/plot-lines", json={"revision": 1, "plot_line_ids": [line["id"]]})
        self.assert_notes(linked)
        return line, linked

    def test_layout_and_line_membership_survive_delete_and_restore(self):
        line, linked = self.link_line()
        node_id = self.node["id"]
        layout = self.request("PUT", self.graph + "/layout", json={"node_revisions": {node_id: 2}})
        self.assert_notes(layout["nodes"][0])
        moved = self.request("PUT", self.graph + "/positions", json={
            "node_revisions": {node_id: 3}, "positions": {node_id: {"x": -35, "y": 119}},
        })["nodes"][0]
        self.assert_notes(moved)
        self.request("DELETE", self.url + "?revision=4", 204)
        deleted, = self.request("GET", self.graph + "/deleted-history")
        restore = f"{self.url}/history/{deleted['version_id']}/restore"
        recovered = self.request("POST", restore, json={})
        self.assert_notes(recovered)
        self.assertEqual(recovered["position"], moved["position"])
        self.assertEqual(recovered["plot_lines"], linked["plot_lines"])
        self.request("DELETE", f"/api/plot-lines/{line['id']}?revision=1", 204)
        unlinked = self.request("GET", self.url)
        self.assertEqual((unlinked["revision"], unlinked["plot_lines"]), (6, []))
        self.assert_notes(unlinked)
        for revision in range(1, 6):
            self.assert_notes(self.snapshot(revision))
        self.request("PUT", self.url, json=self.payload | EMPTY | {"revision": 6})
        before = self.state()
        self.request("POST", restore, 409, json={"expected_revision": 7})
        self.assertEqual(self.state(), before)

    def test_agent_materials_omit_notes_and_branch_merge_only_edits_summary(self):
        line, linked = self.link_line()
        with main.unit_of_work() as work:
            selection = StoryContextSelection(plot_line_ids=[line["id"]])
            candidates = story_candidates(work.session, self.novel_id, selection)
            report = report_materials(work.session, self.novel_id, "plot", None, {"read_story_graph"})
        for material in (candidates, report):
            self.assertIn(self.payload["summary"], json.dumps(material, ensure_ascii=False))
            self.assert_private(material)
        target = {"kind": "plot_node", "target_id": linked["id"]}
        branch = self.request("POST", self.book + "/branches", 201, json={"name": "新航线", "targets": [target]})
        self.assert_private(branch)
        path = f"{self.book}/branches/{branch['id']}"
        draft = self.request("PUT", path, json={"revision": branch["revision"], "changes": [target | {"draft": "改道"}]})
        self.request("POST", path + "/merge", json={
            "revision": draft["revision"], "confirm_merge": True, "targets": [target | {"current_revision": 2}],
        })
        merged = self.request("GET", self.url)
        self.assertEqual(merged["summary"], "改道")
        self.assertEqual(merged["references"], linked["references"])
        self.assertEqual(merged["plot_lines"], linked["plot_lines"])
        self.assert_notes(merged)
        self.assert_notes(self.snapshot(2))

    def test_backups_preserve_active_and_deleted_notes_without_leaking_to_preview(self):
        updated = NOTES | {"author_notes": "新稿🌊", "agent_notes": ""}
        self.request("PUT", self.url, json=self.payload | updated | {"revision": 1})
        removed = self.request("POST", self.nodes, 201, json={"title": "被删节点"} | NOTES)
        self.request("DELETE", f"/api/plot-nodes/{removed['id']}?revision=1", 204)
        copies: list[str] = []
        for file_format in ("json", "zip"):
            with self.subTest(file_format=file_format):
                response = self.client.get(self.book + "/backup", params={"format": file_format})
                self.assertEqual(response.status_code, 200)
                options = {"content": response.content, "headers": {"content-type": response.headers["content-type"]}}
                preview = self.request("POST", "/api/backups/preview", **options)
                self.assertEqual((preview["version"], preview["plot_nodes"], preview["plot_node_versions"]), (28, 1, 2))
                self.assert_private(preview)
                novel_id = self.request("POST", "/api/backups/restore", 201, **options)["id"]
                book = f"/api/novels/{novel_id}"
                graph = book + "/plot-graph"
                node, = self.request("GET", graph)["nodes"]
                self.assert_notes(node, updated)
                self.assertNotEqual(node["id"], self.node["id"])
                self.assertNotIn(node["id"], copies)
                copies.append(node["id"])
                path = f"/api/plot-nodes/{node['id']}/history"
                history, = self.request("GET", path)
                previous = self.request("POST", f"{path}/{history['id']}/restore", json={"expected_revision": 2})
                self.assert_notes(previous)
                self.assertNotEqual(previous["references"][0]["target_id"], self.payload["references"][0]["target_id"])
                deleted, = self.request("GET", graph + "/deleted-history")
                self.assert_private([history, deleted])
                self.assertNotEqual(deleted["id"], removed["id"])
                recovered = self.request("POST", f"/api/plot-nodes/{deleted['id']}/history/{deleted['version_id']}/restore", json={})
                self.assert_notes(recovered)
                self.assertEqual(recovered["novel_id"], novel_id)
                self.assert_notes(self.request("GET", self.url), updated)
                self.assertEqual(len(self.request("GET", self.graph + "/deleted-history")), 1)
        with main.database() as connection:
            self.assert_private([row[0] for row in connection.execute("SELECT details FROM audit_events")])
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_pre_notes_snapshots_are_readable_in_legacy_and_current_backups(self):
        self.request("PUT", self.url, json=self.payload | {"revision": 1})
        package = self.request("GET", self.book + "/backup")
        snapshot = self.snapshot(1)
        for field in NOTES:
            del snapshot[field]
        package["plot_node_versions"][0]["snapshot_json"] = json.dumps(snapshot)
        for version in (28, 27, 26, 25):
            with self.subTest(version=version):
                if version == 25:
                    for field in NOTES:
                        del package["plot_nodes"][0][field]
                restored = self.request("POST", "/api/backups/restore", 201, json=package | {"version": version})
                copy = self.request("GET", f"/api/novels/{restored['id']}/backup")
                self.assertEqual(copy["version"], 28)
                self.assert_notes(copy["plot_nodes"][0], NOTES if version >= 26 else EMPTY)
                history, = copy["plot_node_versions"]
                self.assert_notes(json.loads(history["snapshot_json"]), EMPTY)
                previous = self.request("POST", f"/api/plot-nodes/{history['node_id']}/history/{history['id']}/restore",
                                        json={"expected_revision": 2})
                self.assert_notes(previous, EMPTY)

    def test_invalid_fields_and_forged_backup_versions_are_rejected_before_writes(self):
        self.request("PUT", self.url, json=self.payload | {"revision": 1})
        package = self.request("GET", self.book + "/backup")
        node, = package["plot_nodes"]
        history, = package["plot_node_versions"]
        snapshot = self.snapshot(1)
        before = self.state()

        def invalid(document):
            for action in ("preview", "restore"):
                self.assert_private(self.request("POST", f"/api/backups/{action}", 422, json=document))

        def with_history(raw):
            return package | {"plot_node_versions": [history | {"snapshot_json": raw}]}

        invalid_notes: tuple[object, ...] = (None, 1, False, [], "\x00", "🪐" * 4001)
        for field in NOTES:
            for wrong in invalid_notes:
                with self.subTest(field=field, error=type(wrong).__name__):
                    invalid(package | {"plot_nodes": [node | {field: wrong}]})
                    invalid(with_history(json.dumps(snapshot | {field: wrong})))
            invalid(package | {"plot_nodes": [{key: value for key, value in node.items() if key != field}]})
            invalid(with_history(json.dumps({key: value for key, value in snapshot.items() if key != field})))
        invalid(package | {"plot_nodes": [{key: value for key, value in node.items() if key not in NOTES}]})
        invalid(package | {"version": 25, "plot_nodes": [node | EMPTY]})
        invalid(with_history(json.dumps(snapshot | EMPTY)) | {"version": 25})
        invalid(with_history('{"author_notes":"重复",' + json.dumps(snapshot)[1:]))
        self.assertEqual(self.state(), before)
        with main.database() as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM novels").fetchone()[0], 1)

    def test_damaged_storage_missing_columns_and_failed_history_write_do_not_drop_notes(self):
        self.request("PUT", self.url, json=self.payload | {"revision": 1})
        package = self.request("GET", self.book + "/backup")
        before = self.state()
        with main.database() as connection:
            connection.execute("CREATE TRIGGER failed_history BEFORE INSERT ON story_plot_node_versions "
                               "BEGIN SELECT RAISE(ABORT, 'test'); END")
        self.request("POST", "/api/backups/restore", 409, json=package)
        self.assertEqual(self.state(), before)
        with main.database() as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM novels").fetchone()[0], 1)
            connection.execute("UPDATE story_plot_nodes SET author_notes=?", ("超" * 4001,))
        self.request("GET", self.book + "/backup", 409)
        with main.database() as connection:
            connection.execute("UPDATE story_plot_nodes SET author_notes='' ")
        version, = self.request("GET", self.url + "/history")
        partial = self.snapshot(1)
        del partial["creative_intent"]
        self.replace_snapshot(version["id"], partial)
        self.request("GET", self.book + "/backup", 409)
        self.request("POST", f"{self.url}/history/{version['id']}/restore", 422, json={"expected_revision": 2})
        with main.database() as connection:
            connection.execute("ALTER TABLE story_plot_nodes DROP COLUMN author_notes")
        self.request("GET", self.book + "/backup", 503)
        self.request("POST", "/api/backups/restore", 503, json=package)

    def test_cross_book_operations_and_audit_failure_are_atomic(self):
        other = self.request("POST", "/api/novels", 201, json={"title": "彼岸"})
        foreign = f"/api/novels/{other['id']}"
        self.assertEqual(self.request("GET", foreign + "/plot-graph")["nodes"], [])
        line = self.request("POST", foreign + "/plot-lines", 201, json={"name": "彼岸航线"})
        chapter = self.request("GET", foreign)["chapters"][0]
        reference = self.payload["references"][0] | {"target_id": chapter["id"]}
        node = self.request("POST", foreign + "/plot-nodes", 201, json={"title": "外书", "author_notes": "外书私记"})
        self.request("DELETE", f"/api/plot-nodes/{node['id']}?revision=1", 204)
        deleted, = self.request("GET", foreign + "/plot-graph/deleted-history")
        payload = self.payload | EMPTY | {"revision": 1}
        before = self.state()
        self.request("PUT", self.url, 422, json=payload | {"references": [reference]})
        self.request("PUT", self.url + "/plot-lines", 422, json={"revision": 1, "plot_line_ids": [line["id"]]})
        self.request("POST", f"{self.url}/history/{deleted['version_id']}/restore", 404, json={"expected_revision": 1})
        with patch.object(AuditRepository, "record", side_effect=RuntimeError("audit failed")) as audit:
            self.request("PUT", self.url, 500, json=payload)
            audit.assert_called_once()
        self.assertEqual(self.state(), before)
