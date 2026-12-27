import asyncio
import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from threading import Barrier, Event
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from backend import main
from backend.app.models import AgentProfile, AnalysisReport, Chapter
from backend.app.repositories.writing import AuditRepository
from backend.app.services.report_runtime import execute_report


class ReportApiTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(main, "DATABASE", root / "test.sqlite3"))
        stack.enter_context(patch("backend.app.core.secrets.LOCAL_ENV_FILE", root / "test-env"))
        stack.enter_context(patch.dict(os.environ, {
            "OPENAI_API_KEY": "", "OPENAI_BASE_URL": "", "OPENAI_MODEL": "fixture", "OPENAI_API_FORMAT": "",
        }))
        self.secret = stack.enter_context(patch.object(main.SECRET_STORE, "get_for_reference", return_value="local-test-only"))
        self.model = stack.enter_context(patch.object(main, "generate_text", return_value="仅供审阅的报告结果"))
        self.scheduled = stack.enter_context(patch.object(main, "execute_report"))
        for transport, method in ((httpx.HTTPTransport, "handle_request"), (httpx.AsyncHTTPTransport, "handle_async_request")):
            guard = stack.enter_context(patch.object(transport, method, side_effect=AssertionError("禁止外部请求")))
            stack.callback(guard.assert_not_called)
        self.client = stack.enter_context(TestClient(main.app))
        self.novel = "novel-moon"
        self.other = "novel-sea"
        self.chapter = self.novel + "-chapter-0"
        self.book = "/api/novels/" + self.novel
        self.base = self.book + "/reports"
        self.foreign = self.base.replace(self.novel, self.other)
        self.profile = self.agent(novel_id=self.novel, capabilities=[
            "read_chapters", "read_world", "read_story_graph", "read_characters",
        ])
        self.draft = {"scope": "chapter", "target_id": self.chapter, "profile_id": self.profile, "focus": "  铺垫如何？  "}

    def post(self, url, data, expected=200):
        result = self.client.post(url, json=data)
        self.assertEqual(result.status_code, expected, result.text)
        return result.json()

    def agent(self, **options):
        return self.post("/api/agent-studio/agents", {
            "name": "审读助手", "role": "planner", "system_prompt": "内部审读要求", **options,
        }, 201)["id"]

    def preview(self, draft=None, expected=200):
        return self.post(self.base + "/preview", draft or self.draft, expected)

    def queue(self, draft=None, previous=None):
        draft = draft or self.draft
        snapshot = self.preview(draft)["snapshot"]
        if previous:
            return self.post(self.base + "/" + previous + "/rerun", {
                "profile_id": draft["profile_id"], "expected_snapshot": snapshot,
            }, 202)
        return self.post(self.base, draft | {"expected_snapshot": snapshot}, 202)

    def get(self, report_id):
        response = self.client.get(self.base + "/" + report_id)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def execute(self, queued):
        asyncio.run(execute_report(queued["id"], main.unit_of_work, main.settings_data, main.SECRET_STORE, self.model))
        return self.get(queued["id"])

    def write(self, text):
        with main.unit_of_work() as work:
            work.session.get(Chapter, self.chapter).content = text

    def test_preview_is_read_only_and_submission_binds_scope_material_focus_and_profile(self):
        preview = self.preview()
        self.assertEqual(preview["model"], "fixture")
        self.assertEqual(preview["profile_name"], "审读助手")
        self.assertEqual([source["id"] for source in preview["sources"]], [self.chapter])
        self.assertEqual(preview["parts"], 1)
        self.assertGreater(preview["input_chars"], preview["estimated_tokens"])
        self.assertGreater(preview["estimated_tokens"], 0)
        self.assertEqual(preview, self.preview())
        self.assertRegex(preview["snapshot"], r"^[0-9a-f]{64}$")
        for private in ("内部审读要求", "local-test-only", "钟楼在凌晨三点", "base_url"):
            self.assertNotIn(private, json.dumps(preview, ensure_ascii=False))
        self.post(self.base, self.draft, 422)
        submission = self.draft | {"expected_snapshot": preview["snapshot"]}
        for change in ({"focus": "不同的重点"}, {"scope": "book", "target_id": None},
                       {"profile_id": self.agent(capabilities=["read_chapters"])}):
            self.post(self.base, submission | change, 409)
        with patch.dict(os.environ, {"OPENAI_MODEL": "another"}):
            self.post(self.base, submission, 409)
        self.write("修订号没变，实际内容改变。")
        self.post(self.base, submission, 409)
        self.assertEqual(self.client.get(self.base).json()["total"], 0)
        self.scheduled.assert_not_called()
        self.model.assert_not_called()

    def test_authorized_scopes_only_use_selected_material_and_leave_manuscript_alone(self):
        state = self.client.get(self.book + "/volumes").json()
        volumes = self.client.put(self.book + "/volumes", json={
            "structure_revision": state["structure_revision"],
            "volumes": [{"title": "第一卷", "summary": "月光便利店", "chapter_ids": [self.chapter]}],
        }).json()
        self.post(self.book + "/plot-nodes", {"title": "失物招领"}, 201)
        self.post(self.book + "/research", {"title": "不应进入模型", "content": "研究资料不外发"}, 201)
        options = self.client.get(self.base + "/options").json()
        self.assertEqual({item["scope"] for item in options["targets"]}, {"chapter", "volume", "book", "world", "character", "plot"})
        person = next(item["target_id"] for item in options["targets"] if item["scope"] == "character")
        with main.unit_of_work() as work:
            before = work.session.execute(select(Chapter.content, Chapter.revision).order_by(Chapter.id)).all()
        for scope, target, types in (("book", None, ["chapter"] * 3), ("chapter", self.chapter, ["chapter"]),
                ("volume", volumes["volumes"][0]["id"], ["volume", "chapter"]), ("plot", None, ["plot_node"]),
                ("world", None, ["entity"] * 2), ("character", person, ["entity"])):
            with self.subTest(scope=scope):
                draft = self.draft | {"scope": scope, "target_id": target}
                queued = self.queue(draft)
                self.assertEqual(queued["status"], "queued")
                result = self.execute(queued)
                self.assertEqual(result["status"], "completed", result["error"])
                self.assertFalse(result["stale"])
                self.assertEqual(result["focus"], "铺垫如何？")
                self.assertEqual(result["content"], self.model.return_value)
                self.assertEqual([item["type"] for item in result["sources"]], types)
                prompt = self.model.await_args.args[3]
                inputs = json.loads(prompt)
                self.assertEqual(inputs["scope"], scope)
                self.assertEqual([part["id"] for part in inputs["materials"]], [item["id"] for item in result["sources"]])
                for private in ("研究资料不外发", "陈默", "无线电工程师", "旧城区的书籍修复师", "local-test-only"):
                    self.assertNotIn(private, prompt)
        self.assertEqual(self.model.await_count, 6)
        with main.unit_of_work() as work:
            self.assertEqual(before, work.session.execute(select(Chapter.content, Chapter.revision).order_by(Chapter.id)).all())
            for report in work.session.scalars(select(AnalysisReport)):
                stored = report.sources_json + report.grants_json
                for private in ("local-test-only", "内部审读要求", "钟楼在凌晨三点"):
                    self.assertNotIn(private, stored)
        backup = self.client.get(self.book + "/backup")
        self.assertEqual(backup.status_code, 200)
        self.assertNotIn(self.model.return_value, backup.text)
        self.assertNotIn("analysis_reports", backup.text)
        events = self.client.get("/api/audit-events?novel_id=" + self.novel).json()
        actions = [event["action"] for event in events if event["target_type"] == "analysis_report"]
        self.assertCountEqual(actions, ["report.queued", "report.running", "report.completed"] * 6)
        self.assertNotIn("铺垫如何", json.dumps(events, ensure_ascii=False))
        self.assertNotIn("analysis_report", self.client.get("/api/audit-events?novel_id=" + self.other).text)

    def test_options_and_authorization_do_not_cross_books(self):
        foreign = self.agent(novel_id=self.other, capabilities=["read_chapters"])
        disabled = self.agent(enabled=False)
        observer = self.agent()
        options = self.client.get(self.base + "/options").json()
        self.assertEqual({profile["id"] for profile in options["profiles"]}, {observer, self.profile})
        self.assertNotIn("内部审读要求", json.dumps(options, ensure_ascii=False))
        for profile, code in ((foreign, 404), (disabled, 409), (observer, 403)):
            self.preview(self.draft | {"profile_id": profile}, code)
        self.preview(self.draft | {"target_id": self.other + "-chapter-0"}, 404)
        for change in ({"scope": "book"}, {"target_id": None}, {"focus": "文" * 1001}, {"focus": "\x00"},
                       {"scope": "bad"}, {"profile_id": " "}, {"content": "客户端不能注入"}):
            self.preview(self.draft | change, 422)
        self.preview(self.draft | {"scope": "plot", "target_id": None}, 422)
        self.write("  \n")
        self.preview(expected=422)
        self.secret.return_value = ""
        self.assertFalse(any(profile["available"] for profile in self.client.get(self.base + "/options").json()["profiles"]))
        self.preview(expected=409)
        self.scheduled.assert_not_called()

    def test_rerun_preserves_first_result_and_uses_latest_data_only(self):
        first = self.execute(self.queue())
        self.write("新稿：招领处关门了。")
        self.assertTrue(self.get(first["id"])["stale"])
        self.model.return_value = "新的报告"
        newer = self.execute(self.queue(previous=first["id"]))
        self.assertEqual(newer["previous_id"], first["id"])
        self.assertIn("招领处关门了", self.model.await_args.args[3])
        self.assertNotIn(first["content"], self.model.await_args.args[3])
        self.assertEqual(self.get(first["id"])["content"], first["content"])
        self.assertFalse(newer["stale"])
        url = self.base + "/" + first["id"] + "/rerun"
        self.post(url, {"profile_id": self.profile}, 422)
        self.post(url, {"profile_id": self.profile, "expected_snapshot": self.preview(self.draft | {"focus": "换重点"})["snapshot"]}, 409)
        for offset, expected in enumerate([newer, first]):
            page = self.client.get(self.base, params={"scope": "chapter", "target_id": self.chapter, "offset": offset, "limit": 1}).json()
            self.assertEqual(page["total"], 2)
            self.assertEqual(page["items"][0]["id"], expected["id"])
            self.assertNotIn("content", page["items"][0])
        self.assertFalse(self.client.get(self.base + "?scope=world").json()["items"])
        self.assertEqual(self.client.get(self.base + "?target_id=a").status_code, 422)
        self.assertEqual(self.client.get(self.foreign + "/" + first["id"]).status_code, 404)
        self.post(self.foreign + "/" + first["id"] + "/cancel", {}, 404)
        self.post(self.foreign + "/" + first["id"] + "/rerun", {"profile_id": self.profile, "expected_snapshot": "0" * 64}, 404)
        self.assertEqual(self.client.delete(self.book).status_code, 204)
        self.assertEqual(self.client.get(self.base).status_code, 404)
        with main.unit_of_work() as work:
            self.assertIsNone(work.session.get(AnalysisReport, newer["id"]))

    def test_single_flight_owner_cas_cancel_and_restart(self):
        payload = self.draft | {"expected_snapshot": self.preview()["snapshot"]}
        barrier = Barrier(2)

        def create():
            barrier.wait(timeout=10)
            return self.client.post(self.base, json=payload).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted([future.result() for future in [pool.submit(create), pool.submit(create)]]), [202, 409])
        report_id = self.client.get(self.base).json()["items"][0]["id"]
        with main.unit_of_work() as work:
            worker = work.reports.claim(report_id)
            self.assertTrue(worker)
            self.assertIsNone(work.reports.claim(report_id))
            self.assertFalse(work.reports.finish(report_id, "other", "completed", content="错误的结果"))
        for _ in range(2):
            self.assertEqual(self.post(self.base + "/" + report_id + "/cancel", {})["status"], "cancelled")
        with main.unit_of_work() as work:
            self.assertFalse(work.reports.finish(report_id, worker, "completed", content="晚到的结果"))
        queued = self.queue(previous=report_id)
        main.initialize()
        self.assertEqual(self.execute(queued)["status"], "interrupted")
        self.assertEqual(self.get(report_id)["status"], "cancelled")
        self.model.assert_not_called()

    def test_live_worker_is_stopped_by_cancel(self):
        entered, stopped = Event(), Event()

        async def block(*args):
            entered.set()
            try:
                await asyncio.Event().wait()
            finally:
                stopped.set()

        self.model.side_effect = block
        with patch.object(main, "execute_report", execute_report):
            queued = self.queue()
            self.assertTrue(entered.wait(5))
            response = self.post(self.base + "/" + queued["id"] + "/cancel", {})
            self.assertEqual(response["status"], "cancelled")
            self.assertTrue(stopped.wait(5))
            self.assertEqual(self.get(queued["id"])["content"], "")

    def test_database_guards_and_atomic_audit(self):
        confirmed = self.draft | {"expected_snapshot": self.preview()["snapshot"]}
        with patch.object(AuditRepository, "record", side_effect=RuntimeError("audit failed")):
            with self.assertRaises(RuntimeError):
                self.client.post(self.base, json=confirmed)
        self.assertFalse(self.client.get(self.base).json()["total"])
        self.scheduled.assert_not_called()
        first = self.execute(self.queue())
        second = self.queue()
        for change in ({"novel_id": self.other, "previous_id": first["id"]}, {"previous_id": second["id"]},
                       {"status": "running"}, {"target_id": None}, {"status": "invalid"}):
            with self.assertRaises(IntegrityError), main.unit_of_work() as work:
                work.session.execute(update(AnalysisReport).where(AnalysisReport.id == second["id"]).values(**change))
        with self.assertRaises(IntegrityError), main.unit_of_work() as work:
            work.session.execute(update(AnalysisReport).where(AnalysisReport.id == first["id"]).values(status="queued"))

    def test_order_configuration_and_permission_changes_prevent_execution(self):
        draft = self.draft | {"scope": "book", "target_id": None}
        done = self.execute(self.queue(draft))
        queued = self.queue(draft)
        with main.unit_of_work() as work:
            work.session.get(Chapter, self.chapter).position = 11
        self.assertTrue(self.get(done["id"])["stale"])
        self.assertEqual(self.execute(queued)["status"], "failed")
        queued = self.queue()
        with patch.dict(os.environ, {"OPENAI_API_FORMAT": "chat_completions"}):
            self.assertIn("变化", self.execute(queued)["error"])
        queued = self.queue()
        with main.unit_of_work() as work:
            work.session.get(AgentProfile, self.profile).enabled = False
        self.assertEqual(self.execute(queued)["status"], "failed")
        self.assertEqual(self.model.await_count, 1)

    def test_named_provider_and_large_input_are_processed_serially(self):
        provider = self.post("/api/agent-studio/providers", {
            "name": "只读模型", "base_url": "https://example.invalid/v1", "model": "named",
            "streaming": False, "api_format": "chat_completions",
        }, 201)
        self.secret.side_effect = lambda reference: "named-test-only" if reference.startswith("agent-provider-") else ""
        profile = self.agent(provider_id=provider["id"], capabilities=["read_chapters"], model_params={"max_output_tokens": 2730})
        draft = self.draft | {"profile_id": profile}
        self.write("月" * 33000 + "最后的片段")
        preview = self.preview(draft)
        self.assertGreater(preview["parts"], 1)
        outcome = self.execute(self.queue(draft))
        self.assertEqual(outcome["status"], "completed")
        self.assertEqual(self.model.await_count, preview["parts"] + 1)
        calls = self.model.await_args_list
        self.assertIn("最后的片段", calls[-2].args[3])
        self.assertEqual(json.loads(calls[-1].args[3])["summaries"], [self.model.return_value] * preview["parts"])
        self.assertEqual([call.args[4] for call in calls], [1800] * preview["parts"] + [2730])
        for call in calls:
            self.assertEqual(call.args[1], {"model": "named", "api_format": "chat_completions", "streaming": False,
                                            "api_key": "named-test-only", "base_url": "https://example.invalid/v1"})
        self.assertNotIn("named-test-only", json.dumps(outcome))

    def test_midflight_edits_and_key_rotation_drop_late_output(self):
        for large in (True, False):
            self.write("月" * (33000 if large else 50))

            async def revise(*args):
                if large:
                    self.write("作者修改第一段")
                else:
                    self.secret.return_value = "changed-test-only"
                return "丢弃晚到的结果"

            self.model.side_effect = revise
            result = self.execute(self.queue())
            self.assertEqual(result["status"], "failed")
            self.assertIn("变化", result["error"])
            self.assertEqual(result["content"], "")
        self.assertEqual(self.model.await_count, 2)

    def test_empty_outputs_errors_and_large_prompts_fail_closed(self):
        for error in ("  ", ValueError("local-test-only"), "echo local-test-only"):
            self.model.side_effect = [error]
            outcome = self.execute(self.queue())
            self.assertEqual(outcome["status"], "failed")
            self.assertNotIn("local-test-only", json.dumps(outcome))
            self.assertFalse(outcome["content"])
        long_prompt = self.agent(system_prompt="文" * 17000, capabilities=["read_chapters"])
        self.preview(self.draft | {"profile_id": long_prompt}, 422)
        self.assertEqual(self.model.await_count, 3)
