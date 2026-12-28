import json
import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

from sqlalchemy import select

from backend import main, test_blueprint_adoption
from backend.app.models import Foreshadowing, ForeshadowingLink
from backend.app.repositories.writing import AuditRepository
from backend.app.schemas.blueprints import STAGES
from backend.app.services.blueprint_entries import parse_entries


def clue(title="蓝印", **fields):
    values = {"描述": "灯座上留有半枚蓝印"} | fields
    return f"## 伏笔｜{title}\n" + "\n".join(f"{label}：{value}" for label, value in values.items())


TARGETS = {
    "关联人物": ("entities", {"name": "叶舟", "kind": "角色", "content": "引航员"}),
    "关联事件": ("story-events", {"title": "钟响"}),
    "关联时间线": ("timelines", {"name": "潮汐线", "kind": "global"}),
    "埋设章节": ("chapters", {"title": "入港"}),
    "计划回收章节": ("chapters", {"title": "退潮"}),
}
NAMES = {label: data.get("title") or data["name"] for label, (_, data) in TARGETS.items()}


class ForeshadowingEntryTests(unittest.TestCase):
    def test_only_explicit_plot_clues_parse_visible_fields_without_stealing_neighbor_sections(self):
        body = (
            "  描述: 留下半枚蓝印 \r\n~~~~md\r\n## 伏笔｜伪造\r\n实际回收章节：尾声\r\n~~~~\r\n"
            "关联人物： 叶舟 、 陈星\r\n真实含义：旧航线"
        )
        items, warnings = parse_entries({"plot": (
            "## 主线｜蓝印\n描述：开端\n关联人物：叶舟\n## 伏笔回收之谜\n描述：故事\n"
            f"## 伏笔 | 蓝印 ###\r\n{body}\r\n## 悬疑线｜余波\n钟响时，潮汐线上的船队返航。"
        )})
        self.assertEqual(warnings, [])
        self.assertEqual([item["kind"] for item in items], ["主线", "支线", "伏笔", "悬疑线"])
        self.assertEqual([item["key"] for item in items], ["plot-1", "plot-2", "plot-3", "plot-4"])
        self.assertEqual(items[2], {
            "key": "plot-3", "stage": "plot", "kind": "伏笔", "name": "蓝印", "content": body, "blocked": None,
            "fields": {"描述": "留下半枚蓝印", "重要程度": "3", "关联人物": "叶舟、陈星", "真实含义": "旧航线"},
        })
        self.assertTrue(all(not item["fields"] for item in items if item["kind"] != "伏笔"))
        for stage in ("world", "characters"):
            items, warnings = parse_entries({stage: clue()})
            self.assertEqual(items, [])
            self.assertTrue(warnings)
        for heading in ("剧情节点｜伏笔", "剧情连线｜条件", "故事事件｜钟响", "时间线｜潮汐", "事件｜灯灭"):
            parsed, _ = parse_entries({"plot": f"## {heading}\n描述：一条情节\n关联人物：叶舟"})
            self.assertFalse(any(item["kind"] == "伏笔" for item in parsed))
        description = "海图写着航道状态：封锁。"
        parsed, warnings = parse_entries({"plot": clue(描述=description)})
        self.assertEqual(warnings, [])
        self.assertEqual(parsed[0]["fields"]["描述"], description)

    def test_clue_specific_fields_never_become_ordinary_plot_lines(self):
        for label in ("表层含义", "真实含义", "埋设章节", "计划回收章节", "实际回收章节", "回收状态"):
            with self.subTest(label=label):
                items, warnings = parse_entries({"plot": f"## 支线｜线索\n- {label}：保密\n" + clue()})
                self.assertEqual([item["kind"] for item in items], ["伏笔"])
                self.assertEqual(len(warnings), 1)
                self.assertNotIn("保密", warnings[0])

    def test_malformed_private_and_repeated_fields_skip_only_the_bad_section(self):
        invalid = [
            "## 伏笔\n描述：不完整", "## 伏笔：暗号\n描述：不完整", clue(""), clue("甲|乙"), clue("空\x00题"),
            "## 伏笔｜灯\n~~~\n描述：示例\n~~~", "## 伏笔｜灯\n表层含义：无描述", "## 伏笔｜灯\n    描述：缩进",
            clue(描述=" "), clue(描述="密文\x00"), clue(描述="密文 表层含义：两项"), clue(描述="密文 实际回收章节：结局"),
            clue(描述="密文 作者备注：不应进入档案"), clue(描述="密文 status: resolved"), clue(真实含义="密文 notes: 私有"),
            clue(关联人物="甲，乙"), clue(关联人物="甲,乙"), clue(关联人物="甲、、乙"), clue(关联人物=" 甲、 甲 "), clue(关联事件="Port、PORT"), clue(关联时间线="甲、"),
            clue(埋设章节=""), clue(计划回收章节=" "), clue(关联事件="、".join(str(index) for index in range(100)), 关联人物="甲"),
        ]
        invalid.extend(clue(重要程度=value) for value in ("0", "6", "1.0", "３", "-1", "  ", "03", "高"))
        invalid.extend(clue() + "\n" + line for line in (
            "实际回收章节：尾声", "回收状态：已回收", "状态：open", "作者备注：密文", "备注：密文", "埋设段落：3",
            "actual_resolution_chapter_id：外书", "status: resolved", "notes: 密文", "关联人物ID：person-1",
            "- 真实含义：密文", "多余正文", "### 附录", "描述：重复", "关联人物：甲\n关联人物：乙",
            "重要程度：2\n重要程度：3", "真实含义：暗号\n真实含义：密文",
        ))
        for section in invalid:
            with self.subTest(section=section[:70]):
                items, warnings = parse_entries({"plot": section + "\n## 支线｜远航\n独立情节\n" + clue("有效")})
                self.assertEqual([item["name"] for item in items], ["远航", "有效"])
                self.assertEqual(len(warnings), 1)
                self.assertIn("跳过", warnings[0])
                self.assertNotIn("密文", warnings[0])

    def test_title_text_reference_and_combined_link_limits(self):
        fields = {
            "描述": "文" * 12000, "表层含义": "表" * 4000, "真实含义": "真" * 4000, "重要程度": "5",
            "关联人物": "人" * 80, "关联事件": "事" * 160, "关联时间线": "线" * 120,
            "埋设章节": "章" * 120, "计划回收章节": "结" * 120,
        }
        items, warnings = parse_entries({"plot": clue("题" * 160, **fields)})
        self.assertEqual(warnings, [])
        self.assertEqual(items[0]["fields"], fields)
        for label, value in fields.items():
            with self.subTest(label=label):
                invalid, warnings = parse_entries({"plot": clue(**{label: value + "长"})})
                self.assertEqual(invalid, [])
                self.assertIn(label, warnings[0])
        self.assertEqual(parse_entries({"plot": clue("题" * 161)})[0], [])
        items, warnings = parse_entries({"plot": clue(关联人物="、".join(f"角色{index}" for index in range(100)))})
        self.assertEqual(warnings, [])
        self.assertEqual(len(items), 1)


