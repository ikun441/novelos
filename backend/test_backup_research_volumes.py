import copy
import io
import json
import shutil
import sqlite3
import tempfile
import unittest
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.api.backups import backups_router
from backend.app.api.plot import plot_router
from backend.app.api.research import research_router
from backend.app.api.volumes import volumes_router
from backend.app.api.writing import writing_router
from backend.app.core.database import database_connection, upgrade_database
from backend.app.core.errors import install_error_handlers
from backend.app.core.unit_of_work import UnitOfWork
from backend.app.services.backups import build_archive, restore_backup


def identifier(prefix):
    return f"{prefix}-{uuid.uuid4().hex}"


def now():
    return datetime.now(timezone.utc).isoformat()


class BackupResearchVolumeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.template = Path(directory.name) / "template.sqlite3"
        upgrade_database(cls.template)

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "backup.sqlite3"
        shutil.copyfile(self.template, self.path)

        def work_factory():
            return UnitOfWork(self.path, now, identifier, len)

        app = FastAPI()
        app.include_router(backups_router(lambda: database_connection(self.path)))
        for router in (writing_router, volumes_router, research_router, plot_router):
            app.include_router(router(work_factory))
        install_error_handlers(app)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.novel = self.create("/api/novels", title="雾港")
        self.base = f"/api/novels/{self.novel['id']}"
        self.chapter = self.novel["last_chapter_id"]

    def create(self, url, **fields):
        return self.client.post(url, json=fields).raise_for_status().json()

    def read(self, url, **params):
        return self.client.get(url, params=params).raise_for_status().json()

    def cite(self, document, quote, kind=None, target=None):
        start = document["content"].index(quote)
        return self.create(
            f"{self.base}/research/{document['id']}/citations", revision=document["revision"],
            start=start, end=start + len(quote), quote=quote, note="摘录：" + quote,
            target_type=kind, target_id=target,
        )

    def populate(self):
        self.create(self.base + "/chapters", title="未分卷")
        third = self.create(self.base + "/chapters", title="潮汐", content="不改变章节顺序")
        self.client.put(self.base + "/volumes", json={
            "structure_revision": self.read(self.base + "/volumes")["structure_revision"],
            "volumes": [
                {"title": "航路", "summary": "  雾中出航\r\n🌙  ", "chapter_ids": [third["id"], self.chapter]},
                {"title": "空卷", "chapter_ids": []},
            ],
        }).raise_for_status()
        entity = self.create(self.base + "/entities", name="灯塔", kind="地点", content="北港入口")
        node = self.create(self.base + "/plot-nodes", title="转向", kind="转折")
        fields = {
            "title": "港口档案", "source": "航海口述史", "category": "访谈", "status": "pending",
            "tags": ["航海", '海"图\\集'], "content": "  🌊夜航\r\n守灯人点亮🧭信号灯。\n风向突变。旧记录已移除。  ",
        }
        document = self.create(self.base + "/research", **fields, format="pdf")
        document = self.cite(document, "🌊夜航", "chapter", self.chapter)
        document = self.cite(document, "守灯人", "entity", entity["id"])
        document = self.cite(document, "点亮🧭信号灯", "plot_node", node["id"])
        document = self.cite(document, "风向突变")
        document = self.cite(document, "旧记录已移除")
        fields["content"] = fields["content"].split("旧记录")[0]
        return self.client.put(f"{self.base}/research/{document['id']}", json={
            **fields, "revision": document["revision"],
        }).raise_for_status().json()

    def assert_counts(self, data, expected):
        self.assertEqual(tuple(data[key] for key in ("volumes", "research_documents", "research_citations")), expected)

    def archive_volume_chapter(self):
        chapter = self.create(self.base + "/chapters", title="已归卷的旧章")
        self.client.put(self.base + "/volumes", json={
            "structure_revision": self.read(self.base + "/volumes")["structure_revision"],
            "volumes": [{"title": "航路", "chapter_ids": [chapter["id"]]}],
        }).raise_for_status()
        chapter_url = f"/api/chapters/{chapter['id']}"
        impact = self.read(chapter_url + "/deletion-impact")
        params = {key: impact[key] for key in ("revision", "structure_revision", "impact_token")}
        self.client.delete(chapter_url, params=params | {"confirmed": True}).raise_for_status()
        return self.read(self.base + "/backup")

    def assert_invalid(self, package, *, archive=False):
        options = {"json": package}
        if archive:
            options = {"content": build_archive(package), "headers": {"content-type": "application/zip"}}
        for action in ("preview", "restore"):
            response = self.client.post("/api/backups/" + action, **options)
            self.assertEqual(response.status_code, 422, response.text)
            self.assertNotIn("旧记录已移除", response.text)

    def test_json_and_zip_copy_volumes_text_citations_and_search(self):
        source = self.populate()
        other = self.create("/api/novels", title="其他作品")
        other_url = f"/api/novels/{other['id']}"
        self.create(other_url + "/research", title="其他作品资料", content="他书独有正文")
        self.client.put(other_url + "/volumes", json={
            "structure_revision": other["structure_revision"],
            "volumes": [{"title": "其他作品分卷", "chapter_ids": [other["last_chapter_id"]]}],
        }).raise_for_status()
        original = self.read(self.base + "/backup")
        self.assertEqual(original["version"], 30)
        self.assertEqual(original["volumes"], self.read(self.base + "/volumes")["volumes"])
        self.assertNotIn("其他作品", json.dumps(original, ensure_ascii=False))
        self.assertEqual(original["research_documents"], [{key: value for key, value in source.items() if key != "citations"}])
        self.assertEqual([item["stale"] for item in original["research_citations"]], [False] * 4 + [True])
        for backup_format in ("json", "zip"):
            with self.subTest(backup_format=backup_format):
                options = {"json": original}
                if backup_format == "zip":
                    raw = self.client.get(self.base + "/backup?format=zip").raise_for_status().content
                    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                        manifest = json.loads(archive.read("manifest.json"))
                        self.assertEqual(manifest["project_version"], 30)
                        self.assertEqual(len(archive.namelist()), 5)
                        self.assertTrue(all(name in ("manifest.json", "project.json") or name.startswith("chapters/")
                                            for name in archive.namelist()))
                        self.assertEqual(json.loads(archive.read("project.json"))["research_documents"],
                                         original["research_documents"])
                    options = {"content": raw, "headers": {"content-type": "application/zip"}}
                preview = self.client.post("/api/backups/preview", **options).raise_for_status().json()
                self.assert_counts(preview, (2, 1, 5))
                restored = self.client.post("/api/backups/restore", **options).raise_for_status().json()
                base = f"/api/novels/{restored['id']}"
                result = self.read(base + "/backup")
                for field in ("volumes", "research_documents", "research_citations", "chapters", "entities", "plot_nodes"):
                    self.assertTrue({item["id"] for item in original[field]}.isdisjoint(item["id"] for item in result[field]))
                    self.assertTrue(all(item["novel_id"] == restored["id"] for item in result[field]))
                directory = self.read(base + "/volumes")
                first, middle, last = directory["chapters"]
                self.assertEqual((middle["title"], last["title"]), ("未分卷", "潮汐"))
                self.assertEqual([(item["title"], item["summary"], item["chapter_ids"]) for item in directory["volumes"]], [
                    ("航路", "  雾中出航\r\n🌙  ", [first["id"], last["id"]]), ("空卷", "", []),
                ])
                document, = result["research_documents"]
                self.assertEqual(document, original["research_documents"][0] | {"novel_id": restored["id"], "id": document["id"]})
                self.assertTrue(all(item["document_id"] == document["id"] for item in result["research_citations"]))
                detail = self.read(f"{base}/research/{document['id']}")
                targets = {"chapter": first["id"], "entity": result["entities"][0]["id"],
                           "plot_node": result["plot_nodes"][0]["id"], None: None}
                for before, after in zip(source["citations"], detail["citations"], strict=True):
                    self.assertEqual(after, before | {"id": after["id"], "target_id": targets[before["target_type"]]})
                with database_connection(self.path) as connection:
                    indexed = connection.execute("SELECT 1 FROM sqlite_master WHERE name='research_documents_fts'").fetchone()
                    details = connection.execute(
                        "SELECT details FROM audit_events WHERE action='backup.restored' AND target_id=?", (restored["id"],),
                    ).fetchone()[0]
                    self.assert_counts(json.loads(details), (2, 1, 5))
                    self.assertNotIn("守灯人", details)
                    self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
                for query in ("点亮🧭信号灯", '海"图\\集', "夜航"):
                    matches = self.read(base + "/research", q=query, tag="航海", category="访谈", status="pending")
                    self.assertEqual(matches["engine"], "fts5" if indexed and len(query) >= 3 else "substring")
                    self.assertEqual([item["id"] for item in matches["items"]], [document["id"]])
                self.assertEqual(self.read(base + "/research", q="旧记录已移除")["total"], 0)
                self.assertEqual(self.read(base + "/research", q="他书独有正文")["total"], 0)
        self.assertEqual(self.read(f"{self.base}/research/{source['id']}"), source)

    def test_deleted_targets_are_remapped_and_only_local_history_can_reconnect(self):
        chapter = self.create(self.base + "/chapters", title="旧章")
        entity = self.create(self.base + "/entities", name="旧设定", content="档案")
        node = self.create(self.base + "/plot-nodes", title="旧节点")
        document = self.create(self.base + "/research", title="考据", content="章节、设定、再引、节点")
        document = self.cite(document, "章节", "chapter", chapter["id"])
        document = self.cite(document, "设定", "entity", entity["id"])
        document = self.cite(document, "再引", "entity", entity["id"])
        self.cite(document, "节点", "plot_node", node["id"])
        chapter_url = f"/api/chapters/{chapter['id']}"
        impact = self.read(chapter_url + "/deletion-impact")
        self.client.delete(chapter_url, params={
            "revision": impact["revision"], "structure_revision": impact["structure_revision"],
            "impact_token": impact["impact_token"], "confirmed": True,
        }).raise_for_status()
        self.client.delete(f"/api/entities/{entity['id']}").raise_for_status()
        self.client.delete(f"/api/plot-nodes/{node['id']}", params={"revision": node["revision"]}).raise_for_status()
        package = self.read(self.base + "/backup")
        self.assertTrue(all(item["stale"] for item in package["research_citations"]))
        self.assertNotIn(entity["id"], json.dumps(package))
        targets = set()
        for _ in range(2):
            restored = self.create("/api/backups/restore", **package)
            base = f"/api/novels/{restored['id']}"
            result = self.read(base + "/backup")
            url = f"{base}/research/{result['research_documents'][0]['id']}"
            citations = self.read(url)["citations"]
            self.assertTrue(all(item["stale"] and item["target_title"] is None for item in citations))
            archive, = result["chapter_archives"]
            history, = result["plot_node_versions"]
            self.assertEqual(citations[0]["target_id"], archive["original_chapter_id"])
            self.assertEqual(citations[1]["target_id"], citations[2]["target_id"])
            self.assertEqual(citations[3]["target_id"], history["node_id"])
            current = {item["target_id"] for item in citations}
            self.assertEqual(len(current), 3)
            self.assertTrue(current.isdisjoint(targets | {chapter["id"], entity["id"], node["id"]}))
            targets.update(current)
            self.client.post(f"/api/chapter-archives/{archive['id']}/restore", params={
                "confirmed": True, "structure_revision": self.read(base)["structure_revision"],
            }).raise_for_status()
            self.create(f"/api/plot-nodes/{history['node_id']}/history/{history['id']}/restore")
            recovered = self.read(url)["citations"]
            self.assertEqual([item["stale"] for item in recovered], [False, True, True, False])
            self.assertEqual([item["target_title"] for item in recovered], ["旧章", None, None, "旧节点"])
        self.assertTrue(all(item["stale"] for item in self.read(self.base + "/backup")["research_citations"]))

    def test_citation_and_plot_history_share_the_same_deleted_entity(self):
        place = self.create(self.base + "/entities", name="灯塔", kind="地点", content="港口")
        node = self.create(self.base + "/plot-nodes", title="旧航道", references=[{
            "target_type": "entity", "target_id": place["id"], "relation": "途经",
        }])
        document = self.create(self.base + "/research", title="航记", content="旧灯塔")
        self.cite(document, "灯塔", "entity", place["id"])
        self.client.delete(f"/api/plot-nodes/{node['id']}", params={"revision": node["revision"]}).raise_for_status()
        self.client.delete(f"/api/entities/{place['id']}").raise_for_status()
        restored = self.create("/api/backups/restore", **self.read(self.base + "/backup"))
        base = f"/api/novels/{restored['id']}"
        result = self.read(base + "/backup")
        reference, = json.loads(result["plot_node_versions"][0]["snapshot_json"])["references"]
        citation, = self.read(f"{base}/research/{result['research_documents'][0]['id']}")["citations"]
        self.assertEqual(citation["target_id"], reference["target_id"])
        self.assertNotEqual(citation["target_id"], place["id"])
        self.assertTrue(citation["stale"])
        self.assertEqual(result["entities"], [])

    def test_archived_chapter_rejoins_only_the_remapped_volume(self):
        package = self.archive_volume_chapter()
        original, = package["volumes"]
        group, = package["chapter_archives"][0]["archive"]["references"]["summary"]
        self.assertEqual(group, {"type": "chapter_volume", "label": "章节所属卷", "count": 1, "ids": [original["id"]]})
        restored = self.create("/api/backups/restore", **package)
        base = f"/api/novels/{restored['id']}"
        result = self.read(base + "/backup")
        volume, = result["volumes"]
        archive, = result["chapter_archives"]
        self.assertNotEqual(volume["id"], original["id"])
        self.assertEqual(archive["archive"]["references"]["summary"], [group | {"ids": [volume["id"]]}])
        recovered = self.client.post(f"/api/chapter-archives/{archive['id']}/restore", params={
            "confirmed": True, "structure_revision": self.read(base)["structure_revision"],
        }).raise_for_status().json()
        self.assertEqual(recovered["restoration_warnings"], [])
        self.assertEqual(self.read(base + "/volumes")["volumes"], [volume | {"chapter_ids": [archive["original_chapter_id"]]}])
        self.assertEqual(self.read(self.base + "/volumes")["volumes"], [original])

    def test_archived_chapter_never_rejoins_a_replacement_volume_in_a_copy(self):
        original = self.archive_volume_chapter()["volumes"][0]
        self.client.put(self.base + "/volumes", json={
            "structure_revision": self.read(self.base + "/volumes")["structure_revision"],
            "volumes": [{"title": original["title"], "chapter_ids": []}],
        }).raise_for_status()
        package = self.read(self.base + "/backup")
        self.assertNotIn(original["id"], json.dumps(package))
        restored = self.create("/api/backups/restore", **package)
        base = f"/api/novels/{restored['id']}"
        archive, = self.read(base + "/backup")["chapter_archives"]
        recovered = self.client.post(f"/api/chapter-archives/{archive['id']}/restore", params={
            "confirmed": True, "structure_revision": self.read(base)["structure_revision"],
        }).raise_for_status().json()
        self.assertIn("暂未分卷", recovered["restoration_warnings"][0])
        self.assertEqual(self.read(base + "/volumes")["volumes"][0]["chapter_ids"], [])

    def test_invalid_archived_volume_references_are_rejected(self):
        package = self.archive_volume_chapter()
        volume_id = package["volumes"][0]["id"]
        archive, = package["chapter_archives"]
        references = archive["archive"]["references"]
        group, = references["summary"]
        other = self.create("/api/novels", title="他书")
        foreign = self.client.put(f"/api/novels/{other['id']}/volumes", json={
            "structure_revision": other["structure_revision"], "volumes": [{"title": "他书卷", "chapter_ids": []}],
        }).raise_for_status().json()["volumes"][0]["id"]
        self.assert_invalid(package | {"version": 21, "volumes": []})
        for ids in (None, volume_id, [], [None], [1], [""], [" "], ["\x00"], ["v" * 121], [volume_id] * 2,
                    [volume_id, foreign], [foreign], [self.chapter], [archive["original_chapter_id"]], ["unknown"]):
            with self.subTest(ids=ids):
                references["summary"] = [group | {"ids": ids}]
                self.assert_invalid(package)
        for count in (True, 1.0, 0, 2, "1", None):
            with self.subTest(count=count):
                references["summary"] = [group | {"count": count}]
                self.assert_invalid(package)
        references["summary"] = [group, group]
        self.assert_invalid(package, archive=True)
        references["summary"] = [group | {"ids": [foreign]}]
        with database_connection(self.path) as connection:
            connection.execute("UPDATE chapter_deletion_archives SET archive_json=? WHERE id=?",
                               (json.dumps(archive["archive"]), archive["id"]))
        self.assertEqual(self.client.get(self.base + "/backup").status_code, 409)

    def test_invalid_references_ranges_status_and_raw_files_never_restore(self):
        self.populate()
        package = self.read(self.base + "/backup")
        other = self.create("/api/novels", title="另一部作品")
        foreign = other["last_chapter_id"]
        for group, index, edits in (
            ("volumes", 0, {"novel_id": other["id"]}), ("volumes", 0, {"chapter_ids": [foreign]}),
            ("volumes", 1, {"chapter_ids": [self.chapter]}), ("volumes", 0, {"chapter_ids": [self.chapter] * 2}),
            ("volumes", 1, {"title": " 航路 "}), ("volumes", 0, {"title": " "}),
            ("volumes", 0, {"id": package["research_documents"][0]["id"]}),
            ("research_documents", 0, {"novel_id": other["id"]}), ("research_documents", 0, {"rowid": 10}),
            ("research_documents", 0, {"data_base64": "unwanted"}), ("research_documents", 0, {"tags": [" "]}),
            ("research_documents", 0, {"format": "binary"}), ("research_documents", 0, {"content": " "}),
            ("research_documents", 0, {"status": "canon"}), ("research_documents", 0, {"revision": True}),
            ("research_citations", 0, {"id": self.chapter}), ("research_citations", 0, {"novel_id": other["id"]}),
            ("research_citations", 0, {"document_id": "another-document"}),
            ("research_citations", 0, {"target_id": foreign}), ("research_citations", 0, {"target_type": "entity"}),
            ("research_citations", 0, {"target_id": foreign, "stale": True}),
            ("research_citations", 0, {"target_type": "note"}), ("research_citations", 0, {"target_type": None}),
            ("research_citations", 0, {"source_revision": 8}), ("research_citations", 0, {"start": -1}),
            ("research_citations", 0, {"end": 10}), ("research_citations", 0, {"quote": "不匹配"}),
            ("research_citations", 0, {"stale": True}), ("research_citations", 4, {"stale": False}),
            ("research_citations", 4, {"source_revision": 6}), ("research_citations", 4, {"end": 200_001}),
        ):
            with self.subTest(group=group, edits=edits):
                invalid = copy.deepcopy(package)
                invalid[group][index].update(edits)
                self.assert_invalid(invalid)
        for field in ("volumes", "research_documents", "research_citations"):
            self.assert_invalid(package | {field: package[field] * 2})
            self.assert_invalid({key: value for key, value in package.items() if key != field})
        self.assert_invalid(package | {"version": 21}, archive=True)
        with database_connection(self.path) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM novels").fetchone()[0], 2)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM research_documents").fetchone()[0], 1)

    def test_export_refuses_foreign_targets_and_malformed_tags(self):
        self.populate()
        other = self.create("/api/novels", title="他书")
        with database_connection(self.path) as connection:
            connection.execute("UPDATE research_citations SET target_id=? WHERE target_type='chapter'", (other["last_chapter_id"],))
        self.assertEqual(self.client.get(self.base + "/backup").status_code, 409)
        with database_connection(self.path) as connection:
            connection.execute("UPDATE research_citations SET target_id=? WHERE target_type='chapter'", (self.chapter,))
            connection.execute("UPDATE research_documents SET tags_json='not json'")
        self.assertEqual(self.client.get(self.base + "/backup").status_code, 409)

    def test_all_legacy_versions_and_version_gates(self):
        package = self.read(self.base + "/backup")
        legacy = {key: package[key] for key in ("format", "exported_at", "novel", "chapters", "snapshots", "entities", "notes")}
        for version in range(1, 23):
            with self.subTest(version=version):
                payload = (legacy if version % 2 else package) | {"version": version}
                preview = self.create("/api/backups/preview", **payload)
                self.assert_counts(preview, (0, 0, 0))
                self.assertEqual((preview["story_branches"], preview["story_branch_versions"]), (0, 0))
                restored = self.create("/api/backups/restore", **payload)
                result = self.read(f"/api/novels/{restored['id']}/backup")
                for field in ("volumes", "research_documents", "research_citations", "story_branches", "story_branch_versions"):
                    self.assertEqual(result[field], [])
        self.populate()
        populated = self.read(self.base + "/backup")
        for field in ("volumes", "research_documents", "research_citations"):
            self.assert_invalid(legacy | {"version": 21, field: populated[field]})
        for version in (True, 22.0, "22", 23.0, "23", 24.0, "24", 25.0, "25", 26.0, "26", 27.0, "27", package["version"] + 1):
            self.assert_invalid(package | {"version": version})

    def test_v22_json_and_zip_restore_research_and_volumes_without_branch_fields(self):
        source = self.populate()
        legacy = self.read(self.base + "/backup")
        legacy["version"] = 22
        del legacy["story_branches"], legacy["story_branch_versions"]
        for field in ("volumes", "research_documents", "research_citations"):
            self.assert_invalid({key: value for key, value in legacy.items() if key != field})
        for options in ({"json": legacy}, {"content": build_archive(legacy), "headers": {"content-type": "application/zip"}}):
            with self.subTest(archive="content" in options):
                preview = self.client.post("/api/backups/preview", **options).raise_for_status().json()
                self.assertEqual(preview["version"], 22)
                self.assert_counts(preview, (2, 1, 5))
                self.assertEqual((preview["story_branches"], preview["story_branch_versions"]), (0, 0))
                restored = self.client.post("/api/backups/restore", **options).raise_for_status().json()
                result = self.read(f"/api/novels/{restored['id']}/backup")
                self.assertEqual(result["version"], 30)
                self.assertEqual((result["story_branches"], result["story_branch_versions"]), ([], []))
                self.assertEqual([item["title"] for item in result["volumes"]], ["航路", "空卷"])
                self.assertEqual(result["research_documents"][0]["content"], source["content"])
                self.assertEqual([item["stale"] for item in result["research_citations"]], [False] * 4 + [True])

    def test_markdown_and_txt_import_empty_research_and_volumes(self):
        for media_type, body in (("text/markdown", "# 新书\n\n## 上篇\n正文"), ("text/plain", "《新书》\n【第1章：上篇】\n正文")):
            options = {"content": body.encode(), "headers": {"content-type": media_type}}
            preview = self.client.post("/api/backups/preview", **options).raise_for_status().json()
            self.assert_counts(preview, (0, 0, 0))
            self.assertEqual((preview["version"], preview["title"], preview["chapters"]), (30, "新书", 1))
            self.assertEqual(preview["plot_line_versions"], 0)
            self.assertEqual((preview["story_branches"], preview["story_branch_versions"]), (0, 0))
            restored = self.client.post("/api/backups/restore", **options).raise_for_status().json()
            chapter, = self.read(f"/api/novels/{restored['id']}")["chapters"]
            self.assertEqual((chapter["title"], chapter["content"]), ("上篇", "正文"))
            result = self.read(f"/api/novels/{restored['id']}/backup")
            self.assertEqual((result["story_branches"], result["story_branch_versions"]), ([], []))
            self.assertEqual(result["plot_line_versions"], [])

    def test_legacy_entity_fields_and_snapshot_versions(self):
        self.create(self.base + "/entities", name="旧港", kind="地点", content="故地")
        package = self.read(self.base + "/backup")
        legacy = {key: package[key] for key in ("format", "exported_at", "novel", "chapters", "snapshots", "notes")}
        entity = {key: package["entities"][0][key] for key in ("id", "novel_id", "name", "kind", "content", "created_at")}
        first = legacy | {"version": 1, "entities": [entity]}
        self.create("/api/backups/restore", **first)
        self.create("/api/backups/restore", **(first | {"entities": [entity | {"relationships": []}]}))
        for version, field in ((2, "jung"), (3, "ocean"), (10, "rule_revision")):
            snapshot = entity | {"revision": 1}
            history = {"id": "old-version", "entity_id": entity["id"], "snapshot": snapshot, "revision": 1, "created_at": now()}
            payload = legacy | {"version": version, "entities": [snapshot], "entity_versions": [history]}
            self.create("/api/backups/restore", **payload)
            history["snapshot"][field] = None
            self.create("/api/backups/restore", **payload)

    def test_highly_compressible_text_roundtrips_without_relaxing_zip_limits(self):
        content = "海图" * 100_000
        self.create(self.base + "/research", title="图录", content=content, format="txt")
        raw = self.client.get(self.base + "/backup?format=zip").raise_for_status().content
        headers = {"content-type": "application/zip"}
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            self.assertEqual(archive.getinfo("project.json").compress_type, zipfile.ZIP_STORED)
            compressed = io.BytesIO()
            with zipfile.ZipFile(compressed, "w", compression=zipfile.ZIP_DEFLATED) as invalid:
                for name in archive.namelist():
                    invalid.writestr(name, archive.read(name))
        rejected = self.client.post("/api/backups/preview", content=compressed.getvalue(), headers=headers)
        self.assertEqual(rejected.status_code, 422)
        restored = self.client.post("/api/backups/restore", content=raw, headers=headers).raise_for_status().json()
        document, = self.read(f"/api/novels/{restored['id']}/backup")["research_documents"]
        self.assertEqual(document["content"], content)

    def test_restore_search_without_trigram(self):
        self.populate()
        package = self.read(self.base + "/backup")
        with database_connection(self.path) as connection:
            for name in ("insert", "update", "delete"):
                connection.execute(f"DROP TRIGGER IF EXISTS research_documents_fts_{name}")
            connection.execute("DROP TABLE IF EXISTS research_documents_fts")
        restored = self.create("/api/backups/restore", **package)
        base = f"/api/novels/{restored['id']}"
        for query in ("点亮🧭信号灯", '海"图\\集'):
            matches = self.read(base + "/research", q=query)
            self.assertEqual((matches["engine"], matches["total"]), ("substring", 1))
            self.assertEqual(matches["items"][0]["novel_id"], restored["id"])

    def test_v22_requires_migration_but_v21_can_still_restore(self):
        package = self.read(self.base + "/backup")
        with database_connection(self.path) as connection:
            connection.execute("DROP TABLE volume_chapters")
        self.assertEqual(self.client.get(self.base + "/backup").status_code, 503)
        self.assertEqual(self.client.post("/api/backups/restore", json=package).status_code, 503)
        del package["story_branches"], package["story_branch_versions"]
        package["version"] = 22
        self.assertEqual(self.client.post("/api/backups/restore", json=package).status_code, 503)
        for field in ("volumes", "research_documents", "research_citations"):
            del package[field]
        self.create("/api/backups/restore", **(package | {"version": 21}))

    def test_audit_failure_rolls_back_volumes_citations_and_search_index(self):
        self.populate()
        package = self.read(self.base + "/backup")
        with database_connection(self.path) as connection:
            connection.execute(
                "CREATE TRIGGER reject_restore BEFORE INSERT ON audit_events WHEN NEW.action='backup.restored' "
                "BEGIN SELECT RAISE(ABORT, 'abort'); END"
            )
            with self.assertRaises(sqlite3.IntegrityError):
                restore_backup(connection, package)
            for table, expected in (("novels", 1), ("chapter_volumes", 2), ("volume_chapters", 2),
                                    ("research_documents", 1), ("research_citations", 5)):
                self.assertEqual(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], expected)
            if connection.execute("SELECT 1 FROM sqlite_master WHERE name='research_documents_fts'").fetchone():
                self.assertEqual(connection.execute(
                    "SELECT COUNT(*) FROM research_documents_fts WHERE research_documents_fts MATCH ?", ("守灯人",),
                ).fetchone()[0], 1)
