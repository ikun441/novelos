import sqlite3
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

import httpx
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.exc import OperationalError

from backend import main
from backend.app.core.database import BACKEND_DIRECTORY, make_engine, upgrade_database


STORY_TABLES = ("chapters", "story_plot_nodes", "story_plot_lines")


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
        for transport, method in (
            (httpx.HTTPTransport, "handle_request"), (httpx.AsyncHTTPTransport, "handle_async_request"),
        ):
            guard = stack.enter_context(patch.object(transport, method, side_effect=AssertionError("禁止外部请求")))
            stack.callback(guard.assert_not_called)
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

    def create_story(self, phrase):
        chapter = self.post("/chapters", {"title": "潮起", "content": phrase})
        node = self.post("/plot-nodes", {"title": "启航", "summary": phrase, "status": "计划中"})
        line = self.post("/plot-lines", {"name": "归途", "description": phrase})
        return chapter, node, line

    def test_0043_backfills_current_rows_without_rebuilding_existing_indexes(self):
        config = Config(str(BACKEND_DIRECTORY / "alembic.ini"))
        config.set_main_option("sqlalchemy.url", f"sqlite:///{main.DATABASE}")
        command.upgrade(config, "0042_branch_reports")
        with main.database() as connection:
            connection.executescript("""
                INSERT INTO novels(id,title,genre,cover,target,created_at,updated_at)
                    VALUES ('novel-moon','夜行','幻想','moon',30000,'created','updated');
                INSERT INTO chapters(id,novel_id,title,content,status,position,revision,created_at,updated_at)
                    VALUES ('chapter','novel-moon','旧章','旧库暗礁','已完成',0,7,'created','updated');
                INSERT INTO story_plot_nodes(id,novel_id,title,summary,status,revision,created_at,updated_at)
                    VALUES ('node','novel-moon','航行','旧库暗礁','搁置',3,'created','updated');
                INSERT INTO story_plot_lines(id,novel_id,name,description,revision,created_at,updated_at)
                    VALUES ('line','novel-moon','潮水','旧库暗礁',4,'created','updated');
                INSERT INTO entities(id,novel_id,name,kind,content,status,created_at)
                    VALUES ('pier','novel-moon','口岸','地点','既有索引','已确认','created');
            """)
            self.assertIsNone(connection.execute("SELECT 1 FROM sqlite_master WHERE name='chapters_fts'").fetchone())
            indexed = connection.execute("SELECT 1 FROM sqlite_master WHERE name='entities_fts'").fetchone()
            entity_key = "SELECT docid FROM entities_fts_keys WHERE source_id='pier'"
            existing = connection.execute(entity_key).fetchone()[0] if indexed else None
        upgrade_database(main.DATABASE)
        self.client = self.stack.enter_context(TestClient(main.app))
        page = self.read("旧库暗礁")
        self.assertEqual(page["engine"], "fts5" if indexed else "substring")
        self.assertEqual({hit["type"]: (hit["id"], hit["revision"], hit["category"]) for hit in page["items"]}, {
            "chapter": ("chapter", 7, "official"),
            "plot_node": ("node", 3, "pending"),
            "plot_line": ("line", 4, "pending"),
        })
        with main.database() as connection:
            revision = connection.execute("SELECT version_num FROM alembic_version").fetchone()[0]
            self.assertEqual(revision, "0053_agent_long_term_memory")
            if indexed:
                self.assertEqual(connection.execute(entity_key).fetchone()[0], existing)
            for table in STORY_TABLES:
                connection.execute(f"UPDATE {table} SET rowid = rowid + 100")
            connection.commit()
            connection.execute("VACUUM")
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
            self.assertEqual(connection.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        self.assertEqual(self.read("旧库暗礁"), page)
        self.assertEqual(self.read("既有索引", source="entity")["total"], 1)
        with main.database() as connection:
            connection.execute("DELETE FROM novels WHERE id='novel-moon'")
            for table in STORY_TABLES:
                self.assertEqual(connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 0)
                if indexed:
                    self.assertEqual(connection.execute(f"SELECT count(*) FROM {table}_fts_keys").fetchone()[0], 0)
                    self.assertEqual(connection.execute(
                        f"SELECT count(*) FROM {table}_fts WHERE {table}_fts MATCH '旧库暗礁'"
                    ).fetchone()[0], 0)

    def test_migration_without_fts5_leaves_working_writes_and_literal_search(self):
        engine = make_engine(main.DATABASE)
        self.addCleanup(engine.dispose)

        @event.listens_for(engine, "before_cursor_execute")
        def no_fts(_connection, _cursor, statement, parameters, _context, _executemany):
            if "USING fts5(" in statement:
                raise OperationalError(statement, parameters, sqlite3.OperationalError("no such module: fts5"))

        config = Config(str(BACKEND_DIRECTORY / "alembic.ini"))
        with engine.begin() as connection:
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
        self.client = self.stack.enter_context(TestClient(main.app))
        self.create_story("无索引渡口")
        page = self.read("无索引渡口", mode="semantic")
        self.assertEqual((page["mode"], page["engine"], page["total"]), ("literal", "substring", 3))
        with main.database() as connection:
            indexes = connection.execute("SELECT name FROM sqlite_master WHERE name GLOB '*_fts*'").fetchall()
            self.assertEqual(indexes, [])
            connection.execute("UPDATE chapters SET content='渡口新址' WHERE content='无索引渡口'")
            connection.execute("DELETE FROM story_plot_nodes WHERE summary='无索引渡口'")
        remaining, = self.read("无索引渡口")["items"]
        self.assertEqual(remaining["type"], "plot_line")
        self.assertEqual(self.read("渡口新址", source="chapter")["total"], 1)

    def test_live_edits_deletes_and_restores_exclude_branches_archives_and_history(self):
        self.client = self.stack.enter_context(TestClient(main.app))
        chapter, node, line = self.create_story("海岬旧航标")
        self.assertEqual(self.read("海岬旧航标", category="pending")["total"], 3)
        target = {"kind": "chapter", "target_id": chapter["id"]}
        branch = self.post("/branches", {"name": "实验航路", "targets": [target]})
        self.client.put(self.base + "/branches/" + branch["id"], json={
            "revision": branch["revision"], "changes": [target | {"draft": "分支专属航标"}],
        }).raise_for_status()
        chapter_url = "/api/chapters/" + chapter["id"]
        node_url = "/api/plot-nodes/" + node["id"]
        line_url = "/api/plot-lines/" + line["id"]
        self.client.patch(chapter_url, json={
            "title": "潮落", "content": "海岬新航标", "status": "已完成", "revision": chapter["revision"],
            "summary": "存档专属备注",
        }).raise_for_status()
        updated_node = self.client.put(node_url, json={
            "title": "登岸", "summary": "海岬新航标", "status": "已完成", "revision": node["revision"],
        }).raise_for_status().json()
        updated_line = self.client.put(line_url, json={
            "name": "新归途", "description": "海岬新航标", "revision": line["revision"],
        }).raise_for_status().json()
        for query in ("分支专属航标", "实验航路", "存档专属备注", "海岬旧航标"):
            self.assertEqual(self.read(query)["total"], 0)
        current = self.read("海岬新航标", mode="hybrid")
        self.assertEqual((current["mode"], current["semantic_available"], current["total"]), ("literal", False, 3))
        self.assertEqual({hit["title"]: (hit["revision"], hit["category"]) for hit in current["items"]}, {
            "潮落": (2, "official"), "登岸": (2, "official"), "新归途": (2, "pending"),
        })
        self.assertEqual(self.read("海岬新航标", base="/api/novels/novel-sea")["total"], 0)
        impact = self.client.get(chapter_url + "/deletion-impact").raise_for_status().json()
        params = {key: impact[key] for key in ("revision", "structure_revision", "impact_token")}
        self.client.delete(chapter_url, params=params | {"confirmed": True}).raise_for_status()
        self.client.delete(node_url, params={"revision": updated_node["revision"]}).raise_for_status()
        self.client.delete(line_url, params={"revision": updated_line["revision"]}).raise_for_status()
        self.assertEqual(self.read("海岬新航标")["total"], 0)
        history = self.client.get(node_url + "/history").raise_for_status().json()
        self.client.post(node_url + "/history/" + history[0]["id"] + "/restore", json={}).raise_for_status()
        archive, = self.client.get(self.base + "/chapter-archives").raise_for_status().json()
        self.client.post("/api/chapter-archives/" + archive["id"] + "/restore", params={
            "confirmed": True, "structure_revision": impact["structure_revision"] + 1,
        }).raise_for_status()
        restored = self.read("海岬新航标", category="official")
        self.assertEqual({hit["id"] for hit in restored["items"]}, {chapter["id"], node["id"]})
        self.assertEqual(self.read("海岬旧航标")["total"], 0)

    def test_json_and_zip_restores_index_each_copy_under_its_new_ids(self):
        self.client = self.stack.enter_context(TestClient(main.app))
        self.create_story("备份港湾")
        original = self.read("备份港湾")
        used_ids = {hit["id"] for hit in original["items"]}
        for backup_format in ("json", "zip"):
            backup = self.client.get(self.base + "/backup", params={"format": backup_format}).raise_for_status()
            result = self.client.post("/api/backups/restore", content=backup.content,
                                      headers={"content-type": backup.headers["content-type"]}).raise_for_status()
            base = "/api/novels/" + result.json()["id"]
            copied = self.read("备份港湾", base=base)
            self.assertEqual((copied["total"], copied["engine"]), (3, original["engine"]))
            self.assertEqual({item["type"] for item in copied["items"]}, {"chapter", "plot_node", "plot_line"})
            copied_ids = {item["id"] for item in copied["items"]}
            self.assertTrue(used_ids.isdisjoint(copied_ids))
            used_ids.update(copied_ids)
            self.assertEqual(self.read("备份港湾"), original)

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
