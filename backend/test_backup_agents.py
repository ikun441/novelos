"""v31 portability and authorization tests. Only temporary SQLite databases and fake values."""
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
from unittest.mock import Mock, patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend.app.api.agent_teams import agent_teams_router
from backend.app.api.agents import agent_profiles_router
from backend.app.api.backups import backups_router
from backend.app.api.workflows import workflows_router
from backend.app.api.writing import writing_router
from backend.app.core.database import database_connection, upgrade_database
from backend.app.core.errors import install_error_handlers
from backend.app.core.unit_of_work import UnitOfWork
from backend.app.schemas.writing import RunCreate
from backend.app.services.backup_agents import AGENT_FIELDS, AGENT_TABLES
from backend.app.services.backups import build_archive, build_backup, restore_backup


AGENTS = "/api/agent-studio/agents"
TEAMS = "/api/agent-studio/teams"
COUNTS = {"agent_profiles": 2, "agent_name_conflicts": 1, "agent_placeholders": 1, "agent_teams": 1,
          "agent_team_members": 3, "workflows": 1, "workflow_nodes": 4}
ZIP = {"Content-Type": "application/zip"}


def now():
    return datetime.now(timezone.utc).isoformat()


def counts(connection):
    return {table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in (
        "novels", "chapters", "agent_providers", "runs", "audit_events", *AGENT_TABLES,
        "workflow_runs", "workflow_tasks", "workflow_logs", "agent_project_memories", "agent_long_term_memories",
    )}


