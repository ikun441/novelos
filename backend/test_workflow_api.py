import json
import os
import sqlite3
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing
from pathlib import Path
from threading import Barrier, Event
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from backend import main
from backend.app.models import WorkflowRun, WorkflowTask
from backend.app.services.workflow_runtime import execute_workflow


TEST_KEY = "workflow-test-only"
PROMPT = "仅生成审阅建议，不修改青灯手稿。"
OUTPUT = "青灯审阅产物：保留第三段。"


def node(node_id, kind, **settings):
    return {
        "id": node_id, "kind": kind, "title": node_id, "x": 35.5, "y": 80,
        "profile_id": None, "prompt": "", "condition": None, "keyword": "",
        "retries": 0, "timeout_seconds": 120, **settings,
    }


def edge(source, target, branch="always"):
    return {"source": source, "target": target, "branch": branch}


def draft(*steps, edges=None):
    nodes = [*steps, node("end", "end")]
    if edges is None:
        edges = [edge(before["id"], after["id"]) for before, after in zip(nodes, nodes[1:])]
    return {"name": "章节审阅", "description": "只输出建议", "nodes": nodes, "edges": edges}


def workflows(novel_id):
    return f"/api/novels/{novel_id}/workflows"


def runs(workflow):
    return f"{workflows(workflow['novel_id'])}/{workflow['id']}/runs"


def tasks_by_id(run):
    return {task["node_id"]: task for task in run["tasks"]}


class WorkflowApiCase(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.database = root / "workflow-tests.sqlite3"
        stack.enter_context(patch.object(main, "DATABASE", self.database))
        stack.enter_context(patch("backend.app.core.secrets.LOCAL_ENV_FILE", root / ".env.local"))
        stack.enter_context(patch.dict(os.environ, {
            "NOVELOS_DATABASE": str(self.database), "OPENAI_API_KEY": "", "OPENAI_BASE_URL": "",
            "OPENAI_MODEL": "", "OPENAI_API_FORMAT": "",
        }))
        self.secret = stack.enter_context(patch.object(main.SECRET_STORE, "get_for_reference", return_value=""))
        self.generate = stack.enter_context(patch.object(main, "generate_text", return_value=OUTPUT))
        for transport, method in (
            (httpx.HTTPTransport, "handle_request"), (httpx.AsyncHTTPTransport, "handle_async_request"),
        ):
            outbound = stack.enter_context(patch.object(transport, method, side_effect=AssertionError("禁止外部请求")))
            stack.callback(outbound.assert_not_called)
        self.client = stack.enter_context(TestClient(main.app))
        self.book = self.new_book("审阅作品甲")
        self.base = workflows(self.book)

    def request(self, method, url, expected=200, **options):
        response = self.client.request(method, url, **options)
        self.assertEqual(response.status_code, expected, f"{method} {url}: {response.text}")
        if expected == 204:
            self.assertEqual(response.content, b"")
        elif expected < 300:
            return response.json()

    def new_book(self, title):
        return self.request("POST", "/api/novels", 201, json={"title": title})["id"]

    def profile(self, novel_id=None, capabilities=(), enabled=True):
        return self.request("POST", "/api/agent-studio/agents", 201, json={
            "novel_id": novel_id, "name": "工作流审阅员", "role": "writer", "enabled": enabled,
            "system_prompt": "青灯档案私有指令", "capabilities": list(capabilities),
        })

    def create(self, payload, novel_id=None):
        novel_id = novel_id or self.book
        workflow = self.request("POST", workflows(novel_id), 201, json=payload)
        self.assertEqual(workflow["novel_id"], novel_id)
        self.assertEqual(workflow["revision"], 1)
        self.assertTrue(workflow["id"] and workflow["created_at"] and workflow["updated_at"])
        self.assertEqual({key: workflow[key] for key in payload}, payload)
        return workflow


class WorkflowDefinitionTests(WorkflowApiCase):
    def test_validation_orders_dependencies_without_saving_and_rejects_invalid_writes(self):
        payload = draft(node("review", "approval"), node("summary", "report"))
        unordered = payload | {"nodes": payload["nodes"][::-1]}
        self.assertEqual(self.request("POST", f"{self.base}/validate", json=unordered), {
            "order": ["review", "summary", "end"],
        })
        invalid = payload | {"edges": [*payload["edges"], edge("summary", "review")]}
        self.request("POST", f"{self.base}/validate", 422, json=invalid)
        self.request("POST", self.base, 422, json=invalid)
        self.assertEqual(self.request("GET", self.base), [])
        workflow = self.create(payload)
        url = f"{self.base}/{workflow['id']}"
        self.request("PUT", url, 422, json=payload)
        self.request("PUT", url, 422, json=invalid | {"revision": 1})
        self.assertEqual(self.request("GET", self.base), [workflow])

    def test_concurrent_edits_have_one_winner_and_stale_delete_cannot_remove_it(self):
        workflow = self.create(draft(node("review", "approval")))
        url = f"{self.base}/{workflow['id']}"
        barrier = Barrier(2)

        def save(payload):
            barrier.wait(timeout=5)
            return self.client.put(url, json=payload | {"revision": workflow["revision"]})

        edits = [draft(node("summary", "report", x=offset)) | {"name": f"修订版{offset}"} for offset in (20, 40)]
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(save, payload) for payload in edits]
            responses = [future.result(timeout=20) for future in futures]
        self.assertCountEqual([response.status_code for response in responses], [200, 409])
        index = next(index for index, response in enumerate(responses) if response.status_code == 200)
        saved = responses[index].json()
        self.assertEqual(saved, workflow | edits[index] | {"revision": 2, "updated_at": saved["updated_at"]})
        self.request("PUT", url, 409, json=edits[1 - index] | {"revision": 1})
        self.request("DELETE", url, 409, params={"revision": 1})
        self.assertEqual(self.request("GET", self.base), [saved])
        self.request("DELETE", url, 204, params={"revision": 2})
        self.assertEqual(self.request("GET", self.base), [])
        self.request("DELETE", url, 404, params={"revision": 2})

    def test_switching_novels_isolates_definitions_and_scoped_profiles(self):
        other = self.new_book("审阅作品乙")
        other_base = workflows(other)
        agent = self.profile(self.book)
        payload = draft(node("writer", "agent", profile_id=agent["id"], prompt=PROMPT))
        first = self.create(payload)
        self.assertEqual(self.request("GET", other_base), [])
        self.request("POST", other_base, 422, json=payload)
        disabled = self.profile(enabled=False)
        disabled_node = node("writer", "agent", profile_id=disabled["id"], prompt=PROMPT)
        self.request("POST", self.base, 422, json=draft(disabled_node))
        valid = draft(node("review", "approval"))
        second = self.create(valid, other)
        foreign = f"{other_base}/{first['id']}"
        self.request("PUT", foreign, 404, json=valid | {"revision": 1})
        self.request("DELETE", foreign, 404, params={"revision": 1})
        self.request("GET", workflows("missing"), 404)
        self.assertEqual(self.request("GET", self.base), [first])
        self.assertEqual(self.request("GET", other_base), [second])
        self.generate.assert_not_called()


