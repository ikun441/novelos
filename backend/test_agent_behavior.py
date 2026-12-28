import asyncio
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock

from alembic import command
from alembic.config import Config
from pydantic import ValidationError
from sqlalchemy import select

from backend import main, test_agent_profiles as profile_fixture, test_agent_runtime_profiles as run_fixture
from backend import test_blueprint_api as blueprint_fixture, test_reports as report_fixture
from backend import test_workflow_api as workflow_fixture
from backend.app.core.database import BACKEND_DIRECTORY, upgrade_database
from backend.app.models import Task, WorkflowRun
from backend.app.schemas.agents import AgentProfileCreate
from backend.app.schemas.workflows import WorkflowStart
from backend.app.schemas.writing import RunCreate
from backend.app.services import agent_runtime, blueprint_runtime, report_runtime, workflow_runtime
from backend.app.services.agent_configuration import agent_instructions
from backend.app.services.workflow_actions import start_workflow


BEHAVIOR = {"work_goal": "找出动机证据缺口", "behavior_constraints": "不要推断缺失资料", "output_format": "按问题、证据、建议输出 Markdown"}


def editable(profile):
    return {key: value for key, value in profile.items() if key not in ("id", "avatar_url", "created_at", "updated_at")}


def change_behavior(profile_id, **changes):
    with main.unit_of_work() as work:
        profile = work.agents.get(profile_id)
        for field, value in changes.items():
            setattr(profile, field, value)


