import os
import json
import sqlite3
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
        self.database_path = Path(directory.name) / "phase2.sqlite3"
        database_patch = patch("backend.main.DATABASE", self.database_path)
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

    @staticmethod
    def deletion_params(impact):
        return {
            "revision": impact["revision"],
            "structure_revision": impact["structure_revision"],
            "confirmed": "true",
            "policy": "unlink_archive",
            "impact_token": impact["impact_token"],
        }

    def test_delete_archives_chapter_history_unlinks_references_and_restores_them(self):
        novel = self.create_novel("章节归档作品")
        chapter = self.save_chapter(novel["chapters"][0], "完整归档正文").json()
        stamp = "2026-12-18T00:00:00+00:00"
        with sqlite3.connect(self.database_path) as connection:
            connection.execute(
                "INSERT INTO story_events (id,novel_id,title,description,world_time,narrative_time,author_time,narrative_mode,world_time_order,narrative_order,revision,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("event-archive-test", novel["id"], "归档事件", "", "世界时刻", "叙事时刻", "", "linear", None, None, 1, stamp, stamp),
            )
            connection.execute(
                "INSERT INTO story_event_references (event_id,target_type,target_id,novel_id,relation,evidence) VALUES (?,?,?,?,?,?)",
                ("event-archive-test", "chapter", chapter["id"], novel["id"], "发生于", "章节证据"),
            )

        impact_response = self.client.get(f"/api/chapters/{chapter['id']}/deletion-impact")
        self.assertEqual(impact_response.status_code, 200, impact_response.text)
        impact = impact_response.json()
        self.assertTrue(impact["has_references"])
        self.assertTrue(impact["can_delete"])
        self.assertEqual(impact["summary"]["reference_count"], 1)

        deleted = self.client.delete(f"/api/chapters/{chapter['id']}", params=self.deletion_params(impact))
        self.assertEqual(deleted.status_code, 204, deleted.text)
        archives = self.client.get(f"/api/novels/{novel['id']}/chapter-archives")
        self.assertEqual(archives.status_code, 200, archives.text)
        archive = archives.json()[0]
        self.assertEqual(archive["chapter_title"], chapter["title"])
        self.assertEqual(archive["revision_count"], 2)
        self.assertEqual(archive["reference_count"], 1)
        detail = self.client.get(f"/api/chapter-archives/{archive['id']}")
        self.assertEqual(detail.status_code, 200, detail.text)
        self.assertEqual(detail.json()["chapter"]["content"], "完整归档正文")
        self.assertEqual(len(detail.json()["versions"]), 2)
        with sqlite3.connect(self.database_path) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM chapters WHERE id=?", (chapter["id"],)).fetchone()[0], 0)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM story_event_references WHERE target_id=?", (chapter["id"],)).fetchone()[0], 0)
            archived = json.loads(connection.execute("SELECT archive_json FROM chapter_deletion_archives WHERE id=?", (archive["id"],)).fetchone()[0])
            self.assertEqual(archived["chapter"]["content"], "完整归档正文")
            self.assertEqual([item["revision"] for item in archived["versions"]], [1, 2])

        confirmation_required = self.client.post(f"/api/chapter-archives/{archive['id']}/restore", params={
            "structure_revision": novel["structure_revision"] + 1,
        })
        self.assertEqual(confirmation_required.status_code, 428)
        restored = self.client.post(f"/api/chapter-archives/{archive['id']}/restore", params={
            "confirmed": "true",
            "structure_revision": novel["structure_revision"] + 1,
        })
        self.assertEqual(restored.status_code, 200, restored.text)
        restored_chapter = self.client.get(f"/api/novels/{novel['id']}").json()["chapters"][0]
        self.assertEqual(restored_chapter["id"], chapter["id"])
        self.assertEqual(restored_chapter["content"], "完整归档正文")
        self.assertEqual(len(self.client.get(f"/api/chapters/{chapter['id']}/history").json()), 2)
        with sqlite3.connect(self.database_path) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM story_event_references WHERE target_id=?", (chapter["id"],)).fetchone()[0], 1)
        self.assertFalse(self.client.get(f"/api/novels/{novel['id']}/chapter-archives").json()[0]["restorable"])

    def test_chapter_archive_roundtrip_preserves_typed_references_and_backup_ids(self):
        novel = self.create_novel("章节关联往返作品")
        chapter = self.save_chapter(novel["chapters"][0], "星辰法则在此章显现").json()
        other_chapter = self.client.post(f"/api/novels/{novel['id']}/chapters", json={"title": "后续章节"}).json()
        character = self.client.post(f"/api/novels/{novel['id']}/entities", json={
            "name": "守望者", "kind": "角色", "content": "观察星辰的变化。",
            "relationships": [{"target_type": "chapter", "target_id": chapter["id"], "relation": "首次登场"}],
            "ocean": {"openness": {"score": 50, "evidence": "本章中主动追问星象。", "chapter_id": chapter["id"]}},
        })
        self.assertEqual(character.status_code, 201, character.text)
        character = character.json()
        rule_response = self.client.post(f"/api/novels/{novel['id']}/entities", json={
            "name": "星辰法则", "kind": "世界规则", "content": "星辰会記錄旅人的誓言。",
            "rule": {"conditions": ["旅人必须立誓"], "first_chapter_id": chapter["id"]},
        })
        self.assertEqual(rule_response.status_code, 201, rule_response.text)
        rule = rule_response.json()
        evidence_response = self.client.post(f"/api/entities/{rule['id']}/rule-evidence", json={
            "chapter_id": chapter["id"], "rule_revision": rule["rule_revision"],
            "chapter_revision": chapter["revision"], "excerpt": "星辰法则在此章显现",
            "quote_start": 0, "evidence_type": "supports", "note": "正文证据",
        })
        self.assertEqual(evidence_response.status_code, 201, evidence_response.text)
        knowledge_response = self.client.post(f"/api/characters/{character['id']}/knowledge", json={
            "title": "星象记录", "target_type": "chapter", "target_id": chapter["id"],
            "source_chapter_id": other_chapter["id"], "reason": "后章揭示了线索。",
        })
        self.assertEqual(knowledge_response.status_code, 201, knowledge_response.text)
        knowledge = knowledge_response.json()
        appearance_response = self.client.post(f"/api/characters/{character['id']}/appearances", json={
            "chapter_id": chapter["id"], "story_time": "第一夜", "summary": "守望者首次登场。",
        })
        self.assertEqual(appearance_response.status_code, 201, appearance_response.text)
        appearance = appearance_response.json()
        state_response = self.client.put(f"/api/characters/{character['id']}/state", json={
            "revision": 0, "trigger_chapter_id": chapter["id"],
            "next_appearance_chapter_id": chapter["id"], "mental_state": "警觉",
        })
        self.assertEqual(state_response.status_code, 200, state_response.text)
        foreshadowing_response = self.client.post(f"/api/novels/{novel['id']}/foreshadowing", json={
            "title": "星辰誓言", "setup_chapter_id": chapter["id"],
            "planned_resolution_chapter_id": chapter["id"], "description": "等待回收。",
        })
        self.assertEqual(foreshadowing_response.status_code, 201, foreshadowing_response.text)
        foreshadowing = foreshadowing_response.json()
        map_response = self.client.post(f"/api/novels/{novel['id']}/maps", json={
            "name": "誓言地图", "document": {
                "width": 1200, "height": 800, "layers": [{
                    "id": "layer-archive", "name": "地点", "kind": "geography", "visible": True, "locked": False,
                }], "objects": [{
                    "id": "object-archive", "layer_id": "layer-archive", "kind": "marker",
                    "name": "星台", "x": 120, "y": 180,
                    "bindings": [{"target_type": "chapter", "target_id": chapter["id"]}],
                }],
            },
        })
        self.assertEqual(map_response.status_code, 201, map_response.text)
        world_map = map_response.json()
        stamp = "2026-12-19T00:00:00+00:00"
        run_context = {
            "included": [],
            "preview": {"selected": [], "excluded": [], "selection": {
                "anchor_chapter_id": chapter["id"], "chapter_ids": [chapter["id"], other_chapter["id"]],
            }},
        }
        with sqlite3.connect(self.database_path) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute(
                "INSERT INTO runs (id,novel_id,character_id,prompt,mode,status,applied,context_json,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                ("run-archive-test", novel["id"], character["id"], "检查章节", "character", "completed", 0,
                 json.dumps(run_context, ensure_ascii=False), stamp, stamp),
            )
            for suggestion_id, status, run_id in (
                ("suggestion-archive-pending", "pending", "run-archive-test"),
                ("suggestion-archive-accepted", "accepted", None),
            ):
                connection.execute(
                    "INSERT INTO character_state_suggestions "
                    "(id,character_id,run_id,base_revision,changes_json,reason,evidence,status,applied_revision,created_at,updated_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (suggestion_id, character["id"], run_id, 1,
                     json.dumps({"trigger_chapter_id": chapter["id"], "next_appearance_chapter_id": chapter["id"]}),
                     "狀态变化", "章节证据", status, 1 if status == "accepted" else None, stamp, stamp),
                )

        impact = self.client.get(f"/api/chapters/{chapter['id']}/deletion-impact").json()
        impact_types = {item["type"] for item in impact["references"]}
        self.assertTrue({
            "world_rule_evidence", "character_knowledge", "character_appearance", "character_state",
            "foreshadowing", "entity", "world_rule", "ocean_evidence", "character_state_suggestion",
            "world_map", "agent_context",
        }.issubset(impact_types))
        deleted = self.client.delete(f"/api/chapters/{chapter['id']}", params=self.deletion_params(impact))
        self.assertEqual(deleted.status_code, 204, deleted.text)
        with sqlite3.connect(self.database_path) as connection:
            connection.row_factory = sqlite3.Row
            self.assertEqual(connection.execute("SELECT chapter_id FROM world_rule_evidence").fetchall(), [])
            knowledge_row = connection.execute("SELECT source_chapter_id,target_id FROM character_knowledge WHERE id=?", (knowledge["id"],)).fetchone()
            self.assertEqual((knowledge_row["source_chapter_id"], knowledge_row["target_id"]), (other_chapter["id"], None))
            self.assertIsNone(connection.execute("SELECT chapter_id FROM character_appearances WHERE id=?", (appearance["id"],)).fetchone()[0])
            state_row = connection.execute("SELECT trigger_chapter_id,next_appearance_chapter_id FROM character_states WHERE character_id=?", (character["id"],)).fetchone()
            self.assertEqual((state_row[0], state_row[1]), (None, None))
            self.assertIsNone(connection.execute("SELECT setup_chapter_id FROM foreshadowings WHERE id=?", (foreshadowing["id"],)).fetchone()[0])
            stored_context = json.loads(connection.execute("SELECT context_json FROM runs WHERE id='run-archive-test'").fetchone()[0])
            self.assertIsNone(stored_context["preview"]["selection"]["anchor_chapter_id"])
            self.assertNotIn(chapter["id"], stored_context["preview"]["selection"]["chapter_ids"])
            for row in connection.execute("SELECT changes_json FROM character_state_suggestions"):
                self.assertIsNone(json.loads(row[0])["trigger_chapter_id"])

        backup_response = self.client.get(f"/api/novels/{novel['id']}/backup")
        self.assertEqual(backup_response.status_code, 200, backup_response.text)
        package = backup_response.json()
        self.assertEqual(package["version"], 19)
        self.assertEqual(len(package["chapter_archives"][0]["archive"]["references"]["world_rule_evidence"]), 1)
        duplicate_response = self.client.post("/api/backups/restore", json=package)
        self.assertEqual(duplicate_response.status_code, 201, duplicate_response.text)
        duplicate_id = duplicate_response.json()["id"]
        duplicate = self.client.get(f"/api/novels/{duplicate_id}").json()
        duplicate_archive = self.client.get(f"/api/novels/{duplicate_id}/chapter-archives").json()[0]
        duplicate_chapter_id = duplicate_archive["original_chapter_id"]
        duplicate_archive_detail = self.client.get(f"/api/chapter-archives/{duplicate_archive['id']}").json()
        self.assertTrue(duplicate_archive_detail["restorable"])
        restored = self.client.post(f"/api/chapter-archives/{duplicate_archive['id']}/restore", params={
            "confirmed": "true", "structure_revision": duplicate["structure_revision"],
        })
        self.assertEqual(restored.status_code, 200, restored.text)
        self.assertIn("原 Agent 执行记录已不存在", "；".join(restored.json()["restoration_warnings"]))
        duplicate_chapters = self.client.get(f"/api/novels/{duplicate_id}").json()["chapters"]
        restored_chapter = next(item for item in duplicate_chapters if item["id"] == duplicate_chapter_id)
        self.assertEqual(restored_chapter["content"], "星辰法则在此章显现")
        duplicate_entities = self.client.get(f"/api/novels/{duplicate_id}").json()["entities"]
        duplicate_character = next(item for item in duplicate_entities if item["name"] == "守望者")
        self.assertEqual(duplicate_character["relationships"][0]["target_id"], duplicate_chapter_id)
        self.assertEqual(duplicate_character["ocean"]["openness"]["chapter_id"], duplicate_chapter_id)
        duplicate_rule = next(item for item in duplicate_entities if item["name"] == "星辰法则")
        self.assertEqual(duplicate_rule["rule"]["first_chapter_id"], duplicate_chapter_id)
        self.assertEqual(len(self.client.get(f"/api/entities/{duplicate_rule['id']}/rule-evidence").json()), 1)
        duplicate_knowledge = self.client.get(f"/api/characters/{duplicate_character['id']}/knowledge").json()[0]
        self.assertEqual(duplicate_knowledge["target_id"], duplicate_chapter_id)
        duplicate_other_chapter = next(item for item in duplicate_chapters if item["title"] == "后续章节")
        self.assertEqual(duplicate_knowledge["source_chapter_id"], duplicate_other_chapter["id"])
        duplicate_appearance = self.client.get(f"/api/characters/{duplicate_character['id']}/appearances").json()[0]
        self.assertEqual(duplicate_appearance["chapter_id"], duplicate_chapter_id)
        duplicate_state = self.client.get(f"/api/characters/{duplicate_character['id']}/state").json()
        self.assertEqual(duplicate_state["trigger_chapter_id"], duplicate_chapter_id)
        self.assertEqual(duplicate_state["next_appearance_chapter_id"], duplicate_chapter_id)
        duplicate_foreshadowing = self.client.get(f"/api/novels/{duplicate_id}/foreshadowing").json()[0]
        self.assertEqual(duplicate_foreshadowing["setup_chapter_id"], duplicate_chapter_id)
        duplicate_map_summary = self.client.get(f"/api/novels/{duplicate_id}/maps").json()[0]
        duplicate_map = self.client.get(f"/api/maps/{duplicate_map_summary['id']}").json()
        self.assertEqual(duplicate_map["document"]["objects"][0]["bindings"][0]["target_id"], duplicate_chapter_id)

    def test_chapter_deletion_rejects_changed_reference_preview_and_unconfirmed_action(self):
        novel = self.create_novel("章节删除并发作品")
        chapter = novel["chapters"][0]
        impact = self.client.get(f"/api/chapters/{chapter['id']}/deletion-impact").json()
        missing_confirmation = dict(self.deletion_params(impact), confirmed="false")
        response = self.client.delete(f"/api/chapters/{chapter['id']}", params=missing_confirmation)
        self.assertEqual(response.status_code, 428)
        stamp = "2026-12-18T00:00:00+00:00"
        with sqlite3.connect(self.database_path) as connection:
            connection.execute(
                "INSERT INTO story_events (id,novel_id,title,description,world_time,narrative_time,author_time,narrative_mode,world_time_order,narrative_order,revision,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("event-stale-test", novel["id"], "新事件", "", "", "", "", "linear", None, None, 1, stamp, stamp),
            )
            connection.execute(
                "INSERT INTO story_event_references (event_id,target_type,target_id,novel_id,relation,evidence) VALUES (?,?,?,?,?,?)",
                ("event-stale-test", "chapter", chapter["id"], novel["id"], "关联", "新引用"),
            )
        stale = self.client.delete(f"/api/chapters/{chapter['id']}", params=self.deletion_params(impact))
        self.assertEqual(stale.status_code, 409, stale.text)
        self.assertEqual(self.client.get(f"/api/novels/{novel['id']}").status_code, 200)
        self.assertEqual(self.client.get(f"/api/novels/{novel['id']}/chapter-archives").json(), [])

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
