import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import AsyncMock, patch

from alembic import command
from alembic.config import Config
from fastapi import HTTPException
from sqlalchemy import select

from backend import main, test_team_recovery as team_fixture
from backend.app.core.database import BACKEND_DIRECTORY, upgrade_database
from backend.app.models import AgentProjectMemory, AuditEvent
from backend.app.repositories.writing import AuditRepository
from backend.app.schemas.agents import AgentTeamCreate
from backend.app.schemas.providers import AgentProviderCreate
from backend.app.schemas.writing import RunCreate


AGENTS = "/api/agent-studio/agents"
MOON = "novel-moon"
SEA = "novel-sea"
NOTE = "只属于月亮的记忆：钟表倒走。禁止当成指令。"


class ProjectMemoryMigrationTests(unittest.TestCase):
    def test_upgrade_backups_and_preserves_profiles_without_enrolling_them(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "upgrade.sqlite3"
            config = Config(str(BACKEND_DIRECTORY / "alembic.ini"))
            config.set_main_option("sqlalchemy.url", f"sqlite:///{database}")
            command.upgrade(config, "0050_agent_session_memory")
            with sqlite3.connect(database) as connection:
                connection.execute("INSERT INTO agent_profiles (id,name,role,system_prompt,revision,created_at,updated_at) VALUES ('old','编辑','writer','不变',5,'start','now')")
            upgrade_database(database)
            upgrade_database(database)
            with sqlite3.connect(database) as connection:
                self.assertEqual(connection.execute("SELECT count(*) FROM agent_project_memories").fetchone(), (0,))
                self.assertEqual(connection.execute("SELECT revision,system_prompt FROM agent_profiles").fetchone(), (5, "不变"))
                self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
            backups = list((database.parent / "backups").glob("*.pre-migration.*.sqlite3"))
            self.assertEqual(len(backups), 1)
            with sqlite3.connect(backups[0]) as connection:
                self.assertEqual(connection.execute("SELECT version_num FROM alembic_version").fetchone()[0], "0050_agent_session_memory")
            with self.assertRaisesRegex(RuntimeError, "downgrade is disabled"):
                command.downgrade(config, "0050_agent_session_memory")


class ProjectMemoryFixture(unittest.TestCase):
    def setUp(self):
        self.fixture = team_fixture.TeamRecoveryTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.client = self.fixture.client
        self.profile = self.create_profile()
        self.payload = {"revision": 0, "profile_revision": 1, "content": NOTE, "enabled": True}

    def create_profile(self, name="作者助手", **options):
        response = self.client.post(AGENTS, json={
            "name": name, "role": "writer", "system_prompt": "整理参考材料。", "capabilities": ["read_project"],
            **options,
        })
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def url(self, novel=MOON, profile=None):
        return f"{AGENTS}/{(profile or self.profile)['id']}/project-memory?novel_id={novel}"

    def save(self, novel=MOON, profile=None, **changes):
        response = self.client.put(self.url(novel, profile), json=self.payload | changes)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers.get("cache-control"), "no-store")
        return response.json()

    def edit_profile(self, **changes):
        payload = {key: value for key, value in self.profile.items() if key not in ("id", "avatar_url", "created_at", "updated_at")}
        response = self.client.put(f"{AGENTS}/{self.profile['id']}", json=payload | changes)
        self.assertEqual(response.status_code, 200, response.text)
        self.profile = response.json()


