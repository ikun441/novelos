import json
import io
import logging
import sqlite3
import tempfile
import unittest
import zipfile
from contextlib import contextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field

from backend.app.api.backups import backups_router
from backend.app.core.errors import install_error_handlers
from backend.app.core.database import upgrade_database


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
CREATE TABLE chapter_versions (
 id TEXT PRIMARY KEY, chapter_id TEXT NOT NULL REFERENCES chapters(id) ON DELETE CASCADE,
 revision INTEGER NOT NULL, title TEXT NOT NULL, content TEXT NOT NULL, status TEXT NOT NULL,
 source TEXT NOT NULL, summary TEXT NOT NULL, label TEXT, created_at TEXT NOT NULL,
 UNIQUE(chapter_id,revision)
);
CREATE TABLE entities (
 id TEXT PRIMARY KEY, novel_id TEXT NOT NULL REFERENCES novels(id) ON DELETE CASCADE,
 name TEXT NOT NULL, kind TEXT NOT NULL, content TEXT NOT NULL, created_at TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT '待整理', tags_json TEXT NOT NULL DEFAULT '[]', scope TEXT NOT NULL DEFAULT '',
 relationships_json TEXT NOT NULL DEFAULT '[]', notes TEXT NOT NULL DEFAULT '', rule_json TEXT,
 ocean_json TEXT, revision INTEGER NOT NULL DEFAULT 1, updated_at TEXT NOT NULL DEFAULT ''
);
CREATE TABLE entity_versions (
 id TEXT PRIMARY KEY, entity_id TEXT NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
 revision INTEGER NOT NULL, snapshot_json TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE notes (
 id TEXT PRIMARY KEY, novel_id TEXT REFERENCES novels(id) ON DELETE SET NULL,
 title TEXT NOT NULL, content TEXT NOT NULL, tag TEXT NOT NULL, color TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE runs (
 id TEXT PRIMARY KEY, novel_id TEXT NOT NULL REFERENCES novels(id) ON DELETE CASCADE,
 prompt TEXT NOT NULL, mode TEXT NOT NULL, status TEXT NOT NULL, applied INTEGER NOT NULL DEFAULT 0,
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE tasks (
 id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
 role TEXT NOT NULL, position INTEGER NOT NULL, status TEXT NOT NULL, output TEXT NOT NULL DEFAULT '',
 error TEXT, started_at TEXT, finished_at TEXT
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
            connection.execute("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)")
            connection.execute("INSERT INTO alembic_version VALUES ('0006_chapter_version_order')")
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
                "INSERT INTO chapter_versions VALUES (?,?,?,?,?,?,?,?,?,?)",
                ("chapter-version-source", "chapter-source", 3, "第一章", "正文片段", "写作中", "manual", "作者检查点", "定稿候选", "2026-01-02"),
            )
            connection.execute(
                "INSERT INTO entities (id,novel_id,name,kind,content,created_at,updated_at) VALUES (?,?,?,?,?,?,?)",
                ("entity-source", "novel-source", "林雾", "角色", "人物资料", "2026-01-01", "2026-01-01"),
            )
            connection.execute(
                "INSERT INTO notes VALUES (?,?,?,?,?,?,?)",
                ("note-source", "novel-source", "灵感", "便笺内容", "情节", "violet", "2026-01-01"),
            )
            connection.execute("INSERT INTO notes VALUES (?,?,?,?,?,?,?)", ("note-global", None, "私有", "全局笔记", "随想", "violet", "2026-01-01"))
            connection.execute("INSERT INTO settings VALUES ('api_key','do-not-export')")
            connection.execute("INSERT INTO settings VALUES ('author_profile','profile-private')")
        upgrade_database(self.database_path)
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
        self.assertEqual(package["version"], 24)
        self.assertEqual(package["story_branches"], [])
        self.assertEqual(package["story_branch_versions"], [])
        self.assertEqual(package["novel"]["title"], "雾港")
        self.assertEqual(package["chapters"][0]["content"], "正文片段")
        self.assertEqual(package["snapshots"][0]["content"], "旧正文")
        self.assertEqual(package["chapter_versions"][0]["label"], "定稿候选")
        self.assertEqual(package["entities"][0]["name"], "林雾")
        self.assertEqual(len(package["notes"]), 1)
        self.assertEqual(package["project_type"]["schema"][0]["type"], "relation")
        self.assertNotIn("do-not-export", response.text)
        self.assertNotIn("profile-private", response.text)
        self.assertNotIn("settings", package)
        self.assertNotIn("api_key", package)

    def test_plot_lines_backup_roundtrip_remaps_membership_ids(self):
        with self.database_factory() as connection:
            connection.execute(
                "INSERT INTO story_plot_lines (id,novel_id,name,kind,description,color,position,revision,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                ("plot-line-source", "novel-source", "秘密支线", "悬疑线", "伏笔脉络",
                 "#5E8D79", 2, 3, "2026-01-01", "2026-01-02"),
            )
            connection.execute(
                "INSERT INTO story_plot_nodes (id,novel_id,title,summary,kind,level,position_json,status,revision,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                ("plot-node-source", "novel-source", "发现暗门", "线索出现", "揭示", "A",
                 '{"x":12,"y":34}', "计划中", 4, "2026-01-01", "2026-01-02"),
            )
            connection.execute(
                "INSERT INTO story_plot_node_lines (node_id,plot_line_id,novel_id,created_at) VALUES (?,?,?,?)",
                ("plot-node-source", "plot-line-source", "novel-source", "2026-01-02"),
            )

        package = self.export_package()
        self.assertEqual(package["version"], 24)
        self.assertEqual(package["plot_lines"][0]["name"], "秘密支线")
        self.assertEqual(package["plot_node_lines"][0]["plot_line_id"], "plot-line-source")
        invalid_package = json.loads(json.dumps(package))
        invalid_package["plot_node_lines"][0]["plot_line_id"] = "foreign-plot-line"
        rejected = self.client.post("/api/backups/restore", json=invalid_package)
        self.assertEqual(rejected.status_code, 422, rejected.text)
        preview = self.client.post("/api/backups/preview", json=package)
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertEqual(preview.json()["plot_lines"], 1)
        self.assertEqual(preview.json()["plot_node_lines"], 1)
        restored = self.client.post("/api/backups/restore", json=package)
        self.assertEqual(restored.status_code, 201, restored.text)
        restored_novel_id = restored.json()["id"]
        with self.database_factory() as connection:
            line = dict(connection.execute(
                "SELECT * FROM story_plot_lines WHERE novel_id=?", (restored_novel_id,),
            ).fetchone())
            node = dict(connection.execute(
                "SELECT * FROM story_plot_nodes WHERE novel_id=?", (restored_novel_id,),
            ).fetchone())
            membership = dict(connection.execute(
                "SELECT * FROM story_plot_node_lines WHERE novel_id=?", (restored_novel_id,),
            ).fetchone())
        self.assertNotEqual(line["id"], "plot-line-source")
        self.assertNotEqual(node["id"], "plot-node-source")
        self.assertEqual(membership["plot_line_id"], line["id"])
        self.assertEqual(membership["node_id"], node["id"])

    def seed_plot_history(self):
        stamp = "2026-01-01"
        expression = {"op": "all", "items": [{
            "op": "not", "item": {"op": "equals", "field": "reference.target_id", "value": "entity-source"},
        }]}
        node_snapshot = {
            "id": "plot-deleted-source", "novel_id": "novel-source", "title": "已删除节点",
            "summary": "保留历史", "kind": "揭示", "level": "A",
            "position": {"x": 12, "y": 34}, "status": "计划中", "revision": 3,
            "created_at": stamp, "plot_line_ids": ["deleted-plot-line-source"],
            "references": [
                {"target_type": "entity", "target_id": "entity-source", "relation": "人物", "evidence": ""},
                {"target_type": "chapter", "target_id": "chapter-source", "relation": "章节", "evidence": ""},
                {"target_type": "story_event", "target_id": "deleted-event-source", "relation": "事件", "evidence": ""},
            ],
        }
        edge_snapshot = {
            "id": "edge-deleted-source", "novel_id": "novel-source",
            "source": "plot-deleted-source", "target": "plot-current-source",
            "kind": "条件", "condition": "有记录", "condition_expression": expression,
            "revision": 2, "created_at": stamp,
        }
        with self.database_factory() as connection:
            for node_id in ("plot-current-source", "plot-next-source"):
                connection.execute(
                    "INSERT INTO story_plot_nodes (id,novel_id,title,summary,kind,level,position_json,status,revision,created_at,updated_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (node_id, "novel-source", "当前节点", "", "揭示", "A", '{"x":0,"y":0}', "计划中", 1, stamp, stamp),
                )
            connection.execute(
                "INSERT INTO story_plot_edges (id,novel_id,source,target,kind,condition,condition_json,revision,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                ("edge-current-source", "novel-source", "plot-current-source", "plot-next-source",
                 "条件", "有记录", json.dumps(expression), 1, stamp, stamp),
            )
            for record_type, snapshot in (("node", node_snapshot), ("edge", edge_snapshot)):
                connection.execute(
                    f"INSERT INTO story_plot_{record_type}_versions (id,{record_type}_id,novel_id,revision,snapshot_json,source,created_at) "
                    "VALUES (?,?,?,?,?,?,?)",
                    (f"{record_type}-version-source", snapshot["id"], "novel-source",
                     snapshot["revision"], json.dumps(snapshot, ensure_ascii=False), "delete", stamp),
                )

    def test_plot_history_roundtrip_remaps_deleted_ids_references_and_conditions(self):
        self.seed_plot_history()
        package = self.export_package()
        for backup_format in ("json", "zip"):
            with self.subTest(format=backup_format):
                if backup_format == "json":
                    options = {"json": package}
                else:
                    archive = self.client.get("/api/novels/novel-source/backup?format=zip")
                    self.assertEqual(archive.status_code, 200, archive.text)
                    options = {"content": archive.content, "headers": {"content-type": "application/zip"}}
                preview = self.client.post("/api/backups/preview", **options)
                self.assertEqual(preview.status_code, 200, preview.text)
                self.assertEqual((preview.json()["plot_node_versions"], preview.json()["plot_edge_versions"]), (1, 1))
                restored = self.client.post("/api/backups/restore", **options)
                self.assertEqual(restored.status_code, 201, restored.text)
                novel_id = restored.json()["id"]
                exported = self.client.get(f"/api/novels/{novel_id}/backup")
                self.assertEqual(exported.status_code, 200, exported.text)
                result = exported.json()
                node_version = result["plot_node_versions"][0]
                edge_version = result["plot_edge_versions"][0]
                node = json.loads(node_version["snapshot_json"])
                edge = json.loads(edge_version["snapshot_json"])
                entity_id = result["entities"][0]["id"]
                chapter_id = result["chapters"][0]["id"]
                self.assertNotEqual(node_version["id"], "node-version-source")
                self.assertNotEqual(edge_version["id"], "edge-version-source")
                self.assertEqual(node["id"], node_version["node_id"])
                self.assertEqual(node["novel_id"], novel_id)
                self.assertEqual(edge["id"], edge_version["edge_id"])
                self.assertEqual(edge["source"], node["id"])
                self.assertIn(edge["target"], {item["id"] for item in result["plot_nodes"]})
                self.assertEqual(node["references"][0]["target_id"], entity_id)
                self.assertEqual(node["references"][1]["target_id"], chapter_id)
                self.assertNotEqual(node["references"][2]["target_id"], "deleted-event-source")
                self.assertNotEqual(node["plot_line_ids"][0], "deleted-plot-line-source")
                self.assertEqual(edge["condition_expression"]["items"][0]["item"]["value"], entity_id)
                current_condition = json.loads(result["plot_edges"][0]["condition_json"])
                self.assertEqual(current_condition["items"][0]["item"]["value"], entity_id)
                self.assertNotIn(node["id"], {item["id"] for item in result["plot_nodes"]})

    def test_plot_history_rejects_malformed_snapshots_and_identity_collisions(self):
        self.seed_plot_history()
        package = self.export_package()
        cases = [
            ("novel_id", "foreign-novel"), ("id", "wrong-node"), ("revision", 2),
            ("position", {"x": True, "y": 0}), ("position", {"x": "12", "y": 0}),
            ("position", {"x": float("nan"), "y": 0}),
            ("position", {"x": float("inf"), "y": 0}),
            ("plot_line_ids", ["entity-source"]),
            ("references", [{"target_type": "chapter", "target_id": "entity-source", "relation": "错误类型", "evidence": ""}]),
        ]
        for field, value in cases:
            with self.subTest(field=field, value=value):
                invalid = json.loads(json.dumps(package))
                snapshot = json.loads(invalid["plot_node_versions"][0]["snapshot_json"])
                snapshot[field] = value
                invalid["plot_node_versions"][0]["snapshot_json"] = json.dumps(snapshot)
                rejected = self.client.post("/api/backups/restore", json=invalid)
                self.assertEqual(rejected.status_code, 422, rejected.text)
        for collision_id in ("entity-source", "node-version-source", "edge-deleted-source"):
            with self.subTest(collision_id=collision_id):
                invalid = json.loads(json.dumps(package))
                version = invalid["plot_node_versions"][0]
                snapshot = json.loads(version["snapshot_json"])
                snapshot["id"] = collision_id
                version["node_id"] = collision_id
                version["snapshot_json"] = json.dumps(snapshot)
                rejected = self.client.post("/api/backups/restore", json=invalid)
                self.assertEqual(rejected.status_code, 422, rejected.text)
        invalid = json.loads(json.dumps(package))
        invalid["plot_node_versions"].append({**invalid["plot_node_versions"][0], "id": "duplicate-version"})
        self.assertEqual(self.client.post("/api/backups/restore", json=invalid).status_code, 422)
        with self.database_factory() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM novels").fetchone()[0], 1)

    def test_plot_history_restore_requires_migration_but_accepts_legacy_backup(self):
        package = self.export_package()
        with self.database_factory() as connection:
            connection.execute("DROP TABLE story_plot_node_versions")
            connection.execute("DROP TABLE story_plot_edge_versions")
        rejected = self.client.post("/api/backups/restore", json=package)
        self.assertEqual(rejected.status_code, 503, rejected.text)
        package["version"] = 20
        del package["plot_node_versions"]
        del package["plot_edge_versions"]
        restored = self.client.post("/api/backups/restore", json=package)
        self.assertEqual(restored.status_code, 201, restored.text)

    def test_plot_history_cannot_reuse_archived_chapter_identity(self):
        self.seed_plot_history()
        package = self.export_package()
        archived_chapter = {
            **package["chapters"][0], "id": "plot-deleted-source",
        }
        package["chapter_archives"] = [{
            "id": "archive-collision", "novel_id": "novel-source",
            "original_chapter_id": archived_chapter["id"],
            "chapter_title": archived_chapter["title"], "deleted_at": "2026-01-03",
            "archive": {
                "schema_version": 1, "chapter": archived_chapter,
                "versions": [], "snapshots": [], "references": {"summary": []},
            },
        }]
        rejected = self.client.post("/api/backups/restore", json=package)
        self.assertEqual(rejected.status_code, 422, rejected.text)
        with self.database_factory() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM novels").fetchone()[0], 1)

    def test_chapter_deletion_archives_roundtrip_with_new_chapter_and_history_ids(self):
        archived_chapter = {
            "id": "chapter-archived-source", "novel_id": "novel-source",
            "title": "归档章节", "content": "归档正文", "status": "写作中",
            "position": 1, "revision": 2, "created_at": "2026-01-01",
            "updated_at": "2026-01-02",
        }
        archive = {
            "schema_version": 1, "chapter": archived_chapter,
            "versions": [{
                "id": "chapter-archive-version-source", "chapter_id": archived_chapter["id"],
                "revision": 2, "title": "归档章节", "content": "归档正文",
                "status": "写作中", "source": "editor", "summary": "保存章节",
                "label": None, "created_at": "2026-01-02",
            }],
            "snapshots": [{
                "id": "chapter-archive-snapshot-source", "chapter_id": archived_chapter["id"],
                "title": "旧标题", "content": "更早正文", "created_at": "2026-01-01",
            }],
            "references": {"summary": []},
        }
        with self.database_factory() as connection:
            connection.execute(
                "INSERT INTO chapter_deletion_archives (id,novel_id,original_chapter_id,chapter_title,deleted_at,archive_json) "
                "VALUES (?,?,?,?,?,?)",
                ("chapter-archive-source", "novel-source", archived_chapter["id"],
                 archived_chapter["title"], "2026-01-03", json.dumps(archive, ensure_ascii=False)),
            )

        package = self.export_package()
        self.assertEqual(len(package["chapter_archives"]), 1)
        restored = self.client.post("/api/backups/restore", json=package)
        self.assertEqual(restored.status_code, 201, restored.text)
        with self.database_factory() as connection:
            row = connection.execute(
                "SELECT original_chapter_id,archive_json FROM chapter_deletion_archives WHERE novel_id=?",
                (restored.json()["id"],),
            ).fetchone()
        self.assertNotEqual(row[0], archived_chapter["id"])
        restored_archive = json.loads(row[1])
        self.assertEqual(restored_archive["chapter"]["id"], row[0])
        self.assertEqual(restored_archive["chapter"]["content"], "归档正文")
        self.assertNotEqual(restored_archive["versions"][0]["id"], "chapter-archive-version-source")
        self.assertNotEqual(restored_archive["snapshots"][0]["id"], "chapter-archive-snapshot-source")

    def test_state_suggestion_backup_roundtrip_remaps_character_and_story_references(self):
        with self.database_factory() as connection:
            connection.execute(
                "INSERT INTO character_state_suggestions (id,character_id,run_id,base_revision,changes_json,reason,evidence,status,applied_revision,created_at,updated_at) "
                "VALUES ('suggestion-source','entity-source',NULL,0,?,?,?,?,NULL,'2026-01-02','2026-01-02')",
                (json.dumps({"trigger_chapter_id": "chapter-source", "mental_state": "戒备"}, ensure_ascii=False),
                 "收到新线索", "第一章中的信件", "pending"),
            )
        package = self.export_package()
        self.assertEqual(package["character_state_suggestions"][0]["id"], "suggestion-source")
        restored = self.client.post("/api/backups/restore", json=package)
        self.assertEqual(restored.status_code, 201, restored.text)
        with self.database_factory() as connection:
            row = connection.execute(
                "SELECT s.character_id,s.run_id,s.changes_json FROM character_state_suggestions s WHERE s.id<>?",
                ("suggestion-source",),
            ).fetchone()
        self.assertNotEqual(row[0], "entity-source")
        self.assertIsNone(row[1])
        changes = json.loads(row[2])
        self.assertNotEqual(changes["trigger_chapter_id"], "chapter-source")
        self.assertEqual(changes["mental_state"], "戒备")

    def test_v1_backup_remains_restorable_with_structured_defaults(self):
        package = self.export_package()
        package["version"] = 1
        package.pop("entity_versions")
        package.pop("chapter_versions")
        for entity in package["entities"]:
            for key in ("status", "tags", "scope", "relationships", "notes", "rule", "revision", "updated_at"):
                entity.pop(key, None)

        response = self.client.post("/api/backups/restore", json=package)

        self.assertEqual(response.status_code, 201, response.text)
        with self.database_factory() as connection:
            restored = connection.execute(
                "SELECT status,tags_json,scope,relationships_json,notes,rule_json,revision,updated_at "
                "FROM entities WHERE novel_id=?",
                (response.json()["id"],),
            ).fetchone()
        self.assertEqual(tuple(restored), ("待整理", "[]", "", "[]", "", None, 1, "2026-01-01"))

    def test_legacy_backup_versions_restore_without_ocean_fields(self):
        for version in (1, 2, 3):
            with self.subTest(version=version):
                package = self.export_package()
                package["version"] = version
                package.pop("chapter_versions")
                for entity in package["entities"]:
                    entity.pop("ocean")
                restored = self.client.post("/api/backups/restore", json=package)
                self.assertEqual(restored.status_code, 201, restored.text)
                with self.database_factory() as connection:
                    self.assertIsNone(connection.execute("SELECT ocean_json FROM entities WHERE novel_id=?", (restored.json()["id"],)).fetchone()[0])

    def test_ocean_backup_rejects_cross_project_evidence_and_invalid_history(self):
        package = self.export_package()
        package["entities"][0]["ocean"] = {"openness": {"score": 50, "evidence": "章节中的具体情节", "chapter_id": "outside-chapter"}}
        self.assertEqual(self.client.post("/api/backups/restore", json=package).status_code, 422)
        package["entities"][0]["ocean"]["openness"]["chapter_id"] = "chapter-source"
        package["entity_versions"] = [{
            "id": "ocean-version", "entity_id": "entity-source", "revision": 1,
            "created_at": "2026-01-01", "snapshot": json.loads(json.dumps(package["entities"][0])),
        }]
        package["entity_versions"][0]["snapshot"]["ocean"]["openness"]["chapter_id"] = "outside-chapter"
        self.assertEqual(self.client.post("/api/backups/restore", json=package).status_code, 422)
        with self.database_factory() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM novels").fetchone()[0], 1)

    def test_v2_roundtrip_remaps_active_relations_and_preserves_dangling_history(self):
        legacy_snapshot = {
            "id": "entity-source",
            "novel_id": "novel-source",
            "name": "林雾",
            "kind": "角色",
            "content": "旧人物资料",
            "created_at": "2026-01-01",
            "status": "草稿",
            "tags": ["旧城区"],
            "scope": "雾港",
            "relationships": [{"target_type": "entity", "target_id": "deleted-entity", "relation": "旧关联", "evidence": "旧版本证据"}],
            "notes": "旧备注",
            "rule": None,
            "revision": 1,
            "updated_at": "2026-01-01",
        }
        with self.database_factory() as connection:
            connection.execute(
                "UPDATE entities SET status=?,tags_json=?,scope=?,relationships_json=?,notes=?,revision=?,updated_at=? WHERE id=?",
                ("已确认", '["主线"]', "雾港", '[{"target_type":"chapter","target_id":"chapter-source","relation":"首次出现","evidence":"第1章"}]', "作者备注", 2, "2026-01-02", "entity-source"),
            )
            connection.execute(
                "INSERT INTO entities (id,novel_id,name,kind,content,created_at,updated_at,rule_json) VALUES (?,?,?,?,?,?,?,?)",
                ("entity-rule", "novel-source", "潮汐规则", "世界规则", "月潮时灯亮", "2026-01-01", "2026-01-01", json.dumps({"conditions": ["月潮时"], "applicability": "邮局", "exceptions": [], "related_rule_ids": [], "first_chapter_id": "chapter-source"}, ensure_ascii=False)),
            )
            connection.execute(
                "INSERT INTO entity_versions VALUES (?,?,?,?,?)",
                ("version-source", "entity-source", 1, json.dumps(legacy_snapshot, ensure_ascii=False), "2026-01-01"),
            )

        package = self.export_package()
        self.assertEqual(len(package["entity_versions"]), 1)
        response = self.client.post("/api/backups/restore", json=package)
        self.assertEqual(response.status_code, 201, response.text)
        restored_novel_id = response.json()["id"]

        with self.database_factory() as connection:
            restored_entities = {
                row["name"]: dict(row)
                for row in connection.execute("SELECT * FROM entities WHERE novel_id=?", (restored_novel_id,))
            }
            restored_chapter = dict(connection.execute("SELECT * FROM chapters WHERE novel_id=?", (restored_novel_id,)).fetchone())
            restored_version = dict(connection.execute("SELECT * FROM entity_versions WHERE entity_id=?", (restored_entities["林雾"]["id"],)).fetchone())

        relationships = json.loads(restored_entities["林雾"]["relationships_json"])
        self.assertEqual(relationships[0]["target_id"], restored_chapter["id"])
        self.assertEqual(json.loads(restored_entities["潮汐规则"]["rule_json"])["first_chapter_id"], restored_chapter["id"])
        self.assertNotEqual(restored_version["id"], "version-source")
        historical_snapshot = json.loads(restored_version["snapshot_json"])
        self.assertEqual(historical_snapshot["novel_id"], restored_novel_id)
        self.assertEqual(historical_snapshot["relationships"][0]["target_id"], "deleted-entity")

    def test_v2_backup_rejects_duplicate_and_malformed_entity_history(self):
        package = self.export_package()
        package["entity_versions"] = [{
            "id": "history-id",
            "entity_id": package["entities"][0]["id"],
            "revision": 1,
            "created_at": "2026-01-01",
            "snapshot": {"id": package["entities"][0]["id"], "novel_id": package["novel"]["id"], "unexpected": True},
        }]
        self.assertEqual(self.client.post("/api/backups/restore", json=package).status_code, 422)

        package = self.export_package()
        package["entity_versions"] = [{
            "id": package["entities"][0]["id"],
            "entity_id": package["entities"][0]["id"],
            "revision": 1,
            "created_at": "2026-01-01",
            "snapshot": {
                "id": package["entities"][0]["id"],
                "novel_id": package["novel"]["id"],
                "name": "林雾",
                "kind": "角色",
                "content": "旧资料",
                "created_at": "2026-01-01",
                "revision": 1,
            },
        }]
        self.assertEqual(self.client.post("/api/backups/restore", json=package).status_code, 422)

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
            chapter_version = dict(connection.execute("SELECT * FROM chapter_versions WHERE chapter_id=?", (chapter["id"],)).fetchone())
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
        self.assertNotEqual(chapter_version["id"], "chapter-version-source")
        self.assertEqual(chapter_version["chapter_id"], chapter["id"])
        self.assertEqual(chapter_version["label"], "定稿候选")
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
        self.assertEqual(reexported["chapter_versions"][0]["content"], package["chapter_versions"][0]["content"])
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

    def test_zip_backup_roundtrips_and_detects_manifest_tampering(self):
        exported = self.client.get("/api/novels/novel-source/backup?format=zip")
        self.assertEqual(exported.status_code, 200, exported.text)
        self.assertEqual(exported.headers["content-type"], "application/zip")
        with zipfile.ZipFile(io.BytesIO(exported.content)) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            self.assertIn("project.json", manifest["files"])
            files = {name: archive.read(name) for name in archive.namelist() if name != "manifest.json"}

        preview = self.client.post("/api/backups/preview", content=exported.content, headers={"content-type": "application/zip"})
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertEqual(preview.json()["chapters"], 1)
        restored = self.client.post("/api/backups/restore", content=exported.content, headers={"content-type": "application/zip"})
        self.assertEqual(restored.status_code, 201, restored.text)
        self.assertEqual(restored.json()["title"], "雾港（恢复副本）")

        manifest["files"]["project.json"]["sha256"] = "0" * 64
        tampered = io.BytesIO()
        with zipfile.ZipFile(tampered, mode="w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, content in files.items():
                archive.writestr(name, content)
            archive.writestr("manifest.json", json.dumps(manifest))
        rejected = self.client.post("/api/backups/preview", content=tampered.getvalue(), headers={"content-type": "application/zip"})
        self.assertEqual(rejected.status_code, 422)

    def test_zip_import_rejects_path_traversal(self):
        malicious = io.BytesIO()
        with zipfile.ZipFile(malicious, mode="w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("../outside.txt", "not extracted")
            archive.writestr("manifest.json", "{}")
        response = self.client.post("/api/backups/preview", content=malicious.getvalue(), headers={"content-type": "application/zip"})
        self.assertEqual(response.status_code, 422)

    def test_import_preview_reports_all_same_title_projects(self):
        with self.database_factory() as connection:
            for index in range(12):
                connection.execute(
                    "INSERT INTO novels (id,title,subtitle,description,genre,cover,target,status,archived,created_at,updated_at,project_type_id,custom_fields) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (f"duplicate-{index}", "雾港", "", "", "悬疑", "moon", 80000, "写作中", 0, "2026-01-01", "2026-01-01", None, "{}"),
                )
        response = self.client.post("/api/backups/preview", json=self.export_package())
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["same_title_count"], 13)
        self.assertEqual(len(response.json()["same_title_projects"]), 10)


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
