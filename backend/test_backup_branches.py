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
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.api.backups import backups_router
from backend.app.api.branches import branches_router
from backend.app.api.plot import plot_router
from backend.app.api.research import research_router
from backend.app.api.writing import writing_router
from backend.app.core.database import database_connection, upgrade_database
from backend.app.core.errors import install_error_handlers
from backend.app.core.unit_of_work import UnitOfWork
from backend.app.models import AgentProfile, AnalysisReport, Run, Setting
from backend.app.services.backups import build_archive, restore_backup


BRANCH_FIELDS = ("story_branches", "story_branch_versions")
DRAFT = "  仅分支可见🌊\r\n船没有返航。  \n"
ZIP_HEADERS = {"content-type": "application/zip"}


def now():
    return datetime.now(timezone.utc).isoformat()


def identifier(prefix):
    return f"{prefix}-{uuid.uuid4().hex}"


def ref(kind, record):
    return {"kind": kind, "target_id": record["id"]}


def version(package, branch_id, revision):
    return next(row for row in package["story_branch_versions"]
                if row["branch_id"] == branch_id and row["revision"] == revision)


def counts(connection):
    return {table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in (
        "novels", "chapters", "chapter_versions", "entities", "story_plot_nodes", "story_plot_edges",
        "story_branches", "story_branch_versions", "analysis_reports", "agent_profiles", "runs", "settings", "audit_events",
    )}


