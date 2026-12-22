import asyncio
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
from backend.app.models import AgentProfile, AgentProvider
from backend.app.repositories.writing import AuditRepository
from backend.app.schemas.writing import RunCreate
from backend.app.services.agent_runtime import execute_run


class RunRecoveryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        for target, value in [
            ("backend.main.DATABASE", Path(directory.name) / "recovery.sqlite3"),
            ("backend.app.core.secrets.LOCAL_ENV_FILE", Path(directory.name) / ".env.local"),
        ]:
            change = patch(target, value)
            change.start()
            self.addCleanup(change.stop)
        environment = patch.dict(os.environ, {
            "OPENAI_API_KEY": "", "OPENAI_BASE_URL": "",
            "OPENAI_MODEL": "", "OPENAI_API_FORMAT": "",
        })
        environment.start()
        self.addCleanup(environment.stop)
        self.client = TestClient(main.app, raise_server_exceptions=False)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def create_run(self, mode="local", profiles=None, roles=None):
        with main.unit_of_work() as work:
            return work.runs.create(RunCreate(
                novel_id="novel-moon", prompt="保留的创作要求", roles=roles or ["writer"],
                agent_profile_ids=profiles or {},
            ), mode, main.settings_data(work.settings.values()))

    def interrupted_run(self, **options):
        run = self.create_run(**options)
        with main.unit_of_work() as work:
            work.runs.interrupt(run["id"])
        return run

    def resume(self, run_id, **overrides):
        return self.client.post(f"/api/runs/{run_id}/resume", json={
            "novel_id": "novel-moon", "confirm_retry": True, **overrides,
        })

    def create_profile(self, **overrides):
        response = self.client.post("/api/agent-studio/agents", json={
            "novel_id": "novel-moon", "name": "续跑写手", "role": "writer",
            "system_prompt": "只使用已授权的材料。", **overrides,
        })
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def test_concurrent_resume_admits_one_independent_run(self):
        original = self.interrupted_run()
        barrier = Barrier(2)

        def resume(_index):
            barrier.wait(timeout=5)
            try:
                with main.unit_of_work() as work:
                    return 202, work.runs.resume(original["id"], "novel-moon")
            except HTTPException as error:
                return error.status_code, None

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(resume, range(2)))
        self.assertEqual(sorted(result[0] for result in results), [202, 409])
        runs = self.client.get("/api/bootstrap").json()["runs"]
        self.assertEqual(len(runs), 2)
        self.assertEqual(sum(run["resumed_from_id"] == original["id"] for run in runs), 1)
        events = self.client.get("/api/audit-events").json()
        self.assertEqual(sum(event["action"] == "run.resumed" for event in events), 1)

    def test_another_active_run_blocks_recovery(self):
        original = self.interrupted_run()
        active = self.create_run()
        rejected = self.resume(original["id"])
        self.assertEqual(rejected.status_code, 409, rejected.text)
        self.assertEqual(len(self.client.get("/api/bootstrap").json()["runs"]), 2)
        self.assertEqual(self.client.get(f"/api/runs/{active['id']}").json()["status"], "queued")

    def test_resume_requires_explicit_confirmation_and_rejects_extra_fields(self):
        original = self.interrupted_run()
        for payload in (
            {"novel_id": "novel-moon"},
            {"novel_id": "novel-moon", "confirm_retry": False},
            {"novel_id": "novel-moon", "confirm_retry": True, "prompt": "替换要求"},
        ):
            with self.subTest(payload=payload):
                response = self.client.post(f"/api/runs/{original['id']}/resume", json=payload)
                self.assertEqual(response.status_code, 422, response.text)
        self.assertTrue(self.client.get(f"/api/runs/{original['id']}").json()["can_resume"])

    def test_api_resumes_local_run_and_rejects_repeated_resume(self):
        original = self.interrupted_run()
        generated = AsyncMock(side_effect=AssertionError("Local recovery must not invoke the model"))
        with patch.object(main, "generate_text", generated):
            response = self.resume(original["id"])
        self.assertEqual(response.status_code, 202, response.text)
        resumed = response.json()
        self.assertNotEqual(resumed["id"], original["id"])
        self.client.portal.call(asyncio.sleep, 0.1)
        saved = self.client.get(f"/api/runs/{resumed['id']}").json()
        self.assertEqual(saved["status"], "completed")
        self.assertEqual(saved["resumed_from_id"], original["id"])
        self.assertEqual(self.resume(original["id"]).status_code, 409)
        generated.assert_not_awaited()

    def test_missing_model_key_rolls_back_resumed_run_and_audit(self):
        original = self.interrupted_run(mode="model")
        with patch.object(main, "execute_run", AsyncMock()) as execute:
            rejected = self.resume(original["id"])
        self.assertEqual(rejected.status_code, 409, rejected.text)
        execute.assert_not_called()
        runs = self.client.get("/api/bootstrap").json()["runs"]
        self.assertEqual([run["id"] for run in runs], [original["id"]])
        self.assertTrue(runs[0]["can_resume"])
        events = self.client.get("/api/audit-events").json()
        self.assertNotIn("run.resumed", [event["action"] for event in events])

    def test_profile_changes_disallow_recovery(self):
        for mutation in ("revision", "disabled", "deleted"):
            with self.subTest(mutation=mutation):
                profile = self.create_profile()
                original = self.interrupted_run(profiles={"writer": profile["id"]})
                with main.unit_of_work() as work:
                    current = work.session.get(AgentProfile, profile["id"])
                    if mutation == "deleted":
                        work.session.delete(current)
                    elif mutation == "disabled":
                        current.enabled = False
                    else:
                        current.revision += 1
                rejected = self.resume(original["id"])
                self.assertEqual(rejected.status_code, 409, rejected.text)
                self.assertIn("Agent 档案", rejected.text)

    def test_provider_change_or_missing_key_disallows_recovery(self):
        provider_response = self.client.post("/api/agent-studio/providers", json={
            "name": "续跑服务", "base_url": "https://provider.example/v1",
            "model": "test-model", "api_format": "responses", "streaming": False,
        })
        self.assertEqual(provider_response.status_code, 201, provider_response.text)
        provider = provider_response.json()
        profile = self.create_profile(provider_id=provider["id"])
        original = self.interrupted_run(mode="model", profiles={"writer": profile["id"]})
        with patch.object(main.SECRET_STORE, "get", return_value="workspace-test-key"):
            missing_key = self.resume(original["id"])
        self.assertEqual(missing_key.status_code, 409, missing_key.text)
        self.assertIn("密钥", missing_key.text)
        with main.unit_of_work() as work:
            work.session.get(AgentProvider, provider["id"]).revision += 1
        changed = self.resume(original["id"])
        self.assertEqual(changed.status_code, 409, changed.text)
        self.assertIn("Provider", changed.text)

    def test_legacy_and_transient_image_runs_are_not_resumable(self):
        for flag in ("legacy", "images"):
            with self.subTest(flag=flag):
                original = self.interrupted_run()
                with main.unit_of_work() as work:
                    saved = work.runs.get(original["id"])
                    if flag == "legacy":
                        saved.recovery_supported = False
                    else:
                        saved.images_requested = True
                response = self.resume(original["id"])
                self.assertEqual(response.status_code, 409, response.text)
                self.assertFalse(self.client.get(f"/api/runs/{original['id']}").json()["can_resume"])

    def test_original_worker_cannot_modify_independent_recovery_tasks(self):
        original = self.interrupted_run()
        with main.unit_of_work() as work:
            resumed = work.runs.resume(original["id"], "novel-moon")
            self.assertTrue(work.runs.start(resumed["id"]))
            self.assertTrue(work.runs.start_task(resumed["id"], resumed["tasks"][0]["id"]))
            self.assertFalse(work.runs.finish_task(original["id"], original["tasks"][0]["id"], "迟到成果"))
            self.assertFalse(work.runs.finish_task(original["id"], resumed["tasks"][0]["id"], "串写成果"))
            self.assertFalse(work.runs.fail_task(original["id"], original["tasks"][0]["id"], "迟到错误"))
            self.assertFalse(work.runs.complete(original["id"]))
            self.assertTrue(work.runs.finish_task(resumed["id"], resumed["tasks"][0]["id"], "续跑成果"))
            self.assertTrue(work.runs.complete(resumed["id"]))
        saved = self.client.get(f"/api/runs/{resumed['id']}").json()
        self.assertEqual(saved["tasks"][0]["output"], "续跑成果")
        self.assertEqual(self.client.get(f"/api/runs/{original['id']}").json()["status"], "interrupted")

    def test_restart_preserves_context_and_configuration_without_persisting_keys(self):
        with main.unit_of_work() as work:
            work.settings.save({"model": "frozen-model", "streaming": "false"})
        original = self.create_run(mode="model")
        main.initialize()
        with main.unit_of_work() as work:
            work.settings.save({"model": "new-model", "streaming": "true"})
            resumed = work.runs.resume(original["id"], "novel-moon")
            self.assertEqual(work.runs.get(original["id"]).context_json, work.runs.get(resumed["id"]).context_json)
            self.assertNotIn("api_key", work.runs.get(resumed["id"]).context_json)
        received = []

        async def generate(_client, settings, _system, _prompt, _limit):
            received.append(settings)
            return "安全续跑成果"

        with patch.object(main.SECRET_STORE, "get", return_value="current-test-key"):
            asyncio.run(execute_run(
                resumed["id"], main.unit_of_work, main.settings_data, main.ROLES, main.local_analysis, generate,
            ))
        self.assertEqual(received[0]["model"], "frozen-model")
        self.assertFalse(received[0]["streaming"])
        self.assertEqual(received[0]["api_key"], "current-test-key")
        public = self.client.get(f"/api/runs/{resumed['id']}").text
        self.assertNotIn("current-test-key", public)
        self.assertNotIn("frozen-model", public)

    def test_continue_failure_is_not_retried_and_successful_step_can_complete(self):
        profile = self.create_profile(failure_policy="continue")
        original = self.create_run(mode="model", profiles={"writer": profile["id"]}, roles=["writer", "editor"])
        with main.unit_of_work() as work:
            work.runs.start(original["id"])
            work.runs.start_task(original["id"], original["tasks"][0]["id"])
            work.runs.fail_task(original["id"], original["tasks"][0]["id"], "原有失败", continue_run=True)
            work.runs.interrupt(original["id"])
            resumed = work.runs.resume(original["id"], "novel-moon")
        generate = AsyncMock(return_value="审校成功成果")
        asyncio.run(execute_run(
            resumed["id"], main.unit_of_work, main.settings_data, main.ROLES, main.local_analysis, generate,
        ))
        generate.assert_awaited_once()
        saved = self.client.get(f"/api/runs/{resumed['id']}").json()
        self.assertEqual(saved["status"], "completed")
        self.assertEqual([task["status"] for task in saved["tasks"]], ["failed", "completed"])
        self.assertEqual(saved["tasks"][0]["error"], "原有失败")

    def test_recovery_audit_failure_rolls_back_all_new_records(self):
        original = self.interrupted_run()
        record = AuditRepository.record

        def fail_record(repository, action, *arguments, **keywords):
            if action == "run.resumed":
                raise RuntimeError("audit failure")
            return record(repository, action, *arguments, **keywords)

        with patch.object(AuditRepository, "record", fail_record):
            response = self.resume(original["id"])
        self.assertEqual(response.status_code, 500, response.text)
        with main.unit_of_work() as work:
            self.assertEqual(len(work.runs.recent()), 1)
            self.assertTrue(work.runs.view(original["id"])["can_resume"])