class BlueprintForeshadowingTests(unittest.TestCase):
    def setUp(self):
        self.api = test_blueprint_adoption.BlueprintAdoptionTests()
        self.addCleanup(self.api.doCleanups)
        self.api.setUp()
        self.url = self.api.adoption
        self.clues = self.api.book + "/foreshadowing"

    def target(self, label, book=None, **overrides):
        collection, payload = TARGETS[label]
        return self.api.post(f"{book or self.api.book}/{collection}", payload | overrides, 201)["id"]

    def test_confirmed_subset_creates_editable_open_clue_with_all_typed_links_and_minimal_audit(self):
        identifiers = {label: self.target(label) for label in TARGETS}
        second = self.target("关联人物", name="陈星")
        self.target("关联人物", kind="地点")
        self.target("关联事件", title="叶舟")
        fields = NAMES | {"描述": "密文描述", "表层含义": "密文表象", "真实含义": "密文真相", "重要程度": "5", "关联人物": "叶舟、陈星"}
        preview = self.api.publish(plot=clue(**fields) + "\n## 主线｜蓝印\n同名剧情线\n" + clue("未勾选"))
        item, line, other = preview["items"]
        self.assertEqual(preview, self.api.preview())
        self.assertEqual(preview["warnings"], [])
        self.assertTrue(all(entry["blocked"] is None for entry in preview["items"]))
        self.assertEqual(item["fields"], fields)
        self.assertEqual(line["key"], "plot-2")
        key = item["key"]
        self.assertLessEqual(len(key), 80)
        for value in ("密文", "蓝印", *identifiers.values(), *NAMES.values()):
            self.assertNotIn(value, key)
        request = self.api.selection(preview, key)
        for invalid in ({"keys": ["plot-1"]}, {"keys": [key, key]}, {"confirm_create": False}, {"status": "resolved"},
                        {"actual_resolution_chapter_id": identifiers["埋设章节"]}, {"fields": fields}, {"notes": "密文"}):
            self.api.post(self.url, request | invalid, 422)
        self.assertEqual(self.api.get(self.clues), [])
        result = self.api.post(self.url, request)
        row, = self.api.get(self.clues)
        self.assertEqual(result["created"], [{"key": key, "name": "蓝印", "kind": "伏笔", "id": row["id"]}])
        expected = {
            "novel_id": self.api.novel, "title": "蓝印", "description": "密文描述", "surface_meaning": "密文表象",
            "true_meaning": "密文真相", "importance": 5, "status": "open", "notes": "", "revision": 1,
            "setup_chapter_id": identifiers["埋设章节"], "planned_resolution_chapter_id": identifiers["计划回收章节"],
            "actual_resolution_chapter_id": None, "setup_paragraph": None,
        }
        self.assertEqual({field: row[field] for field in expected}, expected)
        self.assertCountEqual([(link["target_type"], link["target_id"], link["relation"]) for link in row["links"]], [
            ("entity", identifiers["关联人物"], "关联"), ("entity", second, "关联"),
            ("story_event", identifiers["关联事件"], "关联"), ("timeline", identifiers["关联时间线"], "关联"),
        ])
        self.assertEqual(self.api.get(self.api.url), self.api.blueprint)
        self.assertEqual(self.api.records()[1], [])
        events = self.api.audit()
        created, = [event for event in events if event["action"] == "foreshadowing.created"]
        self.assertEqual(created["details"], {"novel_id": self.api.novel, "revision": 1, "link_count": 4})
        adopted, = [event for event in events if event["action"] == "blueprint.adopted"]
        self.assertEqual(adopted["details"], {"novel_id": self.api.novel, "count": 1, "revision": preview["revision"],
                                              "published_revision": preview["published_revision"]})
        for audit in (events, self.api.get("/api/audit-events")):
            self.assertNotIn("密文", json.dumps(audit, ensure_ascii=False))
        self.api.post(self.url, request, 409)
        self.assertEqual(self.api.audit(), events)
        self.api.post(self.url, self.api.selection(preview, other["key"], line["key"]))
        plain, = [entry for entry in self.api.get(self.clues) if entry["id"] != row["id"]]
        self.assertEqual((plain["importance"], plain["status"], plain["links"], plain["notes"]), (3, "open", [], ""))
        self.assertEqual([entry["name"] for entry in self.api.records()[1]], ["蓝印"])

    def test_each_target_must_already_be_unique_in_this_book_and_of_the_right_type(self):
        other = self.api.post("/api/novels", {"title": "外书"}, 201)["id"]
        book = f"/api/novels/{other}"
        for label in TARGETS:
            self.target(label, book)
        self.target("关联人物", kind="地点")
        preview = self.api.publish(characters="## 叶舟\n守灯人", plot="\n".join(
            clue(label, **{label: name}) for label, name in NAMES.items()
        ))
        person, *blocked = preview["items"]
        for item in blocked:
            for text in (item["name"], "先建档", "刷新"):
                self.assertIn(text, item["blocked"])
            self.api.post(self.url, self.api.selection(preview, person["key"], item["key"]), 409)
        self.assertEqual(len(self.api.records()[0]), 1)
        request = self.api.selection(preview, blocked[0]["key"])
        self.api.post(self.url.replace(self.api.book, book), request, 404)
        self.api.post(self.url, self.api.selection(preview, person["key"]))
        for label in TARGETS:
            if label != "关联人物":
                self.target(label)
        available = self.api.preview()["items"][1:]
        self.assertTrue(all(not item["blocked"] for item in available))
        for item in blocked:
            self.api.post(self.url, self.api.selection(preview, item["key"]), 409)
        for label in TARGETS:
            self.target(label)
        ambiguous = self.api.preview()["items"][1:]
        for item in ambiguous:
            self.assertIn("同名", item["blocked"])
        for item in available + ambiguous:
            self.api.post(self.url, self.api.selection(preview, item["key"]), 409)
        self.assertEqual(self.api.get(self.clues), [])
        self.assertEqual(self.api.get(book + "/foreshadowing"), [])

    def test_all_reference_revisions_expire_keys_even_when_names_do_not_change(self):
        ids = {label: self.target(label) for label in TARGETS}
        preview = self.api.publish(world="## 海湾\n未勾选", plot=clue(**NAMES) + "\n" + clue("独立"))
        place, current, independent = preview["items"]
        for label, (collection, payload) in TARGETS.items():
            with self.subTest(label=label):
                update = self.api.client.patch if collection == "chapters" else self.api.client.put
                field = "content" if collection in ("entities", "chapters") else "description"
                response = update(f"/api/{collection}/{ids[label]}", json=payload | {field: "改动正文", "revision": 1})
                self.assertEqual(response.status_code, 200, response.text)
                self.api.post(self.url, self.api.selection(preview, place["key"], current["key"]), 409)
                fresh = self.api.preview()["items"][1]
                self.assertIsNone(fresh["blocked"])
                self.assertNotEqual(current["key"], fresh["key"])
                current = fresh
        self.assertEqual(len(self.api.records()[0]), 1)
        self.assertEqual(self.api.get(self.clues), [])
        result = self.api.post(self.url, self.api.selection(preview, independent["key"], current["key"]))
        self.assertEqual([row["name"] for row in result["created"]], ["独立", "蓝印"])

    def test_replacing_a_secondary_link_with_the_same_name_requires_reselection(self):
        first = self.target("关联人物")
        second = self.target("关联人物", name="Sailor")
        preview = self.api.publish(plot=clue(关联人物="叶舟、SAILOR") + "\n## 支线｜灯灭\n本次不应写入")
        item, line = preview["items"]
        self.assertIsNone(item["blocked"])
        request = self.api.selection(preview, line["key"], item["key"])
        self.assertEqual(self.api.client.delete(f"/api/entities/{second}").status_code, 204)
        self.api.post(self.url, request, 409)
        replacement = self.target("关联人物", name="Sailor")
        self.api.post(self.url, request, 409)
        self.assertEqual(self.api.records()[1], [])
        self.assertEqual(self.api.get(self.clues), [])
        current = self.api.preview()["items"][0]
        self.api.post(self.url, self.api.selection(preview, current["key"]))
        row, = self.api.get(self.clues)
        self.assertCountEqual([link["target_id"] for link in row["links"]], [first, replacement])

    def test_existing_even_resolved_and_duplicate_titles_are_blocked_without_overwriting(self):
        existing = self.api.post(self.clues, {"title": " Old ", "status": "resolved", "notes": "作者记录"}, 201)
        preview = self.api.publish(plot="\n".join([clue("OLD"), clue("Mark"), clue(" mark "), clue("蓝印")]))
        previous, first, second, valid = preview["items"]
        self.assertIn("已有", previous["blocked"])
        for item in (first, second):
            self.assertIn("重复", item["blocked"])
        for item in (previous, first, second):
            self.api.post(self.url, self.api.selection(preview, valid["key"], item["key"]), 409)
        self.assertEqual(self.api.get(self.clues), [existing])
        self.api.post(self.url, self.api.selection(preview, valid["key"]))
        self.assertIn(existing, self.api.get(self.clues))

    def test_multiple_events_and_timelines_must_all_resolve_and_keep_their_ids(self):
        event = self.target("关联事件")
        timeline = self.target("关联时间线")
        previous = self.target("关联事件", title="灯灭")
        preview = self.api.publish(plot=clue(关联事件="钟响、灯灭", 关联时间线="潮汐线、夜航线") + "\n" + clue("独立"))
        missing, other = preview["items"]
        self.assertIn("关联时间线", missing["blocked"])
        secondary = self.target("关联时间线", name="夜航线")
        self.api.post(self.url, self.api.selection(preview, other["key"], missing["key"]), 409)
        for collection, identifier, label in (
            ("story-events", previous, "关联事件"), ("timelines", secondary, "关联时间线"),
        ):
            item = self.api.preview()["items"][0]
            self.assertIsNone(item["blocked"])
            request = self.api.selection(preview, other["key"], item["key"])
            deleted = self.api.client.delete(f"/api/{collection}/{identifier}?revision=1")
            self.assertEqual(deleted.status_code, 204, deleted.text)
            self.assertIn(label, self.api.preview()["items"][0]["blocked"])
            if collection == "story-events":
                previous = self.target(label, title="灯灭")
            else:
                secondary = self.target(label, name="夜航线")
            self.api.post(self.url, request, 409)
            self.assertEqual(self.api.get(self.clues), [])
        current = self.api.preview()
        self.api.post(self.url, self.api.selection(current, current["items"][0]["key"]))
        row, = self.api.get(self.clues)
        self.assertCountEqual([link["target_id"] for link in row["links"]], [event, previous, timeline, secondary])

    def test_unlinked_key_cannot_transfer_to_an_identical_publication_in_this_or_another_book(self):
        preview = self.api.publish(plot=clue())
        key = preview["items"][0]["key"]
        request = self.api.selection(preview, key)
        foreign = self.api.post("/api/novels", {"title": "外书"}, 201)["id"]
        for novel in (self.api.novel, foreign):
            book = f"/api/novels/{novel}"
            profiles = self.api.blueprint["profiles"]
            if novel == foreign:
                agents = [self.api.post("/api/agent-studio/agents", {
                    "novel_id": novel, "name": name, "role": "planner", "system_prompt": "测试",
                }, 201)["id"] for name in ("编辑", "作者")]
                profiles = {stage: agents[stage == "review"] for stage in STAGES}
            blueprint = self.api.post(book + "/blueprints", {"name": "另一版", "idea": "相同", "profiles": profiles}, 201)
            url = f"{book}/blueprints/{blueprint['id']}"
            edited = self.api.client.put(url + "/modules/plot", json={
                "revision": blueprint["revision"], "content": clue(), "decision": "accepted",
            })
            self.assertEqual(edited.status_code, 200, edited.text)
            self.api.post(url + "/publish", {
                "revision": edited.json()["revision"], "stages": ["plot"], "confirm_publish": True,
            })
            other = self.api.get(url + "/adoption")
            self.assertEqual(self.api.selection(other, key), request)
            self.assertNotEqual(other["items"][0]["key"], key)
            self.api.post(url + "/adoption", request, 409)
            self.assertEqual(self.api.get(book + "/foreshadowing"), [])
        self.api.post(f"/api/novels/{foreign}/foreshadowing", {"title": "蓝印"}, 201)
        self.api.post(self.url, request)
        self.assertEqual(len(self.api.get(self.clues)), 1)

    def test_unlinked_keys_bind_draft_and_publication_and_only_read_published_text(self):
        self.api.edit("plot", clue("草稿"))
        self.assertEqual(self.api.preview()["items"], [])
        preview = self.api.publish(plot=clue())
        old = preview["items"][0]["key"]
        self.api.edit("plot", clue("新草稿"))
        latest = self.api.preview()
        self.assertEqual(latest["items"][0]["name"], "蓝印")
        self.api.post(self.url, self.api.selection(preview, old), 409)
        self.api.post(self.url, self.api.selection(latest, old), 409)
        current = latest["items"][0]["key"]
        self.api.post(self.url, self.api.selection(latest, current) | {"published_revision": latest["revision"]}, 409)
        republished = self.api.publish(plot=clue())
        self.api.post(self.url, self.api.selection(republished, current), 409)
        self.assertEqual(self.api.get(self.clues), [])

    def test_late_creation_rename_deletion_and_replay_require_refresh(self):
        preview = self.api.publish(world="## 海湾\n不应写入", plot=clue())
        place, item = preview["items"]
        request = self.api.selection(preview, place["key"], item["key"])
        manual = self.api.post(self.clues, {"title": "蓝印"}, 201)
        blocked = self.api.preview()["items"][1]
        self.api.post(self.url, request, 409)
        response = self.api.client.put(f"/api/foreshadowing/{manual['id']}", json={"title": "旧印", "revision": 1})
        self.assertEqual(response.status_code, 200, response.text)
        self.api.post(self.url, request, 409)
        self.api.post(self.url, self.api.selection(preview, blocked["key"]), 409)
        fresh = self.api.selection(preview, self.api.preview()["items"][1]["key"])
        created, = self.api.post(self.url, fresh)["created"]
        deleted = self.api.client.delete(f"/api/foreshadowing/{created['id']}?revision=1")
        self.assertEqual(deleted.status_code, 204, deleted.text)
        self.api.post(self.url, fresh, 409)
        self.api.post(self.url, request, 409)
        self.assertEqual(self.api.records(), ([], []))
        self.assertEqual([row["title"] for row in self.api.get(self.clues)], ["旧印"])
        self.api.post(self.url, self.api.selection(preview, self.api.preview()["items"][1]["key"]))

    def test_concurrent_overlapping_selections_commit_only_one_clue_and_one_link(self):
        self.target("关联事件")
        preview = self.api.publish(plot="## 东线\n东\n## 西线\n西\n" + clue(关联事件="钟响"))
        east, west, item = preview["items"]
        barrier = Barrier(2)

        def submit(line):
            request = self.api.selection(preview, line["key"], item["key"])
            barrier.wait(timeout=10)
            return self.api.client.post(self.url, json=request)

        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(submit, (east, west)))
        self.assertCountEqual([response.status_code for response in responses], [200, 409])
        winner, = [response.json() for response in responses if response.is_success]
        self.assertEqual([line["name"] for line in self.api.records()[1]], [winner["created"][0]["name"]])
        row, = self.api.get(self.clues)
        self.assertEqual(len(row["links"]), 1)
        for action in ("foreshadowing.created", "blueprint.adopted"):
            self.assertEqual(sum(event["action"] == action for event in self.api.audit()), 1)

    def test_late_audit_failure_rolls_back_clues_links_and_ordinary_records(self):
        for label in TARGETS:
            self.target(label)
        preview = self.api.publish(world="## 海湾\n世界观", plot="## 主线｜破案\n故事\n" + clue(**NAMES) + "\n" + clue("灯"))
        request = self.api.selection(preview, *(item["key"] for item in preview["items"]))
        before = self.api.state()
        original = AuditRepository.record

        def counts(session):
            return tuple(len(session.scalars(select(model).where(model.novel_id == self.api.novel)).all())
                         for model in (Foreshadowing, ForeshadowingLink))

        def fail_after_flush(repository, action, *args, **kwargs):
            original(repository, action, *args, **kwargs)
            if action == "blueprint.adopted":
                repository.session.flush()
                self.assertEqual(counts(repository.session), (2, 3))
                raise sqlite3.OperationalError("模拟建档审计失败")

        with patch.object(AuditRepository, "record", fail_after_flush):
            self.api.post(self.url, request, 503)
        self.assertEqual(self.api.state(), before)
        with main.unit_of_work() as work:
            self.assertEqual(counts(work.session), (0, 0))
        self.assertEqual(self.api.preview(), preview)
        self.assertEqual(len(self.api.post(self.url, request)["created"]), 4)
