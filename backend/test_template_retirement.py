import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import main


class TemplateRetirementTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.database_patch = patch.object(main, "DATABASE", Path(self.directory.name) / "test.sqlite3")
        self.database_patch.start()
        self.client = TestClient(main.app)
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.database_patch.stop()
        self.directory.cleanup()

    def assert_no_template_fields(self, novel):
        for field in ("project_type_id", "type_revision", "custom_fields"):
            self.assertNotIn(field, novel)

    def seed_legacy_metadata(self):
        schema = [
            {"key": "case_name", "label": "案件", "type": "string", "required": True},
            {"key": "source", "label": "关联作品", "type": "relation"},
        ]
        fields = {"case_name": "雾港旧案", "source": "novel-moon"}
        with main.database() as connection:
            connection.execute(
                "INSERT INTO project_types VALUES (?,?,?,?,7,1,1,?,?)",
                ("legacy-type", "旧模板", "保留历史数据", json.dumps(schema, ensure_ascii=False), "created", "updated"),
            )
            connection.execute(
                "UPDATE novels SET project_type_id=?,custom_fields=? WHERE id='novel-moon'",
                ("legacy-type", json.dumps(fields, ensure_ascii=False)),
            )
        return fields

    def test_removed_routes_and_openapi_contract(self):
        for path in ("/api/project-types", "/api/project-types/", "/api/project-types/references", "/api/project-types/legacy-type"):
            for method in ("GET", "POST", "PUT", "PATCH", "DELETE"):
                with self.subTest(path=path, method=method):
                    response = self.client.request(method, path, json={"name": "不得创建", "revision": 1})
                    self.assertEqual(response.status_code, 404, response.text)
        specification = self.client.get("/openapi.json").json()
        self.assertFalse(any("project-types" in path for path in specification["paths"]))
        for model in ("NovelCreate", "NovelPatch"):
            properties = specification["components"]["schemas"][model]["properties"]
            self.assert_no_template_fields(properties)
            self.assertIn("genre", properties)
            self.assertFalse(specification["components"]["schemas"][model]["additionalProperties"])
        self.assertEqual(specification["info"]["version"], main.app.version)
        self.assertEqual(self.client.get("/api/health").json(), {"status": "ok", "version": main.app.version})
        with main.database() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM project_types").fetchone()[0], 0)

    def test_new_novels_use_defaults_without_template_seeds(self):
        main.initialize()
        response = self.client.post("/api/novels", json={"title": "  新作  "})
        self.assertEqual(response.status_code, 201, response.text)
        novel = response.json()
        self.assertEqual(novel["title"], "新作")
        self.assertEqual(novel["genre"], "玄幻")
        self.assertEqual(novel["chapter_count"], 1)
        self.assert_no_template_fields(novel)
        with main.database() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM project_types").fetchone()[0], 0)
            stored = connection.execute("SELECT project_type_id,custom_fields FROM novels WHERE id=?", (novel["id"],)).fetchone()
            self.assertEqual(tuple(stored), (None, "{}"))

    def test_novel_requests_reject_retired_fields_without_writes(self):
        legacy_fields = self.seed_legacy_metadata()
        with main.database() as connection:
            before_novel = dict(connection.execute("SELECT * FROM novels WHERE id='novel-moon'").fetchone())
            before_type = dict(connection.execute("SELECT * FROM project_types WHERE id='legacy-type'").fetchone())
            before_novel_count = connection.execute("SELECT COUNT(*) FROM novels").fetchone()[0]
            before_audit_count = connection.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0]
        for field, value in (
            ("project_type_id", "legacy-type"), ("project_type_id", None),
            ("custom_fields", legacy_fields), ("custom_fields", {}),
            ("custom_fields", None), ("type_revision", 7), ("type_revision", None),
        ):
            with self.subTest(field=field, value=value):
                created = self.client.post("/api/novels", json={"title": "不得保存", field: value})
                self.assertEqual(created.status_code, 422, created.text)
                updated = self.client.patch("/api/novels/novel-moon", json={"title": "不得修改", field: value})
                self.assertEqual(updated.status_code, 422, updated.text)
        with main.database() as connection:
            self.assertEqual(dict(connection.execute("SELECT * FROM novels WHERE id='novel-moon'").fetchone()), before_novel)
            self.assertEqual(dict(connection.execute("SELECT * FROM project_types WHERE id='legacy-type'").fetchone()), before_type)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM novels").fetchone()[0], before_novel_count)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0], before_audit_count)

    def test_genre_is_consistent_across_create_edit_library_and_backup(self):
        response = self.client.post("/api/novels", json={"title": "雾港来信", "genre": " 都市悬疑 ", "cover": "rose", "target": 120000})
        self.assertEqual(response.status_code, 201, response.text)
        novel = response.json()
        self.assertEqual(novel["genre"], "都市悬疑")
        self.assertEqual(novel["cover"], "rose")
        self.assertEqual(novel["target"], 120000)
        self.assert_no_template_fields(novel)
        novel_id = novel["id"]
        response = self.client.patch(f"/api/novels/{novel_id}", json={
            "title": "雾港往事", "description": "一封旧信。", "genre": " 古代言情 ",
            "target": 100000, "status": "已完结", "archived": True,
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["genre"], "古代言情")
        self.assertEqual(response.json()["title"], "雾港往事")
        self.assertEqual(response.json()["description"], "一封旧信。")
        self.assertEqual(response.json()["target"], 100000)
        self.assertEqual(response.json()["status"], "已完结")
        self.assertTrue(response.json()["archived"])
        self.assert_no_template_fields(response.json())
        detail = self.client.get(f"/api/novels/{novel_id}").json()
        library = next(item for item in self.client.get("/api/bootstrap").json()["novels"] if item["id"] == novel_id)
        for result in (detail, library):
            self.assertEqual(result["genre"], "古代言情")
            self.assert_no_template_fields(result)
        backup_response = self.client.get(f"/api/novels/{novel_id}/backup")
        self.assertEqual(backup_response.status_code, 200, backup_response.text)
        backup = backup_response.json()
        self.assertEqual(backup["novel"]["genre"], "古代言情")
        self.assertEqual(backup["novel"]["custom_fields"], {})
        self.assertIsNone(backup["project_type"])
        restored = self.client.post("/api/backups/restore", json=backup)
        self.assertEqual(restored.status_code, 201, restored.text)
        restored_detail = self.client.get(f"/api/novels/{restored.json()['id']}").json()
        self.assertEqual(restored_detail["genre"], "古代言情")
        self.assert_no_template_fields(restored_detail)
        with main.database() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM project_types").fetchone()[0], 0)

    def test_invalid_genres_are_rejected_without_changing_novels(self):
        for genre in ("", "   ", "长" * 21, 1, [], {}):
            with self.subTest(genre=genre):
                response = self.client.post("/api/novels", json={"title": "不得创建", "genre": genre})
                self.assertEqual(response.status_code, 422, response.text)
                response = self.client.patch("/api/novels/novel-moon", json={"genre": genre})
                self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(self.client.post("/api/novels", json={"title": "不得创建", "genre": None}).status_code, 422)
        self.assertEqual(self.client.get("/api/novels/novel-moon").json()["genre"], "幻想")
        with main.database() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM novels").fetchone()[0], len(main.NOVELS))

    def test_legacy_metadata_is_backup_only_and_survives_edit_and_restart(self):
        fields = self.seed_legacy_metadata()
        with main.database() as connection:
            original_type = dict(connection.execute("SELECT * FROM project_types WHERE id='legacy-type'").fetchone())
            original_fields = connection.execute("SELECT custom_fields FROM novels WHERE id='novel-moon'").fetchone()[0]
        response = self.client.patch("/api/novels/novel-moon", json={"title": "旧作新名", "genre": " 现实题材 "})
        self.assertEqual(response.status_code, 200, response.text)
        self.assert_no_template_fields(response.json())
        main.initialize()
        with main.database() as connection:
            self.assertEqual(dict(connection.execute("SELECT * FROM project_types WHERE id='legacy-type'").fetchone()), original_type)
            novel = connection.execute("SELECT project_type_id,custom_fields FROM novels WHERE id='novel-moon'").fetchone()
            self.assertEqual(tuple(novel), ("legacy-type", original_fields))
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM project_types").fetchone()[0], 1)
        for novel in self.client.get("/api/bootstrap").json()["novels"]:
            self.assert_no_template_fields(novel)
        exported = self.client.get("/api/novels/novel-moon/backup")
        self.assertEqual(exported.status_code, 200, exported.text)
        backup = exported.json()
        self.assertEqual(backup["novel"]["custom_fields"], fields)
        self.assertEqual(backup["project_type"]["name"], "旧模板")
        restored = self.client.post("/api/backups/restore", json=backup)
        self.assertEqual(restored.status_code, 201, restored.text)
        novel_id = restored.json()["id"]
        detail = self.client.get(f"/api/novels/{novel_id}").json()
        self.assertEqual(detail["genre"], "现实题材")
        self.assert_no_template_fields(detail)
        reexported = self.client.get(f"/api/novels/{novel_id}/backup")
        self.assertEqual(reexported.status_code, 200, reexported.text)
        self.assertEqual(reexported.json()["project_type"]["schema"], backup["project_type"]["schema"])
        self.assertEqual(reexported.json()["novel"]["custom_fields"], {"case_name": "雾港旧案", "source": novel_id})
        rejected = self.client.post("/api/novels", json={"title": "不得复用", "project_type_id": "legacy-type"})
        self.assertEqual(rejected.status_code, 422)


if __name__ == "__main__":
    unittest.main()