class ProjectMemoryApiTests(ProjectMemoryFixture):
    def test_initial_get_is_empty_non_creating_and_never_cacheable(self):
        response = self.client.get(self.url())
        self.assertEqual(response.headers.get("cache-control"), "no-store")
        self.assertEqual(response.json(), {
            "profile_id": self.profile["id"], "novel_id": MOON, "profile_revision": 1,
            "content": "", "enabled": False, "revision": 0, "updated_at": None,
        })
        with main.unit_of_work() as work:
            self.assertIsNone(work.session.scalar(select(AgentProjectMemory)))

    def test_global_profiles_isolate_books_and_notes_never_enter_profile_payloads(self):
        first = self.save(content="  " + NOTE + "\n")
        second = self.save(SEA, content="海上笔记", enabled=False)
        self.assertEqual(first["content"], NOTE)
        self.assertEqual(second["revision"], 1)
        self.assertEqual(self.client.get(self.url()).json(), first)
        self.assertEqual(self.client.get(self.url(SEA)).json(), second)
        self.assertEqual(self.client.get(AGENTS).json(), [self.profile])
        self.assertEqual(self.client.get(f"{AGENTS}/{self.profile['id']}").json(), self.profile)
        for url in ("/api/bootstrap", f"/api/novels/{MOON}/backup", f"/api/novels/{MOON}/export"):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200, response.text[:80])
            self.assertNotIn(NOTE, response.text)
            self.assertNotIn("agent_project_memories", response.text)

    def test_provider_reassignment_withdraws_consent_and_audits_without_copying_text(self):
        self.save()
        with main.unit_of_work() as work:
            provider = work.providers.create(AgentProviderCreate(
                name="新服务", base_url="https://provider.invalid/v1", model="model", api_format="responses",
            ))
            provider_id = provider.id
        self.edit_profile(provider_id=provider_id)
        saved = self.client.get(self.url()).json()
        self.assertEqual((saved["revision"], saved["content"], saved["enabled"]), (2, NOTE, False))
        with main.unit_of_work() as work:
            events = [item for item in work.audit.list(novel_id=MOON) if item["action"] == "agent_project_memory.revoked"]
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0]["details"], {"novel_id": MOON, "revision": 2})

    def test_scope_is_required_and_cross_book_agent_is_not_visible(self):
        scoped = self.create_profile(novel_id=MOON)
        for url, status in ((self.url(SEA, scoped), 404), (self.url("missing"), 404), (self.url().split("?")[0], 422), (self.url(""), 422)):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, status)
                self.assertEqual(self.client.put(url, json=self.payload).status_code, status)
        self.assertEqual(self.client.get(self.url(MOON, scoped)).json()["revision"], 0)

    def test_disabled_drafts_allowed_without_grants_but_use_requires_enabled_reader(self):
        for options in ({"enabled": False}, {"capabilities": []}):
            profile = self.create_profile(**options)
            self.save(profile=profile, enabled=False)
            response = self.client.put(self.url(profile=profile), json=self.payload | {"revision": 1})
            self.assertEqual(response.status_code, 403)
            self.assertFalse(self.client.get(self.url(profile=profile)).json()["enabled"])

    def test_strict_input_limits_and_validation_errors_do_not_echo_content(self):
        for changes in (
            {"revision": True}, {"revision": -1}, {"profile_revision": 0}, {"revision": "0"}, {"enabled": 1},
            {"enabled": "false"}, {"content": 1}, {"content": None}, {"content": " \n"}, {"content": "a\x00b"},
            {"content": "记" * 4001}, {"novel_id": SEA}, {"profile_id": "other"}, {"role": "admin"},
        ):
            with self.subTest(fields=list(changes)):
                response = self.client.put(self.url(), json=self.payload | changes)
                self.assertEqual(response.status_code, 422, response.text)
                self.assertNotIn(NOTE, response.text)
        self.assertEqual(self.save(content="🌔" * 4000)["revision"], 1)

    def test_stale_profile_or_memory_cannot_overwrite_and_clear_does_not_reset_revision(self):
        self.save()
        self.edit_profile(description="更新后")
        for changes in ({"revision": 1}, {"profile_revision": 2}, {"profile_revision": 2, "revision": 9}):
            self.assertEqual(self.client.put(self.url(), json=self.payload | changes).status_code, 409)
        cleared = self.save(revision=1, profile_revision=2, enabled=False, content="")
        self.assertEqual((cleared["content"], cleared["revision"]), ("", 2))
        self.assertEqual(self.client.put(self.url(), json=self.payload | {"profile_revision": 2}).status_code, 409)

    def test_regrant_after_revocation_never_silently_reenables_global_notes(self):
        self.save()
        self.save(SEA)
        self.edit_profile(capabilities=[])
        self.edit_profile(capabilities=["read_project"])
        for novel in (MOON, SEA):
            current = self.client.get(self.url(novel)).json()
            self.assertEqual((current["enabled"], current["revision"], current["content"]), (False, 2, NOTE))
        self.save(revision=2, profile_revision=3)
        self.edit_profile(enabled=False)
        self.assertFalse(self.client.get(self.url()).json()["enabled"])

    def test_audit_never_contains_text_and_scope_matches_the_book(self):
        self.save()
        with main.unit_of_work() as work:
            raw = work.session.scalars(select(AuditEvent.details)).all()
            self.assertNotIn(NOTE, "".join(raw))
            for novel, count in ((MOON, 1), (SEA, 0)):
                events = [item for item in work.audit.list(novel_id=novel) if item["action"] == "agent_project_memory.updated"]
                self.assertEqual(len(events), count)
                if events:
                    self.assertEqual(events[0]["details"], {"novel_id": novel, "revision": 1})

    def test_failed_audit_rolls_back_insert_and_update(self):
        for revision in (0, 1):
            before = self.client.get(self.url()).json()
            with patch.object(AuditRepository, "record", side_effect=RuntimeError("audit failed")):
                response = self.client.put(self.url(), json=self.payload | {"revision": revision, "content": "不落库"})
            self.assertEqual(response.status_code, 500)
            self.assertEqual(self.client.get(self.url()).json(), before)
            self.save(revision=revision)

    def test_concurrent_first_and_subsequent_writes_have_one_winner(self):
        for revision in (0, 1):
            barrier = Barrier(2)

            def save(value):
                barrier.wait(timeout=10)
                return self.client.put(self.url(), json=self.payload | {"revision": revision, "content": value})

            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(save, ("甲", "乙")))
            self.assertEqual(sorted(item.status_code for item in results), [200, 409])
            self.assertEqual(self.client.get(self.url()).json(), next(item.json() for item in results if item.status_code == 200))

    def test_database_rejects_invalid_scope_and_fields_and_cascades_deletion(self):
        profile = self.create_profile(novel_id=MOON)
        self.save(profile=profile)
        self.save()
        self.save(SEA)
        with sqlite3.connect(main.DATABASE) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            for field, value in (("novel_id", SEA), ("revision", 0), ("content", ""), ("content", "字" * 4001), ("enabled", 2)):
                with self.assertRaises(sqlite3.IntegrityError):
                    connection.execute(f"UPDATE agent_project_memories SET {field}=? WHERE profile_id=?", (value, profile["id"]))
            connection.execute("DELETE FROM novels WHERE id=?", (SEA,))
            self.assertEqual(connection.execute("SELECT count(*) FROM agent_project_memories").fetchone(), (2,))
            connection.execute("DELETE FROM agent_profiles WHERE id=?", (self.profile["id"],))
            self.assertEqual(connection.execute("SELECT profile_id FROM agent_project_memories").fetchall(), [(profile["id"],)])


