import json
import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch
from xml.etree import ElementTree

from sqlalchemy import select

from backend import test_blueprint_adoption
from backend.app.models import WorldMap
from backend.app.repositories.writing import AuditRepository
from backend.app.schemas.blueprints import STAGES
from backend.app.schemas.writing import WorldMapDocument
from backend.app.services.blueprint_entries import MAX_MAP_FEATURES, parse_entries


class MapEntryTests(unittest.TestCase):
    def test_each_map_is_one_selection_with_counts_and_original_source(self):
        body = ("  区域: 北岸 | 礁石、浅滩。水深2.5米。\r\n地点：西港｜绑定地点：旧港\r\n"
                "~~~~md\r\n## 地图｜示例\r\n地点：示例\r\n~~~~\r\n\r\n地点：灯塔｜值守站")
        items, warnings = parse_entries({
            "world": f"## 地点｜旧港\n港口\n## 地图 | 雾湾 ###\r\n{body}\r\n## 地图｜内海\n区域：孤岛\n## 岛志\n正文",
        })
        self.assertEqual(warnings, [])
        self.assertEqual([(item["key"], item["kind"]) for item in items], [
            ("world-1", "地点"), ("world-2", "地图"), ("world-3", "地图"), ("world-4", "设定"),
        ])
        self.assertEqual(items[1], {
            "stage": "world", "name": "雾湾", "kind": "地图", "content": body, "key": "world-2", "blocked": None,
            "fields": {"区域数": "1", "地点数": "2", "绑定数": "1"},
        })
        self.assertEqual(items[2]["fields"], {"区域数": "1", "地点数": "0", "绑定数": "0"})
        ordinary, warnings = parse_entries({"world": "## 地图学\n旧法\n## 地点｜码头\n区域：旧港"})
        self.assertEqual(warnings, [])
        self.assertEqual([entry["kind"] for entry in ordinary], ["设定", "地点"])
        for stage in ("characters", "plot"):
            items, warnings = parse_entries({stage: "## 地图｜雾湾\n区域：北岸"})
            self.assertEqual(items, [])
            self.assertTrue(warnings)

    def test_bad_map_skips_entire_section_without_falling_back_to_setting(self):
        invalid = [
            "## 地图\n地点：旧港", "## 地图：旧港\n地点：码头", "## 地图｜\n地点：旧港", "## 地图｜湾｜港\n地点：旧港",
            "## 地图-港口\n地点：灯塔", "## 地图草图\n区域：港区",
            "## 地图｜湾\n~~~\n地点：栏内\n~~~", "## 地图｜湾\n    地点：缩进", "## 地图｜湾\n区域：Pier\n地点：PIER",
            "## 地图｜" + "字" * 81 + "\n区域：西", "## 地图｜湾\n" + "地点：名\n" * 2,
            "## 地图｜湾\n" + "\n".join(f"地点：港{index}" for index in range(MAX_MAP_FEATURES + 1)),
        ]
        invalid.extend("## 地图｜湾\n区域：海角\n" + line for line in (
            "额外说明", "### 其他", "路径：航道", "绑定地点：码头", "地点：", "地点：灯塔｜", "区域：｜海堤",
            "地点：北港｜说明｜未知", "地点：灯塔｜绑定地点：", "地点：塔｜绑定地点：港｜绑定地点：镇",
            "地点：北港｜绑定地点 旧城", "地点：北港｜绑定地点",
            "地点：灯塔｜绑定地点：旧港｜备注", "地点：灯塔 区域：北岸", "地点：塔｜绑定ID：id", "- 区域：城",
            "区域：" + "字" * 81, "地点：港｜" + "字" * 1001, "地点：港｜绑定地点：" + "字" * 81,
        ))
        for source in invalid:
            with self.subTest(source=source[:40]):
                items, warnings = parse_entries({"world": f"## 船\n保留\n{source}\n## 地点｜港\n保留"})
                self.assertEqual([item["name"] for item in items], ["船", "港"])
                self.assertEqual(len(warnings), 1)
                self.assertIn("第 3 行", warnings[0])

    def test_untrusted_text_cannot_supply_markup_paths_script_or_external_links(self):
        for unsafe in (
            "<svg onload=alert(1)>", "＜script＞", "javascript:alert(1)", "JaVaScRiPt：跳转", "onload=bad",
            "alert(1)", "&lt;svg&gt;", "data:image/svg+xml;base64,ABC", "url(abc)", "file:///tmp/image",
            "https://example.invalid", "[链接](//example.invalid)", "www.example.invalid", "//host", "https：／／host", "127.0.0.1",
            "\x00", "\u202e隐藏", "{\"path_data\":\"M0 0\"}", "含\t制表符",
        ):
            for title, row in ((unsafe, "区域：山"), ("湾", f"地点：{unsafe}"), ("湾", f"区域：山｜{unsafe}"),
                               ("湾", f"地点：灯塔｜绑定地点：{unsafe}")):
                with self.subTest(unsafe=unsafe, row=row):
                    items, warnings = parse_entries({"world": f"## 地图｜{title}\n{row}\n## 灯塔\n守望"})
                    self.assertEqual([item["name"] for item in items], ["灯塔"])
                    self.assertEqual(len(warnings), 1)
                    self.assertNotIn(unsafe, warnings[0])


