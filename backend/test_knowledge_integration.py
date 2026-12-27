import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from backend import main
from backend.app.core.database import BACKEND_DIRECTORY, upgrade_database


class KnowledgeIntegrationTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(main, "DATABASE", root / "knowledge.sqlite3"))
        stack.enter_context(patch("backend.app.core.secrets.LOCAL_ENV_FILE", root / "unused"))
        for method in ("get_for_reference", "set_for_reference", "delete_for_reference"):
            store = stack.enter_context(patch.object(main.SECRET_STORE, method, side_effect=AssertionError("禁止访问密钥")))
            stack.callback(store.assert_not_called)
        self.stack = stack
        self.base = "/api/novels/novel-moon"
        self.setting = {"name": "月影渡口", "kind": "地点", "content": "入夜后停渡。", "status": "已确认"}
        self.choice = {
            "title": "航线决定", "status": "accepted", "suggested_content": "穿过废弃码头",
            "reason": "潮汐变化", "author_decision": "改走月影渡口",
        }

    def read(self, query, *, base=None, **options):
        response = self.client.get((base or self.base) + "/knowledge/search", params={"q": query, **options})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def post(self, path, payload):
        response = self.client.post(self.base + path, json=payload)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def test_existing_library_is_indexed_on_upgrade_and_kept_on_restart(self):
        config = Config(str(BACKEND_DIRECTORY / "alembic.ini"))
        config.set_main_option("sqlalchemy.url", f"sqlite:///{main.DATABASE}")
        command.upgrade(config, "0039_analysis_reports")
        with main.database() as connection:
            connection.executescript("""
                INSERT INTO novels(id,title,genre,cover,target,created_at,updated_at)
                    VALUES ('novel-moon','夜行','幻想','moon',30000,'created','updated');
                INSERT INTO entities(id,novel_id,name,kind,content,status,created_at)
                    VALUES ('pier','novel-moon','月影渡口','地点','不通行','已确认','created');
                INSERT INTO decision_records(id,novel_id,title,original_content,suggested_content,reason,
                    author_decision,status,original_status,origin,created_at,updated_at)
                    VALUES ('choice','novel-moon','改道','','北门','结冰','改走月影渡口','accepted',
                            'accepted','author','created','updated');
            """)
        upgrade_database(main.DATABASE)
        self.client = self.stack.enter_context(TestClient(main.app))
        page = self.read("月影渡口", category="official")
        self.assertEqual({hit["id"] for hit in page["items"]}, {"pier", "choice"})
        with main.database() as connection:
            indexed = connection.execute("SELECT 1 FROM sqlite_master WHERE name='entities_fts'").fetchone()
            self.assertEqual(page["engine"], "fts5" if indexed else "substring")
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
            self.assertEqual(connection.execute("PRAGMA integrity_check").fetchone()[0], "ok")

    def test_author_changes_reclassify_or_exclude_hits_without_reindexing(self):
        self.client = self.stack.enter_context(TestClient(main.app))
        entity = self.post("/entities", self.setting)
        choice = self.post("/decisions", self.choice)
        doc = self.post("/research", {"title": "口述史", "content": "月影渡口的传说", "category": "正式设定"})
        result = self.read("月影渡口", mode="hybrid")
        self.assertEqual((result["total"], result["mode"], result["semantic_available"]), (3, "literal", False))
        self.assertEqual({hit["id"]: hit["category"] for hit in result["items"]}, {
            entity["id"]: "official", choice["id"]: "official", doc["id"]: "external",
        })
        self.assertEqual(self.read("废弃码头")["total"], 0)
        self.assertEqual(self.read("月影渡口", base="/api/novels/novel-sea")["total"], 0)
        self.post("/decisions/" + choice["id"] + "/supersede", self.choice | {
            "revision": choice["revision"], "author_decision": "暂缓通航", "status": "revised",
        })
        updated = self.client.put("/api/entities/" + entity["id"], json=self.setting | {
            "revision": entity["revision"], "status": "待确认", "tags": ["新开航线"],
        }).raise_for_status().json()
        self.assertEqual(self.read("月影渡口", category="official")["total"], 0)
        self.assertEqual(self.read("暂缓通航", category="official")["total"], 1)
        pending, = self.read("新开航线", category="pending")["items"]
        self.assertEqual((pending["id"], pending["revision"]), (entity["id"], updated["revision"]))
        self.client.delete("/api/entities/" + entity["id"]).raise_for_status()
        self.assertEqual(self.read("新开航线")["total"], 0)
        self.assertEqual(self.read("月影渡口")["total"], 1)

    def test_restored_copy_rebuilds_ownership_and_does_not_share_source_ids(self):
        self.client = self.stack.enter_context(TestClient(main.app))
        self.post("/entities", self.setting)
        self.post("/research", {"title": "口述史", "content": "月影渡口在此地", "status": "pending"})
        original = self.read("月影渡口")
        backup = self.client.get(self.base + "/backup").raise_for_status().json()
        restored = self.client.post("/api/backups/restore", json=backup).raise_for_status().json()
        copied = self.read("月影渡口", base="/api/novels/" + restored["id"])
        self.assertEqual(copied["total"], 2)
        self.assertEqual({hit["category"] for hit in copied["items"]}, {"official", "pending"})
        self.assertTrue({hit["id"] for hit in copied["items"]}.isdisjoint(hit["id"] for hit in original["items"]))
        self.assertEqual(self.read("月影渡口"), original)