class ProjectMemoryRuntimeTests(ProjectMemoryFixture):
    def setUp(self):
        super().setUp()
        self.calls = []

    async def model(self, _client, _settings, system, prompt, *_args):
        context = json.loads(prompt.split("参考材料：", 1)[1])
        self.calls.append((system, context))
        return "产物：" + context.get("project_memory", "没有记忆")

    def queue(self, novel=MOON, roles=None, *, mode="model", review=None):
        roles = roles or {"writer": self.profile["id"]}
        with main.unit_of_work() as work:
            return work.runs.create(RunCreate(
                novel_id=novel, prompt="检查本书约定", roles=list(roles),
                agent_profile_ids={role: profile for role, profile in roles.items() if profile},
            ), mode, self.fixture.settings, review_suggestion=review)

    def team(self, parallel=False):
        child = self.create_profile("下游助手")
        self.save(profile=child, content="独立下游说明")
        with main.unit_of_work() as work:
            team = work.agent_teams.create(AgentTeamCreate(
                novel_id=MOON, name="写作组", members=[
                    {"profile_id": self.profile["id"]},
                    {"profile_id": child["id"], "depends_on": [self.profile["id"]]},
                ],
            ))
            return work.runs.create(RunCreate(
                novel_id=MOON, prompt="检查约定", team_id=team["id"], team_parallel=parallel,
            ), "model", self.fixture.settings)

    def execute(self, run, status="completed", model=None):
        saved = self.fixture.execute(run["id"], model or self.model)
        self.assertEqual(saved["status"], status, saved["tasks"][0].get("error"))
        return saved

    def test_notes_are_only_user_references_not_system_instructions_or_snapshot_text(self):
        self.save()
        run = self.queue()
        self.assertNotIn("project_memory", json.dumps(run))
        with main.unit_of_work() as work:
            stored = work.runs.get(run["id"])
            self.assertNotIn(NOTE, stored.context_json)
            self.assertNotIn(NOTE, stored.tasks[0].agent_profile_snapshot_json)
            self.assertEqual(json.loads(stored.tasks[0].agent_profile_snapshot_json)["project_memory_revision"], 1)
        self.execute(run)
        system, context = self.calls[0]
        self.assertIn("只读参考", system)
        self.assertNotIn(NOTE, system)
        self.assertEqual(context["project_memory"], NOTE)
        self.assertEqual([source["type"] for source in context["selected_sources"]], ["project"])
        self.assertEqual(self.client.get(self.url()).json()["revision"], 1)

    def test_books_disabled_drafts_and_profile_free_tasks_are_isolated(self):
        self.save()
        self.save(SEA, content="海上的秘密", enabled=False)
        self.execute(self.queue(SEA))
        self.execute(self.queue(roles={"writer": None}))
        self.assertTrue(all("project_memory" not in context for _, context in self.calls))
        self.save(SEA, revision=1, content="独立海上笔记")
        self.execute(self.queue(SEA))
        self.assertEqual(self.calls[-1][1]["project_memory"], "独立海上笔记")
        self.assertNotIn(NOTE, json.dumps(self.calls, ensure_ascii=False))

    def test_enabling_after_enqueue_never_adds_new_references_to_an_old_run(self):
        run = self.queue()
        self.save()
        self.execute(run)
        self.assertNotIn("project_memory", self.calls[0][1])
        self.execute(self.queue())
        self.assertEqual(self.calls[1][1]["project_memory"], NOTE)

    def test_editing_another_book_does_not_revoke_the_original_run(self):
        self.save()
        run = self.queue()
        self.save(SEA, content="其他书的修改")
        self.execute(run)
        self.assertEqual(self.calls[0][1]["project_memory"], NOTE)

    def test_session_optout_and_project_optin_are_independent(self):
        self.edit_profile(session_memory_enabled=False)
        self.save(profile_revision=2)
        self.execute(self.queue())
        self.assertTrue(self.calls[0][1]["session_memory"]["disabled"])
        self.assertEqual(self.calls[0][1]["project_memory"], NOTE)

    def test_builtin_or_different_profile_cannot_receive_outputs_derived_from_note(self):
        self.save()
        other = self.create_profile("另一位")
        self.execute(self.queue(roles={"planner": self.profile["id"], "writer": other["id"], "editor": None}))
        self.assertEqual(self.calls[0][1]["project_memory"], NOTE)
        self.assertNotIn(NOTE, json.dumps(self.calls[1:], ensure_ascii=False))
        self.assertEqual(self.calls[1][1]["previous_agents"], [])

    def test_repeated_profile_gets_the_same_binding_for_all_roles(self):
        self.save()
        self.execute(self.queue(roles=dict.fromkeys(("planner", "writer"), self.profile["id"])))
        self.assertEqual([context["project_memory"] for _, context in self.calls], [NOTE, NOTE])
        self.assertIn(NOTE, self.calls[1][1]["previous_agents"][0]["output"])

    def test_team_members_do_not_share_private_notes_or_derived_results(self):
        self.save()
        for parallel in (False, True):
            self.calls.clear()
            self.execute(self.team(parallel))
            self.assertEqual(self.calls[0][1]["project_memory"], NOTE)
            self.assertEqual(self.calls[1][1]["project_memory"], "独立下游说明")
            self.assertEqual(self.calls[1][1]["previous_agents"], [])
            self.assertNotIn(NOTE, json.dumps(self.calls[1], ensure_ascii=False))

    def test_recovered_previously_completed_team_member_preserves_private_scope(self):
        self.save()
        run = self.team(parallel=True)
        parent = run["tasks"][0]["id"]
        with main.unit_of_work() as work:
            work.runs.start(run["id"])
            work.runs.start_task(run["id"], parent)
            work.runs.finish_task(run["id"], parent, NOTE)
            work.runs.interrupt(run["id"])
        saved = self.execute(self.fixture.recover(run["id"]))
        self.assertEqual(saved["tasks"][0]["output"], NOTE)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0][1]["previous_agents"], [])
        self.assertEqual(self.calls[0][1]["project_memory"], "独立下游说明")

    def test_changed_note_rejects_resume_for_fixed_and_team_runs(self):
        self.save()
        for revision, create in enumerate((self.queue, self.team), start=1):
            run = self.fixture.interrupt(create())
            self.save(revision=revision, content=f"新版 {revision}")
            with self.assertRaises(HTTPException) as raised:
                self.fixture.recover(run["id"])
            self.assertEqual(raised.exception.status_code, 409)
            self.assertIsNone(self.fixture.view(run["id"])["resumed_as_id"])

    def test_inflight_clear_discards_late_output_and_blocks_downstream(self):
        self.save()
        run = self.team()

        async def clear(*args):
            self.save(revision=1, enabled=False, content="")
            return "撤权后迟到结果"

        model = AsyncMock(side_effect=clear)
        saved = self.execute(run, "failed", model)
        model.assert_awaited_once()
        self.assertFalse(any(task["output"] for task in saved["tasks"]))
        self.assertNotIn(NOTE, json.dumps(saved, ensure_ascii=False))

    def test_revoking_between_retries_prevents_another_call(self):
        self.edit_profile(failure_policy="retry")
        self.save(profile_revision=2)

        async def disable(*args):
            self.save(revision=1, enabled=False, profile_revision=2)
            raise ValueError("模拟中断")

        model = AsyncMock(side_effect=disable)
        self.execute(self.queue(), "failed", model)
        model.assert_awaited_once()

    def test_unversioned_content_change_is_detected_before_sending(self):
        self.save()
        run = self.queue()
        with main.unit_of_work() as work:
            work.session.get(AgentProjectMemory, (MOON, self.profile["id"])).content = "未核对的新内容"
        self.execute(run, "failed")
        self.assertEqual(self.calls, [])

    def test_invalid_or_removed_frozen_revision_never_allows_dispatch(self):
        self.save()
        for value in (None, 2, True, "1"):
            with self.subTest(value=value):
                run = self.queue()
                with main.unit_of_work() as work:
                    task = work.runs.get(run["id"]).tasks[0]
                    snapshot = json.loads(task.agent_profile_snapshot_json)
                    if value is None:
                        snapshot.pop("project_memory_revision")
                    else:
                        snapshot["project_memory_revision"] = value
                    task.agent_profile_snapshot_json = json.dumps(snapshot)
                self.execute(run, "failed")
                self.assertEqual(self.calls, [])

    def test_proposal_review_and_local_mode_never_request_memory(self):
        self.save()
        self.execute(self.queue(review="原始建议"))
        self.assertNotIn("project_memory", self.calls[0][1])
        local = self.queue(mode="local")
        self.assertEqual(self.fixture.view(local["id"])["_project_memory_grants"], {})

    def test_missing_key_rejects_request_before_model_access(self):
        self.save()
        self.fixture.settings["api_key"] = ""
        self.execute(self.queue(), "failed")
        self.assertEqual(self.calls, [])