class BranchBackupTests(unittest.TestCase):
    template: Path

    @classmethod
    def setUpClass(cls):
        directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.template = Path(directory.name) / "template.sqlite3"
        upgrade_database(cls.template)

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "copy.sqlite3"
        shutil.copyfile(self.template, self.path)
        app = FastAPI()
        app.include_router(backups_router(lambda: database_connection(self.path)))
        for router in (writing_router, plot_router, branches_router, research_router):
            app.include_router(router(self.work))
        install_error_handlers(app)
        self.client = self.enterContext(TestClient(app))
        self.novel = self.create("/api/novels", title="雾港")
        self.base = f"/api/novels/{self.novel['id']}"

    def work(self):
        return UnitOfWork(self.path, now, identifier, len)

    def read(self, path):
        return self.client.get(path).raise_for_status().json()

    def create(self, path, **payload):
        response = self.client.post(path, json=payload)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def edit(self, branch, *changes):
        path = f"{self.base}/branches/{branch['id']}"
        return self.client.put(path, json={"revision": branch["revision"], "changes": changes}).raise_for_status().json()

    def populate(self):
        self.chapter = self.create(self.base + "/chapters", title="尾声", content="灯亮了。")
        self.person = self.create(self.base + "/entities", name="林舟", kind="角色", content="守灯人",
                                  character_profile={"ending": "留在港口", "occupation": "领航员"})
        self.first = self.create(self.base + "/plot-nodes", title="离岸", summary="准备起航")
        self.last = self.create(self.base + "/plot-nodes", title="归港", summary="驶回灯塔")
        self.edge = self.create(self.base + "/plot-edges", source=self.first["id"], target=self.last["id"],
                                kind="条件", condition="潮水退去")
        self.text = ref("chapter", self.chapter)
        self.ending = ref("character", self.person)
        self.plot = ref("plot_node", self.first)
        branch = self.create(self.base + "/branches", name="逆流", include_descendants=True,
                             targets=[self.text, self.ending, self.plot])
        self.assertEqual((branch["item_count"], len(branch["edges"])), (4, 1))
        self.parent = self.edit(branch, self.text | {"draft": DRAFT}, self.ending | {"draft": "渡海寻亲"},
                                self.plot | {"draft": "改道北上"})
        self.parent_path = f"{self.base}/branches/{branch['id']}"
        self.child = self.create(self.parent_path + "/fork", name="另一条航线", revision=self.parent["revision"])

    def diverge(self):
        merged = self.client.post(self.parent_path + "/merge", json={
            "revision": self.parent["revision"], "confirm_merge": True,
            "targets": [self.plot | {"current_revision": self.first["revision"]}],
        }).raise_for_status().json()
        chapter = self.client.patch(f"/api/chapters/{self.chapter['id']}", json={
            "title": "正式尾声", "content": "正式稿：如期返航。", "status": "已完成", "revision": self.chapter["revision"],
        }).raise_for_status().json()
        self.parent = self.client.post(self.parent_path + "/rebase", json={
            "revision": merged["revision"], "confirm_rebase": True,
            "targets": [self.text | {"current_revision": chapter["revision"]}],
        }).raise_for_status().json()
        self.child = self.edit(self.child, ref("plot_node", self.last) | {"draft": "停在外海"})
        self.client.put(f"/api/plot-edges/{self.edge['id']}", json={
            "source": self.first["id"], "target": self.last["id"], "kind": "条件", "condition": "正式条件已改",
            "revision": self.edge["revision"],
        }).raise_for_status()

    def add_private_records(self):
        stamp = now()
        with self.work() as work:
            work.session.add_all([
                AgentProfile(id="test-agent", novel_id=self.novel["id"], name="测试角色", role="writer",
                             system_prompt="禁止打包的角色提示", created_at=stamp, updated_at=stamp),
                Run(id="test-run", novel_id=self.novel["id"], prompt="禁止打包的任务", mode="model",
                    status="completed", created_at=stamp, updated_at=stamp),
                Setting(key="test-setting", value="禁止打包的运行配置"),
                AnalysisReport(id="test-report", novel_id=self.novel["id"], scope="branch", target_id=self.parent["id"],
                               source_count=1, title="分支分析", profile_id="test-agent", profile_name="测试角色",
                               model="test-model", focus="", grants_json="[]", source_digest="test", sources_json="[]",
                               status="completed", content="禁止打包的报告正文", error="", created_at=stamp, updated_at=stamp),
            ])

    def database_rows(self, novel_id):
        result: dict[str, list[dict]] = {}
        with database_connection(self.path) as connection:
            for table, fields in (("story_branches", ("edges",)), ("story_branch_versions", ("items", "targets"))):
                rows = connection.execute(f"SELECT * FROM {table} WHERE novel_id=?", (novel_id,))
                result[table] = []
                for record in rows:
                    row = dict(record)
                    for field in fields:
                        row[field] = json.loads(row.pop(field + "_json"))
                    result[table].append(row)
        return result

    def assert_invalid(self, package, *, archive=False):
        options = {"content": build_archive(package), "headers": ZIP_HEADERS} if archive else {"json": package}
        with database_connection(self.path) as connection:
            before = counts(connection)
            for action in ("preview", "restore"):
                response = self.client.post("/api/backups/" + action, **options)
                self.assertEqual(response.status_code, 422, f"{action}: {response.text[:300]}")
                self.assertNotIn("仅分支可见", response.text)
            self.assertEqual(counts(connection), before)

    def assert_copy(self, original, restored):
        base = f"/api/novels/{restored['id']}"
        result = self.read(base + "/backup")
        self.assertEqual(result["version"], 31)
        mapping = {self.novel["id"]: restored["id"]}
        labels = (("chapters", "title"), ("entities", "name"), ("plot_nodes", "title"), ("story_branches", "name"))
        for field, label in labels:
            by_label = {item[label]: item["id"] for item in result[field]}
            self.assertCountEqual(by_label, [item[label] for item in original[field]])
            mapping.update({item["id"]: by_label[item[label]] for item in original[field]})
        live_edge, = result["plot_edges"]
        mapping[self.edge["id"]] = live_edge["id"]
        self.assertEqual(live_edge["condition"], "正式条件已改")
        self.assertEqual(len(set(mapping.values())), len(mapping))
        self.assertTrue(set(mapping).isdisjoint(mapping.values()))
        expected_branches = []
        for branch in original["story_branches"]:
            edges = [edge | {key: mapping[edge[key]] for key in ("id", "source", "target")} for edge in branch["edges"]]
            expected_branches.append(branch | {
                "id": mapping[branch["id"]], "novel_id": restored["id"], "parent_id": mapping.get(branch["parent_id"]),
                "edges": edges,
            })
        expected_history = []
        for record in original["story_branch_versions"]:
            branch_id = mapping[record["branch_id"]]
            expected = record | {"novel_id": restored["id"], "branch_id": branch_id}
            for field in ("items", "targets"):
                expected[field] = [item | {"target_id": mapping[item["target_id"]]} for item in record[field]]
            expected_history.append(expected)
            snapshot = self.read(f"{base}/branches/{branch_id}/versions/{record['revision']}")
            self.assertEqual(snapshot, {key: expected[key] for key in ("novel_id", "branch_id", "revision", "items")})
        self.assertCountEqual(result["story_branches"], expected_branches)
        self.assertCountEqual(result["story_branch_versions"], expected_history)
        with database_connection(self.path) as connection:
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
            profile, = connection.execute(
                "SELECT id,enabled,capabilities_json FROM agent_profiles WHERE novel_id=?", (restored["id"],),
            )
            self.assertNotEqual(profile["id"], "test-agent")
            self.assertEqual((profile["enabled"], profile["capabilities_json"]), (0, "[]"))
            for table in ("analysis_reports", "runs"):
                self.assertEqual(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 1)
            for action in ("backup.restored", "backup.exported"):
                details = json.loads(connection.execute(
                    "SELECT details FROM audit_events WHERE action=? AND target_id=?", (action, restored["id"]),
                ).fetchone()[0])
                for field in BRANCH_FIELDS:
                    self.assertEqual(details[field], len(original[field]))
                self.assertNotIn("仅分支可见", json.dumps(details, ensure_ascii=False))
        return mapping

    def test_json_and_zip_preserve_all_revisions_fork_origin_and_internal_edges_only(self):
        self.populate()
        self.diverge()
        self.add_private_records()
        other = self.create("/api/novels", title=self.novel["title"])
        other_base = f"/api/novels/{other['id']}"
        foreign_ref = {"kind": "chapter", "target_id": other["last_chapter_id"]}
        foreign = self.create(other_base + "/branches", name=self.parent["name"], targets=[foreign_ref])
        foreign_path = f"{other_base}/branches/{foreign['id']}"
        foreign = self.client.put(foreign_path, json={
            "revision": 1, "changes": [foreign_ref | {"draft": "他书独有分支正文"}],
        }).raise_for_status().json()
        expected = self.database_rows(self.novel["id"])
        self.assertEqual([len(expected[field]) for field in BRANCH_FIELDS], [2, 6])
        self.assertEqual({row["action"] for row in expected["story_branch_versions"]},
                         {"created", "edited", "merged", "rebased", "forked"})
        official = self.read(self.base), self.read(self.base + "/plot-graph")
        seen_ids: set[str] = set()
        for backup_format in ("json", "zip"):
            with self.subTest(backup_format=backup_format):
                response = self.client.get(self.base + "/backup", params={"format": backup_format}).raise_for_status()
                if backup_format == "zip":
                    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
                        manifest = json.loads(archive.read("manifest.json"))
                        self.assertEqual(manifest["project_version"], 31)
                        package = json.loads(archive.read("project.json"))
                        chapters = [name for name in archive.namelist() if name.startswith("chapters/")]
                        self.assertEqual(len(chapters), len(package["chapters"]))
                        self.assertCountEqual(archive.namelist(), ["manifest.json", "project.json", *chapters])
                        for name in ["manifest.json", *chapters]:
                            content = archive.read(name).decode()
                            self.assertNotIn("仅分支可见", content)
                            self.assertNotIn("禁止打包", content)
                    options = {"content": response.content, "headers": ZIP_HEADERS}
                else:
                    package = response.json()
                    options = {"json": package}
                self.assertEqual(package["version"], 31)
                for field in BRANCH_FIELDS:
                    self.assertCountEqual(package[field], expected[field])
                encoded = json.dumps(package, ensure_ascii=False)
                for private in (other["id"], foreign["id"], "他书独有分支正文", "禁止打包"):
                    self.assertNotIn(private, encoded)
                self.assertEqual([agent["name"] for agent in package["agent_profiles"]], ["测试角色"])
                for field in ("analysis_reports", "reports", "agent_providers",
                              "settings", "runs", "tasks"):
                    self.assertNotIn(field, package)
                with database_connection(self.path) as connection:
                    before = counts(connection)
                    preview = self.client.post("/api/backups/preview", **options).raise_for_status().json()
                    self.assertEqual(counts(connection), before)
                self.assertEqual(preview["version"], 31)
                self.assertEqual((preview["restore_mode"], preview["same_title_count"]), ("new_copy", 2))
                self.assertEqual((preview["story_branches"], preview["story_branch_versions"]), (2, 6))
                self.assertNotIn("仅分支可见", json.dumps(preview, ensure_ascii=False))
                response = self.client.post("/api/backups/restore", **options)
                self.assertEqual(response.status_code, 201, response.text)
                restored = response.json()
                mapping = self.assert_copy(package, restored)
                self.assertTrue(seen_ids.isdisjoint(mapping.values()))
                seen_ids.update(mapping.values())
                base = f"/api/novels/{restored['id']}"
                self.assertEqual(self.client.get(f"{base}/branches/{self.parent['id']}").status_code, 404)
                self.assertEqual(self.client.get(f"{base}/branches/{foreign['id']}/versions/1").status_code, 404)
                self.assert_merge_isolated(base, mapping)
                self.assertEqual((self.read(self.base), self.read(self.base + "/plot-graph")), official)
                self.assertEqual(self.database_rows(self.novel["id"]), expected)
                self.assertEqual(self.read(foreign_path), foreign)

    def assert_merge_isolated(self, base, mapping):
        path = f"{base}/branches/{mapping[self.child['id']]}"
        child = self.read(path)
        self.assertEqual((child["parent_id"], child["parent_revision"]), (mapping[self.parent["id"]], 2))
        self.assertEqual(child["edges"][0]["condition"], "潮水退去")
        chapter, person, first, last = child["items"]
        self.assertEqual([entry["state"] for entry in child["items"]], ["conflict", "changed", "identical", "changed"])
        self.assertEqual((chapter["base"], chapter["draft"], chapter["current"]), ("灯亮了。", DRAFT, "正式稿：如期返航。"))
        self.assertEqual((person["current"], first["current"], last["current"]), ("留在港口", "改道北上", "驶回灯塔"))
        targets = [{key: entry[key] for key in ("kind", "target_id", "current_revision")} for entry in (person, chapter)]
        payload = {"revision": child["revision"], "targets": targets, "confirm_merge": True}
        official = self.read(base)
        self.assertEqual(self.client.post(path + "/merge", json=payload).status_code, 409)
        self.assertEqual(self.read(base), official)
        self.assertEqual(self.read(path), child)
        merged = self.client.post(path + "/merge", json=payload | {"targets": targets[:1]}).raise_for_status().json()
        self.assertEqual(merged["revision"], child["revision"] + 1)
        self.assertEqual(merged["items"][0], chapter)
        self.assertEqual(merged["items"][1]["state"], "unchanged")
        self.assertEqual(self.read(base)["entities"][0]["character_profile"]["ending"], "渡海寻亲")

    def test_zip_roundtrip_keeps_full_length_unicode_drafts_out_of_official_text(self):
        self.populate()
        drafts = ["🌊海" * 100_000, "归🌊" * 1000, "潮🌊" * 6000]
        changes = [target | {"draft": draft}
                   for target, draft in zip((self.text, self.ending, self.plot), drafts, strict=True)]
        updated = self.edit(self.parent, *changes)
        content = self.client.get(self.base + "/backup?format=zip").raise_for_status().content
        options = {"content": content, "headers": ZIP_HEADERS}
        preview = self.client.post("/api/backups/preview", **options).raise_for_status().json()
        self.assertEqual((preview["story_branches"], preview["story_branch_versions"]), (2, 4))
        restored = self.client.post("/api/backups/restore", **options).raise_for_status().json()
        path = f"/api/novels/{restored['id']}/branches"
        parent, = [row for row in self.read(path)["items"] if row["parent_id"] is None]
        detail = self.read(f"{path}/{parent['id']}")
        self.assertEqual(detail["revision"], updated["revision"])
        self.assertEqual([item["draft"] for item in detail["items"][:3]], drafts)
        self.assertEqual([item["current"] for item in detail["items"][:3]], ["灯亮了。", "留在港口", "准备起航"])

    def test_deleted_targets_keep_snapshots_and_reconnect_only_to_local_archives(self):
        self.populate()
        document = self.create(self.base + "/research", title="证据", content="灯塔")
        self.create(f"{self.base}/research/{document['id']}/citations", revision=1, start=0, end=2, quote="灯塔",
                    target_type="entity", target_id=self.person["id"])
        chapter_path = f"/api/chapters/{self.chapter['id']}"
        impact = self.read(chapter_path + "/deletion-impact")
        params = {key: impact[key] for key in ("impact_token", "revision", "structure_revision")}
        self.client.delete(chapter_path, params=params | {"confirmed": True}).raise_for_status()
        self.client.delete(f"/api/entities/{self.person['id']}").raise_for_status()
        node_path = f"/api/plot-nodes/{self.first['id']}"
        self.client.delete(node_path, params={"revision": self.first["revision"]}).raise_for_status()
        original = self.read(self.parent_path)
        self.assertEqual([entry["state"] for entry in original["items"]], ["missing"] * 3 + ["unchanged"])
        package = self.read(self.base + "/backup")
        seen_ids = {item["target_id"] for item in original["items"]} | {self.edge["id"]}
        for options in ({"json": package}, {"content": build_archive(package), "headers": ZIP_HEADERS}):
            with self.subTest(archive="content" in options):
                restored = self.client.post("/api/backups/restore", **options).raise_for_status().json()
                base = f"/api/novels/{restored['id']}"
                result = self.read(base + "/backup")
                archive, = result["chapter_archives"]
                node, = result["plot_node_versions"]
                edge, = result["plot_edge_versions"]
                self.assertEqual((result["entities"], result["plot_edges"]), ([], []))
                citation, = self.read(f"{base}/research/{result['research_documents'][0]['id']}")["citations"]
                self.assertTrue(citation["stale"])
                target_ids = [archive["original_chapter_id"], citation["target_id"],
                              node["node_id"], result["plot_nodes"][0]["id"]]
                current_ids = {*target_ids, edge["edge_id"]}
                self.assertEqual(len(current_ids), 5)
                self.assertTrue(seen_ids.isdisjoint(current_ids))
                seen_ids.update(current_ids)
                self.assertEqual(len(result["story_branches"]), 2)
                for branch in result["story_branches"]:
                    path = f"{base}/branches/{branch['id']}"
                    detail = self.read(path)
                    expected = [entry | {"target_id": target_id}
                                for entry, target_id in zip(original["items"], target_ids, strict=True)]
                    self.assertEqual(detail["items"], expected)
                    self.assertEqual(detail["edges"], [original["edges"][0] | {
                        "id": edge["edge_id"], "source": target_ids[2], "target": target_ids[3],
                    }])
                    for record in detail["history"]:
                        historical = self.read(f"{path}/versions/{record['revision']}")
                        self.assertEqual([entry["target_id"] for entry in historical["items"]], target_ids)
                        self.assertEqual([entry["target_id"] for entry in record["targets"]],
                                         target_ids if record["revision"] == 1 else target_ids[:3])
                self.client.post(f"/api/chapter-archives/{archive['id']}/restore", params={
                    "confirmed": True, "structure_revision": self.read(base)["structure_revision"],
                }).raise_for_status()
                restore_node = f"/api/plot-nodes/{node['node_id']}/history/{node['id']}/restore"
                self.client.post(restore_node, json={}).raise_for_status()
                self.create(base + "/entities", name=self.person["name"], kind="角色", content="同名新人")
                for branch in result["story_branches"]:
                    items = self.read(f"{base}/branches/{branch['id']}")["items"]
                    self.assertEqual([entry["current"] for entry in items], ["灯亮了。", None, "准备起航", "驶回灯塔"])
                    self.assertEqual(items[1]["state"], "missing")
                    self.assertEqual(items[0]["draft"], DRAFT)
                self.assertEqual(self.read(self.parent_path), original)

    def test_branch_only_orphan_gets_one_fresh_identity_per_copy_not_a_same_name_character(self):
        self.populate()
        self.client.delete(f"/api/entities/{self.person['id']}").raise_for_status()
        replacement = self.create(self.base + "/entities", name=self.person["name"], kind="角色", content="同名新人")
        package = self.read(self.base + "/backup")
        self.assertEqual(package["research_citations"], [])
        self.assertNotIn(self.person["id"], json.dumps(package))

        def orphan_id(records):
            identifiers = set()
            self.assertEqual(len(records["story_branch_versions"]), 3)
            for row in records["story_branch_versions"]:
                item, = [entry for entry in row["items"] if entry["kind"] == "character"]
                target, = [entry for entry in row["targets"] if entry["kind"] == "character"]
                self.assertEqual(item["target_id"], target["target_id"])
                self.assertEqual(item["draft"], "留在港口" if row["action"] == "created" else "渡海寻亲")
                identifiers.add(item["target_id"])
            self.assertEqual(len(identifiers), 1)
            return identifiers.pop()

        seen = {self.person["id"], replacement["id"], orphan_id(package)}
        for options in ({"json": package}, {"content": build_archive(package), "headers": ZIP_HEADERS}):
            with self.subTest(archive="content" in options):
                restored = self.client.post("/api/backups/restore", **options).raise_for_status().json()
                base = f"/api/novels/{restored['id']}"
                rows = self.database_rows(restored["id"])
                orphan = orphan_id(rows)
                self.assertNotIn(orphan, seen)
                seen.add(orphan)
                newcomer, = self.read(base)["entities"]
                self.assertNotEqual(newcomer["id"], orphan)
                for branch in rows["story_branches"]:
                    detail = self.read(f"{base}/branches/{branch['id']}")
                    item, = [entry for entry in detail["items"] if entry["target_id"] == orphan]
                    self.assertEqual((item["state"], item["current"], item["draft"]), ("missing", None, "渡海寻亲"))

    def test_v23_requires_arrays_and_blocks_downgrade_even_in_repacked_zip(self):
        empty = self.read(self.base + "/backup")
        self.assertEqual(empty["version"], 31)
        for field in BRANCH_FIELDS:
            self.assertEqual(empty[field], [])
            self.assert_invalid({key: value for key, value in empty.items() if key != field})
            for invalid in (None, dict[str, str](), "[]"):
                self.assert_invalid(empty | {field: invalid})
        self.populate()
        package = self.read(self.base + "/backup")
        for declared in range(1, 23):
            with self.subTest(declared=declared):
                self.assert_invalid(package | {"version": declared})
        for field in BRANCH_FIELDS:
            self.assert_invalid(package | {"version": 22, field: []})
        self.assert_invalid(package | {"version": 22}, archive=True)
        self.assert_invalid(package | {"version": package["version"] + 1})

    def test_unknown_fields_invalid_values_and_incomplete_snapshots_are_rejected(self):
        self.populate()
        package = self.read(self.base + "/backup")
        branch = next(row for row in package["story_branches"] if row["id"] == self.parent["id"])
        initial = version(package, self.parent["id"], 1)
        edited = version(package, self.parent["id"], 2)
        for label, record, edits in (
            ("branch", branch, {"edges_json": "[]", "name": " ", "item_count": 5, "revision": True, "id": ""}),
            ("version", initial, {"items_json": "[]", "targets_json": "[]", "action": "unknown", "revision": True}),
            ("edge", branch["edges"][0], {"condition_json": "{}", "condition": "\x00", "kind": "伪造连线", "id": ""}),
            ("item", initial["items"][0], {"current": "伪造正式稿", "base_revision": True, "title": "坏\x00标题", "kind": "note"}),
            ("target", initial["targets"][0], {"draft": "未审阅", "kind": "entity", "target_id": " "}),
        ):
            for key in list(record):
                with self.subTest(record=label, missing=key), patch.dict(record):
                    del record[key]
                    self.assert_invalid(package)
            for key, value in edits.items():
                with self.subTest(record=label, field=key), patch.dict(record, {key: value}):
                    self.assert_invalid(package)
        for field, value in (("base_revision", self.chapter["revision"] + 1), ("title", " ")):
            with self.subTest(invalid_snapshot=field):
                invalid = copy.deepcopy(package)
                for row in invalid["story_branch_versions"]:
                    row["items"][0][field] = value
                self.assert_invalid(invalid)
        for index, maximum in enumerate((200_000, 2000, 12_000)):
            for key in ("base", "draft"):
                with self.subTest(index=index, key=key):
                    invalid = copy.deepcopy(package)
                    for row in invalid["story_branch_versions"]:
                        snapshot = row["items"][index]
                        if key == "base" or row["action"] != "created":
                            snapshot[key] = "海" * (maximum + 1)
                            if row["action"] == "created":
                                snapshot["draft"] = snapshot["base"]
                    self.assert_invalid(invalid)
        edited["items"][0]["draft"] = "\x00"
        self.assert_invalid(package, archive=True)

    def test_broken_version_chains_transitions_and_fork_snapshots_never_restore(self):
        self.populate()
        self.diverge()
        package = self.read(self.base + "/backup")
        parent_id, child_id = self.parent["id"], self.child["id"]
        rows = {row["id"]: row for row in package["story_branches"]}
        parent, child = rows[parent_id], rows[child_id]
        initial, edited, merged, rebased = [version(package, parent_id, revision) for revision in range(1, 5)]
        forked = version(package, child_id, 1)
        child_edit = version(package, child_id, 2)
        for field in BRANCH_FIELDS:
            self.assert_invalid(package | {field: package[field] + [package[field][0]]})
            self.assert_invalid(package | {field: []})
        incomplete = [row for row in package["story_branch_versions"] if row != merged]
        self.assert_invalid(package | {"story_branch_versions": incomplete})
        for label, record, updates in (
            ("head", parent, {"revision": 3}), ("missing head", parent, {"revision": 5}),
            ("created timestamp", parent, {"created_at": edited["created_at"]}),
            ("updated timestamp", parent, {"updated_at": merged["created_at"]}),
            ("duplicate name", child, {"name": parent["name"]}), ("missing origin", child, {"parent_id": None}),
            ("unknown origin", child, {"parent_id": "unknown"}), ("missing parent revision", child, {"parent_revision": 9}),
            ("wrong parent revision", child, {"parent_revision": 1}), ("self fork", child, {"parent_id": child_id}),
            ("root action", initial, {"action": "forked"}), ("fork action", forked, {"action": "created"}),
            ("noninitial action", edited, {"action": "created"}), ("empty targets", initial, {"targets": []}),
            ("duplicate items", initial, {"items": [initial["items"][0]] * 4}),
            ("duplicate targets", edited, {"targets": [self.text, self.text]}),
            ("missing changed target", edited, {"targets": [self.text]}),
            ("unselected target", edited, {"targets": [ref("plot_node", self.last)]}),
            ("initial draft", initial["items"][0], {"draft": "无来源改稿"}),
            ("edited baseline", child_edit["items"][3], {"base": "改写基线"}),
            ("false merge", merged["items"][2], {"base": "未合并"}),
            ("lost draft", rebased["items"][0], {"draft": "重设时丢失"}),
            ("forked draft", forked["items"][0], {"draft": "并非父版本"}),
            ("forked edge", child["edges"][0], {"condition": "并非父分支连线"}),
        ):
            with self.subTest(case=label), patch.dict(record, updates):
                self.assert_invalid(package)
        parent.update(parent_id=child_id, parent_revision=1, revision=1, updated_at=initial["created_at"])
        child.update(parent_revision=1, revision=1, updated_at=forked["created_at"])
        initial.update(action="forked", items=copy.deepcopy(forked["items"]))
        package["story_branch_versions"] = [initial, forked]
        self.assert_invalid(package, archive=True)

    def test_foreign_owners_wrong_domains_and_non_internal_edges_are_rejected(self):
        self.populate()
        other = self.create("/api/novels", title="他书")
        place = self.create(self.base + "/entities", name="河口", kind="地点", content="浅滩")
        outside = self.create(self.base + "/plot-nodes", title="未选入分支")
        package = self.read(self.base + "/backup")
        for field in BRANCH_FIELDS:
            invalid = copy.deepcopy(package)
            invalid[field][0]["novel_id"] = other["id"]
            self.assert_invalid(invalid)
        for old_id, wrong_id in (
            (self.chapter["id"], other["last_chapter_id"]), (self.chapter["id"], self.person["id"]),
            (self.person["id"], place["id"]), (self.first["id"], self.chapter["id"]),
            (self.edge["id"], self.first["id"]), (self.parent["id"], self.edge["id"]),
            (self.child["id"], self.novel["id"]),
        ):
            with self.subTest(old_id=old_id, wrong_id=wrong_id):
                invalid = copy.deepcopy(package)
                for field in BRANCH_FIELDS:
                    encoded = json.dumps(invalid[field]).replace(json.dumps(old_id), json.dumps(wrong_id))
                    invalid[field] = json.loads(encoded)
                self.assert_invalid(invalid)
        for target_id in (outside["id"], self.first["id"], other["last_chapter_id"]):
            invalid = copy.deepcopy(package)
            for branch in invalid["story_branches"]:
                branch["edges"][0]["target"] = target_id
            self.assert_invalid(invalid)
        for branch in package["story_branches"]:
            branch["edges"] *= 2
        self.assert_invalid(package, archive=True)

    def test_export_refuses_foreign_targets_and_missing_history(self):
        chapter = self.create(self.base + "/chapters", title="尾声", content=DRAFT)
        branch = self.create(self.base + "/branches", name="实验", targets=[ref("chapter", chapter)])
        other = self.create("/api/novels", title="他书")
        clone_id = identifier("branch")
        with database_connection(self.path) as connection:
            connection.execute(
                "INSERT INTO story_branches (id,novel_id,name,revision,item_count,edges_json,created_at,updated_at) "
                "SELECT ?,?,name,revision,item_count,edges_json,created_at,updated_at FROM story_branches WHERE id=?",
                (clone_id, other["id"], branch["id"]),
            )
            connection.execute(
                "INSERT INTO story_branch_versions (novel_id,branch_id,revision,action,created_at,targets_json,items_json) "
                "SELECT ?,?,revision,action,created_at,targets_json,items_json "
                "FROM story_branch_versions WHERE branch_id=?",
                (other["id"], clone_id, branch["id"]),
            )
            connection.execute("UPDATE story_branches SET revision=2 WHERE id=?", (branch["id"],))
        for damage, novel in (("foreign", other), ("gap", self.novel)):
            with self.subTest(damage=damage):
                for backup_format in ("json", "zip"):
                    response = self.client.get(f"/api/novels/{novel['id']}/backup", params={"format": backup_format})
                    self.assertEqual(response.status_code, 409)
                    self.assertNotIn("仅分支可见", response.text)

    def test_version_or_audit_insert_failure_rolls_back_entire_copy(self):
        self.populate()
        package = self.read(self.base + "/backup")
        self.assertEqual(len(package["story_branch_versions"]), 3)
        failures = (("story_branch_versions", "NEW.revision=2"), ("audit_events", "NEW.action='backup.restored'"))
        for table, condition in failures:
            with self.subTest(table=table), database_connection(self.path) as connection:
                connection.execute(f"CREATE TEMP TRIGGER block_copy BEFORE INSERT ON {table} WHEN {condition} "
                                   "BEGIN SELECT RAISE(ABORT, 'copy blocked'); END")
                connection.execute("INSERT INTO settings(key,value) VALUES (?,?)", (table, "outer transaction"))
                before = counts(connection)
                with self.assertRaisesRegex(sqlite3.IntegrityError, "copy blocked"):
                    restore_backup(connection, package)
                self.assertEqual(counts(connection), before)
                self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.assertEqual(self.read(self.parent_path), self.parent)

    def test_missing_branch_migration_blocks_v23_but_not_v22(self):
        package = self.read(self.base + "/backup")
        self.assertEqual(package["version"], 31)
        legacy = {key: value for key, value in package.items() if key not in BRANCH_FIELDS} | {"version": 22}
        with database_connection(self.path) as connection:
            connection.execute("DROP TABLE story_branch_versions")
        self.assertEqual(self.client.get(self.base + "/backup").status_code, 503)
        self.assertEqual(self.client.post("/api/backups/restore", json=package).status_code, 503)
        restored = self.create("/api/backups/restore", **legacy)
        self.assertNotEqual(restored["id"], self.novel["id"])
