import json
import unittest

from sqlalchemy import select

from backend import main, test_timeline_lifecycle
from backend.app.models import AuditEvent
from backend.app.services.backups import build_archive


class TimelineLocationsTests(unittest.TestCase):
    def setUp(self):
        self.api = test_timeline_lifecycle.TimelineLifecycleTests()
        self.addCleanup(self.api.doCleanups)
        self.api.setUp()
        self.places = [self.api.entity("地点", name=name) for name in ("雾港", "岸城", "山谷", "灯塔")]

    def refs(self, *pairs):
        return [{"target_type": "entity", "target_id": identifier, "relation": relation, "evidence": "私密地理证据"} for relation, identifier in pairs]

    def move(self, title, order, origin=0, destination=1, **overrides):
        references = self.refs(("移动人物", self.api.hero), ("出发地点", self.places[origin]), ("到达地点", self.places[destination]))
        return self.api.event(title, order, **({"references": references} | overrides))

    def notices(self, book=None):
        return [item for item in self.api.report(book)["conflicts"] if item["code"].startswith(("movement_", "character_movement_", "character_location_", "character_event_locations_"))]

    def test_valid_moves_follow_world_time_not_creation_narrative_or_membership_order(self):
        self.move("返城", 4, 1, 2, narrative_order=0, narrative_mode="flashback", narrative_time="开篇回忆")
        self.move("离港", -2, 0, 1, narrative_order=8)
        self.assertEqual(self.notices(), [])

    def test_moving_people_also_receive_lifecycle_checks(self):
        self.api.event("出生", 0, "出生人物")
        self.api.event("死亡", 5, "死亡人物")
        before = self.move("出生前出发", -1)
        after = self.move("死亡后返城", 6, 1, 2)
        issues = self.api.life()
        self.assertEqual({item["code"] for item in issues}, {"character_event_before_birth", "character_event_after_death"})
        self.assertEqual({item["event_ids"][-1] for item in issues}, {before["id"], after["id"]})
        self.assertEqual(self.notices(), [])

    def test_movement_gap_is_a_review_warning_not_impossible_travel(self):
        first = self.move("离港", 0)
        second = self.move("登山", 4, 2, 3)
        issue, = self.notices()
        self.assertEqual((issue["severity"], issue["code"]), ("warning", "character_movement_gap"))
        self.assertEqual(issue["event_ids"], [first["id"], second["id"]])
        self.assertEqual(issue["current_values"], {"人物": "叶舟", "地点": "岸城、山谷"})
        self.assertIn("不据此判定无法到达", issue["message"])
        self.assertNotIn("私密地理证据", json.dumps(issue, ensure_ascii=False))
        self.assertNotIn("人物私密档案", json.dumps(issue, ensure_ascii=False))

    def test_incomplete_and_ambiguous_explicit_endpoints_are_not_chosen(self):
        cases = (
            (("移动人物", self.api.hero),),
            (("出发地点", self.places[0]), ("到达地点", self.places[1])),
            (("移动人物", self.api.hero), ("出发地点", self.places[0]), ("出发地点", self.places[1]), ("到达地点", self.places[2])),
            (("移动人物", self.api.hero), ("出发地点", self.places[0]), ("到达地点", self.places[1]), ("到达地点", self.places[2])),
        )
        codes = (
            {"movement_origin_missing", "movement_destination_missing"}, {"movement_actor_missing"},
            {"movement_origin_ambiguous"}, {"movement_destination_ambiguous"},
        )
        for index, (pairs, expected) in enumerate(zip(cases, codes, strict=True)):
            with self.subTest(index=index):
                event = self.api.event("不完整移动" + str(index), index, references=self.refs(*pairs))
                issues = [item for item in self.notices() if event["id"] in item["event_ids"]]
                self.assertEqual({item["code"] for item in issues}, expected)
                self.assertTrue(all(item["suggested_fields"] == ["references"] for item in issues))

    def test_missing_time_does_not_sort_as_zero_or_bridge_incomplete_movements(self):
        self.move("离港", -2)
        self.move("登山", 5, 2, 3)
        unknown = self.move("时刻未定", None, 1, 2, world_time="也许昨天")
        issue, = self.notices()
        self.assertEqual((issue["code"], issue["event_ids"], issue["suggested_fields"]), ("movement_time_missing", [unknown["id"]], ["world_time_order"]))

    def test_missing_endpoint_does_not_bridge_the_unknown_move(self):
        self.move("离港", -2)
        self.move("登山", 5, 2, 3)
        unknown = self.api.event("途中", 1, references=self.refs(("移动人物", self.api.hero), ("出发地点", self.places[1])))
        issue, = self.notices()
        self.assertEqual((issue["code"], issue["event_ids"]), ("movement_destination_missing", [unknown["id"]]))

    def test_same_order_movements_require_precision_and_reset_chain_comparison(self):
        self.move("离港", -2)
        first = self.move("左岸", 0, 1, 2)
        second = self.move("右岸", 0, 2, 1)
        self.move("登山", 5, 2, 3)
        issue, = self.notices()
        self.assertEqual(issue["code"], "character_movement_same_order")
        self.assertCountEqual(issue["event_ids"], [first["id"], second["id"]])

    def test_distinct_places_at_same_world_order_warn_without_flattening_location_hierarchy(self):
        records = [self.api.event("同刻行动" + str(index), 0, references=self.refs(("参与人物", self.api.hero), ("发生地点", self.places[index]))) for index in range(2)]
        self.api.event("同地描述", 0, references=self.refs(("参与人物", self.api.hero), ("发生地点", self.places[0])))
        self.api.event("稍后行动", 1, references=self.refs(("参与人物", self.api.hero), ("发生地点", self.places[2])))
        issue, = self.notices()
        self.assertEqual((issue["code"], issue["severity"]), ("character_location_same_order", "warning"))
        self.assertTrue({row["id"] for row in records}.issubset(issue["event_ids"]))
        self.assertIn("地点包含关系", issue["message"])

    def test_multi_location_event_remains_ambiguous_instead_of_assigning_each_actor_to_every_place(self):
        event = self.api.event("跨城场景", 0, references=self.refs(("参与人物", self.api.hero), ("发生地点", self.places[0]), ("发生地点", self.places[1])))
        issue, = self.notices()
        self.assertEqual((issue["code"], issue["event_ids"]), ("character_event_locations_ambiguous", [event["id"]]))

    def test_scope_and_kind_are_explicit_and_people_with_same_names_are_distinct(self):
        other_hero = self.api.entity(name="叶舟")
        self.api.event("甲在城", 0, references=self.refs(("参与人物", self.api.hero), ("发生地点", self.places[0])))
        self.api.event("乙在谷", 0, references=self.refs(("参与人物", other_hero), ("发生地点", self.places[1])))
        self.api.event("泛指地点", 0, references=self.refs(("关联", self.api.hero), ("发生地点", self.places[2])))
        self.api.event("错误实体类别", 0, references=self.refs(("参与人物", self.places[3]), ("发生地点", self.places[2])))
        other = "/api/novels/" + self.api.post("/api/novels", {"title": "外书"})["id"]
        person = self.api.entity(book=other)
        place = self.api.entity("地点", book=other)
        self.api.event("外书孤立移动", 0, target=person, book=other, references=self.refs(("移动人物", person), ("出发地点", place)))
        self.assertEqual(self.notices(), [])
        self.assertEqual([item["code"] for item in self.notices(other)], ["movement_destination_missing"])

    def test_multiple_moving_people_share_explicit_route_without_crossing_their_life_bounds(self):
        second = self.api.entity(name="陈星")
        self.api.event("叶舟出生", 0, "出生人物")
        self.api.event("陈星出生", -5, "出生人物", second)
        self.api.event("同舟离港", -1, references=self.refs(("移动人物", self.api.hero), ("移动人物", second), ("出发地点", self.places[0]), ("到达地点", self.places[1])))
        issue, = self.api.life()
        self.assertEqual(issue["current_values"]["人物"], "叶舟")
        self.assertEqual(self.notices(), [])

    def test_gap_links_chapter_and_timeline_and_correcting_origin_clears_it(self):
        self.move("离港", 0)
        chapter = self.api.post(self.api.book + "/chapters", {"title": "途中", "content": "作者原稿"})["id"]
        references = self.refs(("移动人物", self.api.hero), ("出发地点", self.places[2]), ("到达地点", self.places[3]))
        references.append({"target_type": "chapter", "target_id": chapter, "relation": "发生章节", "evidence": "保留章节证据"})
        second = self.move("登山", 4, references=references)
        timeline = self.api.post(self.api.book + "/timelines", {"name": "行踪", "kind": "character", "scope_id": self.api.hero})
        self.api.client.put("/api/timelines/" + timeline["id"] + "/events", json={"revision": 1, "event_ids": [second["id"]]}).raise_for_status()
        issue, = self.notices()
        self.assertEqual((issue["chapter_ids"], issue["timeline_ids"]), ([chapter], [timeline["id"]]))
        payload = {key: second[key] for key in ("title", "description", "world_time", "world_time_order", "narrative_order", "narrative_time", "author_time", "narrative_mode", "revision")}
        payload["references"] = [row | {"target_id": self.places[1]} if row["relation"] == "出发地点" else row for row in references]
        changed = self.api.client.put("/api/story-events/" + second["id"], json=payload).raise_for_status().json()
        self.assertEqual(self.notices(), [])
        self.assertEqual(next(row["evidence"] for row in changed["references"] if row["target_type"] == "chapter"), "保留章节证据")
        self.assertEqual(next(row["content"] for row in self.api.get(self.api.book)["chapters"] if row["id"] == chapter), "作者原稿")

    def test_readonly_and_both_backups_recompute_routes_with_remapped_ids(self):
        first = self.move("离港", 0)
        second = self.move("登山", 4, 2, 3)
        with main.unit_of_work() as work:
            before = list(work.session.scalars(select(AuditEvent.id)))
        original = self.notices()
        with main.unit_of_work() as work:
            self.assertEqual(list(work.session.scalars(select(AuditEvent.id))), before)
        package = self.api.get(self.api.book + "/backup")
        self.assertEqual(package["version"], 31)
        for options in ({"json": package}, {"content": build_archive(package), "headers": {"Content-Type": "application/zip"}}):
            with self.subTest(archive="content" in options):
                restored = self.api.client.post("/api/backups/restore", **options).raise_for_status().json()
                issue, = self.notices("/api/novels/" + restored["id"])
                self.assertEqual(issue["code"], original[0]["code"])
                self.assertEqual(issue["current_values"], original[0]["current_values"])
                self.assertTrue(set(issue["event_ids"]).isdisjoint({first["id"], second["id"]}))
        self.api.client.delete("/api/story-events/" + second["id"], params={"revision": 1}).raise_for_status()
        self.assertEqual(self.notices(), [])
