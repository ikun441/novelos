import asyncio
import json
import sqlite3
import unittest
from dataclasses import replace
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
from pydantic import ValidationError

from backend import main, test_agent_project_memory as project_fixture
from backend.app.schemas.agents import AgentTeamCreate
from backend.app.schemas.writing import RunCreate
from backend.app.services.agent_runtime import execute_run


MOON = project_fixture.MOON
SEA = project_fixture.SEA
NOTE = "仅本次任务可见的线索：倒转沙漏。"


class TaskMemoryContractTests(unittest.TestCase):
    def setUp(self):
        self.note = {
            "profile_id": "writer", "profile_revision": 1, "role": "planner",
            "recipient_digest": "a" * 64, "content": NOTE,
        }
        self.request = {
            "novel_id": MOON, "prompt": "检查线索", "roles": ["planner"],
            "agent_profile_ids": {"planner": "writer"}, "task_memories": [self.note],
        }

    def test_invalid_values_and_unknown_fields_are_rejected(self):
        for key, values in {
            "content": [None, 2, "", "  \n", "文本\x00", "📝" * 2001],
            "profile_id": [False, "", " ", "other", "a" * 121],
            "profile_revision": ["1", 0, False, 1.2, 2**53],
            "recipient_digest": ["Y" * 64, "d" * 63, "f" * 65, "", 1],
            "role": ["writer", "unknown", None], "team_revision": [1, "1", True], "extra": [True],
        }.items():
            for value in values:
                with self.subTest(key=key, value=str(value)[:10]), self.assertRaises(ValidationError):
                    RunCreate.model_validate(self.request | {"task_memories": [self.note | {key: value}]})

    def test_one_note_per_explicit_target_and_no_character_or_implicit_role(self):
        for change in ({"character_id": "character"}, {"team_id": "team"}, {"agent_profile_ids": {}},
                       {"roles": ["world"]}, {"task_memories": [self.note] * 2}, {"task_memories": None}):
            with self.assertRaises(ValidationError):
                RunCreate.model_validate(self.request | change)

    def test_unicode_limits_and_team_identity(self):
        request = {"novel_id": MOON, "team_id": "team", "prompt": "检查"}
        notes = [self.note | {"profile_id": str(index), "role": None, "team_revision": 2, "content": "📝" * 2000}
                 for index in range(4)]
        self.assertEqual(len(RunCreate(**request, task_memories=notes).task_memories), 4)
        small = [notes[0] | {"profile_id": str(index), "content": "字"} for index in range(65)]
        self.assertEqual(len(RunCreate(**request, task_memories=small[:64]).task_memories), 64)
        for invalid in (notes + [small[-1]], small, small[:1] * 2, [self.note],
                        [notes[0] | {"role": "planner"}], [notes[0] | {"team_revision": None}]):
            with self.assertRaises(ValidationError):
                RunCreate(**request, task_memories=invalid)

    def test_repr_does_not_expose_reference_text(self):
        request = RunCreate.model_validate(self.request)
        self.assertNotIn(NOTE, repr(request))
        self.assertNotIn(NOTE, repr(request.task_memories[0]))


class TaskMemoryFixture(project_fixture.ProjectMemoryFixture):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.object(main.SECRET_STORE, "get", return_value="offline-test-only"))
        self.calls = []

    def destination(self, profile=None, novel=MOON):
        return self.client.get(self.url(novel, profile).replace("project-memory?", "memory-recipient?"))

    def note(self, profile=None, role="writer", **changes):
        profile = profile or self.profile
        return {
            "profile_id": profile["id"], "profile_revision": profile["revision"], "role": role,
            "recipient_digest": self.destination(profile).json()["recipient"]["digest"], "content": NOTE,
        } | changes

    def request(self, **changes):
        return {
            "novel_id": MOON, "prompt": "核对线索", "roles": ["writer"],
            "agent_profile_ids": {"writer": self.profile["id"]}, "task_memories": [self.note()],
        } | changes

    def team(self):
        child = self.create_profile("下游审查")
        with main.unit_of_work() as work:
            return work.agent_teams.create(AgentTeamCreate(novel_id=MOON, name="线索小组", members=[
                {"profile_id": self.profile["id"]}, {"profile_id": child["id"], "depends_on": [self.profile["id"]]},
            ]))

    def queue(self, **changes):
        with patch.object(main, "schedule_run") as schedule:
            response = self.client.post("/api/runs", json=self.request(**changes))
            self.assertEqual(response.status_code, 201, response.text)
            run = response.json()
            schedule.assert_called_once()
            self.assertEqual(schedule.call_args.args, (run["id"], []))
            return run, schedule.call_args.kwargs.get("task_memory")

    def refused(self, status, **changes):
        with patch.object(main, "schedule_run") as schedule:
            response = self.client.post("/api/runs", json=self.request(**changes))
            self.assertEqual(response.status_code, status, response.text)
            self.assertNotIn(NOTE, response.text)
            schedule.assert_not_called()
        with main.unit_of_work() as work:
            self.assertEqual(work.runs.recent(), [])

    async def model(self, _client, _settings, system, prompt, *_args):
        context = json.loads(prompt.split("参考材料：", 1)[1])
        self.calls.append((system, context))
        return "完成核对"

    def execute(self, run, batch, status="completed", model=None):
        asyncio.run(execute_run(
            run["id"], main.unit_of_work, main.settings_data, main.ROLES, main.local_analysis, model or self.model,
            task_memory=batch, secret_store=main.SECRET_STORE,
        ))
        saved = self.fixture.view(run["id"])
        self.assertEqual(saved["status"], status, saved["tasks"][0].get("error"))
        return saved


