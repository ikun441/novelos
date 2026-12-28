import json
import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

from sqlalchemy import func, select, update

from backend import main, test_blueprint_adoption
from backend.app.models import Chapter, ChapterVersion, ChapterVolume, VolumeChapter, WritingLog
from backend.app.repositories.volumes import VolumeRepository
from backend.app.repositories.writing import AuditRepository
from backend.app.services.blueprint_entries import parse_entries


def chapter(name="夜航", summary="灯塔在 22:10 熄灭。", volume=None):
    section = f"## 章节｜{name}\n摘要：{summary}"
    return section if volume is None else section + f"\n所属卷：{volume}"


class ChapterEntryTests(unittest.TestCase):
    def test_explicit_titles_canonical_fields_and_fences(self):
        body = "所属卷 : 归港 \r\n~~~~示例\r\n## 章节｜伪章\r\n摘要：忽略\r\n~~~~\r\n  章节摘要： 雾中起航。 "
        source = f"## 分卷 | 归港 ###\r\n卷摘要：潮汐\r\n## 章节｜夜航\r\n{body}\r\n## 分卷｜后记"
        items, warnings = parse_entries({"chapters": source})
        self.assertEqual(warnings, [])
        self.assertEqual([(item["kind"], item["name"], item["fields"]) for item in items], [
            ("分卷", "归港", {"摘要": "潮汐"}), ("章节", "夜航", {"摘要": "雾中起航。", "所属卷": "归港"}),
            ("分卷", "后记", {}),
        ])
        self.assertEqual(items[1]["content"], body)
        self.assertEqual(items[2]["content"], "## 分卷｜后记")
        only, = parse_entries({"chapters": "  ## 分卷 | 后记 ###\n~~~\n摘要：示例\n~~~"})[0]
        self.assertEqual(only["fields"], {})
        self.assertEqual(only["content"], "  ## 分卷 | 后记 ###")
        self.assertTrue(all(item["stage"] == "chapters" for item in items))
        self.assertEqual(parse_entries({"chapters": "~~~~~\n" + source + "\n~~~~~"})[0], [])
        for stage in ("world", "characters", "plot", "concept", "review"):
            self.assertEqual(parse_entries({stage: source})[0], [])

    def test_malformed_or_unsupported_sections_warn_without_affecting_neighbors(self):
        invalid = [
            "## 第一章\n摘要：缺少分类", "## 章节：错题\n摘要：错题", "## 卷｜航路\n摘要：旧格式",
            "## 分卷｜甲｜乙", "## 分卷｜", "## 分卷｜错\n所属卷：旧卷", "## 分卷｜错\n章节摘要：不接受",
            "## 分卷｜错\n卷摘要：甲\n摘要：乙", "## 分卷｜错\n说明文字", "## 分卷｜错\n摘要： ",
            "## 章节｜缺摘要", "## 章节｜缺摘要\n所属卷：甲", "## 章节｜缺摘要\n~~~\n摘要：仅在代码中\n~~~",
            "## 章节｜错\n卷摘要：错", "## 章节｜错\n正文：不能代替摘要", "## 分卷｜卷\x00名",
            "## 分卷｜" + "卷" * 101, "## 分卷｜远海\n摘要：" + "密" * 4001,
            chapter(""), chapter("名" * 121), chapter("章\x00名"), chapter(summary=" "), chapter(summary="密" * 501),
            chapter(summary="摘要\x00内容"), chapter(volume=" "), chapter(volume="卷" * 101), chapter(volume="卷\x00名"),
            chapter(summary="多余 所属卷：偷渡"), chapter(summary="起航｜剧情节点：偷渡"),
        ]
        invalid.extend(chapter(volume="归港") + "\n" + extra for extra in (
            "摘要：重复", "章节摘要：重复", "所属卷：重复", "正文：未授权", "剧情节点：灯灭", "人物出场：叶舟",
            "故事事件：离港", "状态：已完成", "- 顺序：2", "##外部说明", "多余文字",
        ))
        for source in invalid:
            with self.subTest(source=source[:45]):
                items, warnings = parse_entries({"chapters": source + "\n" + chapter("保留")})
                self.assertEqual([(item["key"], item["name"]) for item in items], [("chapters-2", "保留")])
                self.assertEqual(len(warnings), 1)
                self.assertIn("跳过", warnings[0])
                self.assertNotIn("密" * 30, warnings[0])

    def test_exact_limits_and_no_truncation(self):
        volume = "海" * 100
        source = f"## 分卷｜{volume}\n分卷摘要：" + "卷" * 4000 + "\n" + chapter("章" * 120, "文" * 500, volume)
        items, warnings = parse_entries({"chapters": source})
        self.assertEqual(warnings, [])
        self.assertEqual(items[0]["fields"], {"摘要": "卷" * 4000})
        self.assertEqual(items[1]["fields"], {"摘要": "文" * 500, "所属卷": volume})


class BlueprintChapterTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.multiple(main, NOVELS=(), NOTES=()))
        self.enterContext(patch.object(main.SECRET_STORE, "get", side_effect=AssertionError("不应访问密钥")))
        self.enterContext(patch.object(main, "generate_text", side_effect=AssertionError("不应调用模型")))
        self.api = test_blueprint_adoption.BlueprintAdoptionTests()
        self.addCleanup(self.api.doCleanups)
        self.api.setUp()
        self.book = self.api.book
        self.url = self.api.adoption

    def directory(self, book=None):
        return self.api.get((book or self.book) + "/volumes")

    def save_volumes(self, volumes, book=None):
        response = self.api.client.put((book or self.book) + "/volumes", json={
            "structure_revision": self.directory(book)["structure_revision"], "volumes": volumes,
        })
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["volumes"]

    def history(self, identifier):
        return self.api.get(f"/api/chapters/{identifier}/history")

    def state(self):
        return self.api.state(), self.api.get(self.book), self.directory()

    def test_only_published_confirmed_keys_and_two_step_volume_binding(self):
        original, = self.api.get(self.book)["chapters"]
        history = self.history(original["id"])
        source = "## 分卷｜潮汐\n摘要：分卷私密规划\n" + chapter("夜航", "章节私密规划", "潮汐")
        self.api.edit("chapters", source)
        self.assertEqual(self.api.preview()["items"], [])
        self.assertEqual(self.api.publish(review="只发布审阅")["items"], [])
        preview = self.api.publish(chapters=source)
        self.assertEqual(self.api.preview(), preview)
        volume, draft = preview["items"]
        self.assertRegex(volume["key"], r"^volume-[0-9a-f]{64}$")
        self.assertRegex(draft["key"], r"^chapter-[0-9a-f]{64}$")
        self.assertIsNone(volume["blocked"])
        self.assertIn("先建档", draft["blocked"])
        self.assertIn("潮汐", draft["blocked"])
        self.assertIn("刷新", draft["blocked"])
        self.assertTrue(any("首个版本" in warning and "不写入正文" in warning for warning in preview["warnings"]))
        before = self.state()
        request = self.api.selection(preview, volume["key"])
        for invalid in ({"confirm_create": False}, {"keys": ["chapters-1"]}, {"keys": [volume["key"]] * 2},
                        {"volume_id": "伪卷"}, {"content": "伪正文"}, {"fields": {"摘要": "伪摘要"}}):
            self.api.post(self.url, request | invalid, 422)
        self.api.post(self.url, self.api.selection(preview, volume["key"], draft["key"]), 409)
        self.assertEqual(self.state(), before)
        created, = self.api.post(self.url, request)["created"]
        saved, = self.directory()["volumes"]
        self.assertEqual(saved["chapter_ids"], [])
        self.assertEqual(saved["summary"], "分卷私密规划")
        self.assertEqual(created, {"kind": "分卷", "id": saved["id"], "name": "潮汐", "key": volume["key"]})
        self.api.post(self.url, request, 409)
        self.api.post(self.url, self.api.selection(preview, draft["key"]), 409)
        fresh = self.api.preview()
        repeated, ready = fresh["items"]
        self.assertIn("同名", repeated["blocked"])
        self.assertIsNone(ready["blocked"])
        self.assertNotEqual(ready["key"], draft["key"])
        add = self.api.selection(fresh, ready["key"])
        receipt, = self.api.post(self.url, add)["created"]
        self.api.post(self.url, add, 409)
        book = self.api.get(self.book)
        first, created_chapter = book["chapters"]
        self.assertEqual((first, self.history(first["id"])), (original, history))
        self.assertEqual(receipt, {"kind": "章节", "id": created_chapter["id"], "name": "夜航", "key": ready["key"]})
        self.assertEqual((created_chapter["position"], created_chapter["status"], created_chapter["revision"],
                          created_chapter["content"], book["word_count"]), (1, "草稿", 1, "", 0))
        self.assertEqual(self.directory()["volumes"], [saved | {"chapter_ids": [receipt["id"]]}])
        version, = self.history(receipt["id"])
        self.assertEqual((version["summary"], version["source"], version["revision"], version["content"], version["status"]),
                         ("章节私密规划", "manual", 1, "", "草稿"))
        self.assertEqual(self.api.get(self.api.url), self.api.blueprint)
        audit = self.api.audit()
        self.assertNotIn("私密规划", json.dumps(audit, ensure_ascii=False))
        self.assertNotIn(ready["key"], json.dumps(audit))
        self.assertEqual(sum(event["action"] == "blueprint.adopted" for event in audit), 2)
        with main.unit_of_work() as work:
            self.assertEqual(work.session.scalar(select(func.count()).select_from(WritingLog)), 0)

    def test_append_in_plan_order_preserves_existing_chapters_memberships_and_other_domains(self):
        manual = self.api.post(self.book + "/chapters", {"title": "旧章", "content": "作者的正文"}, 201)
        saved, = self.save_volumes([{"title": "North", "summary": "原有卷摘要", "chapter_ids": [manual["id"]]}])
        self.api.post(self.book + "/entities", {"name": "叶舟", "kind": "角色", "content": "船长"}, 201)
        self.api.post(self.book + "/plot-nodes", {"title": "灯灭"}, 201)
        self.api.post(self.book + "/story-events", {"title": "离港"}, 201)
        preview = self.api.publish(chapters="\n".join((
            "## 分卷｜西岸", chapter("离港", "叶舟在灯灭时离港。", "NORTH"), chapter("未分卷"),
            "## 分卷｜东岸\n摘要：卷末", chapter("归港", volume="North"), chapter("未勾选"),
            chapter("含分配") + "\n剧情节点：灯灭\n人物出场：叶舟\n故事事件：离港",
        )))
        self.assertTrue(any("不支持" in warning for warning in preview["warnings"]))
        self.assertEqual(len(preview["items"]), 6)
        before = self.api.get(self.book)
        graph = self.api.get(self.book + "/plot-graph")
        events = self.api.get(self.book + "/story-events")
        selected = preview["items"][:-1][::-1]
        request = self.api.selection(preview, *(item["key"] for item in selected))
        receipt = self.api.post(self.url, request)["created"]
        self.assertEqual([entry["key"] for entry in receipt], request["keys"])
        after = self.api.get(self.book)
        self.assertEqual(after["chapters"][:2], before["chapters"])
        self.assertEqual(after["entities"], before["entities"])
        self.assertEqual(after["word_count"], before["word_count"])
        self.assertEqual(self.api.get(self.book + "/plot-graph"), graph)
        self.assertEqual(self.api.get(self.book + "/story-events"), events)
        self.assertGreater(after["structure_revision"], before["structure_revision"])
        added = after["chapters"][2:]
        self.assertEqual([row["title"] for row in added], ["离港", "未分卷", "归港"])
        self.assertTrue(all(not row["content"] and row["status"] == "草稿" for row in added))
        north, west, east = self.directory()["volumes"]
        self.assertEqual(north, saved | {"chapter_ids": [manual["id"], added[0]["id"], added[2]["id"]]})
        self.assertEqual([(row["title"], row["chapter_ids"]) for row in (west, east)], [("西岸", []), ("东岸", [])])
        self.assertEqual([entry["id"] for entry in receipt], [row["id"] for row in (added[2], east, added[1], added[0], west)])
        package = self.api.get(self.book + "/backup")
        restored = self.api.post("/api/backups/restore", package, 201)
        copy = self.api.get(f"/api/novels/{restored['id']}")
        restored_chapter = copy["chapters"][2]
        self.assertNotEqual(restored_chapter["id"], added[0]["id"])
        self.assertEqual(copy["chapter_volumes"][restored_chapter["id"]], "North")
        self.assertEqual(self.history(restored_chapter["id"])[0]["summary"], "叶舟在灯灭时离港。")
        self.assertEqual(restored_chapter["content"], "")

    def test_same_book_uniqueness_is_per_kind_but_not_per_volume(self):
        first = self.directory()["chapters"][0]
        self.save_volumes([{"title": name, "chapter_ids": []} for name in ("Bay", "BAY", "海岸", "灯塔")])
        self.api.post(self.book + "/chapters", {"title": "  Pier ", "content": "保留"}, 201)
        preview = self.api.publish(chapters="\n".join((
            chapter(first["title"]), chapter("PIER", volume="海岸"), "## 分卷｜bay", chapter("异名卷", volume="bay"),
            "## 分卷｜Sea", "## 分卷｜SEA", chapter("Ship", volume="海岸"), chapter("SHIP", volume="灯塔"),
            chapter("海岸", volume="海岸"), "## 分卷｜Pier",
        )))
        *blocked, draft, volume = preview["items"]
        self.assertEqual(len(blocked), 8)
        self.assertIsNone(draft["blocked"])
        self.assertIsNone(volume["blocked"])
        before = self.state()
        for item in blocked:
            with self.subTest(name=item["name"]):
                self.assertIn("同名", item["blocked"])
                self.api.post(self.url, self.api.selection(preview, draft["key"], item["key"]), 409)
        self.assertEqual(self.state(), before)
        self.api.post(self.url, self.api.selection(preview, draft["key"], volume["key"]))
        self.assertEqual(self.api.get(self.book)["chapters"][:-1], before[1]["chapters"])

    def test_foreign_names_are_neither_blockers_nor_binding_targets(self):
        other = self.api.post("/api/novels", {"title": "远洋"}, 201)
        foreign = f"/api/novels/{other['id']}"
        self.save_volumes([{"title": "远海", "chapter_ids": []}], foreign)
        self.api.post(foreign + "/chapters", {"title": "夜航"}, 201)
        preview = self.api.publish(chapters="## 分卷｜远海\n" + chapter(volume="远海") + "\n" + chapter("孤舟"))
        volume, missing, independent = preview["items"]
        self.assertIsNone(volume["blocked"])
        self.assertIn("缺少", missing["blocked"])
        self.assertIsNone(independent["blocked"])
        self.api.post(foreign + "/chapters", {"title": "孤舟"}, 201)
        self.assertEqual(self.api.preview(), preview)
        original = self.directory(foreign)
        request = self.api.selection(preview, volume["key"], independent["key"])
        self.api.post(self.url.replace(self.book, foreign), request, 404)
        self.api.post(self.url, self.api.selection(preview, missing["key"]), 409)
        self.api.post(self.url, request)
        self.assertEqual(self.directory(foreign), original)
        self.assertEqual(self.api.get(self.book)["chapter_volumes"], {})
        self.assertEqual(self.directory()["chapters"][-1]["title"], "孤舟")
        self.assertIsNone(self.api.preview()["items"][1]["blocked"])

    def test_draft_and_publication_versions_are_bound_even_for_unassigned_chapters(self):
        source = "## 分卷｜海潮\n" + chapter()
        preview = self.api.publish(chapters=source)
        self.api.edit("chapters", chapter("仅草稿"))
        fresh = self.api.preview()
        self.assertEqual([item["name"] for item in fresh["items"]], ["海潮", "夜航"])
        for old, current in zip(preview["items"], fresh["items"], strict=True):
            self.api.post(self.url, self.api.selection(preview, old["key"]), 409)
            self.api.post(self.url, self.api.selection(fresh, old["key"]), 409)
            request = self.api.selection(fresh, current["key"])
            self.api.post(self.url, request | {"published_revision": fresh["revision"]}, 409)
        latest = self.api.publish(chapters=source)
        for old in fresh["items"]:
            self.api.post(self.url, self.api.selection(latest, old["key"]), 409)
        self.assertEqual(len(self.directory()["chapters"]), 1)
        self.assertEqual(self.directory()["volumes"], [])

    def test_directory_revision_and_same_name_volume_replacement_expire_old_keys(self):
        initial, = self.save_volumes([{"title": "前卷", "chapter_ids": []}])
        preview = self.api.publish(world="## 地点｜栈桥\n码头", chapters=chapter(volume="前卷"))
        ordinary, linked = preview["items"]
        request = self.api.selection(preview, ordinary["key"], linked["key"])
        self.save_volumes([{"id": initial["id"], "title": "前卷", "summary": "新概要", "chapter_ids": []}])
        self.api.post(self.url, request, 409)
        updated = self.api.preview()
        self.assertNotEqual(updated["items"][1]["key"], linked["key"])
        replacement, = self.save_volumes([{"title": "前卷", "summary": "新概要", "chapter_ids": []}])
        self.assertNotEqual(initial["id"], replacement["id"])
        self.api.post(self.url, self.api.selection(updated, updated["items"][1]["key"]), 409)
        self.assertEqual(self.api.records(), ([], []))
        self.assertEqual(len(self.directory()["chapters"]), 1)
        fresh = self.api.preview()
        created, = self.api.post(self.url, self.api.selection(fresh, fresh["items"][1]["key"]))["created"]
        self.assertEqual(self.directory()["volumes"], [replacement | {"chapter_ids": [created["id"]]}])

    def test_bound_id_matters_even_if_the_directory_revision_is_unchanged(self):
        initial, = self.save_volumes([{"title": "前卷", "chapter_ids": []}])
        revision = self.directory()["structure_revision"]
        preview = self.api.publish(chapters=chapter(volume="前卷"))
        old_key = preview["items"][0]["key"]
        with main.unit_of_work() as work:
            work.session.execute(update(ChapterVolume).where(
                ChapterVolume.id == initial["id"], ChapterVolume.novel_id == self.api.novel,
            ).values(id="replacement-volume"))
        self.assertEqual(self.directory()["structure_revision"], revision)
        self.api.post(self.url, self.api.selection(preview, old_key), 409)
        fresh = self.api.preview()
        new_key = fresh["items"][0]["key"]
        self.assertNotEqual(old_key, new_key)
        created, = self.api.post(self.url, self.api.selection(fresh, new_key))["created"]
        self.assertEqual(self.directory()["volumes"], [initial | {"id": "replacement-volume", "chapter_ids": [created["id"]]}])

    def test_same_publication_in_another_blueprint_or_restored_copy_cannot_reuse_keys(self):
        source = "## 分卷｜新卷\n" + chapter()
        preview = self.api.publish(chapters=source)
        original = self.api.selection(preview, *(item["key"] for item in preview["items"]))
        restored = self.api.post("/api/backups/restore", self.api.get(self.book + "/backup"), 201)
        copy_book = f"/api/novels/{restored['id']}"
        copied, = self.api.get(copy_book + "/blueprints")
        other = self.api.post(self.book + "/blueprints", {
            "name": "同书第二份", "idea": "卷章相同", "profiles": self.api.blueprint["profiles"],
        }, 201)
        path = f"{self.book}/blueprints/{other['id']}"
        changed = self.api.client.put(path + "/modules/chapters", json={
            "revision": other["revision"], "decision": "accepted", "content": source,
        })
        self.assertEqual(changed.status_code, 200, changed.text)
        self.api.post(path + "/publish", {
            "revision": changed.json()["revision"], "stages": ["chapters"], "confirm_publish": True,
        })
        for target in (path + "/adoption", f"{copy_book}/blueprints/{copied['id']}/adoption"):
            current = self.api.get(target)
            self.assertEqual(self.api.selection(current, *original["keys"]), original)
            for key in original["keys"]:
                self.api.post(target, self.api.selection(current, key), 409)
        self.assertEqual(self.directory()["volumes"], [])
        self.assertEqual(self.directory(copy_book)["volumes"], [])
        self.assertEqual(len(self.directory(copy_book)["chapters"]), 1)

    def test_active_generation_rejects_even_a_fresh_confirmed_selection(self):
        self.api.publish(chapters=chapter())
        with main.unit_of_work() as work:
            blueprint = work.blueprints.get(self.api.novel, self.api.blueprint["id"])
            work.blueprints.create_run(blueprint, "chapters", {})
        current = self.api.get(self.url)
        before = self.state()
        self.api.post(self.url, self.api.selection(current, current["items"][0]["key"]), 409)
        self.assertEqual(self.state(), before)

    def test_revision_change_before_assignment_rolls_back_the_new_blank_chapter(self):
        self.save_volumes([{"title": "前卷", "chapter_ids": []}])
        preview = self.api.publish(chapters=chapter(volume="前卷"))
        request = self.api.selection(preview, preview["items"][0]["key"])
        before = self.state()
        append = VolumeRepository.append

        def change_directory(repository, novel_id, revision, volumes, assignments):
            repository._advance_revision(novel_id, revision)
            return append(repository, novel_id, revision, volumes, assignments)

        with patch.object(VolumeRepository, "append", change_directory):
            self.api.post(self.url, request, 409)
        self.assertEqual(self.state(), before)
        self.assertEqual(len(self.api.post(self.url, request)["created"]), 1)

    def test_renamed_title_collision_and_deleted_chapter_or_volume_do_not_revive_keys(self):
        manual = self.api.post(self.book + "/chapters", {"title": "原名"}, 201)
        preview = self.api.publish(chapters=chapter() + "\n## 分卷｜返航")
        original = self.api.selection(preview, preview["items"][0]["key"])
        for revision, title in enumerate(("夜航", "终名"), start=1):
            response = self.api.client.patch(f"/api/chapters/{manual['id']}", json={
                "revision": revision, "title": title, "content": "", "status": "草稿",
            })
            self.assertEqual(response.status_code, 200, response.text)
            self.api.post(self.url, original, 409)
        current = self.api.preview()
        self.assertIsNone(current["items"][0]["blocked"])
        request = self.api.selection(current, *(item["key"] for item in current["items"]))
        created, volume = self.api.post(self.url, request)["created"]
        path = f"/api/chapters/{created['id']}"
        impact = self.api.get(path + "/deletion-impact")
        response = self.api.client.delete(path, params={
            "revision": impact["revision"], "structure_revision": impact["structure_revision"],
            "confirmed": "true", "policy": "unlink_archive", "impact_token": impact["impact_token"],
        })
        self.assertEqual(response.status_code, 204, response.text)
        self.save_volumes([])
        self.api.post(self.url, self.api.selection(current, created["key"]), 409)
        self.api.post(self.url, self.api.selection(current, volume["key"]), 409)
        self.assertTrue(all(item["blocked"] is None for item in self.api.preview()["items"]))
        self.assertEqual(len(self.directory()["chapters"]), 2)

    def test_capacity_conflicts_are_atomic_and_allow_a_smaller_selection(self):
        self.save_volumes([{"title": f"旧卷{index}", "chapter_ids": []} for index in range(499)])
        preview = self.api.publish(chapters="## 分卷｜甲\n## 分卷｜乙\n" + chapter() + "\n" + chapter("归岸"))
        first, second, draft, another = preview["items"]
        before = self.state()
        self.api.post(self.url, self.api.selection(preview, first["key"], draft["key"], second["key"]), 409)
        self.assertEqual(self.state(), before)
        with patch("backend.app.services.blueprint_chapters.MAX_CHAPTERS", 2):
            self.api.post(self.url, self.api.selection(preview, first["key"], draft["key"], another["key"]), 409)
            self.assertEqual(self.state(), before)
            self.api.post(self.url, self.api.selection(preview, first["key"], draft["key"]))
            blocked = self.api.preview()["items"]
            self.assertIn("上限", blocked[1]["blocked"])
            self.assertIn("上限", blocked[3]["blocked"])
        self.assertEqual(len(self.directory()["volumes"]), 500)

    def test_concurrent_batches_only_create_winning_chapter_and_volume(self):
        self.save_volumes([{"title": "前卷", "chapter_ids": []}])
        preview = self.api.publish(chapters="## 分卷｜东\n## 分卷｜西\n" + chapter(volume="前卷"))
        east, west, draft = preview["items"]
        barrier = Barrier(2)

        def submit(volume):
            body = self.api.selection(preview, volume["key"], draft["key"])
            barrier.wait(timeout=10)
            return self.api.client.post(self.url, json=body)

        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(submit, (east, west)))
        self.assertCountEqual([response.status_code for response in responses], [200, 409])
        winner, = [response.json()["created"] for response in responses if response.is_success]
        directory = self.directory()
        front, new = directory["volumes"]
        self.assertEqual(new["id"], winner[0]["id"])
        self.assertEqual(front["chapter_ids"], [winner[1]["id"]])
        self.assertEqual(len(directory["chapters"]), 2)
        self.assertEqual(sum(event["action"] == "blueprint.adopted" for event in self.api.audit()), 1)

    def test_late_failure_rolls_back_mixed_records_versions_memberships_and_audit(self):
        self.save_volumes([{"title": "前卷", "chapter_ids": []}])
        preview = self.api.publish(world="## 地点｜码头\n渡船", chapters="## 分卷｜后卷\n" + chapter(volume="前卷"))
        request = self.api.selection(preview, *(item["key"] for item in preview["items"]))
        before = self.state()
        original = AuditRepository.record

        def fail_after_flush(repository, action, *args, **kwargs):
            original(repository, action, *args, **kwargs)
            if action == "blueprint.adopted":
                repository.session.flush()
                for model, count in ((Chapter, 2), (ChapterVersion, 2), (ChapterVolume, 2), (VolumeChapter, 1)):
                    self.assertEqual(repository.session.scalar(select(func.count()).select_from(model)), count)
                raise sqlite3.OperationalError("模拟末尾审计失败")

        with patch.object(AuditRepository, "record", fail_after_flush):
            self.api.post(self.url, request, 503)
        self.assertEqual(self.state(), before)
        self.assertEqual(self.api.preview(), preview)
        self.assertEqual(len(self.api.post(self.url, request)["created"]), 3)
