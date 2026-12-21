import copy
import json
import os
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from backend import main
from backend.app.core.database import BACKEND_DIRECTORY, upgrade_database
from backend.app.repositories.writing import AuditRepository


def map_document(bindings=None):
    return {
        "width": 1200, "height": 800, "background": None,
        "layers": [{"id": "layer-one", "name": "地理", "kind": "geography", "visible": True, "locked": False}],
        "objects": [{
            "id": "object-one", "layer_id": "layer-one", "kind": "marker", "name": "邮局",
            "x": 100, "y": 120, "bindings": bindings or [],
        }],
    }


class WorldMapApiTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        for target, value in [
            ("backend.main.DATABASE", Path(directory.name) / "maps.sqlite3"),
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
        self.client = TestClient(main.app, raise_server_exceptions=False)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        self.novel_id = "novel-moon"

    def create_map(self, name="潮汐地图", document=None):
        response = self.client.post(f"/api/novels/{self.novel_id}/maps", json={
            "name": name, "document": document if document is not None else map_document(),
        })
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def update_map(self, record, name=None, document=None, expected=200):
        response = self.client.put(f"/api/maps/{record['id']}", json={
            "name": name or record["name"], "revision": record["revision"],
            "document": document if document is not None else record["document"],
        })
        self.assertEqual(response.status_code, expected, response.text)
        return response.json()

    def versions(self, record, query=""):
        response = self.client.get(f"/api/maps/{record['id']}/versions{query}")
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def restore(self, record, version, revision=None):
        return self.client.post(f"/api/maps/{record['id']}/versions/{version['id']}/restore", json={
            "revision": revision if revision is not None else record["revision"],
        })

    def counts(self, map_id):
        with main.database() as connection:
            return (
                connection.execute("SELECT COUNT(*) FROM world_map_versions WHERE map_id=?", (map_id,)).fetchone()[0],
                connection.execute("SELECT COUNT(*) FROM audit_events WHERE target_id=?", (map_id,)).fetchone()[0],
            )

    def create_place(self):
        response = self.client.post(f"/api/novels/{self.novel_id}/entities", json={
            "name": "旧邮局", "kind": "地点", "content": "原址",
        })
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def test_crud_summaries_and_pre_update_history(self):
        record = self.create_map()
        self.assertEqual(record["revision"], 1)
        self.assertEqual(self.versions(record), [])
        summaries = self.client.get(f"/api/novels/{self.novel_id}/maps").json()
        self.assertEqual((summaries[0]["object_count"], summaries[0]["layer_count"]), (1, 1))
        self.assertNotIn("document", summaries[0])
        changed = self.update_map(record, "新版地图")
        self.assertEqual(changed["revision"], 2)
        history = self.versions(record)
        self.assertEqual([item["revision"] for item in history], [1])
        self.assertEqual(history[0]["source"], "update")
        self.assertNotIn("document", history[0])
        detail = self.client.get(f"/api/maps/{record['id']}/versions/{history[0]['id']}").json()
        self.assertEqual(detail["document"], record["document"])
        self.assertEqual(detail["name"], record["name"])
        self.assertEqual(self.client.get(f"/api/maps/{record['id']}").json(), changed)

    def test_restore_creates_new_revision_and_preserves_displaced_state(self):
        record = self.create_map()
        changed_document = copy.deepcopy(record["document"])
        changed_document["objects"][0]["name"] = "新邮局"
        changed = self.update_map(record, "新地图", changed_document)
        version = self.versions(record)[0]
        response = self.restore(changed, version)
        self.assertEqual(response.status_code, 200, response.text)
        restored = response.json()
        self.assertEqual(restored["revision"], 3)
        self.assertEqual(restored["document"], record["document"])
        self.assertEqual(restored["name"], record["name"])
        history = self.versions(record)
        self.assertEqual([item["revision"] for item in history], [2, 1])
        self.assertEqual((history[0]["source"], history[0]["restored_from_revision"]), ("restore", 1))
        displaced = self.client.get(f"/api/maps/{record['id']}/versions/{history[0]['id']}").json()
        self.assertEqual(displaced["document"], changed["document"])
        with main.database() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM audit_events WHERE target_id=? AND action='world_map.restored'", (record["id"],)).fetchone()[0], 1)

    def test_stale_updates_restores_and_deletes_leave_no_side_effects(self):
        record = self.create_map()
        changed = self.update_map(record, "新地图")
        version = self.versions(record)[0]
        before = self.counts(record["id"])
        self.update_map(record, "过期地图", expected=409)
        self.assertEqual(self.restore(record, version).status_code, 409)
        self.assertEqual(self.client.delete(f"/api/maps/{record['id']}?revision=1").status_code, 409)
        self.assertEqual(self.counts(record["id"]), before)
        self.assertEqual(self.client.get(f"/api/maps/{record['id']}").json(), changed)

    def test_keyset_pagination_and_input_limits(self):
        record = self.create_map()
        for index in range(4):
            record = self.update_map(record, f"地图{index}")
        first = self.versions(record, "?limit=2")
        second = self.versions(record, "?limit=2&before_revision=3")
        self.assertEqual([item["revision"] for item in first], [4, 3])
        self.assertEqual([item["revision"] for item in second], [2, 1])
        self.assertEqual(self.versions(record, "?before_revision=1"), [])
        for query in ("?limit=0", "?limit=101", "?before_revision=0"):
            self.assertEqual(self.client.get(f"/api/maps/{record['id']}/versions{query}").status_code, 422)

    def test_wrong_map_and_missing_versions_are_not_exposed(self):
        record = self.create_map()
        self.update_map(record)
        version = self.versions(record)[0]
        other = self.create_map("另一张地图")
        before = self.counts(other["id"])
        self.assertEqual(self.client.get(f"/api/maps/{other['id']}/versions/{version['id']}").status_code, 404)
        self.assertEqual(self.restore(other, version).status_code, 404)
        self.assertEqual(self.restore(record, {"id": "missing"}).status_code, 404)
        self.assertEqual(self.counts(other["id"]), before)

    def test_current_bindings_block_deletion_but_history_does_not(self):
        place = self.create_place()
        bindings = [{"target_type": "entity", "target_id": place["id"]}]
        record = self.create_map(document=map_document(bindings))
        self.assertEqual(self.client.delete(f"/api/entities/{place['id']}").status_code, 409)
        changed = self.update_map(record, document=map_document())
        self.assertEqual(self.client.delete(f"/api/entities/{place['id']}").status_code, 204)
        before = self.counts(record["id"])
        self.assertEqual(self.restore(changed, self.versions(record)[0]).status_code, 422)
        self.assertEqual(self.counts(record["id"]), before)
        self.assertEqual(self.client.get(f"/api/maps/{record['id']}").json(), changed)

    def test_cross_novel_and_missing_bindings_roll_back(self):
        other = self.client.post("/api/novels", json={"title": "别的作品"}).json()
        chapter = self.client.get(f"/api/novels/{other['id']}").json()["chapters"][0]
        record = self.create_map()
        before = self.counts(record["id"])
        for binding in ({"target_type": "chapter", "target_id": chapter["id"]}, {"target_type": "entity", "target_id": "missing"}):
            self.update_map(record, document=map_document([binding]), expected=422)
        self.assertEqual(self.counts(record["id"]), before)
        self.assertEqual(self.client.get(f"/api/maps/{record['id']}").json(), record)

    def test_audit_failures_roll_back_update_restore_and_delete(self):
        record = self.create_map()
        changed = self.update_map(record, "新地图")
        version = self.versions(record)[0]
        before = self.counts(record["id"])
        with patch.object(AuditRepository, "record", side_effect=RuntimeError("audit unavailable")):
            self.update_map(changed, "不应保存", expected=500)
            self.assertEqual(self.restore(changed, version).status_code, 500)
            self.assertEqual(self.client.delete(f"/api/maps/{record['id']}?revision=2").status_code, 500)
        self.assertEqual(self.counts(record["id"]), before)
        self.assertEqual(self.client.get(f"/api/maps/{record['id']}").json(), changed)

    def test_map_name_conflict_during_restore_rolls_back(self):
        record = self.create_map("原名")
        changed = self.update_map(record, "新名")
        self.create_map("原名")
        before = self.counts(record["id"])
        self.assertEqual(self.restore(changed, self.versions(record)[0]).status_code, 409)
        self.assertEqual(self.counts(record["id"]), before)
        self.assertEqual(self.client.get(f"/api/maps/{record['id']}").json(), changed)

    def test_concurrent_saves_admit_one_writer(self):
        record = self.create_map()
        barrier = Barrier(2)

        def save(index):
            barrier.wait(timeout=5)
            return self.client.put(f"/api/maps/{record['id']}", json={
                "name": f"并发地图{index}", "document": record["document"], "revision": 1,
            }).status_code

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(save, range(2)))
        self.assertEqual(sorted(results), [200, 409])
        self.assertEqual(len(self.versions(record)), 1)
        self.assertEqual(self.client.get(f"/api/maps/{record['id']}").json()["revision"], 2)

    def test_delete_map_and_novel_cascade_history(self):
        record = self.create_map()
        changed = self.update_map(record)
        self.assertEqual(self.client.delete(f"/api/maps/{record['id']}?revision=2").status_code, 204)
        self.assertEqual(self.counts(record["id"])[0], 0)
        self.assertEqual(self.client.get(f"/api/maps/{changed['id']}/versions").status_code, 404)
        record = self.create_map()
        self.update_map(record)
        self.assertEqual(self.client.delete(f"/api/novels/{self.novel_id}").status_code, 204)
        self.assertEqual(self.counts(record["id"])[0], 0)
        with main.database() as connection:
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_invalid_geometry_and_svg_export(self):
        invalid = map_document()
        invalid["objects"][0]["x"] = 1201
        response = self.client.post(f"/api/novels/{self.novel_id}/maps", json={"name": "无效", "document": invalid})
        self.assertEqual(response.status_code, 422)
        document = map_document()
        document["objects"][0].update(kind="label", text="<script>禁止执行</script>")
        record = self.create_map(document=document)
        svg = self.client.get(f"/api/maps/{record['id']}/svg")
        self.assertEqual(svg.status_code, 200)
        self.assertIn("&lt;script&gt;", svg.text)
        self.assertNotIn("<script>", svg.text)
        self.assertIn("sandbox", svg.headers["content-security-policy"])

    def export_package(self, novel_id=None):
        response = self.client.get(f"/api/novels/{novel_id or self.novel_id}/backup")
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def import_package(self, package):
        response = self.client.post("/api/backups/restore", json=package)
        self.assertEqual(response.status_code, 201, response.text)
        return self.export_package(response.json()["id"])

    def test_backup_roundtrip_preserves_history_and_remaps_map_references(self):
        place = self.create_place()
        chapter = self.client.get(f"/api/novels/{self.novel_id}").json()["chapters"][0]
        record = self.create_map(document=map_document([
            {"target_type": "entity", "target_id": place["id"]},
            {"target_type": "chapter", "target_id": chapter["id"]},
        ]))
        changed = self.update_map(record, "新地图")
        self.assertEqual(self.restore(changed, self.versions(record)[0]).status_code, 200)
        package = self.export_package()
        self.assertEqual(package["version"], 21)
        preview = self.client.post("/api/backups/preview", json=package)
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertEqual(preview.json()["world_map_versions"], 2)
        restored = self.import_package(package)
        current = restored["world_maps"][0]
        self.assertNotEqual(current["id"], record["id"])
        self.assertEqual(current["revision"], 3)
        self.assertEqual(len(restored["world_map_versions"]), 2)
        entity_ids = {item["id"] for item in restored["entities"]}
        chapter_ids = {item["id"] for item in restored["chapters"]}
        for version in [current, *restored["world_map_versions"]]:
            self.assertEqual(version["novel_id"], restored["novel"]["id"])
            if "map_id" in version:
                self.assertEqual(version["map_id"], current["id"])
            self.assertEqual(version["document"]["layers"], current["document"]["layers"])
            self.assertEqual(version["document"]["objects"][0]["id"], current["document"]["objects"][0]["id"])
            for binding in version["document"]["objects"][0]["bindings"]:
                self.assertIn(binding["target_id"], entity_ids if binding["target_type"] == "entity" else chapter_ids)
        self.assertNotEqual(current["document"]["layers"][0]["id"], record["document"]["layers"][0]["id"])
        original_history = {item["revision"]: item for item in package["world_map_versions"]}
        for version in restored["world_map_versions"]:
            original = original_history[version["revision"]]
            for field in ("name", "source", "restored_from_revision", "created_at"):
                self.assertEqual(version[field], original[field])

    def test_backup_preserves_deleted_historical_bindings_without_rebinding(self):
        place = self.create_place()
        record = self.create_map(document=map_document([{
            "target_type": "entity", "target_id": place["id"],
        }]))
        self.update_map(record, document=map_document())
        self.assertEqual(self.client.delete(f"/api/entities/{place['id']}").status_code, 204)
        restored = self.import_package(self.export_package())
        current = restored["world_maps"][0]
        version = restored["world_map_versions"][0]
        archived_id = version["document"]["objects"][0]["bindings"][0]["target_id"]
        self.assertNotEqual(archived_id, place["id"])
        with main.database() as connection:
            self.assertIsNone(connection.execute("SELECT id FROM entities WHERE id=?", (archived_id,)).fetchone())
        before = self.counts(current["id"])
        self.assertEqual(self.restore(current, version).status_code, 422)
        self.assertEqual(self.counts(current["id"]), before)

    def test_backup_historical_reference_mapping_is_scoped_by_target_type(self):
        place = self.create_place()
        record = self.create_map()
        self.update_map(record)
        package = self.export_package()
        package["world_map_versions"][0]["document"]["objects"][0]["bindings"] = [
            {"target_type": "entity", "target_id": place["id"]},
            {"target_type": "chapter", "target_id": place["id"]},
        ]
        restored = self.import_package(package)
        bindings = restored["world_map_versions"][0]["document"]["objects"][0]["bindings"]
        self.assertIn(bindings[0]["target_id"], {item["id"] for item in restored["entities"]})
        self.assertNotEqual(bindings[0]["target_id"], bindings[1]["target_id"])
        self.assertNotIn(bindings[1]["target_id"], {item["id"] for item in restored["chapters"]})
        self.assertEqual(self.restore(restored["world_maps"][0], restored["world_map_versions"][0]).status_code, 422)

    def test_backup_rejects_invalid_history_without_partial_imports(self):
        record = self.create_map()
        self.update_map(record)
        package = self.export_package()
        with main.database() as connection:
            before = connection.execute("SELECT COUNT(*) FROM novels").fetchone()[0]
        invalid_versions = []
        for field, value in (("map_id", "outside-map"), ("novel_id", "outside-novel"), ("revision", 2), ("restored_from_revision", 9)):
            version = copy.deepcopy(package["world_map_versions"][0])
            version[field] = value
            invalid_versions.append([version])
        invalid_versions.append(package["world_map_versions"] * 2)
        for versions in invalid_versions:
            with self.subTest(versions=versions):
                invalid = copy.deepcopy(package)
                invalid["world_map_versions"] = versions
                self.assertEqual(self.client.post("/api/backups/preview", json=invalid).status_code, 422)
                self.assertEqual(self.client.post("/api/backups/restore", json=invalid).status_code, 422)
        with main.database() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM novels").fetchone()[0], before)

    def test_legacy_backup_versions_restore_without_fabricating_history(self):
        self.create_map()
        package = self.export_package()
        for version in range(1, 10):
            with self.subTest(version=version):
                legacy = copy.deepcopy(package)
                legacy["version"] = version
                legacy.pop("world_map_versions")
                if version < 9:
                    legacy.pop("world_maps")
                restored = self.import_package(legacy)
                self.assertEqual(restored["world_map_versions"], [])
                self.assertEqual(len(restored["world_maps"]), 1 if version == 9 else 0)


