import asyncio
import json
import os
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from threading import Barrier
from typing import Any
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend import main
from backend.app.models import AgentProfile, BookBlueprintRun, Chapter, Entity
from backend.app.schemas.blueprints import STAGES
from backend.app.services.backups import restore_backup
from backend.app.services.blueprint_runtime import execute_blueprint


class BlueprintApiTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(main, "DATABASE", root / "tests.sqlite3"))
        stack.enter_context(patch("backend.app.core.secrets.LOCAL_ENV_FILE", root / "test-env"))
        stack.enter_context(patch.dict(os.environ, {
            "OPENAI_API_KEY": "", "OPENAI_BASE_URL": "", "OPENAI_MODEL": "", "OPENAI_API_FORMAT": "",
        }))
        self.secret = stack.enter_context(patch.object(main.SECRET_STORE, "get_for_reference", return_value="local-test-only"))
        self.model = stack.enter_context(patch.object(main, "generate_text", return_value="阶段输出"))
        self.scheduled = stack.enter_context(patch.object(main, "execute_blueprint"))
        for transport, method in ((httpx.HTTPTransport, "handle_request"), (httpx.AsyncHTTPTransport, "handle_async_request")):
            guard = stack.enter_context(patch.object(transport, method, side_effect=AssertionError("禁止外部请求")))
            stack.callback(guard.assert_not_called)
        self.client = stack.enter_context(TestClient(main.app))
        self.novel = self.post("/api/novels", {"title": "雾港"}, 201)["id"]
        self.other = self.post("/api/novels", {"title": "群岛"}, 201)["id"]
        self.base = f"/api/novels/{self.novel}/blueprints"
        self.editor = self.profile(None)
        self.writer = self.profile(self.novel)
        self.input: dict[str, Any] = {
            "name": "海上的灯塔", "idea": "最后的灯塔看守人收到一封失踪者的信。",
            "synopsis": "码头调查", "world": "大雾中的港口", "characters": "阿水", "requirements": "第一人称",
            "profiles": {stage: self.editor if stage in ("concept", "review") else self.writer for stage in STAGES},
        }
        self.draft = self.post(self.base, self.input, 201)
        self.url = f"{self.base}/{self.draft['id']}"

    def post(self, path, payload, expected=200):
        response = self.client.post(path, json=payload)
        self.assertEqual(response.status_code, expected, response.text)
        return response.json()

    def profile(self, novel_id, **options):
        return self.post("/api/agent-studio/agents", {
            "novel_id": novel_id, "name": "主编" if novel_id is None else "架构师", "role": "planner",
            "system_prompt": "内部创作指令", **options,
        }, 201)["id"]

    def get(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def start(self, expected=202, **options):
        return self.post(self.url + "/generate", {
            "revision": self.get()["revision"], "confirm_run": True, **options,
        }, expected)

    def action(self, action, expected=200, **options):
        current = self.get()
        return self.post(self.url + "/actions", {
            "revision": current["revision"], "action": action,
            "run_id": (current["run"] or {}).get("id", "missing"), **options,
        }, expected)

    def edit(self, stage, content, decision="pending", expected=200):
        response = self.client.put(f"{self.url}/modules/{stage}", json={
            "revision": self.get()["revision"], "content": content, "decision": decision,
        })
        self.assertEqual(response.status_code, expected, response.text)
        return response.json()

    def publish(self, stages, expected=200, confirm=True):
        return self.post(self.url + "/publish", {
            "revision": self.get()["revision"], "stages": stages, "confirm_publish": confirm,
        }, expected)

    def execute(self):
        run_id = self.get()["run"]["id"]
        asyncio.run(execute_blueprint(run_id, main.unit_of_work, main.settings_data, main.SECRET_STORE, self.model))
        return self.get()

    def test_draft_scope_validation_and_explicit_authorization(self):
        self.assertEqual(self.client.get(self.base).json(), [self.draft])
        self.assertIsNone(self.draft["run"])
        self.assertIsNone(self.draft["published"])
        self.assertEqual(set(self.draft["modules"]), set(STAGES))
        self.assertEqual(self.client.get(self.url.replace(self.novel, self.other)).status_code, 404)
        self.assertEqual(self.client.get(self.base.replace(self.novel, self.other)).json(), [])
        invalid: dict[str, Any]
        for invalid in ({"name": " "}, {"idea": "\n"}, {"idea": "字" * 3001}, {"profiles": {}},
                        {"profiles": dict.fromkeys(STAGES, self.editor)}, {"published": {}}):
            with self.subTest(invalid=list(invalid)):
                self.post(self.base, self.input | invalid, 422)
        for profile, expected in ((self.profile(self.other), 404), (self.profile(None, enabled=False), 409)):
            self.post(self.base, self.input | {"profiles": self.input["profiles"] | {"plot": profile}}, expected)
        self.action("pause", 409)
        self.edit("invalid", "内容", expected=422)
        self.edit("review", "  ", expected=422)
        self.start(422, confirm_run=False)
        self.start(422, stage="unsupported")
        self.secret.return_value = ""
        self.start(409)
        self.assertEqual(self.get(), self.draft)
        self.scheduled.assert_not_called()

    def test_reassignment_requires_confirmation_complete_enabled_profiles_and_an_idle_draft(self):
        profiles = self.input["profiles"] | {"plot": self.editor}
        payload = {"revision": 1, "profiles": profiles, "confirm_update": True}
        path = self.url + "/profiles"
        change: dict[str, Any]
        for change in ({"confirm_update": False}, {"confirm_update": 1}, {"profiles": {}}, {"run": None},
                       {"profiles": dict.fromkeys(STAGES, self.editor)}, {"profiles": profiles | {"review": " "}},
                       {"revision": 2**63}, {"revision": True}, {"profiles": profiles | {"extra": self.editor}}):
            with self.subTest(fields=list(change)):
                self.assertEqual(self.client.put(path, json=payload | change).status_code, 422)
        self.assertEqual(self.client.put(path, json={"profiles": profiles, "revision": 1}).status_code, 422)
        self.assertEqual(self.client.put(path.replace(self.novel, self.other), json=payload).status_code, 404)
        for candidate, expected in ((self.profile(self.other), 404), (self.profile(None, enabled=False), 409)):
            response = self.client.put(path, json=payload | {"profiles": profiles | {"review": candidate}})
            self.assertEqual(response.status_code, expected)
        self.assertEqual(self.client.put(path, json=payload | {"profiles": self.draft["profiles"]}).status_code, 409)
        self.assertEqual(self.get(), self.draft)
        current = self.start()
        busy = payload | {"revision": current["revision"]}
        self.assertEqual(self.client.put(path, json=busy).status_code, 409)
        paused = self.action("pause")
        self.assertEqual(self.client.put(path, json=busy).status_code, 409)
        self.assertEqual(self.get(), paused)
        stopped = self.action("cancel")
        changed = self.client.put(path, json=busy)
        self.assertEqual(changed.status_code, 200)
        self.assertEqual(changed.json()["run"], stopped["run"])
        self.assertEqual(changed.json()["profiles"], profiles)
        self.model.assert_not_called()

    def test_only_one_concurrent_reassignment_wins_without_touching_publication_or_content(self):
        self.edit("world", "不可改的规则", "accepted")
        self.publish(["world"])
        before = self.edit("concept", "修订中的核心创意")
        self.assertTrue(before["modules"]["world"]["stale"])
        barrier = Barrier(2)

        def assign(stage):
            barrier.wait(timeout=5)
            return self.client.put(self.url + "/profiles", json={
                "revision": before["revision"], "confirm_update": True,
                "profiles": before["profiles"] | {stage: self.editor},
            })

        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(assign, ("plot", "characters")))
        self.assertCountEqual([response.status_code for response in responses], [200, 409])
        updated, = [response.json() for response in responses if response.is_success]
        self.assertEqual(self.get(), updated)
        self.assertNotEqual(updated["profiles"], before["profiles"])
        self.assertEqual(updated, before | {
            "revision": before["revision"] + 1, "updated_at": updated["updated_at"], "profiles": updated["profiles"],
        })
        with main.database() as connection:
            row, = connection.execute("SELECT target_id, details FROM audit_events WHERE action='blueprint.profiles_updated'")
            self.assertEqual(row[0], updated["id"])
            self.assertEqual(json.loads(row[1]), {"novel_id": self.novel, "revision": updated["revision"]})
        self.scheduled.assert_not_called()
        self.model.assert_not_called()

    def test_import_requires_new_assignments_and_preserves_independent_draft_and_publication(self):
        self.start(stage="world")
        self.execute()
        self.edit("world", "## 地点｜雾港\n老码头", "accepted")
        self.publish(["world"])
        source = self.edit("concept", "上游草稿变更")
        self.scheduled.reset_mock()
        self.secret.reset_mock()
        self.model.reset_mock()
        package = self.client.get(f"/api/novels/{self.novel}/backup").json()
        portable, = package["blueprints"]
        self.assertEqual(portable, {key: value for key, value in source.items() if key not in ("run", "profiles")})
        self.assertNotIn(self.writer, json.dumps(portable))
        self.assertEqual([profile["id"] for profile in package["agent_profiles"]], [self.writer])
        for excluded in (self.editor, source["run"]["id"], "内部创作指令", "local-test-only", "grants_json"):
            self.assertNotIn(excluded, json.dumps(package, ensure_ascii=False))
        preview = self.post("/api/backups/preview", package)
        self.assertEqual(preview["blueprints"], 1)
        self.assertNotIn("上游草稿变更", json.dumps(preview, ensure_ascii=False))
        restored = self.post("/api/backups/restore", package, 201)
        book = "/api/novels/" + restored["id"]
        copied, = self.client.get(book + "/blueprints").json()
        self.assertNotEqual(copied["id"], source["id"])
        path = book + "/blueprints/" + copied["id"]
        self.assertEqual(copied, source | {"id": copied["id"], "novel_id": restored["id"],
                                          "run": None, "profiles": dict.fromkeys(STAGES, "")})
        self.assertEqual(self.client.get(path + "/adoption").json()["items"][0]["name"], "雾港")
        generation = {"revision": copied["revision"], "confirm_run": True, "stage": "world"}
        self.post(path + "/generate", generation, 409)
        self.assertEqual(self.client.get(path).json(), copied)
        rebind = {"revision": copied["revision"], "profiles": self.input["profiles"], "confirm_update": True}
        self.assertEqual(self.client.put(path + "/profiles", json=rebind).status_code, 404)
        writer = self.profile(restored["id"])
        rebind["profiles"] = {stage: self.editor if stage == "review" else writer for stage in STAGES}
        response = self.client.put(path + "/profiles", json=rebind)
        self.assertEqual(response.status_code, 200, response.text)
        updated = response.json()
        self.assertEqual(updated["modules"], source["modules"])
        self.assertEqual(updated["published"], source["published"])
        self.assertEqual(updated["revision"], source["revision"] + 1)
        self.assertEqual(self.get(), source)
        self.scheduled.assert_not_called()
        self.secret.assert_not_called()
        self.model.assert_not_called()
        self.post(path + "/generate", generation, 409)
        started = self.post(path + "/generate", generation | {"revision": updated["revision"]}, 202)
        self.assertEqual(started["run"]["status"], "queued")
        self.assertNotEqual(started["run"]["id"], source["run"]["id"])
        self.scheduled.assert_called_once()

    def test_backup_rejects_forged_bindings_cross_book_collisions_and_rolls_back_the_entire_copy(self):
        path = f"/api/novels/{self.novel}/backup"
        package = self.client.get(path).json()
        original, = package["blueprints"]
        without = {key: value for key, value in package.items() if key != "blueprints"}
        def record_counts():
            with main.database() as connection:
                return tuple(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                             for table in ("novels", "chapters", "book_blueprints", "audit_events"))

        before = record_counts()
        variants = [without, package | {"version": 26}, package | {"blueprints": [original, original]}]
        for overrides in ({"id": package["chapters"][0]["id"]}, {"novel_id": self.other},
                          {"profiles": self.input["profiles"]}, {"grants_json": "{}"}, {"run": None},
                          {"published": {"revision": 2, "created_at": "today", "modules": {"world": "无效"}}}):
            variants.append(package | {"blueprints": [original | overrides]})
        for index, forged in enumerate(variants):
            with self.subTest(index=index):
                self.post("/api/backups/preview", forged, 422)
                self.post("/api/backups/restore", forged, 422)
        with main.database() as connection:
            connection.execute("CREATE TEMP TRIGGER abort_blueprint BEFORE INSERT ON book_blueprints "
                               "BEGIN SELECT RAISE(ABORT, 'stop'); END")
            with self.assertRaises(sqlite3.IntegrityError):
                restore_backup(connection, package)
            self.assertFalse(connection.execute("SELECT 1 FROM audit_events WHERE action='backup.restored'").fetchall())
        self.assertEqual(record_counts(), before)
        legacy = {key: value for key, value in without.items()
                  if key not in ("agent_profiles", "agent_teams", "agent_placeholders", "workflows")} | {"version": 26}
        self.assertEqual(self.post("/api/backups/preview", legacy)["blueprints"], 0)
        copy = self.post("/api/backups/restore", legacy, 201)
        self.assertEqual(self.client.get(f"/api/novels/{copy['id']}/blueprints").json(), [])
        with main.database() as connection:
            connection.execute("UPDATE book_blueprints SET modules_json='{}' WHERE id=?", (original["id"],))
        self.assertEqual(self.client.get(path).status_code, 409)

    def test_disallow_invalid_blueprint_text_before_it_can_break_export(self):
        self.post(self.base, self.input | {"world": "港\x00口"}, 422)
        self.edit("concept", "灯\x00塔", expected=422)
        self.model.return_value = "海\x00港"
        self.start(stage="concept")
        draft = self.execute()
        self.assertEqual(draft["run"]["status"], "failed")
        self.assertEqual(draft["modules"], self.draft["modules"])
        self.assertEqual(self.client.get(f"/api/novels/{self.novel}/backup").status_code, 200)

    def test_six_stage_draft_partial_publish_and_rejected_material_exclusion(self):
        with main.unit_of_work() as work:
            before = list(work.session.execute(select(Chapter.id, Chapter.content, Chapter.revision)))
            entities = list(work.session.execute(select(Entity.id, Entity.content)))
        self.model.side_effect = ["稿件·" + stage for stage in STAGES]
        queued = self.start()
        self.assertEqual(queued["run"]["status"], "queued")
        self.start(409)
        self.edit("concept", "占用中", expected=409)
        self.post(self.url + "/accept-all", {"revision": queued["revision"]}, 409)
        draft = self.execute()
        self.assertEqual(draft["run"]["status"], "completed")
        self.assertEqual(self.model.await_count, 6)
        for index, stage in enumerate(STAGES):
            self.assertEqual(draft["modules"][stage], {"content": "稿件·" + stage, "stale": False, "decision": "pending"})
            prompt = self.model.await_args_list[index].args[3]
            self.assertIn(self.input["requirements"], prompt)
            self.assertIn("阶段：" + stage, prompt)
            self.assertNotIn("稿件·" + stage, prompt)
            for previous in STAGES[:index]:
                self.assertIn("稿件·" + previous, prompt)
        self.assertIsNone(draft["published"])
        self.publish(["world"], 409)
        self.post(self.url + "/accept-all", {"revision": draft["revision"]})
        self.publish(["world", "world"], 422)
        self.publish(["world"], 422, confirm=False)
        saved = self.publish(["concept", "world"])["published"]
        self.assertEqual(saved["modules"], {"concept": "稿件·concept", "world": "稿件·world"})
        rejected = self.edit("world", "已否决的旧规则", "rejected")
        self.assertTrue(rejected["modules"]["characters"]["stale"])
        self.assertEqual(rejected["modules"]["review"]["decision"], "pending")
        self.post(self.url + "/accept-all", {"revision": rejected["revision"]}, 409)
        self.assertEqual(self.get()["modules"]["world"]["decision"], "rejected")
        self.publish(["world"], 409)
        self.publish(["plot"], 409)
        self.model.side_effect = ["新剧情"]
        self.start(stage="plot")
        latest = self.execute()
        self.assertEqual(latest["published"], saved)
        self.assertEqual(latest["modules"]["plot"]["content"], "新剧情")
        self.assertNotIn("已否决的旧规则", self.model.await_args_list[-1].args[3])
        self.assertNotIn("稿件·characters", self.model.await_args_list[-1].args[3])
        self.assertEqual(self.model.await_count, 7)
        with main.unit_of_work() as work:
            self.assertEqual(list(work.session.execute(select(Chapter.id, Chapter.content, Chapter.revision))), before)
            self.assertEqual(list(work.session.execute(select(Entity.id, Entity.content))), entities)
            self.assertNotIn("local-test-only", "".join(work.session.scalars(select(BookBlueprintRun.grants_json))))
        events = self.client.get("/api/audit-events", params={"novel_id": self.novel}).json()
        targets = {event["target_type"] for event in events}
        self.assertTrue({"book_blueprint", "book_blueprint_run"}.issubset(targets))
        self.assertNotIn("稿件·", json.dumps(events, ensure_ascii=False))
        self.assertFalse(any(event["target_type"].startswith("book_blueprint") for event in
                             self.client.get("/api/audit-events", params={"novel_id": self.other}).json()))

    def test_upstream_edits_do_not_reverse_rejections_or_repeat_acceptance(self):
        self.edit("characters", "旧人物", "rejected")
        updated = self.edit("world", "新增设定")
        self.assertEqual(updated["modules"]["characters"]["decision"], "rejected")
        accepted = self.post(self.url + "/accept-all", {"revision": updated["revision"]})
        self.post(self.url + "/accept-all", {"revision": accepted["revision"]}, 409)
        self.assertEqual(self.get(), accepted)
        self.publish(["characters"], 409)

    def test_concurrent_save_and_stale_run_actions(self):
        barrier = Barrier(2)

        def edit(content):
            barrier.wait(timeout=5)
            return self.client.put(self.url + "/modules/concept", json={
                "revision": 1, "content": content, "decision": "accepted",
            }).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(pool.map(edit, ["甲", "乙"]), [200, 409])
        self.assertEqual(self.get()["revision"], 2)
        self.start(409, revision=1)
        first = self.start()
        self.action("cancel")
        second = self.start()
        self.action("cancel", 409, run_id=first["run"]["id"])
        self.assertEqual(self.get()["run"], second["run"])
        self.action("pause")
        self.execute()
        self.model.assert_not_called()
        self.action("cancel")

    def test_pause_checkpoint_resume_and_no_duplicate_worker(self):
        self.start()

        async def generate(*args):
            if self.model.await_count == 2:
                await asyncio.to_thread(self.action, "pause")
            return f"阶段 {self.model.await_count}"

        self.model.side_effect = generate
        paused = self.execute()
        self.assertEqual(paused["run"]["status"], "paused")
        self.assertFalse(paused["run"]["in_flight"])
        self.assertEqual(paused["run"]["stage"], "characters")
        self.assertEqual(paused["modules"]["world"]["content"], "阶段 2")
        self.edit("world", "不允许", expected=409)
        main.initialize()
        self.assertEqual(self.get()["run"]["status"], "paused")
        self.action("resume")
        self.assertEqual(self.execute()["run"]["status"], "completed")
        self.execute()
        self.assertEqual(self.model.await_count, 6)

    def test_cancel_during_call_discards_late_output_and_live_resume_keeps_worker(self):
        self.start(stage="world")

        async def generate(*args):
            await asyncio.to_thread(self.action, "pause")
            await asyncio.to_thread(self.action, "resume")
            await asyncio.to_thread(self.action, "cancel")
            return "已取消的结果"

        self.model.side_effect = generate
        result = self.execute()
        self.assertEqual(result["run"]["status"], "cancelled")
        self.assertEqual(result["modules"]["world"]["content"], "")
        self.assertEqual(self.scheduled.call_count, 1)

    def test_in_progress_restart_requires_confirmation_and_revokes_previous_worker(self):
        self.start()

        async def generate(*args):
            if self.model.await_count == 2:
                main.initialize()
            return f"文稿 {self.model.await_count}"

        self.model.side_effect = generate
        interrupted = self.execute()
        self.assertEqual(interrupted["run"]["status"], "interrupted")
        self.assertEqual(interrupted["run"]["stage"], "world")
        self.assertEqual(interrupted["modules"]["world"]["content"], "")
        self.action("resume", 422)
        self.action("resume", confirm_retry=True)
        result = self.execute()
        self.assertEqual(self.model.await_count, 7)
        self.assertEqual(result["modules"]["concept"]["content"], "文稿 1")
        self.assertEqual(result["modules"]["world"]["content"], "文稿 3")

    def test_retry_resumes_failed_stage_and_rejects_later_edits(self):
        self.start()
        self.model.side_effect = ["创意完成", RuntimeError("不得进入响应的错误"), *["修订"] * 5]
        failed = self.execute()
        self.assertEqual(failed["run"]["status"], "failed")
        self.assertNotIn("不得进入响应的错误", str(failed))
        self.action("retry", 422)
        self.action("retry", confirm_retry=True)
        self.assertEqual(self.execute()["modules"]["concept"]["content"], "创意完成")
        self.assertEqual(self.model.await_count, 7)
        self.start(stage="review")
        self.model.side_effect = ["  "]
        self.assertEqual(self.execute()["run"]["status"], "failed")
        self.edit("review", "作者批注")
        self.action("retry", 409, confirm_retry=True)

    def test_permissions_rechecked_after_model_and_before_recovery(self):
        self.start(stage="world")

        async def revoke(*args):
            with main.unit_of_work() as work:
                work.session.get(AgentProfile, self.writer).enabled = False
            return "不可写入"

        self.model.side_effect = revoke
        result = self.execute()
        self.assertEqual(result["run"]["status"], "failed")
        self.assertFalse(result["modules"]["world"]["content"])
        self.action("retry", 409, confirm_retry=True)
        with main.unit_of_work() as work:
            writer = work.session.get(AgentProfile, self.writer)
            writer.enabled = True
            writer.revision += 1
        self.action("retry", 409, confirm_retry=True)
        self.start()
        self.action("pause")
        with patch.dict(os.environ, {"OPENAI_MODEL": "changed-model"}):
            self.action("resume", 409)
        self.action("cancel")

    def test_provider_scope_and_context_budget(self):
        provider = self.post("/api/agent-studio/providers", {
            "name": "阶段模型", "model": "stage-model", "base_url": "https://example.invalid/v1",
        }, 201)
        author = self.profile(self.novel, provider_id=provider["id"], model_params={"max_output_tokens": 832})
        other = self.post(self.base, self.input | {"profiles": self.input["profiles"] | {"world": author}}, 201)
        self.url = f"{self.base}/{other['id']}"
        self.secret.side_effect = lambda reference: "named-test" if reference.startswith("agent-provider-") else "default-test"
        self.start(stage="world")
        self.assertEqual(self.execute()["run"]["status"], "completed")
        self.assertEqual(self.model.await_args_list[-1].args[1]["model"], "stage-model")
        self.assertEqual(self.model.await_args_list[-1].args[1]["api_key"], "named-test")
        self.assertEqual(self.model.await_args_list[-1].args[4], 832)
        self.edit("concept", "字" * 18000)
        self.start(stage="world")
        self.assertIn("上下文预算", self.execute()["run"]["error"])
        self.assertEqual(self.model.await_count, 1)
