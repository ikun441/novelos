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
from backend.app.schemas.writing import RunCreate
from backend.app.services.agent_runtime import execute_run
import asyncio
import json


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

    def create_agent(self, name, novel_id=None, failure_policy="stop"):
        payload = {
            "name": name, "role": "writer", "system_prompt": "按作品设定完成职责。",
            "failure_policy": failure_policy,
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

    def test_team_run_freezes_revision_and_schedules_members_topologically(self):
        payload = self.team_payload()
        payload["members"] = list(reversed(payload["members"]))
        team_response = self.client.post("/api/agent-studio/teams", json=payload)
        self.assertEqual(team_response.status_code, 201, team_response.text)
        team = team_response.json()
        with main.unit_of_work() as work:
            run = work.runs.create(RunCreate(
                novel_id=self.first_novel["id"], prompt="按团队职责推进", team_id=team["id"],
            ), "model", {"base_url": "https://model.example/v1", "model": "test-model",
                       "api_format": "openai_chat_completions", "streaming": False})
            saved = work.runs.view(run["id"], include_context_payload=True)
        self.assertEqual([task["agent_profile"]["id"] for task in saved["tasks"]], [
            self.global_agent["id"], self.first_agent["id"],
        ])
        self.assertEqual(saved["agent_team"]["revision"], team["revision"])
        self.assertFalse(saved["can_resume"])
        self.assertEqual(
            saved["tasks"][1]["_agent_profile_config"]["team_member"]["responsibility"], "撰写",
        )
        self.assertEqual(
            saved["tasks"][1]["_agent_profile_config"]["team_member"]["depends_on_task_ids"],
            [saved["tasks"][0]["id"]],
        )
        self.assertEqual(self.client.post("/api/runs", json={
            "novel_id": self.second_novel["id"], "prompt": "跨作品运行", "team_id": team["id"],
        }).status_code, 404)

    def test_team_runtime_exposes_only_direct_dependency_artifacts(self):
        agents = [self.global_agent, self.first_agent]
        third_agent = self.create_agent("下游整理")
        independent_agent = self.create_agent("独立检查")
        payload = self.team_payload() | {"members": [
            {"profile_id": agents[0]["id"], "responsibility": "先行分析"},
            {"profile_id": agents[1]["id"], "responsibility": "加工分析", "depends_on": [agents[0]["id"]]},
            {"profile_id": third_agent["id"], "responsibility": "下游整理", "depends_on": [agents[1]["id"]]},
            {"profile_id": independent_agent["id"], "responsibility": "独立核对"},
        ]}
        team = self.client.post("/api/agent-studio/teams", json=payload).json()
        with main.unit_of_work() as work:
            run = work.runs.create(RunCreate(
                novel_id=self.first_novel["id"], prompt="执行团队", team_id=team["id"],
            ), "model")
        prompts = []

        async def generate(_client, _settings, _system_prompt, user_prompt, _max_tokens, _params=None, **_kwargs):
            prompts.append(json.loads(user_prompt.split("参考材料：", 1)[1]))
            return ["root artifact", "child artifact", "grandchild artifact", "independent artifact"][len(prompts) - 1]

        asyncio.run(execute_run(
            run["id"], main.unit_of_work, main.settings_data, main.ROLES, main.local_analysis, generate,
        ))
        self.assertEqual(prompts[1]["previous_agents"][0]["output"], "root artifact")
        self.assertEqual(prompts[2]["previous_agents"][0]["output"], "child artifact")
        self.assertNotIn("root artifact", json.dumps(prompts[2], ensure_ascii=False))
        self.assertEqual(prompts[3]["previous_agents"], [])
        self.assertEqual(self.client.get(f"/api/runs/{run['id']}").json()["status"], "completed")

    def test_failed_dependencies_skip_transitive_members_but_allow_independent_members(self):
        failed_agent = self.create_agent("容错失败源", failure_policy="continue")
        dependent_agent = self.create_agent("依赖成员")
        transitive_agent = self.create_agent("传递依赖成员")
        independent_agent = self.create_agent("独立成员")
        payload = self.team_payload() | {"leader_profile_id": failed_agent["id"], "members": [
            {"profile_id": failed_agent["id"], "responsibility": "会失败"},
            {"profile_id": dependent_agent["id"], "depends_on": [failed_agent["id"]]},
            {"profile_id": transitive_agent["id"], "depends_on": [dependent_agent["id"]]},
            {"profile_id": independent_agent["id"]},
        ]}
        team = self.client.post("/api/agent-studio/teams", json=payload).json()
        with main.unit_of_work() as work:
            run = work.runs.create(RunCreate(
                novel_id=self.first_novel["id"], prompt="执行容错团队", team_id=team["id"],
            ), "model")
        calls = []

        async def generate(_client, _settings, system_prompt, _user_prompt, _max_tokens, _params=None, **_kwargs):
            calls.append(system_prompt)
            if failed_agent["name"] in system_prompt:
                raise ValueError("provider failure")
            return "独立成果"

        asyncio.run(execute_run(
            run["id"], main.unit_of_work, main.settings_data, main.ROLES, main.local_analysis, generate,
        ))
        saved = self.client.get(f"/api/runs/{run['id']}").json()
        self.assertEqual([task["status"] for task in saved["tasks"]], [
            "failed", "skipped", "skipped", "completed",
        ])
        self.assertEqual(len(calls), 2)
        self.assertEqual(saved["status"], "completed")
        actions = [event["action"] for event in self.client.get("/api/audit-events").json()]
        self.assertEqual(actions.count("run.task_skipped"), 2)


if __name__ == "__main__":
    unittest.main()
