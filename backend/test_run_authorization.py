import asyncio
import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from unittest.mock import AsyncMock, Mock, patch

import httpx
from sqlalchemy import select

from backend import main
from backend.app.models import AgentProfile, AgentProvider, AuditEvent, Task
from backend.app.repositories.system import RunRepository
from backend.app.repositories.writing import AuditRepository
from backend.app.schemas.agents import AgentProfileCreate, AgentTeamCreate
from backend.app.schemas.providers import AgentProviderCreate
from backend.app.schemas.writing import RunCreate
from backend.app.services.agent_runtime import execute_run


class RunAuthorizationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(main, "DATABASE", directory / "authorization.sqlite3"))
        self.enterContext(patch("backend.app.core.secrets.LOCAL_ENV_FILE", directory / ".env.local"))
        self.enterContext(patch.object(main, "WORKERS", set()))
        self.enterContext(patch.dict(os.environ, {
            "OPENAI_API_KEY": "", "OPENAI_MODEL": "", "OPENAI_BASE_URL": "", "OPENAI_API_FORMAT": "",
        }))
        self.settings = {
            "base_url": "https://offline.invalid/v1", "model": "frozen-model", "api_format": "responses",
            "streaming": False, "api_key": "test-only-never-persisted",
        }
        self.secret_store = Mock()
        self.secret_store.get_for_reference.return_value = "test-only-provider"
        main.initialize()

    def create_run(self, *, team=False, parallel=False, policy="stop", provider=False):
        with main.unit_of_work() as work:
            binding = work.providers.create(AgentProviderCreate(
                name="专用连接", base_url="https://provider.invalid/v1", model="original-provider-model",
            )) if provider else None
            profiles = [work.agents.create(AgentProfileCreate(
                name=name, role="writer", system_prompt="只依据获准资料。", capabilities=["read_chapters"],
                failure_policy=policy, provider_id=binding.id if binding else None,
            )) for name in ("上游", "下游", "独立")]
            payload = {"novel_id": "novel-moon", "prompt": "离线授权复核"}
            if team:
                group = work.agent_teams.create(AgentTeamCreate(
                    novel_id="novel-moon", name="授权协作组", members=[{
                        "profile_id": profile["id"], "responsibility": profile["name"],
                        "depends_on": [profiles[0]["id"]] if position == 1 else [],
                    } for position, profile in enumerate(profiles)],
                ))
                payload.update(team_id=group["id"], team_parallel=parallel)
            else:
                payload.update(roles=["writer", "editor"], agent_profile_ids={
                    "writer": profiles[0]["id"], "editor": profiles[1]["id"],
                })
            created = work.runs.create(RunCreate(**payload), "model", self.settings)
            return work.runs.view(created["id"], include_context_payload=True)

    def change_profile(self, run, position=0, **changes):
        profile_id = run["tasks"][position]["agent_profile"]["id"]
        with main.unit_of_work() as work:
            profile = work.agents.get(profile_id)
            for field, value in changes.items():
                setattr(profile, field, value)
            profile.revision += 1

    def view(self, run):
        with main.unit_of_work() as work:
            return work.runs.view(run["id"], include_context_payload=True)

    def revocations(self, run):
        with main.unit_of_work() as work:
            events = work.session.scalars(select(AuditEvent).where(
                AuditEvent.action == "run.authorization_revoked", AuditEvent.target_id == run["id"],
            ))
            return [event.details for event in events]

    async def execute(self, run, generate):
        async with asyncio.timeout(10):
            await execute_run(
                run["id"], main.unit_of_work, lambda _: self.settings.copy(), main.ROLES,
                main.local_analysis, generate, secret_store=self.secret_store,
            )
        return self.view(run)

    async def test_changed_profile_matrix_stops_before_any_model_call(self):
        for changes in (
            {"enabled": False}, {"capabilities_json": "[]"}, {"novel_id": "novel-sea"},
            {"system_prompt": "后来指令"}, {"model": "replacement"}, {"model_params_json": "{}"},
            {"failure_policy": "continue"}, {"name": "改名"}, {"role": "changed-role"},
        ):
            with self.subTest(changes=changes):
                run = self.create_run()
                self.change_profile(run, **changes)
                generate = AsyncMock(return_value="不应执行")
                saved = await self.execute(run, generate)
                generate.assert_not_awaited()
                self.assertEqual(saved["status"], "failed")
                self.assertFalse(any(task["output"] for task in saved["tasks"]))
                self.assertIn("授权", saved["tasks"][0]["error"])
                self.assertEqual(len(self.revocations(run)), 1)

    async def test_changed_provider_metadata_or_binding_revokes_pending_calls(self):
        for mutation in ("revision", "model", "base_url", "binding"):
            with self.subTest(mutation=mutation):
                run = self.create_run(provider=True)
                with main.unit_of_work() as work:
                    profile = work.agents.get(run["tasks"][0]["agent_profile"]["id"])
                    provider = work.session.get(AgentProvider, profile.provider_id)
                    if mutation == "binding":
                        profile.provider_id = None
                    elif mutation == "revision":
                        provider.revision += 1
                    else:
                        setattr(provider, mutation, "changed")
                generate = AsyncMock(return_value="不得调用新连接")
                saved = await self.execute(run, generate)
                generate.assert_not_awaited()
                self.assertEqual(saved["status"], "failed")
                self.assertEqual(len(self.revocations(run)), 1)

    async def test_team_deletion_edit_and_unversioned_member_changes_revoke_execution(self):
        for mutation in ("delete", "revision", "responsibility", "dependencies", "position"):
            with self.subTest(mutation=mutation):
                run = self.create_run(team=True, parallel=True)
                with main.unit_of_work() as work:
                    group = work.agent_teams.get(run["agent_team"]["id"], "novel-moon")
                    if mutation == "delete":
                        work.agent_teams.delete(group.id, "novel-moon", group.revision)
                    elif mutation == "revision":
                        group.revision += 1
                    else:
                        member = group.members[0]
                        if mutation == "responsibility":
                            member.responsibility = "新职责"
                        elif mutation == "dependencies":
                            member.depends_on_json = json.dumps([group.members[1].profile_id])
                        else:
                            member.position = 8
                generate = AsyncMock(return_value="不得继续旧团队")
                saved = await self.execute(run, generate)
                generate.assert_not_awaited()
                self.assertEqual(saved["status"], "failed")
                self.assertEqual(len(self.revocations(run)), 1)

    async def test_invalid_profile_snapshot_never_downgrades_to_builtin_access(self):
        for snapshot in ("null", "[]", "{}", "{", '"invalid"'):
            with self.subTest(snapshot=snapshot):
                run = self.create_run()
                with main.unit_of_work() as work:
                    task = work.session.get(Task, run["tasks"][0]["id"])
                    task.agent_profile_snapshot_json = snapshot
                generate = AsyncMock(return_value="不得以默认角色执行")
                saved = await self.execute(run, generate)
                generate.assert_not_awaited()
                self.assertEqual(saved["status"], "failed")
                self.assertFalse(any(task["output"] for task in saved["tasks"]))

    async def test_revocation_during_generation_discards_output_and_sensitive_audit(self):
        run = self.create_run()
        calls = []

        async def generate(*_args, **_kwargs):
            calls.append(True)
            self.change_profile(run, enabled=False)
            return "discarded-sensitive-result"

        saved = await self.execute(run, generate)
        self.assertEqual(len(calls), 1)
        self.assertEqual(saved["status"], "failed")
        self.assertFalse(any(task["output"] for task in saved["tasks"]))
        events = json.dumps(self.revocations(run))
        self.assertNotIn("discarded-sensitive-result", events)
        self.assertNotIn(self.settings["api_key"], json.dumps(saved) + events)
        self.assertNotIn("只依据获准资料", events)
        self.assertEqual(len(self.revocations(run)), 1)

    async def test_revocation_during_retry_stops_further_model_requests(self):
        run = self.create_run(policy="retry")
        generate = AsyncMock()

        async def rejected(*_args, **_kwargs):
            self.change_profile(run, capabilities_json="[]")
            raise httpx.ReadTimeout("not persisted")

        generate.side_effect = rejected
        saved = await self.execute(run, generate)
        self.assertEqual(generate.await_count, 1)
        self.assertEqual(saved["status"], "failed")
        self.assertIn("授权", saved["tasks"][0]["error"])

    async def test_continue_policy_cannot_bypass_revoked_authorization(self):
        run = self.create_run(team=True, policy="continue")
        generate = AsyncMock()

        async def rejected(*_args, **_kwargs):
            self.change_profile(run, enabled=False)
            raise ValueError("not persisted")

        generate.side_effect = rejected
        saved = await self.execute(run, generate)
        self.assertEqual(generate.await_count, 1)
        self.assertEqual(saved["status"], "failed")
        self.assertFalse(any(task["output"] for task in saved["tasks"]))

    async def test_parallel_revocation_drains_siblings_and_never_releases_dependents(self):
        run = self.create_run(team=True, parallel=True)
        ready = asyncio.Event()
        release = asyncio.Event()
        names = []
        cancelled = []

        async def generate(_client, _settings, system, *_args):
            name = system.split("本轮团队职责：\n", 1)[1].splitlines()[0]
            names.append(name)
            if len(names) == 2:
                ready.set()
            if name == "上游":
                await release.wait()
                return "discarded-parallel-response"
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.append(name)

        execution = asyncio.create_task(self.execute(run, generate))
        await asyncio.wait_for(ready.wait(), 4)
        self.change_profile(run, enabled=False)
        release.set()
        saved = await execution
        self.assertEqual(set(names), {"上游", "独立"})
        self.assertEqual(cancelled, ["独立"])
        self.assertEqual(saved["status"], "failed")
        self.assertFalse(any(task["output"] for task in saved["tasks"]))
        self.assertEqual(len(self.revocations(run)), 1)
        with main.unit_of_work() as work:
            self.assertFalse(work.runs.finish_task(run["id"], run["tasks"][2]["id"], "late-output"))

    async def test_existing_completed_outputs_survive_later_revocation(self):
        run = self.create_run()
        finish = RunRepository.finish_task
        calls = []

        def finish_and_revoke(repository, run_id, task_id, output):
            changed = finish(repository, run_id, task_id, output)
            if changed and task_id == run["tasks"][0]["id"]:
                profile = repository.session.get(AgentProfile, run["tasks"][1]["agent_profile"]["id"])
                profile.enabled = False
                profile.revision += 1
            return changed

        async def generate(*_args, **_kwargs):
            calls.append(True)
            return "already-valid-output"

        with patch.object(RunRepository, "finish_task", finish_and_revoke):
            saved = await self.execute(run, generate)
        self.assertEqual(len(calls), 1)
        self.assertEqual(saved["status"], "failed")
        self.assertEqual(saved["tasks"][0]["output"], "already-valid-output")
        self.assertEqual(saved["tasks"][1]["output"], "")

    async def test_resumed_completed_dependency_is_revalidated_before_reuse(self):
        run = self.create_run(team=True)
        with main.unit_of_work() as work:
            work.runs.start(run["id"])
            work.runs.start_task(run["id"], run["tasks"][0]["id"])
            work.runs.finish_task(run["id"], run["tasks"][0]["id"], "retained-source")
            work.runs.interrupt(run["id"])
        with main.unit_of_work() as work:
            resumed = work.runs.resume(run["id"], "novel-moon")
        self.change_profile(run, enabled=False)
        generate = AsyncMock(return_value="不应复用已撤权上游")
        saved = await self.execute(resumed, generate)
        generate.assert_not_awaited()
        self.assertEqual(saved["status"], "failed")
        self.assertEqual(saved["tasks"][0]["output"], "retained-source")
        self.assertEqual(self.view(run)["status"], "interrupted")

    async def test_guard_and_result_acceptance_share_a_write_transaction(self):
        run = self.create_run()
        with main.unit_of_work() as work:
            work.runs.start(run["id"])
            work.runs.start_task(run["id"], run["tasks"][0]["id"])
        checked = Event()
        release = Event()
        revoke_started = Event()
        revoke_done = Event()

        def accept():
            with main.unit_of_work() as work:
                self.assertTrue(work.runs.authorize_run(run["id"], run, run["tasks"][0]["id"]))
                checked.set()
                self.assertTrue(release.wait(4))
                self.assertTrue(work.runs.finish_task(run["id"], run["tasks"][0]["id"], "valid-before-revoke"))

        def revoke():
            self.assertTrue(checked.wait(4))
            revoke_started.set()
            self.change_profile(run, enabled=False)
            revoke_done.set()

        with ThreadPoolExecutor(max_workers=2) as executor:
            accepting = executor.submit(accept)
            revoking = executor.submit(revoke)
            self.assertTrue(revoke_started.wait(4))
            try:
                self.assertFalse(revoke_done.wait(0.12))
            finally:
                release.set()
            accepting.result(timeout=5)
            revoking.result(timeout=5)
        self.assertTrue(revoke_done.is_set())
        with main.unit_of_work() as work:
            self.assertFalse(work.runs.authorize_run(run["id"], run, run["tasks"][1]["id"]))
        saved = self.view(run)
        self.assertEqual(saved["status"], "failed")
        self.assertEqual(saved["tasks"][0]["output"], "valid-before-revoke")
        self.assertEqual(saved["tasks"][1]["output"], "")

    async def test_revocation_audit_failure_rolls_back_status_and_result_changes(self):
        run = self.create_run()
        with main.unit_of_work() as work:
            work.runs.start(run["id"])
        self.change_profile(run, enabled=False)
        original_record = AuditRepository.record

        def broken(repository, action, *args, **kwargs):
            if action == "run.authorization_revoked":
                raise RuntimeError("audit unavailable")
            return original_record(repository, action, *args, **kwargs)

        with patch.object(AuditRepository, "record", broken), self.assertRaises(RuntimeError):
            with main.unit_of_work() as work:
                work.runs.authorize_run(run["id"], run, run["tasks"][0]["id"])
        self.assertEqual(self.view(run)["status"], "running")
        self.assertEqual(self.view(run)["tasks"][0]["status"], "queued")
        self.assertEqual(self.revocations(run), [])
        with main.unit_of_work() as work:
            self.assertFalse(work.runs.authorize_run(run["id"], run, run["tasks"][0]["id"]))
        self.assertEqual(self.view(run)["status"], "failed")
        self.assertEqual(len(self.revocations(run)), 1)

    async def test_cancelled_run_does_not_record_a_spurious_revocation(self):
        run = self.create_run()
        with main.unit_of_work() as work:
            work.runs.cancel(run["id"])
        self.change_profile(run, enabled=False)
        generate = AsyncMock(return_value="不应执行")
        saved = await self.execute(run, generate)
        generate.assert_not_awaited()
        self.assertEqual(saved["status"], "cancelled")
        self.assertEqual(self.revocations(run), [])

    async def test_unversioned_permission_changes_and_deleted_profile_are_rejected(self):
        for mutation in ("capabilities", "instruction", "delete"):
            with self.subTest(mutation=mutation):
                run = self.create_run()
                with main.unit_of_work() as work:
                    profile = work.agents.get(run["tasks"][0]["agent_profile"]["id"])
                    if mutation == "delete":
                        work.session.delete(profile)
                    elif mutation == "capabilities":
                        profile.capabilities_json = "[]"
                    else:
                        profile.system_prompt = "unversioned-change"
                generate = AsyncMock(return_value="不得执行")
                saved = await self.execute(run, generate)
                generate.assert_not_awaited()
                self.assertEqual(saved["status"], "failed")
                self.assertEqual(len(self.revocations(run)), 1)

    async def test_persisted_snapshot_change_during_generation_is_rejected(self):
        for mutation in ("profile", "team", "task"):
            with self.subTest(mutation=mutation):
                run = self.create_run(team=mutation == "team")

                async def generate(*_args, **_kwargs):
                    with main.unit_of_work() as work:
                        if mutation == "team":
                            record = work.runs.get(run["id"])
                            context = json.loads(record.context_json)
                            context["agent_team"]["name"] = "replaced-snapshot"
                            record.context_json = json.dumps(context)
                        else:
                            task = work.session.get(Task, run["tasks"][0]["id"])
                            if mutation == "task":
                                work.session.delete(task)
                            else:
                                snapshot = json.loads(task.agent_profile_snapshot_json)
                                snapshot["system_prompt"] = "replaced-snapshot"
                                task.agent_profile_snapshot_json = json.dumps(snapshot)
                    return "discarded-snapshot-result"

                saved = await self.execute(run, generate)
                self.assertEqual(saved["status"], "failed")
                self.assertFalse(any(task["output"] for task in saved["tasks"]))
                self.assertEqual(len(self.revocations(run)), 1)

    async def test_unchanged_team_and_fixed_roles_keep_frozen_configuration(self):
        for team in (False, True):
            with self.subTest(team=team):
                run = self.create_run(team=team, provider=True, parallel=team)
                received = []

                async def generate(_client, settings, _system, _prompt, *_args):
                    received.append(settings.copy())
                    return "valid-output"

                self.settings["model"] = "later-workspace-model"
                saved = await self.execute(run, generate)
                self.assertEqual(saved["status"], "completed")
                self.assertEqual(len(received), len(run["tasks"]))
                self.assertTrue(all(settings["model"] == "original-provider-model" for settings in received))
                self.assertEqual(self.revocations(run), [])