class BlueprintMapTests(unittest.TestCase):
    def setUp(self):
        self.api = test_blueprint_adoption.BlueprintAdoptionTests()
        self.addCleanup(self.api.doCleanups)
        self.api.setUp()
        self.url = self.api.adoption
        self.maps = self.api.book + "/maps"

    def place(self, name, book=None, kind="地点"):
        return self.api.post((book or self.api.book) + "/entities", {
            "name": name, "kind": kind, "content": "本书档案",
        }, 201)["id"]

    def test_selection_creates_editable_layers_objects_labels_and_only_requested_bindings(self):
        place_id = self.place("旧港")
        self.place("山门")
        body = ("区域：北岸｜山岭密文\n地点：渡口｜渡船密文｜绑定地点：旧港\n地点：山门\n"
                "~~~示例\n地点：忽略｜绑定地点：不存在\n~~~\n区域：南岸\n地点：南街｜集市")
        self.api.edit("world", "## 地图｜草稿\n地点：不发布")
        self.assertEqual(self.api.preview()["items"], [])
        preview = self.api.publish(world=f"## 地图｜雾港密文\n{body}\n## 地图｜另图\n地点：灯塔\n## 注释\n不勾选")
        first, second, ordinary = preview["items"]
        before = self.api.state()
        self.assertEqual(self.api.preview(), preview)
        self.assertEqual(self.api.get(self.maps), [])
        self.assertEqual(self.api.state(), before)
        self.assertEqual(first["fields"], {"区域数": "2", "地点数": "3", "绑定数": "1"})
        self.assertEqual((first["content"], first["blocked"], ordinary["key"]), (body, None, "world-3"))
        key = first["key"]
        self.assertRegex(key, r"^map-[0-9a-f]{64}$")
        self.assertNotIn(place_id, json.dumps(preview))
        request = self.api.selection(preview, key)
        invalid: list[dict[str, object]] = [
            {"keys": ["world-1"]}, {"keys": [key, key]}, {"confirm_create": False}, {"document": {}},
            {"fields": {}}, {"target_id": place_id}, {"keys": [key + "x"]},
        ]
        for change in invalid:
            self.api.post(self.url, request | change, 422)
        self.assertEqual(self.api.state(), before)
        created, = self.api.post(self.url, request)["created"]
        summary, = self.api.get(self.maps)
        self.assertEqual(created, {"id": summary["id"], "kind": "地图", "key": key, "name": "雾港密文"})
        self.assertEqual(self.api.records(), before[1])
        self.assertEqual(self.api.get(self.api.url), before[0])
        self.assertEqual(self.api.preview()["items"][1], second)
        self.api.post(self.url, request, 409)
        path = "/api/maps/" + created["id"]
        record = self.api.get(path)
        self.assertEqual((record["revision"], record["novel_id"]), (1, self.api.novel))
        self.assertEqual(self.api.get(path + "/versions"), [])
        document = WorldMapDocument.model_validate(record["document"])
        self.assertIsNone(document.background)
        self.assertTrue(all(layer.visible and not layer.locked for layer in document.layers))
        self.assertEqual(len(document.layers), 3)
        self.assertEqual(len(document.objects), 10)
        self.assertTrue(all(not item.path_data for item in document.objects))
        objects = {item.name: item for item in document.objects if item.kind != "label"}
        self.assertEqual({item.text for item in document.objects if item.kind == "label"}, set(objects))
        self.assertEqual([item.name for item in document.objects if item.bindings], ["渡口"])
        binding, = objects["渡口"].bindings
        self.assertEqual((binding.target_type, binding.target_id), ("entity", place_id))
        self.assertEqual((objects["渡口"].notes, objects["北岸"].notes), ("渡船密文", "山岭密文"))
        for region, marker in (("北岸", "渡口"), ("北岸", "山门"), ("南岸", "南街")):
            points = objects[region].points
            self.assertEqual((objects[region].kind, objects[marker].kind), ("polygon", "marker"))
            for axis in ("x", "y"):
                values = [getattr(point, axis) for point in points]
                self.assertTrue(min(values) < getattr(objects[marker], axis) < max(values))
        svg = self.api.client.get(path + "/svg")
        self.assertEqual(svg.status_code, 200)
        tags = [node.tag.split("}")[-1] for node in ElementTree.fromstring(svg.content).iter()]
        self.assertEqual((tags.count("polygon"), tags.count("circle"), tags.count("text")), (2, 3, 5))
        raw = self.api.audit()
        event, = [event for event in raw if event["action"] == "world_map.created"]
        self.assertEqual(event["target_id"], created["id"])
        self.assertEqual(event["details"], {"novel_id": self.api.novel, "revision": 1, "object_count": 10, "layer_count": 3})
        adopted, = [event for event in raw if event["action"] == "blueprint.adopted"]
        self.assertEqual(adopted["details"], {"novel_id": self.api.novel, "revision": preview["revision"],
                                               "published_revision": preview["published_revision"], "count": 1})
        for events in (raw, self.api.get("/api/audit-events")):
            self.assertNotIn("密文", json.dumps(events, ensure_ascii=False))
        objects["渡口"].x += 10
        objects["北岸"].notes = "在工作台修订"
        response = self.api.client.put(path, json={"name": record["name"], "revision": 1, "document": document.model_dump()})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["document"], document.model_dump())
        version, = self.api.get(path + "/versions")
        self.assertEqual(self.api.get(path + "/versions/" + version["id"])["document"], record["document"])
        self.api.post(self.url, self.api.selection(preview, second["key"]))
        self.assertEqual(len(self.api.get(self.maps)), 2)

    def test_backup_restores_the_published_map_with_its_own_place_and_no_duplicate_adoption(self):
        place = self.place("旧港")
        preview = self.api.publish(world="## 地图｜雾湾\n区域：北岸\n地点：渡口｜绑定地点：旧港")
        selection = self.api.selection(preview, preview["items"][0]["key"])
        original, = self.api.post(self.url, selection)["created"]
        for kind in ("json", "zip"):
            with self.subTest(kind=kind):
                export = self.api.client.get(self.api.book + "/backup", params={"format": kind})
                self.assertEqual(export.status_code, 200)
                options = {"content": export.content, "headers": {"Content-Type": "application/" + kind}}
                restored = self.api.client.post("/api/backups/restore", **options)
                self.assertEqual(restored.status_code, 201, restored.text[:400])
                book = "/api/novels/" + restored.json()["id"]
                copy_place, = self.api.get(book)["entities"]
                self.assertNotEqual(place, copy_place["id"])
                summary, = self.api.get(book + "/maps")
                self.assertNotEqual(summary["id"], original["id"])
                chart = self.api.get("/api/maps/" + summary["id"])
                marker, = [obj for obj in chart["document"]["objects"] if obj["kind"] == "marker"]
                self.assertEqual(marker["bindings"][0]["target_id"], copy_place["id"])
                draft, = self.api.get(book + "/blueprints")
                self.assertEqual(draft["published"], self.api.blueprint["published"])
                path = book + "/blueprints/" + draft["id"] + "/adoption"
                candidate, = self.api.get(path)["items"]
                self.assertIn("同名地图", candidate["blocked"])
                self.api.post(path, selection, 409)
                self.assertEqual(self.api.get(book + "/maps"), [summary])

    def test_maximum_length_and_count_fit_workspace_with_or_without_regions(self):
        sources = []
        for index, count in enumerate((0, 1, MAX_MAP_FEATURES)):
            lines = [f"{'区域' if number < count else '地点'}：{str(number).ljust(80, '名')}" for number in range(MAX_MAP_FEATURES)]
            lines[0] += "｜" + "文" * 1000
            sources.append(f"## 地图｜{str(index).ljust(80, '图')}\n" + "\n".join(lines))
        preview = self.api.publish(world="\n".join(sources))
        self.assertEqual(preview["warnings"], [])
        self.assertEqual(len(preview["items"]), 3)
        result = self.api.post(self.url, self.api.selection(preview, *(item["key"] for item in preview["items"])))
        identifiers: set[str] = set()
        for item in result["created"]:
            document = WorldMapDocument.model_validate(self.api.get("/api/maps/" + item["id"])["document"])
            self.assertEqual(len(document.objects), MAX_MAP_FEATURES * 2)
            current = {layer.id for layer in document.layers} | {entry.id for entry in document.objects}
            self.assertFalse(identifiers & current)
            identifiers.update(current)
            self.assertEqual(len({(entry.x, entry.y) for entry in document.objects if entry.kind == "label"}), MAX_MAP_FEATURES)

    def test_missing_wrong_kind_foreign_and_ambiguous_places_never_bind_or_create_implicitly(self):
        other = self.api.post("/api/novels", {"title": "另一本书"}, 201)["id"]
        foreign = f"/api/novels/{other}"
        self.place("Pier", foreign)
        self.place("Pier", kind="组织")
        preview = self.api.publish(world="## 地点｜Pier\n旧址\n## 地图｜海图\n地点：渡口｜绑定地点：PIER")
        place, missing = preview["items"]
        self.assertIn("建档", missing["blocked"])
        self.assertIn("刷新", missing["blocked"])
        self.api.get(self.url.replace(self.api.book, foreign), 404)
        self.api.post(self.url, self.api.selection(preview, place["key"], missing["key"]), 409)
        self.assertEqual(len(self.api.records()[0]), 1)
        self.api.post(self.url, self.api.selection(preview, place["key"]))
        self.api.post(self.url, self.api.selection(preview, missing["key"]), 409)
        available = self.api.preview()["items"][1]
        self.assertIsNone(available["blocked"])
        self.place("pier")
        duplicate = self.api.preview()["items"][1]
        self.assertIn("同名", duplicate["blocked"])
        for item in (available, duplicate):
            self.api.post(self.url, self.api.selection(preview, item["key"]), 409)
        self.assertEqual(self.api.get(self.maps), [])
        self.assertEqual(self.api.get(foreign + "/maps"), [])

    def test_place_revision_and_replacement_expire_entire_selection(self):
        first, second = self.place("港"), self.place("灯塔")
        preview = self.api.publish(world="## 旧城\n旧城志\n## 地图｜海图\n区域：港区｜绑定地点：港\n地点：塔｜绑定地点：灯塔")
        ordinary, item = preview["items"]
        request = self.api.selection(preview, ordinary["key"], item["key"])
        response = self.api.client.put(f"/api/entities/{first}", json={
            "name": "港", "kind": "地点", "content": "修订", "revision": 1,
        })
        self.assertEqual(response.status_code, 200)
        self.api.post(self.url, request, 409)
        updated = self.api.preview()["items"][1]
        self.assertNotEqual(updated["key"], item["key"])
        request = self.api.selection(preview, ordinary["key"], updated["key"])
        self.assertEqual(self.api.client.delete("/api/entities/" + second).status_code, 204)
        self.api.post(self.url, request, 409)
        replacement = self.place("灯塔")
        self.api.post(self.url, request, 409)
        self.assertEqual((len(self.api.records()[0]), self.api.get(self.maps)), (2, []))
        current = self.api.preview()["items"][1]
        created, = self.api.post(self.url, self.api.selection(preview, current["key"]))["created"]
        objects = self.api.get("/api/maps/" + created["id"])["document"]["objects"]
        self.assertEqual([link["target_id"] for obj in objects for link in obj["bindings"]], [first, replacement])

    def test_duplicate_map_names_are_book_scoped_and_never_become_entities(self):
        other = self.api.post("/api/novels", {"title": "别书"}, 201)["id"]
        other_map = self.api.post(f"/api/novels/{other}/maps", {"name": "东海", "document": {}}, 201)
        original = self.api.post(self.maps, {"name": "Port", "document": {}}, 201)
        preview = self.api.publish(world=(
            "## 地图｜PORT\n地点：甲\n## 地图｜Bay\n区域：乙\n## 地图｜ bay \n地点：丙\n"
            "## 地图｜东海\n地点：丁\n## 地点｜东海\n档案\n## 地图｜东海\n错误格式\n## 未知｜误写\n正文"
        ))
        self.assertEqual(len(preview["warnings"]), 2)
        conflict, left, right, available, entity = preview["items"]
        self.assertEqual((available["blocked"], entity["blocked"]), (None, None))
        for item in (conflict, left, right):
            self.assertTrue(item["blocked"])
            self.api.post(self.url, self.api.selection(preview, available["key"], item["key"]), 409)
        self.assertEqual(self.api.records(), ([], []))
        created = self.api.post(self.url, self.api.selection(preview, entity["key"], available["key"]))["created"]
        self.assertEqual([item["kind"] for item in created], ["地点", "地图"])
        self.assertEqual([item["kind"] for item in self.api.records()[0]], ["地点"])
        self.assertEqual(self.api.get("/api/maps/" + original["id"]), original)
        self.assertEqual(self.api.get("/api/maps/" + other_map["id"]), other_map)

    def test_keys_bind_book_blueprint_draft_and_publication_even_without_place(self):
        source = "## 地图｜岛图\n区域：海角"
        preview = self.api.publish(world=source)
        key = preview["items"][0]["key"]
        request = self.api.selection(preview, key)
        other = self.api.post("/api/novels", {"title": "别书"}, 201)["id"]
        for novel in (self.api.novel, other):
            book = f"/api/novels/{novel}"
            profiles = self.api.blueprint["profiles"]
            if novel == other:
                agents = [self.api.post("/api/agent-studio/agents", {
                    "novel_id": novel, "name": name, "role": "planner", "system_prompt": "测试",
                }, 201)["id"] for name in ("主编", "编剧")]
                profiles = {stage: agents[stage == "review"] for stage in STAGES}
            blueprint = self.api.post(book + "/blueprints", {"name": "另图", "idea": "相同", "profiles": profiles}, 201)
            url = f"{book}/blueprints/{blueprint['id']}"
            edited = self.api.client.put(url + "/modules/world", json={
                "revision": blueprint["revision"], "content": source, "decision": "accepted",
            })
            self.assertEqual(edited.status_code, 200, edited.text)
            self.api.post(url + "/publish", {"revision": edited.json()["revision"], "stages": ["world"], "confirm_publish": True})
            other_preview = self.api.get(url + "/adoption")
            self.assertEqual(self.api.selection(other_preview, key), request)
            self.assertNotEqual(other_preview["items"][0]["key"], key)
            self.api.post(url + "/adoption", request, 409)
            self.assertEqual(self.api.get(book + "/maps"), [])
        self.api.edit("world", "## 地图｜草稿\n区域：不得建档")
        self.api.post(self.url, request, 409)
        current = self.api.preview()
        self.assertEqual(current["items"][0]["name"], "岛图")
        self.api.post(self.url, self.api.selection(current, key), 409)
        current_key = current["items"][0]["key"]
        self.api.post(self.url, self.api.selection(current, current_key) | {"published_revision": current["revision"]}, 409)
        latest = self.api.publish(world=source)
        self.api.post(self.url, self.api.selection(latest, current_key), 409)
        self.assertEqual(self.api.get(self.maps), [])

    def test_late_map_rename_and_delete_prevent_replay_until_refresh(self):
        preview = self.api.publish(world="## 雾令\n规则\n## 地图｜岛图\n区域：北岛")
        ordinary, item = preview["items"]
        request = self.api.selection(preview, ordinary["key"], item["key"])
        manual = self.api.post(self.maps, {"name": "岛图", "document": {}}, 201)
        blocked = self.api.preview()["items"][1]
        self.assertTrue(blocked["blocked"])
        self.api.post(self.url, request, 409)
        path = "/api/maps/" + manual["id"]
        self.assertEqual(self.api.get(path), manual)
        response = self.api.client.put(path, json={"name": "旧岛图", "document": {}, "revision": 1})
        self.assertEqual(response.status_code, 200, response.text)
        self.api.post(self.url, request, 409)
        self.api.post(self.url, self.api.selection(preview, blocked["key"]), 409)
        fresh = self.api.selection(preview, self.api.preview()["items"][1]["key"])
        created, = self.api.post(self.url, fresh)["created"]
        self.assertEqual(self.api.client.delete(f"/api/maps/{created['id']}?revision=1").status_code, 204)
        self.api.post(self.url, fresh, 409)
        self.api.post(self.url, request, 409)
        self.assertEqual(self.api.records(), ([], []))
        latest = self.api.preview()["items"][1]
        self.assertIsNone(latest["blocked"])
        self.api.post(self.url, self.api.selection(preview, latest["key"]))
        self.assertCountEqual([entry["name"] for entry in self.api.get(self.maps)], ["旧岛图", "岛图"])

    def test_concurrent_batches_create_one_map_and_only_winning_changes(self):
        self.place("灯塔")
        preview = self.api.publish(world="## 东港\n东\n## 西港\n西\n## 地图｜双港\n地点：塔｜绑定地点：灯塔")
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
        summary, = self.api.get(self.maps)
        self.assertEqual(winner["created"][1]["id"], summary["id"])
        self.assertCountEqual([entry["name"] for entry in self.api.records()[0]], ["灯塔", winner["created"][0]["name"]])
        for action in ("world_map.created", "blueprint.adopted"):
            self.assertEqual(sum(event["action"] == action for event in self.api.audit()), 1)

    def test_late_audit_failure_rolls_back_maps_relationship_history_and_other_entries(self):
        people = [self.place(name, kind="角色") for name in ("叶舟", "陈星")]
        preview = self.api.publish(
            world="## 地图｜东区\n区域：海岛\n## 西港\n保留\n## 地图｜西区\n地点：栈桥",
            characters="## 人物关系｜师徒\n人物甲：叶舟\n人物乙：陈星", plot="## 归航\n回家",
        )
        request = self.api.selection(preview, *(item["key"] for item in preview["items"]))
        before = self.api.state()
        original = AuditRepository.record

        def fail_after_flush(repository, action, *args, **kwargs):
            original(repository, action, *args, **kwargs)
            if action == "blueprint.adopted":
                repository.session.flush()
                names = repository.session.scalars(select(WorldMap.name).where(WorldMap.novel_id == self.api.novel))
                self.assertCountEqual(names, ["东区", "西区"])
                raise sqlite3.OperationalError("模拟审计失败")

        with patch.object(AuditRepository, "record", fail_after_flush):
            self.api.post(self.url, request, 503)
        self.assertEqual(self.api.state(), before)
        self.assertEqual(self.api.get(self.maps), [])
        self.assertEqual(self.api.get(self.api.book + "/character-relationships"), [])
        for person in people:
            self.assertEqual(self.api.get(f"/api/characters/{person}/history?record_type=relationship"), [])
        self.assertEqual(self.api.preview(), preview)
        self.assertEqual(len(self.api.post(self.url, request)["created"]), 5)
