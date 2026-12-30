import json
import os
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend import main
from backend.app.models import AuditEvent, StoryEvent
from backend.app.services.backups import build_archive
from backend.app.services.timeline_lifecycle import _character_conflicts


class LifecycleRulesTests(unittest.TestCase):
    def event(self, title, order):
        return StoryEvent(id=title, title=title, world_time_order=order)

    def test_negative_and_zero_world_orders_ignore_narrative_position(self):
        birth, middle, death = [self.event(title, order) for title, order in (("出生", -3), ("行动", 0), ("死亡", 7))]
        middle.narrative_order = 0
        middle.narrative_mode = "flashback"
        self.assertEqual(list(_character_conflicts("叶舟", {"birth": [birth], "death": [death], "participation": [middle]})), [])

    def test_known_bounds_report_exact_events_without_private_content(self):
        birth, death = self.event("出生", 0), self.event("死亡", 8)
        before, after = self.event("旧事", -1), self.event("后事", 9)
        issues = list(_character_conflicts("叶舟", {"birth": [birth], "death": [death], "participation": [before, after]}))
        self.assertEqual([item["code"] for item in issues], ["character_event_before_birth", "character_event_after_death"])
        self.assertEqual([item["event_ids"] for item in issues], [[birth.id, before.id], [death.id, after.id]])
        self.assertTrue(all(item["severity"] == "error" for item in issues))
        self.assertIn("世界顺序 0", issues[0]["evidence"][0])

    def test_death_before_birth_and_equal_life_orders_have_distinct_severity(self):
        for death_order, severity, code in ((-1, "error", "character_death_before_birth"), (0, "warning", "character_life_same_order")):
            with self.subTest(death_order=death_order):
                issues = list(_character_conflicts("叶舟", {"birth": [self.event("出生", 0)], "death": [self.event("死亡", death_order)]}))
                self.assertEqual([(item["severity"], item["code"]) for item in issues], [(severity, code)])

    def test_participation_on_either_boundary_requires_time_granularity_confirmation(self):
        for role, order in (("birth", -1), ("death", 0)):
            with self.subTest(role=role):
                issue, = _character_conflicts("叶舟", {role: [self.event("边界", order)], "participation": [self.event("行动", order)]})
                self.assertEqual((issue["severity"], issue["code"]), ("warning", "character_life_boundary_order"))

    def test_missing_orders_are_not_inferred_from_time_labels(self):
        event = self.event("出生", None)
        event.world_time = "昨天"
        event.narrative_order = 3
        issues = list(_character_conflicts("叶舟", {"birth": [event], "participation": [self.event("行动", None)]}))
        self.assertEqual([item["code"] for item in issues], ["character_life_time_missing", "character_participation_time_missing"])
        self.assertTrue(all(item["suggested_fields"] == ["world_time_order"] for item in issues))
        self.assertEqual(list(_character_conflicts("叶舟", {"participation": [self.event("独立行动", None)]})), [])

    def test_ambiguous_boundary_is_not_chosen_but_other_boundary_still_applies(self):
        for ambiguous, known, order, expected in (("birth", "death", 10, "character_event_after_death"), ("death", "birth", -10, "character_event_before_birth")):
            with self.subTest(ambiguous=ambiguous):
                issues = list(_character_conflicts("叶舟", {
                    ambiguous: [self.event("第一次", 0), self.event("第二次", None)],
                    known: [self.event("唯一", 5)], "participation": [self.event("行动", order)],
                }))
                self.assertEqual([item["code"] for item in issues], ["ambiguous_character_" + ambiguous, "character_life_time_missing", expected])


class TimelineLifecycleTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(main, "DATABASE", root / "life.sqlite3"))
        stack.enter_context(patch("backend.app.core.secrets.LOCAL_ENV_FILE", root / "unused"))
        stack.enter_context(patch.multiple(main, NOVELS=(), NOTES=()))
        stack.enter_context(patch.dict(os.environ, {key: "" for key in ("OPENAI_API_KEY", "OPENAI_BASE_URL", "OPENAI_MODEL", "OPENAI_API_FORMAT")}))
        stack.enter_context(patch.object(main.SECRET_STORE, "get", side_effect=AssertionError("不得访问密钥")))
        for transport, method in ((httpx.HTTPTransport, "handle_request"), (httpx.AsyncHTTPTransport, "handle_async_request")):
            guard = stack.enter_context(patch.object(transport, method, side_effect=AssertionError("不得调用外部模型")))
            stack.callback(guard.assert_not_called)
        self.client = stack.enter_context(TestClient(main.app))
        self.novel = self.post("/api/novels", {"title": "生命约束测试"})["id"]
        self.book = "/api/novels/" + self.novel
        self.hero = self.entity()

    def get(self, path):
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def post(self, path, data):
        response = self.client.post(path, json=data)
        self.assertIn(response.status_code, (200, 201), response.text)
        return response.json()

    def entity(self, kind="角色", book=None, name="叶舟"):
        return self.post((book or self.book) + "/entities", {"name": name, "kind": kind, "content": "人物私密档案"})["id"]

    def event(self, title, order, relation="参与人物", target=None, book=None, **values):
        return self.post((book or self.book) + "/story-events", {
            "title": title, "world_time_order": order, "narrative_order": 0, "author_time": "初稿",
            "references": [{"target_type": "entity", "target_id": target or self.hero, "relation": relation, "evidence": "作者私有证据"}], **values,
        })

    def report(self, book=None):
        return self.get((book or self.book) + "/timeline-conflicts")

    def life(self, book=None):
        return [item for item in self.report(book)["conflicts"] if item["code"].startswith(("character_", "ambiguous_character_"))]

    def test_explicit_same_book_character_relations_only(self):
        self.event("出生", 0, "出生人物")
        self.event("死亡", 9, "死亡人物")
        self.event("行动", 1, narrative_mode="flashback", narrative_time="开篇回忆")
        for relation in ("关联", "原有人物", "出生", "死亡", "参与人物备注"):
            self.event(relation, -5, relation)
        place = self.entity("地点")
        self.event("地点出生", 5, "出生人物", place)
        self.event("地点行动", -5, target=place)
        other = "/api/novels/" + self.post("/api/novels", {"title": "其他作品"})["id"]
        other_hero = self.entity(book=other)
        self.event("外书出生", 2, "出生人物", other_hero, other)
        self.event("外书行动", 1, target=other_hero, book=other)
        self.assertEqual(self.life(), [])
        self.assertEqual([item["code"] for item in self.life(other)], ["character_event_before_birth"])
        rejected = self.client.post(self.book + "/story-events", json={"title": "跨书", "references": [{"target_type": "entity", "target_id": other_hero, "relation": "出生人物"}]})
        self.assertEqual(rejected.status_code, 422)

    def test_report_is_readonly_and_links_local_chapters_and_timelines(self):
        birth = self.event("出生", 0, "出生人物")
        chapter = self.post(self.book + "/chapters", {"title": "旧事", "content": "正文原样保留"})["id"]
        action = self.event("回忆", -1, references=[
            {"target_type": "entity", "target_id": self.hero, "relation": "参与人物", "evidence": "作者私有证据"},
            {"target_type": "chapter", "target_id": chapter, "relation": "计划章节"},
        ])
        timeline = self.post(self.book + "/timelines", {"name": "生命线", "kind": "character", "scope_id": self.hero})
        self.client.put("/api/timelines/" + timeline["id"] + "/events", json={"revision": 1, "event_ids": [birth["id"], action["id"]]}).raise_for_status()
        before = self.get(self.book)
        with main.unit_of_work() as work:
            audit_before = list(work.session.scalars(select(AuditEvent.id)))
        report = self.report()
        issue, = self.life()
        self.assertEqual(issue["event_ids"], [birth["id"], action["id"]])
        self.assertEqual(issue["chapter_ids"], [chapter])
        self.assertEqual(issue["timeline_ids"], [timeline["id"]])
        serialized = json.dumps(report, ensure_ascii=False)
        self.assertNotIn("作者私有证据", serialized)
        self.assertNotIn("人物私密档案", serialized)
        self.assertEqual(self.get(self.book), before)
        with main.unit_of_work() as work:
            self.assertEqual(list(work.session.scalars(select(AuditEvent.id))), audit_before)
        self.assertEqual(self.client.get("/api/characters/" + self.hero + "/appearances").json(), [])

    def test_edit_and_delete_recompute_without_changing_other_content(self):
        birth = self.event("出生", 0, "出生人物")
        action = self.event("行动", -1)
        self.assertEqual(len(self.life()), 1)
        update = {key: action[key] for key in ("title", "description", "world_time", "world_time_order", "author_time", "narrative_time", "narrative_order", "narrative_mode", "revision")}
        update["references"] = [{key: row[key] for key in ("target_id", "target_type", "relation", "evidence")} for row in action["references"]]
        changed = self.client.put("/api/story-events/" + action["id"], json=update | {"world_time_order": 1}).raise_for_status().json()
        self.assertEqual(self.life(), [])
        self.assertEqual(self.client.put("/api/story-events/" + action["id"], json=update).status_code, 409)
        self.assertEqual(self.get("/api/story-events/" + action["id"]), changed)
        self.client.delete("/api/story-events/" + birth["id"], params={"revision": 1}).raise_for_status()
        self.assertEqual(self.life(), [])
        self.assertEqual(changed["references"], action["references"])

    def test_json_and_zip_restore_remap_ids_and_recompute_lifecycle(self):
        birth = self.event("出生", 0, "出生人物")
        action = self.event("行动", -1)
        package = self.get(self.book + "/backup")
        self.assertEqual(package["version"], 30)
        for options in ({"json": package}, {"content": build_archive(package), "headers": {"Content-Type": "application/zip"}}):
            with self.subTest(archive="content" in options):
                restored = self.client.post("/api/backups/restore", **options).raise_for_status().json()
                book = "/api/novels/" + restored["id"]
                issue, = self.life(book)
                self.assertEqual(issue["code"], "character_event_before_birth")
                self.assertTrue(set(issue["event_ids"]).isdisjoint({birth["id"], action["id"]}))
                restored_events = self.get(book + "/story-events")
                self.assertTrue(all(row["references"][0]["target_id"] != self.hero for row in restored_events))
                self.assertEqual([item["code"] for item in self.life()], [issue["code"]])

    def test_report_cap_preserves_late_errors_before_warnings_and_infos(self):
        def many_issues(*args):
            for index in range(2502):
                yield {"severity": "warning", "code": "ambiguous_character_birth", "message": str(index), "event_ids": []}
            yield {"severity": "error", "code": "character_event_after_death", "message": "末尾仍须保留", "event_ids": []}
        with patch("backend.app.repositories.timelines.lifecycle_conflicts", side_effect=many_issues):
            report = self.report()
        self.assertTrue(report["truncated"])
        self.assertEqual(len(report["conflicts"]), 2500)
        self.assertEqual(report["conflicts"][0]["code"], "character_event_after_death")
        self.assertEqual(report["summary"], {"errors": 1, "warnings": 2499, "infos": 0, "total": 2500})
        self.assertEqual([item["message"] for item in report["conflicts"][1:4]], ["0", "1", "2"])
