import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import main
from backend.app.services.editor_assist import find_selection_offset


class EditorAssistSelectionTests(unittest.TestCase):
    def test_selection_matches_markdown_emphasis_and_paragraph_breaks(self):
        content = "前文\n\n**第一段强调**\n\n第二段继续"
        selected = "第一段强调\n\n第二段继续"
        offset = find_selection_offset(content, selected)
        self.assertEqual(offset, content.index("第一段强调"))

    def test_unrelated_selection_is_rejected(self):
        self.assertIsNone(find_selection_offset("作品正文内容", "不存在的选区"))


class ChapterHistoryApiTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        database_patch = patch("backend.main.DATABASE", Path(directory.name) / "phase2.sqlite3")
        database_patch.start()
        self.addCleanup(database_patch.stop)
        secret_patch = patch("backend.app.core.secrets.LOCAL_ENV_FILE", Path(directory.name) / ".env.local")
        secret_patch.start()
        self.addCleanup(secret_patch.stop)
        environment_patch = patch.dict(os.environ, {
            "OPENAI_API_KEY": "", "OPENAI_BASE_URL": "",
            "OPENAI_MODEL": "", "OPENAI_API_FORMAT": "",
        })
        environment_patch.start()
        self.addCleanup(environment_patch.stop)
        self.client = TestClient(main.app, raise_server_exceptions=False)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def create_novel(self, title="版本测试作品"):
        response = self.client.post("/api/novels", json={"title": title})
        self.assertEqual(response.status_code, 201, response.text)
        return self.client.get(f"/api/novels/{response.json()['id']}").json()

    def save_chapter(self, chapter, content, title=None, revision=None):
        return self.client.patch(f"/api/chapters/{chapter['id']}", json={
            "title": title or chapter["title"], "content": content,
            "status": chapter["status"], "revision": revision or chapter["revision"],
            "utc_offset": 480, "source": "editor",
        })

    def test_save_mark_restore_and_complete_history(self):
        novel = self.create_novel()
        chapter = novel["chapters"][0]
        initial = self.client.get(f"/api/chapters/{chapter['id']}/history").json()
        self.assertEqual(len(initial), 1)
        self.assertEqual(initial[0]["revision"], 1)
        self.assertEqual(initial[0]["source"], "system")

        first_save = self.save_chapter(chapter, "第一版正文").json()
        second_save = self.save_chapter(first_save, "第二版正文", title="重写后的标题").json()
        versions = self.client.get(f"/api/chapters/{chapter['id']}/history").json()
        self.assertEqual([item["revision"] for item in versions], [3, 2, 1])
        self.assertEqual(versions[0]["source"], "editor")
        self.assertIn("修改标题", versions[0]["summary"])

        marked = self.client.put(
            f"/api/chapters/{chapter['id']}/versions/{versions[1]['id']}/mark",
            json={"revision": second_save["revision"], "label": "作者定稿"},
        )
        self.assertEqual(marked.status_code, 200, marked.text)
        self.assertEqual(marked.json()["label"], "作者定稿")
        self.assertEqual(marked.json()["revision"], 2)

        restored = self.client.post(
            f"/api/chapters/{chapter['id']}/versions/{versions[1]['id']}/restore",
            json={"revision": second_save["revision"]},
        )
        self.assertEqual(restored.status_code, 200, restored.text)
        self.assertEqual(restored.json()["content"], "第一版正文")
        self.assertEqual(restored.json()["revision"], second_save["revision"] + 1)
        restored_version = self.client.get(f"/api/chapters/{chapter['id']}/history").json()[0]
        self.assertEqual(restored_version["source"], "restore")
        self.assertIn("恢复第 2 版", restored_version["summary"])
        self.assertEqual(len(self.client.get(f"/api/chapters/{chapter['id']}/history").json()), 4)

        stale = self.save_chapter(chapter, "过期数据")
        self.assertEqual(stale.status_code, 409)

    def test_history_is_unbounded_and_search_finds_chapter_text(self):
        novel = self.create_novel()
        chapter = novel["chapters"][0]
        for revision in range(1, 32):
            response = self.save_chapter(chapter, f"正文版本 {revision}")
            self.assertEqual(response.status_code, 200, response.text)
            chapter = response.json()
        versions = self.client.get(f"/api/chapters/{chapter['id']}/history").json()
        self.assertEqual(len(versions), 32)
        self.assertEqual(versions[0]["revision"], 32)
        search = self.client.get(f"/api/novels/{novel['id']}/search", params={"q": "版本 31"})
        self.assertEqual(search.status_code, 200, search.text)
        self.assertEqual(search.json()["results"][0]["chapter_id"], chapter["id"])
        self.assertIn("版本 31", search.json()["results"][0]["snippet"])

    def test_manual_save_creates_checkpoint_without_content_change(self):
        novel = self.create_novel("手动版本作品")
        chapter = novel["chapters"][0]
        response = self.client.patch(f"/api/chapters/{chapter['id']}", json={
            "title": chapter["title"], "content": chapter["content"],
            "status": chapter["status"], "revision": chapter["revision"],
            "source": "manual", "summary": "作者保存的检查点",
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["revision"], 2)
        history = self.client.get(f"/api/chapters/{chapter['id']}/history").json()
        self.assertEqual([item["source"] for item in history], ["manual", "system"])
        self.assertEqual(history[0]["summary"], "作者保存的检查点")

    def test_version_mark_cannot_cross_chapter_boundary(self):
        novel = self.create_novel("版本边界作品")
        first = novel["chapters"][0]
        second = self.client.post(f"/api/novels/{novel['id']}/chapters", json={"title": "第二章"}).json()
        foreign_version = self.client.get(f"/api/chapters/{second['id']}/history").json()[0]
        response = self.client.put(
            f"/api/chapters/{first['id']}/versions/{foreign_version['id']}/mark",
            json={"revision": first["revision"], "label": "错误关联"},
        )
        self.assertEqual(response.status_code, 404)

    def test_search_returns_title_match_offset(self):
        novel = self.create_novel("标题定位作品")
        chapter = novel["chapters"][0]
        updated = self.save_chapter(chapter, chapter["content"], title="很长的标题目标词在这里").json()
        result = self.client.get(f"/api/novels/{novel['id']}/search", params={"q": "目标词"}).json()["results"][0]
        self.assertEqual(result["match_index"], updated["title"].index("目标词"))
        self.assertTrue(result["matched_title"])

    def test_chapter_order_requires_current_complete_list(self):
        novel = self.create_novel("目录测试作品")
        first_id = novel["chapters"][0]["id"]
        second = self.client.post(f"/api/novels/{novel['id']}/chapters", json={"title": "第二章"}).json()
        third = self.client.post(f"/api/novels/{novel['id']}/chapters", json={"title": "第三章"}).json()
        current = self.client.get(f"/api/novels/{novel['id']}").json()
        ordered_ids = [third["id"], second["id"], first_id]
        response = self.client.put(f"/api/novels/{novel['id']}/chapters/order", json={
            "structure_revision": current["structure_revision"],
            "chapter_ids": ordered_ids,
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual([item["id"] for item in response.json()["chapters"]], ordered_ids)
        stale = self.client.put(f"/api/novels/{novel['id']}/chapters/order", json={
            "structure_revision": current["structure_revision"],
            "chapter_ids": ordered_ids,
        })
        self.assertEqual(stale.status_code, 409)
        incomplete = self.client.put(f"/api/novels/{novel['id']}/chapters/order", json={
            "structure_revision": response.json()["structure_revision"],
            "chapter_ids": ordered_ids[:-1],
        })
        self.assertEqual(incomplete.status_code, 422)
