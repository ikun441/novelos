import copy
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from alembic import command
from alembic.config import Config

from backend import main, test_blueprint_adoption, test_plot_node_notes
from backend.app.core.database import BACKEND_DIRECTORY, upgrade_database
from backend.app.services.agent_capabilities import capabilities_for_context, filter_agent_context
from backend.app.services.backups import build_archive
from backend.app.services.foreshadow_report_sources import foreshadow_materials
from backend.app.services.report_sources import report_materials


class ForeshadowPlotLinksTests(unittest.TestCase):
    def setUp(self):
        self.api = test_plot_node_notes.PlotNodeNotesApiTests()
        self.addCleanup(self.api.doCleanups)
        self.api.setUp()
        self.request = self.api.request
        self.book = self.api.book
        self.node = self.api.node
        self.line = self.request("POST", self.book + "/plot-lines", 201, json={"name": "归港主线"})
        self.links = [
            {"target_type": "plot_node", "target_id": self.node["id"], "relation": "揭示身份"},
            {"target_type": "plot_line", "target_id": self.line["id"], "relation": "主线线索"},
        ]

    def clue(self):
        return self.request("POST", self.book + "/foreshadowing", 201,
                            json={"title": "铜钥匙", "true_meaning": "作者保留含义", "links": self.links})

    def test_crud_resolves_names_preserves_typed_links_and_rejects_old_revisions(self):
        record = self.clue()
        self.assertEqual((record["revision"], record["status"], record["actual_resolution_chapter_id"]), (1, "open", None))
        self.assertEqual({link["target_name"] for link in record["links"]}, {"归港", "归港主线"})
        payload = {"title": "新铜钥匙", "links": self.links, "revision": 1}
        saved = self.request("PUT", "/api/foreshadowing/" + record["id"], json=payload)
        self.assertEqual(saved["revision"], 2)
        self.assertEqual({(link["target_type"], link["target_id"], link["relation"]) for link in saved["links"]},
                         {(link["target_type"], link["target_id"], link["relation"]) for link in self.links})
        self.request("PUT", "/api/foreshadowing/" + record["id"], 409, json=payload)
        self.assertEqual(self.request("GET", self.book + "/foreshadowing"), [saved])

    def test_invalid_cross_book_wrong_type_and_duplicate_targets_are_atomic(self):
        foreign = self.request("POST", "/api/novels", 201, json={"title": "外书"})["id"]
        foreign_node = self.request("POST", f"/api/novels/{foreign}/plot-nodes", 201, json={"title": "外书节点"})
        foreign_line = self.request("POST", f"/api/novels/{foreign}/plot-lines", 201, json={"name": "外书线"})
        record = self.clue()
        for kind, identifier in (("plot_node", foreign_node["id"]), ("plot_line", foreign_line["id"]),
                                 ("plot_node", self.line["id"]), ("plot_line", self.node["id"]),
                                 ("plot_node", "missing"), ("plot_line", "missing")):
            with self.subTest(kind=kind, identifier=identifier):
                self.request("PUT", "/api/foreshadowing/" + record["id"], 422, json={
                    "title": "不可部分更新", "links": self.links + [{"target_type": kind, "target_id": identifier}], "revision": 1,
                })
                self.assertEqual(self.request("GET", self.book + "/foreshadowing"), [record])
        self.request("POST", self.book + "/foreshadowing", 422, json={"title": "重复", "links": self.links + [self.links[0]]})
        self.assertEqual(self.request("GET", self.book + "/foreshadowing"), [record])

    def test_linked_targets_require_unlink_before_delete_and_restore_does_not_relink(self):
        record = self.clue()
        before = self.api.state()
        for kind, identifier in (("nodes", self.node["id"]), ("lines", self.line["id"])):
            self.request("DELETE", f"/api/plot-{kind}/{identifier}?revision=1", 409)
        self.assertEqual(self.api.state(), before)
        self.request("PUT", "/api/foreshadowing/" + record["id"], json={"title": record["title"], "links": [], "revision": 1})
        self.request("DELETE", self.api.url + "?revision=1", 204)
        self.request("DELETE", "/api/plot-lines/" + self.line["id"] + "?revision=1", 204)
        history = self.request("GET", self.api.url + "/history")
        restored = self.request("POST", self.api.url + "/history/" + history[0]["id"] + "/restore", json={"expected_revision": None})
        self.assertEqual(restored["id"], self.node["id"])
        self.assertEqual(self.request("GET", self.book + "/foreshadowing")[0]["links"], [])

    def test_current_names_refresh_without_rewriting_authored_foreshadowing(self):
        record = self.clue()
        self.request("PUT", self.api.url, json=self.api.payload | {"revision": 1, "title": "返航"})
        current, = self.request("GET", self.book + "/foreshadowing")
        self.assertEqual(current["revision"], record["revision"])
        self.assertIn("返航", {link["target_name"] for link in current["links"]})
        self.assertEqual(current["true_meaning"], "作者保留含义")

    def test_json_and_zip_restore_into_separate_empty_databases_remap_plot_links(self):
        self.clue()
        package = self.request("GET", self.book + "/backup")
        self.assertEqual(package["version"], 30)
        with tempfile.TemporaryDirectory() as directory:
            options_list = ({"json": package}, {"content": build_archive(package), "headers": {"Content-Type": "application/zip"}})
            for index, options in enumerate(options_list):
                with self.subTest(index=index), patch.object(main, "DATABASE", Path(directory) / f"restored-{index}.sqlite3"):
                    main.initialize()
                    restored = self.request("POST", "/api/backups/restore", 201, **options)
                    book = "/api/novels/" + restored["id"]
                    current, = self.request("GET", book + "/foreshadowing")
                    node, = self.request("GET", book + "/plot-nodes")
                    line, = self.request("GET", book + "/plot-lines")
                    self.assertEqual({(link["target_type"], link["target_id"]) for link in current["links"]},
                                     {("plot_node", node["id"]), ("plot_line", line["id"])})
                    self.assertTrue({node["id"], line["id"]}.isdisjoint({self.node["id"], self.line["id"]}))
                    self.assertEqual(current["true_meaning"], "作者保留含义")
                    with main.database() as connection:
                        self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
                    self.request("DELETE", "/api/plot-nodes/" + node["id"] + "?revision=1", 409)

    def test_backup_rejects_missing_targets_and_v27_mislabeling_before_writes(self):
        self.clue()
        package = self.request("GET", self.book + "/backup")
        invalid = copy.deepcopy(package)
        invalid["foreshadowing_links"][0]["target_id"] = "missing"
        for candidate in (invalid, package | {"version": 27}):
            self.request("POST", "/api/backups/restore", 422, json=candidate)
        with main.database() as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM novels").fetchone()[0], 1)

    def test_report_links_are_deduplicated_and_need_separate_graph_permission(self):
        record = self.clue()
        self.request("PUT", self.api.url, json=self.api.payload | {"revision": 1, "references": [
            {"target_type": "foreshadowing", "target_id": record["id"], "relation": "揭示"},
        ]})
        def material(capabilities):
            with main.unit_of_work() as work:
                report = report_materials(work.session, self.api.novel_id, "plot", None, capabilities)
                return next(row for row in report["materials"] if row["type"] == "foreshadowing")
        source = material({"read_foreshadowing", "read_story_graph"})
        self.assertEqual(source["content"]["plot_node_ids"], [self.node["id"]])
        self.assertEqual(source["content"]["plot_line_ids"], [self.line["id"]])
        with main.unit_of_work() as work:
            raw = next(foreshadow_materials(work.session, self.api.novel_id, {"read_foreshadowing"}))
            isolated = source | {"content": raw[4]}
        self.assertNotIn("plot_node_ids", isolated["content"])
        self.assertNotIn("plot_line_ids", isolated["content"])
        self.assertEqual(filter_agent_context([source], {"read_foreshadowing"})[0], isolated)
        self.assertEqual(capabilities_for_context([source]), {"read_foreshadowing", "read_story_graph"})
        self.assertNotIn("私记", json.dumps(source, ensure_ascii=False))


