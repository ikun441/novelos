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


class AgentProviderTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        for target, value in [
            ("backend.main.DATABASE", Path(directory.name) / "providers.sqlite3"),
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

    @staticmethod
    def provider_payload():
        return {
            "name": "创作服务", "base_url": "https://provider.example/v1/",
            "model": "vision-model", "api_format": "chat_completions", "streaming": False,
        }

    def create_provider(self):
        response = self.client.post("/api/agent-studio/providers", json=self.provider_payload())
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def create_profile(self, provider_id):
        response = self.client.post("/api/agent-studio/agents", json={
            "novel_id": "novel-moon", "name": "专属写手", "role": "writer",
            "system_prompt": "遵循作品约束。", "provider_id": provider_id,
            "model_params": {"max_output_tokens": 500},
        })
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def test_provider_crud_keeps_credentials_write_only_and_protects_references(self):
        provider = self.create_provider()
        self.assertFalse(provider["has_api_key"])
        self.assertNotIn("api_key", provider)
        missing_secret = self.client.post(f"/api/agent-studio/providers/{provider['id']}/test")
        self.assertEqual(missing_secret.status_code, 400, missing_secret.text)
        secret = "provider-secret-do-not-return"
        saved_secret = self.client.put(
            f"/api/agent-studio/providers/{provider['id']}/secret", json={"api_key": secret},
        )
        self.assertEqual(saved_secret.status_code, 200, saved_secret.text)
        self.assertTrue(saved_secret.json()["has_api_key"])
        self.assertNotIn(secret, saved_secret.text)

        profile = self.create_profile(provider["id"])
        self.assertEqual(profile["provider_id"], provider["id"])
        listing = self.client.get("/api/agent-studio/providers").json()
        self.assertTrue(listing[0]["has_api_key"])
        self.assertNotIn(secret, json.dumps(listing))

        blocked = self.client.delete(f"/api/agent-studio/providers/{provider['id']}?revision=1")
        self.assertEqual(blocked.status_code, 409, blocked.text)
        changed = {key: profile[key] for key in (
            "novel_id", "name", "role", "description", "system_prompt",
            "model", "model_params", "capabilities", "failure_policy", "enabled",
        )}
        changed.update(provider_id=None, revision=profile["revision"])
        detached = self.client.put(f"/api/agent-studio/agents/{profile['id']}", json=changed)
        self.assertEqual(detached.status_code, 200, detached.text)
        self.assertIsNone(detached.json()["provider_id"])
        deleted = self.client.delete(f"/api/agent-studio/providers/{provider['id']}?revision=1")
        self.assertEqual(deleted.status_code, 204)
        self.assertEqual(main.SECRET_STORE.get_for_reference(f"agent-provider-{provider['id']}"), "")

    def test_profile_run_freezes_safe_provider_settings_and_uses_provider_secret(self):
        provider = self.create_provider()
        secret = "runtime-provider-secret"
        self.client.put(
            f"/api/agent-studio/providers/{provider['id']}/secret", json={"api_key": secret},
        )
        profile = self.create_profile(provider["id"])
        with main.unit_of_work() as work:
            run = work.runs.create(RunCreate(
                novel_id="novel-moon", prompt="写一段", roles=["writer"],
                agent_profile_ids={"writer": profile["id"]},
            ), "model")
            snapshot = work.runs.view(run["id"], include_context_payload=True)["tasks"][0]["_agent_profile_config"]
        self.assertEqual(snapshot["provider"]["model"], "vision-model")
        self.assertEqual(snapshot["provider"]["revision"], 1)
        self.assertEqual(snapshot["provider"]["secret_ref"], f"agent-provider-{provider['id']}")
        self.assertNotIn(secret, json.dumps(snapshot))

        captured = []

        async def generate(_client, settings, _system_prompt, _prompt, _max_tokens, _model_params=None):
            captured.append(settings)
            return "完成。"

        asyncio.run(execute_run(
            run["id"], main.unit_of_work,
            lambda _values: {"api_key": "global-key", "base_url": "https://global.example/v1",
                             "model": "global-model", "api_format": "responses", "streaming": True},
            main.ROLES, main.local_analysis, generate, secret_store=main.SECRET_STORE,
        ))
        self.assertEqual(captured[0]["api_key"], secret)
        self.assertEqual(captured[0]["base_url"], "https://provider.example/v1")
        self.assertEqual(captured[0]["api_format"], "chat_completions")
        self.assertFalse(captured[0]["streaming"])

    def test_provider_validation_and_optimistic_revision(self):
        invalid = self.client.post("/api/agent-studio/providers", json=self.provider_payload() | {"base_url": "javascript:alert(1)"})
        self.assertEqual(invalid.status_code, 422)
        provider = self.create_provider()
        changed = self.provider_payload() | {"name": "第二模型", "revision": 1}
        updated = self.client.put(f"/api/agent-studio/providers/{provider['id']}", json=changed)
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(updated.json()["revision"], 2)
        stale = self.client.put(f"/api/agent-studio/providers/{provider['id']}", json=changed)
        self.assertEqual(stale.status_code, 409, stale.text)


if __name__ == "__main__":
    unittest.main()
