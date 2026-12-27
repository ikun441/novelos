import asyncio
import json
import os
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from backend import main


AGENTS = "/api/agent-studio/agents"
REQUIRED = {"read_branches", "read_chapters", "read_characters", "read_character_psychology", "read_story_graph"}
PROFILE = {"name": "分支审读员", "role": "planner", "system_prompt": "内部审读提示"}


def change(kind, record, draft):
    return {"kind": kind, "target_id": record["id"], "draft": draft}


def branch_title(branch):
    return f"{branch['name']} · r{branch['revision']}"


class BranchReportTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(main, "DATABASE", root / "branch-reports.sqlite3"))
        stack.enter_context(patch.object(main, "WORKERS", set()))
        stack.enter_context(patch.object(main, "REPORT_WORKERS", {}))
        stack.enter_context(patch("backend.app.core.secrets.LOCAL_ENV_FILE", root / "unused"))
        stack.enter_context(patch.dict(os.environ, {
            "OPENAI_API_KEY": "", "OPENAI_BASE_URL": "https://example.invalid/v1",
            "OPENAI_MODEL": "fixture", "OPENAI_API_FORMAT": "responses",
        }))
        stack.enter_context(patch.object(main.SECRET_STORE, "get_for_reference", return_value="fixture-only-key"))
        for owner, method in (
            (main.SECRET_STORE, "set_for_reference"), (main.SECRET_STORE, "delete_for_reference"),
            (httpx.HTTPTransport, "handle_request"), (httpx.AsyncHTTPTransport, "handle_async_request"),
        ):
            guard = stack.enter_context(patch.object(owner, method, side_effect=AssertionError("禁止外部访问")))
            stack.callback(guard.assert_not_called)
        self.model = stack.enter_context(patch.object(main, "generate_text", return_value="第一份审读建议"))
        self.worker = main.execute_report
        self.scheduled = stack.enter_context(patch.object(main, "execute_report"))
        self.client = stack.enter_context(TestClient(main.app))
        self.novel = self.request("POST", "/api/novels", 201, json={"title": "潮线", "description": "正式项目简介"})["id"]
        self.book = f"/api/novels/{self.novel}"
        self.reports = self.book + "/reports"
        self.chapter = self.request("POST", self.book + "/chapters", 201, json={"title": "登船", "content": "章节基线"})
        self.person = self.request("POST", self.book + "/entities", 201, json={
            "name": "陆遥", "kind": "角色", "content": "人物正式小传",
            "character_profile": {"ending": "命运基线", "secret": "私密航海日记"},
            "relationships": [{"target_type": "chapter", "target_id": self.chapter["id"], "evidence": "未选人物关系"}],
        })
        self.start, self.end, outside = [self.request("POST", self.book + "/plot-nodes", 201, json={
            "title": title, "summary": title + "基线",
        }) for title in ("启航", "靠岸", "未选暗礁")]
        self.edge = self.edge_between(self.start, self.end, "快照内潮水上涨")
        self.edge_between(self.end, outside, "未选下游条件")
        self.changes = [
            change("chapter", self.chapter, "  实验章🌊\n灯船逆流。  "),
            change("character", self.person, "实验命运：留在岛上"),
            change("plot_node", self.start, "实验起点：折返"),
            change("plot_node", self.end, "实验终点：救援"),
        ]
        self.branch = self.create_branch(self.book, "逆潮", self.changes)
        self.branch_url = self.book + "/branches/" + self.branch["id"]
        self.profile = self.agent()
        self.draft = {
            "scope": "branch", "target_id": self.branch["id"], "profile_id": self.profile["id"], "focus": "结局是否可信？",
        }

    def request(self, method, url, expected=200, **options):
        response = self.client.request(method, url, **options)
        if response.status_code != expected:
            self.fail(f"{method} {url}: expected {expected}, got {response.status_code}: {response.text[:400]}")
        if expected != 204:
            return response.json()

    def agent(self, capabilities=REQUIRED, **options):
        return self.request("POST", AGENTS, 201, json={
            **PROFILE, "novel_id": self.novel, "capabilities": sorted(capabilities), **options,
        })

    def edge_between(self, source, target, condition):
        return self.request("POST", self.book + "/plot-edges", 201, json={
            "source": source["id"], "target": target["id"], "kind": "条件", "condition": condition,
        })

    def create_branch(self, book, name, changes):
        targets = [{"kind": row["kind"], "target_id": row["target_id"]} for row in changes]
        branch = self.request("POST", book + "/branches", 201, json={
            "name": name, "targets": targets, "include_descendants": False,
        })
        return self.request("PUT", book + "/branches/" + branch["id"], json={
            "revision": branch["revision"], "changes": changes,
        })

    def other_book(self):
        novel = self.request("POST", "/api/novels", 201, json={"title": "异书"})["id"]
        book = f"/api/novels/{novel}"
        chapter = self.request("POST", book + "/chapters", 201, json={"title": "异书章节", "content": "异书正式稿"})
        return self.create_branch(book, "异书分支", [change("chapter", chapter, "异书实验稿")])

    def edit_branch(self, draft):
        self.branch = self.request("PUT", self.branch_url, json={
            "revision": self.branch["revision"], "changes": [change("chapter", self.chapter, draft)],
        })

    def edit_official(self, text):
        self.chapter = self.request("PATCH", "/api/chapters/" + self.chapter["id"], json={
            "revision": self.chapter["revision"], "title": "正式章新标题", "content": text, "status": "已完成",
        })

    def preview(self, draft=None, expected=200):
        return self.request("POST", self.reports + "/preview", expected, json=draft or self.draft)

    def queue(self, preview=None, draft=None):
        draft = draft or self.draft
        preview = preview or self.preview(draft)
        queued = self.request("POST", self.reports, 202, json=draft | {"expected_snapshot": preview["snapshot"]})
        self.assertEqual(queued["status"], "queued")
        self.assertEqual(queued["sources"], preview["sources"])
        return queued

    def detail(self, report):
        return self.request("GET", self.reports + "/" + report["id"])

    def execute(self, queued, during=None):
        scheduled = self.scheduled.call_args
        self.assertEqual(scheduled.args[0], queued["id"])
        observed = []

        async def respond(*args):
            status = self.detail(queued)["status"]
            during()
            observed.append(status)
            return self.model.return_value

        self.model.side_effect = respond if during else None
        asyncio.run(self.worker(*scheduled.args, **scheduled.kwargs))
        if during:
            self.assertEqual(observed, ["running"])
        return self.detail(queued)

    def assert_failed_without_output(self, result):
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["content"], "")
        self.assertNotIn(self.model.return_value, json.dumps(result, ensure_ascii=False))

    def test_options_distinguish_mixed_and_chapter_only_grants_without_changing_legacy_scope(self):
        single = self.create_branch(self.book, "独章", [change("chapter", self.chapter, "独章实验")])
        minimum = {"read_branches", "read_chapters"}
        reader = self.agent(minimum)
        legacy = self.agent({"read_chapters"})
        options = self.request("GET", self.reports + "/options")
        self.assertEqual(options["novel_id"], self.novel)
        targets = [target for target in options["targets"] if target["scope"] == "branch"]
        self.assertCountEqual([target["target_id"] for target in targets], [single["id"], self.branch["id"]])
        for branch, required in ((single, minimum), (self.branch, REQUIRED)):
            target = next(row for row in targets if row["target_id"] == branch["id"])
            self.assertEqual(target["title"], branch_title(branch))
            self.assertCountEqual(target["required_capabilities"], required)
        self.assertIn({"scope": "chapter", "target_id": self.chapter["id"], "title": "登船"}, options["targets"])
        self.assertIn({"scope": "book", "target_id": None, "title": "全书"}, options["targets"])
        draft = self.draft | {"target_id": single["id"], "profile_id": reader["id"]}
        self.assertEqual([row["type"] for row in self.preview(draft)["sources"]], ["branch", "branch_chapter"])
        self.preview(draft | {"profile_id": legacy["id"]}, 403)
        chapter = self.preview({"scope": "chapter", "target_id": self.chapter["id"], "profile_id": legacy["id"]})
        self.assertEqual([row["type"] for row in chapter["sources"]], ["chapter"])
        self.model.assert_not_called()

    def test_missing_target_incomplete_grants_and_disabled_profile_never_queue(self):
        self.preview({"scope": "branch", "profile_id": self.profile["id"]}, 422)
        self.preview(self.draft | {"changes": [change("chapter", self.chapter, "客户端未保存稿")]}, 422)
        for target_id in (None, "", " "):
            self.preview(self.draft | {"target_id": target_id}, 422)
        valid = self.preview()["snapshot"]
        for missing in sorted(REQUIRED):
            with self.subTest(missing=missing):
                grants = REQUIRED - {missing}
                if missing == "read_characters":
                    grants.discard("read_character_psychology")
                draft = self.draft | {"profile_id": self.agent(grants)["id"]}
                self.preview(draft, 403)
                self.request("POST", self.reports, 403, json=draft | {"expected_snapshot": valid})
        disabled = self.agent(enabled=False)
        profiles = self.request("GET", self.reports + "/options")["profiles"]
        self.assertNotIn(disabled["id"], [row["id"] for row in profiles])
        draft = self.draft | {"profile_id": disabled["id"]}
        self.preview(draft, 409)
        self.request("POST", self.reports, 409, json=draft | {"expected_snapshot": valid})
        self.assertEqual(self.request("GET", self.reports)["total"], 0)
        self.scheduled.assert_not_called()
        self.model.assert_not_called()

    def test_foreign_branch_profile_and_report_are_not_addressable(self):
        foreign = self.other_book()
        profile = self.agent(novel_id=foreign["novel_id"])
        options = self.request("GET", self.reports + "/options")
        self.assertNotIn(foreign["id"], [row["target_id"] for row in options["targets"]])
        self.assertNotIn(profile["id"], [row["id"] for row in options["profiles"]])
        preview = self.preview()
        for payload in ({"target_id": foreign["id"]}, {"profile_id": profile["id"]}):
            draft = self.draft | payload
            self.preview(draft, 404)
            self.request("POST", self.reports, 404, json=draft | {"expected_snapshot": preview["snapshot"]})
        report = self.queue(preview)
        other = f"/api/novels/{foreign['novel_id']}/reports"
        self.assertEqual(self.request("GET", other, params={"scope": "branch"})["total"], 0)
        url = other + "/" + report["id"]
        self.request("GET", url, 404)
        self.request("POST", url + "/cancel", 404)
        self.request("POST", url + "/rerun", 404, json={
            "profile_id": profile["id"], "expected_snapshot": preview["snapshot"],
        })
        self.assertEqual(self.detail(report)["status"], "queued")
        self.model.assert_not_called()

    def test_only_snapshot_drafts_and_internal_edges_reach_model_and_output_is_read_only(self):
        self.other_book()
        self.create_branch(self.book, "旁支", [change("chapter", self.chapter, "同书旁支哨兵")])
        self.request("POST", self.book + "/entities", 201, json={"kind": "地点", "name": "浮标", "content": "正式世界观"})
        self.request("POST", self.book + "/research", 201, json={"title": "航图", "content": "外部研究资料"})
        self.edit_official("正式章新正文")
        self.request("PUT", "/api/entities/" + self.person["id"], json={
            "revision": self.person["revision"], "kind": "角色", "name": "正式人物新名", "content": "人物正式小传",
            "character_profile": {"ending": "正式人物新命运", "secret": "私密航海日记"},
        })
        self.request("PUT", "/api/plot-nodes/" + self.start["id"], json={
            "revision": self.start["revision"], "title": "正式新节点", "summary": "正式新梗概",
        })
        self.request("PUT", "/api/plot-edges/" + self.edge["id"], json={
            "revision": self.edge["revision"], "source": self.start["id"], "target": self.end["id"],
            "kind": "条件", "condition": "正式新条件",
        })
        profile = self.agent(REQUIRED | {"read_project", "read_relationships", "read_world"})
        draft = self.draft | {"profile_id": profile["id"]}
        paths = [self.book, self.branch_url, self.book + "/plot-graph",
                 self.book + "/proposals", self.book + "/decisions"]
        before = [self.request("GET", path) for path in paths]
        preview = self.preview(draft)
        revision = self.branch["revision"]
        sources = preview["sources"]
        self.assertEqual(sources[0], {
            "type": "branch", "id": self.branch["id"], "title": branch_title(self.branch), "revision": revision,
        })
        self.assertCountEqual(sources[1:], [
            *({"type": "branch_" + item["kind"], "id": item["target_id"], "title": item["title"], "revision": revision}
              for item in self.branch["items"]),
            {"type": "branch_plot_edge", "id": self.edge["id"], "title": "启航 → 靠岸", "revision": revision},
        ])
        self.model.return_value = json.dumps({
            "action": "merge", "branch_id": self.branch["id"], "revision": revision, "confirm_merge": True,
            "targets": [{"kind": "plot_node", "target_id": self.end["id"], "current_revision": self.end["revision"]}],
        })
        result = self.execute(self.queue(preview, draft))
        self.assertEqual(result["status"], "completed", result["error"])
        self.assertEqual(result["content"], self.model.return_value)
        self.assertEqual(result["sources"], sources)
        self.assertEqual(result["source_count"], len(sources))
        self.assertFalse(result["stale"])
        self.model.assert_awaited_once()
        system, prompt = self.model.await_args.args[2:4]
        inputs = json.loads(prompt)
        self.assertEqual(inputs["scope"], "branch")
        self.assertEqual(inputs["focus"], draft["focus"])
        materials = inputs["materials"]
        self.assertEqual([{key: row[key] for key in ("type", "id", "title")} for row in materials],
                         [{key: row[key] for key in ("type", "id", "title")} for row in sources])
        contents = {row["id"]: row["content"] for row in materials}
        for row in self.changes:
            self.assertEqual(contents[row["target_id"]], row["draft"])
        self.assertEqual(contents[self.edge["id"]], {
            "source": self.start["id"], "target": self.end["id"], "kind": "条件", "condition": self.edge["condition"],
        })
        sent = system + json.dumps(inputs, ensure_ascii=False)
        for forbidden in (
            "章节基线", "命运基线", "启航基线", "靠岸基线", "正式章新标题", "正式章新正文", "人物正式小传",
            "正式人物新名", "正式人物新命运", "私密航海日记", "未选人物关系", "正式新节点", "正式新梗概",
            "正式新条件", "未选暗礁", "未选下游条件", "正式项目简介", "正式世界观", "外部研究资料",
            "异书", "同书旁支哨兵", "fixture-only-key", '"base"', '"current"',
        ):
            self.assertNotIn(forbidden, sent)
        audit = self.request("GET", "/api/audit-events", params={"novel_id": self.novel})
        public = json.dumps([preview, audit], ensure_ascii=False)
        for forbidden in ("实验章", "实验命运", "实验起点", "实验终点", self.edge["condition"], "fixture-only-key"):
            self.assertNotIn(forbidden, public)
        self.assertEqual([self.request("GET", path) for path in paths], before)

    def test_official_changes_before_during_and_after_analysis_do_not_invalidate_snapshot(self):
        preview = self.preview()
        self.edit_official("正式提交前修订")
        self.assertEqual(self.preview()["snapshot"], preview["snapshot"])
        queued = self.queue(preview)
        self.request("DELETE", "/api/entities/" + self.person["id"], 204)
        result = self.execute(queued, lambda: self.edit_official("运行中正式修订"))
        self.assertEqual(result["status"], "completed", result["error"])
        self.assertIn("实验命运", self.model.await_args.args[3])
        self.assertNotIn("正式提交前修订", self.model.await_args.args[3])
        self.edit_official("存档后正式修订")
        self.assertEqual(self.preview()["snapshot"], preview["snapshot"])
        self.assertEqual(self.detail(result)["sources"], preview["sources"])
        self.assertFalse(self.detail(result)["stale"])

    def test_restored_text_still_invalidates_preview_and_queued_edit_prevents_model_call(self):
        old = self.preview()
        self.edit_branch("临时新稿")
        self.edit_branch(self.changes[0]["draft"])
        self.request("POST", self.reports, 409, json=self.draft | {"expected_snapshot": old["snapshot"]})
        self.scheduled.assert_not_called()
        current = self.preview()
        self.assertNotEqual(current["snapshot"], old["snapshot"])
        self.assertEqual(current["sources"][0]["revision"], self.branch["revision"])
        queued = self.queue(current)
        self.edit_branch("排队后新稿")
        result = self.execute(queued)
        self.assert_failed_without_output(result)
        self.assertTrue(result["stale"])
        self.model.assert_not_called()

    def test_running_edit_discards_late_output_without_replacing_new_draft(self):
        queued = self.queue()
        result = self.execute(queued, lambda: self.edit_branch("运行中作者另存"))
        self.assert_failed_without_output(result)
        self.assertTrue(result["stale"])
        self.assertEqual(result["sources"], queued["sources"])
        latest = self.request("GET", self.branch_url)
        self.assertIn("运行中作者另存", [item["draft"] for item in latest["items"]])
        self.model.assert_awaited_once()

    def test_revocation_or_disabling_during_generation_discards_output(self):
        for revoked in ("read_branches", "read_character_psychology", None):
            with self.subTest(revoked=revoked):
                profile = self.agent()
                draft = self.draft | {"profile_id": profile["id"]}
                if revoked is None:
                    self.edit_branch("断潮" * 16000)
                preview = self.preview(draft)
                if revoked is None:
                    self.assertGreater(preview["parts"], 1)
                queued = self.queue(preview, draft)
                url = f"{AGENTS}/{profile['id']}?novel_id={self.novel}"
                update = {
                    **PROFILE, "revision": profile["revision"], "enabled": revoked is not None,
                    "capabilities": sorted(REQUIRED - {revoked}),
                }
                result = self.execute(queued, lambda: self.request("PUT", url, json=update))
                self.assertEqual(self.request("GET", url)["revision"], profile["revision"] + 1)
                self.assert_failed_without_output(result)
                self.preview(draft, 403 if revoked else 409)
        self.assertEqual(self.model.await_count, 3)

    def test_rerun_requires_fresh_preview_and_keeps_comparable_history_by_branch(self):
        original = self.preview()
        first = self.execute(self.queue(original))
        self.assertEqual(first["status"], "completed", first["error"])
        self.assertIsNone(first["previous_id"])
        self.edit_branch("追踪版终章")
        self.assertTrue(self.detail(first)["stale"])
        url = self.reports + "/" + first["id"] + "/rerun"
        selection = {"profile_id": self.profile["id"]}
        self.request("POST", url, 422, json=selection)
        self.request("POST", url, 409, json=selection | {"expected_snapshot": original["snapshot"]})
        self.assertEqual(self.request("GET", self.reports)["total"], 1)
        latest = self.preview()
        self.assertNotEqual(latest["snapshot"], original["snapshot"])
        self.assertEqual(latest["sources"][0]["title"], branch_title(self.branch))
        self.assertEqual({row["revision"] for row in latest["sources"]}, {self.branch["revision"]})
        self.model.return_value = "第二份审读建议"
        queued = self.request("POST", url, 202, json=selection | {"expected_snapshot": latest["snapshot"]})
        newer = self.execute(queued)
        self.assertEqual(newer["status"], "completed", newer["error"])
        self.assertNotEqual(newer["id"], first["id"])
        self.assertEqual(newer["previous_id"], first["id"])
        self.assertEqual(newer["sources"], latest["sources"])
        self.assertEqual(newer["content"], self.model.return_value)
        self.assertFalse(newer["stale"])
        prompt = self.model.await_args.args[3]
        self.assertIn("追踪版终章", prompt)
        self.assertNotIn("实验章", prompt)
        self.assertNotIn(first["content"], prompt)
        self.assertEqual(self.detail(first), first | {"stale": True})
        sibling = self.create_branch(self.book, "旁支", [change("chapter", self.chapter, "旁支实验")])
        unrelated = self.execute(self.queue(draft=self.draft | {"target_id": sibling["id"]}))
        self.assertEqual(unrelated["status"], "completed", unrelated["error"])
        for offset, expected in enumerate((newer, first)):
            page = self.request("GET", self.reports, params={
                "scope": "branch", "target_id": self.branch["id"], "limit": 1, "offset": offset,
            })
            self.assertEqual(page["total"], 2)
            self.assertEqual([row["id"] for row in page["items"]], [expected["id"]])
            summary = page["items"][0]
            self.assertEqual((summary["scope"], summary["target_id"]), ("branch", self.branch["id"]))
            self.assertEqual(summary["title"], expected["sources"][0]["title"])
            self.assertEqual(summary["previous_id"], expected["previous_id"])
            self.assertNotIn("content", summary)
            self.assertNotIn("sources", summary)


if __name__ == "__main__":
    unittest.main()
