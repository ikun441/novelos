import asyncio
import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import AsyncMock, Mock, patch

import httpx
from sqlalchemy import select

from backend import main
from backend.app.models import AuditEvent, WorkflowRun, WorkflowTask
from backend.app.repositories.writing import AuditRepository
from backend.app.schemas.providers import AgentProviderCreate
from backend.app.schemas.workflows import WorkflowStart
from backend.app.services import workflow_runtime
from backend.app.services.workflow_actions import start_workflow
from backend.test_workflow_api import WorkflowApiCase, draft, edge, node


class WorkflowAuthorizationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.fixture = WorkflowApiCase()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.settings = {
            "base_url": "https://offline.invalid/v1", "model": "frozen-model",
            "api_format": "responses", "streaming": False, "api_key": "test-only-not-persisted",
        }
        self.settings_data = lambda _: self.settings.copy()
        self.secrets = Mock()
        self.secrets.get_for_reference.return_value = "test-only-provider-key"
        self.generate = AsyncMock(return_value="保留的合法成果")

    def create(self, *, retries=0, provider=False, reader=False, parallel=False):
        profile = self.fixture.profile(self.fixture.book, ["read_chapters"] if reader else [])
        if provider:
            with main.unit_of_work() as work:
                connection = work.providers.create(AgentProviderCreate(
                    name="隔离模型连接", base_url="https://provider.invalid/v1", model="frozen-provider",
                ))
                work.agents.get(profile["id"]).provider_id = connection.id
                profile["provider_id"] = connection.id
        first = node("first", "agent", profile_id=profile["id"], prompt="只写建议", retries=retries)
        second = node("second", "agent", profile_id=profile["id"], prompt="汇总建议")
        if parallel:
            payload = draft(node("fork", "parallel"), first, second, node("join", "merge"), edges=[
                edge("fork", "first"), edge("fork", "second"), edge("first", "join"),
                edge("second", "join"), edge("join", "end"),
            ])
        elif reader:
            self.write_chapter("青灯原始资料")
            payload = draft(node("source", "search", profile_id=profile["id"], keyword="青灯"), first,
                            node("report", "report"))
        else:
            payload = draft(first, second, node("report", "report"))
        return self.queue(payload), profile

    def queue(self, payload):
        workflow = self.fixture.create(payload)
        with main.unit_of_work() as work:
            run = start_workflow(work, self.fixture.book, workflow["id"], WorkflowStart(
                revision=workflow["revision"], confirm_run=True,
            ), self.settings_data, self.secrets)
            return run.id

    def write_chapter(self, content):
        chapter = self.fixture.request("GET", f"/api/novels/{self.fixture.book}")["chapters"][0]
        self.fixture.request("PATCH", f"/api/chapters/{chapter['id']}", json={
            "title": chapter["title"], "revision": chapter["revision"], "content": content,
        })

    def change_profile(self, profile, **changes):
        with main.unit_of_work() as work:
            record = work.agents.get(profile["id"])
            for field, value in changes.items():
                setattr(record, field, value)

    def view(self, run_id):
        with main.unit_of_work() as work:
            run = work.session.get(WorkflowRun, run_id)
            return {
                "status": run.status, "worker_id": run.worker_id,
                "tasks": {task.node_id: {key: getattr(task, key) for key in (
                    "status", "output", "error", "attempts", "sources_json",
                )} for task in work.workflows.tasks(run_id).values()},
                "logs": [dict(log) for log in work.workflows.detail(run)["logs"]],
            }

    def revocations(self, run_id):
        with main.unit_of_work() as work:
            return [event.details for event in work.session.scalars(select(AuditEvent).where(
                AuditEvent.action == "workflow_run.authorization_revoked", AuditEvent.target_id == run_id,
            ))]

    async def execute(self, run_id):
        async with asyncio.timeout(8):
            await workflow_runtime.execute_workflow(
                run_id, main.unit_of_work, self.settings_data, self.secrets, self.generate,
            )
        return self.view(run_id)

    def assert_stopped(self, run_id):
        current = self.view(run_id)
        self.assertEqual(current["status"], "failed")
        self.assertIsNone(current["worker_id"])
        self.assertEqual(len(self.revocations(run_id)), 1)
        for task in current["tasks"].values():
            if task["status"] == "failed":
                self.assertEqual(task["output"], "")
                self.assertIn("授权", task["error"])
        public = json.dumps([current, self.revocations(run_id)], ensure_ascii=False)
        if self.settings["api_key"]:
            self.assertNotIn(self.settings["api_key"], public)
        self.assertNotIn("test-only-provider-key", public)
        self.assertNotIn("青灯档案私有指令", public)
        return current

    async def test_profile_changes_before_dispatch_stop_without_model_calls(self):
        other_book = self.fixture.new_book("隔离作品乙")
        for changes in (
            {"enabled": False}, {"capabilities_json": '["read_world"]'}, {"novel_id": other_book},
            {"name": "改名"}, {"system_prompt": "新指令"}, {"model": "changed-model"},
            {"model_params_json": '{"temperature": 0.9}'}, {"failure_policy": "continue"},
        ):
            with self.subTest(changes=changes):
                run_id, profile = self.create()
                self.change_profile(profile, **changes)
                await self.execute(run_id)
                self.assert_stopped(run_id)
        self.generate.assert_not_awaited()

    async def test_provider_metadata_binding_or_key_changes_revoke_dispatch(self):
        for field in ("revision", "base_url", "model", "streaming", "api_format", "binding", "key"):
            with self.subTest(field=field):
                run_id, profile = self.create(provider=True)
                with main.unit_of_work() as work:
                    connection = work.providers.get(profile["provider_id"])
                    if field == "binding":
                        work.agents.get(profile["id"]).provider_id = None
                    elif field == "key":
                        self.secrets.get_for_reference.return_value = ""
                    else:
                        value = {
                            "revision": 2, "streaming": not connection.streaming,
                            "api_format": "responses" if connection.api_format != "responses" else "chat_completions",
                        }.get(field, "changed")
                        setattr(connection, field, value)
                await self.execute(run_id)
                self.assert_stopped(run_id)
                self.secrets.get_for_reference.return_value = "test-only-provider-key"
        self.generate.assert_not_awaited()

    async def test_default_configuration_or_missing_key_blocks_dispatch(self):
        for field, value in (("model", "changed"), ("base_url", "changed"), ("streaming", True),
                             ("api_format", "chat_completions"), ("api_key", "")):
            with self.subTest(field=field):
                original = self.settings.copy()
                run_id, _ = self.create()
                self.settings[field] = value
                await self.execute(run_id)
                self.assert_stopped(run_id)
                self.settings = original
        self.generate.assert_not_awaited()

    async def test_null_malformed_or_type_confused_grants_fail_closed(self):
        for raw in ("null", "[]", "{}", "{", '"invalid"', "boolean"):
            with self.subTest(raw=raw):
                run_id, profile = self.create()
                with main.unit_of_work() as work:
                    run = work.session.get(WorkflowRun, run_id)
                    if raw == "boolean":
                        values = json.loads(run.grants_json)
                        values[profile["id"]]["revision"] = True
                        run.grants_json = json.dumps(values)
                    else:
                        run.grants_json = raw
                await self.execute(run_id)
                self.assert_stopped(run_id)
        self.generate.assert_not_awaited()

    async def test_legacy_profile_grants_require_a_new_run_not_silent_reauthorization(self):
        run_id, profile = self.create()
        with main.unit_of_work() as work:
            run = work.session.get(WorkflowRun, run_id)
            run.grants_json = json.dumps({profile["id"]: {"revision": 1, "provider_id": None,
                                                       "defaults": {key: self.settings[key] for key in (
                                                           "base_url", "model", "streaming", "api_format",
                                                       )}}})
        await self.execute(run_id)
        self.assert_stopped(run_id)
        self.generate.assert_not_awaited()

    async def test_revocation_during_generation_discards_result_and_downstream(self):
        run_id, profile = self.create()

        async def generate(*args):
            self.change_profile(profile, enabled=False)
            return "不得接收的结果"

        self.generate.side_effect = generate
        await self.execute(run_id)
        current = self.assert_stopped(run_id)
        self.assertTrue(all(not task["output"] for task in current["tasks"].values()))
        self.generate.assert_awaited_once()

    async def test_retries_do_not_bypass_revoked_configuration(self):
        run_id, profile = self.create(retries=3)

        async def timeout(*args):
            self.change_profile(profile, enabled=False)
            raise httpx.ReadTimeout("test-only-provider-key")

        self.generate.side_effect = timeout
        await self.execute(run_id)
        current = self.assert_stopped(run_id)
        self.assertEqual(current["tasks"]["first"]["attempts"], 1)
        self.generate.assert_awaited_once()

    async def test_snapshot_replacement_during_generation_is_not_trusted(self):
        for field in ("definition_json", "grants_json"):
            with self.subTest(field=field):
                run_id, _ = self.create()

                async def replace(*args):
                    with main.unit_of_work() as work:
                        run = work.session.get(WorkflowRun, run_id)
                        raw = json.loads(getattr(run, field))
                        if field == "definition_json":
                            raw["name"] = "替换后的执行图"
                        else:
                            raw = dict(reversed(list(raw.items())))
                        setattr(run, field, json.dumps(raw, ensure_ascii=False, indent=2))
                    return "不接受替换快照的结果"

                self.generate.side_effect = replace
                await self.execute(run_id)
                self.assert_stopped(run_id)
        self.assertEqual(self.generate.await_count, 2)

    async def test_completed_results_are_preserved_when_later_output_is_rejected(self):
        run_id, profile = self.create()

        async def generate(*args):
            if self.generate.await_count == 2:
                self.change_profile(profile, enabled=False)
                return "拒收的后续结果"
            return "已确认的第一步"

        self.generate.side_effect = generate
        await self.execute(run_id)
        current = self.assert_stopped(run_id)
        self.assertEqual(current["tasks"]["first"]["output"], "已确认的第一步")
        self.assertEqual(current["tasks"]["second"]["output"], "")

    async def test_polling_revocation_cancels_parallel_requests_even_if_provider_ignores_cancel(self):
        run_id, profile = self.create(parallel=True)
        entered = asyncio.Event()
        cancelled = []

        async def blocked(*args):
            if self.generate.await_count == 2:
                entered.set()
            try:
                await asyncio.sleep(20)
            except asyncio.CancelledError:
                cancelled.append(True)
                return "取消后迟到的结果"

        self.generate.side_effect = blocked
        worker = asyncio.create_task(self.execute(run_id))
        try:
            await asyncio.wait_for(entered.wait(), 4)
            self.change_profile(profile, enabled=False)
            await asyncio.wait_for(worker, 4)
        finally:
            if not worker.done():
                worker.cancel()
                await asyncio.gather(worker, return_exceptions=True)
        current = self.assert_stopped(run_id)
        self.assertEqual(len(cancelled), 2)
        self.assertTrue(all(not task["output"] for task in current["tasks"].values()))

    async def test_read_source_changed_while_model_is_in_flight_rejects_output(self):
        run_id, _ = self.create(reader=True)

        async def generate(*args):
            chapter = self.fixture.request("GET", f"/api/novels/{self.fixture.book}")["chapters"][0]
            self.fixture.request("PATCH", f"/api/chapters/{chapter['id']}", json={
                "title": chapter["title"], "revision": chapter["revision"], "content": "青灯新资料",
            })
            return "拒收过期资料生成的内容"

        self.generate.side_effect = generate
        await self.execute(run_id)
        current = self.assert_stopped(run_id)
        self.assertIn("青灯原始资料", current["tasks"]["source"]["output"])
        self.assertEqual(current["tasks"]["first"]["output"], "")

    async def test_retrieval_receipt_rechecks_source_before_first_result_is_saved(self):
        run_id, _ = self.create(reader=True)
        original = workflow_runtime._execute

        async def change_source(*args):
            result = await original(*args)
            if args[3].kind == "search":
                self.write_chapter("青灯后来修订资料")
            return result

        with patch.object(workflow_runtime, "_execute", change_source):
            await self.execute(run_id)
        current = self.assert_stopped(run_id)
        self.assertEqual(current["tasks"]["source"]["output"], "")
        self.assertEqual(current["tasks"]["source"]["sources_json"], "[]")
        self.generate.assert_not_awaited()

    async def test_retry_delay_revocation_prevents_a_second_request(self):
        run_id, profile = self.create(retries=3)
        self.generate.side_effect = httpx.ReadTimeout("test-only-provider-key")
        original = asyncio.sleep

        async def revoke(delay, *args, **kwargs):
            if delay == 0.25:
                self.change_profile(profile, enabled=False)
                return await original(0)
            return await original(delay, *args, **kwargs)

        with patch.object(workflow_runtime.asyncio, "sleep", revoke):
            await self.execute(run_id)
        self.assert_stopped(run_id)
        self.generate.assert_awaited_once()

    async def test_paused_inflight_result_still_requires_current_authorization(self):
        run_id, profile = self.create()

        async def pause_and_revoke(*args):
            with main.unit_of_work() as work:
                work.session.get(WorkflowRun, run_id).status = "paused"
            self.change_profile(profile, enabled=False)
            return "暂停不豁免授权"

        self.generate.side_effect = pause_and_revoke
        await self.execute(run_id)
        self.assert_stopped(run_id)
        self.generate.assert_awaited_once()

    async def test_condition_dispatch_rechecks_authorization(self):
        profile = self.fixture.profile(self.fixture.book)
        run_id = self.queue(draft(
            node("first", "agent", profile_id=profile["id"], prompt="建议"),
            node("check", "condition", condition="nonempty"), node("yes", "report"),
            node("no", "report"), node("join", "merge"), edges=[
                edge("first", "check"), edge("check", "yes", "yes"), edge("check", "no", "no"),
                edge("yes", "join"), edge("no", "join"), edge("join", "end"),
            ],
        ))
        original = workflow_runtime._run_node

        async def revoke(*args):
            if args[3].kind == "condition":
                self.change_profile(profile, enabled=False)
            await original(*args)

        with patch.object(workflow_runtime, "_run_node", revoke):
            await self.execute(run_id)
        current = self.assert_stopped(run_id)
        self.assertEqual(current["tasks"]["check"]["output"], "")
        self.assertEqual(current["tasks"]["yes"]["output"], "")
        self.generate.assert_awaited_once()

    async def test_non_model_dispatch_cannot_bypass_authorization(self):
        run_id, profile = self.create()
        original = workflow_runtime._run_node

        async def revoke(*args):
            if args[3].kind == "report":
                self.change_profile(profile, enabled=False)
            await original(*args)

        with patch.object(workflow_runtime, "_run_node", revoke):
            await self.execute(run_id)
        current = self.assert_stopped(run_id)
        self.assertEqual(current["tasks"]["report"]["output"], "")
        self.assertEqual(current["tasks"]["first"]["output"], "保留的合法成果")

    async def test_completion_boundary_rechecks_after_last_node_commits(self):
        run_id, profile = self.create()
        original = workflow_runtime._run_node

        async def revoke(*args):
            await original(*args)
            if args[3].kind == "end":
                self.change_profile(profile, enabled=False)

        with patch.object(workflow_runtime, "_run_node", revoke):
            await self.execute(run_id)
        current = self.assert_stopped(run_id)
        self.assertTrue(all(task["status"] == "completed" for task in current["tasks"].values()))
        self.assertTrue(any("授权" in log["message"] for log in current["logs"]))

    async def test_cancelled_run_does_not_create_spurious_revocation(self):
        run_id, profile = self.create()
        with main.unit_of_work() as work:
            run = work.session.get(WorkflowRun, run_id)
            run.status = "cancelled"
        self.change_profile(profile, enabled=False)
        await self.execute(run_id)
        self.assertEqual(self.view(run_id)["status"], "cancelled")
        self.assertEqual(self.revocations(run_id), [])
        self.generate.assert_not_awaited()

    async def test_receipt_guard_and_write_share_the_same_sqlite_transaction(self):
        run_id, profile = self.create()
        with main.unit_of_work() as work:
            token = work.workflows.claim(run_id)
            expected = workflow_runtime._identity(work.session.get(WorkflowRun, run_id))
            work.session.get(WorkflowTask, (run_id, "first")).status = "running"
        checked, release, changing, changed = Event(), Event(), Event(), Event()

        def accept():
            with main.unit_of_work() as work:
                run = work.workflows.owned(run_id, token)
                self.assertTrue(workflow_runtime._authorized(work, run, expected, self.settings_data, self.secrets))
                checked.set()
                self.assertTrue(release.wait(4))
                task = work.session.get(WorkflowTask, (run_id, "first"))
                task.status, task.output = "completed", "撤权提交之前的合法结果"
                work.workflows.log(run, "执行完成。", task)

        def revoke():
            self.assertTrue(checked.wait(4))
            changing.set()
            self.change_profile(profile, enabled=False)
            changed.set()

        with ThreadPoolExecutor(max_workers=2) as pool:
            accepted, revoked = pool.submit(accept), pool.submit(revoke)
            self.assertTrue(changing.wait(4))
            try:
                self.assertFalse(changed.wait(0.12))
            finally:
                release.set()
            accepted.result(timeout=5)
            revoked.result(timeout=5)
        with main.unit_of_work() as work:
            run = work.workflows.owned(run_id, token)
            self.assertFalse(workflow_runtime._authorized(work, run, expected, self.settings_data, self.secrets))
        current = self.assert_stopped(run_id)
        self.assertEqual(current["tasks"]["first"]["output"], "撤权提交之前的合法结果")

    async def test_audit_failure_rolls_back_revocation_without_saving_output(self):
        run_id, profile = self.create()
        with main.unit_of_work() as work:
            token = work.workflows.claim(run_id)
            expected = workflow_runtime._identity(work.session.get(WorkflowRun, run_id))
        self.change_profile(profile, enabled=False)
        original = AuditRepository.record

        def broken(repository, action, *args, **kwargs):
            if action == "workflow_run.authorization_revoked":
                raise RuntimeError("audit unavailable")
            return original(repository, action, *args, **kwargs)

        with patch.object(AuditRepository, "record", broken), self.assertRaises(RuntimeError):
            with main.unit_of_work() as work:
                run = work.workflows.owned(run_id, token)
                workflow_runtime._authorized(work, run, expected, self.settings_data, self.secrets)
        self.assertEqual(self.view(run_id)["status"], "running")
        self.assertEqual(self.revocations(run_id), [])
        with main.unit_of_work() as work:
            run = work.workflows.owned(run_id, token)
            self.assertFalse(workflow_runtime._authorized(work, run, expected, self.settings_data, self.secrets))
        self.assert_stopped(run_id)
