import json
import sqlite3
import tempfile
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.api.volumes import volumes_router
from backend.app.api.writing import writing_router
from backend.app.core.database import BACKEND_DIRECTORY, database_connection
from backend.app.core.unit_of_work import UnitOfWork
from backend.app.repositories.writing import AuditRepository


def identifier(prefix):
    return f"{prefix}-{uuid.uuid4().hex}"


def now():
    return datetime.now(timezone.utc).isoformat()


def volume(title, *chapter_ids, **fields):
    return {"title": title, "summary": "", "chapter_ids": list(chapter_ids)} | fields


class VolumeTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "volumes.sqlite3"
        self.config = Config(str(BACKEND_DIRECTORY / "alembic.ini"))
        self.config.set_main_option("sqlalchemy.url", f"sqlite:///{self.path}")
        command.upgrade(self.config, "head")

        def work_factory():
            return UnitOfWork(self.path, now, identifier, len)

        app = FastAPI()
        app.include_router(writing_router(work_factory))
        app.include_router(volumes_router(work_factory))
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.novel = self.create_novel("潮汐")
        self.base = f"/api/novels/{self.novel['id']}"
        self.url = self.base + "/volumes"
        self.first = self.novel["last_chapter_id"]
        self.revision = self.novel["structure_revision"]

    def create_novel(self, title):
        return self.client.post("/api/novels", json={"title": title}).raise_for_status().json()

    def add_chapter(self, title):
        return self.client.post(self.base + "/chapters", json={
            "title": title, "content": f"  {title}的正文🌊\n下一行。  ",
        }).raise_for_status().json()["id"]

    def get(self):
        return self.client.get(self.url).raise_for_status().json()

    def save(self, revision, volumes, *, url=None):
        response = self.client.put(url or self.url, json={"structure_revision": revision, "volumes": volumes})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def events(self):
        with database_connection(self.path) as connection:
            return [dict(row) for row in connection.execute(
                "SELECT action, target_type, target_id, details FROM audit_events WHERE target_type='chapter_volumes'"
            )]

    def test_replace_reorder_and_clear_never_change_manuscript(self):
        second = self.add_chapter("离岸")
        third = self.add_chapter("归航")
        manuscript = self.client.get(self.base).raise_for_status().json()
        revision = manuscript["structure_revision"]
        initial = self.get()
        self.assertEqual(initial, {
            "novel_id": self.novel["id"], "structure_revision": revision, "volumes": [],
            "chapters": [{key: chapter[key] for key in ("id", "title", "position", "revision", "status")}
                         for chapter in manuscript["chapters"]],
        })
        summary = "  海图上的岛屿\r\n🧭  "
        saved = self.save(revision, [volume("  航路  ", third, self.first, summary=summary), volume("远海")])
        self.assertEqual(saved, self.get())
        self.assertEqual(saved["structure_revision"], revision + 1)
        self.assertEqual(saved["chapters"], initial["chapters"])
        route, sea = saved["volumes"]
        self.assertTrue(route["id"] and sea["id"])
        self.assertNotEqual(route["id"], sea["id"])
        self.assertEqual(route, volume(
            "航路", self.first, third, id=route["id"], novel_id=self.novel["id"], summary=summary,
        ))
        self.assertEqual(sea, volume("远海", id=sea["id"], novel_id=self.novel["id"]))
        event, = self.events()
        self.assertEqual(event["action"], "volumes.updated")
        self.assertEqual(event["target_id"], self.novel["id"])
        self.assertEqual(json.loads(event["details"]), {
            "novel_id": self.novel["id"], "structure_revision": revision + 1, "count": 2, "chapters": 2,
        })
        replaced = self.save(revision + 1, [
            volume("航路", third, second, id=sea["id"]), volume("远海", self.first, id=route["id"]), volume("后记"),
        ])
        self.assertEqual(replaced, self.get())
        self.assertEqual([item["id"] for item in replaced["volumes"][:2]], [sea["id"], route["id"]])
        self.assertEqual([item["chapter_ids"] for item in replaced["volumes"]], [[second, third], [self.first], []])
        self.assertEqual(self.save(revision + 2, []), initial | {"structure_revision": revision + 3})
        self.assertEqual(self.client.get(self.base).json()["chapters"], manuscript["chapters"])
        self.assertEqual(len(self.events()), 3)

    def test_chapter_reordering_and_removal_share_directory_revision(self):
        second = self.add_chapter("山海")
        revision = self.get()["structure_revision"]
        saved = self.save(revision, [volume("航路", self.first, second)])
        order = {"structure_revision": revision, "chapter_ids": [second, self.first]}
        order_url = self.base + "/chapters/order"
        self.assertEqual(self.client.put(order_url, json=order).status_code, 409)
        order["structure_revision"] = saved["structure_revision"]
        self.client.put(order_url, json=order).raise_for_status()
        stale = {"structure_revision": saved["structure_revision"], "volumes": []}
        self.assertEqual(self.client.put(self.url, json=stale).status_code, 409)
        current = self.get()
        self.assertEqual(current["structure_revision"], revision + 2)
        self.assertEqual(current["volumes"][0]["chapter_ids"], order["chapter_ids"])
        self.assertEqual([chapter["id"] for chapter in current["chapters"]], order["chapter_ids"])
        chapter_url = f"/api/chapters/{second}"
        impact = self.client.get(chapter_url + "/deletion-impact").raise_for_status().json()
        params = {key: impact[key] for key in ("revision", "structure_revision", "impact_token")}
        self.assertEqual(self.client.delete(chapter_url, params=params | {"confirmed": True}).status_code, 204)
        remaining = self.get()
        self.assertEqual(remaining["structure_revision"], revision + 3)
        self.assertEqual(remaining["volumes"], [saved["volumes"][0] | {"chapter_ids": [self.first]}])
        self.assertEqual([chapter["id"] for chapter in remaining["chapters"]], [self.first])
        self.assertEqual(len(self.events()), 1)
        self.assertEqual(impact["references"], [{
            "type": "chapter_volume", "label": "章节所属卷", "count": 1, "ids": [saved["volumes"][0]["id"]],
        }])
        archive = self.client.get(self.base + "/chapter-archives").raise_for_status().json()[0]
        restored = self.client.post(f"/api/chapter-archives/{archive['id']}/restore", params={
            "confirmed": True, "structure_revision": remaining["structure_revision"],
        }).raise_for_status().json()
        self.assertEqual(restored["restoration_warnings"], [])
        self.assertEqual(self.client.get(self.base).json()["chapter_volumes"], {self.first: "航路", second: "航路"})

    def test_restore_never_relinks_a_different_volume_with_the_same_name(self):
        self.add_chapter("后记")
        self.save(self.get()["structure_revision"], [volume("远海", self.first)])
        url = f"/api/chapters/{self.first}"
        impact = self.client.get(url + "/deletion-impact").raise_for_status().json()
        params = {key: impact[key] for key in ("revision", "structure_revision", "impact_token")}
        self.client.delete(url, params=params | {"confirmed": True}).raise_for_status()
        new = self.save(self.get()["structure_revision"], [volume("远海")])
        archive = self.client.get(self.base + "/chapter-archives").raise_for_status().json()[0]
        result = self.client.post(f"/api/chapter-archives/{archive['id']}/restore", params={
            "confirmed": True, "structure_revision": new["structure_revision"],
        }).raise_for_status().json()
        self.assertIn("暂未分卷", result["restoration_warnings"][0])
        self.assertEqual(self.get()["volumes"][0]["chapter_ids"], [])

    def test_isolation_missing_resources_and_novel_cascade(self):
        other = self.create_novel("雪山")
        other_url = f"/api/novels/{other['id']}/volumes"
        theirs = self.save(other["structure_revision"], [volume("同名卷", other["last_chapter_id"])], url=other_url)
        ours = self.save(self.revision, [volume("同名卷", self.first)])
        for invalid in (volume("甲", other["last_chapter_id"]), volume("乙", id=theirs["volumes"][0]["id"]),
                        volume("丙", "missing"), volume("丁", id="missing")):
            with self.subTest(title=invalid["title"]):
                payload = {"structure_revision": ours["structure_revision"], "volumes": [volume("前卷"), invalid]}
                self.assertEqual(self.client.put(self.url, json=payload).status_code, 422)
        self.assertEqual(self.get(), ours)
        self.assertEqual(len(self.events()), 2)
        self.assertEqual(self.client.delete(self.base).status_code, 204)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(self.client.put(self.url, json={"structure_revision": 1, "volumes": []}).status_code, 404)
        self.assertEqual(self.client.get(other_url).json(), theirs)
        with database_connection(self.path) as connection:
            for table in ("chapter_volumes", "volume_chapters"):
                rows = connection.execute(f"SELECT novel_id FROM {table}").fetchall()
                self.assertEqual([row[0] for row in rows], [other["id"]])
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_invalid_payloads_preserve_structure_and_audit(self):
        saved = self.save(self.revision, [volume("初卷", self.first)])
        existing = saved["volumes"][0]["id"]
        invalid_lists = [
            [volume("")], [volume(" \t\u3000")], [volume("字" * 101)], [volume("卷\0名")],
            [volume("甲", summary="字" * 4001)], [volume("甲", summary="\0")],
            [volume("甲"), volume(" 甲 ")], [volume("甲", id=existing), volume("乙", id=existing)],
            [volume("甲", self.first, self.first)], [volume("甲", self.first), volume("乙", self.first)],
            [volume("甲", " ")], [volume("甲", id=None)], [volume("甲", novel_id="override")],
            [volume(str(index)) for index in range(501)],
        ]
        valid = {"structure_revision": saved["structure_revision"], "volumes": []}
        changes = [{"volumes": items} for items in invalid_lists]
        changes.extend([{"structure_revision": True}, {"structure_revision": 0}, {"chapters": []}])
        for index, change in enumerate(changes):
            with self.subTest(index=index):
                self.assertEqual(self.client.put(self.url, json=valid | change).status_code, 422)
        self.assertEqual(self.get(), saved)
        self.assertEqual(len(self.events()), 1)

    def test_inclusive_limits_and_unicode_codepoints(self):
        items = [volume("🌊" * 100, self.first, summary="🧭" * 4000)]
        items.extend(volume(f"卷{index}") for index in range(1, 500))
        saved = self.save(self.revision, items)
        self.assertEqual(saved, self.get())
        self.assertEqual(len({item["id"] for item in saved["volumes"]}), 500)
        self.assertEqual([{key: item[key] for key in ("title", "summary", "chapter_ids")}
                          for item in saved["volumes"]], items)

    def test_audit_failure_rolls_back_full_replacement(self):
        saved = self.save(self.revision, [volume("原卷", self.first)])
        with patch.object(AuditRepository, "record", side_effect=RuntimeError("audit unavailable")):
            with self.assertRaisesRegex(RuntimeError, "audit unavailable"):
                self.save(saved["structure_revision"], [volume("新卷"), volume("终卷", self.first)])
        self.assertEqual(self.get(), saved)
        self.assertEqual(len(self.events()), 1)

    def test_concurrent_replacements_have_exactly_one_winner(self):
        barrier = Barrier(2)

        def replace(title):
            payload = {"structure_revision": self.revision, "volumes": [volume(title, self.first)]}
            barrier.wait(timeout=5)
            return self.client.put(self.url, json=payload)

        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(replace, ("东风", "西风")))
        self.assertEqual(sorted(response.status_code for response in responses), [200, 409])
        winner = next(response.json() for response in responses if response.status_code == 200)
        self.assertEqual(self.get(), winner)
        self.assertEqual(winner["structure_revision"], self.revision + 1)
        self.assertEqual(len(self.events()), 1)

    def test_database_enforces_matching_owners_and_unique_membership(self):
        other = self.create_novel("雪山")
        saved = self.save(self.revision, [volume("原卷", self.first), volume("空卷")])
        empty = saved["volumes"][1]["id"]
        with database_connection(self.path) as connection:
            for chapter_id, novel_id in ((other["last_chapter_id"], self.novel["id"]),
                                         (other["last_chapter_id"], other["id"]), (self.first, self.novel["id"])):
                with self.subTest(chapter=chapter_id, novel=novel_id), self.assertRaises(sqlite3.IntegrityError):
                    connection.execute("INSERT INTO volume_chapters(chapter_id,volume_id,novel_id) VALUES (?,?,?)",
                                       (chapter_id, empty, novel_id))
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.assertEqual(self.get(), saved)

    def test_upgrade_preserves_existing_chapters_without_assigning_a_volume(self):
        legacy = self.path.with_name("legacy.sqlite3")
        self.config.set_main_option("sqlalchemy.url", f"sqlite:///{legacy}")
        command.upgrade(self.config, "0037_decision_log")
        with database_connection(legacy) as connection:
            connection.execute("""
                INSERT INTO novels(id,title,genre,cover,target,structure_revision,created_at,updated_at)
                VALUES ('book','旧稿','幻想','moon',80000,17,'created','updated')
            """)
            connection.execute("""
                INSERT INTO chapters(id,novel_id,title,content,position,revision,created_at,updated_at)
                VALUES ('chapter','book','第一章',?,0,9,'created','updated')
            """, ("  🌊旧稿\r\n保留换行  ",))
            before = dict(connection.execute("SELECT * FROM chapters").fetchone())
        command.upgrade(self.config, "0038_chapter_volumes")
        with database_connection(legacy) as connection:
            self.assertEqual([dict(row) for row in connection.execute("SELECT * FROM chapters")], [before])
            self.assertEqual(connection.execute("SELECT structure_revision FROM novels").fetchone()[0], 17)
            self.assertEqual(connection.execute("SELECT * FROM chapter_volumes").fetchall(), [])
            self.assertEqual(connection.execute("SELECT * FROM volume_chapters").fetchall(), [])
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_migration_reentry_preserves_volumes_and_recreates_index(self):
        saved = self.save(self.revision, [volume("原卷", self.first, summary="原摘要")])
        with database_connection(self.path) as connection:
            connection.execute("DROP INDEX ix_volume_chapters_novel_volume")
            connection.execute("UPDATE alembic_version SET version_num='0037_decision_log'")
        command.upgrade(self.config, "0038_chapter_volumes")
        self.assertEqual(self.get(), saved)
        with database_connection(self.path) as connection:
            self.assertEqual(connection.execute("SELECT version_num FROM alembic_version").fetchone()[0],
                             "0038_chapter_volumes")
            indexes = connection.execute("PRAGMA index_list('volume_chapters')")
            self.assertIn("ix_volume_chapters_novel_volume", {row["name"] for row in indexes})
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
            self.assertEqual(connection.execute("PRAGMA integrity_check").fetchone()[0], "ok")
