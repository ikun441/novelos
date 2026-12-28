import json
import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

from sqlalchemy import select

from backend import test_blueprint_adoption
from backend.app.models import CharacterDomainVersion, CharacterRelationship
from backend.app.repositories.writing import AuditRepository
from backend.app.schemas.blueprints import STAGES
from backend.app.services.blueprint_entries import parse_entries
from backend.app.services.blueprint_runtime import INSTRUCTIONS


def relationship(left="叶舟", right="陈星", kind="师徒"):
    return f"## 人物关系｜{kind}\n人物甲：{left}\n人物乙：{right}"


class RelationshipEntryTests(unittest.TestCase):
    def test_strict_relationship_sections_keep_direction_ignore_fences_and_supply_defaults(self):
        source = (
            "## 角色｜叶舟\n身份：师父\n## 人物关系 | 师徒\r\n  人物甲: 叶舟 \r\n"
            "~~~~示例\n## 伪造人物\n人物乙：假名\n是否公开：是\n~~~~\n人物乙：陈星\n"
            "```md\n## 人物关系｜仇敌\n关系强度：1\n```\n\n## 陈星\n身份：徒弟"
        )
        items, warnings = parse_entries({"characters": source})
        self.assertEqual(warnings, [])
        self.assertEqual([(item["kind"], item["name"]) for item in items], [
            ("角色", "叶舟"), ("人物关系", "师徒"), ("角色", "陈星"),
        ])
        self.assertEqual(items[1]["stage"], "characters")
        self.assertEqual(items[1]["fields"], {"人物甲": "叶舟", "人物乙": "陈星", "关系强度": "50", "是否公开": "否"})
        self.assertEqual([items[0]["key"], items[2]["key"]], ["characters-1", "characters-3"])
        for label in ("## 人物关系｜师徒", "人物甲：", "人物乙：", "甲方认知：", "乙方认知：", "关系强度：",
                      "是否公开：", "开始时间：", "变化原因："):
            self.assertIn(label, INSTRUCTIONS["characters"])

    def test_ambiguous_invalid_and_mislabelled_sections_never_become_people(self):
        invalid = [
            "## 人物关系\n正文", "## 人物关系：师徒\n正文", "## 人物关系｜\n人物甲：叶舟\n人物乙：陈星",
            "## 师徒\n人物甲：叶舟\n人物乙：陈星", "## 人物关系｜师徒\n人物甲：叶舟\n~~~\n人物乙：陈星\n~~~",
            "## 人物关系｜师徒\n人物乙：陈星", relationship(" Alice ", "ALICE"), relationship("叶舟", "叶舟"),
            relationship(kind="类" * 61), relationship(kind="师\x00徒"), relationship("叶舟、人物乙：陈星"),
            relationship(right=" "), relationship(right="陈\x00星"),
            "## 角色｜误标\n  甲方认知：徒弟", "## 错误\n身份：书生\n- 变化原因：相识",
            "## 角色｜误标\n\t是否公开：是", "## 错误\n关系强度：50",
        ]
        invalid.extend(relationship() + "\n" + line for line in (
            "未支持的多余文字", "职业：剑客", "### 说明", "人物甲：叶舟", "变化原因：   ", "是否公开：真",
            "甲方认知：知道\n甲方认知：知道", "甲方认知：老师 乙方认知：学生", "关系强度：5\n关系强度：6",
            "结束时间：昨日", "关系强度：-1", "关系强度：101", "关系强度：1.0", "关系强度：１", "关系强度：+3",
        ))
        for source in invalid:
            with self.subTest(source=source):
                items, warnings = parse_entries({"characters": source + "\n## 留下\n合法人物"})
                self.assertEqual([item["name"] for item in items], ["留下"])
                self.assertEqual(len(warnings), 1)
                self.assertIn("跳过", warnings[0])
        for stage in ("world", "plot"):
            items, warnings = parse_entries({stage: relationship()})
            self.assertEqual(items, [])
            self.assertTrue(warnings)

    def test_exact_limits_and_overflow(self):
        fields = {"人物甲": "甲" * 80, "人物乙": "乙" * 80, "甲方认知": "甲" * 1000, "乙方认知": "乙" * 1000,
                  "开始时间": "时" * 120, "变化原因": "因" * 1500, "关系强度": "100", "是否公开": "是"}
        source = "## 人物关系｜" + "类" * 60 + "\n" + "\n".join(f"{label}：{value}" for label, value in fields.items())
        items, warnings = parse_entries({"characters": source})
        self.assertEqual(warnings, [])
        self.assertEqual(items[0]["fields"], fields)
        for label, value in fields.items():
            with self.subTest(label=label):
                invalid = source.replace(f"{label}：{value}", f"{label}：{value}长")
                items, warnings = parse_entries({"characters": invalid})
                self.assertEqual(items, [])
                self.assertIn(label, warnings[0])
                self.assertNotIn(value + "长", warnings[0])


