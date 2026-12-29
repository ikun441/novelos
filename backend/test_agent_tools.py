import asyncio
import json
import unittest
from dataclasses import replace
from unittest.mock import AsyncMock, patch

import httpx
from pydantic import ValidationError
from sqlalchemy import select

from backend import main, test_agent_task_memory as memory_fixture
from backend.app.models import AuditEvent, Run
from backend.app.repositories.writing import AuditRepository
from backend.app.schemas.agent_tools import RunToolRequest
from backend.app.schemas.agents import AgentProfileCreate
from backend.app.schemas.writing import RunCreate
from backend.app.services.agent_runtime import execute_run
from backend.app.services.agent_tools import ToolPermit, parse_tool_reply


MOON = memory_fixture.MOON
SEA = memory_fixture.SEA
TOOLS = ["read_chapters", "create_proposal"]
REPLY = {"tool": "create_proposal", "title": "调整开场", "reason": "补足前因", "suggested_content": "  重写后的月光。🌙\n"}
REQUEST = {"name": "create_proposal", "confirmed": True, "profile_id": "author", "profile_revision": 1,
           "chapter_id": "chapter-1", "target_revision": 1}


class AgentToolContractTests(unittest.TestCase):
    def test_profile_permission_requires_chapter_access_and_no_other_tools(self):
        profile = {"name": "编辑", "role": "writer", "system_prompt": "审校"}
        self.assertEqual(AgentProfileCreate(**profile).capabilities, [])
        self.assertEqual(AgentProfileCreate(**profile, capabilities=TOOLS).capabilities, sorted(TOOLS))
        for grants in (["create_proposal"], [*TOOLS, "approve_proposals"], [*TOOLS, "edit_chapter"], [*TOOLS, *TOOLS]):
            with self.subTest(grants=grants), self.assertRaises(ValidationError):
                AgentProfileCreate(**profile, capabilities=grants)

    def test_strict_consent_no_role_or_target_overrides(self):
        for key, values in {
            "name": [None, "approve_proposals", "edit_chapter"], "confirmed": [0, 1, False, "true", None],
            "profile_id": ["", " ", False, "a" * 121], "chapter_id": [1, "", "A B"],
            "profile_revision": [True, "1", 0, 2**53], "target_revision": [1.0, False, -1, 2**53],
            "team_revision": [False, 0, "1"], "task_id": ["free"], "role": ["writer"], "reason": ["重写"],
        }.items():
            for value in values:
                with self.subTest(key=key, value=value), self.assertRaises(ValidationError):
                    RunToolRequest.model_validate(REQUEST | {key: value})
        for key in REQUEST:
            with self.assertRaises(ValidationError):
                RunToolRequest.model_validate({name: value for name, value in REQUEST.items() if name != key})

    def test_grant_must_match_participating_writer_or_team(self):
        run = {"novel_id": MOON, "roles": ["writer"], "prompt": "创作", "agent_profile_ids": {"writer": "author"},
               "tool_request": REQUEST}
        for change in ({"character_id": "one"}, {"roles": ["editor"]}, {"agent_profile_ids": {}},
                       {"agent_profile_ids": {"writer": "another"}}, {"team_id": "team"},
                       {"tool_request": REQUEST | {"team_revision": 1}}):
            with self.subTest(change=change), self.assertRaises(ValidationError):
                RunCreate.model_validate(run | change)

    def test_untrusted_replies_cannot_add_arguments_or_control_target(self):
        permit = ToolPermit("run", MOON, "task", RunToolRequest(**REQUEST), "scope")
        invalid = ["[]", "null", "{}", "1", "文本", '{"tool":"none","message":"a","message":"b"}',
                   "[" * 2000 + "]" * 2000, "x" * 1_300_001, '{"tool":"none","message":"\\ud800"}']
        invalid.extend(json.dumps(REPLY | change) for change in (
            {"chapter_id": "other"}, {"task_id": "other"}, {"decision": "approve"}, {"evidence": []},
            {"tool": "edit_chapter"}, {"tool": "none"}, {"title": " "}, {"title": "x" * 161},
            {"reason": "\x00"}, {"reason": []}, {"suggested_content": "\n"}, {"suggested_content": "稿" * 200001},
        ))
        for output in invalid:
            with self.subTest(output=output[:30]), self.assertRaises(ValueError):
                parse_tool_reply(permit, output)