class BlueprintCluePlotLinksTests(unittest.TestCase):
    def test_endpoints_are_explicit_and_revalidated_after_preview(self):
        api = test_blueprint_adoption.BlueprintAdoptionTests()
        self.addCleanup(api.doCleanups)
        api.setUp()
        node = api.client.post(api.book + "/plot-nodes", json={"title": "揭晓"}).raise_for_status().json()
        line = api.client.post(api.book + "/plot-lines", json={"name": "归港"}).raise_for_status().json()
        preview = api.publish(plot="## 伏笔｜铜钥匙\n描述：缺齿\n关联剧情节点：揭晓\n关联剧情线：归港")
        item, = preview["items"]
        self.assertIsNone(item["blocked"])
        api.client.put("/api/plot-nodes/" + node["id"], json={"title": "新名", "revision": 1}).raise_for_status()
        api.post(api.adoption, api.selection(preview, item["key"]), 409)
        self.assertEqual(api.get(api.book + "/foreshadowing"), [])
        api.client.put("/api/plot-nodes/" + node["id"], json={"title": "揭晓", "revision": 2}).raise_for_status()
        fresh = api.preview()
        api.post(api.adoption, api.selection(fresh, fresh["items"][0]["key"]))
        record, = api.get(api.book + "/foreshadowing")
        self.assertEqual({(link["target_type"], link["target_id"]) for link in record["links"]},
                         {("plot_node", node["id"]), ("plot_line", line["id"])})


class ForeshadowPlotMigrationTests(unittest.TestCase):
    def test_old_links_survive_upgrade_and_target_constraint_and_parent_cascade_work(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "v45.sqlite3"
            configuration = Config(str(BACKEND_DIRECTORY / "alembic.ini"))
            configuration.set_main_option("sqlalchemy.url", f"sqlite:///{database}")
            command.upgrade(configuration, "0045_plot_node_notes")
            with sqlite3.connect(database) as connection:
                connection.execute("INSERT INTO novels(id,title,genre,cover,target,created_at,updated_at) VALUES ('book','旧书','幻想','moon',100,'now','now')")
                connection.execute("INSERT INTO foreshadowings(id,novel_id,title,description,surface_meaning,true_meaning,notes,created_at,updated_at) VALUES ('hint','book','旧伏笔','','','','私记','now','now')")
                connection.execute("INSERT INTO foreshadowing_links VALUES ('hint','entity','person','book','关联')")
            upgrade_database(database)
            upgrade_database(database)
            with sqlite3.connect(database) as connection:
                connection.execute("PRAGMA foreign_keys=ON")
                self.assertEqual(connection.execute("SELECT * FROM foreshadowing_links").fetchall(), [("hint", "entity", "person", "book", "关联")])
                connection.execute("INSERT INTO foreshadowing_links VALUES ('hint','plot_node','node','book','揭示')")
                connection.execute("INSERT INTO foreshadowing_links VALUES ('hint','plot_line','line','book','铺垫')")
                with self.assertRaises(sqlite3.IntegrityError):
                    connection.execute("INSERT INTO foreshadowing_links VALUES ('hint','invalid','node','book','关联')")
                self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
                connection.execute("DELETE FROM foreshadowings WHERE id='hint'")
                self.assertEqual(connection.execute("SELECT count(*) FROM foreshadowing_links").fetchone(), (0,))