class AgentBehaviorContractTests(unittest.TestCase):
    def test_empty_behavior_keeps_original_system_prompt(self):
        self.assertEqual(agent_instructions({"system_prompt": "原指令"}), "原指令")
        self.assertEqual(agent_instructions({"system_prompt": "原指令", **dict.fromkeys(BEHAVIOR, "")}), "原指令")

    def test_behavior_is_ordered_and_does_not_mutate_profile(self):
        profile = {"system_prompt": "原指令", **BEHAVIOR, "capabilities": []}
        original = profile.copy()
        rendered = agent_instructions(profile)
        self.assertEqual(rendered, "原指令\n\n作者配置的工作目标：\n找出动机证据缺口\n\n作者配置的行为约束：\n不要推断缺失资料\n\n作者配置的输出格式：\n按问题、证据、建议输出 Markdown")
        self.assertEqual(profile, original)

    def test_behavior_validation_limits_types_and_trims(self):
        payload = {"name": "作者助手", "role": "writer", "system_prompt": "原指令"}
        for field, limit in (("work_goal", 2000), ("behavior_constraints", 4000), ("output_format", 2000)):
            with self.subTest(field=field):
                self.assertEqual(getattr(AgentProfileCreate(**payload, **{field: " 内容\n "}), field), "内容")
                self.assertEqual(len(getattr(AgentProfileCreate(**payload, **{field: "文" * limit}), field)), limit)
                for invalid in ("文" * (limit + 1), None, True, 12, [], {}):
                    with self.assertRaises(ValidationError):
                        AgentProfileCreate(**payload, **{field: invalid})

    def test_migration_preserves_old_profiles_and_adds_bounded_empty_behavior(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "legacy.sqlite3"
            config = Config(str(BACKEND_DIRECTORY / "alembic.ini"))
            config.set_main_option("sqlalchemy.url", f"sqlite:///{database}")
            command.upgrade(config, "0047_plot_line_history")
            with sqlite3.connect(database) as connection:
                connection.execute("INSERT INTO agent_profiles (id,name,role,description,system_prompt,revision,created_at,updated_at) VALUES ('old','旧助手','writer','只作描述','保留原指令',7,'created','updated')")
            upgrade_database(database)
            upgrade_database(database)
            with sqlite3.connect(database) as connection:
                self.assertEqual(connection.execute("SELECT description,system_prompt,revision,work_goal,behavior_constraints,output_format,created_at,updated_at FROM agent_profiles WHERE id='old'").fetchone(), ("只作描述", "保留原指令", 7, "", "", "", "created", "updated"))
                for field, limit in (("work_goal", 2000), ("behavior_constraints", 4000), ("output_format", 2000)):
                    for invalid in (None, "文" * (limit + 1)):
                        with self.assertRaises(sqlite3.IntegrityError):
                            connection.execute(f"UPDATE agent_profiles SET {field}=? WHERE id='old'", (invalid,))
                self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
            backups = list((database.parent / "backups").glob("*.pre-migration.*.sqlite3"))
            self.assertEqual(len(backups), 1)
            with sqlite3.connect(backups[0]) as connection:
                self.assertEqual(connection.execute("SELECT revision,system_prompt FROM agent_profiles").fetchone(), (7, "保留原指令"))
                self.assertNotIn("work_goal", {row[1] for row in connection.execute("PRAGMA table_info(agent_profiles)")})
            with self.assertRaisesRegex(RuntimeError, "downgrade is disabled"):
                command.downgrade(config, "0047_plot_line_history")


class AgentBehaviorApiTests(unittest.TestCase):
    def setUp(self):
        self.fixture = profile_fixture.AgentProfileApiTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.client = self.fixture.client

    def create(self, **changes):
        response = self.client.post("/api/agent-studio/agents", json=self.fixture.payload() | changes)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def test_create_and_reload_keep_description_distinct_from_behavior(self):
        profile = self.create(**{field: "  " + value + "  " for field, value in BEHAVIOR.items()})
        self.assertEqual({field: profile[field] for field in BEHAVIOR}, BEHAVIOR)
        self.assertEqual(profile["description"], self.fixture.payload()["description"])
        self.assertEqual(self.client.get("/api/agent-studio/agents/" + profile["id"]).json(), profile)
        legacy = self.create()
        self.assertEqual({field: legacy[field] for field in BEHAVIOR}, dict.fromkeys(BEHAVIOR, ""))

    def test_omitted_update_preserves_behavior_and_explicit_empty_clears(self):
        profile = self.create(**BEHAVIOR)
        payload = {key: value for key, value in editable(profile).items() if key not in BEHAVIOR}
        response = self.client.put("/api/agent-studio/agents/" + profile["id"], json=payload | {"enabled": False})
        self.assertEqual(response.status_code, 200, response.text)
        saved = response.json()
        self.assertEqual({field: saved[field] for field in BEHAVIOR}, BEHAVIOR)
        self.assertEqual(saved["revision"], 2)
        response = self.client.put("/api/agent-studio/agents/" + profile["id"], json=editable(saved) | dict.fromkeys(BEHAVIOR, ""))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual({field: response.json()[field] for field in BEHAVIOR}, dict.fromkeys(BEHAVIOR, ""))

    def test_stale_or_invalid_write_cannot_partially_change_behavior(self):
        profile = self.create(**BEHAVIOR)
        for changes, expected in (({"revision": 9}, 409), ({"work_goal": None}, 422), ({"output_format": "文" * 2001}, 422)):
            response = self.client.put("/api/agent-studio/agents/" + profile["id"], json=editable(profile) | {"behavior_constraints": "不应保存"} | changes)
            self.assertEqual(response.status_code, expected, response.text)
            self.assertEqual(self.client.get("/api/agent-studio/agents/" + profile["id"]).json(), profile)

    def test_audit_does_not_include_behavior_text_or_grant_extra_capabilities(self):
        profile = self.create(**BEHAVIOR)
        self.assertEqual(profile["capabilities"], [])
        updated = self.client.put("/api/agent-studio/agents/" + profile["id"], json=editable(profile) | {"enabled": False})
        self.assertEqual(updated.status_code, 200, updated.text)
        audit = self.client.get("/api/audit-events").text
        for value in BEHAVIOR.values():
            self.assertNotIn(value, audit)


class CollaborationBehaviorTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.fixture = run_fixture.AgentRuntimeProfileTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.profile = self.fixture.create_profile()
        change_behavior(self.profile["id"], **BEHAVIOR)
        self.model = AsyncMock(return_value="离线审阅结果")

    async def execute(self, run):
        await agent_runtime.execute_run(run["id"], main.unit_of_work, main.settings_data, main.ROLES, main.local_analysis, self.model)
        with main.unit_of_work() as work:
            return work.runs.view(run["id"])

    async def test_fixed_role_freezes_and_sends_behavior_without_public_leak(self):
        run = self.fixture.create_run(self.profile)
        with main.unit_of_work() as work:
            frozen = work.runs.view(run["id"], include_context_payload=True)["tasks"][0]["_agent_profile_config"]
            self.assertEqual({field: frozen[field] for field in BEHAVIOR}, BEHAVIOR)
        result = await self.execute(run)
        self.assertEqual(result["status"], "completed")
        system = self.model.call_args.args[2]
        for value in BEHAVIOR.values():
            self.assertIn(value, system)
            self.assertNotIn(value, json.dumps(result, ensure_ascii=False))

    async def test_unversioned_behavior_change_before_dispatch_fails_closed(self):
        for field in BEHAVIOR:
            with self.subTest(field=field):
                change_behavior(self.profile["id"], **BEHAVIOR)
                run = self.fixture.create_run(self.profile)
                change_behavior(self.profile["id"], **{field: "未推进修订号的新配置"})
                result = await self.execute(run)
                self.assertEqual(result["status"], "failed")
                self.assertFalse(any(task["output"] for task in result["tasks"]))
        self.model.assert_not_awaited()

    async def test_inflight_behavior_changes_reject_output(self):
        for field in BEHAVIOR:
            with self.subTest(field=field):
                change_behavior(self.profile["id"], **BEHAVIOR)
                run = self.fixture.create_run(self.profile)
                async def changed(*args):
                    change_behavior(self.profile["id"], **{field: "在途修改"})
                    return "不能保存的迟到稿"
                self.model.side_effect = changed
                result = await self.execute(run)
                self.assertEqual(result["status"], "failed")
                self.assertFalse(any(task["output"] for task in result["tasks"]))

    async def test_legacy_snapshot_without_behavior_requires_new_run(self):
        run = self.fixture.create_run(self.profile)
        with main.unit_of_work() as work:
            task = work.session.scalar(select(Task).where(Task.run_id == run["id"]))
            values = json.loads(task.agent_profile_snapshot_json)
            for field in BEHAVIOR:
                values.pop(field)
            task.agent_profile_snapshot_json = json.dumps(values)
        result = await self.execute(run)
        self.assertEqual(result["status"], "failed")
        self.model.assert_not_awaited()

    async def test_team_snapshots_and_prompts_keep_behavior_and_responsibility(self):
        response = self.fixture.client.post("/api/agent-studio/teams", json={
            "novel_id": "novel-moon", "name": "行为检查团队",
            "members": [{"profile_id": self.profile["id"], "responsibility": "逐项核对证据", "depends_on": []}],
        })
        self.assertEqual(response.status_code, 201, response.text)
        with main.unit_of_work() as work:
            run = work.runs.create(RunCreate(novel_id="novel-moon", prompt="核对材料", team_id=response.json()["id"]), "model")
            snapshot = work.runs.view(run["id"], include_context_payload=True)["tasks"][0]["_agent_profile_config"]
            self.assertEqual({field: snapshot[field] for field in BEHAVIOR}, BEHAVIOR)
        result = await self.execute(run)
        self.assertEqual(result["status"], "completed")
        self.assertIn("逐项核对证据", self.model.call_args.args[2])
        for value in BEHAVIOR.values():
            self.assertIn(value, self.model.call_args.args[2])


class BlueprintBehaviorTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.fixture = blueprint_fixture.BlueprintApiTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        change_behavior(self.fixture.writer, **BEHAVIOR)

    async def execute(self):
        await blueprint_runtime.execute_blueprint(self.fixture.get()["run"]["id"], main.unit_of_work, main.settings_data, main.SECRET_STORE, self.fixture.model)
        return self.fixture.get()

    async def test_stage_prompt_includes_all_behavior_fields(self):
        self.fixture.start(stage="world")
        current = await self.execute()
        self.assertEqual(current["run"]["status"], "completed")
        for value in BEHAVIOR.values():
            self.assertIn(value, self.fixture.model.call_args.args[2])

    async def test_unversioned_behavior_change_inflight_rejects_stage(self):
        for field in BEHAVIOR:
            with self.subTest(field=field):
                change_behavior(self.fixture.writer, **BEHAVIOR)
                self.fixture.start(stage="world")
                async def changed(*args):
                    change_behavior(self.fixture.writer, **{field: "在途修改"})
                    return "不能保存的阶段稿"
                self.fixture.model.side_effect = changed
                current = await self.execute()
                self.assertEqual(current["run"]["status"], "failed")
                self.assertEqual(current["modules"]["world"]["content"], "")


class ReportBehaviorTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.fixture = report_fixture.ReportApiTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.fixture.write("人物在港口发现旧信。")

    async def execute(self, queued):
        await report_runtime.execute_report(queued["id"], main.unit_of_work, main.settings_data, main.SECRET_STORE, self.fixture.model)
        return self.fixture.get(queued["id"])

    async def test_preview_counts_same_behavior_instructions_as_execution(self):
        original = self.fixture.preview()
        change_behavior(self.fixture.profile, **BEHAVIOR)
        preview = self.fixture.preview()
        self.assertGreater(preview["input_chars"], original["input_chars"])
        self.assertNotEqual(preview["snapshot"], original["snapshot"])
        current = await self.execute(self.fixture.queue())
        self.assertEqual(current["status"], "completed")
        system = self.fixture.model.call_args.args[2]
        for value in BEHAVIOR.values():
            self.assertIn(value, system)
            self.assertNotIn(value, json.dumps(current, ensure_ascii=False, default=dict))

    async def test_queued_unversioned_behavior_change_cannot_use_old_authorization(self):
        change_behavior(self.fixture.profile, **BEHAVIOR)
        queued = self.fixture.queue()
        change_behavior(self.fixture.profile, work_goal="未推进修订号的新目标")
        current = await self.execute(queued)
        self.assertEqual(current["status"], "failed")
        self.fixture.model.assert_not_awaited()

    async def test_unversioned_inflight_behavior_changes_reject_report(self):
        for field in BEHAVIOR:
            with self.subTest(field=field):
                change_behavior(self.fixture.profile, **BEHAVIOR)
                queued = self.fixture.queue()
                async def changed(*args):
                    change_behavior(self.fixture.profile, **{field: "在途修改"})
                    return "不能保存的分析稿"
                self.fixture.model.side_effect = changed
                current = await self.execute(queued)
                self.assertEqual(current["status"], "failed")
                self.assertEqual(current["content"], "")


class WorkflowBehaviorTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.fixture = workflow_fixture.WorkflowApiCase()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.profile = self.fixture.profile(self.fixture.book)
        change_behavior(self.profile["id"], **BEHAVIOR)
        self.settings = lambda _: {"base_url": "https://offline.invalid/v1", "model": "offline", "api_format": "responses", "streaming": False, "api_key": "offline-test-only"}
        self.secrets = Mock()
        self.model = AsyncMock(return_value="离线节点稿")

    def queue(self):
        definition = workflow_fixture.draft(workflow_fixture.node("agent", "agent", profile_id=self.profile["id"], prompt="检查行为配置"))
        workflow = self.fixture.create(definition)
        with main.unit_of_work() as work:
            return start_workflow(work, self.fixture.book, workflow["id"], WorkflowStart(revision=workflow["revision"], confirm_run=True), self.settings, self.secrets).id

    async def execute(self, run_id):
        await workflow_runtime.execute_workflow(run_id, main.unit_of_work, self.settings, self.secrets, self.model)
        with main.unit_of_work() as work:
            run = work.session.get(WorkflowRun, run_id)
            return work.workflows.detail(run)

    async def test_workflow_prompt_uses_behavior_without_extra_permissions(self):
        current = await self.execute(self.queue())
        self.assertEqual(current["status"], "completed")
        for value in BEHAVIOR.values():
            self.assertIn(value, self.model.call_args.args[2])
            self.assertNotIn(value, json.dumps(current, ensure_ascii=False, default=dict))

    async def test_unversioned_inflight_behavior_changes_reject_node(self):
        for field in BEHAVIOR:
            with self.subTest(field=field):
                change_behavior(self.profile["id"], **BEHAVIOR)
                run_id = self.queue()
                async def changed(*args):
                    change_behavior(self.profile["id"], **{field: "在途修改"})
                    return "不能保存的工作流稿"
                self.model.side_effect = changed
                current = await self.execute(run_id)
                self.assertEqual(current["status"], "failed")
                self.assertFalse(any(task["output"] for task in current["tasks"]))
