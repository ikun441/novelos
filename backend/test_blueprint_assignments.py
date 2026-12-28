import json
import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

from sqlalchemy import select

from backend import main, test_blueprint_adoption
from backend.app.models import CharacterDomainVersion, Entity, StoryEventReference, StoryPlotNodeReference
from backend.app.repositories.writing import AuditRepository
from backend.app.services.blueprint_entries import parse_entries


def assignment(name="夜航", body="剧情节点：偏航\n人物出场：叶舟\n故事事件：熄灯"):
    return f"## 章节分配｜{name}\n{body}"


class AssignmentEntryTests(unittest.TestCase):
    def test_only_explicit_assignment_sections_can_add_links(self):
        body = " 剧情节点 : 偏航、 失联\r\n~~~\r\n人物出场：不应出现\r\n~~~\r\n人物出场：叶舟、 沈默\r\n故事事件：熄灯"
        section = assignment("夜航", body)
        items, warnings = parse_entries({"chapters": section})
        self.assertEqual(warnings, [])
        self.assertEqual(items, [{"key": "chapters-1", "stage": "chapters", "kind": "章节分配", "name": "夜航",
                                  "content": body, "blocked": None,
                                  "fields": {"剧情节点": "偏航、失联", "人物出场": "叶舟、沈默", "故事事件": "熄灯"}}])
        for other in ("plot", "world", "characters", "review", "concept"):
            self.assertEqual(parse_entries({other: section})[0], [])
        self.assertEqual(parse_entries({"chapters": "~~~~\n" + section + "\n~~~~"})[0], [])
        self.assertEqual(parse_entries({"chapters": "## 章节｜夜航\n摘要：回港\n" + body})[0], [])

    def test_bad_fields_are_isolated_without_authorizing_partial_assignments(self):
        invalid = [assignment(""), assignment("章" * 121), assignment("章\x00节"), assignment("人物出场：章"),
                   "## 章节分配 夜航\n人物出场：叶舟", "## 章节分配｜夜航\n~~~\n人物出场：叶舟\n~~~"]
        invalid.extend(assignment(body=body) for body in (
            "", "人物出场： ", "人物出场：甲、甲", "剧情节点：A、 a", "故事事件：同、", "人物出场：甲，乙", "人物出场：甲,乙",
            "人物出场：人\x00物", "人物出场：" + "甲" * 81, "剧情节点：" + "甲" * 161, "故事事件：" + "甲" * 161,
            "人物出场：甲\n人物出场：乙", "人物出场：甲 故事事件：重逢", "剧情节点：偏航\n    额外说明", "故事事件：偏航\n摘要：偷渡",
            "人物出场：甲\n正文：原文", "人物出场：甲\n实际出场：是", "章节：夜航", "事件：灯灭", "人物：甲", "状态：已完成",
            "剧情节点：" + "、".join(str(index) for index in range(50)) + "\n故事事件：偏航",
        ))
        for section in invalid:
            with self.subTest(section=section[:30]):
                entries, warnings = parse_entries({"chapters": section + "\n## 分卷｜保留"})
                self.assertEqual([(item["key"], item["kind"]) for item in entries], [("chapters-2", "分卷")])
                self.assertEqual(len(warnings), 1)
        names = "、".join(str(index) for index in range(48))
        record = assignment("章" * 120, f"剧情节点：{names}\n人物出场：" + "甲" * 80 + "\n故事事件：" + "乙" * 160)
        self.assertEqual(parse_entries({"chapters": record})[1], [])


class AssignmentTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.multiple(main, NOVELS=(), NOTES=()))
        self.enterContext(patch.object(main.SECRET_STORE, "get", side_effect=AssertionError("不得访问密钥")))
        self.enterContext(patch.object(main, "generate_text", side_effect=AssertionError("不得调用外部模型")))
        self.api = test_blueprint_adoption.BlueprintAdoptionTests()
        self.addCleanup(self.api.doCleanups)
        self.api.setUp()
        self.book = self.api.book
        self.path = self.api.adoption

    def entity(self, name="叶舟", kind="角色", status="已确认", book=None):
        return self.api.post((book or self.book) + "/entities", {
            "name": name, "kind": kind, "status": status, "content": "档案私有说明",
        }, 201)["id"]

    def chapter(self, name="夜航", book=None):
        return self.api.post((book or self.book) + "/chapters", {"title": name, "content": "作者原稿"}, 201)["id"]

    def setup_targets(self, book=None):
        book = book or self.book
        chapter = self.chapter(book=book)
        hero = self.entity(book=book)
        refs = [{"target_type": "entity", "target_id": hero, "relation": "原有人物", "evidence": "作者证据"}]
        node = self.api.post(book + "/plot-nodes", {
            "title": "偏航", "summary": "旧摘要", "status": "已完成", "references": refs,
        }, 201)
        event = self.api.post(book + "/story-events", {
            "title": "熄灯", "world_time": "昨夜", "world_time_order": 4, "narrative_mode": "flashback", "references": refs,
        }, 201)
        return chapter, hero, node, event

    def request(self, preview, *items):
        return self.api.selection(preview, *(item["key"] for item in (items or preview["items"]))) | {"confirm_assignments": True}

    def state(self):
        package = self.api.get(self.book + "/backup")
        package.pop("exported_at")
        return package, [event for event in self.api.audit() if event["action"] != "backup.exported"]

    def appearances(self, hero):
        return self.api.get(f"/api/characters/{hero}/appearances")

    def test_author_must_confirm_assignment_and_existing_chapter_is_not_edited(self):
        chapter, hero, node, event = self.setup_targets()
        before = self.api.get(self.book)
        original = self.api.get(f"/api/chapters/{chapter}/history")
        preview = self.api.publish(chapters=assignment())
        item, = preview["items"]
        self.assertIsNone(item["blocked"])
        self.assertRegex(item["key"], r"^assignment-[a-f0-9]{64}$")
        self.assertNotIn("作者证据", json.dumps(preview, ensure_ascii=False))
        request = self.request(preview)
        for wrong in ({"confirm_assignments": False}, {"confirm_assignments": 1}, {"confirm_assignments": "true"},
                      {"confirm_create": False}, {"appearance_type": "actual"}, {"chapter_id": chapter}, {"keys": ["chapters-1"]}):
            self.api.post(self.path, request | wrong, 422)
        self.api.post(self.path, self.api.selection(preview, item["key"]), 422)
        self.assertEqual(self.appearances(hero), [])
        created, = self.api.post(self.path, request)["created"]
        self.assertEqual(created, {"id": chapter, "key": item["key"], "name": "夜航", "kind": "章节分配"})
        self.assertEqual(self.api.get(self.book)["chapters"], before["chapters"])
        self.assertEqual(self.api.get(f"/api/chapters/{chapter}/history"), original)
        self.assertEqual(self.api.get(self.book)["entities"], before["entities"])
        planned, = self.appearances(hero)
        self.assertEqual((planned["appearance_type"], planned["chapter_id"], planned["revision"], planned["summary"],
                          planned["event_entity_id"]), ("planned", chapter, 1, "", None))
        for target, path in ((node, "plot-nodes"), (event, "story-events")):
            changed = self.api.get(f"/api/{path}/" + target["id"])
            original_ref, = target["references"]
            self.assertIn(original_ref, changed["references"])
            for key in target.keys() - {"revision", "references", "updated_at"}:
                self.assertEqual(changed[key], target[key], key)
            self.assertEqual(changed["revision"], 2)
            ref, = [row for row in changed["references"] if row["target_type"] == "chapter"]
            self.assertEqual((ref["target_id"], ref["relation"], ref["evidence"]), (chapter, "计划章节", ""))
        history, = self.api.get("/api/plot-nodes/" + node["id"] + "/history")
        self.assertEqual(history["revision"], 1)
        self.assertEqual(self.api.get(self.api.url), self.api.blueprint)
        with main.unit_of_work() as work:
            version, = work.session.scalars(select(CharacterDomainVersion).where(CharacterDomainVersion.record_type == "appearance"))
            self.assertEqual(json.loads(version.snapshot_json)["chapter_id"], chapter)
        self.api.post(self.path, request, 409)
        self.assertIn("已有", self.api.preview()["items"][0]["blocked"])
        self.assertEqual(self.appearances(hero), [planned])
        audit = json.dumps(self.api.audit(), ensure_ascii=False)
        for private in ("作者证据", "作者原稿", "档案私有说明", item["key"]):
            self.assertNotIn(private, audit)

    def test_each_type_requires_a_unique_same_book_target_before_selection(self):
        other = "/api/novels/" + self.api.post("/api/novels", {"title": "其他作品"}, 201)["id"]
        self.setup_targets(other)
        self.entity(kind="地点")
        self.entity(status="已归档")
        preview = self.api.publish(chapters=assignment())
        for field, create in (
            ("章节", self.chapter), ("剧情节点", lambda: self.api.post(self.book + "/plot-nodes", {"title": "偏航"}, 201)),
            ("人物出场", self.entity), ("故事事件", lambda: self.api.post(self.book + "/story-events", {"title": "熄灯"}, 201)),
        ):
            self.assertIn(field + "：", preview["items"][0]["blocked"])
            create()
            self.api.post(self.path, self.request(preview), 409)
            preview = self.api.preview()
        self.assertIsNone(preview["items"][0]["blocked"])
        self.api.post(self.book + "/story-events", {"title": " 熄灯 "}, 201)
        self.api.post(self.path, self.request(preview), 409)
        self.assertIn("同名", self.api.preview()["items"][0]["blocked"])
        self.assertFalse(any(row["target_type"] == "chapter" for event in self.api.get(other + "/story-events") for row in event["references"]))

    def test_chapter_and_assignment_can_be_published_together_but_not_implicitly_adopted(self):
        hero = self.entity()
        preview = self.api.publish(chapters="## 章节｜夜航\n摘要：舟行。\n" + assignment(body="人物出场：叶舟"))
        draft, assignment_item = preview["items"]
        self.assertIn("先建档", assignment_item["blocked"])
        self.api.post(self.path, self.request(preview), 409)
        self.api.post(self.path, self.request(preview, draft), 422)
        self.api.post(self.path, self.api.selection(preview, draft["key"]))
        self.assertEqual(self.appearances(hero), [])
        updated = self.api.preview()
        self.assertIsNone(updated["items"][1]["blocked"])
        self.api.post(self.path, self.request(updated, updated["items"][1]))
        self.assertEqual(len(self.appearances(hero)), 1)
        duplicates = self.api.publish(chapters=assignment() + "\n" + assignment(body="人物出场：叶舟"))
        self.assertTrue(all("多组" in item["blocked"] for item in duplicates["items"]))

    def test_planned_or_actual_appearance_blocks_duplicates_and_old_keys_after_deletion(self):
        chapter, hero = self.chapter(), self.entity()
        preview = self.api.publish(chapters=assignment(body="人物出场：叶舟"))
        for kind in ("planned", "actual"):
            history = self.api.post(f"/api/characters/{hero}/appearances", {"chapter_id": chapter, "appearance_type": kind}, 201)
            self.assertIn("已有", self.api.preview()["items"][0]["blocked"])
            self.assertEqual(self.api.client.delete("/api/character-appearances/" + history["id"] + "?revision=1").status_code, 204)
            self.api.post(self.path, self.request(preview), 409)
            preview = self.api.preview()
            self.assertIsNone(preview["items"][0]["blocked"])
        self.api.post(self.path, self.request(preview))
        self.assertEqual([row["appearance_type"] for row in self.appearances(hero)], ["planned"])

    def test_concurrent_target_edits_expire_the_whole_mixed_batch(self):
        chapter, hero, node, event = self.setup_targets()
        preview = self.api.publish(world="## 海图\n本批不得提前写入", chapters=assignment())
        for endpoint, method, values in (
            ("chapters/" + chapter, "PATCH", {"title": "夜航", "content": "新正文"}),
            ("entities/" + hero, "PUT", {"name": "叶舟", "kind": "角色", "content": "新身份"}),
            ("plot-nodes/" + node["id"], "PUT", {"title": "偏航", "summary": "新摘要"}),
            ("story-events/" + event["id"], "PUT", {"title": "熄灯", "world_time": "今夜"}),
        ):
            response = self.api.client.request(method, "/api/" + endpoint, json=values | {"revision": 1})
            self.assertEqual(response.status_code, 200, response.text)
            self.api.post(self.path, self.request(preview), 409)
            self.assertEqual(self.appearances(hero), [])
            self.assertEqual(len(self.api.get(self.book)["entities"]), 1)
            preview = self.api.preview()
        self.api.post(self.path, self.request(preview))
        self.assertEqual(len(self.appearances(hero)), 1)
        self.assertEqual(len(self.api.get(self.book)["entities"]), 2)

    def test_rename_replacement_and_ambiguous_chapters_invalidate_the_preview(self):
        chapter, hero = self.chapter(), self.entity()
        preview = self.api.publish(chapters=assignment(body="人物出场：叶舟"))
        changed = self.api.client.patch("/api/chapters/" + chapter, json={
            "title": "原章", "revision": 1, "content": "作者原稿",
        })
        self.assertEqual(changed.status_code, 200, changed.text)
        self.chapter()
        self.api.post(self.path, self.request(preview), 409)
        updated = self.api.preview()
        self.assertIsNone(updated["items"][0]["blocked"])
        self.chapter(" 夜航 ")
        self.api.post(self.path, self.request(updated), 409)
        self.assertIn("同名", self.api.preview()["items"][0]["blocked"])
        self.assertEqual(self.appearances(hero), [])

    def test_republishing_same_assignment_requires_a_fresh_selection(self):
        self.chapter()
        hero = self.entity()
        content = assignment(body="人物出场：叶舟")
        old = self.api.publish(chapters=content)
        current = self.api.publish(chapters=content + "\n## 分卷｜下一卷")
        item, volume = current["items"]
        self.api.post(self.path, self.request(old), 409)
        self.api.post(self.path, self.request(current, old["items"][0]), 409)
        self.api.post(self.path, self.api.selection(current, volume["key"]))
        self.assertEqual(self.appearances(hero), [])
        self.api.post(self.path, self.request(current, item))
        self.assertEqual(len(self.appearances(hero)), 1)

    def test_two_chapters_can_share_a_target_with_one_revision_and_history(self):
        first, hero, node, event = self.setup_targets()
        second = self.chapter("返航")
        preview = self.api.publish(chapters=assignment() + "\n" + assignment("返航"))
        response = self.api.post(self.path, self.request(preview, *reversed(preview["items"])))
        self.assertEqual([item["id"] for item in response["created"]], [second, first])
        self.assertCountEqual([row["chapter_id"] for row in self.appearances(hero)], [first, second])
        for target, path in ((node, "plot-nodes"), (event, "story-events")):
            updated = self.api.get("/api/" + path + "/" + target["id"])
            self.assertEqual(updated["revision"], 2)
            self.assertEqual(len(updated["references"]), 3)
        self.assertEqual(len(self.api.get("/api/plot-nodes/" + node["id"] + "/history")), 1)

    def test_two_simultaneous_confirmations_only_append_once(self):
        _, hero, _, _ = self.setup_targets()
        payload = self.request(self.api.publish(chapters=assignment()))
        barrier = Barrier(2)

        def submit(_):
            barrier.wait(timeout=10)
            return self.api.client.post(self.path, json=payload).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(pool.map(submit, range(2)), [200, 409])
        self.assertEqual(len(self.appearances(hero)), 1)

    def test_failing_last_audit_rolls_back_all_records_and_history(self):
        self.setup_targets()
        preview = self.api.publish(world="## 海图\n新设定", chapters=assignment() + "\n## 分卷｜新卷")
        before = self.state()
        original = AuditRepository.record

        def reject(repository, action, *args, **kwargs):
            original(repository, action, *args, **kwargs)
            if action == "blueprint.adopted":
                repository.session.flush()
                raise sqlite3.OperationalError("模拟最后一步失败")

        with patch.object(AuditRepository, "record", reject):
            self.api.post(self.path, self.request(preview), 503)
        self.assertEqual(self.state(), before)
        self.assertEqual(self.api.preview(), preview)
        self.assertEqual(len(self.api.post(self.path, self.request(preview))["created"]), 3)

    def test_aggregate_reference_limits_reject_the_entire_batch(self):
        _, hero, node, event = self.setup_targets()
        self.chapter("返航")
        with main.unit_of_work() as work:
            work.session.add_all(Entity(id=f"prior-{index}", name=f"地点{index}", kind="地点", content="",
                                        novel_id=self.api.novel, created_at=node["created_at"]) for index in range(198))
        for kind, maximum in (("剧情节点", 50), ("故事事件", 200)):
            with self.subTest(kind=kind):
                with main.unit_of_work() as work:
                    for index in range(maximum - 2):
                        common = {"target_type": "entity", "target_id": f"prior-{index}", "novel_id": self.api.novel,
                                  "relation": "原有关联", "evidence": ""}
                        if kind == "剧情节点":
                            work.session.add(StoryPlotNodeReference(id=f"ref-{index}", node_id=node["id"],
                                             created_at=node["created_at"], updated_at=node["updated_at"], **common))
                        else:
                            work.session.add(StoryEventReference(event_id=event["id"], **common))
                fields = "人物出场：叶舟\n" + ("剧情节点：偏航" if kind == "剧情节点" else "故事事件：熄灯")
                preview = self.api.publish(chapters=assignment(body=fields) + "\n" + assignment("返航", fields))
                self.assertTrue(all(item["blocked"] is None for item in preview["items"]))
                self.api.post(self.path, self.request(preview), 409)
                self.assertEqual(self.appearances(hero), [])
                self.api.post(self.path, self.request(preview, preview["items"][0]))
                self.assertIn("上限", self.api.preview()["items"][1]["blocked"])
                appearance, = self.appearances(hero)
                self.assertEqual(self.api.client.delete("/api/character-appearances/" + appearance["id"] + "?revision=1").status_code, 204)
