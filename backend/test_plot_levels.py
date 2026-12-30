import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from backend import main
from backend.app.repositories.writing import AuditRepository


def default_levels():
    names = ("决定全书走向", "重大转折", "重要剧情", "普通剧情", "补充内容")
    return [{"code": code, "name": name, "style": "plain"} for code, name in zip("SABCD", names)]


class PlotLevelApiTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        database = root / "levels.sqlite3"
        stack.enter_context(patch.dict(os.environ, {
            "NOVELOS_DATABASE": str(database), "OPENAI_API_KEY": "", "OPENAI_BASE_URL": "",
            "OPENAI_MODEL": "", "OPENAI_API_FORMAT": "",
        }))
        stack.enter_context(patch.object(main, "DATABASE", database))
        stack.enter_context(patch.multiple(main, NOVELS=(), NOTES=(), WORKERS=set(), REPORT_WORKERS={}))
        stack.enter_context(patch("backend.app.core.secrets.LOCAL_ENV_FILE", root / "unused"))
        for method in ("get_for_reference", "has_for_reference", "set_for_reference", "delete_for_reference"):
            guard = stack.enter_context(patch.object(main.SECRET_STORE, method, side_effect=AssertionError("禁止访问密钥")))
            stack.callback(guard.assert_not_called)
        for transport, method in (
            (httpx.HTTPTransport, "handle_request"), (httpx.AsyncHTTPTransport, "handle_async_request"),
        ):
            guard = stack.enter_context(patch.object(transport, method, side_effect=AssertionError("禁止外部请求")))
            stack.callback(guard.assert_not_called)
        self.client = stack.enter_context(TestClient(main.app, raise_server_exceptions=False))
        self.novel_id = self.request("POST", "/api/novels", 201, json={"title": "灯塔"})["id"]
        self.book = f"/api/novels/{self.novel_id}"
        self.url = self.book + "/plot-levels"

    def request(self, method, url, expected=200, **options):
        response = self.client.request(method, url, **options)
        self.assertEqual(response.status_code, expected, response.text)
        if expected != 204:
            return response.json()

    def events(self, novel_id):
        events = self.request("GET", "/api/audit-events", params={"novel_id": novel_id})
        return [event for event in events if event["target_type"] == "story_plot_levels"]

    def test_defaults_are_read_only_and_missing_novels_cannot_be_configured(self):
        defaults = {"revision": 0, "levels": default_levels()}
        self.assertEqual(self.request("GET", self.url), {"novel_id": self.novel_id, **defaults})
        self.request("PUT", self.url, 409, json=defaults | {"revision": 1})
        absent = "/api/novels/not-here/plot-levels"
        self.request("GET", absent, 404)
        for revision in (0, 1):
            self.request("PUT", absent, 404, json=defaults | {"revision": revision})
        with main.database() as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM story_plot_levels").fetchone()[0], 0)
        self.assertEqual(self.events(self.novel_id), [])
        saved = self.request("PUT", self.url, json=defaults)
        self.assertEqual(saved, {"novel_id": self.novel_id, "revision": 1, "levels": default_levels()})
        self.assertEqual(self.request("PUT", self.url, json=defaults | {"revision": 1}), saved)
        self.assertEqual(len(self.events(self.novel_id)), 1)

    def test_order_styles_unicode_persistence_audit_and_novel_isolation(self):
        other_id = self.request("POST", "/api/novels", 201, json={"title": "彼岸"})["id"]
        other_url = f"/api/novels/{other_id}/plot-levels"
        levels = default_levels()[::-1]
        levels[0].update(name="　" + "🌊" * 16 + " ", style="outline")
        levels[1].update(name=" 潮 ", style="tinted")
        saved = self.request("PUT", self.url, json={"revision": 0, "levels": levels})
        levels[0]["name"] = "🌊" * 16
        levels[1]["name"] = "潮"
        self.assertEqual(saved, {"novel_id": self.novel_id, "revision": 1, "levels": levels})
        self.assertEqual(self.request("GET", other_url), {"novel_id": other_id, "revision": 0, "levels": default_levels()})
        self.request("PUT", other_url, 409, json={"revision": 1, "levels": levels})
        other = self.request("PUT", other_url, json={"revision": 0, "levels": levels})
        self.assertEqual(other, saved | {"novel_id": other_id})
        reordered = levels[1:] + levels[:1]
        changed = self.request("PUT", self.url, json={"revision": 1, "levels": reordered})
        self.assertEqual(changed, {"novel_id": self.novel_id, "revision": 2, "levels": reordered})
        with TestClient(main.app) as reopened:
            self.assertEqual(reopened.get(self.url).json(), changed)
            self.assertEqual(reopened.get(other_url).json(), other)
        events = self.events(self.novel_id)
        self.assertEqual([event["details"] for event in events], [
            {"novel_id": self.novel_id, "revision": revision} for revision in (2, 1)
        ])
        self.assertTrue(all(event["action"] == "story_plot_levels.updated" and event["target_id"] == self.novel_id
                            for event in events))
        self.assertEqual([event["target_id"] for event in self.events(other_id)], [other_id])
        with main.database() as connection:
            raw = connection.execute("SELECT details FROM audit_events WHERE target_type='story_plot_levels'").fetchall()
            self.assertEqual(len(raw), 3)
            for row in raw:
                self.assertEqual(set(json.loads(row[0])), {"novel_id", "revision"})
        self.request("DELETE", self.book, 204)
        self.request("GET", self.url, 404)
        self.assertEqual(self.request("GET", other_url), other)
        with main.database() as connection:
            rows = connection.execute("SELECT novel_id, levels_json, updated_at FROM story_plot_levels").fetchall()
            self.assertEqual([row[0] for row in rows], [other_id])
            self.assertEqual(json.loads(rows[0][1]), levels)
            self.assertTrue(rows[0][2])
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_strict_validation_does_not_change_saved_levels(self):
        levels = default_levels()
        saved = self.request("PUT", self.url, json={"revision": 0, "levels": levels})
        invalid = [{"revision": 1}, {"levels": levels}, {"revision": 1, "levels": levels, "novel_id": self.novel_id}]
        invalid.extend({"revision": revision, "levels": levels} for revision in (None, -1, True, 1.0, "1", 2**63))
        bad_lists = [[], levels[:-1], levels + levels[:1], [levels[1], *levels[1:]],
                     [{"code": "S", "name": "主线"}, *levels[1:]],
                     [levels[0] | {"name": " Straße"}, levels[1] | {"name": "STRASSE　"}, *levels[2:]]]
        for change in ({"code": "Z"}, {"code": "s"}, {"code": "A"}, {"style": "custom"}, {"color": "red"}):
            bad_lists.append([levels[0] | change, *levels[1:]])
        for name in (None, 1, "", " 　", "🌊" * 17, "\n主线", "主\t线", "尾\r", "潮\x00", "潮\x7f", "\x85潮", " 重大转折 "):
            bad_lists.append([levels[0] | {"name": name}, *levels[1:]])
        invalid.extend({"revision": 1, "levels": entries} for entries in bad_lists)
        for payload in invalid:
            with self.subTest(payload=payload):
                self.request("PUT", self.url, 422, json=payload)
        self.assertEqual(self.request("GET", self.url), saved)
        self.assertEqual(len(self.events(self.novel_id)), 1)

    def test_invalid_stored_levels_do_not_leak_or_fall_back_to_defaults(self):
        self.request("PUT", self.url, json={"revision": 0, "levels": default_levels()})
        invalid = [{"code": "S", "name": "不可回显", "style": "plain"}] * 5
        with main.database() as connection:
            connection.execute("UPDATE story_plot_levels SET levels_json=? WHERE novel_id=?",
                               (json.dumps(invalid), self.novel_id))
        result = self.request("GET", self.url, 422)
        self.assertNotIn("不可回显", json.dumps(result, ensure_ascii=False))

    def test_competing_creates_and_changes_have_one_winner_per_revision(self):
        for revision in (0, 1):
            barrier = Barrier(2)

            def save(index):
                levels = default_levels()
                levels[0]["name"] = f"方案{revision}-{index}"
                barrier.wait(timeout=5)
                return levels, self.client.put(self.url, json={"revision": revision, "levels": levels})

            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(save, range(2)))
            self.assertEqual(sorted(response.status_code for _, response in results), [200, 409])
            winner, response = next(pair for pair in results if pair[1].status_code == 200)
            self.assertEqual(response.json(), {"novel_id": self.novel_id, "revision": revision + 1, "levels": winner})
            self.request("PUT", self.url, 409, json={"revision": revision, "levels": winner})
            self.assertEqual(self.request("GET", self.url), response.json())
            self.assertEqual(len(self.events(self.novel_id)), revision + 1)

    def test_audit_failure_rolls_back_insert_and_update(self):
        for revision in (0, 1):
            before = self.request("GET", self.url)
            levels = default_levels()[::-1]
            with patch.object(AuditRepository, "record", side_effect=RuntimeError("audit failure")) as audit:
                self.request("PUT", self.url, 500, json={"revision": revision, "levels": levels})
                audit.assert_called_once()
            self.assertEqual(self.request("GET", self.url), before)
            self.assertEqual(len(self.events(self.novel_id)), revision)
            if revision == 0:
                self.request("PUT", self.url, json={"revision": 0, "levels": default_levels()})

    def test_configuration_survives_both_backup_formats_without_sharing_state(self):
        empty = self.request("GET", self.book + "/backup")
        self.assertEqual(empty["version"], 31)
        self.assertIsNone(empty["plot_levels"])
        self.assertEqual(self.request("POST", "/api/backups/preview", json=empty)["plot_levels"], 0)
        self.request("POST", self.book + "/plot-nodes", 201, json={"title": "旧堤", "level": "D"})
        self.request("PUT", self.url, json={"revision": 0, "levels": default_levels()})
        levels = default_levels()[::-1]
        levels[0].update(name="潮汐主线", style="outline")
        levels[1].update(name="支流", style="tinted")
        source = self.request("PUT", self.url, json={"revision": 1, "levels": levels})
        package = self.request("GET", self.book + "/backup")
        stamp = package["plot_levels"]["updated_at"]
        self.assertEqual(package["plot_levels"], source | {"updated_at": stamp})
        for file_format in ("json", "zip"):
            with self.subTest(file_format=file_format):
                response = self.client.get(self.book + "/backup", params={"format": file_format})
                self.assertEqual(response.status_code, 200)
                options = {"content": response.content, "headers": {"content-type": response.headers["content-type"]}}
                preview = self.request("POST", "/api/backups/preview", **options)
                self.assertEqual((preview["version"], preview["plot_levels"]), (31, 5))
                other = self.request("POST", "/api/backups/restore", 201, **options)["id"]
                root = f"/api/novels/{other}"
                expected = source | {"novel_id": other}
                self.assertEqual(self.request("GET", root + "/plot-levels"), expected)
                copy = self.request("GET", root + "/backup")
                self.assertEqual(copy["plot_levels"], expected | {"updated_at": stamp})
                self.assertEqual(copy["plot_nodes"][0]["level"], "D")
                self.request("PUT", root + "/plot-levels", json={"revision": 2, "levels": default_levels()})
                self.assertEqual(self.request("GET", self.url), source)
        with main.database() as connection:
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_backup_requires_owned_configuration_and_validates_before_restoring(self):
        self.request("PUT", self.url, json={"revision": 0, "levels": default_levels()})
        package = self.request("GET", self.book + "/backup")
        config = package.pop("plot_levels")
        invalid = [package, package | {"plot_levels": [], "version": 25}]
        invalid.extend(package | {"version": version, "plot_levels": config} for version in range(1, 25))
        for change in ({"novel_id": "another"}, {"revision": 0}, {"revision": True}, {"revision": 2**53},
                       {"updated_at": " "}, {"updated_at": "x\x00"}, {"more": False},
                       {"levels": default_levels()[:-1]}, {"levels": default_levels()[:1] * 5},
                       {"levels": [default_levels()[0] | {"style": "unknown"}, *default_levels()[1:]]},
                       {"levels": [default_levels()[0] | {"name": "重大转折"}, *default_levels()[1:]]}):
            invalid.append(package | {"plot_levels": config | change})
        for index, document in enumerate(invalid):
            with self.subTest(index=index):
                for action in ("preview", "restore"):
                    self.request("POST", f"/api/backups/{action}", 422, json=document)
        with main.database() as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM novels").fetchone()[0], 1)
        old = package | {"version": 24}
        restored = self.request("POST", "/api/backups/restore", 201, json=old)["id"]
        self.assertEqual(self.request("GET", f"/api/novels/{restored}/plot-levels"), {
            "novel_id": restored, "revision": 0, "levels": default_levels(),
        })

    def test_invalid_storage_failed_restore_and_missing_migration_do_not_drop_levels(self):
        self.request("PUT", self.url, json={"revision": 0, "levels": default_levels()})
        package = self.request("GET", self.book + "/backup")
        with main.database() as connection:
            connection.execute("CREATE TRIGGER level_failure BEFORE INSERT ON story_plot_levels "
                               "BEGIN SELECT RAISE(ABORT, 'test'); END")
        response = self.client.post("/api/backups/restore", json=package)
        self.assertEqual(response.status_code, 409, response.text)
        with main.database() as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM novels").fetchone()[0], 1)
            connection.execute("UPDATE story_plot_levels SET levels_json=?", (json.dumps(default_levels()[:1] * 5),))
        self.request("GET", self.book + "/backup", 409)
        with main.database() as connection:
            connection.execute("DROP TABLE story_plot_levels")
        self.request("GET", self.book + "/backup", 503)
        self.request("POST", "/api/backups/restore", 503, json=package)
        package.pop("plot_levels")
        self.request("POST", "/api/backups/restore", 201, json=package | {"version": 24})

    def test_last_safe_revision_cannot_overflow_or_change_the_configuration(self):
        self.request("PUT", self.url, json={"revision": 0, "levels": default_levels()})
        with main.database() as connection:
            connection.execute("UPDATE story_plot_levels SET revision=?", (2**53 - 1,))
        final = {"revision": 2**53 - 1, "levels": default_levels()}
        self.request("PUT", self.url, 409, json=final | {"levels": default_levels()[::-1]})
        self.assertEqual(self.request("PUT", self.url, json=final), final | {"novel_id": self.novel_id})
        self.assertEqual(len(self.events(self.novel_id)), 1)

    def test_customization_preserves_graph_history_and_condition_semantics(self):
        source = self.request("POST", self.book + "/plot-nodes", 201, json={"title": "起潮", "level": "A"})
        target = self.request("POST", self.book + "/plot-nodes", 201, json={"title": "返航", "level": "S"})
        node_url = f"/api/plot-nodes/{source['id']}"
        self.request("PUT", node_url, json={"title": "起潮", "level": "D", "revision": 1})
        ends = {"source": source["id"], "target": target["id"], "kind": "条件"}
        edge = self.request("POST", self.book + "/plot-edges", 201, json=ends | {"condition": "旧条件"})
        edge_url = f"/api/plot-edges/{edge['id']}"
        self.request("PUT", edge_url, json=ends | {
            "condition_expression": {"op": "equals", "field": "node.level", "value": "D"}, "revision": 1,
        })
        graph_url = self.book + "/plot-graph"
        paths = [graph_url, node_url + "/history", edge_url + "/history", graph_url + "/evaluation"]
        before = [self.request("GET", path) for path in paths]
        self.assertEqual(before[1][0]["level"], "A")
        self.assertEqual(before[2][0]["condition"], "旧条件")
        self.assertIs(before[3]["evaluations"][0]["satisfied"], True)
        levels = default_levels()[::-1]
        levels[0].update(name="潮汐主线", style="tinted")
        self.request("PUT", self.url, json={"revision": 0, "levels": levels})
        self.assertEqual([self.request("GET", path) for path in paths], before)
        self.request("PUT", node_url, 422, json={"title": "起潮", "level": "潮汐主线", "revision": 2})
        self.request("PUT", self.url, json={"revision": 1, "levels": default_levels()})
        self.assertEqual([self.request("GET", path) for path in paths], before)
