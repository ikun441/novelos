import json
import logging
import sqlite3
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field

from backend.app.api.backups import backups_router
from backend.app.core.errors import install_error_handlers


SCHEMA = """
CREATE TABLE novels (
 id TEXT PRIMARY KEY, title TEXT NOT NULL, subtitle TEXT NOT NULL DEFAULT '',
 description TEXT NOT NULL DEFAULT '', genre TEXT NOT NULL, cover TEXT NOT NULL,
 target INTEGER NOT NULL, status TEXT NOT NULL DEFAULT '写作中', archived INTEGER NOT NULL DEFAULT 0,
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL, project_type_id TEXT, custom_fields TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE chapters (
 id TEXT PRIMARY KEY, novel_id TEXT NOT NULL REFERENCES novels(id) ON DELETE CASCADE,
 title TEXT NOT NULL, content TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT '草稿',
 position INTEGER NOT NULL, revision INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE snapshots (
 id TEXT PRIMARY KEY, chapter_id TEXT NOT NULL REFERENCES chapters(id) ON DELETE CASCADE,
 title TEXT NOT NULL, content TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE entities (
 id TEXT PRIMARY KEY, novel_id TEXT NOT NULL REFERENCES novels(id) ON DELETE CASCADE,
 name TEXT NOT NULL, kind TEXT NOT NULL, content TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE notes (
 id TEXT PRIMARY KEY, novel_id TEXT REFERENCES novels(id) ON DELETE SET NULL,
 title TEXT NOT NULL, content TEXT NOT NULL, tag TEXT NOT NULL, color TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE project_types (
 id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL, schema_json TEXT NOT NULL,
 revision INTEGER NOT NULL DEFAULT 1, archived INTEGER NOT NULL DEFAULT 0, builtin INTEGER NOT NULL DEFAULT 0,
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE audit_events (
 id TEXT PRIMARY KEY, action TEXT NOT NULL, target_type TEXT NOT NULL, target_id TEXT NOT NULL,
 details TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


class BackupApiTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.database_path = Path(self.directory.name) / "backup-test.sqlite3"

        @contextmanager
        def database_factory():
            connection = sqlite3.connect(self.database_path)
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys=ON")
            try:
                yield connection
                connection.commit()
            except Exception:
                connection.rollback()
                raise
            finally:
                connection.close()

        self.database_factory = database_factory
        with self.database_factory() as connection:
            connection.executescript(SCHEMA)
            connection.execute(
                "INSERT INTO project_types VALUES (?,?,?,?,1,0,0,?,?)",
                ("type-source", "悬疑", "线索资料", json.dumps([
                    {"key": "related_novel", "label": "关联作品", "type": "relation", "required": False, "options": []},
                    {"key": "related_entity", "label": "关联人物", "type": "relation", "required": False, "options": []},
                ], ensure_ascii=False), "2026-01-01", "2026-01-01"),
            )
            connection.execute(
                "INSERT INTO novels VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("novel-source", "雾港", "副标题", "简介", "悬疑", "moon", 80000,
                 "写作中", 0, "2026-01-01", "2026-01-02", "type-source",
                 json.dumps({"related_novel": "novel-source", "related_entity": "entity-source"})),
            )
            connection.execute(
                "INSERT INTO chapters VALUES (?,?,?,?,?,?,?,?,?)",
                ("chapter-source", "novel-source", "第一章", "正文片段", "写作中", 0, 3, "2026-01-01", "2026-01-02"),
            )
            connection.execute(
                "INSERT INTO snapshots VALUES (?,?,?,?,?)",
                ("snapshot-source", "chapter-source", "旧标题", "旧正文", "2026-01-01"),
            )
            connection.execute(
                "INSERT INTO entities VALUES (?,?,?,?,?,?)",
                ("entity-source", "novel-source", "林雾", "角色", "人物资料", "2026-01-01"),
            )
            connection.execute(
                "INSERT INTO notes VALUES (?,?,?,?,?,?,?)",
                ("note-source", "novel-source", "灵感", "便笺内容", "情节", "violet", "2026-01-01"),
            )
            connection.execute("INSERT INTO notes VALUES (?,?,?,?,?,?,?)", ("note-global", None, "私有", "全局笔记", "随想", "violet", "2026-01-01"))
            connection.execute("INSERT INTO settings VALUES ('api_key','do-not-export')")
            connection.execute("INSERT INTO settings VALUES ('author_profile','profile-private')")
        app = FastAPI()
        app.include_router(backups_router(self.database_factory))
        install_error_handlers(app)
        self.client = TestClient(app, raise_server_exceptions=False)

    def tearDown(self):
        self.client.close()
        self.directory.cleanup()

    def export_package(self):
        response = self.client.get("/api/novels/novel-source/backup")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("attachment", response.headers["content-disposition"])
        return response.json()

    def test_backup_contains_scoped_content_and_excludes_secrets(self):
        response = self.client.get("/api/novels/novel-source/backup")
        self.assertEqual(response.status_code, 200)
        package = response.json()
        self.assertEqual(package["format"], "novelos-project-backup")
        self.assertEqual(package["version"], 1)
        self.assertEqual(package["novel"]["title"], "雾港")
        self.assertEqual(package["chapters"][0]["content"], "正文片段")
        self.assertEqual(package["snapshots"][0]["content"], "旧正文")
        self.assertEqual(package["entities"][0]["name"], "林雾")
        self.assertEqual(len(package["notes"]), 1)
        self.assertEqual(package["project_type"]["schema"][0]["type"], "relation")
        self.assertNotIn("do-not-export", response.text)
        self.assertNotIn("profile-private", response.text)
        self.assertNotIn("settings", package)
        self.assertNotIn("api_key", package)

    def test_restore_remaps_all_ids_and_owned_relations(self):
        package = self.export_package()
        with self.database_factory() as connection:
            source_type_count = connection.execute("SELECT COUNT(*) FROM project_types").fetchone()[0]
        response = self.client.post("/api/backups/restore", json=package)
        self.assertEqual(response.status_code, 201, response.text)
        restored = response.json()
        self.assertTrue(restored["id"].startswith("novel-"))
        self.assertEqual(restored["title"], "雾港（恢复副本）")
        self.assertNotEqual(restored["id"], package["novel"]["id"])
        with self.database_factory() as connection:
            novel = dict(connection.execute("SELECT * FROM novels WHERE id=?", (restored["id"],)).fetchone())
            chapter = dict(connection.execute("SELECT * FROM chapters WHERE novel_id=?", (restored["id"],)).fetchone())
            snapshot = dict(connection.execute("SELECT * FROM snapshots WHERE chapter_id=?", (chapter["id"],)).fetchone())
            entity = dict(connection.execute("SELECT * FROM entities WHERE novel_id=?", (restored["id"],)).fetchone())
            note = dict(connection.execute("SELECT * FROM notes WHERE novel_id=?", (restored["id"],)).fetchone())
            project_type = dict(connection.execute("SELECT * FROM project_types WHERE id=?", (novel["project_type_id"],)).fetchone())
            audit = dict(connection.execute("SELECT * FROM audit_events WHERE action='backup.restored'").fetchone())
            novel_count = connection.execute("SELECT COUNT(*) FROM novels").fetchone()[0]
            type_count = connection.execute("SELECT COUNT(*) FROM project_types").fetchone()[0]
        self.assertEqual(novel_count, 2)
        self.assertEqual(type_count, source_type_count + 1)
        self.assertNotEqual(novel["project_type_id"], "type-source")
        fields = json.loads(novel["custom_fields"])
        self.assertEqual(fields["related_novel"], restored["id"])
        self.assertEqual(fields["related_entity"], entity["id"])
        self.assertNotEqual(chapter["id"], "chapter-source")
        self.assertNotEqual(snapshot["id"], "snapshot-source")
        self.assertEqual(snapshot["chapter_id"], chapter["id"])
        self.assertEqual(note["novel_id"], restored["id"])
        self.assertEqual(project_type["name"], "悬疑（恢复副本）")
        self.assertEqual(json.loads(audit["details"])["chapters"], 1)
        self.assertNotIn("正文片段", audit["details"])

        exported = self.client.get(f"/api/novels/{restored['id']}/backup")
        self.assertEqual(exported.status_code, 200, exported.text)
        reexported = exported.json()
        self.assertEqual(reexported["project_type"]["schema"], package["project_type"]["schema"])
        self.assertEqual(reexported["novel"]["custom_fields"], fields)
        self.assertEqual(reexported["chapters"][0]["content"], package["chapters"][0]["content"])
        self.assertEqual(reexported["snapshots"][0]["content"], package["snapshots"][0]["content"])
        self.assertEqual(reexported["notes"][0]["content"], package["notes"][0]["content"])

    def test_template_free_backup_restores_without_creating_legacy_metadata(self):
        package = self.export_package()
        package.pop("project_type")
        package["novel"].pop("custom_fields")
        response = self.client.post("/api/backups/restore", json=package)
        self.assertEqual(response.status_code, 201, response.text)
        novel_id = response.json()["id"]
        with self.database_factory() as connection:
            novel = connection.execute("SELECT project_type_id,custom_fields FROM novels WHERE id=?", (novel_id,)).fetchone()
            self.assertEqual(tuple(novel), (None, "{}"))
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM project_types").fetchone()[0], 1)
        exported = self.client.get(f"/api/novels/{novel_id}/backup")
        self.assertEqual(exported.status_code, 200, exported.text)
        self.assertIsNone(exported.json()["project_type"])
        self.assertEqual(exported.json()["novel"]["custom_fields"], {})

    def test_legacy_typed_fields_roundtrip_and_keep_validation(self):
        schema = [
            {"key": "case_name", "label": "案件名称", "type": "string", "required": True},
            {"key": "solved", "label": "已解决", "type": "boolean"},
            {"key": "clue_count", "label": "证据数", "type": "number"},
            {"key": "tags", "label": "分类", "type": "multi_select", "options": ["本格", "社会派"]},
            {"key": "date", "label": "案发日期", "type": "date"},
            {"key": "details", "label": "旧资料", "type": "json"},
        ]
        values = {
            "case_name": "雾港失踪案", "solved": False, "clue_count": 2.5,
            "tags": ["本格"], "date": "2026-12-13", "details": {"线索": [1, "旧码头"]},
        }
        with self.database_factory() as connection:
            connection.execute("UPDATE project_types SET schema_json=? WHERE id='type-source'", (json.dumps(schema),))
            connection.execute("UPDATE novels SET custom_fields=? WHERE id='novel-source'", (json.dumps(values),))
        package = self.export_package()
        self.assertEqual(package["novel"]["custom_fields"], values)
        response = self.client.post("/api/backups/restore", json=package)
        self.assertEqual(response.status_code, 201, response.text)
        exported = self.client.get(f"/api/novels/{response.json()['id']}/backup")
        self.assertEqual(exported.status_code, 200, exported.text)
        self.assertEqual(exported.json()["novel"]["custom_fields"], values)
        self.assertEqual(exported.json()["project_type"]["schema"], package["project_type"]["schema"])
        for field, value in (("case_name", ""), ("solved", 1), ("clue_count", True), ("tags", [{}]), ("date", "2026-02-30"), ("unknown", "invalid")):
            with self.subTest(field=field):
                package["novel"]["custom_fields"] = values | {field: value}
                self.assertEqual(self.client.post("/api/backups/restore", json=package).status_code, 422)
        with self.database_factory() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM novels").fetchone()[0], 2)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM project_types").fetchone()[0], 2)

    def test_restore_rejects_cross_project_relation_without_writes(self):
        package = self.export_package()
        package["novel"]["custom_fields"]["related_entity"] = "entity-from-another-novel"
        response = self.client.post("/api/backups/restore", json=package)
        self.assertEqual(response.status_code, 422, response.text)
        with self.database_factory() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM novels").fetchone()[0], 1)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM project_types").fetchone()[0], 1)

    def test_backup_rejects_cross_novel_relation(self):
        with self.database_factory() as connection:
            connection.execute(
                "INSERT INTO novels (id,title,genre,cover,target,created_at,updated_at) VALUES (?,?,?,?,?,?,?)",
                ("novel-outside", "另一部作品", "幻想", "sea", 50000, "2026-01-01", "2026-01-01"),
            )
            connection.execute(
                "UPDATE novels SET custom_fields=? WHERE id='novel-source'",
                (json.dumps({"related_novel": "novel-outside", "related_entity": "entity-source"}),),
            )
        response = self.client.get("/api/novels/novel-source/backup")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"], "包含跨作品关联，无法创建可完整恢复的备份。")
        self.assertNotIn("novel-outside", response.text)

    def test_backup_rejects_malformed_relation_value_without_internal_error(self):
        with self.database_factory() as connection:
            connection.execute(
                "UPDATE novels SET custom_fields=? WHERE id='novel-source'",
                (json.dumps({"related_novel": ["novel-outside"]}),),
            )
        response = self.client.get("/api/novels/novel-source/backup")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"], "包含跨作品关联，无法创建可完整恢复的备份。")

    def test_restore_rejects_mismatched_foreign_keys(self):
        package = self.export_package()
        package["snapshots"][0]["chapter_id"] = "chapter-from-another-project"
        response = self.client.post("/api/backups/restore", json=package)
        self.assertEqual(response.status_code, 422)
        with self.database_factory() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM novels").fetchone()[0], 1)

    def test_database_failure_rolls_back_entire_restore(self):
        package = self.export_package()
        with self.database_factory() as connection:
            connection.execute("CREATE TRIGGER fail_entity BEFORE INSERT ON entities BEGIN SELECT RAISE(ABORT,'secret payload'); END")
        response = self.client.post("/api/backups/restore", json=package)
        self.assertEqual(response.status_code, 409, response.text)
        self.assertNotIn("secret payload", response.text)
        with self.database_factory() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM novels").fetchone()[0], 1)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM project_types").fetchone()[0], 1)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM chapters").fetchone()[0], 1)

    def test_unknown_secret_fields_are_rejected_without_echo(self):
        package = self.export_package()
        package["api_key"] = "super-secret-key-value"
        response = self.client.post("/api/backups/restore", json=package)
        self.assertEqual(response.status_code, 422)
        self.assertNotIn("super-secret-key-value", response.text)
        self.assertEqual(response.json()["error"]["code"], "http_422")

    def test_restore_rejects_payload_over_limit(self):
        response = self.client.post(
            "/api/backups/restore",
            content=b"{" + b" " * (10 * 1024 * 1024),
            headers={"content-type": "application/json"},
        )
        self.assertEqual(response.status_code, 413)


class ErrorHandlerTests(unittest.TestCase):
    def setUp(self):
        app = FastAPI()
        install_error_handlers(app)

        class Input(BaseModel):
            token: str = Field(min_length=8, pattern=r"^[a-z]+$")

        @app.post("/validation")
        def validation(payload: Input):
            return {"ok": True}

        @app.get("/http")
        def http_error():
            raise HTTPException(404, "内容不存在。")

        @app.get("/sqlite")
        def sqlite_error():
            raise sqlite3.OperationalError("sensitive key value")

        @app.get("/crash")
        def crash():
            raise RuntimeError("api_key=very-secret-value")

        self.client = TestClient(app, raise_server_exceptions=False)

    def tearDown(self):
        self.client.close()

    def test_http_error_keeps_legacy_detail_and_adds_error(self):
        response = self.client.get("/http")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["detail"], "内容不存在。")
        self.assertEqual(response.json()["error"]["code"], "http_404")
        self.assertEqual(response.headers["x-request-id"], response.json()["error"]["request_id"])

    def test_validation_does_not_echo_secret_input(self):
        response = self.client.post("/validation", json={"token": "api_key=secret-value" * 3})
        self.assertEqual(response.status_code, 422)
        self.assertNotIn("secret-value", response.text)
        self.assertNotIn("api_key=", response.text)

    def test_sqlite_errors_are_friendly_and_non_sensitive(self):
        response = self.client.get("/sqlite")
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("sensitive key value", response.text)

    def test_unexpected_error_log_and_response_omit_exception_text(self):
        with self.assertLogs("novelos.errors", level=logging.ERROR) as captured:
            response = self.client.get("/crash")
        self.assertEqual(response.status_code, 500)
        self.assertNotIn("very-secret-value", response.text)
        self.assertNotIn("very-secret-value", " ".join(captured.output))


if __name__ == "__main__":
    unittest.main()
