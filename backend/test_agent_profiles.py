import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import main
from backend.app.repositories.writing import AuditRepository


class AgentProfileApiTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        for target, value in [
            ("backend.main.DATABASE", Path(directory.name) / "agent-profiles.sqlite3"),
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

    @staticmethod
    def payload():
        return {
            "name": "世界观审阅员",
            "role": "world-analyst",
            "description": "根据已确认资料检查一致性。",
            "system_prompt": "只依据作者确认的设定，缺少依据时明确提问。",
            "model": "gpt-6.1-sol",
            "model_params": {
                "temperature": 0.2,
                "max_output_tokens": 4096,
                "reasoning_effort": "medium",
            },
            "failure_policy": "stop",
            "enabled": True,
        }

    def test_profile_crud_revision_persistence_and_audit_redaction(self):
        created = self.client.post("/api/agent-studio/agents", json=self.payload())
        self.assertEqual(created.status_code, 201, created.text)
        profile = created.json()
        self.assertEqual(profile["revision"], 1)
        self.assertEqual(profile["model_params"]["max_output_tokens"], 4096)
        self.assertEqual(self.client.get("/api/agent-studio/agents").json(), [profile])
        self.assertEqual(self.client.get(f"/api/agent-studio/agents/{profile['id']}").json(), profile)

        changed = self.payload() | {
            "name": "世界观审阅员二号",
            "enabled": False,
            "revision": profile["revision"],
        }
        updated = self.client.put(f"/api/agent-studio/agents/{profile['id']}", json=changed)
        self.assertEqual(updated.status_code, 200, updated.text)
        saved = updated.json()
        self.assertEqual(saved["revision"], 2)
        self.assertFalse(saved["enabled"])
        stale = self.client.put(f"/api/agent-studio/agents/{profile['id']}", json=changed)
        self.assertEqual(stale.status_code, 409, stale.text)
        self.assertEqual(self.client.get(f"/api/agent-studio/agents/{profile['id']}").json(), saved)

        events = self.client.get("/api/audit-events").json()
        self.assertEqual([item["action"] for item in events], [
            "agent_profile.updated", "agent_profile.created",
        ])
        self.assertNotIn(profile["system_prompt"], json.dumps(events))

        stale_delete = self.client.delete(f"/api/agent-studio/agents/{profile['id']}?revision=1")
        self.assertEqual(stale_delete.status_code, 409, stale_delete.text)
        deleted = self.client.delete(f"/api/agent-studio/agents/{profile['id']}?revision=2")
        self.assertEqual(deleted.status_code, 204)
        self.assertEqual(self.client.get("/api/agent-studio/agents").json(), [])
        self.assertEqual(self.client.get(f"/api/agent-studio/agents/{profile['id']}").status_code, 404)

    def test_profile_parameters_reject_unknown_or_out_of_range_values(self):
        for invalid in (
            {"unexpected": "provider-field"},
            {"temperature": 2.1},
            {"top_p": -0.1},
            {"max_output_tokens": 0},
            {"reasoning_effort": "unrestricted"},
        ):
            with self.subTest(invalid=invalid):
                response = self.client.post(
                    "/api/agent-studio/agents",
                    json=self.payload() | {"model_params": invalid},
                )
                self.assertEqual(response.status_code, 422, response.text)
        blank = self.client.post(
            "/api/agent-studio/agents", json=self.payload() | {"system_prompt": "  "},
        )
        self.assertEqual(blank.status_code, 422, blank.text)
        extra = self.client.post(
            "/api/agent-studio/agents", json=self.payload() | {"api_key": "must-not-be-accepted"},
        )
        self.assertEqual(extra.status_code, 422, extra.text)
        self.assertEqual(self.client.get("/api/agent-studio/agents").json(), [])

    def test_capabilities_default_to_deny_and_reject_unknown_or_incomplete_grants(self):
        created = self.client.post("/api/agent-studio/agents", json=self.payload())
        self.assertEqual(created.status_code, 201, created.text)
        self.assertEqual(created.json()["capabilities"], [])
        graph_reader = self.client.post(
            "/api/agent-studio/agents",
            json=self.payload() | {"name": "独立剧情读取档案", "capabilities": ["read_story_graph"]},
        )
        self.assertEqual(graph_reader.status_code, 201, graph_reader.text)
        self.assertEqual(graph_reader.json()["capabilities"], ["read_story_graph"])
        for capabilities in (["read_unknown"], ["read_character_psychology"], ["read_project", "read_project"]):
            with self.subTest(capabilities=capabilities):
                rejected = self.client.post(
                    "/api/agent-studio/agents", json=self.payload() | {"capabilities": capabilities},
                )
                self.assertEqual(rejected.status_code, 422, rejected.text)

    def test_profiles_are_listed_and_accessed_within_their_novel_scope(self):
        first_novel = self.client.post("/api/novels", json={"title": "作品甲"}).json()
        second_novel = self.client.post("/api/novels", json={"title": "作品乙"}).json()
        global_profile = self.client.post("/api/agent-studio/agents", json=self.payload()).json()
        first_profile = self.client.post(
            "/api/agent-studio/agents", json=self.payload() | {"name": "甲专属", "novel_id": first_novel["id"]},
        ).json()
        second_profile = self.client.post(
            "/api/agent-studio/agents", json=self.payload() | {"name": "乙专属", "novel_id": second_novel["id"]},
        ).json()

        first_ids = {item["id"] for item in self.client.get(
            f"/api/agent-studio/agents?novel_id={first_novel['id']}",
        ).json()}
        second_ids = {item["id"] for item in self.client.get(
            f"/api/agent-studio/agents?novel_id={second_novel['id']}",
        ).json()}
        self.assertEqual(first_ids, {global_profile["id"], first_profile["id"]})
        self.assertEqual(second_ids, {global_profile["id"], second_profile["id"]})
        self.assertEqual(
            self.client.get(f"/api/agent-studio/agents/{second_profile['id']}?novel_id={first_novel['id']}").status_code,
            404,
        )
        self.assertEqual(
            self.client.delete(
                f"/api/agent-studio/agents/{second_profile['id']}?revision=1&novel_id={first_novel['id']}",
            ).status_code,
            404,
        )
        moved = self.client.put(
            f"/api/agent-studio/agents/{first_profile['id']}?novel_id={first_novel['id']}",
            json=self.payload() | {"novel_id": second_novel["id"], "revision": 1},
        )
        self.assertEqual(moved.status_code, 422, moved.text)
        invalid_scope = self.client.post(
            "/api/agent-studio/agents", json=self.payload() | {"novel_id": "missing-novel"},
        )
        self.assertEqual(invalid_scope.status_code, 422, invalid_scope.text)

    def test_audit_failure_rolls_back_profile_creation_and_update(self):
        with patch.object(AuditRepository, "record", side_effect=RuntimeError("audit failure")):
            failed_create = self.client.post("/api/agent-studio/agents", json=self.payload())
        self.assertEqual(failed_create.status_code, 500)
        self.assertEqual(self.client.get("/api/agent-studio/agents").json(), [])
        self.assertEqual(self.client.get("/api/audit-events").json(), [])

        profile = self.client.post("/api/agent-studio/agents", json=self.payload()).json()
        changed = self.payload() | {"name": "未提交修改", "revision": profile["revision"]}
        with patch.object(AuditRepository, "record", side_effect=RuntimeError("audit failure")):
            failed_update = self.client.put(f"/api/agent-studio/agents/{profile['id']}", json=changed)
        self.assertEqual(failed_update.status_code, 500)
        current = self.client.get(f"/api/agent-studio/agents/{profile['id']}").json()
        self.assertEqual(current["name"], profile["name"])
        self.assertEqual(current["revision"], profile["revision"])


if __name__ == "__main__":
    unittest.main()