class WorkflowRunTests(WorkflowApiCase):
    def test_report_preserves_source_and_approval_rechecks_its_revision(self):
        self.write_chapter(self.book, "青灯原稿")
        reader = self.profile(self.book, ["read_chapters"])
        workflow = self.create(draft(
            node("text", "search", profile_id=reader["id"], keyword="青灯", title="原文"),
            node("report", "report", title="审读报告"), node("gate", "approval"),
        ))
        url = self.start(workflow)
        report = tasks_by_id(self.wait_for(url, "waiting"))["report"]["output"]
        self.assertTrue(report.startswith("# 审读报告\n\n## 原文 · text"))
        self.assertIn("青灯原稿", report)
        self.write_chapter(self.book, "青灯新稿")
        self.action(url, "approve", 409, node_id="gate")
        self.action(url, "pause")
        self.action(url, "resume", 409)
        self.action(url, "cancel")
        replacement = self.wait_for(self.start(workflow), "waiting")
        self.assertIn("青灯新稿", tasks_by_id(replacement)["gate"]["output"])
        self.generate.assert_not_called()

    def test_empty_search_report_keeps_empty_condition_result(self):
        reader = self.profile(self.book, ["read_chapters"])
        workflow = self.create(draft(
            node("text", "search", profile_id=reader["id"], keyword="不存在的正文"),
            node("report", "report"),
        ))
        final = self.wait_for(self.start(workflow), "completed")
        self.assertEqual(tasks_by_id(final)["report"]["output"], "")

    def start(self, workflow, expected=202):
        run = self.request("POST", runs(workflow), expected, json={
            "revision": workflow["revision"], "confirm_run": True,
        })
        if expected == 202:
            self.assertEqual(run["novel_id"], workflow["novel_id"])
            self.assertEqual(run["workflow_id"], workflow["id"])
            self.assertEqual(run["workflow_revision"], workflow["revision"])
            self.assertIsInstance(run["tasks"], list)
            self.assertIsInstance(run["logs"], list)
            return f"{runs(workflow)}/{run['id']}"

    def wait_for(self, url, status, waiting_for=None):
        deadline = time.monotonic() + 8
        while True:
            run = self.request("GET", url)
            states = {task["node_id"]: task["status"] for task in run["tasks"]}
            if run["status"] == status and (not waiting_for or states.get(waiting_for) == "waiting"):
                return run
            if run["status"] not in ("queued", "running", "waiting") or time.monotonic() >= deadline:
                self.fail(f"{url}: 期望 {status} / {waiting_for}，实际 {run['status']} / {states}")
            time.sleep(0.02)

    def action(self, url, action, expected=200, **fields):
        result = self.request("POST", f"{url}/actions", expected, json={"action": action, **fields})
        if expected == 200:
            self.assertEqual(result["id"], url.rsplit("/", 1)[1])
            self.assertIsInstance(result["tasks"], list)
            self.assertIsInstance(result["logs"], list)
        return result

    def write_chapter(self, book, content):
        chapter = self.request("GET", f"/api/novels/{book}")["chapters"][0]
        self.request("PATCH", f"/api/chapters/{chapter['id']}", json={
            "title": chapter["title"], "revision": chapter["revision"], "content": content,
        })

    def chapter_snapshot(self):
        chapters = self.request("GET", f"/api/novels/{self.book}")["chapters"]
        return [(chapter, self.request("GET", f"/api/chapters/{chapter['id']}/history")) for chapter in chapters]

    def test_start_requires_current_revision_confirmation_and_key_before_scheduling(self):
        profile = self.profile(self.book)
        payload = draft(node("review", "agent", profile_id=profile["id"], prompt=PROMPT))
        original = self.create(payload)
        updated = self.request("PUT", f"{self.base}/{original['id']}", json=payload | {"name": "新审阅", "revision": 1})
        self.start(updated, 409)
        self.secret.return_value = TEST_KEY
        self.start(original, 409)
        for fields in ({}, {"confirm_run": False}):
            response = self.client.post(runs(updated), json={"revision": updated["revision"], **fields})
            self.assertIn(response.status_code, (400, 409, 422), response.text)
        self.assertEqual(self.request("GET", runs(updated)), [])
        self.generate.assert_not_called()
        self.wait_for(self.start(updated), "completed")
        self.generate.assert_awaited_once()

    def test_approvals_are_node_specific_and_never_apply_to_chapter_or_history(self):
        self.secret.return_value = TEST_KEY
        self.write_chapter(self.book, "作者定稿：青灯照亮渡口。")
        profile = self.profile(self.book)
        workflow = self.create(draft(
            node("write", "agent", profile_id=profile["id"], prompt=PROMPT),
            node("first", "approval"), node("second", "approval"),
        ))
        before = self.chapter_snapshot()
        self.assertTrue(before)
        for decision, final in (("approve", "completed"), ("reject", "rejected")):
            with self.subTest(decision=decision):
                url = self.start(workflow)
                waiting = self.wait_for(url, "waiting", "first")
                self.assertEqual(tasks_by_id(waiting)["write"]["output"], OUTPUT)
                self.assertEqual(tasks_by_id(waiting)["second"]["status"], "pending")
                self.request("DELETE", f"{self.base}/{workflow['id']}", 409, params={"revision": 1})
                self.action(url, "approve", 409, node_id="second")
                self.action(url, "approve", node_id="first")
                next_gate = self.wait_for(url, "waiting", "second")
                self.assertEqual(tasks_by_id(next_gate)["first"]["status"], "completed")
                self.action(url, "reject", 409, node_id="first")
                self.assertEqual(self.chapter_snapshot(), before)
                self.action(url, decision, node_id="second")
                finished = self.wait_for(url, final)
                self.assertEqual(tasks_by_id(finished)["second"]["status"], final)
                self.assertEqual(tasks_by_id(finished)["end"]["status"] == "completed", decision == "approve")
                self.action(url, "approve", 409, node_id="second")
                self.assertEqual(self.chapter_snapshot(), before)
        self.assertEqual(self.generate.await_count, 2)

    def test_restart_preserves_completed_steps_and_requires_one_explicit_resume(self):
        self.secret.return_value = TEST_KEY
        profile = self.profile(self.book)
        workflow = self.create(draft(*[
            node(name, "agent", profile_id=profile["id"], prompt=PROMPT) for name in ("first", "second")
        ]))
        claimed = Event()
        with patch("backend.app.repositories.workflows.WorkflowRepository.claim", side_effect=lambda _: claimed.set()):
            url = self.start(workflow)
            self.assertTrue(claimed.wait(timeout=5))
            self.wait_for(url, "queued")
        run_id = url.rsplit("/", 1)[1]
        with main.unit_of_work() as work:
            run = work.session.get(WorkflowRun, run_id)
            run.status, run.worker_id = "running", "stale-worker"
            first = work.session.get(WorkflowTask, (run_id, "first"))
            first.status, first.output, first.attempts = "completed", "保留完成成果", 1
            second = work.session.get(WorkflowTask, (run_id, "second"))
            second.status, second.attempts = "running", 1
        main.initialize()
        stopped = self.wait_for(url, "interrupted")
        self.assertEqual(tasks_by_id(stopped)["second"]["status"], "pending")
        self.action(url, "resume", 422)
        self.generate.assert_not_called()
        self.action(url, "resume", confirm_retry=True)
        self.action(url, "resume", 409, confirm_retry=True)
        final = self.wait_for(url, "completed")
        self.generate.assert_awaited_once()
        self.assertIn("保留完成成果", self.generate.await_args.args[3])
        self.assertEqual(tasks_by_id(final)["first"]["attempts"], 1)
        self.assertEqual(tasks_by_id(final)["second"]["attempts"], 2)
        with main.unit_of_work() as work:
            self.assertIsNone(work.workflows.owned(run_id, "stale-worker"))

    def test_parallel_limit_and_durable_join(self):
        self.secret.return_value = TEST_KEY
        profile = self.profile()
        parallel = [node(f"worker{index}", "agent", profile_id=profile["id"], prompt=str(index)) for index in range(7)]
        workflow = self.create(draft(node("fork", "parallel"), *parallel, node("join", "merge"), edges=[
            *(edge("fork", item["id"]) for item in parallel), *(edge(item["id"], "join") for item in parallel),
            edge("join", "end"),
        ]))
        active = 0
        peak = 0
        ready = Event()
        release = Event()

        async def slow(*args):
            nonlocal active, peak
            active += 1
            peak = max(active, peak)
            if active == 4:
                ready.set()
            while not release.is_set():
                await asyncio.sleep(0.01)
            active -= 1
            return "独立产物"

        self.generate.side_effect = slow
        url = self.start(workflow)
        try:
            self.assertTrue(ready.wait(timeout=5))
            self.start(workflow, 409)
            run_id = url.rsplit("/", 1)[1]
            asyncio.run(execute_workflow(run_id, main.unit_of_work, main.settings_data, main.SECRET_STORE, self.generate))
            self.assertEqual(self.generate.await_count, 4)
            self.assertEqual(tasks_by_id(self.request("GET", url))["join"]["status"], "pending")
        finally:
            release.set()
        final = self.wait_for(url, "completed")
        self.assertEqual(peak, 4)
        self.assertEqual(tasks_by_id(final)["join"]["output"].count("独立产物"), 7)
        self.assertEqual(self.generate.await_count, 7)

    def test_timeout_retry_and_log_redaction(self):
        self.secret.return_value = TEST_KEY
        profile = self.profile()
        workflow = self.create(draft(node("write", "agent", profile_id=profile["id"], prompt=PROMPT,
                                          retries=1, timeout_seconds=5)))
        self.generate.side_effect = [httpx.ReadTimeout(TEST_KEY), OUTPUT]
        final = self.wait_for(self.start(workflow), "completed")
        self.assertEqual(tasks_by_id(final)["write"]["attempts"], 2)
        self.assertTrue(any("超时" in log["message"] for log in final["logs"]))
        self.assertNotIn(TEST_KEY, json.dumps(final))
        self.assertNotIn(PROMPT, json.dumps(final, ensure_ascii=False))
        with main.unit_of_work() as work:
            self.assertNotIn(TEST_KEY, work.session.get(WorkflowRun, final["id"]).grants_json)

    def test_pause_drains_current_request_but_cancellation_rejects_late_result(self):
        self.secret.return_value = TEST_KEY
        profile = self.profile()
        workflow = self.create(draft(node("one", "agent", profile_id=profile["id"], prompt=PROMPT),
                                     node("two", "agent", profile_id=profile["id"], prompt=PROMPT)))
        entered = Event()
        release = Event()

        async def delayed(*args):
            entered.set()
            while not release.is_set():
                await asyncio.sleep(0.01)
            return OUTPUT

        self.generate.side_effect = delayed
        url = self.start(workflow)
        self.assertTrue(entered.wait(timeout=4))
        self.action(url, "pause")
        release.set()
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            current = tasks_by_id(self.request("GET", url))
            if current["one"]["status"] == "completed":
                break
            time.sleep(0.025)
        self.assertEqual(current["one"]["output"], OUTPUT)
        self.assertEqual(current["two"]["status"], "pending")
        entered.clear()
        release.clear()
        self.action(url, "resume")
        self.assertTrue(entered.wait(timeout=4))
        self.action(url, "cancel")
        release.set()
        time.sleep(0.1)
        final = self.wait_for(url, "cancelled")
        self.assertEqual(tasks_by_id(final)["two"]["output"], "")
        self.assertEqual(tasks_by_id(final)["two"]["status"], "cancelled")

    def test_unprivileged_indirect_inputs_and_changed_permissions_at_approval(self):
        self.secret.return_value = TEST_KEY
        reader = self.profile(self.book, ["read_chapters"])
        writer = self.profile(self.book)
        steps = [node("search", "search", profile_id=reader["id"], keyword="灯"),
                 node("passage", "report"), node("gate", "approval"),
                 node("review", "agent", profile_id=writer["id"], prompt=PROMPT)]
        self.start(self.create(draft(*steps)), 403)
        steps[-1]["profile_id"] = reader["id"]
        url = self.start(self.create(draft(*steps)))
        self.wait_for(url, "waiting", "gate")
        fields = {key: reader[key] for key in ("name", "role", "system_prompt", "novel_id", "revision")}
        self.request("PUT", f"/api/agent-studio/agents/{reader['id']}", json=fields | {"capabilities": []})
        self.action(url, "approve", 403, node_id="gate")
        self.wait_for(url, "waiting", "gate")
        self.action(url, "reject", node_id="gate")
        self.generate.assert_not_called()

    def test_switching_books_or_workflows_cannot_read_or_decide_another_run(self):
        other = self.new_book("切换作品乙")
        payload = draft(node("gate", "approval"))
        first = self.create(payload)
        url = self.start(first)
        waiting = self.wait_for(url, "waiting", "gate")
        second = self.create(payload, other)
        sibling = self.create(payload)
        foreign = f"{workflows(other)}/{first['id']}/runs"
        self.request("GET", foreign, 404)
        self.request("POST", foreign, 404, json={"revision": 1, "confirm_run": True})
        for base in (foreign, runs(second), runs(sibling)):
            wrong_url = f"{base}/{waiting['id']}"
            self.request("GET", wrong_url, 404)
            self.action(wrong_url, "approve", 404, node_id="gate")
        self.assertEqual(self.request("GET", runs(second)), [])
        self.assertEqual(self.request("GET", runs(sibling)), [])
        summary = {key: waiting[key] for key in (
            "id", "novel_id", "workflow_id", "workflow_revision", "status", "created_at", "updated_at",
        )}
        self.assertEqual(self.request("GET", runs(first)), [summary])
        self.assertEqual(self.action(url, "pause")["status"], "paused")
        self.action(url, "approve", 409, node_id="gate")
        self.action(url, "resume")
        self.wait_for(url, "waiting", "gate")
        self.assertEqual(self.action(url, "cancel")["status"], "cancelled")
        self.wait_for(url, "cancelled")
        self.action(url, "resume", 409)

    def test_condition_uses_direct_output_skips_inactive_branch_and_rejoins(self):
        self.secret.return_value = TEST_KEY
        profile = self.profile()
        for condition, keyword, selected in (("contains", "远端标记", "no"), ("not_contains", "远端标记", "yes"),
                                             ("nonempty", "", "yes")):
            with self.subTest(condition=condition):
                self.generate.side_effect = ["远端标记", "近端结果"]
                workflow = self.create(draft(
                    node("origin", "agent", profile_id=profile["id"], prompt=PROMPT),
                    node("direct", "agent", profile_id=profile["id"], prompt=PROMPT),
                    node("check", "condition", condition=condition, keyword=keyword),
                    node("yes", "report"), node("no", "report"), node("join", "merge"), edges=[
                        edge("origin", "direct"), edge("direct", "check"),
                        edge("check", "yes", "yes"), edge("check", "no", "no"),
                        edge("yes", "join"), edge("no", "join"), edge("join", "end"),
                    ],
                ) | {"name": condition})
                finished = self.wait_for(self.start(workflow), "completed")
                inactive = "no" if selected == "yes" else "yes"
                states = {task["node_id"]: task["status"] for task in finished["tasks"]}
                expected = {item["id"]: "completed" for item in workflow["nodes"]}
                self.assertEqual(states, expected | {inactive: "skipped"})
        self.assertEqual(self.generate.await_count, 6)

    def test_search_and_knowledge_exclude_other_novels_and_character_records(self):
        other = self.new_book("检索作品乙")
        for book, label in ((self.book, "甲"), (other, "乙")):
            self.write_chapter(book, f"雾笛{label}正文片段")
            for kind in ("地点", "角色"):
                self.request("POST", f"/api/novels/{book}/entities", 201, json={
                    "name": f"雾笛{label}{kind}", "kind": kind, "content": f"雾笛{label}{kind}资料",
                })
        reader = self.profile(self.book, ["read_chapters"])
        world = self.profile(None, ["read_world"])
        workflow = self.create(draft(
            node("split", "parallel"), node("text", "search", profile_id=reader["id"], keyword="雾笛"),
            node("lore", "knowledge", profile_id=world["id"], keyword="雾笛"), node("join", "merge"), edges=[
                edge("split", "text"), edge("split", "lore"), edge("text", "join"),
                edge("lore", "join"), edge("join", "end"),
            ],
        ))
        finished = self.wait_for(self.start(workflow), "completed")
        tasks = tasks_by_id(finished)
        self.assertIn("雾笛甲正文片段", tasks["text"]["output"])
        self.assertNotIn("雾笛甲地点", tasks["text"]["output"])
        self.assertIn("雾笛甲地点", tasks["lore"]["output"])
        self.assertNotIn("雾笛甲正文片段", tasks["lore"]["output"])
        self.assertNotRegex(json.dumps(finished, ensure_ascii=False), "雾笛乙|雾笛甲角色")
        self.generate.assert_not_called()

    def test_canon_only_returns_confirmed_world_excerpts_from_this_book(self):
        other = self.new_book("另一本书")
        for book, kind, status, label in (
            (self.book, "地点", "已确认", "灯塔"), (self.book, "角色", "已确认", "守卫"),
            (self.book, "地点", "待确认", "渡口"), (self.book, "地点", "已归档", "遗迹"),
            (other, "地点", "已确认", "他书"),
        ):
            self.request("POST", f"/api/novels/{book}/entities", 201, json={
                "name": label, "kind": kind, "status": status, "content": "雾笛" + label, "notes": "私有备注",
            })
        reader = self.profile(self.book, ["read_knowledge"])
        lookup = node("lookup", "canon", profile_id=reader["id"], keyword="雾笛")
        finished = self.wait_for(self.start(self.create(draft(lookup))), "completed")
        self.assertEqual(tasks_by_id(finished)["lookup"]["output"], "【正式设定 · 灯塔 · r1】\n雾笛灯塔")
        self.generate.assert_not_called()

    def test_canon_requires_separate_grants_through_report_nodes(self):
        reader = self.profile(self.book, ["read_knowledge"])
        world = self.profile(None, ["read_world"])
        lookup = node("lookup", "canon", profile_id=reader["id"], keyword="雾笛")
        self.request("POST", self.base, 403, json=draft(lookup | {"profile_id": world["id"]}))
        self.request("POST", self.base, 403, json=draft(lookup | {"kind": "knowledge"}))
        writer = node("write", "agent", profile_id=world["id"], prompt=PROMPT)
        self.start(self.create(draft(lookup, node("summary", "report"), writer)), 403)
        self.generate.assert_not_called()

    def test_execution_rechecks_source_and_downstream_read_permissions(self):
        self.secret.return_value = TEST_KEY
        reader = self.profile(self.book, ["read_chapters"])
        writer = self.profile(None, ["read_world"])
        search = node("text", "search", profile_id=reader["id"], keyword="青灯")
        self.request("POST", self.base, 403, json=draft(search | {"profile_id": writer["id"]}))
        self.request("POST", self.base, 403, json=draft(search | {"kind": "knowledge"}))
        task = node("review", "agent", profile_id=writer["id"], prompt=PROMPT)
        payload = draft(search, task)
        original = self.create(payload)
        workflow = self.request("PUT", f"{self.base}/{original['id']}", json=payload | {
            "description": "合法图可以保存，运行时仍须授权", "revision": original["revision"],
        })
        self.start(workflow, 403)
        self.assertEqual(self.request("GET", runs(workflow)), [])
        local = self.create(draft(search) | {"name": "已撤权检索"})
        fields = {key: reader[key] for key in ("name", "role", "system_prompt", "novel_id", "revision")}
        self.request("PUT", f"/api/agent-studio/agents/{reader['id']}", json=fields | {"capabilities": []})
        self.start(local, 403)
        self.assertEqual(self.request("GET", runs(local)), [])
        self.generate.assert_not_called()

    def test_failed_agent_requires_explicit_retry_confirmation(self):
        self.secret.return_value = TEST_KEY
        self.generate.side_effect = [ValueError("模拟模型失败"), OUTPUT]
        profile = self.profile(self.book)
        workflow = self.create(draft(node("write", "agent", profile_id=profile["id"], prompt=PROMPT)))
        url = self.start(workflow)
        failed = self.wait_for(url, "failed")
        self.assertEqual(tasks_by_id(failed)["write"]["status"], "failed")
        response = self.client.post(f"{url}/actions", json={"action": "retry"})
        self.assertIn(response.status_code, (400, 409, 422), response.text)
        self.assertEqual(self.request("GET", url)["status"], "failed")
        self.generate.assert_awaited_once()
        self.action(url, "retry", confirm_retry=True)
        completed = self.wait_for(url, "completed")
        self.assertEqual(tasks_by_id(completed)["write"]["output"], OUTPUT)
        self.assertEqual(self.generate.await_count, 2)

    def test_database_and_public_audit_keep_workflow_and_run_events_in_their_novel(self):
        self.secret.return_value = TEST_KEY
        profile = self.profile()
        payload = draft(node("review", "agent", profile_id=profile["id"], prompt=PROMPT), node("gate", "approval"))
        owners = {}
        for book in (self.book, self.new_book("审计作品乙")):
            workflow = self.create(payload, book)
            url = self.start(workflow)
            waiting = self.wait_for(url, "waiting", "gate")
            self.action(url, "approve", node_id="gate")
            self.wait_for(url, "completed")
            owners[workflow["id"]] = owners[waiting["id"]] = book

        with closing(sqlite3.connect(f"{self.database.as_uri()}?mode=ro", uri=True)) as connection:
            rows = connection.execute("SELECT id, target_id, details FROM audit_events").fetchall()
        markers = (PROMPT, OUTPUT, "青灯档案私有指令", TEST_KEY)
        event_owners = {}
        for event_id, target, raw in rows:
            details = json.loads(raw)
            for marker in markers:
                self.assertNotIn(marker, json.dumps(details, ensure_ascii=False))
            if target in owners:
                self.assertEqual(details["novel_id"], owners[target])
                event_owners[event_id] = owners[target]
        self.assertEqual({target for _, target, _ in rows if target in owners}, set(owners))
        for book in set(owners.values()):
            events = self.request("GET", "/api/audit-events", params={"novel_id": book, "limit": 200})
            expected = {event_id for event_id, owner in event_owners.items() if owner == book}
            self.assertEqual({event["id"] for event in events if event["target_id"] in owners}, expected)
            self.assertTrue(all(event["details"]["novel_id"] == book for event in events))
            for marker in markers:
                self.assertNotIn(marker, json.dumps(events, ensure_ascii=False))
import asyncio