class TaskMemoryTests(TaskMemoryFixture):
    def test_destination_returns_only_the_current_scoped_route(self):
        self.save()
        response = self.destination()
        self.assertEqual(response.headers.get("cache-control"), "no-store")
        self.assertEqual(set(response.json()), {"profile_id", "novel_id", "profile_revision", "recipient"})
        self.assertEqual(response.json()["recipient"]["digest"], self.payload["recipient_digest"])
        for value in (project_fixture.NOTE, "offline-test-only", "/v1"):
            self.assertNotIn(value, response.text)
        local = self.create_profile("本书助手", novel_id=MOON)
        self.assertEqual(self.destination(local, SEA).status_code, 404)
        self.assertEqual(self.destination(novel="missing").status_code, 404)

    def test_validation_and_conflicts_never_return_text_or_queue_tasks(self):
        self.refused(422, task_memories=[self.note(content=NOTE + "\x00")])
        self.refused(409, task_memories=[self.note(profile_revision=2)])
        self.refused(409, task_memories=[self.note(recipient_digest="c" * 64)])
        self.refused(409, novel_id=SEA)
        previous = self.note()
        self.settings(base_url="https://workspace.invalid/other")
        self.refused(409, task_memories=[previous])

    def test_requires_model_permission_and_key_for_this_recipient(self):
        self.edit_profile(capabilities=[])
        self.refused(403)
        self.edit_profile(capabilities=["read_project"], provider_id=self.provider()["id"])
        self.refused(403)
        self.edit_profile(provider_id=None)
        with patch.object(main.SECRET_STORE, "get", return_value=""):
            self.refused(400)
        self.edit_profile(enabled=False)
        self.refused(422)

    def test_wrong_team_member_and_stale_team_are_rejected(self):
        team = self.team()
        stranger = self.create_profile("另一位")
        for profile, revision, status in ((stranger, 1, 422), (self.profile, 2, 409)):
            self.refused(status, agent_profile_ids={}, team_id=team["id"], task_memories=[
                self.note(profile, role=None, team_revision=revision),
            ])

    def test_other_entry_points_cannot_discard_or_dispatch_private_notes(self):
        payload = RunCreate.model_validate(self.request())
        for method, mode, options in (("enqueue", "local", {}), ("enqueue", "model", {"review_suggestion": "复核"}),
                                      ("create", "model", {})):
            with self.assertRaises(HTTPException), main.unit_of_work() as work:
                getattr(work.runs, method)(payload, mode, self.fixture.settings, **options)

    def test_note_is_not_in_the_database_or_returned_in_views_or_exports(self):
        run, batch = self.queue()
        self.assertNotIn(NOTE, repr(batch))
        self.assertTrue(run["task_memory_requested"])
        self.assertFalse(run["recovery_supported"])
        self.assertNotIn("_task_memory_targets", run)
        saved = self.execute(run, batch)
        self.assertEqual(saved["_task_memory_targets"], [run["tasks"][0]["id"]])
        self.assertNotIn(NOTE, json.dumps([run, saved], ensure_ascii=False))
        with sqlite3.connect(main.DATABASE) as database:
            dump = "\n".join(database.iterdump())
            self.assertNotIn(NOTE, dump)
            self.assertNotIn(self.payload["recipient_digest"], dump)
        for url in ("/api/bootstrap", f"/api/runs/{run['id']}", f"/api/novels/{MOON}/backup", f"/api/novels/{MOON}/export"):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            self.assertNotIn(NOTE, response.text)
            self.assertNotIn("task_memory_targets", response.text)

    def test_only_one_role_of_a_reused_profile_gets_the_note_and_no_downstream_gets_its_output(self):
        run, batch = self.queue(roles=["planner", "writer", "editor"], agent_profile_ids={
            "planner": self.profile["id"], "writer": self.profile["id"],
        }, task_memories=[self.note(role="planner")])
        self.execute(run, batch)
        self.assertIn("一次性只读参考", self.calls[0][0])
        self.assertNotIn(NOTE, self.calls[0][0])
        self.assertEqual(self.calls[0][1]["task_memory"], NOTE)
        self.assertNotIn(NOTE, json.dumps(self.calls[1:], ensure_ascii=False))
        self.assertEqual(self.calls[1][1]["previous_agents"], [])
        self.assertEqual(len(self.calls[2][1]["previous_agents"]), 1)

    def test_separate_notes_per_role_do_not_leak_or_override_project_memory(self):
        self.save()
        roles = ["planner", "writer"]
        run, batch = self.queue(roles=roles, agent_profile_ids=dict.fromkeys(roles, self.profile["id"]),
                                task_memories=[self.note(), self.note(role="planner", content="  开篇  ")])
        self.execute(run, batch)
        self.assertEqual([reference["task_memory"] for _, reference in self.calls], ["开篇", NOTE])
        for _, reference in self.calls:
            self.assertEqual(reference["project_memory"], project_fixture.NOTE)
            self.assertEqual(reference["previous_agents"], [])

    def test_team_dependencies_wait_but_do_not_inherit_private_material(self):
        team = self.team()
        for parallel in (False, True):
            self.calls.clear()
            self.execute(*self.queue(team_id=team["id"], team_parallel=parallel, agent_profile_ids={},
                                     task_memories=[self.note(role=None, team_revision=team["revision"])]))
            self.assertEqual(self.calls[0][1]["task_memory"], NOTE)
            self.assertNotIn("task_memory", self.calls[1][1])
            self.assertEqual(self.calls[1][1]["previous_agents"], [])

    def test_ordinary_followup_does_not_reuse_previous_task_material(self):
        self.execute(*self.queue())
        run, batch = self.queue(task_memories=[])
        self.assertIsNone(batch)
        self.assertFalse(run["task_memory_requested"])
        self.assertTrue(run["recovery_supported"])
        self.execute(run, batch)
        self.assertNotIn("task_memory", self.calls[-1][1])

    def test_interruption_cannot_resume_even_with_recovery_flag_set(self):
        run, _ = self.queue()
        interrupted = self.fixture.interrupt(run)
        self.assertFalse(interrupted["can_resume"])
        with main.unit_of_work() as work:
            work.runs.get(run["id"]).recovery_supported = True
        self.assertFalse(self.fixture.view(run["id"])["can_resume"])
        self.assertEqual(self.fixture.resume(run["id"]).status_code, 409)

    def test_missing_extra_wrong_run_and_mismatched_target_stop_before_dispatch(self):
        run, batch = self.queue()
        self.execute(run, None, "failed")
        self.execute(self.queue(task_memories=[])[0], batch, "failed")
        self.execute(self.queue()[0], batch, "failed")
        run, batch = self.queue()
        self.execute(run, replace(batch, entries=(("wrong", batch.entries[0][1]),)), "failed")
        self.assertFalse(self.calls)

    def test_modified_target_marker_fails_before_request(self):
        run, batch = self.queue()
        with main.unit_of_work() as work:
            saved = work.runs.get(run["id"])
            saved.context_json = json.dumps(json.loads(saved.context_json) | {"task_memory_targets": []})
        self.execute(run, batch, "failed")
        self.assertFalse(self.calls)

    def test_queued_permissions_and_model_settings_are_rechecked(self):
        run, batch = self.queue()
        self.settings(model="other")
        self.execute(run, batch, "failed")
        run, batch = self.queue()
        self.edit_profile(capabilities=[])
        self.execute(run, batch, "failed")
        self.assertFalse(self.calls)

    def test_missing_key_at_execution_never_sends_the_note(self):
        run, batch = self.queue()
        with patch.object(main.SECRET_STORE, "get", return_value=""):
            self.execute(run, batch, "failed")
        self.assertFalse(self.calls)

    def test_custom_provider_uses_its_own_key_and_checks_for_changes(self):
        provider = self.provider()
        self.edit_profile(provider_id=provider["id"])
        with patch.object(main.SECRET_STORE, "get", return_value=""), patch.object(
            main.SECRET_STORE, "get_for_reference", return_value="offline-provider-only",
        ):
            self.execute(*self.queue())
            run, batch = self.queue()
            self.provider(provider, base_url="https://other.invalid/v1")
            self.execute(run, batch, "failed")
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0][1]["task_memory"], NOTE)

    def test_retry_is_confined_to_the_original_task(self):
        self.edit_profile(failure_policy="retry")

        async def model(*args):
            output = await self.model(*args)
            if len(self.calls) == 1:
                raise ValueError(NOTE)
            return output

        self.execute(*self.queue(), model=model)
        self.assertEqual([reference["task_memory"] for _, reference in self.calls], [NOTE, NOTE])

    def test_changed_recipient_prevents_retry_and_inflight_acceptance(self):
        self.edit_profile(failure_policy="retry")
        for fail in (True, False):
            async def model(*args):
                self.settings(model="changed-" + str(fail))
                if fail:
                    raise ValueError(NOTE)
                return NOTE

            generate = AsyncMock(side_effect=model)
            result = self.execute(*self.queue(), "failed", generate)
            generate.assert_awaited_once()
            self.assertNotIn(NOTE, json.dumps(result, ensure_ascii=False))

    def test_cancellation_drops_an_inflight_result(self):
        run, batch = self.queue()

        async def model(*args):
            with main.unit_of_work() as work:
                work.runs.cancel(run["id"])
            return NOTE

        result = self.execute(run, batch, "cancelled", model)
        self.assertNotIn(NOTE, json.dumps(result, ensure_ascii=False))
