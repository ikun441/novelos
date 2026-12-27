import os
import tempfile
import unittest
from contextlib import ExitStack
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from backend import main
from backend.app.models import AuditEvent, ChapterVersion, WritingLog
from backend.app.repositories.insights import narrative_counts, novel_insights


class InsightsTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(main, "DATABASE", root / "insights.sqlite3"))
        stack.enter_context(patch("backend.app.core.secrets.LOCAL_ENV_FILE", root / "test-env"))
        stack.enter_context(patch.dict(os.environ, {"OPENAI_API_KEY": ""}))
        self.client = stack.enter_context(TestClient(main.app))
        self.novel = self.post("/api/novels", {"title": "写作分析", "target": 500})
        self.chapter_id = self.novel["last_chapter_id"]
        self.base = "/api/novels/" + self.novel["id"]
        self.url = self.base + "/insights"

    def post(self, url, data):
        response = self.client.post(url, json=data)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def save(self, revision, content, chapter_id=None, status="写作中"):
        response = self.client.patch("/api/chapters/" + (chapter_id or self.chapter_id), json={
            "revision": revision, "title": "码头", "content": content, "status": status,
        })
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def read(self, **params):
        response = self.client.get(self.url, params=params)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_empty_novel_windows_and_validation(self):
        for days in (7, 30, 90):
            data = self.read(days=days, utc_offset=-720)
            self.assertEqual((data["novel_id"], data["days"], data["utc_offset"]), (self.novel["id"], days, -720))
            self.assertEqual(len(data["writing"]["daily"]), days)
            self.assertEqual(data["writing"]["daily"][-1]["day"], data["as_of"][:10])
            self.assertEqual(data["writing"]["active_days"], 0)
            self.assertEqual(data["writing"]["target_words"], 500)
            self.assertEqual(data["characters"], [])
            self.assertEqual(data["plot"]["node_count"], 0)
            self.assertEqual(data["chapters"][0]["words"], 0)
            self.assertEqual(set(data["methods"]), {"writing", "characters", "plot", "narrative"})
        for params in ({"days": 8}, {"days": 0}, {"days": "x"}, {"utc_offset": -721}, {"utc_offset": 841}):
            self.assertEqual(self.client.get(self.url, params=params).status_code, 422)
        self.assertEqual(self.client.get("/api/novels/missing/insights").status_code, 404)

    def test_writing_is_scoped_read_only_and_never_returns_manuscripts(self):
        other = self.post("/api/novels", {"title": "另一本"})
        self.save(1, "不应出现在这里" * 100, other["last_chapter_id"])
        self.save(1, "窗外下雨")
        self.save(2, "窗外")
        self.save(3, "窗外 a long-term story", status="已完成")
        self.post(self.base + "/chapters", {"title": "旧稿", "content": "初版不计新增", "source": "import"})
        with main.unit_of_work() as work:
            before = list(work.session.scalars(select(AuditEvent.id).order_by(AuditEvent.id)))
            self.assertGreater(sum(work.session.scalars(select(WritingLog.count))), 100)
        with patch.object(main.SECRET_STORE, "get", side_effect=AssertionError("统计不需要模型配置")):
            data = self.read()
        result = data["writing"]
        self.assertEqual((result["total_words"], result["added_words"], result["active_days"]), (11, 7, 1))
        self.assertEqual((result["completed_chapters"], result["chapter_count"]), (1, 2))
        self.assertEqual(result["previous_words"], 0)
        self.assertEqual(data["chapters"][0]["revision"], 4)
        self.assertNotIn("窗外", str(data))
        self.assertNotIn(other["id"], str(data))
        with main.unit_of_work() as work:
            self.assertEqual(list(work.session.scalars(select(AuditEvent.id).order_by(AuditEvent.id))), before)

    def test_equal_periods_local_midnight_and_unusable_history(self):
        for revision in range(1, 9):
            self.save(revision, "字" * revision)
        with main.unit_of_work() as work:
            versions = work.session.scalars(select(ChapterVersion).where(
                ChapterVersion.chapter_id == self.chapter_id, ChapterVersion.revision > 1,
            ).order_by(ChapterVersion.revision)).all()
            for version, stamp in zip(versions, [
                "2026-01-18T15:59:59Z", "2026-01-18T16:00:00Z", "2026-01-25T15:59:59Z",
                "2026-01-25T16:00:00Z", "2026-02-01T05:00:00+08:00", "2026-02-01T02:00:00Z",
                "2026-01-30T04:00:00Z", "invalid",
            ]):
                version.created_at = stamp
            work.session.flush()
            work.session.execute(delete(ChapterVersion).where(ChapterVersion.id == versions[5].id))
            result = novel_insights(work, self.novel["id"], 7, 480, datetime(2026, 2, 1, 0, tzinfo=timezone.utc))["writing"]
        self.assertEqual(result["daily"][0], {"day": "2026-01-26", "words": 1})
        self.assertEqual(result["daily"][-1], {"day": "2026-02-01", "words": 1})
        self.assertEqual((result["added_words"], result["previous_words"], result["history_gaps"]), (2, 2, 2))

    def test_narrative_evidence_uses_real_links_and_explicit_viewpoints(self):
        self.save(1, '阿水说：“好。”\n\n* * *\n「明天见」\n"I will."')
        actor = self.post(self.base + "/entities", {"name": "阿水", "content": "守灯人"})
        observer = self.post(self.base + "/entities", {"name": "林深", "content": "船长"})
        for person, role, kind in [(actor, "POV: 主角", "actual"), (actor, "视角", "actual"),
                                   (observer, "视角", "planned"), (observer, "非视角角色", "actual")]:
            self.post(f"/api/characters/{person['id']}/appearances", {
                "chapter_id": self.chapter_id, "appearance_type": kind, "role_in_scene": role,
            })
        for kind in ("冲突", "转折"):
            node = self.post(self.base + "/plot-nodes", {"title": kind, "kind": kind, "references": [
                {"target_type": "chapter", "target_id": self.chapter_id, "relation": "发生于"},
            ]})
            self.assertEqual(node["references"][0]["target_name"], "码头")
            self.assertNotIn("node_id", node["references"][0])
            self.assertNotIn("novel_id", node["references"][0])
        self.assertEqual(self.client.get(self.base + "/plot-nodes").status_code, 200)
        data = self.read()
        item = data["chapters"][0]
        self.assertEqual((item["words"], item["paragraphs"], item["dialogue_words"], item["scene_breaks"]), (9, 3, 6, 1))
        self.assertEqual((item["conflict_nodes"], item["viewpoints"]), (1, ["阿水"]))
        self.assertEqual(data["plot"]["turns"][0]["chapter_ids"], [self.chapter_id])
        self.assertEqual(next(person for person in data["characters"] if person["name"] == "阿水")["covered_words"], 9)

    def test_unmatched_quotes_and_nested_dialogue_are_not_double_counted(self):
        self.assertEqual(narrative_counts('她说“我「明白」了”\n# 标题\n---\n“漏掉结束\n尾声', main.words),
                         {"paragraphs": 4, "dialogue_words": 4, "scene_breaks": 1})
        self.assertEqual(narrative_counts("\n \n\t", main.words),
                         {"paragraphs": 0, "dialogue_words": 0, "scene_breaks": 0})
