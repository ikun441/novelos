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
from backend.app.api.branches import branches_router
from backend.app.api.decisions import decisions_router
from backend.app.api.knowledge import knowledge_router
from backend.app.api.plot import plot_router
from backend.app.api.proposals import proposals_router
from backend.app.api.writing import writing_router
from backend.app.core.database import database_connection, upgrade_database
from backend.app.core.errors import install_error_handlers
from backend.app.core.unit_of_work import UnitOfWork
from backend.app.schemas.writing import RunCreate
from backend.app.services.backups import build_archive, restore_backup


DECISION_FIELDS = ("decision_records", "decision_links")
ZIP_HEADERS = {"content-type": "application/zip"}
CHAPTER_TEXT = "  北堤落锁。\r\n海图上另有一条暗渠。🌊\n"
SUGGESTION = "北门 A 开放。"
TASK_OUTPUT = "潮汐表有误。未摘录的任务正文。"


def now():
    return datetime.now(timezone.utc).isoformat()


def identifier(prefix):
    return f"{prefix}-{uuid.uuid4().hex}"


def link(kind, target):
    return {"target_type": kind, "target_id": target["id"]}


def evidence(kind, source_id, excerpt):
    return {"source_type": kind, "source_id": source_id, "label": f"核对 {kind}", "excerpt": excerpt}


def decision(title, **changes):
    return {
        "title": title, "original_content": "  初稿的渡口\r\n🧭  ", "suggested_content": "\t改走浅滩。\n",
        "reason": "河口封冻", "author_decision": "保留旧渡口", "status": "accepted",
    } | changes


def counts(connection):
    return {table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in (
        "novels", "chapters", "chapter_versions", "chapter_deletion_archives", "entities", "notes",
        "story_plot_nodes", "story_plot_node_versions", "runs", "tasks", "proposals", "proposal_reanalyses",
        "decision_records", "decision_links", "audit_events",
    )}


