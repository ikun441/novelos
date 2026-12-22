import asyncio
import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend import main
from backend.app.repositories.writing import AuditRepository
from backend.app.schemas.writing import RunCreate
from backend.app.services.agent_runtime import execute_run


class RunTransactionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        for target, value in [
            ("backend.main.DATABASE", Path(directory.name) / "runs.sqlite3"),
            ("backend.app.core.secrets.LOCAL_ENV_FILE", Path(directory.name) / ".env.local"),
        ]:
            change = patch(target, value)
            change.start()
            self.addCleanup(change.stop)
        environment = patch.dict(os.environ, {
            "OPENAI_API_KEY": "", "OPENAI_BASE_URL": "", "OPENAI_MODEL": "", "OPENAI_API_FORMAT": "",
        })
        environment.start()
        self.addCleanup(environment.stop)
        self.client = TestClient(main.app, raise_server_exceptions=False)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def create_run(self, mode="local", roles=None, context=None):
        with main.unit_of_work() as work:
            return work.runs.create(RunCreate(
                novel_id="novel-moon", prompt="保持原文的创作任务", roles=roles or ["planner", "editor"], context=context or {}
            ), mode, main.settings_data(work.settings.values()))

    def completed_run(self, mode="local", roles=None, output="已完成的创作产物。"):
        run = self.create_run(mode, roles)
        with main.unit_of_work() as work:
            self.assertTrue(work.runs.start(run["id"]))
            for task in run["tasks"]:
                self.assertTrue(work.runs.start_task(run["id"], task["id"]))
                self.assertTrue(work.runs.finish_task(run["id"], task["id"], output))
            self.assertTrue(work.runs.complete(run["id"]))
        return run

    def parallel_apply(self, run_id):
        barrier = Barrier(2)

        def apply(index):
            barrier.wait(timeout=5)
            try:
                return 201, main.apply_run(run_id)
            except HTTPException as error:
                return error.status_code, None

        with ThreadPoolExecutor(max_workers=2) as executor:
            return list(executor.map(apply, range(2)))

    def test_concurrent_creation_admits_one_active_run(self):
        barrier = Barrier(2)

        def create(index):
            barrier.wait(timeout=5)
            try:
                return 201, self.create_run()
            except HTTPException as error:
                return error.status_code, None

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(create, range(2)))
        self.assertEqual(sorted(result[0] for result in results), [201, 409])
        with main.unit_of_work() as work:
            self.assertEqual(len(work.runs.recent()), 1)
        events = self.client.get("/api/audit-events").json()
        self.assertEqual([event["action"] for event in events], ["run.created"])

    def test_concurrent_local_apply_creates_one_note(self):
        before = len(self.client.get("/api/bootstrap").json()["notes"])
        run = self.completed_run()
        results = self.parallel_apply(run["id"])
        self.assertEqual(sorted(result[0] for result in results), [201, 409])
        notes = self.client.get("/api/bootstrap").json()["notes"]
        self.assertEqual(len(notes), before + 1)
        note_id = next(result[1]["id"] for result in results if result[0] == 201)
        note = next(note for note in notes if note["id"] == note_id)
        self.assertIn(chr(10) * 2 + "---" + chr(10) * 2, note["content"])
        events = self.client.get("/api/audit-events").json()
        self.assertEqual(sum(event["action"] == "run.applied" for event in events), 1)

    def test_concurrent_model_apply_creates_one_draft(self):
        before = self.client.get("/api/novels/novel-moon").json()["chapters"]
        run = self.completed_run(mode="model", roles=["writer"], output="新生成的正文。")
        results = self.parallel_apply(run["id"])
        self.assertEqual(sorted(result[0] for result in results), [201, 409])
        after = self.client.get("/api/novels/novel-moon").json()["chapters"]
        self.assertEqual(after[:-1], before)
        self.assertEqual(after[-1]["content"], "新生成的正文。")
        self.assertEqual(after[-1]["status"], "草稿")

    def test_apply_audit_failure_rolls_back_draft_and_claim(self):
        before = self.client.get("/api/novels/novel-moon").json()["chapters"]
        run = self.completed_run(mode="model", roles=["writer"])
        original = AuditRepository.record

        def record(repository, action, *arguments, **keywords):
            if action == "run.applied":
                raise RuntimeError("audit failure")
            return original(repository, action, *arguments, **keywords)

        with patch.object(AuditRepository, "record", record):
            response = self.client.post(f"/api/runs/{run['id']}/apply")
        self.assertEqual(response.status_code, 500)
        self.assertFalse(self.client.get(f"/api/runs/{run['id']}").json()["applied"])
        self.assertEqual(self.client.get("/api/novels/novel-moon").json()["chapters"], before)
        self.assertEqual(self.client.post(f"/api/runs/{run['id']}/apply").status_code, 201)

    def test_cancelled_queued_run_cannot_restart(self):
        run = self.create_run()
        with main.unit_of_work() as work:
            cancelled = work.runs.cancel(run["id"])
            self.assertFalse(work.runs.start(run["id"]))
            self.assertFalse(work.runs.start_task(run["id"], run["tasks"][0]["id"]))
            self.assertEqual(work.runs.cancel(run["id"])["status"], "cancelled")
        self.assertTrue(all(task["status"] == "cancelled" for task in cancelled["tasks"]))
        events = self.client.get("/api/audit-events").json()
        self.assertEqual(sum(event["action"] == "run.cancelled" for event in events), 1)

    def test_interrupted_run_forks_and_preserves_completed_outputs(self):
        run = self.create_run(mode="model", roles=["planner", "editor"])
        first, second = run["tasks"]
        with main.unit_of_work() as work:
            self.assertTrue(work.runs.start(run["id"]))
            self.assertTrue(work.runs.start_task(run["id"], first["id"]))
            self.assertTrue(work.runs.finish_task(run["id"], first["id"], "保留的规划成果。"))
            self.assertTrue(work.runs.start_task(run["id"], second["id"]))
            work.runs.interrupt(run["id"])
            resumed = work.runs.resume(run["id"], "novel-moon")

        self.assertNotEqual(resumed["id"], run["id"])
        self.assertEqual(resumed["resumed_from_id"], run["id"])
        self.assertEqual([task["status"] for task in resumed["tasks"]], ["completed", "queued"])
        self.assertEqual(resumed["tasks"][0]["output"], "保留的规划成果。")
        self.assertFalse(self.client.get(f"/api/runs/{run['id']}").json()["can_resume"])

    def test_resume_execution_skips_completed_tasks_and_reuses_permitted_output(self):
        run = self.create_run(mode="model", roles=["planner", "editor"])
        first, second = run["tasks"]
        with main.unit_of_work() as work:
            self.assertTrue(work.runs.start(run["id"]))
            self.assertTrue(work.runs.start_task(run["id"], first["id"]))
            self.assertTrue(work.runs.finish_task(run["id"], first["id"], "保留的规划成果。"))
            self.assertTrue(work.runs.start_task(run["id"], second["id"]))
            work.runs.interrupt(run["id"])
            resumed = work.runs.resume(run["id"], "novel-moon")
        received = []

        async def generate(_client, _settings, _system_prompt, prompt, _max_tokens):
            received.append(json.loads(prompt.split(chr(10) * 2 + "参考材料：", 1)[1]))
            return "续跑后的审校成果。"

        asyncio.run(execute_run(
            resumed["id"], main.unit_of_work, main.settings_data, main.ROLES, main.local_analysis, generate
        ))
        self.assertEqual(len(received), 1)
        self.assertEqual(received[0]["previous_agents"][0]["output"], "保留的规划成果。")
        saved = self.client.get(f"/api/runs/{resumed['id']}").json()
        self.assertEqual(saved["status"], "completed")
        self.assertEqual([task["status"] for task in saved["tasks"]], ["completed", "completed"])

    def test_resume_rejects_cross_novel_and_non_interrupted_runs(self):
        run = self.create_run()
        wrong_novel = self.client.post(f"/api/runs/{run['id']}/resume", json={
            "novel_id": "missing-novel", "confirm_retry": True,
        })
        self.assertEqual(wrong_novel.status_code, 404, wrong_novel.text)
        response = self.client.post(f"/api/runs/{run['id']}/resume", json={
            "novel_id": "novel-moon", "confirm_retry": True,
        })
        self.assertEqual(response.status_code, 409, response.text)

    def test_cancelled_running_run_keeps_completed_output_and_rejects_late_writes(self):
        run = self.create_run()
        first, second = run["tasks"]
        with main.unit_of_work() as work:
            work.runs.start(run["id"])
            work.runs.start_task(run["id"], first["id"])
            work.runs.finish_task(run["id"], first["id"], "先前已完成的产物。")
            work.runs.start_task(run["id"], second["id"])
            work.runs.cancel(run["id"])
            self.assertFalse(work.runs.finish_task(run["id"], second["id"], "迟到的结果"))
            self.assertFalse(work.runs.fail_task(run["id"], second["id"], "迟到的错误"))
            self.assertFalse(work.runs.complete(run["id"]))
        saved = self.client.get(f"/api/runs/{run['id']}").json()
        self.assertEqual(saved["status"], "cancelled")
        self.assertEqual(saved["tasks"][0]["output"], "先前已完成的产物。")
        self.assertEqual(saved["tasks"][1]["output"], "")

    def test_failed_run_skips_waiting_tasks_and_cannot_complete_or_apply(self):
        run = self.create_run()
        with main.unit_of_work() as work:
            work.runs.start(run["id"])
            work.runs.start_task(run["id"], run["tasks"][0]["id"])
            self.assertTrue(work.runs.fail_task(run["id"], run["tasks"][0]["id"], "模型响应失败。"))
            self.assertFalse(work.runs.complete(run["id"]))
        saved = self.client.get(f"/api/runs/{run['id']}").json()
        self.assertEqual([task["status"] for task in saved["tasks"]], ["failed", "skipped"])
        self.assertEqual(self.client.post(f"/api/runs/{run['id']}/apply").status_code, 409)

    def test_cancelled_worker_persists_interrupted_state(self):
        run = self.create_run(mode="model")

        async def interrupt():
            started = asyncio.Event()

            async def generate(*arguments):
                started.set()
                await asyncio.Event().wait()

            worker = asyncio.create_task(execute_run(
                run["id"], main.unit_of_work, main.settings_data, main.ROLES, main.local_analysis, generate
            ))
            await asyncio.wait_for(started.wait(), timeout=3)
            worker.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await worker

        asyncio.run(interrupt())
        saved = self.client.get(f"/api/runs/{run['id']}").json()
        self.assertEqual(saved["status"], "interrupted")
        self.assertTrue(all(task["status"] == "interrupted" for task in saved["tasks"]))

    def test_model_context_contains_structured_world_and_previous_outputs(self):
        novel = self.client.get("/api/novels/novel-moon").json()
        context_selection = {
            "mode": "current", "anchor_chapter_id": novel["chapters"][0]["id"],
            "chapter_ids": [], "neighbor_count": 1,
            "entity_ids": [entity["id"] for entity in novel["entities"]],
        }
        run = self.create_run(mode="model", context=context_selection)
        contexts = []

        async def generate(client, settings, system, prompt, max_tokens):
            contexts.append(json.loads(prompt.split(chr(10) * 2 + "参考材料：", 1)[1]))
            return f"产物{len(contexts)}"

        asyncio.run(execute_run(
            run["id"], main.unit_of_work, main.settings_data, main.ROLES, main.local_analysis, generate
        ))
        self.assertEqual(len(contexts), 2)
        self.assertEqual(contexts[0]["previous_agents"], [])
        self.assertEqual(contexts[1]["previous_agents"][0]["output"], "产物1")
        world_sources = [item["content"] for item in contexts[0]["selected_sources"] if item["type"] == "entity"]
        self.assertTrue(world_sources)
        self.assertTrue(all(isinstance(entity["tags"], list) for entity in world_sources))
        self.assertEqual(self.client.get(f"/api/runs/{run['id']}").json()["status"], "completed")

    def test_oversized_analysis_is_retained_without_claiming_adoption(self):
        run = self.completed_run(roles=["planner"], output="字" * 20001)
        before = len(self.client.get("/api/bootstrap").json()["notes"])
        response = self.client.post(f"/api/runs/{run['id']}/apply")
        self.assertEqual(response.status_code, 409)
        saved = self.client.get(f"/api/runs/{run['id']}").json()
        self.assertFalse(saved["applied"])
        self.assertEqual(saved["tasks"][0]["output"], "字" * 20001)
        self.assertEqual(len(self.client.get("/api/bootstrap").json()["notes"]), before)