class WorldMapMigrationTests(unittest.TestCase):
    def test_upgrade_preserves_current_map_and_starts_with_empty_history(self):
        with tempfile.TemporaryDirectory() as directory:
            database_path = Path(directory) / "migration.sqlite3"
            configuration = Config(str(BACKEND_DIRECTORY / "alembic.ini"))
            configuration.set_main_option("sqlalchemy.url", f"sqlite:///{database_path}")
            command.upgrade(configuration, "0011_world_maps")
            document = json.dumps(map_document(), ensure_ascii=False)
            with sqlite3.connect(database_path) as connection:
                connection.execute("INSERT INTO novels(id,title,genre,cover,target,created_at,updated_at) VALUES ('novel-existing','旧作','幻想','moon',80000,'created','updated')")
                connection.execute("INSERT INTO world_maps VALUES (?,?,?,?,?,?,?)", ("map-existing", "novel-existing", "现有地图", document, 7, "created", "updated"))
            upgrade_database(database_path)
            upgrade_database(database_path)
            with sqlite3.connect(database_path) as connection:
                self.assertEqual(connection.execute("SELECT document_json,revision FROM world_maps").fetchone(), (document, 7))
                self.assertEqual(connection.execute("SELECT COUNT(*) FROM world_map_versions").fetchone()[0], 0)
                self.assertEqual(connection.execute("SELECT version_num FROM alembic_version").fetchone()[0], "0027_agent_context_capabilities")
                self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
            self.assertEqual(len(list((database_path.parent / "backups").glob("*.pre-migration.*.sqlite3"))), 1)
