import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError

from backend import main
from backend.app.models import AgentTeamMember
from backend.app.repositories.writing import AuditRepository


class AgentTeamApiTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        changes = [
            patch("backend.main.DATABASE", Path(directory.name) / "agent-teams.sqlite3"),
            patch("backend.app.core.secrets.LOCAL_ENV_FILE", Path(directory.name) / ".env.local"),
            patch.dict(os.environ, {
                "OPENAI_API_KEY": "", "OPENAI_BASE_URL": "", "OPENAI_MODEL": "",
                "OPENAI_API_FORMAT": "",
            }),
        ]
        for change in changes:
            change.start()
            self.addCleanup(change.stop)
        self.client = TestClient(main.app, raise_server_exceptions=False)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        self.first_novel = self.client.post("/api/novels", json={"title": "团队作品甲"}).json()
        self.second_novel = self.client.post("/api/novels", json={"title": "团队作品乙"}).json()
        self.global_agent = self.create_agent("全局策划")
        self.first_agent = self.create_agent("甲作品写手", self.first_novel["id"])
        self.second_agent = self.create_agent("乙作品写手", self.second_novel["id"])

    def create_agent(self, name, novel_id=None):
        payload = {
            "name": name, "role": "writer", "system_prompt": "按作品设定完成职责。",
        }
        if novel_id:
            payload["novel_id"] = novel_id
        response = self.client.post("/api/agent-studio/agents", json=payload)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def team_payload(self):
        return {
            "novel_id": self.first_novel["id"], "name": "章节协作组",
            "description": "按依赖顺序协作。", "leader_profile_id": self.global_agent["id"],
            "members": [
                {"profile_id": self.global_agent["id"], "responsibility": "统筹", "depends_on": []},
                {"profile_id": self.first_agent["id"], "responsibility": "撰写", "depends_on": [self.global_agent["id"]]},
            ],
        }

    def create_team(self):
        response = self.client.post("/api/agent-studio/teams", json=self.team_payload())
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def test_team_crud_is_novel_scoped_and_uses_optimistic_revisions(self):
        team = self.create_team()
        self.assertEqual(team["revision"], 1)
        self.assertEqual([member["name"] for member in team["members"]], ["全局策划", "甲作品写手"])
        self.assertEqual(self.client.get(
            f"/api/agent-studio/teams?novel_id={self.first_novel['id']}"
        ).json(), [team])
        self.assertEqual(self.client.get(
            f"/api/agent-studio/teams/{team['id']}?novel_id={self.second_novel['id']}"
        ).status_code, 404)

        changed = self.team_payload() | {"name": "修订协作组", "revision": 1}
        updated = self.client.put(
            f"/api/agent-studio/teams/{team['id']}?novel_id={self.first_novel['id']}", json=changed,
        )
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(updated.json()["revision"], 2)
        self.assertEqual(updated.json()["name"], "修订协作组")
        self.assertEqual(self.client.put(
            f"/api/agent-studio/teams/{team['id']}?novel_id={self.first_novel['id']}", json=changed,
        ).status_code, 409)
        self.assertEqual(self.client.delete(
            f"/api/agent-studio/teams/{team['id']}?novel_id={self.first_novel['id']}&revision=1"
        ).status_code, 409)
        self.assertEqual(self.client.delete(
            f"/api/agent-studio/teams/{team['id']}?novel_id={self.first_novel['id']}&revision=2"
        ).status_code, 204)

    def test_team_rejects_cross_novel_members_leaders_and_dependencies(self):
        payload = self.team_payload()
        cross_novel = payload | {"members": [
            {"profile_id": self.global_agent["id"]},
            {"profile_id": self.second_agent["id"]},
        ]}
        self.assertEqual(self.client.post("/api/agent-studio/teams", json=cross_novel).status_code, 422)
        outside_leader = payload | {"leader_profile_id": self.second_agent["id"]}
        self.assertEqual(self.client.post("/api/agent-studio/teams", json=outside_leader).status_code, 422)
        unknown_dependency = payload | {"members": [
            {"profile_id": self.global_agent["id"], "depends_on": [self.second_agent["id"]]},
        ]}
        self.assertEqual(self.client.post("/api/agent-studio/teams", json=unknown_dependency).status_code, 422)
        cycle = payload | {"members": [
            {"profile_id": self.global_agent["id"], "depends_on": [self.first_agent["id"]]},
            {"profile_id": self.first_agent["id"], "depends_on": [self.global_agent["id"]]},
        ]}
        self.assertEqual(self.client.post("/api/agent-studio/teams", json=cycle).status_code, 422)
        duplicate_member = payload | {"members": [
            {"profile_id": self.global_agent["id"]},
            {"profile_id": self.global_agent["id"]},
        ]}
        self.assertEqual(self.client.post("/api/agent-studio/teams", json=duplicate_member).status_code, 422)
        self.assertEqual(self.client.post(
            "/api/agent-studio/teams", json=payload | {"novel_id": "missing-novel"},
        ).status_code, 404)

    def test_audit_failure_rolls_back_team_write_and_audit_payload_is_non_sensitive(self):
        with patch.object(AuditRepository, "record", side_effect=RuntimeError("audit failure")):
            failed = self.client.post("/api/agent-studio/teams", json=self.team_payload())
        self.assertEqual(failed.status_code, 500)
        self.assertEqual(self.client.get(
            f"/api/agent-studio/teams?novel_id={self.first_novel['id']}"
        ).json(), [])

        team = self.create_team()
        events = self.client.get("/api/audit-events").json()
        self.assertEqual(events[0]["action"], "agent_team.created")
        with patch.object(AuditRepository, "record", side_effect=RuntimeError("audit failure")):
            failed_update = self.client.put(
                f"/api/agent-studio/teams/{team['id']}?novel_id={self.first_novel['id']}",
                json=self.team_payload() | {"name": "不应保存", "revision": 1},
            )
        self.assertEqual(failed_update.status_code, 500)
        current = self.client.get(
            f"/api/agent-studio/teams/{team['id']}?novel_id={self.first_novel['id']}"
        ).json()
        self.assertEqual(current["name"], team["name"])
        self.assertEqual(current["revision"], 1)

    def test_member_foreign_keys_preserve_scope_and_protect_profiles(self):
        team = self.create_team()
        blocked_delete = self.client.delete(
            f"/api/agent-studio/agents/{self.first_agent['id']}?revision=1&novel_id={self.first_novel['id']}"
        )
        self.assertEqual(blocked_delete.status_code, 409)
        with main.unit_of_work() as work:
            with self.assertRaises(IntegrityError):
                work.session.add(AgentTeamMember(
                    team_id=team["id"], profile_id=self.second_agent["id"],
                    novel_id=self.first_novel["id"], profile_novel_id=self.second_novel["id"],
                    position=3,
                ))
                work.session.flush()
            work.session.rollback()
        with main.unit_of_work() as work:
            with self.assertRaises(IntegrityError):
                work.session.add(AgentTeamMember(
                    team_id=team["id"], profile_id=self.second_agent["id"],
                    novel_id=self.first_novel["id"], profile_novel_id=None,
                    depends_on_json="{invalid", position=3,
                ))
                work.session.flush()
            work.session.rollback()


if __name__ == "__main__":
    unittest.main()
