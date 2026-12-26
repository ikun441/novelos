import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import httpx
from fastapi import HTTPException

from backend import main
from backend.app.repositories.system import RunRepository
from backend.app.schemas.agents import AgentProfileCreate, AgentTeamCreate
from backend.app.schemas.providers import AgentProviderCreate
from backend.app.schemas.writing import RunCreate
from backend.app.services.agent_runtime import MAX_TEAM_CONCURRENCY, execute_run


class TeamParallelTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(main, "DATABASE", directory / "parallel.sqlite3"))
        self.enterContext(patch("backend.app.core.secrets.LOCAL_ENV_FILE", directory / "unused"))
        self.enterContext(patch.object(main, "WORKERS", set()))
        self.store = self.enterContext(patch.object(main, "SECRET_STORE"))
        self.store.get_for_reference.return_value = "test-provider-only"
        self.settings = {
            "base_url": "https://workspace.invalid/v1", "model": "workspace", "streaming": False,
            "api_format": "responses", "api_key": "test-workspace-only",
        }
        self.enterContext(patch.object(main, "settings_data", side_effect=lambda _: self.settings.copy()))
        main.initialize()
        self.base = {"novel_id": "novel-moon", "prompt": "按团队职责执行"}

    def team(self, graph, **options):
        with main.unit_of_work() as work:
            profiles = {
                name: work.agents.create(AgentProfileCreate(
                    name=name, role="writer", system_prompt=f"指令-{name}", **options.get(name, {}),
                ))["id"] for name in graph
            }
            return work.agent_teams.create(AgentTeamCreate(
                novel_id=self.base["novel_id"], name="并行协作组", members=[{
                    "profile_id": profiles[name], "responsibility": name,
                    "depends_on": [profiles[dependency] for dependency in required],
                } for name, required in graph.items()],
            ))

    def create_run(self, graph, **options):
        team = self.team(graph, **options)
        with main.unit_of_work() as work:
            return work.runs.create(RunCreate(**self.base, team_id=team["id"], team_parallel=True),
                                    "model", self.settings)

    async def execute(self, run, generate, images=None):
        async with asyncio.timeout(6):
            await execute_run(run["id"], main.unit_of_work, main.settings_data, main.ROLES,
                              main.local_analysis, generate, images=images, secret_store=self.store)
        return main.get_run(run["id"])

    @staticmethod
    def name(system):
        return system.split("本轮团队职责：\n", 1)[1].splitlines()[0]

    @staticmethod
    def statuses(run):
        return {task["agent_profile"]["name"]: task["status"] for task in run["tasks"]}

    async def test_api_requires_strict_team_option_and_returns_frozen_mode(self):
        team = self.team({"one": [], "two": []})
        payload = self.base | {"team_id": team["id"]}
        started = asyncio.Event()
        calls = []

        async def generate(*args):
            calls.append(self.name(args[2]))
            if len(calls) == 2:
                started.set()
            await started.wait()
            return "完成"

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as api:
            for value in (1, 0, "true", "false", None):
                response = await api.post("/api/runs", json=payload | {"team_parallel": value})
                self.assertEqual(response.status_code, 422)
            for team_id in (None, "  "):
                for value in (True, False):
                    response = await api.post("/api/runs", json=self.base | {"team_id": team_id, "team_parallel": value})
                    self.assertEqual(response.status_code, 422)
            with patch.object(main, "generate_text", generate):
                response = await api.post("/api/runs", json=payload | {"team_parallel": True})
                self.assertEqual(response.status_code, 201, response.text)
                created = response.json()
                self.assertIs(created["team_parallel"], True)
                await asyncio.wait_for(asyncio.gather(*main.WORKERS), 6)
            saved = (await api.get(f"/api/runs/{created['id']}")).json()
        self.assertCountEqual(calls, ["one", "two"])
        self.assertEqual(saved["status"], "completed")
        self.assertIs(saved["team_parallel"], True)
        self.assertFalse(saved["can_resume"])
        self.assertNotIn("_agent_profile_config", json.dumps(saved))
        with main.unit_of_work() as work:
            snapshot = work.runs.get(saved["id"]).context_json
            self.assertIs(json.loads(snapshot)["agent_team"]["team_parallel"], True)
            self.assertNotIn(self.settings["api_key"], snapshot)
            self.assertTrue(work.runs.recent()[0]["team_parallel"])

    async def test_default_explicit_false_and_old_snapshots_remain_sequential(self):
        team = self.team({"child": ["first"], "first": [], "second": []})
        for option in (None, False, "legacy"):
            with self.subTest(option=option):
                with main.unit_of_work() as work:
                    payload = self.base | {"team_id": team["id"]}
                    if option is False:
                        payload["team_parallel"] = False
                    run = work.runs.create(RunCreate(**payload), "model")
                    if option == "legacy":
                        record = work.runs.get(run["id"])
                        context = json.loads(record.context_json)
                        context["agent_team"].pop("team_parallel")
                        record.context_json = json.dumps(context)
                calls = []

                async def generate(_client, _settings, system, *_args):
                    name = self.name(system)
                    calls.append(name)
                    await asyncio.sleep(0)
                    calls.append(f"done-{name}")
                    return name

                saved = await self.execute(run, generate)
                self.assertIs(saved["team_parallel"], False)
                self.assertEqual(calls, ["first", "done-first", "child", "done-child", "second", "done-second"])
        with main.unit_of_work() as work:
            ordinary = work.runs.create(RunCreate(**self.base, roles=["planner", "writer"]), "local")
        self.assertFalse(ordinary["team_parallel"])
        self.assertEqual((await self.execute(ordinary, Mock()))["status"], "completed")

    async def test_concurrency_is_bounded_and_does_not_start_waiting_tasks(self):
        run = self.create_run({str(number): [] for number in range(MAX_TEAM_CONCURRENCY + 3)})
        full = asyncio.Event()
        release = asyncio.Event()
        active = set()
        high_water = 0

        async def generate(_client, _settings, system, *_args):
            nonlocal high_water
            name = self.name(system)
            active.add(name)
            high_water = max(high_water, len(active))
            if len(active) == MAX_TEAM_CONCURRENCY:
                full.set()
            await release.wait()
            active.remove(name)
            return name

        worker = asyncio.create_task(self.execute(run, generate))
        await asyncio.wait_for(full.wait(), 3)
        current = main.get_run(run["id"])["tasks"]
        self.assertEqual([item["status"] for item in current], ["running"] * MAX_TEAM_CONCURRENCY + ["queued"] * 3)
        release.set()
        saved = await worker
        self.assertGreater(high_water, 1)
        self.assertEqual(high_water, MAX_TEAM_CONCURRENCY)
        self.assertEqual(saved["status"], "completed")
        self.assertEqual([item["output"] for item in saved["tasks"]], list(self.statuses(saved)))

    async def test_ready_branch_bypasses_slow_sibling_and_join_uses_declared_order(self):
        run = self.create_run({"join": ["slow", "child"], "child": ["root"], "slow": [], "root": [], "other": []})
        child_done = asyncio.Event()
        contexts = {}
        running = set()

        async def generate(_client, _settings, system, prompt, *_args):
            name = self.name(system)
            running.add(name)
            contexts[name] = json.loads(prompt.split("参考材料：")[1])["previous_agents"]
            if name == "slow":
                await child_done.wait()
            if name == "child":
                self.assertIn("slow", running)
                child_done.set()
            if name == "join":
                self.assertFalse(running.intersection({"slow", "child"}))
            running.remove(name)
            return f"结果-{name}"

        saved = await self.execute(run, generate)
        self.assertEqual(saved["status"], "completed")
        self.assertEqual(contexts["child"], [{"agent": "root", "output": "结果-root"}])
        self.assertEqual(contexts["join"], [{"agent": name, "output": f"结果-{name}"} for name in ("slow", "child")])
        self.assertEqual(contexts["other"], [])

    async def test_frozen_member_provider_and_permissions_isolate_parallel_outputs(self):
        with main.unit_of_work() as work:
            provider = work.providers.create(AgentProviderCreate(
                name="专用", base_url="https://provider.invalid/v1", model="specific",
            ))
        run = self.create_run(
            {"private": [], "public": [], "limited": ["private", "public"], "allowed": ["private"]},
            private={"capabilities": ["read_chapters", "read_images"], "provider_id": provider.id},
            limited={"capabilities": ["read_chapters"]}, allowed={"capabilities": ["read_chapters", "read_images"]},
        )
        with main.unit_of_work() as work:
            work.agents.get(run["tasks"][0]["agent_profile"]["id"]).system_prompt = "后来修改的指令"
            work.providers.get(provider.id).model = "changed"
            work.agent_teams.delete(run["agent_team"]["id"], run["novel_id"], 1)
        self.settings["model"] = "changed-workspace"
        received = {}

        async def generate(_client, settings, system, prompt, *_args, **kwargs):
            name = self.name(system)
            received[name] = (settings, system, json.loads(prompt.split("参考材料：")[1]), kwargs.get("images"))
            await asyncio.sleep(0)
            return name

        saved = await self.execute(run, generate, images=["temporary-image"])
        self.assertEqual(saved["status"], "completed")
        self.assertIn("指令-private", received["private"][1])
        self.assertEqual(received["private"][0]["model"], "specific")
        self.assertEqual(received["private"][0]["api_key"], "test-provider-only")
        self.assertEqual(received["public"][0]["model"], "workspace")
        self.assertEqual(received["public"][2]["selected_sources"], [])
        self.assertIsNone(received["limited"][3])
        self.assertEqual(received["private"][3], ["temporary-image"])
        self.assertEqual(received["limited"][2]["previous_agents"], [{"agent": "public", "output": "public"}])
        self.assertEqual(received["allowed"][2]["previous_agents"], [{"agent": "private", "output": "private"}])
        self.assertNotIn("temporary-image", json.dumps(saved))
        self.assertNotIn("test-provider-only", json.dumps(saved))

    async def test_continue_skips_failed_branch_but_keeps_successful_independent_branch(self):
        run = self.create_run(
            {"bad": [], "join": ["bad", "good"], "downstream": ["join"], "good": [], "next": ["good"]},
            bad={"failure_policy": "continue"},
        )
        roots = asyncio.Barrier(2)
        calls = []

        async def generate(_client, _settings, system, *_args):
            name = self.name(system)
            calls.append(name)
            if name in ("bad", "good"):
                await roots.wait()
            if name == "bad":
                raise ValueError("private failure")
            return name

        saved = await self.execute(run, generate)
        self.assertCountEqual(calls, ["bad", "good", "next"])
        self.assertEqual(saved["status"], "completed")
        self.assertEqual(self.statuses(saved), {
            "bad": "failed", "join": "skipped", "downstream": "skipped", "good": "completed", "next": "completed",
        })
        self.assertNotIn("private failure", json.dumps(saved))
        with main.unit_of_work() as work:
            actions = [event["action"] for event in work.audit.list() if event["target_id"] == run["id"]]
            self.assertEqual(actions.count("run.task_failed_continued"), 1)
            self.assertEqual(actions.count("run.task_skipped"), 2)
            self.assertEqual(work.runs.claim_apply(run["id"])["status"], "completed")

    async def test_continue_without_any_success_fails_run(self):
        run = self.create_run({"bad": [], "child": ["bad"]}, bad={"failure_policy": "continue"})

        async def generate(*_args):
            raise ValueError("model failed")

        saved = await self.execute(run, generate)
        self.assertEqual(saved["status"], "failed")
        self.assertEqual(self.statuses(saved), {"bad": "failed", "child": "skipped"})

    async def test_stop_and_unexpected_generation_failure_drain_siblings_and_reject_late_writes(self):
        for failure in (ValueError, RuntimeError):
            with self.subTest(failure=failure):
                run = self.create_run({"done": [], "slow": [], "bad": [], "child": ["bad"]})
                started = asyncio.Event()
                drained = asyncio.Event()

                async def generate(_client, _settings, system, *_args):
                    name = self.name(system)
                    if name == "slow":
                        started.set()
                        try:
                            await asyncio.Event().wait()
                        except asyncio.CancelledError:
                            await asyncio.sleep(0)
                            drained.set()
                            return "late output"
                    if name == "bad":
                        await started.wait()
                        raise failure("private details")
                    return name

                saved = await self.execute(run, generate)
                self.assertTrue(drained.is_set())
                self.assertEqual(saved["status"], "failed")
                self.assertEqual(self.statuses(saved), {
                    "done": "completed", "slow": "cancelled", "bad": "failed", "child": "skipped",
                })
                self.assertEqual([task["output"] for task in saved["tasks"]], ["done", "", "", ""])
                self.assertTrue(all(task["finished_at"] for task in saved["tasks"]))
                self.assertNotIn("private details", json.dumps(saved))
                with self.assertRaises(HTTPException), main.unit_of_work() as work:
                    work.runs.claim_apply(run["id"])

    async def test_retry_releases_only_successful_results_and_exhaustion_stops_run(self):
        for succeeds in (True, False):
            with self.subTest(succeeds=succeeds):
                run = self.create_run({"retry": [], "child": ["retry"], "other": []}, retry={"failure_policy": "retry"})
                calls = []

                async def generate(_client, _settings, system, prompt, *_args):
                    name = self.name(system)
                    calls.append(name)
                    if name == "retry" and (not succeeds or calls.count(name) < 3):
                        raise ValueError("transient")
                    if name == "child":
                        self.assertEqual(json.loads(prompt.split("参考材料：")[1])["previous_agents"],
                                         [{"agent": "retry", "output": "retry"}])
                    return name

                saved = await self.execute(run, generate)
                self.assertEqual(calls, ["retry", "other", "retry", "retry"] + (["child"] if succeeds else []))
                self.assertEqual(saved["status"], "completed" if succeeds else "failed")
                self.assertEqual(self.statuses(saved)["child"], "completed" if succeeds else "skipped")

    async def test_api_cancellation_aborts_blocked_calls_and_prevents_retry(self):
        run = self.create_run({"done": [], "slow": [], "retry": [], "child": ["slow"]}, retry={"failure_policy": "retry"})
        waiting = asyncio.Event()
        drained = asyncio.Event()
        calls = []

        async def generate(_client, _settings, system, *_args):
            name = self.name(system)
            calls.append(name)
            if name == "slow":
                try:
                    await asyncio.Event().wait()
                finally:
                    drained.set()
            if name == "retry":
                waiting.set()
                raise ValueError("transient")
            return name

        worker = asyncio.create_task(self.execute(run, generate))
        await asyncio.wait_for(waiting.wait(), 3)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as api:
            response = await api.post(f"/api/runs/{run['id']}/cancel")
            self.assertEqual(response.json()["status"], "cancelled")
        saved = await asyncio.wait_for(worker, 3)
        self.assertTrue(drained.is_set())
        self.assertEqual(calls, ["done", "slow", "retry"])
        self.assertEqual(saved["status"], "cancelled")
        self.assertEqual(self.statuses(saved), {
            "done": "completed", "slow": "cancelled", "retry": "cancelled", "child": "cancelled",
        })
        with main.unit_of_work() as work:
            self.assertFalse(work.runs.finish_task(run["id"], run["tasks"][1]["id"], "late"))
            self.assertFalse(work.runs.fail_task(run["id"], run["tasks"][1]["id"], "late"))

    async def test_worker_shutdown_interrupts_run_before_draining_inflight_calls(self):
        run = self.create_run({"one": [], "two": [], "waiting": ["one"]})
        barrier = asyncio.Barrier(3)
        drained = set()

        async def generate(_client, _settings, system, *_args):
            name = self.name(system)
            try:
                await barrier.wait()
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                drained.add(name)
                return "late"

        worker = asyncio.create_task(self.execute(run, generate))
        await asyncio.wait_for(barrier.wait(), 3)
        worker.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await worker
        saved = main.get_run(run["id"])
        self.assertEqual(drained, {"one", "two"})
        self.assertEqual(saved["status"], "interrupted")
        self.assertFalse(saved["can_resume"])
        self.assertTrue(all(task["status"] == "interrupted" and not task["output"] for task in saved["tasks"]))

    async def test_persisted_cancel_stops_all_blocked_calls_without_waiting_for_model_output(self):
        run = self.create_run({"one": [], "two": [], "waiting": ["one"]})
        barrier = asyncio.Barrier(3)
        drained = set()

        async def generate(_client, _settings, system, *_args):
            name = self.name(system)
            try:
                await barrier.wait()
                await asyncio.Event().wait()
            finally:
                drained.add(name)

        worker = asyncio.create_task(self.execute(run, generate))
        await asyncio.wait_for(barrier.wait(), 3)
        main.cancel_run(run["id"])
        saved = await asyncio.wait_for(worker, 3)
        self.assertEqual(drained, {"one", "two"})
        self.assertEqual(saved["status"], "cancelled")
        self.assertTrue(all(task["status"] == "cancelled" for task in saved["tasks"]))

    async def test_rejected_transition_does_not_leave_active_run_or_release_dependents(self):
        run = self.create_run({"root": [], "child": ["root"]})
        calls = []

        async def generate(_client, _settings, system, *_args):
            calls.append(self.name(system))
            return "output"

        with patch.object(RunRepository, "finish_task", return_value=False):
            saved = await self.execute(run, generate)
        self.assertEqual(calls, ["root"])
        self.assertEqual(saved["status"], "interrupted")
        self.assertTrue(all(task["status"] == "interrupted" for task in saved["tasks"]))

    async def test_invalid_dependency_or_missing_profile_fails_before_calling_any_model(self):
        for corrupt_profile in (True, False):
            with self.subTest(corrupt_profile=corrupt_profile):
                run = self.create_run({"root": [], "child": ["root"]})
                with main.unit_of_work() as work:
                    child = next(task for task in work.runs.get(run["id"]).tasks if task.position == 1)
                    snapshot = json.loads(child.agent_profile_snapshot_json)
                    snapshot["team_member"]["depends_on_task_ids"] = []
                    child.agent_profile_snapshot_json = None if corrupt_profile else json.dumps(snapshot)
                generate = Mock()
                saved = await self.execute(run, generate)
                generate.assert_not_called()
                self.assertEqual(saved["status"], "failed")
                self.assertTrue(all(task["status"] == "skipped" for task in saved["tasks"]))

    async def test_unexpected_persistence_exception_leaves_no_active_tasks(self):
        run = self.create_run({"one": [], "two": [], "waiting": ["one"]})

        async def generate(*_args):
            await asyncio.sleep(0)
            return "output"

        with patch.object(RunRepository, "finish_task", side_effect=RuntimeError("write failure")):
            with self.assertRaises(RuntimeError):
                await self.execute(run, generate)
        saved = main.get_run(run["id"])
        self.assertEqual(saved["status"], "interrupted")
        self.assertTrue(all(task["status"] == "interrupted" for task in saved["tasks"]))


if __name__ == "__main__":
    unittest.main()