class BlueprintRelationshipTests(unittest.TestCase):
    def setUp(self):
        self.api = test_blueprint_adoption.BlueprintAdoptionTests()
        self.addCleanup(self.api.doCleanups)
        self.api.setUp()
        self.url = self.api.adoption
        self.relations = self.api.book + "/character-relationships"

    def person(self, name, book=None, kind="角色"):
        return self.api.post((book or self.api.book) + "/entities", {
            "kind": kind, "name": name, "content": "人物原稿", "status": "已确认",
        }, 201)["id"]

    def history(self, identifier):
        return self.api.get(f"/api/characters/{identifier}/history?record_type=relationship")

    def test_selected_relationship_creates_history_for_both_without_leaking_notes_or_creating_people(self):
        left, right = self.person("叶舟"), self.person("陈星")
        before = self.api.records()
        notes = {"甲方认知": "甲方密文", "乙方认知": "乙方密文", "开始时间": "时间密文", "变化原因": "原因密文"}
        body = relationship() + "\n关系强度：0\n是否公开：是\n" + "\n".join(f"{label}：{value}" for label, value in notes.items())
        preview = self.api.publish(characters=body + "\n## 另一个人\n不勾选")
        self.assertEqual(self.api.preview(), preview)
        item, other = preview["items"]
        self.assertEqual(other["key"], "characters-2")
        self.assertIsNone(item["blocked"])
        self.assertEqual(item["fields"], notes | {"人物甲": "叶舟", "人物乙": "陈星", "关系强度": "0", "是否公开": "是"})
        key = item["key"]
        self.assertLessEqual(len(key), 80)
        for value in (left, right, "叶舟", "陈星", "师徒", "密文"):
            self.assertNotIn(value, key)
        self.assertEqual(self.api.get(self.relations), [])
        request = self.api.selection(preview, key)
        for invalid in ({"keys": ["characters-1"]}, {"keys": [key, key]}, {"confirm_create": False},
                        {"left_character_id": right}, {"fields": item["fields"]}, {"keys": [key + "x"]}):
            self.api.post(self.url, request | invalid, 422)
        result = self.api.post(self.url, request)
        record, = self.api.get(self.relations)
        self.assertEqual(result["created"], [{"key": key, "kind": "人物关系", "name": "师徒", "id": record["id"]}])
        self.assertEqual(self.api.records(), before)
        self.assertEqual(self.api.get(self.api.url), self.api.blueprint)
        expected = {
            "novel_id": self.api.novel, "left_character_id": left, "right_character_id": right, "relation_type": "师徒",
            "left_perception": "甲方密文", "right_perception": "乙方密文", "strength": 0, "is_public": True,
            "start_story_time": "时间密文", "change_reason": "原因密文", "status": "active", "revision": 1,
        }
        for identifier in (left, right):
            version, = self.history(identifier)
            self.assertEqual(version["record_id"], record["id"])
            self.assertEqual(version["reason"], "原因密文")
            for data in (version["snapshot"], record):
                self.assertEqual({field: data[field] for field in expected}, expected)
        raw = self.api.audit()
        for action in ("character.relationship_created", "blueprint.adopted"):
            self.assertEqual(sum(event["action"] == action for event in raw), 1)
        for events in (raw, self.api.get("/api/audit-events"), self.api.get(f"/api/audit-events?novel_id={self.api.novel}")):
            self.assertNotIn("密文", json.dumps(events, ensure_ascii=False))
        self.api.post(self.url, request, 409)
        self.assertEqual(self.api.audit(), raw)

    def test_missing_ambiguous_and_foreign_people_require_refresh_not_implicit_creation(self):
        other = self.api.post("/api/novels", {"title": "另一本书"}, 201)["id"]
        other_book = f"/api/novels/{other}"
        self.person("叶舟", other_book)
        self.person("陈星", other_book)
        self.person("陈星", kind="地点")
        self.person("叶舟")
        preview = self.api.publish(characters="## 陈星\n新人\n" + relationship())
        person, missing = preview["items"]
        self.assertIn("人物乙", missing["blocked"])
        self.assertIn("建档", missing["blocked"])
        self.assertIn("刷新", missing["blocked"])
        self.assertIsNone(person["blocked"])
        request = self.api.selection(preview, missing["key"])
        wrong = self.url.replace(self.api.book, other_book)
        self.api.get(wrong, 404)
        self.api.post(wrong, request, 404)
        self.api.post(self.url, self.api.selection(preview, person["key"], missing["key"]), 409)
        self.assertEqual(len(self.api.records()[0]), 2)
        self.api.post(self.url, self.api.selection(preview, person["key"]))
        self.api.post(self.url, request, 409)
        available = self.api.preview()["items"][1]
        self.assertIsNone(available["blocked"])
        self.assertNotEqual(missing["key"], available["key"])
        self.person(" 陈星 ")
        ambiguous = self.api.preview()["items"][1]
        self.assertIn("人物乙", ambiguous["blocked"])
        self.assertIn("同名", ambiguous["blocked"])
        self.assertIn("刷新", ambiguous["blocked"])
        for item in (available, ambiguous):
            self.api.post(self.url, self.api.selection(preview, item["key"]), 409)
        self.assertEqual(self.api.get(self.relations), [])
        self.assertEqual(self.api.get(other_book + "/character-relationships"), [])

    def test_duplicate_and_active_reverse_pairs_block_but_other_types_and_pairs_are_independent(self):
        left, right, third = self.person("叶舟"), self.person("陈星"), self.person("舟遥")
        active = self.api.post(self.relations, {
            "left_character_id": right, "right_character_id": left, "relation_type": "Rival",
        }, 201)
        historical = self.api.post(self.relations, {
            "left_character_id": third, "right_character_id": left, "relation_type": "师徒",
            "status": "historical", "end_story_time": "昔日",
        }, 201)
        preview = self.api.publish(characters="\n".join([
            relationship(), relationship("陈星", "叶舟"), relationship(kind="RIVAL"),
            relationship("叶舟", "舟遥"), relationship("陈星", "舟遥"), relationship(kind="同乡"),
        ]))
        blocked, allowed = preview["items"][:3], preview["items"][3:]
        for item in blocked:
            self.assertTrue(item["blocked"])
            self.api.post(self.url, self.api.selection(preview, item["key"]), 409)
        self.assertTrue(all(not item["blocked"] for item in allowed))
        keys = [item["key"] for item in allowed]
        result = self.api.post(self.url, self.api.selection(preview, *keys))
        self.assertEqual([item["key"] for item in result["created"]], keys)
        rows = self.api.get(self.relations)
        self.assertIn(active, rows)
        self.assertIn(historical, rows)
        created = [row for row in rows if row["id"] not in (active["id"], historical["id"])]
        self.assertCountEqual([(row["left_character_id"], row["right_character_id"], row["relation_type"]) for row in created],
                              [(left, third, "师徒"), (right, third, "师徒"), (left, right, "同乡")])
        self.assertTrue(all(row["strength"] == 50 and row["is_public"] is False for row in created))

    def test_separate_selections_only_expire_the_exact_pair_and_type(self):
        self.person("叶舟")
        self.person("陈星")
        self.person("舟遥")
        self.person("师徒")
        preview = self.api.publish(characters="\n".join([
            relationship(), relationship("叶舟", "舟遥"), relationship("陈星", "叶舟", "同乡"),
        ]))
        self.assertTrue(all(item["blocked"] is None for item in preview["items"]))
        for index, item in enumerate(preview["items"]):
            current = self.api.preview()["items"]
            self.assertEqual(current[index:], preview["items"][index:])
            self.assertTrue(all(previous["blocked"] for previous in current[:index]))
            self.api.post(self.url, self.api.selection(preview, item["key"]))
        self.assertEqual(len(self.api.get(self.relations)), 3)
        self.assertEqual(len(self.api.records()[0]), 4)

    def test_endpoint_edits_deletion_and_same_name_replacement_expire_old_bindings(self):
        left, right = self.person("叶舟"), self.person("陈星")
        preview = self.api.publish(world="## 灯塔\n不能提前写入", characters=relationship())
        world, item = preview["items"]
        request = self.api.selection(preview, world["key"], item["key"])
        response = self.api.client.put(f"/api/entities/{left}", json={
            "name": "叶舟", "kind": "角色", "content": "同名修改", "revision": 1,
        })
        self.assertEqual(response.status_code, 200, response.text)
        updated = self.api.preview()["items"][1]
        self.assertNotEqual(updated["key"], item["key"])
        self.api.post(self.url, request, 409)
        second = self.api.selection(preview, world["key"], updated["key"])
        self.assertEqual(self.api.client.delete(f"/api/entities/{right}").status_code, 204)
        self.api.post(self.url, second, 409)
        replacement = self.person("陈星")
        self.api.post(self.url, second, 409)
        self.assertEqual(self.api.get(self.relations), [])
        self.assertEqual(len(self.api.records()[0]), 2)
        new = self.api.preview()["items"][1]
        self.assertNotEqual(new["key"], updated["key"])
        self.api.post(self.url, self.api.selection(preview, new["key"]))
        self.assertEqual(self.api.get(self.relations)[0]["right_character_id"], replacement)

    def test_keys_cannot_transfer_between_books_publications_or_draft_revisions(self):
        self.person("叶舟")
        self.person("陈星")
        preview = self.api.publish(characters=relationship())
        key = preview["items"][0]["key"]
        request = self.api.selection(preview, key)
        other = self.api.post("/api/novels", {"title": "同名异书"}, 201)["id"]
        book = f"/api/novels/{other}"
        self.person("叶舟", book)
        self.person("陈星", book)
        editor, writer = [self.api.post("/api/agent-studio/agents", {
            "novel_id": other, "name": name, "role": "planner", "system_prompt": "测试",
        }, 201)["id"] for name in ("主编", "编剧")]
        blueprint = self.api.post(book + "/blueprints", {
            "name": "副本", "idea": "另一部作品", "profiles": {stage: editor if stage == "review" else writer for stage in STAGES},
        }, 201)
        url = f"{book}/blueprints/{blueprint['id']}"
        edited = self.api.client.put(url + "/modules/characters", json={
            "revision": blueprint["revision"], "content": relationship(), "decision": "accepted",
        })
        self.assertEqual(edited.status_code, 200, edited.text)
        self.api.post(url + "/publish", {"revision": edited.json()["revision"], "stages": ["characters"], "confirm_publish": True})
        other_preview = self.api.get(url + "/adoption")
        self.assertEqual(self.api.selection(other_preview, key), request)
        self.api.post(url + "/adoption", request, 409)
        self.assertEqual(self.api.get(book + "/character-relationships"), [])
        self.api.edit("characters", "## 草稿\n不是正式版")
        current = self.api.preview()
        self.api.post(self.url, request, 409)
        self.api.post(self.url, self.api.selection(current, key), 409)
        current_key = current["items"][0]["key"]
        self.api.post(self.url, self.api.selection(current, current_key) | {"published_revision": current["revision"]}, 409)
        latest = self.api.publish(characters=relationship())
        self.api.post(self.url, self.api.selection(latest, current_key), 409)
        self.assertEqual(self.api.get(self.relations), [])

    def test_late_active_conflict_and_replay_after_deletion_require_new_preview(self):
        left, right = self.person("叶舟"), self.person("陈星")
        preview = self.api.publish(characters=relationship())
        first = self.api.selection(preview, preview["items"][0]["key"])
        manual = self.api.post(self.relations, {
            "left_character_id": right, "right_character_id": left, "relation_type": "师徒",
        }, 201)
        blocked = self.api.preview()["items"][0]
        self.assertTrue(blocked["blocked"])
        self.api.post(self.url, first, 409)
        self.assertEqual(self.api.get(self.relations), [manual])
        self.assertEqual(self.api.client.delete(f"/api/character-relationships/{manual['id']}?revision=1").status_code, 204)
        self.api.post(self.url, first, 409)
        self.api.post(self.url, self.api.selection(preview, blocked["key"]), 409)
        fresh = self.api.selection(preview, self.api.preview()["items"][0]["key"])
        created, = self.api.post(self.url, fresh)["created"]
        self.assertEqual(self.api.client.delete(f"/api/character-relationships/{created['id']}?revision=1").status_code, 204)
        self.api.post(self.url, fresh, 409)
        self.assertEqual(self.api.get(self.relations), [])
        self.assertIsNone(self.api.preview()["items"][0]["blocked"])

    def test_concurrent_overlapping_batches_create_one_relationship_and_only_winning_side_effects(self):
        left, right = self.person("叶舟"), self.person("陈星")
        preview = self.api.publish(world="## 东港\n东\n## 西港\n西", characters=relationship())
        east, west, item = preview["items"]
        barrier = Barrier(2)

        def submit(place):
            request = self.api.selection(preview, place["key"], item["key"])
            barrier.wait(timeout=10)
            return self.api.client.post(self.url, json=request)

        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(submit, (east, west)))
        self.assertCountEqual([response.status_code for response in responses], [200, 409])
        winner, = [response.json() for response in responses if response.is_success]
        self.assertCountEqual([row["name"] for row in self.api.records()[0]], ["叶舟", "陈星", winner["created"][0]["name"]])
        self.assertEqual(len(self.api.get(self.relations)), 1)
        for identifier in (left, right):
            self.assertEqual(len(self.history(identifier)), 1)
        for action in ("character.relationship_created", "blueprint.adopted"):
            self.assertEqual(sum(event["action"] == action for event in self.api.audit()), 1)

    def test_late_failure_rolls_back_history_relationship_ordinary_rows_and_audit_then_allows_retry(self):
        left, right = self.person("叶舟"), self.person("陈星")
        preview = self.api.publish(world="## 雾港\n地点", characters=relationship(), plot="## 寻人\n剧情线")
        request = self.api.selection(preview, *(item["key"] for item in preview["items"]))
        before = self.api.state()
        original = AuditRepository.record

        def fail_after_flush(repository, action, *args, **kwargs):
            original(repository, action, *args, **kwargs)
            if action == "blueprint.adopted":
                session = repository.session
                session.flush()
                self.assertEqual(len(session.scalars(select(CharacterRelationship).where(
                    CharacterRelationship.novel_id == self.api.novel,
                )).all()), 1)
                self.assertCountEqual(session.scalars(select(CharacterDomainVersion.character_id).where(
                    CharacterDomainVersion.record_type == "relationship",
                    CharacterDomainVersion.character_id.in_([left, right]),
                )), [left, right])
                raise sqlite3.OperationalError("模拟整批审计失败")

        with patch.object(AuditRepository, "record", fail_after_flush):
            self.api.post(self.url, request, 503)
        self.assertEqual(self.api.state(), before)
        self.assertEqual(self.api.get(self.relations), [])
        self.assertEqual(self.history(left) + self.history(right), [])
        self.assertEqual(self.api.preview(), preview)
        self.assertEqual(len(self.api.post(self.url, request)["created"]), 3)
