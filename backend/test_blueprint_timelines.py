import json
import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

from sqlalchemy import select

from backend import main, test_blueprint_adoption
from backend.app.models import StoryEventReference, StoryTimelineEvent
from backend.app.repositories.writing import AuditRepository
from backend.app.services.blueprint_entries import parse_entries


def event(title="灯灭", order=1, extra=""):
    return f"## 故事事件｜{title}\n世界时间：初冬\n顺序：{order}\n说明：灯塔熄灭。\n{extra}".rstrip()


def timeline(name="回港", members="灯灭", kind="全局", scope=None):
    body = f"## 时间线｜{name}\n类型：{kind}\n事件：{members}"
    return body if scope is None else f"{body}\n范围：{scope}"


class TimelineEntryTests(unittest.TestCase):
    def test_only_plot_headings_and_visible_fields_are_parsed_without_losing_raw_body(self):
        body = ("世界时间: 冬至 12:30\r\n世界顺序：-0002\r\n~~~示例\r\n人物：假人\r\n"
                "## 时间线｜隐藏\r\n~~~\r\n说明：熄灯\r\n人物： 甲, 乙，丙\r\n叙事顺序: 00\r\n叙事模式：倒叙")
        items, warnings = parse_entries({
            "world": timeline(), "characters": event(), "chapters": event(),
            "plot": f"## 故事事件 | 灯灭 ###\r\n{body}\r\n## 时间线|回港\n类型: 平行线\n事件顺序：乙， 甲\n"
                    "## 主线｜回港\n普通剧情\n## 支线\n未分类剧情",
        })
        self.assertCountEqual(warnings, [
            f"{stage}模块第 1 行：分类未知或不属于本阶段，已跳过该条目。"
            for stage in ("世界观", "人物", "章节规划")
        ])
        self.assertEqual([(item["kind"], item["name"], item["key"]) for item in items], [
            ("故事事件", "灯灭", "plot-1"), ("时间线", "回港", "plot-2"),
            ("主线", "回港", "plot-3"), ("支线", "支线", "plot-4"),
        ])
        self.assertEqual(items[0]["content"], body)
        self.assertEqual(items[0]["fields"], {
            "世界时间": "冬至 12:30", "顺序": "-2", "说明": "熄灯", "人物": "甲、乙、丙", "叙事顺序": "0", "叙事模式": "闪回",
        })
        self.assertEqual(items[1]["fields"], {"类型": "平行", "事件": "乙、甲"})
        self.assertTrue(all(item["stage"] == "plot" for item in items))

    def test_invalid_entries_are_isolated_and_never_downgraded_to_plot_lines(self):
        invalid = [
            "## 暗夜\n世界时间：夜\n顺序：1", "## 暗夜\n- 叙事模式: 预叙", "## 夜航\n类型：全局\n事件：灯灭",
            "## 故事事件 灯灭\n说明：未分隔", "## 时间线：回港\n正文", event(""), timeline(""),
            event("名" * 161), timeline("名" * 121), event("错\x00误"), event(extra="人物：错\x00误"),
            "## 故事事件｜灯灭\n世界时间：夜\n顺序：1", "## 故事事件｜灯灭\n说明：夜\n顺序：1",
            "## 故事事件｜灯灭\n世界时间：夜\n说明：夜\n~~~\n顺序：1\n~~~",
            "## 时间线｜回港\n类型：全局", "## 时间线｜回港\n事件：回港",
            event(extra="说明：重复"), event(extra="世界时间顺序：2"), event(extra="额外文字"),
            event(extra="作者时间：今天 叙事时间：序章"), event(extra="叙事模式：自由"), event(extra="事件：灯灭"),
            event(extra="人物：甲、"), event(extra="地点：A、a"), event(extra="剧情节点：甲、甲"),
            event(extra="地点：" + "港" * 81), event(extra="叙事时间：" + "天" * 201),
            event(extra="人物：" + "、".join(str(index) for index in range(200)) + "\n地点：港"),
            event().replace("灯塔熄灭。", "字" * 12001), timeline() + "\n说明：" + "字" * 4001,
            timeline(kind="未知"), timeline(kind="人物"), timeline(kind="剧情线", scope="甲、乙"),
            timeline(scope="灯灭"), timeline(kind="平行", scope="灯灭"), timeline(members="甲、、乙"),
            timeline(members="灯灭, 灯灭"), timeline(members="午" * 161), timeline() + "\n事件顺序：甲",
            timeline() + "\n顺序：1", timeline() + "\n章节：1", timeline() + "\n    说明：缩进代码",
            event(extra="叙事顺序：-1"), event(extra="叙事顺序：10000001"),
            *(event(order=value) for value in ("", "１", "1.0", "1e2", "-10000001", "10000001", "9" * 5000)),
        ]
        for index, section in enumerate(invalid):
            with self.subTest(index=index):
                items, warnings = parse_entries({"plot": section + "\n## 主线｜保留\n正文"})
                self.assertEqual([(item["key"], item["name"]) for item in items], [("plot-2", "保留")])
                self.assertEqual(len(warnings), 1)
                self.assertIn("第 1 行", warnings[0])

    def test_boundaries_and_default_mode(self):
        body = event("名" * 160, -10000000, "叙事顺序：10000000\n作者时间：" + "天" * 200).replace("灯塔熄灭。", "字" * 12000)
        line = timeline("线" * 120, "名" * 160) + "\n说明：" + "字" * 4000
        items, warnings = parse_entries({"plot": body + "\n" + line + "\n" + event("终点", 10000000)})
        self.assertEqual(warnings, [])
        self.assertEqual([item["fields"].get("顺序") for item in items], ["-10000000", None, "10000000"])
        self.assertEqual(items[0]["fields"]["叙事模式"], "线性")
        self.assertNotIn("叙事顺序", items[2]["fields"])


class BlueprintTimelineTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.multiple(main, NOVELS=(), NOTES=()))
        self.enterContext(patch.object(main.SECRET_STORE, "get", side_effect=AssertionError("禁止读取凭证")))
        self.enterContext(patch.object(main, "generate_text", side_effect=AssertionError("禁止生成正文")))
        self.api = test_blueprint_adoption.BlueprintAdoptionTests()
        self.addCleanup(self.api.doCleanups)
        self.api.setUp()
        self.events = self.api.book + "/story-events"
        self.lines = self.api.book + "/timelines"

    def entity(self, name, kind="角色", book=None):
        return self.api.post((book or self.api.book) + "/entities", {
            "kind": kind, "name": name, "content": "已有档案", "status": "已确认",
        }, 201)["id"]

    def submit(self, preview, *items, expected=200):
        request = self.api.selection(preview, *(item["key"] for item in items))
        return self.api.post(self.api.adoption, request, expected)

    def state(self):
        return self.api.state(), self.api.get(self.events), self.api.get(self.lines), self.api.get(self.api.book)["chapters"]

    def test_event_uses_published_fields_and_only_selected_same_book_references(self):
        other = self.api.post("/api/novels", {"title": "别书"}, 201)["id"]
        self.entity("叶舟", book=f"/api/novels/{other}")
        first, second, port = self.entity("叶舟"), self.entity("陈星"), self.entity("雾港", "城市")
        self.entity("叶舟", "组织")
        self.entity("雾港")
        before = self.api.records(), self.api.get(self.api.book)["chapters"]
        rich = event("灯灭", -3, "人物：叶舟、陈星\n地点：雾港\n叙事模式：闪回\n叙事时间：第二章\n叙事顺序：0\n作者时间：初稿密文")
        self.api.edit("plot", rich)
        self.assertEqual(self.api.preview()["items"], [])
        published = self.api.publish(plot=rich + "\n" + event("未勾选") + "\n## 主线｜灯灭\n剧情线")
        self.api.edit("plot", event("新草稿"))
        preview = self.api.preview()
        item, sibling, ordinary = preview["items"]
        self.assertEqual(preview, self.api.preview())
        self.assertRegex(item["key"], r"^event-[0-9a-f]{64}$")
        self.assertEqual(ordinary["key"], "plot-3")
        self.assertIsNone(item["blocked"])
        self.assertNotIn(first, json.dumps(preview))
        self.assertEqual(self.api.get(self.events), [])
        self.submit(preview, published["items"][0], expected=409)
        self.submit(published, published["items"][0], expected=409)
        request = self.api.selection(preview, item["key"])
        self.api.post(self.api.adoption, request | {"published_revision": preview["revision"]}, 409)
        overrides: list[dict[str, object]] = [
            {"confirm_create": False}, {"keys": [item["key"], item["key"]]},
            {"references": []}, {"keys": ["plot-1"]}, {"keys": ["x" * 81]},
        ]
        for override in overrides:
            self.api.post(self.api.adoption, request | override, 422)
        receipt, = self.submit(preview, item)["created"]
        saved, = self.api.get(self.events)
        self.assertEqual(receipt, {"id": saved["id"], "kind": "故事事件", "name": "灯灭", "key": item["key"]})
        self.assertEqual({key: saved[key] for key in (
            "title", "description", "world_time", "world_time_order", "narrative_time", "narrative_order",
            "narrative_mode", "author_time", "revision",
        )}, {"title": "灯灭", "description": "灯塔熄灭。", "world_time": "初冬", "world_time_order": -3,
             "narrative_time": "第二章", "narrative_order": 0, "narrative_mode": "flashback",
             "author_time": "初稿密文", "revision": 1})
        self.assertCountEqual([(ref["target_type"], ref["target_id"], ref["relation"]) for ref in saved["references"]], [
            ("entity", first, "参与人物"), ("entity", second, "参与人物"), ("entity", port, "发生地点"),
        ])
        self.assertEqual((self.api.records(), self.api.get(self.api.book)["chapters"]), before)
        self.assertEqual(self.api.preview()["items"][1:], [sibling, ordinary])
        self.assertEqual(self.api.get(self.api.url), self.api.blueprint)
        for audit in (self.api.audit(), self.api.get("/api/audit-events"), self.api.get(f"/api/audit-events?novel_id={self.api.novel}")):
            self.assertNotIn("密文", json.dumps(audit, ensure_ascii=False))
            self.assertNotIn(item["key"], json.dumps(audit))
            self.assertEqual(sum(row["action"] == "story_event.created" for row in audit), 1)
            self.assertEqual(sum(row["action"] == "blueprint.adopted" for row in audit), 1)

    def test_confirm_events_first_then_share_across_six_timeline_types_in_explicit_order(self):
        person, location = self.entity("叶舟"), self.entity("雾港", "地点")
        plot = self.api.post(self.api.book + "/plot-lines", {"name": "引航"}, 201)["id"]
        first = self.api.post(self.events, {"title": "起航", "world_time_order": 0}, 201)["id"]
        definitions = [
            ("全局", None, "global", None), ("人物", "叶舟", "character", person), ("地点", "雾港", "location", location),
            ("剧情线", "引航", "plotline", plot), ("事件", "起航", "event", first), ("平行", None, "parallel", None),
        ]
        sections = [timeline(kind + "回港", "灯灭、起航" if index % 2 else "起航、灯灭", kind, scope) + "\n说明：线稿密文"
                    for index, (kind, scope, _, _) in enumerate(definitions)]
        preview = self.api.publish(plot="\n".join([event(), *sections]))
        source, *blocked = preview["items"]
        self.assertTrue(all("建档" in item["blocked"] and "刷新" in item["blocked"] for item in blocked))
        self.submit(preview, source, blocked[0], expected=409)
        self.assertEqual(len(self.api.get(self.events)), 1)
        second = self.submit(preview, source)["created"][0]["id"]
        self.submit(preview, blocked[0], expected=409)
        refreshed = self.api.preview()
        duplicate, *available = refreshed["items"]
        self.assertIn("同名", duplicate["blocked"])
        self.assertTrue(all(not item["blocked"] and len(item["key"]) <= 80 for item in available))
        self.assertTrue(all(item["key"].startswith("timeline-") for item in available))
        self.assertEqual(self.api.get(self.lines), [])
        events = self.api.get(self.events)
        first_batch = self.submit(refreshed, available[0])["created"]
        self.assertEqual(self.api.preview()["items"][2:], available[1:])
        created = first_batch + self.submit(refreshed, *available[1:])["created"]
        saved = {line["id"]: line for line in self.api.get(self.lines)}
        self.assertEqual(len(saved), 6)
        for index, (item, receipt, definition) in enumerate(zip(available, created, definitions, strict=True)):
            line = saved[receipt["id"]]
            self.assertEqual(receipt, {"key": item["key"], "id": line["id"], "kind": "时间线", "name": line["name"]})
            self.assertEqual((line["kind"], line["scope_id"]), definition[2:])
            self.assertEqual((line["description"], line["revision"]), ("线稿密文", 2))
            self.assertEqual([row["id"] for row in line["events"]], [second, first] if index % 2 else [first, second])
        self.assertEqual(self.api.get(self.events), events)
        self.assertIn("world_time_order", {row["code"] for row in self.api.get(self.api.book + "/timeline-conflicts")["conflicts"]})
        self.submit(refreshed, available[0], expected=409)
        audit = self.api.audit()
        self.assertNotIn("线稿密文", json.dumps(audit, ensure_ascii=False))
        for action in ("story_timeline.created", "story_timeline.events_reordered"):
            self.assertCountEqual([row["target_id"] for row in audit if row["action"] == action], list(saved))

    def test_foreign_missing_and_ambiguous_names_cannot_resolve_or_create_targets(self):
        other = self.api.post("/api/novels", {"title": "异书"}, 201)["id"]
        book = f"/api/novels/{other}"
        self.entity("叶舟", book=book)
        self.entity("雾港", "地点", book)
        self.api.post(book + "/story-events", {"title": "起航"}, 201)
        self.api.post(book + "/plot-lines", {"name": "远航"}, 201)
        self.api.post(book + "/plot-nodes", {"title": "开端"}, 201)
        self.entity("叶舟", "地点")
        self.entity("雾港", "角色")
        self.entity("远航", "剧情线")
        self.entity("远港", "城市")
        self.entity(" 远港 ", "地理")
        self.entity("Bo")
        self.entity("bo")
        for name in ("回港", "潮落", " 潮落 "):
            self.api.post(self.events, {"title": name}, 201)
        preview = self.api.publish(plot="\n".join([
            event("缺人", extra="人物：叶舟"), event("缺地", extra="地点：雾港"), event("缺节点", extra="剧情节点：开端"),
            timeline("缺事件", "起航"), timeline("错线", "回港", "剧情线", "远航"), timeline("错人", "回港", "人物", "叶舟"),
            timeline("错地", "回港", "地点", "雾港"), timeline("错事", "回港", "事件", "起航"),
            event("人重名", extra="人物：BO"), event("地重名", extra="地点：远港"), timeline("事重名", "潮落"),
            timeline("范围重名", "回港", "事件", "潮落"), timeline("地点重名", "回港", "地点", "远港"),
        ]))
        self.assertEqual(preview["warnings"], [])
        self.assertEqual(len(preview["items"]), 13)
        before = self.state()
        for index, item in enumerate(preview["items"]):
            self.assertIn("缺少" if index < 8 else "同名", item["blocked"])
            self.assertIn("刷新", item["blocked"])
            self.submit(preview, item, expected=409)
        self.assertEqual(self.state(), before)
        wrong = self.api.adoption.replace(self.api.book, book)
        self.api.post(wrong, self.api.selection(preview, preview["items"][0]["key"]), 404)
        self.assertEqual(self.api.get(book + "/timelines"), [])
        self.assertEqual(len(self.api.get(book + "/story-events")), 1)

    def test_node_reference_fails_closed_without_editing_node_or_its_history(self):
        node = self.api.post(self.api.book + "/plot-nodes", {"title": "离港", "summary": "原文"}, 201)
        path = f"/api/plot-nodes/{node['id']}"
        history = self.api.get(path + "/history")
        preview = self.api.publish(plot=event(extra="剧情节点：离港") + "\n" + event("归来"))
        invalid, valid = preview["items"]
        self.assertIn("剧情节点侧", invalid["blocked"])
        self.submit(preview, invalid, expected=409)
        self.submit(preview, valid)
        self.assertEqual(self.api.get(path), node)
        self.assertEqual(self.api.get(path + "/history"), history)
        self.assertEqual([row["title"] for row in self.api.get(self.events)], ["归来"])

    def test_name_collisions_block_each_kind_independently_and_leave_ordinary_lines_alone(self):
        self.api.post(self.events, {"title": "Night"}, 201)
        self.api.post(self.lines, {"name": "Dawn", "kind": "global"}, 201)
        preview = self.api.publish(plot="\n".join([
            event(" night "), timeline("DAWN", "night", "平行"), event("A"), event("a"),
            timeline("B", "Night"), timeline(" b ", "Night", "平行"),
            event("同名"), timeline("同名", "NIGHT"), "## 主线｜同名\n剧情原文", event("无效", "两天"),
        ]))
        self.assertEqual(len(preview["warnings"]), 1)
        self.assertEqual(len(preview["items"]), 9)
        blocked, allowed = preview["items"][:6], preview["items"][6:]
        self.assertTrue(all("已有" in item["blocked"] for item in blocked[:2]))
        self.assertTrue(all("去重" in item["blocked"] for item in blocked[2:]))
        self.assertTrue(all(item["blocked"] is None for item in allowed))
        self.submit(preview, *allowed, blocked[-1], expected=409)
        self.assertEqual(self.api.records(), ([], []))
        created = self.submit(preview, *reversed(allowed))["created"]
        self.assertEqual([row["kind"] for row in created], ["主线", "时间线", "故事事件"])
        self.assertEqual([row["key"] for row in created], [item["key"] for item in reversed(allowed)])
        self.assertEqual([row["name"] for row in self.api.records()[1]], ["同名"])
        self.assertTrue(all(item["blocked"] for item in self.api.preview()["items"]))

    def test_entities_must_be_confirmed_before_their_event_and_replacements_expire_preview(self):
        place = self.entity("港口", "地点")
        preview = self.api.publish(characters="## 叶舟\n船长", plot=event(extra="人物：叶舟\n地点：港口"))
        person, blocked = preview["items"]
        self.assertIn("人物", blocked["blocked"])
        self.submit(preview, person, blocked, expected=409)
        self.assertEqual(len(self.api.records()[0]), 1)
        person_id = self.submit(preview, person)["created"][0]["id"]
        self.submit(preview, blocked, expected=409)
        available = self.api.preview()["items"][1]
        response = self.api.client.put(f"/api/entities/{person_id}", json={
            "name": "叶舟", "kind": "角色", "content": "同名新版本", "revision": 1,
        })
        self.assertEqual(response.status_code, 200, response.text)
        changed = self.api.preview()["items"][1]
        self.assertNotEqual(available["key"], changed["key"])
        self.submit(preview, available, expected=409)
        self.assertEqual(self.api.client.delete(f"/api/entities/{place}").status_code, 204)
        self.submit(preview, changed, expected=409)
        new_place = self.entity("港口", "地点")
        self.submit(preview, changed, expected=409)
        self.assertEqual(self.api.get(self.events), [])
        self.submit(preview, self.api.preview()["items"][1])
        saved, = self.api.get(self.events)
        self.assertCountEqual([row["target_id"] for row in saved["references"]], [person_id, new_place])

    def test_scope_and_ordered_member_revisions_and_same_name_replacements_expire_keys(self):
        target = self.api.post(self.events, {"title": "灯灭"}, 201)["id"]
        self.api.post(self.events, {"title": "起航"}, 201)
        plot = self.api.post(self.api.book + "/plot-lines", {"name": "引航"}, 201)["id"]
        preview = self.api.publish(plot="\n".join([
            timeline("归航", "起航、灯灭", "剧情线", "引航"), timeline("事后", "起航", "事件", "灯灭"),
            timeline("无关", "起航"), "## 主线｜新主线\n尚未建档",
        ]))
        line, scoped, sibling, ordinary = preview["items"]
        response = self.api.client.put(f"/api/plot-lines/{plot}", json={"revision": 1, "name": "引航", "description": "第二稿"})
        self.assertEqual(response.status_code, 200, response.text)
        latest = self.api.preview()["items"][0]
        self.assertNotEqual(line["key"], latest["key"])
        self.submit(preview, ordinary, line, expected=409)
        response = self.api.client.put(f"/api/story-events/{target}", json={"revision": 1, "title": "灯灭", "world_time": "冬夜"})
        self.assertEqual(response.status_code, 200, response.text)
        changed = self.api.preview()["items"]
        self.assertEqual(changed[2], sibling)
        self.submit(preview, latest, expected=409)
        self.submit(preview, scoped, expected=409)
        self.assertEqual(self.api.client.delete(f"/api/story-events/{target}?revision=2").status_code, 204)
        replacement = self.api.post(self.events, {"title": "灯灭"}, 201)["id"]
        for stale in changed[:2]:
            self.submit(preview, stale, expected=409)
        self.assertEqual(self.api.get(self.lines), [])
        self.assertEqual(len(self.api.records()[1]), 1)
        fresh = self.api.preview()
        self.submit(fresh, *fresh["items"][:2], sibling)
        saved = {row["name"]: row for row in self.api.get(self.lines)}
        self.assertEqual(saved["事后"]["scope_id"], replacement)
        self.assertEqual(saved["归航"]["events"][1]["id"], replacement)

    def test_late_conflict_and_replay_after_delete_require_a_fresh_preview(self):
        self.api.post(self.events, {"title": "起航"}, 201)
        preview = self.api.publish(plot=event() + "\n" + timeline(members="起航"))
        source, line = preview["items"]
        conflict = self.api.post(self.events, {"title": "灯灭"}, 201)
        blocked = self.api.preview()["items"][0]
        self.submit(preview, source, line, expected=409)
        self.assertEqual(self.api.get(self.lines), [])
        self.assertEqual(self.api.client.delete(f"/api/story-events/{conflict['id']}?revision=1").status_code, 204)
        self.submit(preview, source, expected=409)
        self.submit(preview, blocked, expected=409)
        refreshed = self.api.preview()
        created = self.submit(refreshed, *refreshed["items"])["created"]
        for item, row, resource, revision in zip(refreshed["items"], created, ("story-events", "timelines"), (1, 2), strict=True):
            self.assertEqual(self.api.client.delete(f"/api/{resource}/{row['id']}?revision={revision}").status_code, 204)
            self.submit(refreshed, item, expected=409)
        self.assertEqual(len(self.api.get(self.events)), 1)
        self.assertEqual(self.api.get(self.lines), [])
        current = self.api.preview()
        self.assertTrue(all(item["blocked"] is None for item in current["items"]))
        self.submit(current, *current["items"])

    def test_restored_blueprint_requires_new_keys_and_resolves_only_remapped_targets(self):
        original = self.entity("叶舟")
        preview = self.api.publish(plot="\n".join([
            event(extra="人物：叶舟"), event("起航"), timeline(kind="人物", scope="叶舟"),
        ]))
        saved = self.submit(preview, preview["items"][0])["created"][0]
        current = self.api.preview()
        package = self.api.get(self.api.book + "/backup")
        restored = self.api.post("/api/backups/restore", package, 201)
        book = f"/api/novels/{restored['id']}"
        copy, = self.api.get(book + "/blueprints")
        path = f"{book}/blueprints/{copy['id']}/adoption"
        fresh = self.api.get(path)
        self.assertEqual(fresh["revision"], current["revision"])
        self.assertEqual(fresh["published_revision"], current["published_revision"])
        self.assertIn("同名", fresh["items"][0]["blocked"])
        for source, target in zip(current["items"][1:], fresh["items"][1:], strict=True):
            self.assertIsNone(target["blocked"])
            self.assertNotEqual(source["key"], target["key"])
            self.api.post(path, self.api.selection(fresh, source["key"]), 409)
            self.submit(current, target, expected=409)
        self.api.post(path, self.api.selection(fresh, *(row["key"] for row in fresh["items"][1:])))
        line, = self.api.get(book + "/timelines")
        person, = self.api.records(book)[0]
        self.assertNotEqual(person["id"], original)
        self.assertEqual(line["scope_id"], person["id"])
        self.assertNotEqual(line["events"][0]["id"], saved["id"])
        self.assertEqual(line["events"][0]["references"][0]["target_id"], person["id"])
        self.assertEqual(self.api.preview(), current)
        self.assertEqual(self.api.get(self.lines), [])

    def test_active_generation_blocks_even_a_fresh_selection_without_scheduling_work(self):
        self.api.post(self.events, {"title": "起航"}, 201)
        preview = self.api.publish(plot=event() + "\n" + timeline(members="起航"))
        with main.unit_of_work() as work:
            blueprint = work.blueprints.get(self.api.novel, preview["blueprint_id"], preview["revision"], idle=True)
            work.blueprints.create_run(blueprint, "plot", {})
        self.api.blueprint = self.api.get(self.api.url)
        current = self.api.preview()
        self.assertTrue(all(item["blocked"] is None for item in current["items"]))
        before = self.state()
        self.submit(current, *current["items"], expected=409)
        self.assertEqual(self.state(), before)

    def test_concurrent_overlapping_selections_have_one_atomic_winner(self):
        self.api.post(self.events, {"title": "起航"}, 201)
        preview = self.api.publish(plot="\n".join([event("东港"), event("西港"), timeline(members="起航")]))
        east, west, common = preview["items"]
        barrier = Barrier(2)

        def adopt(item):
            request = self.api.selection(preview, item["key"], common["key"])
            barrier.wait(timeout=10)
            return self.api.client.post(self.api.adoption, json=request)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(adopt, (east, west)))
        self.assertCountEqual([response.status_code for response in results], [200, 409])
        winner, = [response.json()["created"][0]["name"] for response in results if response.is_success]
        self.assertCountEqual([row["title"] for row in self.api.get(self.events)], [winner, "起航"])
        self.assertEqual(len(self.api.get(self.lines)), 1)
        self.assertEqual(sum(row["action"] == "blueprint.adopted" for row in self.api.audit()), 1)

    def test_late_audit_failure_rolls_back_memberships_references_and_mixed_batch(self):
        person = self.entity("叶舟")
        member = self.api.post(self.events, {"title": "起航"}, 201)["id"]
        preview = self.api.publish(plot="\n".join([event(extra="人物：叶舟"), timeline(members="起航"), "## 主线｜归家\n新剧情"]))
        before = self.state()
        original = AuditRepository.record

        def fail_after_flush(repository, action, *args, **kwargs):
            original(repository, action, *args, **kwargs)
            if action == "blueprint.adopted":
                session = repository.session
                session.flush()
                self.assertEqual(session.scalars(select(StoryTimelineEvent.event_id)).all(), [member])
                self.assertEqual(session.scalars(select(StoryEventReference.target_id)).all(), [person])
                raise sqlite3.OperationalError("模拟审计故障")

        with patch.object(AuditRepository, "record", fail_after_flush):
            error = self.submit(preview, *preview["items"], expected=503)
        self.assertEqual(error["error"]["code"], "database_unavailable")
        self.assertEqual(self.state(), before)
        self.assertEqual(self.api.preview(), preview)
        self.assertEqual(len(self.submit(preview, *preview["items"])["created"]), 3)
