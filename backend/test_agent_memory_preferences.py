import asyncio
import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import AsyncMock, Mock, patch

from alembic import command
from alembic.config import Config
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import select

from backend import main, test_agent_profiles as profile_fixture, test_team_recovery as team_fixture
from backend import test_blueprint_api as blueprint_fixture, test_reports as report_fixture
from backend import test_workflow_api as workflow_fixture
from backend.app.core.database import BACKEND_DIRECTORY, upgrade_database
from backend.app.models import Task, WorkflowRun
from backend.app.repositories.writing import AuditRepository
from backend.app.schemas.agents import AgentProfileCreate
from backend.app.schemas.writing import RunCreate
from backend.app.schemas.workflows import WorkflowStart
from backend.app.services.workflow_actions import start_workflow
from backend.app.services.workflow_runtime import execute_workflow
from backend.app.services.agent_session_memory import bounded_session_outputs


def editable(profile):
    return {key: value for key, value in profile.items() if key not in ("id", "avatar_url", "created_at", "updated_at")}


class AgentMemoryPreferenceContractTests(unittest.TestCase):
    def test_schema_defaults_to_enabled_and_accepts_only_actual_booleans(self):
        payload = {"name": "检查员", "role": "writer", "system_prompt": "检查材料"}
        self.assertIs(AgentProfileCreate(**payload).session_memory_enabled, True)
        for value in (True, False):
            self.assertIs(AgentProfileCreate(**payload, session_memory_enabled=value).session_memory_enabled, value)
        for value in (None, 0, 1, "true", "false", [], {}):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                AgentProfileCreate(**payload, session_memory_enabled=value)

    def test_disabled_budget_has_no_text_names_or_counts_of_available_outputs(self):
        original = [{"agent": "不应附带的名称", "output": "不应附带的内容"}]
        result, metadata = bounded_session_outputs(original, enabled=False)
        self.assertEqual(result, [])
        self.assertEqual(metadata, {"included_count": 0, "omitted_count": 0, "truncated_count": 0, "output_characters": 0, "disabled": True})
        self.assertEqual(original, [{"agent": "不应附带的名称", "output": "不应附带的内容"}])

    def test_budget_switch_and_internal_shapes_are_strict_even_when_disabled(self):
        for value in (None, 0, 1, "false"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                bounded_session_outputs([], enabled=value)
        for value in (None, {}, [{}]):
            with self.subTest(value=value), self.assertRaises(ValueError):
                bounded_session_outputs(value, enabled=False)

    def test_migration_preserves_old_profiles_with_enabled_default_and_blocks_invalid_storage(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "legacy.sqlite3"
            config = Config(str(BACKEND_DIRECTORY / "alembic.ini"))
            config.set_main_option("sqlalchemy.url", f"sqlite:///{database}")
            command.upgrade(config, "0049_agent_avatars")
            with sqlite3.connect(database) as connection:
                connection.execute("INSERT INTO agent_profiles (id,name,role,system_prompt,revision,created_at,updated_at) VALUES ('old','旧助手','writer','保留原指令',7,'created','updated')")
            upgrade_database(database)
            upgrade_database(database)
            with sqlite3.connect(database) as connection:
                self.assertEqual(connection.execute("SELECT session_memory_enabled,revision,system_prompt,created_at,updated_at FROM agent_profiles").fetchone(), (1, 7, "保留原指令", "created", "updated"))
                for value in (None, 2, -1, "false"):
                    with self.assertRaises(sqlite3.IntegrityError):
                        connection.execute("UPDATE agent_profiles SET session_memory_enabled=?", (value,))
                self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
            backups = list((database.parent / "backups").glob("*.pre-migration.*.sqlite3"))
            self.assertEqual(len(backups), 1)
            with sqlite3.connect(backups[0]) as connection:
                self.assertNotIn("session_memory_enabled", {row[1] for row in connection.execute("PRAGMA table_info(agent_profiles)")})
            with self.assertRaisesRegex(RuntimeError, "downgrade is disabled"):
                command.downgrade(config, "0049_agent_avatars")


class AgentMemoryPreferenceApiTests(unittest.TestCase):
    def setUp(self):
        self.fixture = profile_fixture.AgentProfileApiTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.client = self.fixture.client
        response = self.client.post("/api/agent-studio/agents", json=self.fixture.payload() | {"novel_id": "novel-moon", "session_memory_enabled": False})
        self.assertEqual(response.status_code, 201, response.text)
        self.profile = response.json()
        self.url = "/api/agent-studio/agents/" + self.profile["id"]

    def test_disabled_preference_survives_reload_legacy_update_and_enable_toggle(self):
        self.assertIs(self.client.get(self.url).json()["session_memory_enabled"], False)
        legacy = editable(self.profile)
        legacy.pop("session_memory_enabled")
        response = self.client.put(self.url, json=legacy | {"enabled": False})
        self.assertEqual(response.status_code, 200, response.text)
        saved = response.json()
        self.assertIs(saved["session_memory_enabled"], False)
        self.assertFalse(saved["enabled"])
        self.assertEqual(saved["capabilities"], [])
        response = self.client.put(self.url, json=editable(saved) | {"session_memory_enabled": True, "enabled": True})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIs(response.json()["session_memory_enabled"], True)
        self.assertEqual(response.json()["revision"], 3)

    def test_non_boolean_api_values_are_rejected_without_partial_updates(self):
        for value in (None, 0, 1, "true", "false", [], {}):
            with self.subTest(value=value):
                response = self.client.put(self.url, json=editable(self.profile) | {"session_memory_enabled": value, "name": "不应保存"})
                self.assertEqual(response.status_code, 422, response.text)
                created = self.client.post("/api/agent-studio/agents", json=self.fixture.payload() | {"session_memory_enabled": value})
                self.assertEqual(created.status_code, 422, created.text)
                self.assertEqual(self.client.get(self.url).json(), self.profile)

    def test_stale_and_cross_book_updates_do_not_change_memory_preference(self):
        for suffix, revision, expected in (("", 9, 409), ("?novel_id=novel-night", 1, 404)):
            response = self.client.put(self.url + suffix, json=editable(self.profile) | {"session_memory_enabled": True, "revision": revision})
            self.assertEqual(response.status_code, expected, response.text)
            self.assertEqual(self.client.get(self.url).json(), self.profile)

    def test_audit_failure_rolls_back_preference_and_revision(self):
        before = self.client.get("/api/audit-events").json()
        with patch.object(AuditRepository, "record", side_effect=RuntimeError("offline audit failure")):
            response = self.client.put(self.url, json=editable(self.profile) | {"session_memory_enabled": True})
        self.assertEqual(response.status_code, 500)
        self.assertEqual(self.client.get(self.url).json(), self.profile)
        self.assertEqual(self.client.get("/api/audit-events").json(), before)

    def test_concurrent_preference_writes_have_only_one_winner(self):
        barrier = Barrier(2)
        def update_memory(value):
            barrier.wait(timeout=10)
            return self.client.put(self.url, json=editable(self.profile) | {"session_memory_enabled": value})
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(update_memory, (True, False)))
        self.assertEqual(sorted(response.status_code for response in responses), [200, 409])
        winner = next(response.json() for response in responses if response.status_code == 200)
        self.assertEqual(self.client.get(self.url).json(), winner)
        self.assertEqual(winner["revision"], 2)


class OtherRuntimeMemoryPreferenceTests(unittest.TestCase):
    def test_blueprint_context_is_independent_but_configuration_changes_revoke_it(self):
        for changed in (False, True):
            with self.subTest(changed=changed):
                fixture = blueprint_fixture.BlueprintApiTests()
                try:
                    fixture.setUp()
                    with main.unit_of_work() as work:
                        work.agents.get(fixture.writer).session_memory_enabled = False
                    fixture.start(stage="world")
                    if changed:
                        with main.unit_of_work() as work:
                            work.agents.get(fixture.writer).session_memory_enabled = True
                    current = fixture.execute()
                    self.assertEqual(current["run"]["status"], "failed" if changed else "completed")
                    if changed:
                        fixture.model.assert_not_awaited()
                        self.assertEqual(current["modules"]["world"]["content"], "")
                    else:
                        self.assertIn(fixture.input["idea"], fixture.model.call_args.args[3])
                        self.assertNotIn("作者已关闭", fixture.model.call_args.args[2])
                finally:
                    fixture.doCleanups()

    def test_report_context_is_independent_but_configuration_changes_revoke_it(self):
        for changed in (False, True):
            with self.subTest(changed=changed):
                fixture = report_fixture.ReportApiTests()
                try:
                    fixture.setUp()
                    fixture.write("审读原文不受协作记忆开关影响。")
                    with main.unit_of_work() as work:
                        work.agents.get(fixture.profile).session_memory_enabled = False
                    queued = fixture.queue()
                    if changed:
                        with main.unit_of_work() as work:
                            work.agents.get(fixture.profile).session_memory_enabled = True
                    current = fixture.execute(queued)
                    self.assertEqual(current["status"], "failed" if changed else "completed")
                    if changed:
                        fixture.model.assert_not_awaited()
                        self.assertEqual(current["content"], "")
                    else:
                        self.assertIn("审读原文不受协作记忆开关影响。", fixture.model.call_args.args[3])
                        self.assertNotIn("作者已关闭", fixture.model.call_args.args[2])
                finally:
                    fixture.doCleanups()

    def test_workflow_context_is_independent_but_configuration_changes_revoke_it(self):
        for changed in (False, True):
            with self.subTest(changed=changed):
                fixture = workflow_fixture.WorkflowApiCase()
                try:
                    fixture.setUp()
                    profile = fixture.profile(fixture.book)
                    settings = lambda _: {"base_url": "https://offline.invalid/v1", "model": "offline", "api_format": "responses", "streaming": False, "api_key": "offline-test-only"}
                    secrets = Mock()
                    model = AsyncMock(return_value="离线节点稿")
                    definition = workflow_fixture.draft(workflow_fixture.node("agent", "agent", profile_id=profile["id"], prompt="检查会话开关"))
                    workflow = fixture.create(definition)
                    with main.unit_of_work() as work:
                        work.agents.get(profile["id"]).session_memory_enabled = False
                    with main.unit_of_work() as work:
                        run_id = start_workflow(work, fixture.book, workflow["id"], WorkflowStart(revision=workflow["revision"], confirm_run=True), settings, secrets).id
                    if changed:
                        with main.unit_of_work() as work:
                            work.agents.get(profile["id"]).session_memory_enabled = True
                    asyncio.run(execute_workflow(run_id, main.unit_of_work, settings, secrets, model))
                    with main.unit_of_work() as work:
                        current = work.workflows.detail(work.session.get(WorkflowRun, run_id))
                    self.assertEqual(current["status"], "failed" if changed else "completed")
                    if changed:
                        model.assert_not_awaited()
                        self.assertFalse(any(task["output"] for task in current["tasks"]))
                    else:
                        self.assertIn("检查会话开关", model.call_args.args[3])
                        self.assertNotIn("作者已关闭", model.call_args.args[2])
                finally:
                    fixture.doCleanups()


class AgentMemoryPreferenceRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.fixture = team_fixture.TeamRecoveryTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.calls = {}

    async def model(self, _client, _settings, system, prompt, *_args):
        name = system.split("你是 NovelOS 的", 1)[1].split("。", 1)[0]
        self.calls[name] = {"system": system, "context": json.loads(prompt.split("参考材料：", 1)[1])}
        return name + "独立产物" * 1100

    def test_default_enabled_receives_bounded_direct_dependency(self):
        run = self.fixture.create_run()
        saved = self.fixture.execute(run["id"], self.model)
        self.assertEqual(saved["status"], "completed")
        child = self.calls["child"]["context"]
        self.assertEqual(len(child["previous_agents"][0]["output"]), 4000)
        self.assertTrue(child["previous_agents"][0]["truncated"])
        self.assertNotIn("disabled", child["session_memory"])
        self.assertEqual(self.fixture.tasks_by_name(saved)["root"]["output"], "root" + "独立产物" * 1100)

    def test_sequential_disabled_agent_still_runs_after_parent_without_receiving_it(self):
        run = self.fixture.create_run(options={"child": {"session_memory_enabled": False}})
        saved = self.fixture.execute(run["id"], self.model)
        self.assertEqual(saved["status"], "completed")
        context = self.calls["child"]["context"]
        self.assertEqual(context["previous_agents"], [])
        self.assertTrue(context["session_memory"]["disabled"])
        self.assertEqual(context["session_memory"]["omitted_count"], 0)
        self.assertIn("作者已关闭", self.calls["child"]["system"])
        self.assertNotIn("root独立产物", json.dumps(context))
        tasks = self.fixture.tasks_by_name(saved)
        self.assertLessEqual(tasks["root"]["finished_at"], tasks["child"]["started_at"])

    def test_parallel_disabled_join_keeps_scheduling_dependencies(self):
        run = self.fixture.create_run({"left": [], "right": [], "join": ["left", "right"]}, parallel=True, options={"join": {"session_memory_enabled": False}})
        saved = self.fixture.execute(run["id"], self.model)
        self.assertEqual(saved["status"], "completed")
        self.assertEqual(set(self.calls), {"left", "right", "join"})
        self.assertEqual(self.calls["join"]["context"]["previous_agents"], [])
        tasks = self.fixture.tasks_by_name(saved)
        for name in ("left", "right"):
            self.assertLessEqual(tasks[name]["finished_at"], tasks["join"]["started_at"])

    def test_disabled_middle_output_is_available_to_an_enabled_direct_successor(self):
        run = self.fixture.create_run({"root": [], "child": ["root"], "last": ["child"]}, options={"child": {"session_memory_enabled": False}})
        saved = self.fixture.execute(run["id"], self.model)
        self.assertEqual(saved["status"], "completed")
        self.assertEqual(self.calls["child"]["context"]["previous_agents"], [])
        previous = self.calls["last"]["context"]["previous_agents"]
        self.assertEqual([item["agent"] for item in previous], ["child"])
        self.assertTrue(previous[0]["output"].startswith("child独立产物"))

    def test_fixed_role_selection_uses_the_frozen_memory_preference(self):
        with main.unit_of_work() as work:
            planner = work.agents.create(AgentProfileCreate(name="策划档案", role="planner", system_prompt="策划"))
            writer = work.agents.create(AgentProfileCreate(name="执笔档案", role="writer", system_prompt="执笔", session_memory_enabled=False))
            run = work.runs.create(RunCreate(novel_id="novel-moon", prompt="固定角色记忆核对", roles=["planner", "writer"], agent_profile_ids={"planner": planner["id"], "writer": writer["id"]}), "model", self.fixture.settings)
        saved = self.fixture.execute(run["id"], self.model)
        self.assertEqual(saved["status"], "completed")
        self.assertEqual(self.calls["执笔档案"]["context"]["previous_agents"], [])
        self.assertTrue(self.calls["执笔档案"]["context"]["session_memory"]["disabled"])

    def test_team_recovery_reuses_full_output_but_does_not_send_it_to_opted_out_child(self):
        run = self.fixture.create_run(options={"child": {"session_memory_enabled": False}})
        tasks = self.fixture.tasks_by_name(self.fixture.view(run["id"]))
        with main.unit_of_work() as work:
            work.runs.start(run["id"])
            work.runs.start_task(run["id"], tasks["root"]["id"])
            work.runs.finish_task(run["id"], tasks["root"]["id"], "复用完整结果" * 1000)
            work.runs.interrupt(run["id"])
        resumed = self.fixture.recover(run["id"])
        saved = self.fixture.execute(resumed["id"], self.model)
        self.assertEqual(saved["status"], "completed")
        self.assertEqual(set(self.calls), {"child"})
        self.assertEqual(self.calls["child"]["context"]["previous_agents"], [])
        self.assertEqual(self.fixture.tasks_by_name(saved)["root"]["output"], "复用完整结果" * 1000)

    def test_unversioned_change_before_dispatch_rejects_the_old_snapshot(self):
        run = self.fixture.create_run()
        profile_id = self.fixture.tasks_by_name(self.fixture.view(run["id"]))["child"]["_agent_profile_config"]["id"]
        with main.unit_of_work() as work:
            work.agents.get(profile_id).session_memory_enabled = False
        model = AsyncMock(return_value="不能生成")
        saved = self.fixture.execute(run["id"], model)
        self.assertEqual(saved["status"], "failed")
        model.assert_not_awaited()
        self.assertFalse(any(task["output"] for task in saved["tasks"]))

    def test_inflight_preference_change_rejects_late_result_and_keeps_completed_parent(self):
        run = self.fixture.create_run()
        child_id = self.fixture.tasks_by_name(self.fixture.view(run["id"]))["child"]["_agent_profile_config"]["id"]
        async def change(_client, _settings, system, *_args):
            if "的child。" in system:
                with main.unit_of_work() as work:
                    work.agents.get(child_id).session_memory_enabled = False
                return "不得接收的迟到稿"
            return "已完成的上游"
        saved = self.fixture.execute(run["id"], change)
        self.assertEqual(saved["status"], "failed")
        tasks = self.fixture.tasks_by_name(saved)
        self.assertEqual(tasks["root"]["output"], "已完成的上游")
        self.assertEqual(tasks["child"]["output"], "")

    def test_missing_or_non_boolean_frozen_preference_cannot_silently_enable_memory(self):
        for value in (None, 1, "true"):
            with self.subTest(value=value):
                run = self.fixture.create_run()
                with main.unit_of_work() as work:
                    task = work.session.scalar(select(Task).where(Task.run_id == run["id"]).order_by(Task.position))
                    config = json.loads(task.agent_profile_snapshot_json)
                    if value is None:
                        config.pop("session_memory_enabled")
                    else:
                        config["session_memory_enabled"] = value
                    task.agent_profile_snapshot_json = json.dumps(config)
                model = AsyncMock(return_value="不得执行")
                saved = self.fixture.execute(run["id"], model)
                self.assertEqual(saved["status"], "failed")
                model.assert_not_awaited()

    def test_recovery_requires_author_to_reconfirm_a_changed_preference(self):
        run = self.fixture.interrupt(self.fixture.create_run())
        child_id = self.fixture.tasks_by_name(run)["child"]["_agent_profile_config"]["id"]
        with main.unit_of_work() as work:
            work.agents.get(child_id).session_memory_enabled = False
        with self.assertRaises(HTTPException) as error:
            self.fixture.recover(run["id"])
        self.assertEqual(error.exception.status_code, 409)
        self.assertIsNone(self.fixture.view(run["id"])["resumed_as_id"])

    def test_retry_retains_disabled_memory_and_never_reintroduces_parent_text(self):
        run = self.fixture.create_run(options={"child": {"session_memory_enabled": False, "failure_policy": "retry"}})
        captured = []
        async def retry(_client, _settings, system, prompt, *_args):
            if "的child。" in system:
                captured.append(prompt)
                if len(captured) == 1:
                    raise ValueError("offline retry")
            return "上游结果"
        saved = self.fixture.execute(run["id"], retry)
        self.assertEqual(saved["status"], "completed")
        self.assertEqual(len(captured), 2)
        self.assertEqual(captured[0], captured[1])
        self.assertNotIn("上游结果", captured[0])

    def test_opt_out_does_not_bypass_failed_parent_dependencies(self):
        run = self.fixture.create_run(options={"root": {"failure_policy": "continue"}, "child": {"session_memory_enabled": False}})
        model = AsyncMock(side_effect=ValueError("offline failure"))
        saved = self.fixture.execute(run["id"], model)
        tasks = self.fixture.tasks_by_name(saved)
        self.assertEqual(tasks["root"]["status"], "failed")
        self.assertEqual(tasks["child"]["status"], "skipped")
        self.assertEqual(model.await_count, 1)
