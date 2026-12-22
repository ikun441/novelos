import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import main
from backend.app.schemas.writing import RunCreate
from backend.app.services.agent_runtime import execute_run


class RecoveryCapabilityTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        for target, value in [
            ("backend.main.DATABASE", Path(directory.name) / "recovery-capabilities.sqlite3"),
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

    def create_profile(self, name, role, capabilities):
        response = self.client.post("/api/agent-studio/agents", json={
            "novel_id": "novel-moon", "name": name, "role": role,
            "description": "用于验证恢复后的 Agent 权限边界。",
            "system_prompt": "只使用已授权的材料。",
            "capabilities": capabilities, "enabled": True,
        })
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def test_resumed_completed_output_and_sources_remain_capability_scoped(self):
        cases = [
            ("低权限后续不得继承前序权限", [], False),
            ("同等授权可复用前序产物", ["read_project"], True),
        ]
        for case_name, downstream_capabilities, may_reuse in cases:
            with self.subTest(case=case_name):
                prior_profile = self.create_profile(
                    f"高权限前序-{case_name}", "planner", ["read_project"],
                )
                downstream_profile = self.create_profile(
                    f"后续-{case_name}", "writer", downstream_capabilities,
                )
                with main.unit_of_work() as work:
                    work.settings.save({
                        "base_url": "https://model.example/v1", "model": "mock-model",
                        "api_format": "chat_completions", "streaming": "false",
                    })
                    original = work.runs.create(RunCreate(
                        novel_id="novel-moon", prompt="检查恢复后的权限边界",
                        roles=["planner", "writer"],
                        agent_profile_ids={
                            "planner": prior_profile["id"],
                            "writer": downstream_profile["id"],
                        },
                    ), "model", main.settings_data(work.settings.values()))
                    stored = work.runs.get(original["id"])
                    stored.context_json = json.dumps({
                        "workspace_model": {
                            "base_url": "https://model.example/v1",
                            "model": "mock-model",
                            "api_format": "chat_completions",
                            "streaming": False,
                        },
                        "included": [{
                            "type": "project", "id": "novel-moon",
                            "title": "项目私密标记", "source": "作品资料",
                            "content": {"title": "PROJECT_PRIVATE_MARKER"},
                        }],
                        "preview": {"selected": []},
                    }, ensure_ascii=False)
                    first, second = original["tasks"]
                    self.assertTrue(work.runs.start(original["id"]))
                    self.assertTrue(work.runs.start_task(original["id"], first["id"]))
                    self.assertTrue(work.runs.finish_task(
                        original["id"], first["id"], "PRIOR_ARTIFACT_PRIVATE_MARKER",
                    ))
                    self.assertTrue(work.runs.start_task(original["id"], second["id"]))
                    work.runs.interrupt(original["id"])
                    resumed = work.runs.resume(original["id"], "novel-moon")

                received_contexts = []

                async def generate(_client, _settings, _system_prompt, user_prompt, _max_tokens, _model_params=None):
                    context_json = user_prompt.split("参考材料：", 1)[1]
                    received_contexts.append(json.loads(context_json))
                    return "恢复后的后续产物"

                asyncio.run(execute_run(
                    resumed["id"], main.unit_of_work, main.settings_data, main.ROLES,
                    main.local_analysis, generate,
                ))

                self.assertEqual(len(received_contexts), 1)
                selected_sources = received_contexts[0]["selected_sources"]
                previous_agents = received_contexts[0]["previous_agents"]
                if may_reuse:
                    self.assertTrue(any(
                        source["content"].get("title") == "PROJECT_PRIVATE_MARKER"
                        for source in selected_sources
                    ))
                    self.assertEqual(len(previous_agents), 1)
                    self.assertEqual(previous_agents[0]["output"], "PRIOR_ARTIFACT_PRIVATE_MARKER")
                else:
                    self.assertEqual(selected_sources, [])
                    self.assertEqual(previous_agents, [])


if __name__ == "__main__":
    unittest.main()
