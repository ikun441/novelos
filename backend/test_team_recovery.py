import asyncio
import copy
import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend import main
from backend.app.models import AgentProfile, AgentProvider, AgentTeam, AgentTeamMember
from backend.app.repositories.writing import AuditRepository
from backend.app.schemas.agents import AgentProfileCreate, AgentTeamCreate
from backend.app.schemas.providers import AgentProviderCreate
from backend.app.schemas.writing import RunCreate
from backend.app.services.agent_runtime import execute_run
from backend.app.services.agent_team_snapshot import team_dependencies


class TeamRecoveryTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(main, "DATABASE", directory / "team-recovery.sqlite3"))
        self.enterContext(patch("backend.app.core.secrets.LOCAL_ENV_FILE", directory / ".env.local"))
        self.enterContext(patch.object(main, "WORKERS", set()))
        self.enterContext(patch.dict(os.environ, {
            "OPENAI_API_KEY": "", "OPENAI_MODEL": "", "OPENAI_BASE_URL": "", "OPENAI_API_FORMAT": "",
        }))
        self.client = self.enterContext(TestClient(main.app, raise_server_exceptions=False))
        self.settings = {
            "base_url": "https://workspace.invalid/v1", "model": "frozen-team-model",
            "api_format": "responses", "streaming": False, "api_key": "test-key-not-persisted",
        }

    def create_run(self, graph=None, *, parallel=False, options=None, mode="model"):
        graph = graph or {"root": [], "child": ["root"]}
        options = options or {}
        with main.unit_of_work() as work:
            profiles = {name: work.agents.create(AgentProfileCreate(
                name=name, role="writer", system_prompt="只用授权材料。", **options.get(name, {}),
            ))["id"] for name in graph}
            team = work.agent_teams.create(AgentTeamCreate(
                novel_id="novel-moon", name="恢复协作组", leader_profile_id=next(iter(profiles.values())),
                members=[{"profile_id": profiles[name], "responsibility": name,
                          "depends_on": [profiles[dependency] for dependency in required]}
                         for name, required in graph.items()],
            ))
            return work.runs.create(RunCreate(
                novel_id="novel-moon", prompt="保留原要求", team_id=team["id"], team_parallel=parallel,
            ), mode, self.settings)

    def view(self, run_id):
        with main.unit_of_work() as work:
            return work.runs.view(run_id, include_context_payload=True)

    @staticmethod
    def tasks_by_name(run):
        return {task["_agent_profile_config"]["name"]: task for task in run["tasks"]}

    def interrupt(self, run):
        with main.unit_of_work() as work:
            work.runs.interrupt(run["id"])
        return self.view(run["id"])

    def resume(self, run_id, **payload):
        return self.client.post(f"/api/runs/{run_id}/resume", json={
            "novel_id": "novel-moon", "confirm_retry": True, **payload,
        })

    def recover(self, run_id):
        with main.unit_of_work() as work:
            return work.runs.resume(run_id, "novel-moon")

    def execute(self, run_id, generate):
        asyncio.run(execute_run(
            run_id, main.unit_of_work, lambda _: self.settings.copy(), main.ROLES,
            main.local_analysis, generate, secret_store=main.SECRET_STORE,
        ))
        return self.view(run_id)

    def test_recovery_remaps_dependencies_and_can_repeat_after_another_interruption(self):
        original = self.interrupt(self.create_run({"join": ["child", "other"], "child": ["root"], "root": [], "other": []}, parallel=True))
        self.assertTrue(original["can_resume"])
        resumed = self.view(self.recover(original["id"])["id"])
        self.assertEqual(resumed["agent_team"], original["agent_team"])
        self.assertTrue(resumed["team_parallel"])
        self.assertEqual(resumed["resumed_from_id"], original["id"])
        self.assertEqual(resumed["_context_payload"], original["_context_payload"])
        self.assertEqual(resumed["_workspace_model_config"], original["_workspace_model_config"])
        self.assertTrue(set(team_dependencies(resumed)).isdisjoint(team_dependencies(original)))
        for name, task in self.tasks_by_name(resumed).items():
            before = self.tasks_by_name(original)[name]
            self.assertEqual(task["_agent_profile_config"]["team_member"]["depends_on_profile_ids"],
                             before["_agent_profile_config"]["team_member"]["depends_on_profile_ids"])
        self.assertEqual(self.view(original["id"])["tasks"], original["tasks"])
        self.interrupt(resumed)
        next_run = self.view(self.recover(resumed["id"])["id"])
        self.assertTrue(set(team_dependencies(next_run)).isdisjoint(team_dependencies(resumed)))
        self.assertEqual(self.resume(original["id"]).status_code, 409)

    def test_local_team_api_resumes_after_restart_without_model_calls(self):
        original = self.create_run(mode="local")
        main.initialize()
        generate = AsyncMock(side_effect=AssertionError("不应调用模型"))
        with patch.object(main, "generate_text", generate):
            response = self.resume(original["id"])
        self.assertEqual(response.status_code, 202, response.text)
        self.client.portal.call(asyncio.sleep, 0.1)
        saved = self.client.get(f"/api/runs/{response.json()['id']}").json()
        self.assertEqual(saved["status"], "completed")
        self.assertTrue(all(task["output"] for task in saved["tasks"]))
        generate.assert_not_awaited()
        self.assertEqual(self.client.get(f"/api/runs/{original['id']}").json()["status"], "interrupted")

    def test_sequential_recovery_reuses_output_and_only_passes_direct_dependency(self):
        original = self.create_run({"root": [], "child": ["root"], "last": ["child"], "independent": []})
        tasks = self.tasks_by_name(self.view(original["id"]))
        with main.unit_of_work() as work:
            work.runs.start(original["id"])
            work.runs.start_task(original["id"], tasks["root"]["id"])
            work.runs.finish_task(original["id"], tasks["root"]["id"], "原根成果")
            work.runs.interrupt(original["id"])
        resumed = self.recover(original["id"])
        calls = {}

        async def generate(_client, settings, system, prompt, *_args):
            name = system.split("本轮团队职责：\n", 1)[1].splitlines()[0]
            self.assertEqual(settings["model"], "frozen-team-model")
            calls[name] = json.loads(prompt.split("参考材料：", 1)[1])["previous_agents"]
            return name + "新成果"

        saved = self.execute(resumed["id"], generate)
        self.assertEqual(saved["status"], "completed")
        self.assertEqual(set(calls), {"child", "last", "independent"})
        self.assertEqual([item["output"] for item in calls["child"]], ["原根成果"])
        self.assertEqual([item["output"] for item in calls["last"]], ["child新成果"])
        self.assertEqual(calls["independent"], [])
        self.assertEqual(self.tasks_by_name(saved)["root"]["output"], "原根成果")
        with main.unit_of_work() as work:
            self.assertFalse(work.runs.finish_task(original["id"], saved["tasks"][0]["id"], "旧工人迟到成果"))
            self.assertFalse(work.runs.complete(original["id"]))

    def test_parallel_recovery_preserves_concurrency_limit(self):
        original = self.interrupt(self.create_run({str(index): [] for index in range(7)}, parallel=True))
        resumed = self.recover(original["id"])
        active = 0
        high_water = 0

        async def generate(*_args):
            nonlocal active, high_water
            active += 1
            high_water = max(high_water, active)
            await asyncio.sleep(0.025)
            active -= 1
            return "并行成果"

        saved = self.execute(resumed["id"], generate)
        self.assertEqual(saved["status"], "completed")
        self.assertEqual(high_water, 4)
        self.assertTrue(saved["team_parallel"])

    def test_continue_failure_and_skipped_descendants_are_preserved(self):
        original = self.create_run(
            {"bad": [], "child": ["bad"], "last": ["child"], "good": [], "join": ["good"]},
            parallel=True, options={"bad": {"failure_policy": "continue"}},
        )
        tasks = self.tasks_by_name(self.view(original["id"]))
        with main.unit_of_work() as work:
            work.runs.start(original["id"])
            work.runs.start_task(original["id"], tasks["bad"]["id"])
            work.runs.fail_task(original["id"], tasks["bad"]["id"], "原失败", continue_run=True)
            work.runs.skip_task(original["id"], tasks["child"]["id"])
            work.runs.interrupt(original["id"])
        resumed = self.recover(original["id"])
        calls = []

        async def generate(_client, _settings, system, *_args):
            calls.append(system.split("本轮团队职责：\n", 1)[1].splitlines()[0])
            return "独立分支成果"

        saved = self.execute(resumed["id"], generate)
        self.assertEqual(saved["status"], "completed")
        self.assertEqual(calls, ["good", "join"])
        self.assertEqual({name: task["status"] for name, task in self.tasks_by_name(saved).items()}, {
            "bad": "failed", "child": "skipped", "last": "skipped", "good": "completed", "join": "completed",
        })
        self.assertEqual(self.tasks_by_name(saved)["bad"]["error"], "原失败")
        self.assertEqual(self.tasks_by_name(saved)["child"]["error"], tasks["child"]["error"] or "依赖任务未成功完成。")

    def test_concurrent_team_resume_creates_one_run_and_one_audit(self):
        original = self.interrupt(self.create_run())
        barrier = Barrier(2)

        def recover(_index):
            barrier.wait(timeout=5)
            try:
                return 202, self.recover(original["id"])["id"]
            except HTTPException as error:
                return error.status_code, None

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(recover, range(2)))
        self.assertEqual(sorted(status for status, _run_id in results), [202, 409])
        with main.unit_of_work() as work:
            self.assertEqual(len(work.runs.recent()), 2)
            self.assertEqual(sum(event["action"] == "run.resumed" for event in work.audit.list()), 1)

    def test_team_edits_removal_and_unversioned_membership_corruption_reject_recovery(self):
        for mutation in ("revision", "deleted", "other_novel", "responsibility", "dependencies", "position", "leader"):
            with self.subTest(mutation=mutation):
                original = self.interrupt(self.create_run())
                with main.unit_of_work() as work:
                    team = work.session.get(AgentTeam, original["agent_team"]["id"])
                    member = work.session.get(AgentTeamMember, (team.id, original["agent_team"]["members"][0]["profile_id"]))
                    if mutation == "revision":
                        team.revision += 1
                    elif mutation == "deleted":
                        work.session.delete(team)
                    elif mutation == "other_novel":
                        original_record = work.runs.get(original["id"])
                        original_record.novel_id = "novel-sea"
                    elif mutation == "responsibility":
                        member.responsibility = "变更职责"
                    elif mutation == "dependencies":
                        member.depends_on_json = json.dumps([original["agent_team"]["members"][1]["profile_id"]])
                    elif mutation == "position":
                        member.position = 8
                    else:
                        team.leader_profile_id = original["agent_team"]["members"][1]["profile_id"]
                response = self.resume(original["id"], **({"novel_id": "novel-sea"} if mutation == "other_novel" else {}))
                self.assertEqual(response.status_code, 409, response.text)
                self.assertIsNone(self.view(original["id"])["resumed_as_id"])

    def test_profile_and_provider_changes_are_rechecked(self):
        for mutation in ("permissions", "disabled", "prompt", "provider_revision", "provider_binding"):
            with self.subTest(mutation=mutation):
                with main.unit_of_work() as work:
                    provider = work.providers.create(AgentProviderCreate(
                        name="命名服务", base_url="https://provider.invalid/v1", model="model", api_format="responses",
                    ))
                original = self.interrupt(self.create_run(options={"root": {"provider_id": provider.id}}))
                profile_id = original["agent_team"]["members"][0]["profile_id"]
                with main.unit_of_work() as work:
                    profile = work.session.get(AgentProfile, profile_id)
                    if mutation == "permissions":
                        profile.capabilities_json = json.dumps(["read_chapters"])
                    elif mutation == "disabled":
                        profile.enabled = False
                    elif mutation == "prompt":
                        profile.system_prompt = "换过指令"
                    elif mutation == "provider_revision":
                        work.session.get(AgentProvider, provider.id).revision += 1
                    else:
                        profile.provider_id = None
                self.assertEqual(self.resume(original["id"]).status_code, 409)
                self.assertIsNone(self.view(original["id"])["resumed_as_id"])

    def test_missing_remaining_provider_key_rolls_back_run_and_audit(self):
        with main.unit_of_work() as work:
            provider = work.providers.create(AgentProviderCreate(
                name="待配置服务", base_url="https://provider.invalid/v1", model="model", api_format="responses",
            ))
        original = self.interrupt(self.create_run(options={"root": {"provider_id": provider.id}}))
        with patch.object(main, "schedule_run") as schedule:
            response = self.resume(original["id"])
        self.assertEqual(response.status_code, 409, response.text)
        schedule.assert_not_called()
        with main.unit_of_work() as work:
            self.assertEqual(len(work.runs.recent()), 1)
            self.assertNotIn("run.resumed", [event["action"] for event in work.audit.list()])
        self.assertTrue(self.view(original["id"])["can_resume"])

    def test_audit_failure_rolls_back_all_remapped_records(self):
        original = self.interrupt(self.create_run())
        record = AuditRepository.record

        def fail_record(repository, action, *arguments, **keywords):
            if action == "run.resumed":
                raise RuntimeError("故障注入")
            return record(repository, action, *arguments, **keywords)

        with patch.object(AuditRepository, "record", fail_record):
            response = self.resume(original["id"])
        self.assertEqual(response.status_code, 500, response.text)
        self.assertTrue(self.view(original["id"])["can_resume"])
        with main.unit_of_work() as work:
            self.assertEqual(len(work.runs.recent()), 1)

    def test_legacy_images_wrong_novel_and_unconfirmed_resume_are_rejected(self):
        original = self.interrupt(self.create_run())
        self.assertEqual(self.resume(original["id"], novel_id="novel-sea").status_code, 404)
        for value in (False, "true", 1):
            self.assertEqual(self.resume(original["id"], confirm_retry=value).status_code, 422)
        for flag in ("legacy", "images"):
            with self.subTest(flag=flag):
                with main.unit_of_work() as work:
                    run = work.runs.get(original["id"])
                    run.recovery_supported = flag != "legacy"
                    run.images_requested = flag == "images"
                self.assertFalse(self.view(original["id"])["can_resume"])
                self.assertEqual(self.resume(original["id"]).status_code, 409)

    def test_invalid_task_states_and_missing_completed_outputs_are_rejected(self):
        for state in ("queued", "running", "cancelled", "failed", "skipped", "completed"):
            with self.subTest(state=state):
                original = self.interrupt(self.create_run())
                with main.unit_of_work() as work:
                    work.runs.get(original["id"]).tasks[0].status = state
                self.assertEqual(self.resume(original["id"]).status_code, 409)
        original = self.interrupt(self.create_run())
        tasks = self.tasks_by_name(original)
        with main.unit_of_work() as work:
            for task in work.runs.get(original["id"]).tasks:
                if task.id == tasks["child"]["id"]:
                    task.status, task.output = "completed", "不可能先完成"
        self.assertEqual(self.resume(original["id"]).status_code, 409)

    def test_snapshot_tampering_is_rejected_before_any_new_task_or_model_request(self):
        original = self.interrupt(self.create_run())
        original_team = copy.deepcopy(original["agent_team"])
        with main.unit_of_work() as work:
            context = work.runs.get(original["id"]).context_json
            snapshots = {task.id: task.agent_profile_snapshot_json for task in work.runs.get(original["id"]).tasks}
        mutations = ("duplicate_member", "duplicate_profile", "missing_team", "foreign_task", "duplicate_dependency", "role", "responsibility", "capability", "boolean_revision", "parallel_type")
        for mutation in mutations:
            with self.subTest(mutation=mutation):
                with main.unit_of_work() as work:
                    run = work.runs.get(original["id"])
                    data = json.loads(context)
                    for task in run.tasks:
                        task.agent_profile_snapshot_json = snapshots[task.id]
                    tasks = sorted(run.tasks, key=lambda task: task.position)
                    root_snapshot = json.loads(tasks[0].agent_profile_snapshot_json)
                    child_snapshot = json.loads(tasks[1].agent_profile_snapshot_json)
                    if mutation == "duplicate_member":
                        data["agent_team"]["members"][1] = data["agent_team"]["members"][0]
                    elif mutation == "duplicate_profile":
                        child_snapshot["id"] = root_snapshot["id"]
                    elif mutation == "missing_team":
                        data.pop("agent_team")
                    elif mutation == "foreign_task":
                        child_snapshot["team_member"]["depends_on_task_ids"] = ["other-run-task"]
                    elif mutation == "duplicate_dependency":
                        data["agent_team"]["members"][1]["depends_on"] *= 2
                    elif mutation == "role":
                        child_snapshot["role"] = "editor"
                    elif mutation == "responsibility":
                        child_snapshot["team_member"]["responsibility"] = "未授权职责"
                    elif mutation == "capability":
                        child_snapshot["capabilities"] = ["read_chapters"]
                    elif mutation == "boolean_revision":
                        data["agent_team"]["revision"] = True
                    else:
                        data["agent_team"]["team_parallel"] = 1
                    tasks[1].agent_profile_snapshot_json = json.dumps(child_snapshot)
                    run.context_json = json.dumps(data)
                with patch.object(main, "schedule_run") as schedule:
                    response = self.resume(original["id"])
                self.assertEqual(response.status_code, 409, response.text)
                schedule.assert_not_called()
                with main.unit_of_work() as work:
                    self.assertEqual(len(work.runs.recent()), 1)
        self.assertEqual(original_team, original["agent_team"])

    def test_runtime_rejects_damaged_dependency_snapshot_without_invoking_model(self):
        run = self.create_run()
        with main.unit_of_work() as work:
            task = sorted(work.runs.get(run["id"]).tasks, key=lambda task: task.position)[1]
            snapshot = json.loads(task.agent_profile_snapshot_json)
            snapshot["team_member"]["depends_on_task_ids"] = ["foreign-task"]
            task.agent_profile_snapshot_json = json.dumps(snapshot)
        generate = AsyncMock(return_value="不应请求")
        saved = self.execute(run["id"], generate)
        self.assertEqual(saved["status"], "failed")
        generate.assert_not_awaited()
        self.assertTrue(all(not task["output"] for task in saved["tasks"]))

    def test_api_model_resume_checks_keys_and_keeps_public_response_non_sensitive(self):
        original = self.interrupt(self.create_run())
        with patch.object(main, "settings_data", return_value=self.settings.copy()), patch.object(main, "schedule_run") as schedule:
            response = self.resume(original["id"])
        self.assertEqual(response.status_code, 202, response.text)
        schedule.assert_called_once_with(response.json()["id"])
        for sensitive in (self.settings["api_key"], "secret_ref", "system_prompt", "workspace_model", "_agent_profile_config"):
            self.assertNotIn(sensitive, response.text)
        with main.unit_of_work() as work:
            self.assertNotIn(self.settings["api_key"], work.runs.get(response.json()["id"]).context_json)

    def test_completed_team_without_pending_calls_finishes_without_keys_or_duplicate_outputs(self):
        run = self.create_run()
        with main.unit_of_work() as work:
            work.runs.start(run["id"])
            for task in run["tasks"]:
                work.runs.start_task(run["id"], task["id"])
                work.runs.finish_task(run["id"], task["id"], "已有成果")
            work.runs.interrupt(run["id"])
        with patch.object(main, "schedule_run"):
            response = self.resume(run["id"])
        self.assertEqual(response.status_code, 202, response.text)
        generate = AsyncMock(return_value="不应再调用")
        saved = self.execute(response.json()["id"], generate)
        self.assertEqual(saved["status"], "completed")
        self.assertEqual([task["output"] for task in saved["tasks"]], ["已有成果", "已有成果"])
        generate.assert_not_awaited()

    def test_reused_upstream_output_still_obeys_recipient_capabilities(self):
        run = self.create_run(options={"root": {"capabilities": ["read_chapters"]}})
        tasks = self.tasks_by_name(self.view(run["id"]))
        with main.unit_of_work() as work:
            record = work.runs.get(run["id"])
            data = json.loads(record.context_json)
            data["included"] = [{"type": "chapter", "content": {"id": "chapter-private", "text": "章节私有材料"}}]
            record.context_json = json.dumps(data)
            work.runs.start(run["id"])
            work.runs.start_task(run["id"], tasks["root"]["id"])
            work.runs.finish_task(run["id"], tasks["root"]["id"], "上游含私有信息")
            work.runs.interrupt(run["id"])
        resumed = self.recover(run["id"])
        prompts = []

        async def generate(_client, _settings, _system, prompt, *_args):
            prompts.append(prompt)
            return "无权角色的独立成果"

        saved = self.execute(resumed["id"], generate)
        self.assertEqual(saved["status"], "completed")
        self.assertEqual(len(prompts), 1)
        self.assertNotIn("上游含私有信息", prompts[0])
        self.assertNotIn("章节私有材料", prompts[0])
        self.assertEqual(json.loads(prompts[0].split("参考材料：", 1)[1])["previous_agents"], [])
