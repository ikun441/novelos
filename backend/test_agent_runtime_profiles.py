import json
import os
import tempfile
import unittest
import asyncio
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend import main
from backend.app.schemas.writing import RunCreate
from backend.app.services.agent_runtime import execute_run


class AgentRuntimeProfileTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        for target, value in [
            ("backend.main.DATABASE", Path(directory.name) / "agent-runs.sqlite3"),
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

    def create_profile(self, failure_policy="stop", novel_id="novel-moon", capabilities=None):
        response = self.client.post("/api/agent-studio/agents", json={
            "novel_id": novel_id,
            "capabilities": capabilities or [],
            "name": "自定义审阅员", "role": "continuity-reviewer",
            "description": "检查故事连续性", "system_prompt": "只依据所选资料分析并标注证据。",
            "model": "profile-model",
            "model_params": {"temperature": 0.3, "top_p": 0.8, "max_output_tokens": 777, "reasoning_effort": "medium"},
            "failure_policy": failure_policy, "enabled": True,
        })
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def create_run(self, profile, roles=None):
        roles = roles or ["writer"]
        with main.unit_of_work() as work:
            return work.runs.create(RunCreate(
                novel_id="novel-moon", prompt="写出有证据支持的建议", roles=roles,
                agent_profile_ids={roles[0]: profile["id"]},
            ), "model")

    def test_profile_selection_is_validated_and_frozen_for_reproducible_runs(self):
        profile = self.create_profile()
        with self.assertRaises(HTTPException) as invalid_role:
            with main.unit_of_work() as work:
                work.runs.create(RunCreate.model_validate({
                "novel_id": "novel-moon", "prompt": "run", "roles": ["writer"],
                "agent_profile_ids": {"planner": profile["id"]},
                }), "model")
        self.assertEqual(invalid_role.exception.status_code, 422)
        with self.assertRaises(Exception):
            with main.unit_of_work() as work:
                work.runs.create(RunCreate(
                    novel_id="novel-moon", prompt="run", roles=["planner"],
                    agent_profile_ids={"planner": "missing-profile"},
                ), "model")

        run = self.create_run(profile)
        with main.unit_of_work() as work:
            snapshot = work.runs.view(run["id"], include_context_payload=True)["tasks"][0]["_agent_profile_config"]
        self.assertEqual(snapshot["revision"], 1)
        self.assertEqual(snapshot["capabilities"], [])
        self.assertEqual(snapshot["system_prompt"], profile["system_prompt"])
        changed = {
            key: profile[key]
            for key in (
                "name", "role", "description", "system_prompt",
                "model", "model_params", "failure_policy", "enabled",
            )
        }
        changed["system_prompt"] = "后续版本的新指令。"
        changed["revision"] = profile["revision"]
        updated = self.client.put(f"/api/agent-studio/agents/{profile['id']}", json=changed)
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(updated.json()["revision"], 2)

        calls = []

        async def generate(_client, settings, system_prompt, _user_prompt, max_tokens, model_params=None):
            calls.append((settings, system_prompt, max_tokens, model_params))
            return "基于证据的配置档案输出。"

        asyncio.run(execute_run(
            run["id"], main.unit_of_work, main.settings_data, main.ROLES, main.local_analysis, generate,
        ))
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0]["model"], "profile-model")
        self.assertIn(profile["system_prompt"], calls[0][1])
        self.assertNotIn("后续版本的新指令", calls[0][1])
        self.assertEqual(calls[0][2], 777)
        self.assertEqual(calls[0][3]["temperature"], 0.3)
        with main.unit_of_work() as work:
            saved = work.runs.view(run["id"], include_context_payload=True)
        self.assertEqual(saved["tasks"][0]["agent_profile"], {
            "id": profile["id"], "name": profile["name"],
            "role": profile["role"], "revision": 1,
        })
        audit = json.dumps(self.client.get("/api/audit-events").json(), ensure_ascii=False)
        self.assertNotIn(profile["system_prompt"], audit)
        self.assertEqual(saved["status"], "completed")

    def test_disabled_profiles_and_local_fallback_are_rejected_for_profile_runs(self):
        profile = self.create_profile()
        disabled = {
            key: profile[key]
            for key in (
                "name", "role", "description", "system_prompt",
                "model", "model_params", "failure_policy",
            )
        }
        disabled["enabled"] = False
        disabled["revision"] = profile["revision"]
        response = self.client.put(f"/api/agent-studio/agents/{profile['id']}", json=disabled)
        self.assertEqual(response.status_code, 200, response.text)
        with self.assertRaises(Exception):
            self.create_run(profile)

        with patch.object(main, "settings_data", side_effect=lambda values: {"api_key": ""}), \
                patch.object(main, "execute_run"):
            response = self.client.post("/api/runs", json={
                "novel_id": "novel-moon", "prompt": "use profile", "roles": ["writer"],
                "agent_profile_ids": {"writer": profile["id"]},
            })
        self.assertEqual(response.status_code, 400, response.text)

    def test_run_rejects_profile_bound_to_another_novel(self):
        other_novel = self.client.post("/api/novels", json={"title": "另一部作品"}).json()
        profile = self.create_profile(novel_id=other_novel["id"])
        with self.assertRaises(HTTPException) as foreign_profile:
            self.create_run(profile)
        self.assertEqual(foreign_profile.exception.status_code, 422)

    def test_runtime_filters_sources_images_and_cross_agent_outputs_by_capability(self):
        chapter_reader = self.create_profile(capabilities=["read_chapters", "read_images"])
        project_reader = self.create_profile(capabilities=["read_project"])
        with main.unit_of_work() as work:
            run = work.runs.create(RunCreate(
                novel_id="novel-moon", prompt="检查已授权资料",
                roles=["planner", "writer"],
                agent_profile_ids={"planner": chapter_reader["id"], "writer": project_reader["id"]},
            ), "model")
            stored_run = work.runs.get(run["id"])
            stored_run.context_json = json.dumps({"included": [
                {"type": "project", "id": "novel-moon", "title": "项目资料",
                 "source": "作品资料", "content": {"title": "项目私密标题", "genre": "奇幻", "description": "项目私密简介"}},
                {"type": "chapter", "id": "chapter-secret", "title": "密室章节",
                 "source": "章节 · 第 1 章", "content": {"id": "chapter-secret", "title": "密室章节",
                 "status": "草稿", "position": 0, "content": "章节私密正文"}},
            ], "preview": {"selected": []}}, ensure_ascii=False)
        calls = []

        async def generate(_client, _settings, _system_prompt, user_prompt, _max_tokens, _model_params=None, **kwargs):
            calls.append({"prompt": user_prompt, "images": kwargs.get("images")})
            return "章节权限产物" if len(calls) == 1 else "作品资料产物"

        asyncio.run(execute_run(
            run["id"], main.unit_of_work, main.settings_data, main.ROLES, main.local_analysis, generate,
            images=["临时图片上下文"],
        ))
        self.assertEqual(len(calls), 2)
        self.assertIn("章节私密正文", calls[0]["prompt"])
        self.assertNotIn("项目私密标题", calls[0]["prompt"])
        self.assertEqual(calls[0]["images"], ["临时图片上下文"])
        self.assertIn("项目私密标题", calls[1]["prompt"])
        self.assertNotIn("章节私密正文", calls[1]["prompt"])
        self.assertNotIn("章节权限产物", calls[1]["prompt"])
        self.assertIsNone(calls[1]["images"])

    def test_retry_and_continue_policies_are_applied_to_task_failures(self):
        retry_profile = self.create_profile("retry")
        retry_run = self.create_run(retry_profile)
        attempts = 0

        async def retrying_generate(*_arguments):
            nonlocal attempts
            attempts += 1
            if attempts < 3:
                raise ValueError("transient output failure")
            return "retry succeeded"

        asyncio.run(execute_run(
            retry_run["id"], main.unit_of_work, main.settings_data, main.ROLES, main.local_analysis, retrying_generate,
        ))
        self.assertEqual(attempts, 3)
        self.assertEqual(self.client.get(f"/api/runs/{retry_run['id']}").json()["status"], "completed")

        continue_profile = self.create_profile("continue")
        continue_run = self.create_run(continue_profile, ["planner", "editor"])
        calls = 0

        async def continuing_generate(*_arguments):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise ValueError("first task failed")
            return "second task completed"

        asyncio.run(execute_run(
            continue_run["id"], main.unit_of_work, main.settings_data, main.ROLES, main.local_analysis, continuing_generate,
        ))
        saved = self.client.get(f"/api/runs/{continue_run['id']}").json()
        self.assertEqual(saved["status"], "completed")
        self.assertEqual([task["status"] for task in saved["tasks"]], ["failed", "completed"])
        self.assertEqual(saved["tasks"][1]["output"], "second task completed")
        applied = self.client.post(f"/api/runs/{continue_run['id']}/apply")
        self.assertEqual(applied.status_code, 201, applied.text)
        self.assertEqual(applied.json()["kind"], "note")
        notes = self.client.get("/api/bootstrap").json()["notes"]
        applied_note = next(note for note in notes if note["id"] == applied.json()["id"])
        self.assertIn("second task completed", applied_note["content"])
        self.assertNotIn("first task failed", applied_note["content"])
        self.assertTrue(self.client.get(f"/api/runs/{continue_run['id']}").json()["applied"])
        events = [event["action"] for event in self.client.get("/api/audit-events").json()]
        self.assertIn("run.task_failed_continued", events)


if __name__ == "__main__":
    unittest.main()
