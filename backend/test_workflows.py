import asyncio
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from backend import main


class NovelOSWorkflows(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.database_patch = patch.object(main, "DATABASE", Path(self.directory.name) / "test.sqlite3")
        self.environment_patch = patch.dict(os.environ, {"OPENAI_API_KEY": "", "OPENAI_BASE_URL": "", "OPENAI_MODEL": ""})
        self.database_patch.start()
        self.secret_path_patch = patch("backend.app.core.secrets.LOCAL_ENV_FILE", Path(self.directory.name) / ".env.local")
        self.secret_path_patch.start()
        self.environment_patch.start()
        self.client = TestClient(main.app)
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.environment_patch.stop()
        self.secret_path_patch.stop()
        self.database_patch.stop()
        self.directory.cleanup()

    def wait_for_run(self, run_id):
        for attempt in range(200):
            run = self.client.get(f"/api/runs/{run_id}").json()
            if run["status"] not in ("queued", "running"):
                return run
            time.sleep(0.01)
        self.fail("Agent run did not finish")

    def test_create_edit_history_and_conflict(self):
        created = self.client.post("/api/novels", json={"title": "雨停以前", "genre": "悬疑", "cover": "rose", "target": 80000})
        self.assertEqual(created.status_code, 201)
        novel_id = created.json()["id"]
        chapter = self.client.get(f"/api/novels/{novel_id}").json()["chapters"][0]
        payload = {"title": "雾里的回声", "content": "林深推开门。\n\n信就放在窗台上。", "status": "写作中", "revision": chapter["revision"]}
        saved = self.client.patch(f"/api/chapters/{chapter['id']}", json=payload)
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(saved.json()["content"], payload["content"])
        self.assertEqual(saved.json()["revision"], chapter["revision"] + 1)
        stale = self.client.patch(f"/api/chapters/{chapter['id']}", json=payload)
        self.assertEqual(stale.status_code, 409)
        history = self.client.get(f"/api/chapters/{chapter['id']}/history").json()
        self.assertEqual(len(history), 2)
        self.assertEqual(history[0]["content"], payload["content"])
        self.assertEqual(history[1]["content"], "")
        exported = self.client.get(f"/api/novels/{novel_id}/export")
        self.assertIn(payload["content"], exported.text)
        self.assertIn("filename*=UTF-8", exported.headers["content-disposition"])
        stats = self.client.get("/api/bootstrap").json()["stats"]
        self.assertEqual(stats["today"], main.words(payload["content"]))
        self.assertEqual(stats["streak"], 1)

    def test_author_profile_is_validated_and_persisted(self):
        import base64
        from io import BytesIO
        from PIL import Image
        initial = self.client.get("/api/profile").json()
        self.assertEqual(initial["nickname"], "林深")
        image = BytesIO()
        Image.new("RGB", (600, 320), "#657a82").save(image, format="PNG")
        avatar = "data:image/png;base64," + base64.b64encode(image.getvalue()).decode()
        result = self.client.put("/api/profile", json={"nickname": "  雾港作者  ", "avatar_data_url": avatar, "revision": initial["revision"]})
        self.assertEqual(result.status_code, 200, result.text)
        profile = result.json()
        self.assertEqual(profile["nickname"], "雾港作者")
        self.assertTrue(profile["avatar_url"].startswith("data:image/webp;base64,"))
        with Image.open(BytesIO(base64.b64decode(profile["avatar_url"].split(",")[1]))) as stored:
            self.assertEqual(stored.size, (256, 256))
        self.assertEqual(self.client.get("/api/bootstrap").json()["profile"], profile)
        self.assertEqual(self.client.put("/api/profile", json={"nickname": "过期更新", "revision": initial["revision"]}).status_code, 409)
        self.assertEqual(self.client.get("/api/profile").json(), profile)
        main.initialize()
        self.assertEqual(self.client.get("/api/profile").json(), profile)
        cleared = self.client.put("/api/profile", json={"nickname": "雾港作者", "avatar_data_url": None, "revision": profile["revision"]})
        self.assertIsNone(cleared.json()["avatar_url"])

    def test_author_profile_rejects_invalid_input_without_overwriting(self):
        for nickname, avatar in [("   ", None), ("名" * 31, None), ("作者", "data:image/svg+xml;base64,PHN2Zz4="), ("作者", "data:image/png;base64,bm90LWFuLWltYWdl")]:
            response = self.client.put("/api/profile", json={"nickname": nickname, "avatar_data_url": avatar, "revision": 1})
            self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(self.client.get("/api/profile").json()["revision"], 1)

    def test_notes_and_world_entities(self):
        note = {"title": "一声回响", "content": "海面倒映着不属于今夜的月亮。", "tag": "情节", "color": "violet", "novel_id": "novel-moon"}
        created = self.client.post("/api/notes", json=note)
        self.assertEqual(created.status_code, 201)
        note_id = created.json()["id"]
        updated = self.client.put(f"/api/notes/{note_id}", json=note | {"content": "改写后的灵感。"})
        self.assertEqual(updated.json()["content"], "改写后的灵感。")
        entity = self.client.post("/api/novels/novel-moon/entities", json={"name": "月光邮局", "kind": "地点", "content": "只接受寄给未来的信。"})
        self.assertEqual(entity.status_code, 201)
        entity_id = entity.json()["id"]
        changed = self.client.put(f"/api/entities/{entity_id}", json={"name": "月光邮局", "kind": "设定", "content": "每封信必须由收信人的记忆封口。"})
        self.assertEqual(changed.json()["kind"], "设定")
        self.assertEqual(self.client.delete(f"/api/entities/{entity_id}").status_code, 204)
        self.assertEqual(self.client.delete(f"/api/notes/{note_id}").status_code, 204)

    def test_worldbuilding_rules_relations_impact_and_version_restore(self):
        novel_id = "novel-moon"
        chapter = self.client.get(f"/api/novels/{novel_id}").json()["chapters"][0]
        place = self.client.post(
            f"/api/novels/{novel_id}/entities",
            json={"name": "旧邮局", "kind": "地点", "content": "位于潮汐街。", "tags": ["地理"]},
        )
        self.assertEqual(place.status_code, 201, place.text)
        place_id = place.json()["id"]
        related_rule = self.client.post(
            f"/api/novels/{novel_id}/entities",
            json={"name": "寄信规则", "kind": "世界规则", "content": "信件需被记忆封口。"},
        )
        self.assertEqual(related_rule.status_code, 201, related_rule.text)
        related_rule_id = related_rule.json()["id"]
        rule = self.client.post(
            f"/api/novels/{novel_id}/entities",
            json={
                "name": "潮汐规则",
                "kind": "世界规则",
                "content": "月潮开始时，邮局灯会亮起。",
                "status": "已确认",
                "tags": ["潮汐", "主线"],
                "scope": "潮汐街",
                "relationships": [
                    {"target_type": "entity", "target_id": place_id, "relation": "发生地点", "evidence": "第一章"},
                    {"target_type": "chapter", "target_id": chapter["id"], "relation": "首次出现", "evidence": "灯光亮起"},
                ],
                "notes": "作者确认过。",
                "rule": {
                    "conditions": ["月潮开始"],
                    "applicability": "潮汐街的邮局",
                    "exceptions": ["停电时不适用"],
                    "related_rule_ids": [related_rule_id],
                    "first_chapter_id": chapter["id"],
                },
            },
        )
        self.assertEqual(rule.status_code, 201, rule.text)
        original = rule.json()
        self.assertEqual(original["revision"], 1)
        self.assertEqual(original["rule"]["conditions"], ["月潮开始"])

        incoming = self.client.post(
            f"/api/novels/{novel_id}/entities",
            json={
                "name": "守夜人的观察",
                "kind": "设定",
                "content": "守夜人见过灯光。",
                "relationships": [{"target_type": "entity", "target_id": original["id"], "relation": "观察"}],
            },
        )
        self.assertEqual(incoming.status_code, 201, incoming.text)
        impact = self.client.get(f"/api/entities/{original['id']}/impact")
        self.assertEqual(impact.status_code, 200, impact.text)
        self.assertFalse(impact.json()["mutates_data"])
        self.assertEqual(impact.json()["count"], 5)

        changed_payload = {
            key: original[key]
            for key in ("name", "kind", "content", "status", "tags", "scope", "relationships", "notes", "rule", "revision")
        } | {"content": "调整后的规则。", "revision": original["revision"]}
        changed = self.client.put(f"/api/entities/{original['id']}", json=changed_payload)
        self.assertEqual(changed.status_code, 200, changed.text)
        self.assertEqual(changed.json()["revision"], 2)
        self.assertEqual(self.client.put(f"/api/entities/{original['id']}", json=changed_payload).status_code, 409)
        versions = self.client.get(f"/api/entities/{original['id']}/versions")
        self.assertEqual(versions.status_code, 200, versions.text)
        self.assertEqual(versions.json()[0]["snapshot"]["content"], original["content"])

        restored = self.client.post(
            f"/api/entities/{original['id']}/versions/{versions.json()[0]['id']}/restore",
            json={"revision": 2},
        )
        self.assertEqual(restored.status_code, 200, restored.text)
        self.assertEqual(restored.json()["content"], original["content"])
        self.assertEqual(restored.json()["revision"], 3)

        other_novel = self.client.post("/api/novels", json={"title": "另一部作品"}).json()
        other_chapter = self.client.get(f"/api/novels/{other_novel['id']}").json()["chapters"][0]
        cross_project = self.client.post(
            f"/api/novels/{novel_id}/entities",
            json={
                "name": "越界引用",
                "kind": "设定",
                "content": "不允许引用其他作品。",
                "relationships": [{"target_type": "chapter", "target_id": other_chapter["id"]}],
            },
        )
        self.assertEqual(cross_project.status_code, 422, cross_project.text)
        self.assertEqual(self.client.delete(f"/api/entities/{place_id}").status_code, 409)

        with main.database() as connection:
            events = connection.execute(
                "SELECT COUNT(*) FROM audit_events WHERE target_id=? AND action IN ('worldbuilding.created','worldbuilding.updated','worldbuilding.restored')",
                (original["id"],),
            ).fetchone()[0]
        self.assertEqual(events, 3)

    def character_payload(self):
        return {
            "name": "守夜人", "kind": "角色", "content": "保管旧信的邮差。",
            "character_profile": {"role": "主角", "arc": "从保守秘密到主动坦白", "known": "邮局的开放时间", "unknown": "寄件人的身份"},
            "jung": {"functions": {"Ni": {"strength": 72, "evidence": "从邮戳推断来信时间"}}, "preference": "先观察再行动"},
            "bazi": {"birthDate": "2000-02-29", "birthTime": "23:15", "calendar": "公历", "timeZone": "Asia/Shanghai", "pillars": {"year": {"stem": "庚", "branch": "辰"}}, "elements": {"金": 2}, "notes": "作者手动录入"},
            "ocean": {"openness": {"score": 74, "evidence": "主动追问旧邮戳的来历"}},
        }

    def test_character_profiles_persist_and_survive_worldbuilding_edits(self):
        created = self.client.post("/api/novels/novel-moon/entities", json=self.character_payload())
        self.assertEqual(created.status_code, 201, created.text)
        character = created.json()
        self.assertEqual(character["jung"]["functions"]["Ni"]["strength"], 72)
        self.assertIsNone(character["jung"]["functions"]["Ne"]["strength"])
        self.assertEqual(character["bazi"]["elements"]["金"], 2)
        changed = self.client.put(
            f"/api/entities/{character['id']}",
            json={"name": character["name"], "kind": "角色", "content": "来自世界观资料库的编辑", "revision": 1},
        )
        self.assertEqual(changed.status_code, 200, changed.text)
        self.assertEqual(character["ocean"]["openness"]["score"], 74)
        for field in ("character_profile", "jung", "bazi", "ocean"):
            self.assertEqual(changed.json()[field], character[field])
        main.initialize()
        persisted = next(entity for entity in self.client.get("/api/novels/novel-moon").json()["entities"] if entity["id"] == character["id"])
        self.assertEqual(persisted, changed.json())
        other_id = self.client.post("/api/novels", json={"title": "独立作品"}).json()["id"]
        other = self.client.get(f"/api/novels/{other_id}")
        self.assertEqual(other.status_code, 200, other.text)
        self.assertNotIn(character["id"], [entity["id"] for entity in other.json()["entities"]])

    def test_character_profiles_conflicts_history_and_backup_roundtrip(self):
        payload = self.character_payload()
        chapter = self.client.get("/api/novels/novel-moon").json()["chapters"][0]
        payload["ocean"]["openness"]["chapter_id"] = chapter["id"]
        original = self.client.post("/api/novels/novel-moon/entities", json=payload).json()
        changed_payload = self.character_payload()
        changed_payload["jung"]["functions"]["Ni"]["strength"] = 81
        changed_payload["bazi"]["notes"] = "校正后的记录"
        changed_payload["ocean"]["openness"]["score"] = 81
        changed_payload["ocean"]["openness"]["chapter_id"] = chapter["id"]
        changed_payload["revision"] = 1
        changed = self.client.put(f"/api/entities/{original['id']}", json=changed_payload)
        self.assertEqual(changed.status_code, 200, changed.text)
        self.assertEqual(self.client.put(f"/api/entities/{original['id']}", json=changed_payload).status_code, 409)
        versions = self.client.get(f"/api/entities/{original['id']}/versions").json()
        self.assertEqual(versions[0]["snapshot"]["jung"], original["jung"])
        self.assertEqual(versions[0]["snapshot"]["ocean"], original["ocean"])
        restored = self.client.post(f"/api/entities/{original['id']}/versions/{versions[0]['id']}/restore", json={"revision": 2})
        self.assertEqual(restored.status_code, 200, restored.text)
        self.assertEqual(restored.json()["revision"], 3)
        backup = self.client.get("/api/novels/novel-moon/backup")
        self.assertEqual(backup.status_code, 200, backup.text)
        self.assertEqual(backup.json()["version"], 30)
        imported = self.client.post("/api/backups/restore", json=backup.json())
        self.assertEqual(imported.status_code, 201, imported.text)
        duplicate = next(entity for entity in self.client.get(f"/api/novels/{imported.json()['id']}").json()["entities"] if entity["name"] == original["name"])
        self.assertNotEqual(duplicate["id"], original["id"])
        imported_novel = self.client.get(f"/api/novels/{imported.json()['id']}").json()
        self.assertEqual(duplicate["ocean"]["openness"]["chapter_id"], imported_novel["chapters"][0]["id"])
        for field in ("character_profile", "jung", "bazi", "ocean"):
            self.assertEqual(restored.json()[field], original[field])
        for field in ("character_profile", "jung", "bazi"):
            self.assertEqual(duplicate[field], original[field])
        imported_versions = self.client.get(f"/api/entities/{duplicate['id']}/versions").json()
        self.assertEqual(len(imported_versions), 2)
        self.assertEqual(imported_versions[0]["snapshot"]["ocean"]["openness"]["chapter_id"], imported_novel["chapters"][0]["id"])
        self.assertEqual(imported_versions[0]["snapshot"]["ocean"]["openness"]["score"], 81)

    def test_ocean_restore_changes_only_personality_and_handles_empty_scores(self):
        payload = self.character_payload()
        original = self.client.post("/api/novels/novel-moon/entities", json=payload).json()
        changed_payload = payload | {
            "revision": 1,
            "jung": {"functions": {"Ni": {"strength": 91, "evidence": "更新后的荣格证据"}}},
            "ocean": {"openness": {"score": 0, "description": "克制好奇心", "behavior": "坚持沿用旧习惯", "evidence": "放下了那封陌生来信"}},
        }
        changed = self.client.put(f"/api/entities/{original['id']}", json=changed_payload)
        self.assertEqual(changed.status_code, 200, changed.text)
        self.assertEqual(changed.json()["ocean"]["openness"]["score"], 0)
        self.assertIsNone(changed.json()["ocean"]["extraversion"]["score"])
        versions = self.client.get(f"/api/entities/{original['id']}/versions").json()
        restore_payload = {
            "name": original["name"], "kind": "角色", "content": original["content"],
            "revision": 2, "ocean": versions[0]["snapshot"]["ocean"],
        }
        restored = self.client.put(f"/api/entities/{original['id']}", json=restore_payload)
        self.assertEqual(restored.status_code, 200, restored.text)
        self.assertEqual(restored.json()["ocean"], original["ocean"])
        self.assertEqual(restored.json()["jung"]["functions"]["Ni"]["strength"], 91)
        self.assertEqual(restored.json()["bazi"], original["bazi"])
        self.assertEqual(self.client.put(f"/api/entities/{original['id']}", json=restore_payload).status_code, 409)
        cleared = self.client.put(f"/api/entities/{original['id']}", json=restore_payload | {"revision": 3, "ocean": None})
        self.assertEqual(cleared.status_code, 200, cleared.text)
        self.assertIsNone(cleared.json()["ocean"])
        self.assertEqual(cleared.json()["jung"], restored.json()["jung"])

    def test_character_profiles_validate_domains_and_calendar(self):
        invalid_values = [{"kind": "地点"}, {"character_profile": {"role": "   "}}]
        invalid_values += [{"jung": {"functions": {"Ni": {"strength": strength}}}} for strength in (-1, 101, True, 2.5)]
        invalid_values += [
            {"bazi": {"calendar": "公历", "birthDate": "2001-02-29"}},
            {"bazi": {"birthTime": "24:00"}},
            {"bazi": {"elements": {"金": -1}}},
            {"jung": {"functions": {"invalid": {"strength": 50}}}},
            {"ocean": {"openness": {"score": -1}}},
            {"ocean": {"neuroticism": {"score": 101}}},
            {"ocean": {"agreeableness": {"score": True}}},
            {"ocean": {"extraversion": {"score": 2.5}}},
        ]
        for invalid in invalid_values:
            with self.subTest(invalid=invalid):
                rejected = self.client.post("/api/novels/novel-moon/entities", json=self.character_payload() | invalid)
                self.assertEqual(rejected.status_code, 422, rejected.text)
        lunar = self.character_payload() | {"bazi": {"calendar": "农历", "birthDate": "2001-02-30"}}
        accepted = self.client.post("/api/novels/novel-moon/entities", json=lunar)
        self.assertEqual(accepted.status_code, 201, accepted.text)
        self.assertEqual(accepted.json()["bazi"]["birthTime"], "")

        chapter = self.client.get("/api/novels/novel-moon").json()["chapters"][0]
        evidence = self.character_payload()
        evidence["ocean"]["openness"].update({"evidence": "人物主动寻找相关线索。", "chapter_id": chapter["id"]})
        linked = self.client.post("/api/novels/novel-moon/entities", json=evidence)
        self.assertEqual(linked.status_code, 201, linked.text)
        evidence["ocean"]["openness"]["evidence"] = ""
        self.assertEqual(self.client.post("/api/novels/novel-moon/entities", json=evidence).status_code, 422)

        other_novel = self.client.post("/api/novels", json={"title": "另一部作品"}).json()
        other_chapter = self.client.get(f"/api/novels/{other_novel['id']}").json()["chapters"][0]
        evidence["ocean"]["openness"].update({"evidence": "不允许跨作品引用。", "chapter_id": other_chapter["id"]})
        self.assertEqual(self.client.post("/api/novels/novel-moon/entities", json=evidence).status_code, 422)

    def test_deleted_character_domain_records_can_be_restored_from_history(self):
        first = self.client.post("/api/novels/novel-moon/entities", json=self.character_payload()).json()
        second_payload = self.character_payload() | {"name": "修表匠", "content": "知道旧钟的秘密。"}
        second = self.client.post("/api/novels/novel-moon/entities", json=second_payload).json()
        chapter = self.client.get("/api/novels/novel-moon").json()["chapters"][0]
        knowledge = self.client.post(f"/api/characters/{first['id']}/knowledge", json={
            "title": "旧邮局的开门时间", "description": "只在潮汐前开门。", "awareness": "known",
            "certainty": 90, "target_type": "entity", "target_id": second["id"],
            "source_chapter_id": chapter["id"], "story_time": "第一夜", "reason": "亲眼看见。",
        }).json()
        appearance = self.client.post(f"/api/characters/{first['id']}/appearances", json={
            "chapter_id": chapter["id"], "story_time": "第一章", "appearance_type": "actual",
            "role_in_scene": "目击者", "summary": "在旧邮局门口等待。",
        }).json()
        relationship = self.client.post("/api/novels/novel-moon/character-relationships", json={
            "left_character_id": first["id"], "right_character_id": second["id"],
            "relation_type": "朋友", "strength": 68, "left_perception": "可以信任",
            "right_perception": "只是暂时利用", "start_story_time": "第一夜",
        }).json()

        self.assertEqual(self.client.delete(f"/api/character-knowledge/{knowledge['id']}?revision=1").status_code, 204)
        self.assertEqual(self.client.delete(f"/api/character-appearances/{appearance['id']}?revision=1").status_code, 204)
        self.assertEqual(self.client.delete(f"/api/character-relationships/{relationship['id']}?revision=1").status_code, 204)

        knowledge_version = self.client.get(f"/api/characters/{first['id']}/history?record_type=knowledge").json()[0]
        appearance_version = self.client.get(f"/api/characters/{first['id']}/history?record_type=appearance").json()[0]
        relationship_version = self.client.get(f"/api/characters/{first['id']}/history?record_type=relationship").json()[0]
        restored_knowledge = self.client.post(
            f"/api/characters/{first['id']}/history/{knowledge_version['id']}/restore", json={"revision": 0}
        )
        restored_appearance = self.client.post(
            f"/api/characters/{first['id']}/history/{appearance_version['id']}/restore", json={"revision": 0}
        )
        restored_relationship = self.client.post(
            f"/api/characters/{first['id']}/history/{relationship_version['id']}/restore", json={"revision": 0}
        )
        self.assertEqual(restored_knowledge.status_code, 200, restored_knowledge.text)
        self.assertEqual(restored_knowledge.json()["id"], knowledge["id"])
        self.assertEqual(restored_knowledge.json()["revision"], 2)
        self.assertEqual(restored_appearance.status_code, 200, restored_appearance.text)
        self.assertEqual(restored_appearance.json()["id"], appearance["id"])
        self.assertEqual(restored_appearance.json()["revision"], 2)
        self.assertEqual(restored_relationship.status_code, 200, restored_relationship.text)
        self.assertEqual(restored_relationship.json()["id"], relationship["id"])
        self.assertEqual(restored_relationship.json()["revision"], 2)
        self.assertEqual(len(self.client.get(f"/api/characters/{first['id']}/knowledge").json()), 1)
        self.assertEqual(len(self.client.get(f"/api/characters/{first['id']}/appearances").json()), 1)
        self.assertEqual(len(self.client.get(f"/api/novels/novel-moon/character-relationships?character_id={first['id']}").json()), 1)

    def test_character_analysis_reports_are_persisted_with_scoped_context(self):
        character = self.client.post("/api/novels/novel-moon/entities", json=self.character_payload()).json()
        state = self.client.put(f"/api/characters/{character['id']}/state", json={
            "revision": 0, "story_time": "第一夜", "action": "守候来信",
            "goal": "确认寄件人身份", "mental_state": "戒备中",
            "variables": [{"key": "trust", "label": "信任", "value_type": "number", "value": "35"}],
            "reason": "收到匿名信。",
        })
        self.assertEqual(state.status_code, 200, state.text)

        created = self.client.post(f"/api/characters/{character['id']}/analysis", json={"focus": "all"})
        self.assertEqual(created.status_code, 201, created.text)
        run = self.wait_for_run(created.json()["id"])
        self.assertEqual(run["status"], "completed")
        self.assertEqual(run["character_id"], character["id"])
        self.assertIn("当前目标：确认寄件人身份", run["tasks"][0]["output"])
        self.assertIn("心理状态：戒备中", run["tasks"][0]["output"])
        self.assertIn("本地模式只核对", run["tasks"][0]["output"])

        workspace = self.client.get(f"/api/characters/{character['id']}/workspace").json()
        self.assertEqual(len(workspace["reports"]), 1)
        self.assertEqual(workspace["reports"][0]["id"], run["id"])
        included_types = {item["type"] for item in run["context"]["selected"]}
        self.assertIn("entity", included_types)
        self.assertIn("character_domain", included_types)

        other_novel = self.client.post("/api/novels", json={"title": "另一部作品"}).json()
        rejected = self.client.post("/api/runs", json={
            "novel_id": other_novel["id"], "character_id": character["id"],
            "prompt": "跨作品人物分析", "roles": ["editor"],
        })
        self.assertEqual(rejected.status_code, 422, rejected.text)

    def test_character_state_suggestion_is_persisted_and_author_adopted(self):
        character = self.client.post(
            "/api/novels/novel-moon/entities", json=self.character_payload()
        ).json()
        from backend.app.schemas.writing import RunCreate, RunContextSelection

        with main.unit_of_work() as work:
            run = work.runs.create(RunCreate(
                novel_id="novel-moon", character_id=character["id"],
                prompt="【人物状态建议】检查人物当前心理状态", roles=["editor"],
                context=RunContextSelection(mode="selected", entity_ids=[character["id"]]),
            ), "model")
            proposal = {
                "base_revision": 0,
                "changes": {"mental_state": "确认旧信确实来自母亲，开始动摇"},
                "reason": "新线索改变了人物判断",
                "evidence": "第二章：她认出了母亲留下的邮戳。",
            }
            saved = work.characters.capture_state_suggestion(
                run["id"], character["id"],
                "分析报告\n\n```novelos-state-proposal\n"
                + json.dumps(proposal, ensure_ascii=False) + "\n```",
            )
            self.assertEqual(saved["status"], "pending")

        workspace = self.client.get(f"/api/characters/{character['id']}/workspace").json()
        self.assertEqual(workspace["state_suggestions"][0]["changes"]["mental_state"], "确认旧信确实来自母亲，开始动摇")
        accepted = self.client.post(
            f"/api/characters/{character['id']}/state-suggestions/{saved['id']}/accept"
        )
        self.assertEqual(accepted.status_code, 200, accepted.text)
        self.assertEqual(accepted.json()["state"]["mental_state"], "确认旧信确实来自母亲，开始动摇")
        self.assertEqual(accepted.json()["suggestion"]["status"], "accepted")
        self.assertEqual(accepted.json()["suggestion"]["applied_revision"], 1)
        duplicate = self.client.post(
            f"/api/characters/{character['id']}/state-suggestions/{saved['id']}/accept"
        )
        self.assertEqual(duplicate.status_code, 409)

    def test_stale_character_state_suggestion_cannot_overwrite_author_changes(self):
        character = self.client.post(
            "/api/novels/novel-moon/entities", json=self.character_payload()
        ).json()
        from backend.app.schemas.writing import RunCreate, RunContextSelection

        with main.unit_of_work() as work:
            run = work.runs.create(RunCreate(
                novel_id="novel-moon", character_id=character["id"],
                prompt="【人物状态建议】检查当前行动", roles=["editor"],
                context=RunContextSelection(mode="selected", entity_ids=[character["id"]]),
            ), "model")
            proposal = json.dumps({
                "base_revision": 0,
                "changes": {"action": "追查信件来源"},
                "reason": "线索推动人物采取行动",
                "evidence": "人物读完信后立即离开邮局。",
            }, ensure_ascii=False)
            saved = work.characters.capture_state_suggestion(
                run["id"], character["id"], f"```novelos-state-proposal\n{proposal}\n```",
            )
        changed = self.client.put(f"/api/characters/{character['id']}/state", json={
            "revision": 0, "action": "作者刚写入的行动",
        })
        self.assertEqual(changed.status_code, 200, changed.text)
        accepted = self.client.post(
            f"/api/characters/{character['id']}/state-suggestions/{saved['id']}/accept"
        )
        self.assertEqual(accepted.status_code, 409)
        workspace = self.client.get(f"/api/characters/{character['id']}/workspace").json()
        self.assertEqual(workspace["state"]["action"], "作者刚写入的行动")
        self.assertEqual(workspace["state_suggestions"][0]["status"], "pending")

    def test_local_agents_produce_real_analysis_and_save_only_once(self):
        novel = self.client.get("/api/novels/novel-moon").json()
        context = {
            "mode": "current", "anchor_chapter_id": novel["chapters"][0]["id"],
            "chapter_ids": [], "neighbor_count": 1,
            "entity_ids": [entity["id"] for entity in novel["entities"]],
        }
        created = self.client.post("/api/runs", json={"novel_id": "novel-moon", "prompt": "核对章节结构与设定", "roles": ["planner", "world", "writer", "editor"], "context": context})
        self.assertEqual(created.status_code, 201)
        run = self.wait_for_run(created.json()["id"])
        self.assertEqual(run["status"], "completed")
        self.assertEqual(run["mode"], "local")
        self.assertEqual(len(run["tasks"]), 4)
        self.assertTrue(all(task["status"] == "completed" and task["output"] for task in run["tasks"]))
        self.assertIn("林深", run["tasks"][1]["output"])
        self.assertIn("正文总字数", run["tasks"][3]["output"])
        applied = self.client.post(f"/api/runs/{run['id']}/apply")
        self.assertEqual(applied.status_code, 201)
        self.assertEqual(applied.json()["kind"], "note")
        self.assertEqual(self.client.post(f"/api/runs/{run['id']}/apply").status_code, 409)

    def configure_model(self):
        result = self.client.put("/api/settings", json={"base_url": "https://model.example/v1", "model": "test-model", "api_key": "test-secret", "api_format": "chat_completions", "streaming": True, "daily_goal": 1600})
        self.assertEqual(result.status_code, 200)
        self.assertNotIn("test-secret", self.client.get("/api/bootstrap").text)
        self.assertTrue(result.json()["streaming"])
        self.assertEqual(result.json()["api_format"], "chat_completions")
        with main.database() as connection:
            stored_keys = connection.execute("SELECT value FROM settings WHERE key='api_key'").fetchone()
        self.assertIsNone(stored_keys)

    def test_settings_persist_protocol_and_streaming_options_without_returning_key(self):
        result = self.client.put(
            "/api/settings",
            json={
                "base_url": "https://model.example/v1",
                "model": "test-model",
                "api_key": "private-test-key",
                "api_format": "responses",
                "streaming": False,
                "daily_goal": 1600,
            },
        )

        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["api_format"], "responses")
        self.assertFalse(result.json()["streaming"])
        self.assertNotIn("private-test-key", result.text)
        self.assertEqual(self.client.get("/api/bootstrap").json()["settings"]["api_format"], "responses")
        self.assertFalse(self.client.get("/api/bootstrap").json()["settings"]["streaming"])

    def test_legacy_database_key_migrates_without_overwriting_local_key(self):
        with main.database() as connection:
            connection.execute("INSERT INTO settings(key,value) VALUES ('api_key','legacy-key')")
        main.SECRET_STORE.set("preferred-local-key")

        main.initialize()

        self.assertEqual(main.SECRET_STORE.get(), "preferred-local-key")
        with main.database() as connection:
            stored_key = connection.execute("SELECT value FROM settings WHERE key='api_key'").fetchone()
        self.assertIsNone(stored_key)

    def test_model_pipeline_passes_prior_outputs_and_creates_draft(self):
        self.configure_model()
        requests = []

        def response(request):
            payload = json.loads(request.content)
            requests.append(payload)
            content = f"第{len(requests)}位 Agent 的产物：月光从玻璃罐里漫了出来。"
            events = [
                f'data: {json.dumps({"choices": [{"delta": {"content": content}}]}, ensure_ascii=False)}',
                "data: [DONE]",
                "",
            ]
            return httpx.Response(200, text="\n".join(events), headers={"content-type": "text/event-stream"})

        original_client = httpx.AsyncClient
        with patch.object(main.httpx, "AsyncClient", side_effect=lambda **options: original_client(transport=httpx.MockTransport(response), **options)):
            created = self.client.post("/api/runs", json={"novel_id": "novel-moon", "prompt": "写一个新的片段", "roles": ["planner", "world", "writer", "editor"]})
            run = self.wait_for_run(created.json()["id"])
        self.assertEqual(run["status"], "completed")
        self.assertEqual(len(requests), 4)
        self.assertTrue(all(request["stream"] for request in requests))
        self.assertIn("第1位 Agent", requests[2]["messages"][1]["content"])
        self.assertIn("第3位 Agent", requests[3]["messages"][1]["content"])
        applied = self.client.post(f"/api/runs/{run['id']}/apply")
        self.assertEqual(applied.json()["kind"], "chapter")
        chapters = self.client.get("/api/novels/novel-moon").json()["chapters"]
        self.assertEqual(len(chapters), 4)
        self.assertEqual(chapters[-1]["content"], run["tasks"][2]["output"])
        self.assertEqual(chapters[-1]["status"], "草稿")

    def assert_incomplete_model_run_is_not_applied(self, api_format, streaming, response):
        result = self.client.put("/api/settings", json={
            "base_url": "https://model.example/v1", "model": "test-model", "api_key": "test-secret",
            "api_format": api_format, "streaming": streaming, "daily_goal": 1600,
        })
        self.assertEqual(result.status_code, 200)
        before = self.client.get("/api/novels/novel-moon").json()["chapters"]
        requests = []

        def respond(request):
            requests.append(request)
            return response

        original_client = httpx.AsyncClient
        with patch.object(main.httpx, "AsyncClient", side_effect=lambda **options: original_client(transport=httpx.MockTransport(respond), **options)):
            created = self.client.post("/api/runs", json={"novel_id": "novel-moon", "prompt": "仅完整结果可供作者采用", "roles": ["writer", "editor"]})
            self.assertEqual(created.status_code, 201)
            run = self.wait_for_run(created.json()["id"])
        self.assertEqual(len(requests), 1)
        self.assertEqual(run["status"], "failed")
        self.assertEqual([task["status"] for task in run["tasks"]], ["failed", "skipped"])
        self.assertTrue(all(not task["output"] for task in run["tasks"]))
        self.assertNotIn("private-provider-detail", json.dumps(run))
        self.assertNotIn("partial-model-output", json.dumps(run))
        self.assertNotIn("test-secret", json.dumps(run))
        self.assertEqual(self.client.post(f"/api/runs/{run['id']}/apply").status_code, 409)
        self.assertEqual(self.client.get("/api/novels/novel-moon").json()["chapters"], before)

    def test_responses_interrupted_stream_never_creates_an_applyable_output(self):
        for terminal in ("", '\ndata: {"type":"response.incomplete","response":{"status":"incomplete"}}\n'):
            with self.subTest(terminal=bool(terminal)):
                response = httpx.Response(200, text='data: {"type":"response.output_text.delta","delta":"partial-model-output"}\n' + terminal)
                self.assert_incomplete_model_run_is_not_applied("responses", True, response)

    def test_chat_interrupted_or_truncated_stream_never_creates_an_applyable_output(self):
        for terminal in ("", '\ndata: {"choices":[{"delta":{},"finish_reason":"length"}]}\ndata: [DONE]\n'):
            with self.subTest(terminal=bool(terminal)):
                response = httpx.Response(200, text='data: {"choices":[{"delta":{"content":"partial-model-output"}}]}\n' + terminal)
                self.assert_incomplete_model_run_is_not_applied("chat_completions", True, response)

    def test_responses_incomplete_nonstream_never_creates_an_applyable_output(self):
        response = httpx.Response(200, json={"status": "incomplete", "output_text": "partial-model-output", "incomplete_details": {"reason": "max_output_tokens"}, "error": {"message": "private-provider-detail"}})
        self.assert_incomplete_model_run_is_not_applied("responses", False, response)

    def test_chat_filtered_nonstream_never_creates_an_applyable_output(self):
        response = httpx.Response(200, json={"choices": [{"message": {"content": "partial-model-output"}, "finish_reason": "content_filter"}]})
        self.assert_incomplete_model_run_is_not_applied("chat_completions", False, response)

    def test_model_errors_and_cancellation_are_recorded(self):
        self.configure_model()
        original_client = httpx.AsyncClient
        with patch.object(main.httpx, "AsyncClient", side_effect=lambda **options: original_client(transport=httpx.MockTransport(lambda request: httpx.Response(401)), **options)):
            created = self.client.post("/api/runs", json={"novel_id": "novel-moon", "prompt": "检查失败状态", "roles": ["planner", "writer"]})
            run = self.wait_for_run(created.json()["id"])
        self.assertEqual(run["status"], "failed")
        self.assertEqual(run["tasks"][1]["status"], "skipped")
        self.assertIn("401", run["tasks"][0]["error"])

        async def slow_response(request):
            await asyncio.sleep(0.1)
            return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"迟到的结果"}}]}\ndata: [DONE]\n', headers={"content-type": "text/event-stream"})

        with patch.object(main.httpx, "AsyncClient", side_effect=lambda **options: original_client(transport=httpx.MockTransport(slow_response), **options)):
            created = self.client.post("/api/runs", json={"novel_id": "novel-moon", "prompt": "检查取消状态", "roles": ["planner", "writer"]})
            run_id = created.json()["id"]
            cancelled = self.client.post(f"/api/runs/{run_id}/cancel").json()
            self.assertEqual(cancelled["status"], "cancelled")
            time.sleep(0.15)
            result = self.client.get(f"/api/runs/{run_id}").json()
            self.assertEqual(result["status"], "cancelled")
            self.assertTrue(all(not task["output"] for task in result["tasks"]))

    def test_archive_restore_validation_and_key_retention(self):
        self.assertEqual(self.client.post("/api/novels", json={"title": "   "}).status_code, 422)
        self.assertEqual(self.client.get("/api/novels/missing").status_code, 404)
        archived = self.client.patch("/api/novels/novel-moon", json={"archived": True}).json()
        self.assertEqual(archived["archived"], 1)
        restored = self.client.patch("/api/novels/novel-moon", json={"archived": False}).json()
        self.assertEqual(restored["chapter_count"], 3)
        self.configure_model()
        changed = self.client.put("/api/settings", json={"base_url": "https://model.example/v1", "model": "test-model", "daily_goal": 1700})
        self.assertTrue(changed.json()["has_key"])
        self.assertEqual(changed.json()["daily_goal"], 1700)


if __name__ == "__main__":
    unittest.main()