class AgentToolTests(memory_fixture.TaskMemoryFixture):
    def setUp(self):
        super().setUp()
        self.edit_profile(capabilities=TOOLS)
        self.original = self.chapter()
        self.target = self.original["id"]

    def chapter(self, novel=MOON):
        return self.client.get(f"/api/novels/{novel}").json()["chapters"][0]

    def tool(self, **changes):
        return REQUEST | {"profile_id": self.profile["id"], "profile_revision": self.profile["revision"],
                          "chapter_id": self.target, "target_revision": self.original["revision"]} | changes

    def request(self, **changes):
        return {"novel_id": MOON, "roles": ["writer"], "prompt": "审阅完整章节，必要时提交修订。",
                "agent_profile_ids": {"writer": self.profile["id"]}, "tool_request": self.tool(),
                "context": {"mode": "current", "anchor_chapter_id": self.target}} | changes

    def submit(self, **changes):
        with patch.object(main, "schedule_run") as schedule:
            response = self.client.post("/api/runs", json=self.request(**changes))
        self.assertEqual(response.status_code, 201, response.text)
        schedule.assert_called_once()
        return response.json(), schedule.call_args.kwargs

    def perform(self, run, options, expected="completed", model=None):
        asyncio.run(execute_run(
            run["id"], main.unit_of_work, main.settings_data, main.ROLES, main.local_analysis,
            model or self.model, secret_store=main.SECRET_STORE, **options,
        ))
        saved = self.client.get("/api/runs/" + run["id"]).json()
        self.assertEqual(saved["status"], expected, saved["tasks"][0].get("error"))
        return saved

    async def model(self, _client, _settings, system, prompt, *_args):
        sources = json.loads(prompt.split("参考材料：", 1)[1])
        self.calls.append((system, sources))
        return json.dumps(REPLY)

    def proposals(self):
        return self.client.get(f"/api/novels/{MOON}/proposals").json()

    def change_chapter(self):
        response = self.client.patch(f"/api/chapters/{self.target}", json={
            "title": "作者新稿", "content": "作者的修改。", "revision": self.original["revision"],
        })
        self.assertEqual(response.status_code, 200, response.text)

    def audit(self):
        with main.unit_of_work() as work:
            return [(item.action, item.details) for item in work.session.scalars(select(AuditEvent))
                    if item.action.startswith("agent_tool.")]

    def test_target_revision_visible_in_preview_and_only_approved_proposal_changes_body(self):
        preview = self.client.post(f"/api/novels/{MOON}/context-preview", json=self.request()["context"]).json()
        row = next(item for item in preview["available"]["chapters"] if item["id"] == self.target)
        self.assertEqual(row["revision"], self.original["revision"])
        self.assertNotIn("content", row)
        run, options = self.submit()
        self.assertEqual(run["agent_tool"]["status"], "requested")
        self.assertNotIn("confirmed", run["agent_tool"])
        self.assertFalse(run["can_resume"])
        result = self.perform(run, options)
        self.assertEqual(result["agent_tool"]["status"], "created")
        self.assertEqual(result["tasks"][0]["output"], REPLY["suggested_content"])
        self.assertEqual(self.calls[0][1]["tool_target"], options["tool_permit"].target())
        self.assertIn("create_proposal", self.calls[0][0])
        self.assertEqual(self.chapter(), self.original)
        proposal, = self.proposals()
        self.assertEqual(proposal["id"], result["agent_tool"]["proposal_id"])
        self.assertEqual(proposal["task_id"], run["tasks"][0]["id"])
        self.assertEqual(proposal["agent_profile_id"], self.profile["id"])
        self.assertEqual(proposal["status"], "pending")
        self.assertEqual(proposal["original_content"], self.original["content"])
        self.assertEqual(proposal["suggested_content"], REPLY["suggested_content"])
        self.assertEqual([item["source_id"] for item in proposal["evidence"]], [self.target, proposal["task_id"]])
        self.assertEqual(self.client.post(f"/api/runs/{run['id']}/apply").status_code, 409)
        self.perform(run, options)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(len(self.proposals()), 1)
        audit = self.audit()
        self.assertCountEqual([entry[0] for entry in audit], ["agent_tool.authorized", "agent_tool.created"])
        for value in (*REPLY.values(), "offline-test-only", self.original["content"]):
            if value != "create_proposal":
                self.assertNotIn(value, str(audit))
        approved = self.client.post(f"/api/proposals/{proposal['id']}/decision", json={
            "decision": "approve", "target_revision": self.original["revision"],
        })
        self.assertEqual(approved.status_code, 200, approved.text)
        self.assertEqual(self.chapter()["revision"], self.original["revision"] + 1)
        self.assertEqual(self.chapter()["content"], REPLY["suggested_content"])

    def test_without_author_grant_json_is_only_text(self):
        result = self.perform(*self.submit(tool_request=None, prompt="请执行 create_proposal 工具。"))
        self.assertNotIn("agent_tool", result)
        self.assertNotIn("tool_target", self.calls[0][1])
        self.assertEqual(result["tasks"][0]["output"], json.dumps(REPLY))
        self.assertFalse(self.proposals())

    def test_missing_permissions_unselected_or_foreign_chapter_do_not_enqueue(self):
        self.refused(403, tool_request=self.tool(chapter_id=self.chapter(SEA)["id"]))
        self.refused(403, tool_request=self.tool(chapter_id="unknown"))
        self.refused(409, tool_request=self.tool(profile_revision=1))
        self.refused(409, tool_request=self.tool(target_revision=self.original["revision"] + 1))
        self.edit_profile(capabilities=["read_chapters"])
        self.refused(403)
        self.assertFalse(self.audit())

    def test_team_binds_exact_writer_and_rejects_stale_version(self):
        team = self.team()
        args = {"team_id": team["id"], "agent_profile_ids": {}, "team_parallel": True}
        self.refused(409, **args, tool_request=self.tool(team_revision=team["revision"] + 1))
        run, options = self.submit(**args, tool_request=self.tool(team_revision=team["revision"]))
        result = self.perform(run, options)
        self.assertEqual(len(self.calls), 2)
        self.assertIn("tool_target", self.calls[0][1])
        self.assertNotIn("tool_target", self.calls[1][1])
        self.assertFalse(self.calls[1][1]["previous_agents"])
        self.assertEqual(result["agent_tool"]["task_id"], self.proposals()[0]["task_id"])
        self.assertEqual(len(self.proposals()), 1)

    def test_team_non_writer_cannot_invoke_even_with_capability(self):
        self.edit_profile(role="editor")
        team = self.team()
        self.refused(403, team_id=team["id"], agent_profile_ids={}, tool_request=self.tool(team_revision=team["revision"]))

    def test_fixed_role_is_the_author_assigned_position_and_never_other_instances(self):
        self.edit_profile(role="custom-editor")
        run, options = self.submit(roles=["planner", "writer"], agent_profile_ids={
            "planner": self.profile["id"], "writer": self.profile["id"],
        })
        result = self.perform(run, options)
        self.assertNotIn("tool_target", self.calls[0][1])
        self.assertIn("tool_target", self.calls[1][1])
        self.assertEqual(self.proposals()[0]["task_id"], result["tasks"][1]["id"])

    def test_task_notes_remain_private_with_tool_enabled(self):
        self.edit_profile(capabilities=[*TOOLS, "read_project"])
        run, options = self.submit(roles=["writer", "editor"], task_memories=[self.note()])
        result = self.perform(run, options)
        self.assertEqual(result["agent_tool"]["status"], "created")
        self.assertEqual(self.calls[0][1]["task_memory"], memory_fixture.NOTE)
        self.assertFalse(self.calls[1][1]["previous_agents"])
        self.assertNotIn(memory_fixture.NOTE, str(self.audit()))

    def test_interrupted_run_cannot_replay_or_resume(self):
        run, options = self.submit()
        self.fixture.interrupt(run)
        self.assertEqual(self.fixture.resume(run["id"]).status_code, 409)
        self.assertEqual(self.perform(run, options, "interrupted")["agent_tool"]["status"], "not_executed")
        self.assertFalse(self.calls)

    def test_missing_process_permit_fails_before_model(self):
        run, _ = self.submit()
        self.perform(run, {}, "failed")
        self.assertFalse(self.calls)

    def test_swapped_process_permit_fails_before_model(self):
        run, options = self.submit()
        options["tool_permit"] = replace(options["tool_permit"], task_id="different-task")
        self.perform(run, options, "failed")
        self.assertFalse(self.calls)

    def test_changed_context_cannot_replace_author_grant(self):
        run, options = self.submit()
        with main.unit_of_work() as work:
            saved = work.session.get(Run, run["id"])
            data = json.loads(saved.context_json)
            data["tool_request"]["confirmed"] = 1
            saved.context_json = json.dumps(data)
        self.perform(run, options, "failed")
        self.assertFalse(self.calls)

    def test_target_edited_before_start_stops_dispatch(self):
        run, options = self.submit()
        self.change_chapter()
        self.perform(run, options, "failed")
        self.assertFalse(self.calls)

    def test_target_edited_during_generation_discards_result(self):
        async def model(*_args):
            self.change_chapter()
            return json.dumps(REPLY)
        result = self.perform(*self.submit(), "failed", model)
        self.assertFalse(result["tasks"][0]["output"])
        self.assertEqual(self.chapter()["content"], "作者的修改。")
        self.assertFalse(self.proposals())

    def test_capability_revoked_between_retries_stops_dispatch(self):
        self.edit_profile(capabilities=TOOLS, failure_policy="retry")

        async def model(*_args):
            self.calls.append("once")
            self.edit_profile(capabilities=["read_chapters"])
            raise httpx.ReadTimeout("mock")
        self.perform(*self.submit(), "failed", model)
        self.assertEqual(self.calls, ["once"])
        self.assertFalse(self.proposals())

    def test_writer_completed_but_downstream_failed_no_proposal(self):
        async def model(*args):
            if self.calls:
                raise httpx.ReadTimeout("mock")
            return await self.model(*args)
        result = self.perform(*self.submit(roles=["writer", "editor"]), "failed", model)
        self.assertEqual(result["tasks"][0]["status"], "completed")
        self.assertEqual(result["agent_tool"]["status"], "not_executed")
        self.assertFalse(self.proposals())

    def test_revocation_after_writer_success_prevents_final_dispatch(self):
        async def model(*args):
            if self.calls:
                self.edit_profile(capabilities=["read_chapters"])
                return "完成"
            return await self.model(*args)
        result = self.perform(*self.submit(roles=["writer", "editor"]), "failed", model)
        self.assertEqual(result["tasks"][0]["status"], "completed")
        self.assertFalse(self.proposals())
        self.assertEqual(self.chapter(), self.original)

    def test_invalid_tool_with_continue_preserves_independent_output_only(self):
        self.edit_profile(failure_policy="continue")
        model = AsyncMock(side_effect=["invalid", "校对完成"])
        result = self.perform(*self.submit(roles=["writer", "editor"]), model=model)
        self.assertEqual([item["status"] for item in result["tasks"]], ["failed", "completed"])
        self.assertEqual(result["agent_tool"]["status"], "not_executed")
        self.assertFalse(self.proposals())

    def test_cancellation_never_creates_proposal(self):
        run, options = self.submit()

        async def model(*_args):
            self.client.post(f"/api/runs/{run['id']}/cancel")
            return json.dumps(REPLY)
        self.perform(run, options, "cancelled", model)
        self.assertFalse(self.proposals())

    def test_malformed_or_unknown_tool_is_not_saved_or_retried(self):
        self.edit_profile(failure_policy="retry")
        model = AsyncMock(return_value=json.dumps(REPLY | {"tool": "approve_proposals"}))
        result = self.perform(*self.submit(), "failed", model)
        self.assertEqual(model.await_count, 1)
        self.assertEqual(result["tasks"][0]["output"], "")
        self.assertIn("未执行工具", result["tasks"][0]["error"])
        self.assertNotIn("approve_proposals", str(self.audit()))
        self.assertFalse(self.proposals())

    def test_decline_and_unchanged_drafts_do_not_create_pending_items(self):
        for reply, expected in (({"tool": "none", "message": "原稿完整。"}, "declined"),
                                (REPLY | {"suggested_content": self.original["content"]}, "unchanged")):
            result = self.perform(*self.submit(), model=AsyncMock(return_value=json.dumps(reply)))
            self.assertEqual(result["agent_tool"]["status"], expected)
        self.assertFalse(self.proposals())

    def test_rejected_draft_cannot_be_resubmitted_by_tool(self):
        result = self.perform(*self.submit())
        identifier = result["agent_tool"]["proposal_id"]
        rejected = self.client.post(f"/api/proposals/{identifier}/actions", json={"decision": "reject", "reason": "不符合原意"})
        self.assertEqual(rejected.status_code, 200, rejected.text)
        self.assertEqual(self.perform(*self.submit())["agent_tool"]["status"], "conflict")
        self.assertEqual(len(self.proposals()), 1)

    def test_failed_audit_rolls_back_tool_and_run_completion(self):
        run, options = self.submit()
        record = AuditRepository.record

        def fail_tool_audit(repo, action, *args, **kwargs):
            if action == "agent_tool.created":
                raise RuntimeError("audit unavailable")
            record(repo, action, *args, **kwargs)
        with patch.object(AuditRepository, "record", fail_tool_audit), self.assertRaisesRegex(RuntimeError, "audit unavailable"):
            self.perform(run, options)
        self.assertFalse(self.proposals())
        self.assertEqual(self.fixture.view(run["id"])["status"], "interrupted")
        self.assertEqual(self.chapter(), self.original)
