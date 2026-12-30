import asyncio
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from threading import Barrier, Event
from unittest.mock import AsyncMock, patch

import httpx
from fastapi import HTTPException
from sqlalchemy import select

from backend import main
from backend.app.models import AuditEvent, WorkflowRun, WorkflowTask
from backend.app.repositories.workflows import WorkflowRepository
from backend.app.schemas.agents import AgentProfileCreate
from backend.app.schemas.workflows import WorkflowAction, WorkflowDraft, WorkflowStart
from backend.app.services import workflow_runtime
from backend.app.services.workflow_actions import act, start_workflow
from backend.app.workers.workflow_queue import MAX_ACTIVE_RUNS, WorkflowQueue
from backend.test_workflow_api import draft, node, tasks_by_id


class WorkflowQueueTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(main, "DATABASE", root / "worker.sqlite3"))
        stack.enter_context(patch("backend.app.core.secrets.LOCAL_ENV_FILE", root / ".env.local"))
        stack.enter_context(patch.object(main, "settings_data", return_value={
            "base_url": "https://offline.invalid/v1", "api_format": "responses",
            "streaming": False, "model": "fake", "api_key": "offline-test-only",
        }))
        self.model = stack.enter_context(patch.object(main, "generate_text", return_value="确认产物"))
        transport = stack.enter_context(patch.object(
            httpx.AsyncHTTPTransport, "handle_async_request", side_effect=AssertionError("外部请求已禁用"),
        ))
        stack.callback(transport.assert_not_called)
        main.initialize()
        with main.unit_of_work() as work:
            self.profile = work.agents.create(AgentProfileCreate(
                name="后台任务测试", role="writer", system_prompt="仅供离线测试",
            ))["id"]

    def enqueue(self, *names, retries=0):
        payload = draft(*(node(
            name, "agent", profile_id=self.profile, prompt=name, timeout_seconds=5, retries=retries,
        ) for name in names or ("write",)))
        with main.unit_of_work() as work:
            workflow = work.workflows.save("novel-moon", WorkflowDraft.model_validate(payload))
            run = start_workflow(work, "novel-moon", workflow["id"], WorkflowStart(
                revision=1, confirm_run=True,
            ), main.settings_data, main.SECRET_STORE)
            return run.id

    def view(self, run_id):
        with main.unit_of_work() as work:
            run = work.session.get(WorkflowRun, run_id)
            return work.workflows.detail(run) | {"worker_id": run.worker_id}

    def action(self, run_id, action, confirm=False):
        with main.unit_of_work() as work:
            run = work.session.get(WorkflowRun, run_id)
            locked = work.workflows.get_run(run.novel_id, run.workflow_id, run_id, lock=True)
            schedule = act(work, locked, WorkflowAction(
                action=action, confirm_retry=confirm,
            ), main.settings_data, main.SECRET_STORE)
        if schedule:
            main.schedule_workflow(run_id)

    async def wait_for(self, run_id, status):
        async with asyncio.timeout(8):
            while True:
                result = self.view(run_id)
                if result["status"] == status:
                    return result
                await asyncio.sleep(0.025)

    async def execute(self, run_id):
        return await workflow_runtime.execute_workflow(
            run_id, main.unit_of_work, main.settings_data, main.SECRET_STORE, self.model,
        )

    async def test_bounded_fifo_dispatch_pause_cancel_and_resume(self):
        runs = [self.enqueue(f"task{i}") for i in range(MAX_ACTIVE_RUNS + 3)]
        full = asyncio.Event()
        release = asyncio.Event()

        async def block(*args):
            if self.model.await_count == MAX_ACTIVE_RUNS:
                full.set()
            await release.wait()
            return "完成"

        self.model.side_effect = block
        async with main.lifespan(main.app):
            for run_id in runs * 5:
                main.schedule_workflow(run_id)
            await asyncio.wait_for(full.wait(), 3)
            self.assertEqual(self.model.await_count, MAX_ACTIVE_RUNS)
            self.assertEqual([self.view(run_id)["status"] for run_id in runs],
                             ["running"] * MAX_ACTIVE_RUNS + ["queued"] * 3)
            paused, cancelled, next_run = runs[-3:]
            self.action(paused, "pause")
            self.action(cancelled, "cancel")
            release.set()
            await self.wait_for(next_run, "completed")
            self.assertEqual(self.view(paused)["status"], "paused")
            self.assertEqual(self.view(cancelled)["status"], "cancelled")
            self.action(paused, "resume")
            await self.wait_for(paused, "completed")
            self.assertEqual(self.model.await_count, MAX_ACTIVE_RUNS + 2)
            self.assertEqual(self.view(cancelled)["tasks"][0]["attempts"], 0)

    async def test_periodic_scan_recovers_missed_notification_after_transient_failure(self):
        first_scan = asyncio.Event()
        loop = asyncio.get_running_loop()
        original = WorkflowRepository.queued_ids

        def scan(repo, *args):
            if not first_scan.is_set():
                loop.call_soon_threadsafe(first_scan.set)
                raise RuntimeError("offline-test-only")
            return original(repo, *args)

        queue = WorkflowQueue(main.unit_of_work, self.execute, poll_seconds=0.05)
        with self.assertLogs("novelos.workflows", level="ERROR") as captured, patch.object(
            WorkflowRepository, "queued_ids", scan,
        ):
            queue.start()
            try:
                await asyncio.wait_for(first_scan.wait(), 2)
                run_id = self.enqueue()
                await self.wait_for(run_id, "completed")
            finally:
                await queue.close()
        self.model.assert_awaited_once()
        self.assertNotIn("offline-test-only", str(captured.output))

    async def test_repeated_notifications_while_claim_is_delayed_dispatch_once(self):
        run_id = self.enqueue()
        entered, allow = asyncio.Event(), asyncio.Event()

        async def delayed(candidate):
            entered.set()
            await allow.wait()
            return await self.execute(candidate)

        dispatch = AsyncMock(side_effect=delayed)
        queue = WorkflowQueue(main.unit_of_work, dispatch, poll_seconds=0.02)
        queue.start()
        queue.start()
        try:
            await asyncio.wait_for(entered.wait(), 2)
            for _ in range(5):
                queue.notify()
                await asyncio.sleep(0.025)
            dispatch.assert_awaited_once_with(run_id)
            allow.set()
            await self.wait_for(run_id, "completed")
        finally:
            await queue.close()
        self.model.assert_awaited_once()

    async def test_two_database_claimants_and_stale_owner(self):
        run_id = self.enqueue()
        barrier = Barrier(2)

        def claim():
            with main.unit_of_work() as work:
                barrier.wait(timeout=3)
                return work.workflows.claim(run_id)

        claims = await asyncio.gather(asyncio.to_thread(claim), asyncio.to_thread(claim))
        self.assertEqual(claims.count(None), 1)
        self.assertFalse(await self.execute(run_id))
        self.model.assert_not_awaited()
        self.action(run_id, "cancel")
        with main.unit_of_work() as work:
            self.assertIsNone(work.workflows.owned(run_id, next(token for token in claims if token)))
        self.assertEqual(self.view(run_id)["status"], "cancelled")

    async def test_shutdown_waits_for_inflight_scan_and_does_not_dispatch_its_result(self):
        run_id = self.enqueue()
        entered, release = Event(), Event()
        original = WorkflowRepository.queued_ids

        def delayed(repo, *args):
            rows = original(repo, *args)
            entered.set()
            if not release.wait(3):
                raise TimeoutError
            return rows

        dispatch = AsyncMock(side_effect=self.execute)
        queue = WorkflowQueue(main.unit_of_work, dispatch)
        with patch.object(WorkflowRepository, "queued_ids", delayed):
            queue.start()
            try:
                self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                closing = asyncio.create_task(queue.close())
                await asyncio.sleep(0)
                self.assertFalse(closing.done())
            finally:
                release.set()
                await queue.close()
            await closing
        dispatch.assert_not_awaited()
        self.assertEqual(self.view(run_id)["status"], "queued")

    async def test_inflight_cancel_releases_only_slot_without_waiting_for_model_deadline(self):
        first, second = self.enqueue(), self.enqueue()
        entered, cancelled = asyncio.Event(), asyncio.Event()

        async def hold_first(*args):
            if self.model.await_count == 1:
                entered.set()
                try:
                    await asyncio.Event().wait()
                finally:
                    cancelled.set()
            return "完成"

        self.model.side_effect = hold_first
        queue = WorkflowQueue(main.unit_of_work, self.execute, limit=1, poll_seconds=20)
        queue.start()
        try:
            await asyncio.wait_for(entered.wait(), 2)
            self.action(first, "cancel")
            await asyncio.wait_for(cancelled.wait(), 2)
            await asyncio.wait_for(self.wait_for(second, "completed"), 2)
        finally:
            await queue.close()
        self.assertEqual(self.view(first)["status"], "cancelled")
        self.assertEqual(self.model.await_count, 2)

    async def test_shutdown_repeats_cancellation_when_provider_cleanup_stalls(self):
        run_id = self.enqueue()
        entered, stopped = asyncio.Event(), asyncio.Event()

        async def stalled(*args):
            entered.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                await asyncio.Event().wait()
            finally:
                stopped.set()

        self.model.side_effect = stalled
        queue = WorkflowQueue(main.unit_of_work, self.execute)
        queue.start()
        try:
            await asyncio.wait_for(entered.wait(), 2)
        finally:
            await asyncio.wait_for(queue.close(), 2)
        self.assertTrue(stopped.is_set())
        self.assertEqual(self.view(run_id)["status"], "interrupted")

    async def test_restart_only_picks_up_untouched_runs_without_confirmation(self):
        untouched, paused = self.enqueue(), self.enqueue()
        self.action(paused, "pause")
        with main.unit_of_work() as work:
            self.assertIsNone(work.workflows.owned(paused, None))
        uncertain = []
        for status, owner, task_status, attempts in (
            ("running", "stale", "running", 1),
            ("paused", "stale", "running", 1),
            ("paused", None, "pending", 1),
            ("paused", None, "failed", 1),
            ("queued", "stale", "pending", 0),
            ("queued", None, "running", 0),
            ("queued", None, "pending", 1),
        ):
            run_id = self.enqueue()
            uncertain.append(run_id)
            with main.unit_of_work() as work:
                run = work.session.get(WorkflowRun, run_id)
                run.status, run.worker_id = status, owner
                task = work.session.get(WorkflowTask, (run_id, "write"))
                task.status, task.attempts = task_status, attempts
        async with main.lifespan(main.app):
            await self.wait_for(untouched, "completed")
            self.model.assert_awaited_once()
            self.assertEqual(self.view(paused)["status"], "paused")
            for run_id in uncertain:
                current = self.view(run_id)
                self.assertEqual(current["status"], "interrupted")
                self.assertIsNone(current["worker_id"])
                with self.assertRaises(HTTPException) as denied:
                    self.action(run_id, "resume")
                self.assertEqual(denied.exception.status_code, 422)
            self.action(uncertain[-1], "resume", confirm=True)
            final = await self.wait_for(uncertain[-1], "completed")
            self.assertEqual(tasks_by_id(final)["write"]["attempts"], 2)
            self.assertEqual(self.model.await_count, 2)

    async def test_shutdown_fences_late_output_and_preserves_unclaimed_backlog(self):
        running = [self.enqueue() for _ in range(MAX_ACTIVE_RUNS)]
        pending = self.enqueue()
        entered = asyncio.Event()
        cancelled = []

        async def stubborn(*args):
            if self.model.await_count == MAX_ACTIVE_RUNS:
                entered.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                cancelled.append(True)
                return "迟到的产物"

        self.model.side_effect = stubborn
        async with main.lifespan(main.app):
            await asyncio.wait_for(entered.wait(), 3)
            self.assertEqual(self.view(pending)["status"], "queued")
        self.assertEqual(len(cancelled), MAX_ACTIVE_RUNS)
        self.assertIsNone(main.app.state.workflow_queue)
        self.assertFalse(any(t.get_name() in ("workflow-queue", "workflow-run") for t in asyncio.all_tasks()))
        self.assertEqual(self.view(pending)["status"], "queued")
        self.model.side_effect = None
        async with main.lifespan(main.app):
            await self.wait_for(pending, "completed")
            for run_id in running:
                current = self.view(run_id)
                self.assertEqual(current["status"], "interrupted")
                self.assertIsNone(current["worker_id"])
                self.assertEqual(tasks_by_id(current)["write"]["output"], "")
                self.assertEqual(tasks_by_id(current)["write"]["status"], "pending")
            self.assertEqual(self.model.await_count, MAX_ACTIVE_RUNS + 1)

    async def test_node_deadline_rejects_late_output_even_when_model_swallows_cancellation(self):
        run_id = self.enqueue()

        async def late(*args):
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                return "迟到的产物"

        self.model.side_effect = late
        async with main.lifespan(main.app):
            failed = await self.wait_for(run_id, "failed")
            self.model.assert_awaited_once()
            task = tasks_by_id(failed)["write"]
            self.assertEqual((task["status"], task["output"]), ("failed", ""))
            self.assertIn("超时", task["error"])
            self.assertTrue(any("超时" in log["message"] for log in failed["logs"]))
            self.assertNotIn("offline-test-only", str(failed))
            self.assertIsNone(failed["worker_id"])

    async def test_dispatch_deadline_fails_only_inflight_nodes_and_requires_confirmed_retry(self):
        run_id = self.enqueue("first", "second", retries=2)
        cancelled = asyncio.Event()

        async def partial(*args):
            if self.model.await_count == 1:
                return "保留完成成果"
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                cancelled.set()
                return "迟到的产物"

        self.model.side_effect = partial
        async with main.lifespan(main.app):
            with patch.object(workflow_runtime, "MAX_DISPATCH_SECONDS", 0.75):
                failed = await self.wait_for(run_id, "failed")
                await asyncio.wait_for(cancelled.wait(), 2)
            tasks = tasks_by_id(failed)
            self.assertEqual(tasks["first"]["output"], "保留完成成果")
            self.assertEqual(tasks["second"]["output"], "")
            self.assertIn("超时", tasks["second"]["error"])
            self.assertEqual(tasks["end"]["status"], "pending")
            self.assertIsNone(failed["worker_id"])
            with main.unit_of_work() as work:
                events = work.session.scalars(select(AuditEvent).where(
                    AuditEvent.target_id == run_id, AuditEvent.action == "workflow_run.timed_out",
                )).all()
                self.assertEqual(len(events), 1)
                self.assertNotIn("offline-test-only", str(events[0].details))
            with self.assertRaises(HTTPException) as denied:
                self.action(run_id, "retry")
            self.assertEqual(denied.exception.status_code, 422)
            self.model.side_effect = None
            self.action(run_id, "retry", confirm=True)
            final = await self.wait_for(run_id, "completed")
            self.assertEqual(tasks_by_id(final)["first"]["attempts"], 1)
            self.assertEqual(tasks_by_id(final)["second"]["attempts"], 2)
            self.assertEqual(self.model.await_count, 3)
