import asyncio
import json
import unittest
from unittest.mock import patch

from backend import main, test_maps as fixture
from backend.app.models import ChapterVersion, Run
from backend.app.services.agent_runtime import execute_run


NOVEL = "novel-moon"
BASE = f"/api/novels/{NOVEL}"
READ = "read_versions"


class AgentVersionAccessTests(unittest.TestCase):
    def setUp(self):
        database = fixture.WorldMapApiTests()
        self.addCleanup(database.doCleanups)
        database.setUp()
        self.client = database.client
        self.workspace = self.enterContext(patch.object(main.SECRET_STORE, "get", return_value="offline-test-only"))
        self.schedule = self.enterContext(patch.object(main, "schedule_run"))
        self.chapter = self.request("POST", BASE + "/chapters", 201, json={"title": "灯塔旧章", "content": "初稿暗号"})
        self.chapter_path = "/api/chapters/" + self.chapter["id"]
        for number, title, content in ((1, "灯塔次稿", "未选旧稿暗号"), (2, "灯塔现章", "现稿暗号")):
            self.request("PATCH", self.chapter_path, json={"revision": number, "title": title, "content": content,
                         "status": "草稿", "summary": "内部说明不发送"})
        current, second, first = self.request("GET", self.chapter_path + "/history")
        self.current = self.reference(current)
        self.second = self.reference(second)
        self.old = self.reference(first)
        self.context = {"chapter_versions": [self.old]}
        self.options = BASE + "/chapters/" + self.chapter["id"] + "/version-options"

    @staticmethod
    def reference(value):
        return {key: value[key] for key in ("id", "chapter_id", "revision")}

    def request(self, method, path, expected=200, **options):
        response = self.client.request(method, path, **options)
        self.assertEqual(response.status_code, expected, response.text)
        return response.json() if response.content else None

    def profile(self, name, *grants):
        return self.request("POST", "/api/agent-studio/agents", 201, json={
            "novel_id": NOVEL, "name": name, "role": "writer", "system_prompt": "比较作者所选版本。",
            "capabilities": list(grants),
        })

    def preview(self, context=None, expected=200):
        return self.request("POST", BASE + "/context-preview", expected, json=self.context if context is None else context)["preview"]

    def payload(self, *profiles, context=None):
        context = self.context if context is None else context
        preview = self.preview(context)
        roles = ["planner", "world", "writer", "editor"][:len(profiles)]
        body = {"novel_id": NOVEL, "context": context, "prompt": "检查灯塔章节", "roles": roles,
                "agent_profile_ids": {role: item["id"] for role, item in zip(roles, profiles) if item}}
        if "version_snapshot" in preview:
            body["expected_version_snapshot"] = preview["version_snapshot"]
            body["expected_version_recipients"] = {item["id"]: item["revision"] for item in profiles
                                                   if item and READ in item["capabilities"]} or {"none": 1}
        return body

    def submit(self, body, expected=201):
        return self.request("POST", "/api/runs", expected, json=body)

    def resume(self, run, expected):
        return self.request("POST", f"/api/runs/{run['id']}/resume", expected,
                            json={"novel_id": NOVEL, "confirm_retry": True})

    def execute(self, run, expected="completed", on_call=None):
        calls = []

        async def generate(_client, _settings, system, prompt, *_args):
            calls.append((system, json.loads(prompt.split("参考材料：", 1)[1])))
            if on_call:
                on_call()
            return "历史专属结论" if "chapter_version" in system else "普通结论"

        asyncio.run(execute_run(run["id"], main.unit_of_work, main.settings_data, main.ROLES,
                                main.local_analysis, generate, secret_store=main.SECRET_STORE))
        result = self.request("GET", f"/api/runs/{run['id']}")
        self.assertEqual(result["status"], expected, result)
        return calls, result

    def test_catalog_is_scoped_paginated_and_only_exposes_metadata(self):
        first = self.request("GET", self.options + "?limit=1")
        second = self.request("GET", self.options + "?offset=1&limit=1")
        self.assertEqual((first["total"], second["total"], second["offset"]), (2, 2, 1))
        self.assertEqual([self.reference(row) for row in first["items"] + second["items"]], [self.second, self.old])
        self.assertEqual(set(first["items"][0]), {"id", "chapter_id", "title", "revision", "created_at"})
        self.request("GET", self.options.replace(NOVEL, "other"), 404)
        self.request("GET", self.options + "?limit=51", 422)
        self.request("GET", self.options + "?offset=-1", 422)

    def test_forged_current_duplicate_and_foreign_sources_fail_closed(self):
        foreign = self.request("POST", "/api/novels", 201, json={"title": "另一部作品"})
        for selection in ([self.old, self.old], [self.current], [self.old | {"revision": "1"}],
                          [self.old | {"chapter_id": "unknown"}], [self.old | {"content": "注入"}],
                          [self.old | {"revision": 2}], [self.old] * 9):
            self.request("POST", BASE + "/context-preview", 422, json={"chapter_versions": selection})
        self.request("POST", f"/api/novels/{foreign['id']}/context-preview", 422, json=self.context)
        self.request("POST", BASE + "/context-preview?character_id=character", 422, json=self.context)
        self.schedule.assert_not_called()

    def test_only_authorized_agents_receive_old_body_and_derived_outputs(self):
        preview = self.preview()
        self.assertEqual([item["type"] for item in preview["selected"]], ["project", "chapter_version"])
        self.assertIsNone(preview["selection"]["anchor_chapter_id"])
        self.assertNotIn("初稿暗号", str(preview))
        historic = self.profile("历史取材员", READ)
        current = self.profile("现稿取材员", "read_chapters")
        run = self.submit(self.payload(historic, current, None, historic))
        self.assertNotIn("初稿暗号", str(run))
        self.assertNotIn("_version_recipients", run)
        (first, second, builtin, last), _ = self.execute(run)
        self.assertEqual(first[1]["selected_sources"], [{"type": "chapter_version", "content": {
            "title": "灯塔旧章", "revision": 1, "content": "初稿暗号",
        }}])
        self.assertIn("历史专属结论", str(last[1]["previous_agents"]))
        for ignored in (second, builtin):
            self.assertNotIn("chapter_version", str(ignored))
            self.assertNotIn("历史专属结论", str(ignored))
        for absent in ("现稿暗号", "未选旧稿暗号", "内部说明不发送", self.old["id"], self.chapter["id"]):
            self.assertNotIn(absent, str(first))

    def test_full_book_never_attaches_unselected_history_and_rejects_no_consent(self):
        reader = self.profile("历史取材员", READ)
        other = self.profile("现稿取材员", "read_chapters")
        self.submit(self.payload(other), 403)
        body = self.payload(reader)
        self.submit(body | {"expected_version_snapshot": "e" * 64}, 409)
        self.submit(body | {"expected_version_recipients": {reader["id"]: reader["revision"] + 1}}, 409)
        self.submit({key: item for key, item in body.items() if key != "expected_version_recipients"}, 422)
        self.workspace.return_value = ""
        self.submit(body, 400)
        self.workspace.return_value = "offline-test-only"
        self.schedule.assert_not_called()
        run = self.submit(self.payload(reader, context={"mode": "full_book"}))
        calls, _ = self.execute(run)
        self.assertEqual(calls[0][1]["selected_sources"], [])

    def test_archive_unlinks_old_only_context_and_prevents_resume(self):
        run = self.submit(self.payload(self.profile("历史取材员", READ)))
        with main.unit_of_work() as work:
            self.assertIsNotNone(work.session.get(Run, run["id"]))
            work.runs.interrupt(run["id"])
        impact = self.request("GET", self.chapter_path + "/deletion-impact")
        self.assertIn(run["id"], str(impact))
        self.request("DELETE", self.chapter_path, 204, params={
            "revision": 3, "structure_revision": impact["structure_revision"], "impact_token": impact["impact_token"],
            "confirmed": "true",
        })
        self.request("GET", self.options, 404)
        self.resume(run, 409)
        with main.unit_of_work() as work:
            record = work.session.get(Run, run["id"])
            self.assertNotIn("初稿暗号", record.context_json)
            self.assertNotIn(self.old["id"], record.context_json)

    def test_history_change_during_generation_discards_result(self):
        reader = self.profile("历史取材员", READ)
        run = self.submit(self.payload(reader, reader))

        def change():
            with main.unit_of_work() as work:
                work.session.get(ChapterVersion, self.old["id"]).content = "不能再采用的修订"

        calls, result = self.execute(run, "failed", change)
        self.assertEqual(len(calls), 1)
        self.assertFalse(result["tasks"][0]["output"])

    def test_stale_old_body_is_rejected_before_enqueue_or_resumed_dispatch(self):
        body = self.payload(self.profile("历史取材员", READ))
        run = self.submit(body)
        with main.unit_of_work() as work:
            work.runs.interrupt(run["id"])
            work.session.get(ChapterVersion, self.old["id"]).content = "修订已变更"
        self.resume(run, 409)
        self.submit(body, 409)
        self.schedule.assert_called_once()
