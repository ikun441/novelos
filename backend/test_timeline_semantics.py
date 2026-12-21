import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import main


class StoryTimelineSemanticsTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        for target, value in [
            ("backend.main.DATABASE", Path(directory.name) / "timelines.sqlite3"),
            ("backend.app.core.secrets.LOCAL_ENV_FILE", Path(directory.name) / ".env.local"),
        ]:
            change = patch(target, value)
            change.start()
            self.addCleanup(change.stop)
        environment = patch.dict(os.environ, {
            "OPENAI_API_KEY": "", "OPENAI_BASE_URL": "", "OPENAI_MODEL": "", "OPENAI_API_FORMAT": "",
        })
        environment.start()
        self.addCleanup(environment.stop)
        self.client = TestClient(main.app, raise_server_exceptions=False)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        self.novel_id = "novel-moon"
        self.novel = self.client.get(f"/api/novels/{self.novel_id}").json()

    def create_event(self, title, chapter, world_order, narrative_order, **overrides):
        payload = {
            "title": title,
            "description": "剧情时间语义测试",
            "world_time": f"纪年 {world_order}",
            "narrative_time": "回忆片段" if overrides.get("narrative_mode") == "flashback" else "",
            "author_time": "",
            "narrative_mode": "linear",
            "world_time_order": world_order,
            "narrative_order": narrative_order,
            "references": [{"target_type": "chapter", "target_id": chapter["id"], "relation": "发生于", "evidence": "作者标注"}],
        }
        payload.update(overrides)
        response = self.client.post(f"/api/novels/{self.novel_id}/story-events", json=payload)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def test_conflict_report_and_backup_roundtrip_preserve_time_semantics(self):
        chapters = self.novel["chapters"][:3]
        first = self.create_event("港口旧事", chapters[0], 30, 30, narrative_mode="flashback")
        second = self.create_event("当下转折", chapters[1], 20, 10)
        third = self.create_event("并行揭示", chapters[1], 20, 10)

        timeline_response = self.client.post(f"/api/novels/{self.novel_id}/timelines", json={
            "name": "主线", "kind": "global", "scope_id": None, "description": "",
        })
        self.assertEqual(timeline_response.status_code, 201, timeline_response.text)
        timeline = timeline_response.json()
        ordered = self.client.put(f"/api/timelines/{timeline['id']}/events", json={
            "revision": timeline["revision"], "event_ids": [first["id"], second["id"], third["id"]],
        })
        self.assertEqual(ordered.status_code, 200, ordered.text)

        report_response = self.client.get(f"/api/novels/{self.novel_id}/timeline-conflicts")
        self.assertEqual(report_response.status_code, 200, report_response.text)
        report = report_response.json()
        issue_codes = {item["code"] for item in report["conflicts"]}
        self.assertTrue({
            "world_time_order", "narrative_order", "chapter_narrative_order",
            "duplicate_narrative_order", "duplicate_chapter_narrative_order",
            "missing_author_time",
        }.issubset(issue_codes))
        chapter_conflict = next(item for item in report["conflicts"] if item["code"] == "chapter_narrative_order")
        self.assertTrue(chapter_conflict["chapter_ids"])

        backup_response = self.client.get(f"/api/novels/{self.novel_id}/backup")
        self.assertEqual(backup_response.status_code, 200, backup_response.text)
        backup = backup_response.json()
        self.assertEqual(backup["version"], 21)
        restored_response = self.client.post("/api/backups/restore", json=backup)
        self.assertEqual(restored_response.status_code, 201, restored_response.text)
        restored_id = restored_response.json()["id"]
        restored_events = self.client.get(f"/api/novels/{restored_id}/story-events").json()
        restored_by_title = {item["title"]: item for item in restored_events}
        self.assertEqual(restored_by_title["港口旧事"]["narrative_mode"], "flashback")
        self.assertEqual(restored_by_title["港口旧事"]["world_time_order"], 30)
        self.assertEqual(restored_by_title["当下转折"]["narrative_order"], 10)
        self.assertEqual(restored_by_title["当下转折"]["author_time"], "")

        missing_order = next(item for item in report["conflicts"] if item["code"] == "missing_world_time_order") if any(
            item["code"] == "missing_world_time_order" for item in report["conflicts"]
        ) else None
        if missing_order is not None:
            self.assertIn("world_time_order", missing_order["suggested_fields"])

    def test_legacy_update_payload_preserves_new_time_semantics(self):
        chapter = self.novel["chapters"][0]
        event = self.create_event("保留语义", chapter, 8, 4, author_time="第 2 稿", narrative_mode="foreshadow", narrative_time="后文揭示")

        response = self.client.put(f"/api/story-events/{event['id']}", json={
            "revision": event["revision"],
            "title": "仅更新标题",
            "description": event["description"],
            "world_time": event["world_time"],
            "narrative_time": event["narrative_time"],
            "references": [
                {key: reference[key] for key in ("target_type", "target_id", "relation", "evidence")}
                for reference in event["references"]
            ],
        })

        self.assertEqual(response.status_code, 200, response.text)
        saved = response.json()
        self.assertEqual(saved["author_time"], "第 2 稿")
        self.assertEqual(saved["narrative_mode"], "foreshadow")
        self.assertEqual(saved["world_time_order"], 8)
        self.assertEqual(saved["narrative_order"], 4)

    def test_missing_order_between_known_members_still_reports_reverse_sequence(self):
        chapter = self.novel["chapters"][0]
        earlier = self.create_event("先发生", chapter, 1, 10)
        unknown = self.create_event("未标序", chapter, 2, None)
        later = self.create_event("后发生", chapter, 3, 5)
        timeline = self.client.post(f"/api/novels/{self.novel_id}/timelines", json={
            "name": "缺失顺序边界", "kind": "global", "scope_id": None, "description": "",
        }).json()
        ordered = self.client.put(f"/api/timelines/{timeline['id']}/events", json={
            "revision": timeline["revision"],
            "event_ids": [earlier["id"], unknown["id"], later["id"]],
        })
        self.assertEqual(ordered.status_code, 200, ordered.text)

        report = self.client.get(f"/api/novels/{self.novel_id}/timeline-conflicts").json()
        reverse = [item for item in report["conflicts"] if item["code"] == "narrative_order"]
        self.assertTrue(reverse)
        self.assertTrue(any(earlier["id"] in item["event_ids"] and later["id"] in item["event_ids"] for item in reverse))

    def test_v17_backup_defaults_new_time_semantics(self):
        chapter = self.novel["chapters"][0]
        event = self.create_event("旧版本事件", chapter, 6, 2)
        package = self.client.get(f"/api/novels/{self.novel_id}/backup").json()
        package["version"] = 17
        for item in package["story_events"]:
            for field in ("author_time", "narrative_mode", "world_time_order", "narrative_order"):
                item.pop(field, None)

        response = self.client.post("/api/backups/restore", json=package)

        self.assertEqual(response.status_code, 201, response.text)
        restored = self.client.get(f"/api/novels/{response.json()['id']}/story-events").json()
        restored_event = next(item for item in restored if item["title"] == event["title"])
        self.assertEqual(restored_event["author_time"], "")
        self.assertEqual(restored_event["narrative_mode"], "linear")
        self.assertIsNone(restored_event["world_time_order"])
        self.assertIsNone(restored_event["narrative_order"])