class DecisionBackupTests(unittest.TestCase):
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
        self.path = Path(directory.name) / "decisions.sqlite3"
        shutil.copyfile(self.template, self.path)
        app = FastAPI()
        app.include_router(backups_router(lambda: database_connection(self.path)))
        for router in (writing_router, plot_router, decisions_router, knowledge_router, branches_router):
            app.include_router(router(self.work))
        app.include_router(proposals_router(self.work, None, None, None))
        install_error_handlers(app)
        self.client = self.enterContext(TestClient(app))
        self.novel = self.create("/api/novels", title="北港")
        self.base = f"/api/novels/{self.novel['id']}"
        self.chapter = self.create(self.base + "/chapters", title="封港", content=CHAPTER_TEXT)

    def work(self):
        return UnitOfWork(self.path, now, identifier, len)

    def read(self, path, **params):
        return self.client.get(path, params=params).raise_for_status().json()

    def create(self, path, **payload):
        response = self.client.post(path, json=payload)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def completed_task(self, novel_id):
        with self.work() as work:
            run = work.runs.create(RunCreate(novel_id=novel_id, prompt="不导出此指令", roles=["writer"]), "model")
            task_id = run["tasks"][0]["id"]
            self.assertTrue(work.runs.start(run["id"]))
            self.assertTrue(work.runs.start_task(run["id"], task_id))
            self.assertTrue(work.runs.finish_task(run["id"], task_id, TASK_OUTPUT))
            self.assertTrue(work.runs.complete(run["id"]))
        return task_id

    def propose(self, chapter, task_id, expected=201, **changes):
        response = self.client.post(f"/api/novels/{chapter['novel_id']}/chapters/{chapter['id']}/proposals", json={
            "task_id": task_id, "target_revision": chapter["revision"], "title": "改开北门",
            "reason": "缩短航程", "suggested_content": SUGGESTION,
        } | changes)
        self.assertEqual(response.status_code, expected, response.text)
        return response.json()

    def reject(self):
        self.person = self.create(self.base + "/entities", name="林舟", kind="角色", content="北港守卫")
        self.note = self.create("/api/notes", novel_id=self.novel["id"], title="潮期", content="冬至停航")
        self.task_id = self.completed_task(self.novel["id"])
        self.sources = [
            evidence("chapter", self.chapter["id"], "北堤落锁。"), evidence("entity", self.person["id"], "北港守卫"),
            evidence("note", self.note["id"], "冬至停航"), evidence("task", self.task_id, "潮汐表有误。"),
        ]
        self.proposal = self.propose(self.chapter, self.task_id, evidence=self.sources)
        self.client.post(f"/api/proposals/{self.proposal['id']}/actions", json={
            "decision": "reject", "reason": "城门仍然紧闭。",
        }).raise_for_status()
        rejected, = self.read(self.base + "/decisions", status="rejected")["items"]
        return rejected

    def stored(self, novel_id):
        with database_connection(self.path) as connection:
            records = [dict(row) for row in connection.execute(
                "SELECT * FROM decision_records WHERE novel_id=?", (novel_id,),
            )]
            for record in records:
                record["evidence"] = json.loads(record.pop("evidence_json"))
            links = [dict(row) for row in connection.execute(
                "SELECT * FROM decision_links WHERE novel_id=?", (novel_id,),
            )]
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
        return {"decision_records": records, "decision_links": links}

    def assert_invalid(self, package, *, archive=False):
        options = {"content": build_archive(package), "headers": ZIP_HEADERS} if archive else {"json": package}
        with database_connection(self.path) as connection:
            before = counts(connection)
            for action in ("preview", "restore"):
                with self.subTest(action=action):
                    response = self.client.post("/api/backups/" + action, **options)
                    self.assertEqual(response.status_code, 422, response.text[:300])
                    self.assertNotIn("北堤落锁", response.text)
                    self.assertEqual(counts(connection), before)

    def restore(self, options, expected_counts, version=28):
        with database_connection(self.path) as connection:
            before = counts(connection)
            preview = self.client.post("/api/backups/preview", **options).raise_for_status().json()
            self.assertEqual(preview["version"], version)
            self.assertEqual(tuple(preview[field] for field in DECISION_FIELDS), expected_counts)
            self.assertNotIn("北堤落锁", json.dumps(preview, ensure_ascii=False))
            self.assertEqual(counts(connection), before)
            response = self.client.post("/api/backups/restore", **options)
            self.assertEqual(response.status_code, 201, response.text)
            restored = response.json()
            self.assertNotEqual(restored["id"], self.novel["id"])
            after = counts(connection)
            self.assertEqual(after["novels"], before["novels"] + 1)
            self.assertEqual(tuple(after[field] - before[field] for field in DECISION_FIELDS), expected_counts)
            for field in ("runs", "tasks", "proposals", "proposal_reanalyses"):
                self.assertEqual(after[field], before[field])
            audit, = connection.execute(
                "SELECT details FROM audit_events WHERE action='backup.restored' AND target_id=?", (restored["id"],),
            )
            details = json.loads(audit["details"])
            self.assertEqual(tuple(details[field] for field in DECISION_FIELDS), expected_counts)
            self.assertNotIn("北堤落锁", audit["details"])
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
        return restored["id"]

    def assert_alias(self, value, kind):
        self.assertRegex(value, rf"^archived-decision-{kind}-[0-9a-f]{{32}}\Z")

    def download(self, backup_format):
        response = self.client.get(self.base + "/backup", params={"format": backup_format}).raise_for_status()
        if backup_format == "json":
            package = response.json()
            return package, {"json": package}
        self.assertEqual(response.headers["content-type"], "application/zip")
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            self.assertEqual(json.loads(archive.read("manifest.json"))["project_version"], 28)
            package = json.loads(archive.read("project.json"))
            for name in archive.namelist():
                if name != "project.json":
                    self.assertNotIn("潮汐表有误", archive.read(name).decode())
        return package, {"content": response.content, "headers": ZIP_HEADERS}

    def assert_snapshots(self, original, copied, novel_id, targets):
        records = {record["title"]: record for record in copied["decision_records"]}
        self.assertCountEqual(records, [record["title"] for record in original["decision_records"]])
        mapping = {row["id"]: records[row["title"]]["id"] for row in original["decision_records"]}
        self.assertEqual(len(set(mapping.values())), len(mapping))
        expected = []
        for record in original["decision_records"]:
            sources = [item | {"source_id": targets[item["source_id"]]} for item in record["evidence"]]
            expected.append(record | {
                "id": mapping[record["id"]], "novel_id": novel_id, "evidence": sources,
                "supersedes_id": mapping[record["supersedes_id"]] if record["supersedes_id"] else None,
                "superseded_by_id": mapping[record["superseded_by_id"]] if record["superseded_by_id"] else None,
                "proposal_id": targets[record["proposal_id"]] if record["proposal_id"] else None,
            })
        self.assertCountEqual(copied["decision_records"], expected)
        self.assertCountEqual(copied["decision_links"], [item | {
            "novel_id": novel_id, "decision_id": mapping[item["decision_id"]], "target_id": targets[item["target_id"]],
        } for item in original["decision_links"]])
        return set(mapping.values())

    def provenance(self, document):
        rejected, = [row for row in document["decision_records"] if row["origin"] == "proposal"]
        task, = [item for item in rejected["evidence"] if item["source_type"] == "task"]
        self.assert_alias(rejected["proposal_id"], "proposal")
        self.assert_alias(task["source_id"], "task")
        return {self.proposal["id"]: rejected["proposal_id"], self.task_id: task["source_id"]}

    def test_json_and_zip_restore_twice_preserving_links_snapshots_and_chain(self):
        self.reject()
        node = self.create(self.base + "/plot-nodes", title="渡口决战")
        targets = [link("chapter", self.chapter), link("character", self.person),
                   link("plot_node", node), link("proposal", self.proposal)]
        first = self.create(self.base + "/decisions", **decision("初议", links=targets))
        second = self.create(f"{self.base}/decisions/{first['id']}/supersede", **decision(
            "二议", revision=1, status="revised", links=[targets[0]],
        ))
        self.create(f"{self.base}/decisions/{second['id']}/supersede", **decision("终议", revision=1))
        self.propose(self.chapter, self.task_id, title="未审批提案", suggested_content="待审批的其他正文")
        other = self.create("/api/novels", title="北港")
        self.create(f"/api/novels/{other['id']}/decisions", **decision("仅属于另一部书"))
        source = self.stored(self.novel["id"])
        self.assertEqual([len(source[field]) for field in DECISION_FIELDS], [4, 7])
        active = {item["id"]: item["id"] for item in (self.chapter, self.person, self.note, node)}
        seen = {self.novel["id"], *active, *(row["id"] for row in source["decision_records"])}
        for backup_format in ("json", "zip"):
            with self.subTest(backup_format=backup_format):
                package, options = self.download(backup_format)
                self.assertEqual(package["version"], 28)
                for field in ("runs", "tasks", "proposals", "proposal_reanalyses"):
                    self.assertNotIn(field, package)
                serialized = json.dumps(package, ensure_ascii=False)
                self.assertNotIn(self.proposal["id"], serialized)
                self.assertNotIn(self.task_id, serialized)
                for private in (other["id"], "仅属于另一部书", "未审批提案", "待审批的其他正文", "未摘录的任务正文", "不导出此指令"):
                    self.assertNotIn(private, serialized)
                aliases = self.provenance(package)
                seen.update(aliases.values())
                seen.update(self.assert_snapshots(source, package, self.novel["id"], active | aliases))
                for attempt in range(2):
                    with self.subTest(attempt=attempt):
                        novel_id = self.restore(options, (4, 7))
                        base = f"/api/novels/{novel_id}"
                        self.assertEqual(self.read(base + "/proposals"), [])
                        self.assertEqual(self.read(base + "/proposal-sources"), [])
                        self.assertEqual(self.client.get(f"{base}/decisions/{first['id']}").status_code, 404)
                        result = self.read(base + "/backup")
                        copied = self.stored(novel_id)
                        chapter, = [item for item in result["chapters"] if item["title"] == self.chapter["title"]]
                        self.assertEqual(chapter["content"], CHAPTER_TEXT)
                        remapped = {
                            self.chapter["id"]: chapter["id"], self.person["id"]: result["entities"][0]["id"],
                            self.note["id"]: result["notes"][0]["id"], node["id"]: result["plot_nodes"][0]["id"],
                        } | self.provenance(copied)
                        copied_ids = self.assert_snapshots(source, copied, novel_id, remapped)
                        identities = {novel_id, *remapped.values(), *copied_ids}
                        self.assertEqual(len(identities), 11)
                        self.assertTrue(identities.isdisjoint(seen))
                        seen.update(identities)
                        by_proposal = self.read(base + "/decisions", target_type="proposal",
                                                target_id=remapped[self.proposal["id"]])
                        self.assertCountEqual([item["title"] for item in by_proposal["items"]], ["初议", "改开北门"])
                        manual, = [item for item in by_proposal["items"] if item["origin"] == "author"]
                        self.assertEqual({item["target_type"]: item["title"] for item in manual["links"]}, {
                            "character": "林舟", "plot_node": "渡口决战", "chapter": "封港", "proposal": None,
                        })
                        archived = remapped[self.proposal["id"]]
                        self.assertEqual(self.client.get(f"/api/proposals/{archived}").status_code, 404)
                        self.assertEqual(self.read(base + "/decisions", status="superseded")["total"], 2)
                self.assertEqual(self.stored(self.novel["id"]), source)

    def test_export_does_not_embed_proposal_ids_in_decision_and_link_ids(self):
        rejected = self.reject()
        self.create(f"{self.base}/decisions/{rejected['id']}/supersede", **decision("允许重议", revision=1))
        source = self.stored(self.novel["id"])
        for backup_format in ("json", "zip"):
            with self.subTest(backup_format=backup_format):
                package, options = self.download(backup_format)
                exported = json.dumps(package)
                self.assertEqual(exported.count(self.task_id), 0, "原任务 ID 不应进入备份")
                self.assertEqual(exported.count(self.proposal["id"]), 0, "自动决策及其关联仍暴露原提案 ID")
                active = {item["id"]: item["id"] for item in (self.chapter, self.person, self.note)}
                self.assert_snapshots(source, package, self.novel["id"], active | self.provenance(package))
                self.restore(options, (2, 2))

    def deleted_sources(self, document):
        aliases = self.provenance(document)
        rejected, = [item for item in document["decision_records"] if item["origin"] == "proposal"]
        sources = {item["source_type"]: item["source_id"] for item in rejected["evidence"]}
        for kind, original in (("entity", self.person), ("note", self.note)):
            self.assert_alias(sources[kind], kind)
            aliases[original["id"]] = sources[kind]
        self.assertTrue(set(aliases).isdisjoint(aliases.values()))
        return aliases

    def test_deleted_targets_rejoin_only_their_own_restored_histories(self):
        self.reject()
        node = self.create(self.base + "/plot-nodes", title="最后一班船")
        self.create(self.base + "/decisions", **decision("撤回旧案", links=[
            link("chapter", self.chapter), link("character", self.person), link("plot_node", node),
            link("proposal", self.proposal),
        ]))
        chapter_path = f"/api/chapters/{self.chapter['id']}"
        impact = self.read(chapter_path + "/deletion-impact")
        params = {key: impact[key] for key in ("revision", "impact_token", "structure_revision")}
        self.client.delete(chapter_path, params=params | {"confirmed": True}).raise_for_status()
        self.client.delete(f"/api/plot-nodes/{node['id']}", params={"revision": node["revision"]}).raise_for_status()
        self.client.delete(f"/api/entities/{self.person['id']}").raise_for_status()
        self.client.delete(f"/api/notes/{self.note['id']}").raise_for_status()
        self.assertEqual(self.read(self.base + "/proposals"), [])
        source = self.stored(self.novel["id"])
        package = self.read(self.base + "/backup")
        exported = self.deleted_sources(package)
        exported[self.chapter["id"]] = package["chapter_archives"][0]["original_chapter_id"]
        exported[node["id"]] = package["plot_node_versions"][0]["node_id"]
        self.assertEqual(exported[self.chapter["id"]], self.chapter["id"])
        self.assertEqual(exported[node["id"]], node["id"])
        self.assert_snapshots(source, package, self.novel["id"], exported)
        novel_id = self.restore({"json": package}, (2, 6))
        base = f"/api/novels/{novel_id}"
        copied = self.stored(novel_id)
        history = self.read(base + "/backup")
        archive, = history["chapter_archives"]
        version, = history["plot_node_versions"]
        targets = self.deleted_sources(copied)
        targets[self.chapter["id"]] = archive["original_chapter_id"]
        targets[node["id"]] = version["node_id"]
        self.assertTrue(set(targets.values()).isdisjoint(set(exported) | set(exported.values())))
        self.assert_snapshots(source, copied, novel_id, targets)
        self.assertTrue(all(item["title"] is None for row in self.read(base + "/decisions")["items"]
                            for item in row["links"]))
        self.client.post(f"/api/chapter-archives/{archive['id']}/restore", params={
            "confirmed": True, "structure_revision": self.read(base)["structure_revision"],
        }).raise_for_status()
        self.client.post(f"/api/plot-nodes/{version['node_id']}/history/{version['id']}/restore",
                         json={}).raise_for_status()
        self.create(base + "/entities", name=self.person["name"], content="同名新人")
        current = self.read(base + "/decisions")["items"]
        self.assertEqual({item["target_type"]: item["title"] for row in current for item in row["links"]}, {
            "chapter": self.chapter["title"], "plot_node": node["title"], "character": None, "proposal": None,
        })
        chapter = next(item for item in self.read(base)["chapters"] if item["id"] == archive["original_chapter_id"])
        self.propose(chapter, self.completed_task(novel_id), 409)
        self.assertEqual(self.stored(self.novel["id"]), source)

    def test_deleted_character_in_plot_history_is_not_a_foreign_decision_target(self):
        person = self.create(self.base + "/entities", name="林舟", kind="角色", content="船长")
        node = self.create(self.base + "/plot-nodes", title="抵达", references=[{
            "target_type": "entity", "target_id": person["id"], "relation": "遇见",
        }])
        self.create(self.base + "/decisions", **decision("命运", links=[link("character", person)]))
        self.client.delete(f"/api/plot-nodes/{node['id']}", params={"revision": node["revision"]}).raise_for_status()
        self.client.delete(f"/api/entities/{person['id']}").raise_for_status()
        for backup_format in ("json", "zip"):
            with self.subTest(backup_format=backup_format):
                package, options = self.download(backup_format)
                target, = package["decision_links"]
                self.assert_alias(target["target_id"], "entity")
                novel_id = self.restore(options, (1, 1))
                restored, = self.stored(novel_id)["decision_links"]
                self.assert_alias(restored["target_id"], "entity")
                self.assertNotEqual(restored["target_id"], target["target_id"])
                entry, = self.read(f"/api/novels/{novel_id}/decisions")["items"]
                self.assertIsNone(entry["links"][0]["title"])

    def test_v24_requires_both_arrays_and_rejects_nonempty_downgrades(self):
        package = self.read(self.base + "/backup")
        self.assertEqual(package["version"], 28)
        for field in DECISION_FIELDS:
            self.assertEqual(package[field], [])
            missing = {key: value for key, value in package.items() if key != field}
            self.assert_invalid(missing)
            self.assert_invalid(missing, archive=True)
            for invalid in (None, dict[str, str](), "[]"):
                self.assert_invalid(package | {field: invalid})
        self.create(self.base + "/decisions", **decision("无关联的决定"))
        populated = self.read(self.base + "/backup")
        self.assertEqual((len(populated["decision_records"]), populated["decision_links"]), (1, []))
        for version in range(1, 24):
            with self.subTest(version=version):
                self.assert_invalid(populated | {"version": version})
        self.create(self.base + "/decisions", **decision("关联章节", links=[link("chapter", self.chapter)]))
        linked = self.read(self.base + "/backup")
        self.assert_invalid(linked | {"version": 23, "decision_records": []})
        self.assert_invalid(linked | {"version": 23}, archive=True)
        self.assert_invalid(linked | {"version": linked["version"] + 1})

    def test_v1_through_v23_restore_without_decisions(self):
        package = self.read(self.base + "/backup")
        legacy = {key: value for key, value in package.items() if key not in DECISION_FIELDS}
        for version in range(1, 24):
            with self.subTest(version=version):
                document = legacy | {"version": version}
                novel_id = self.restore({"json": document}, (0, 0), version)
                exported = self.read(f"/api/novels/{novel_id}/backup")
                self.assertEqual(exported["version"], 28)
                self.assertEqual([exported[field] for field in DECISION_FIELDS], [[], []])
                self.assertIn(CHAPTER_TEXT, [row["content"] for row in exported["chapters"]])
        self.restore({"content": build_archive(legacy | {"version": 23}), "headers": ZIP_HEADERS}, (0, 0), 23)
        self.restore({"json": package | {"version": 23}}, (0, 0), 23)

    def test_v23_with_branch_history_does_not_import_local_decisions(self):
        branch = self.create(self.base + "/branches", name="旧航线", targets=[{
            "kind": "chapter", "target_id": self.chapter["id"],
        }])
        package = self.read(self.base + "/backup")
        legacy = {key: value for key, value in package.items() if key not in DECISION_FIELDS} | {"version": 23}
        self.reject()
        novel_id = self.restore({"content": build_archive(legacy), "headers": ZIP_HEADERS}, (0, 0), 23)
        base = f"/api/novels/{novel_id}"
        self.assertEqual(self.read(base + "/decisions")["total"], 0)
        result = self.read(base + "/backup")
        copied, = result["story_branches"]
        version, = result["story_branch_versions"]
        self.assertNotEqual(copied["id"], branch["id"])
        self.assertEqual((copied["name"], version["branch_id"]), (branch["name"], copied["id"]))
        chapter, = [item for item in result["chapters"] if item["title"] == self.chapter["title"]]
        self.assertEqual(version["items"][0]["target_id"], chapter["id"])
        self.assertEqual(self.read(self.base + "/decisions")["total"], 1)

    def test_evidence_snapshot_is_not_rebuilt_from_edited_source_text(self):
        self.reject()
        self.client.put(f"/api/notes/{self.note['id']}", json={
            "novel_id": self.novel["id"], "title": "新潮期", "content": "春分复航",
        }).raise_for_status()
        package = self.read(self.base + "/backup")
        novel_id = self.restore({"json": package}, (1, 2))
        result = self.read(f"/api/novels/{novel_id}/backup")
        note, = result["notes"]
        self.assertEqual(note["content"], "春分复航")
        original, = [item for item in self.sources if item["source_type"] == "note"]
        record, = self.stored(novel_id)["decision_records"]
        snapshot, = [item for item in record["evidence"] if item["source_type"] == "note"]
        self.assertEqual(snapshot, original | {"source_id": note["id"]})
        chapter, = [item for item in result["chapters"] if item["title"] == self.chapter["title"]]
        task_id = self.completed_task(novel_id)
        self.propose(chapter, task_id, 422, evidence=[snapshot])
        self.propose(chapter, task_id, evidence=[snapshot | {"excerpt": note["content"]}])

    def test_rejection_still_requires_new_verified_evidence_after_restore(self):
        self.reject()
        package = self.read(self.base + "/backup")
        novel_id = self.restore({"json": package}, (1, 2))
        base = f"/api/novels/{novel_id}"
        chapter = next(item for item in self.read(base)["chapters"] if item["title"] == self.chapter["title"])
        record, = self.stored(novel_id)["decision_records"]
        self.assertEqual((record["status"], record["origin"]), ("rejected", "proposal"))
        self.assertEqual(record["suggested_content"], SUGGESTION)
        task_id = self.completed_task(novel_id)
        attempt = {"title": "换个标题", "suggested_content": "北门\u200b\nａ开放。"}
        self.propose(chapter, task_id, 409, **attempt)
        for item in record["evidence"][:3]:
            with self.subTest(source=item["source_type"]):
                self.propose(chapter, task_id, 409, evidence=[item | {"label": "重命名"}], **attempt)
        self.propose(chapter, task_id, 409, evidence=[evidence("task", task_id, "未摘录的任务正文")], **attempt)
        self.propose(chapter, task_id, 422, evidence=[self.sources[0]], **attempt)
        self.propose(chapter, task_id, 422, evidence=[evidence("chapter", chapter["id"], "伪造原文")], **attempt)
        self.assertEqual(self.read(base + "/proposals"), [])
        self.propose(chapter, task_id, evidence=[evidence("chapter", chapter["id"], "另有一条暗渠")], **attempt)
        successor = self.create(f"{base}/decisions/{record['id']}/supersede", **decision(
            "重新评估北门", revision=record["revision"], status="revised",
        ))
        self.propose(chapter, task_id, **attempt)
        self.propose(self.chapter, self.task_id, 409, **attempt)
        second = self.restore({"json": self.read(base + "/backup")}, (2, 2))
        records = self.stored(second)["decision_records"]
        old, = [item for item in records if item["origin"] == "proposal"]
        new, = [item for item in records if item["title"] == successor["title"]]
        self.assertEqual((old["status"], old["original_status"], old["revision"]), ("superseded", "rejected", 2))
        self.assertEqual((old["superseded_by_id"], new["supersedes_id"]), (new["id"], old["id"]))
        self.assertEqual([item["excerpt"] for item in old["evidence"]], [item["excerpt"] for item in self.sources])

    def test_proposal_outcomes_and_fts5_include_only_current_author_choices(self):
        self.reject()
        for action in ("cancel", "supersede"):
            proposal = self.propose(self.chapter, self.task_id, title=action, suggested_content="弃用建议" + action)
            self.client.post(f"/api/proposals/{proposal['id']}/actions", json={
                "decision": action, "reason": "改用其他方案",
            }).raise_for_status()
        chapter = self.chapter
        for action in ("approve", "revise", "partial"):
            proposal = self.propose(chapter, self.task_id, title=action, suggested_content="提议的航线" + action)
            payload = {"decision": action, "target_revision": chapter["revision"], "reason": "采用冬季水道" + action}
            if action != "approve":
                payload["content"] = f"  作者定稿：{action}\r\n"
            self.client.post(f"/api/proposals/{proposal['id']}/decision", json=payload).raise_for_status()
            chapter = next(item for item in self.read(self.base)["chapters"] if item["id"] == self.chapter["id"])
        package = self.read(self.base + "/backup")
        novel_id = self.restore({"json": package}, (5, 10))
        records = {row["title"]: row for row in self.stored(novel_id)["decision_records"]}
        self.assertEqual({title: row["status"] for title, row in records.items()}, {
            "approve": "accepted", "partial": "revised", "revise": "revised",
            "supersede": "superseded", "改开北门": "rejected",
        })
        self.assertEqual(records["approve"]["suggested_content"], "提议的航线approve")
        for action in ("revise", "partial"):
            self.assertEqual(records[action]["suggested_content"], f"  作者定稿：{action}\r\n")
        superseded = records["supersede"]
        self.assertEqual((superseded["original_status"], superseded["revision"], superseded["superseded_by_id"]),
                         ("revised", 1, None))
        self.assertEqual(len({record["proposal_id"] for record in records.values()}), 5)
        for record in records.values():
            self.assert_alias(record["proposal_id"], "proposal")
        path = f"/api/novels/{novel_id}/knowledge/search"
        matches = self.read(path, source="decision", q="冬季水道")
        self.assertEqual((matches["novel_id"], matches["engine"], matches["total"]), (novel_id, "fts5", 3))
        self.assertCountEqual([item["id"] for item in matches["items"]],
                              [records[action]["id"] for action in ("approve", "revise", "partial")])
        for item in matches["items"]:
            self.assertEqual((item["type"], item["category"], item["excerpt"]),
                             ("decision", "official", "采用冬季水道" + item["title"]))
        for term in ("改开北门", "改用其他方案", "北堤落锁", "缩短航程", "提议的航线", "作者定稿", "潮汐表有误"):
            with self.subTest(term=term):
                page = self.read(path, source="decision", q=term)
                self.assertEqual((page["engine"], page["total"], page["items"]), ("fts5", 0, []))
        self.assertEqual(self.read(f"/api/novels/{novel_id}/decisions", q="作者定稿")["total"], 2)

    def test_import_rejects_orphans_wrong_types_foreign_owners_and_record_collisions(self):
        other = self.create("/api/novels", title="南港")
        place = self.create(self.base + "/entities", kind="地点", name="船坞", content="维修船只")
        self.create(self.base + "/decisions", **decision("渡口位置", links=[link("chapter", self.chapter)]))
        package = self.read(self.base + "/backup")
        record, = package["decision_records"]
        target, = package["decision_links"]
        for changes in (
            {"novel_id": other["id"]}, {"id": self.chapter["id"]}, {"revision": True}, {"revision": "1"},
            {"revision": 2}, {"origin": "task"}, {"title": "\x00"}, {"reason": " "}, {"status": "rejected"},
            {"original_content": " ", "suggested_content": ""},
            {"proposal_id": identifier("archived-decision-proposal")},
            {"evidence": [evidence("chapter", self.chapter["id"], "北堤落锁")]}, {"task_id": "forbidden"},
        ):
            with self.subTest(record=changes):
                self.assert_invalid(package | {"decision_records": [record | changes]})
        for changes in (
            {"decision_id": "missing"}, {"novel_id": other["id"]}, {"target_id": other["last_chapter_id"]},
            {"target_id": "missing"}, {"target_id": record["id"]}, {"target_type": "task"},
            {"target_type": "plot_node"}, link("character", place), {"target_id": 1}, {"title": "禁止写入"},
            {"target_id": identifier("archived-decision-plot_node")}, {"target_id": "archived-decision-chapter-abc"},
            {"target_id": "archived-decision-chapter-" + "g" * 32},
        ):
            with self.subTest(target=changes):
                self.assert_invalid(package | {"decision_links": [target | changes]})
        self.assert_invalid(package | {"decision_records": [record, record]})
        self.assert_invalid(package | {"decision_records": []}, archive=True)
        self.assert_invalid(package | {"decision_links": [target, target]}, archive=True)
        self.assert_invalid(package | {"decision_links": [
            target | {"target_id": identifier("archived-decision-chapter")} for position in range(51)
        ]})

    def test_import_rejects_inconsistent_provenance_and_malformed_evidence(self):
        self.reject()
        package = self.read(self.base + "/backup")
        record, = package["decision_records"]
        proposal = next(item for item in package["decision_links"] if item["target_type"] == "proposal")
        chapter = next(item for item in package["decision_links"] if item["target_type"] == "chapter")
        self.assert_invalid(package | {"decision_links": [chapter]})
        self.assert_invalid(package | {"decision_links": [proposal, chapter | link("character", self.person)]})
        self.assert_invalid(package | {"decision_records": [record | {"proposal_id": None}]})
        mismatch = record | {"proposal_id": identifier("archived-decision-proposal")}
        self.assert_invalid(package | {"decision_records": [mismatch]})
        duplicate = record | {"id": identifier("decision")}
        self.assert_invalid(package | {
            "decision_records": [record, duplicate],
            "decision_links": package["decision_links"] + [item | {"decision_id": duplicate["id"]}
                                                          for item in package["decision_links"]],
        })
        for replacement in (self.proposal["id"], identifier("archived-decision-task"), self.person["id"]):
            with self.subTest(proposal_id=replacement):
                self.assert_invalid(package | {
                    "decision_records": [record | {"proposal_id": replacement}],
                    "decision_links": [chapter, proposal | {"target_id": replacement}],
                })
        task = record["evidence"][-1]
        for changes in (
            {"source_id": self.task_id}, {"source_id": proposal["target_id"]}, {"source_id": self.note["id"]},
            {"source_type": "proposal"}, {"source_type": "note"}, {"source_id": identifier("archived-decision-note")},
            {"source_type": "chapter", "source_id": self.person["id"]}, {"label": ""}, {"excerpt": "\x00"},
            {"excerpt": 123}, {"excerpt": "潮" * 2001}, {"output": "额外产物"},
        ):
            with self.subTest(evidence=list(changes)):
                self.assert_invalid(package | {"decision_records": [record | {"evidence": [task | changes]}]})
        self.assert_invalid(package | {"decision_records": [record | {"evidence": [task] * 101}]}, archive=True)
        for field in ("proposals", "runs", "tasks"):
            self.assert_invalid(package | {field: [{"id": "forbidden"}]})

    def test_broken_or_cyclic_supersession_chains_are_rejected_in_both_directions(self):
        first = self.create(self.base + "/decisions", **decision("原决定", status="rejected"))
        self.create(f"{self.base}/decisions/{first['id']}/supersede", **decision("替代决定", revision=1))
        package = self.read(self.base + "/backup")
        original, = [item for item in package["decision_records"] if item["title"] == "原决定"]
        successor, = [item for item in package["decision_records"] if item["title"] == "替代决定"]
        for records in (
            [original], [successor], [original, successor | {"supersedes_id": None}],
            [original | {"superseded_by_id": None}, successor], [original | {"revision": 1}, successor],
            [original | {"status": "rejected"}, successor], [original, successor | {"status": "superseded"}],
            [original, successor, successor | {"id": identifier("decision")}],
        ):
            with self.subTest(chain=[(item["status"], item["revision"]) for item in records]):
                self.assert_invalid(package | {"decision_records": records})
        cycle = [original | {"supersedes_id": successor["id"]},
                 successor | {"status": "superseded", "revision": 2, "superseded_by_id": original["id"]}]
        self.assert_invalid(package | {"decision_records": cycle}, archive=True)
        self.restore({"json": package | {"decision_records": [successor, original]}}, (2, 0))

    def assert_export_conflict(self):
        with database_connection(self.path) as connection:
            before = counts(connection)
            for backup_format in ("json", "zip"):
                with self.subTest(backup_format=backup_format):
                    response = self.client.get(self.base + "/backup", params={"format": backup_format})
                    self.assertEqual(response.status_code, 409)
                    self.assertNotIn("北堤落锁", response.text)
                    self.assertEqual(counts(connection), before)

    def test_export_rejects_foreign_targets_wrong_domains_and_foreign_evidence(self):
        rejected = self.reject()
        other = self.create("/api/novels", title="南港")
        other_chapter = self.read(f"/api/novels/{other['id']}")["chapters"][0]
        other_task = self.completed_task(other["id"])
        other_proposal = self.propose(other_chapter, other_task)
        place = self.create(self.base + "/entities", name="海峡", kind="地点", content="航道")
        manual = self.create(self.base + "/decisions", **decision("航行", links=[link("chapter", self.chapter)]))
        for kind, target in (("chapter", other_chapter), ("proposal", other_proposal),
                             ("character", place), ("plot_node", self.note)):
            with self.subTest(kind=kind):
                with database_connection(self.path) as connection:
                    connection.execute("UPDATE decision_links SET target_type=?,target_id=? WHERE decision_id=?",
                                       (kind, target["id"], manual["id"]))
                self.assert_export_conflict()
        with database_connection(self.path) as connection:
            connection.execute("UPDATE decision_links SET target_type='chapter',target_id=? WHERE decision_id=?",
                               (self.chapter["id"], manual["id"]))
        self.read(self.base + "/backup")
        for invalid in (
            json.dumps([evidence("task", other_task, "潮汐表有误")]),
            json.dumps([evidence("chapter", other_chapter["id"], "")]),
            json.dumps([evidence("note", self.person["id"], "")]),
            '[{"source_type":"task","source_id":"lost","label":"原文","label":"重复键"}]',
        ):
            with self.subTest(evidence=invalid):
                with database_connection(self.path) as connection:
                    connection.execute("UPDATE decision_records SET evidence_json=? WHERE id=?",
                                       (invalid, rejected["id"]))
                self.assert_export_conflict()

    def test_orphans_without_local_history_get_distinct_typed_aliases_per_copy(self):
        node = self.create(self.base + "/plot-nodes", title="最后一班船")
        links = [link("chapter", self.chapter), link("plot_node", node)]
        self.create(self.base + "/decisions", **decision("保留", links=links))
        self.create(self.base + "/decisions", **decision("修订", links=links, status="revised"))
        with database_connection(self.path) as connection:
            connection.execute("DELETE FROM chapters WHERE id=?", (self.chapter["id"],))
            connection.execute("DELETE FROM story_plot_nodes WHERE id=?", (node["id"],))
        package = self.read(self.base + "/backup")
        self.assertEqual((package["chapter_archives"], package["plot_node_versions"]), ([], []))
        seen = {self.chapter["id"], node["id"]}
        for document in (package, self.stored(self.restore({"json": package}, (2, 4))),
                         self.stored(self.restore({"json": package}, (2, 4)))):
            for kind in ("chapter", "plot_node"):
                identifiers = [item["target_id"] for item in document["decision_links"] if item["target_type"] == kind]
                self.assertEqual(len(identifiers), 2)
                self.assertEqual(identifiers[0], identifiers[1])
                self.assert_alias(identifiers[0], kind)
                self.assertNotIn(identifiers[0], seen)
                seen.add(identifiers[0])

    def index_state(self, connection):
        keys = connection.execute("SELECT docid,source_id,novel_id FROM decision_records_fts_keys ORDER BY docid")
        hits = connection.execute(
            "SELECT rowid FROM decision_records_fts WHERE decision_records_fts MATCH ? ORDER BY rowid", ("北港路标",),
        )
        return [tuple(row) for row in keys], [row[0] for row in hits]

    def test_link_or_audit_failure_rolls_back_copy_and_fts_inside_outer_transaction(self):
        self.reject()
        self.create(self.base + "/decisions", **decision("北港路标", links=[link("character", self.person)]))
        package = self.read(self.base + "/backup")
        original = self.stored(self.novel["id"])
        for table, condition in (("decision_links", "NEW.target_type='proposal'"),
                                 ("audit_events", "NEW.action='backup.restored'")):
            with self.subTest(table=table), database_connection(self.path) as connection:
                connection.execute(f"CREATE TEMP TRIGGER stop_restore BEFORE INSERT ON {table} WHEN {condition} "
                                   "BEGIN SELECT RAISE(ABORT, 'decision copy blocked'); END")
                connection.execute("INSERT INTO settings(key,value) VALUES (?,?)", (table, "外层事务"))
                before = counts(connection)
                index = self.index_state(connection)
                self.assertEqual((len(index[0]), len(index[1])), (2, 1))
                with self.assertRaisesRegex(sqlite3.IntegrityError, "decision copy blocked"):
                    restore_backup(connection, package)
                self.assertTrue(connection.in_transaction)
                self.assertEqual(connection.execute("SELECT value FROM settings WHERE key=?", (table,)).fetchone()[0],
                                 "外层事务")
                self.assertEqual(counts(connection), before)
                self.assertEqual(self.index_state(connection), index)
                self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.assertEqual(self.stored(self.novel["id"]), original)
        self.restore({"json": package}, (2, 3))

    def test_zip_restore_error_returns_conflict_without_partial_book_or_index(self):
        self.create(self.base + "/decisions", **decision("北港路标", links=[link("chapter", self.chapter)]))
        source = self.stored(self.novel["id"])
        package, options = self.download("zip")
        with database_connection(self.path) as connection:
            before = counts(connection)
            index = self.index_state(connection)
            connection.execute("CREATE TRIGGER reject_link BEFORE INSERT ON decision_links "
                               "BEGIN SELECT RAISE(ABORT, 'blocked link'); END")
        response = self.client.post("/api/backups/restore", **options)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"]["code"], "database_conflict")
        self.assertNotIn("blocked link", response.text)
        with database_connection(self.path) as connection:
            self.assertEqual(counts(connection), before)
            self.assertEqual(self.index_state(connection), index)
            connection.execute("DROP TRIGGER reject_link")
        self.assertEqual(self.read(self.base + "/backup")["decision_records"], package["decision_records"])
        self.assertEqual(self.stored(self.novel["id"]), source)
        self.restore(options, (1, 1))

    def test_missing_decision_table_blocks_v24_but_not_v23(self):
        package = self.read(self.base + "/backup")
        legacy = {key: value for key, value in package.items() if key not in DECISION_FIELDS} | {"version": 23}
        with database_connection(self.path) as connection:
            connection.execute("DROP TABLE decision_links")
        self.assertEqual(self.client.get(self.base + "/backup").status_code, 503)
        self.assertEqual(self.client.post("/api/backups/restore", json=package).status_code, 503)
        restored = self.create("/api/backups/restore", **legacy)
        self.assertNotEqual(restored["id"], self.novel["id"])
        self.assertEqual(len(self.read(f"/api/novels/{restored['id']}")["chapters"]), 2)