class AgentBackupTests(unittest.TestCase):
    template: Path

    @classmethod
    def setUpClass(cls):
        root = tempfile.TemporaryDirectory()
        cls.addClassCleanup(root.cleanup)
        cls.template = Path(root.name) / "template.sqlite3"
        upgrade_database(cls.template)

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / "source.sqlite3"
        shutil.copyfile(self.template, self.path)
        app = FastAPI()
        app.include_router(backups_router(lambda: database_connection(self.path)))
        for router in (agent_profiles_router, agent_teams_router, writing_router):
            app.include_router(router(self.work))
        guard = Mock(side_effect=AssertionError("unexpected runtime operation"))
        self.addCleanup(guard.assert_not_called)
        self.addCleanup(guard.get_for_reference.assert_not_called)
        app.include_router(workflows_router(self.work, guard, guard, guard))
        install_error_handlers(app)
        self.client = self.enterContext(TestClient(app))
        self.book = self.create("/api/novels", title="潮声")["id"]
        self.url = f"/api/novels/{self.book}/backup"

    def work(self):
        return UnitOfWork(self.path, now, lambda prefix: f"{prefix}-{uuid.uuid4().hex}", len)

    def create(self, path, **payload):
        result = self.client.post(path, json=payload)
        self.assertEqual(result.status_code, 201, result.text)
        return result.json()

    def populate(self):
        other = self.create("/api/novels", title="外书")["id"]
        with database_connection(self.path) as db:
            db.execute("INSERT INTO agent_providers (id,name,base_url,model,created_at,updated_at) "
                       "VALUES ('private-provider','私有服务','https://example.invalid/v1','private-model',?,?)",
                       (now(), now()))

        def profile(novel_id, name):
            return self.create(AGENTS, novel_id=novel_id, name=name, role="writer", description="检查角色动机",
                               system_prompt="不可打包的系统指令", behavior_constraints="不可打包的行为",
                               work_goal="不可打包的目标", output_format="不可打包的偏好", failure_policy="retry",
                               model_params={"temperature": 0.36}, model="private-model", provider_id="private-provider",
                               capabilities=["read_chapters", "create_proposal"])["id"]

        self.foreign = profile(other, "外书档案")
        self.shared = profile(None, "全局档案")
        self.first, self.second = profile(self.book, "审稿人"), profile(self.book, "审稿人")
        self.team = self.create(TEAMS, novel_id=self.book, name="核对组", description="核对各章",
                                leader_profile_id=self.shared, members=[
                                    {"profile_id": self.second, "responsibility": "下游", "depends_on": [self.shared]},
                                    {"profile_id": self.first, "responsibility": "上游"},
                                    {"profile_id": self.shared, "responsibility": "复审", "depends_on": [self.first]},
                                ])
        self.flow = self.create(f"/api/novels/{self.book}/workflows", name="校订", description="按章检查",
                                nodes=[
                                    {"id": "find", "title": "按章检索", "kind": "search", "profile_id": self.first,
                                     "keyword": "归港", "x": 128.5, "y": 74},
                                    {"id": "check", "title": "校对", "kind": "agent", "profile_id": self.shared,
                                     "prompt": "核对两章动机", "retries": 1, "timeout_seconds": 99},
                                    {"id": "confirm", "title": "确认", "kind": "approval"},
                                    {"id": "done", "title": "结束", "kind": "end"},
                                ], edges=[{"source": "find", "target": "check"},
                                          {"source": "check", "target": "confirm"},
                                          {"source": "confirm", "target": "done"}])
        with database_connection(self.path) as db:
            db.execute("INSERT INTO agent_long_term_memories(profile_id,content,updated_at) VALUES (?,?,?)",
                       (self.first, "不可打包的长期记忆", now()))
            db.execute("INSERT INTO agent_project_memories(novel_id,profile_id,content,updated_at) VALUES (?,?,?,?)",
                       (self.book, self.first, "不可打包的本书记忆", now()))
            db.execute("INSERT INTO workflow_runs(id,workflow_id,novel_id,workflow_revision,definition_json,"
                       "grants_json,status,created_at,updated_at) VALUES ('private-run',?,?,1,?,?,'paused',?,?)",
                       (self.flow["id"], self.book, "不可打包的运行上下文", "不可打包的权限", now(), now()))

    def package(self):
        return self.client.get(self.url).raise_for_status().json()

    def test_json_and_zip_preserve_structure_without_local_bindings_or_execution(self):
        self.populate()
        source = self.package()
        self.assertEqual(source["version"], 31)
        self.assertCountEqual([row["id"] for row in source["agent_profiles"]], [self.first, self.second])
        slot, = source["agent_placeholders"]
        self.assertEqual(slot, {"id": "unbound-1", "novel_id": self.book})
        self.assertEqual(source["agent_teams"][0]["leader_profile_id"], slot["id"])
        self.assertEqual(source["workflows"][0]["definition"]["nodes"][1]["profile_id"], slot["id"])
        for private in (self.foreign, self.shared, "全局档案", "外书档案", "private-", "不可打包", "example.invalid",
                        "provider_id", "model_params", "session_memory_enabled", "system_prompt", "capabilities",
                        "grants_json", "workflow_runs", "read_chapters", "create_proposal", "temperature"):
            self.assertNotIn(private, json.dumps(source, ensure_ascii=False))
        archive = self.client.get(self.url + "?format=zip").raise_for_status().content
        with zipfile.ZipFile(io.BytesIO(archive)) as zipped:
            self.assertEqual(json.loads(zipped.read("manifest.json"))["project_version"], 31)
            zipped_data = json.loads(zipped.read("project.json"))
            self.assertEqual(zipped_data, source | {"exported_at": zipped_data["exported_at"]})
        seen = {self.book, self.first, self.second, self.shared, self.team["id"], self.flow["id"],
                *(node["id"] for node in self.flow["nodes"])}
        for kind, options in (("json", {"json": source}), ("zip", {"content": archive, "headers": ZIP})):
            if kind == "zip":
                self.path = self.root / "empty.sqlite3"
                shutil.copyfile(self.template, self.path)
            with self.subTest(kind=kind), database_connection(self.path) as db:
                before = counts(db)
                preview = self.client.post("/api/backups/preview", **options).raise_for_status().json()
                self.assertEqual({key: preview[key] for key in COUNTS}, COUNTS)
                self.assertEqual(preview["same_title_count"], 1 if kind == "json" else 0)
                self.assertNotIn("核对两章动机", json.dumps(preview, ensure_ascii=False))
                self.assertEqual(counts(db), before)
                book = self.client.post("/api/backups/restore", **options).raise_for_status().json()["id"]
                self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
                after = counts(db)
                for table in ("agent_providers", "agent_long_term_memories", "agent_project_memories", "runs",
                              "workflow_runs", "workflow_tasks", "workflow_logs"):
                    self.assertEqual(after[table], before[table])
                event = db.execute("SELECT details FROM audit_events WHERE target_id=? AND action='backup.restored'",
                                   (book,)).fetchone()[0]
                self.assertEqual({key: json.loads(event)[key] for key in COUNTS}, COUNTS)
                self.assertNotIn("核对两章动机", event)
                self.check_copy(book, seen)
                if kind == "json":
                    self.assertTrue(self.client.get(AGENTS + "/" + self.shared).json()["enabled"])
                    self.assertEqual(self.client.get(TEAMS + "/" + self.team["id"], params={"novel_id": self.book}).json(),
                                     self.team)

    def check_copy(self, book, seen):
        profiles = {p["id"]: p for p in self.client.get(AGENTS, params={"novel_id": book}).json()
                    if p["novel_id"] == book}
        team, = self.client.get(TEAMS, params={"novel_id": book}).json()
        flows = f"/api/novels/{book}/workflows"
        flow, = self.client.get(flows).json()
        fresh = {book, team["id"], flow["id"], *profiles, *(node["id"] for node in flow["nodes"])}
        self.assertEqual(len(fresh), 10)
        self.assertTrue(fresh.isdisjoint(seen))
        seen.update(fresh)
        self.assertCountEqual(profiles, [member["profile_id"] for member in team["members"]])
        for p in profiles.values():
            for key, value in {"enabled": False, "session_memory_enabled": False, "capabilities": [], "model": None,
                               "provider_id": None, "avatar_url": None, "revision": 1, "work_goal": "",
                               "behavior_constraints": "", "output_format": ""}.items():
                self.assertEqual(p[key], value)
            self.assertFalse(any(p["model_params"].values()))
            self.assertNotIn("不可打包", p["system_prompt"])
        second, first, slot = [member["profile_id"] for member in team["members"]]
        self.assertEqual(team["leader_profile_id"], slot)
        self.assertEqual([member["depends_on"] for member in team["members"]], [[slot], [], [first]])
        self.assertEqual([member["responsibility"] for member in team["members"]], ["下游", "上游", "复审"])
        self.assertEqual([profiles[key]["name"] for key in (first, second, slot)], ["审稿人", "审稿人", "待分配 Agent 1"])
        self.assertEqual(profiles[first]["failure_policy"], "retry")
        self.assertEqual(profiles[first]["description"], "检查角色动机")
        node_ids = {old["id"]: new["id"] for old, new in zip(self.flow["nodes"], flow["nodes"], strict=True)}
        bindings = {self.first: first, self.shared: slot, None: None}
        self.assertEqual(flow["nodes"], [node | {"id": node_ids[node["id"]], "profile_id": bindings[node["profile_id"]]}
                                         for node in self.flow["nodes"]])
        self.assertEqual(flow["edges"], [edge | {"source": node_ids[edge["source"]], "target": node_ids[edge["target"]]}
                                         for edge in self.flow["edges"]])
        runs = f"{flows}/{flow['id']}/runs"
        self.assertEqual(self.client.post(runs, json={"revision": 1, "confirm_run": True}).status_code, 422)
        self.assertEqual(self.client.get(runs).json(), [])
        with self.assertRaises(HTTPException) as blocked, self.work() as work:
            work.runs.create(RunCreate(novel_id=book, prompt="核对", team_id=team["id"]), "model")
        self.assertEqual(blocked.exception.status_code, 422)
        self.assertIn("停用", blocked.exception.detail)
        copied = self.client.get(f"/api/novels/{book}/backup").raise_for_status().json()
        self.assertEqual(len(copied["agent_profiles"]), 3)
        self.assertEqual(copied["agent_placeholders"], [])
        reviewed = self.client.put(f"{AGENTS}/{first}", params={"novel_id": book}, json={
            "revision": 1, "name": "校订员", "role": "writer", "system_prompt": "已核对的本机指令", "enabled": True,
        }).raise_for_status().json()
        self.assertTrue(reviewed["enabled"])
        self.assertEqual(reviewed["capabilities"], [])
        self.assertFalse(self.client.get(AGENTS + "/" + slot).json()["enabled"])

    def assert_rejected(self, package, *, archive=False):
        options = {"headers": ZIP, "content": build_archive(package)} if archive else {"json": package}
        with database_connection(self.path) as db:
            before = counts(db)
            for action in ("preview", "restore"):
                response = self.client.post("/api/backups/" + action, **options)
                self.assertEqual(response.status_code, 422, response.text[:240])
                self.assertNotIn("不可打包", response.text)
            self.assertEqual(counts(db), before)

    def test_version_gate_and_legacy_copies(self):
        source = self.package()
        legacy = {key: value for key, value in source.items() if key not in AGENT_FIELDS}
        for version in range(1, 31):
            with self.subTest(version=version):
                data = legacy | {"version": version}
                preview = self.client.post("/api/backups/preview", json=data).raise_for_status().json()
                self.assertTrue(all(preview[field] == 0 for field in COUNTS))
                restored = self.create("/api/backups/restore", **data)
                self.assertNotEqual(restored["id"], self.book)
        for key in AGENT_FIELDS:
            with self.subTest(key=key):
                self.assert_rejected({k: v for k, v in source.items() if k != key})
                self.assert_rejected(source | {key: None})
        self.populate()
        current = self.package()
        self.assert_rejected(current | {"version": 30}, archive=True)
        self.assert_rejected(current | {"version": 32})

    def test_malformed_graph_ownership_collisions_and_private_fields_are_rejected_before_writes(self):
        self.populate()
        source = self.package()
        profile = source["agent_profiles"][0]
        team = source["agent_teams"][0]
        second, first, slot = team["members"]
        workflow = source["workflows"][0]
        draft = workflow["definition"]
        for record in (profile, team, workflow, source["agent_placeholders"][0]):
            with patch.dict(record, novel_id="other-book"):
                self.assert_rejected(source)
        for record, changes in (
            (profile, {"name": "  ", "role": "\0", "description": "https://example.invalid/不可打包",
                       "id": source["chapters"][0]["id"], "failure_policy": "allow", "enabled": True,
                       "model": "不可打包", "capabilities": ["read_world"], "provider_id": None,
                       "session_memory_enabled": True, "system_prompt": "不可打包", "work_goal": "不可打包",
                       "avatar_url": "不可打包", "model_params": {}, "api_key": "不可打包"}),
            (team, {"leader_profile_id": self.foreign, "id": profile["id"], "members": [], "revision": True}),
            (first, {"profile_id": second["profile_id"], "position": True, "depends_on": [self.second],
                     "responsibility": "API_KEY=不可打包", "profile_novel_id": self.book}),
            (second, {"depends_on": [self.first, self.first], "position": 4, "profile_id": self.foreign}),
            (slot, {"depends_on": [self.shared], "profile_id": self.shared}),
            (source["agent_placeholders"][0], {"id": self.shared, "name": "不可打包"}),
            (workflow, {"id": team["id"], "grants_json": "不可打包", "run": {}}),
            (draft, {"nodes": [], "edges": [], "tasks": [], "context": "不可打包"}),
            (draft["nodes"][1], {"profile_id": self.shared, "id": "find", "prompt": "Bearer 不可打包",
                                "kind": "tool", "tool_request": {}, "timeout_seconds": False}),
            (draft["edges"][1], {"target": "find", "source": "nonexistent", "branch": "no"}),
        ):
            for key, value in changes.items():
                with self.subTest(key=key), patch.dict(record, {key: value}):
                    self.assert_rejected(source)
        self.assert_rejected(source | {"agent_profiles": [profile, profile]}, archive=True)
        self.assert_rejected(source | {"agent_placeholders": []}, archive=True)
        self.assert_rejected(source | {"workflows": [], "agent_teams": []})

    def test_export_reads_no_agent_secrets_sessions_or_runtime_tables(self):
        self.populate()
        allowed = {
            "agent_profiles": {"id", "novel_id", "name", "role", "description", "failure_policy"},
            "agent_teams": {"id", "novel_id", "name", "description", "leader_profile_id"},
            "agent_team_members": {"team_id", "profile_id", "novel_id", "profile_novel_id", "position",
                                   "depends_on_json", "responsibility"},
            "workflows": {"id", "novel_id", "definition_json"},
        }

        def authorize(action, table, column, *_):
            if action == sqlite3.SQLITE_READ and (
                table.startswith(("agent_", "workflow")) or table in ("runs", "tasks", "settings")
            ) and column not in allowed.get(table, set()):
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        with database_connection(self.path) as db:
            db.set_authorizer(authorize)
            self.assertEqual(len(build_backup(db, self.book)["agent_profiles"]), 2)

    def test_damaged_storage_and_cross_book_bindings_fail_without_echo_or_export_audit(self):
        self.populate()
        source = self.package()
        definition = source["workflows"][0]["definition"]
        with database_connection(self.path) as db:
            before = counts(db)
            stored = db.execute("SELECT definition_json FROM workflows").fetchone()[0]
        for raw in (stored.replace(self.first, self.foreign), stored.replace(self.first, "deleted"),
                    '{"name":"不可打包",' + stored[1:], "[", "[" * 2000 + "]" * 2000,
                    json.dumps(definition | {"grants_json": "不可打包"}),
                    stored.replace("核对两章动机", "https://example.invalid/不可打包")):
            with self.subTest(length=len(raw)), database_connection(self.path) as db:
                db.execute("UPDATE workflows SET definition_json=?", (raw,))
                db.commit()
                self.assert_invalid_export()
        with database_connection(self.path) as db:
            db.execute("UPDATE workflows SET definition_json=?", (stored,))
            db.execute("UPDATE agent_team_members SET profile_novel_id=NULL WHERE profile_id=?", (self.first,))
        self.assert_invalid_export()
        with database_connection(self.path) as db:
            db.execute("UPDATE agent_team_members SET profile_novel_id=? WHERE profile_id=?", (self.book, self.first))
            db.execute("UPDATE agent_team_members SET depends_on_json=? WHERE profile_id=?",
                       (json.dumps([self.second]), self.first))
        self.assert_invalid_export()
        with database_connection(self.path) as db:
            self.assertEqual(counts(db), before)

    def assert_invalid_export(self):
        for kind in ("json", "zip"):
            response = self.client.get(self.url, params={"format": kind})
            self.assertEqual(response.status_code, 409)
            self.assertNotIn("不可打包", response.text)

    def test_restore_rollback_includes_teams_members_workflows_and_audit(self):
        self.populate()
        source = self.package()
        for table in (*AGENT_TABLES, "audit_events"):
            with self.subTest(table=table), database_connection(self.path) as db:
                db.execute(f"CREATE TEMP TRIGGER fail_restore BEFORE INSERT ON {table} "
                           "BEGIN SELECT RAISE(ABORT, 'stop'); END")
                db.execute("INSERT INTO settings (key,value) VALUES (?, 'outer transaction')", (table,))
                before = counts(db)
                with self.assertRaises(sqlite3.IntegrityError):
                    restore_backup(db, source)
                self.assertEqual(counts(db), before)
                self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
                self.assertEqual(db.execute("SELECT value FROM settings WHERE key=?", (table,)).fetchone()[0],
                                 "outer transaction")

    def test_missing_migration_does_not_break_legacy_restore(self):
        current = self.package()
        old = {key: value for key, value in current.items() if key not in AGENT_FIELDS} | {"version": 30}
        with database_connection(self.path) as db:
            db.execute("DROP TABLE agent_team_members")
        self.assertEqual(self.client.get(self.url).status_code, 503)
        self.assertEqual(self.client.post("/api/backups/restore", json=current).status_code, 503)
        self.assertNotEqual(self.create("/api/backups/restore", **old)["id"], self.book)

    def test_workflow_without_agents_preserves_conditional_edges_and_never_schedules(self):
        flow = self.create(f"/api/novels/{self.book}/workflows", name="作者核对", nodes=[
            {"id": "start", "title": "请作者确认", "kind": "approval"},
            {"id": "check", "title": "有结论", "kind": "condition", "condition": "nonempty"},
            {"id": "note", "title": "记录", "kind": "report"},
            {"id": "done", "title": "结束", "kind": "end"},
        ], edges=[{"source": "start", "target": "check"},
                  {"source": "check", "target": "note", "branch": "yes"},
                  {"source": "check", "target": "done", "branch": "no"},
                  {"source": "note", "target": "done"}])
        data = self.package()
        self.assertEqual(data["agent_profiles"], [])
        self.assertEqual(data["agent_placeholders"], [])
        target = self.create("/api/backups/restore", **data)["id"]
        copied, = self.client.get(f"/api/novels/{target}/workflows").json()
        self.assertNotEqual(copied["id"], flow["id"])
        ids = [node["id"] for node in copied["nodes"]]
        self.assertEqual([(edge["source"], edge["target"], edge["branch"]) for edge in copied["edges"]], [
            (ids[0], ids[1], "always"), (ids[1], ids[2], "yes"), (ids[1], ids[3], "no"), (ids[2], ids[3], "always"),
        ])
        self.assertEqual(self.client.get(f"/api/novels/{target}/workflows/{copied['id']}/runs").json(), [])
        data["workflows"][0]["definition"]["edges"][1]["branch"] = "no"
        self.assert_rejected(data, archive=True)

    def test_author_can_exclude_agent_structure_without_losing_the_book(self):
        self.populate()
        original = self.package()
        with database_connection(self.path) as db:
            db.execute("UPDATE agent_profiles SET description='https://offline.invalid' WHERE id=?", (self.first,))
        self.assertEqual(self.client.get(self.url).status_code, 409)
        self.assertEqual(self.client.get(self.url + "?include_agents=invalid").status_code, 422)
        for kind in ("json", "zip"):
            with self.subTest(kind=kind), patch("backend.app.services.backups.read_agents") as read:
                result = self.client.get(self.url + "?include_agents=false&format=" + kind).raise_for_status()
                read.assert_not_called()
                if kind == "zip":
                    with zipfile.ZipFile(io.BytesIO(result.content)) as archive:
                        data = json.loads(archive.read("project.json"))
                else:
                    data = result.json()
                self.assertEqual(data["novel"], original["novel"])
                self.assertEqual(data["chapters"], original["chapters"])
                for field in AGENT_FIELDS:
                    self.assertEqual(data[field], [])
                target = self.create("/api/backups/restore", **data)["id"]
                self.assertNotEqual(self.book, target)
                with database_connection(self.path) as db:
                    for table in AGENT_TABLES:
                        self.assertEqual(db.execute(f"SELECT count(*) FROM {table} WHERE novel_id=?", (target,)).fetchone()[0], 0)

    def test_connection_text_is_refused_in_every_portable_domain(self):
        self.populate()
        source = self.package()
        for record, field, value in (
            (source["agent_profiles"][0], "description", "不可打包 sk-test-placeholder"),
            (source["agent_profiles"][1], "name", "不可打包 api-key：placeholder"),
            (source["agent_teams"][0], "description", "不可打包 wss://example.invalid"),
            (source["agent_teams"][0]["members"][0], "responsibility", "不可打包 secret=placeholder"),
            (source["workflows"][0]["definition"]["nodes"][0], "keyword", "不可打包 example.invalid/path"),
            (source["workflows"][0]["definition"]["nodes"][1], "prompt", "不可打包 Authorization: abc"),
        ):
            with self.subTest(field=field), patch.dict(record, {field: value}):
                self.assert_rejected(source)
        with database_connection(self.path) as db:
            db.execute("UPDATE agent_profiles SET description='不可打包 Bearer fake-token' WHERE id=?", (self.first,))
        self.assert_invalid_export()
