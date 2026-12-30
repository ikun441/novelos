import json
import os
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend import main
from backend.app.models import AuditEvent, BookBlueprint, Entity, StoryPlotLine
from backend.app.repositories.writing import AuditRepository, record_values
from backend.app.schemas.blueprints import STAGES


class BlueprintAdoptionTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(main, "DATABASE", root / "adoption.sqlite3"))
        stack.enter_context(patch("backend.app.core.secrets.LOCAL_ENV_FILE", root / "unused"))
        stack.enter_context(patch.dict(os.environ, {
            "OPENAI_API_KEY": "", "OPENAI_BASE_URL": "", "OPENAI_MODEL": "", "OPENAI_API_FORMAT": "",
        }))
        for transport, method in (
            (httpx.HTTPTransport, "handle_request"), (httpx.AsyncHTTPTransport, "handle_async_request"),
        ):
            guard = stack.enter_context(patch.object(transport, method, side_effect=AssertionError("禁止外部请求")))
            stack.callback(guard.assert_not_called)
        self.client = stack.enter_context(TestClient(main.app))
        self.novel = self.post("/api/novels", {"title": "雾港"}, 201)["id"]
        self.book = f"/api/novels/{self.novel}"
        editor, writer = [self.post("/api/agent-studio/agents", {
            "novel_id": self.novel, "name": name, "role": "planner", "system_prompt": "内部创作指令",
        }, 201)["id"] for name in ("主编", "架构师")]
        self.blueprint = self.post(self.book + "/blueprints", {
            "name": "灯塔", "idea": "寻找失踪的引航员", "synopsis": "## 不应建档的简介\n尚未发布",
            "profiles": {stage: editor if stage == "review" else writer for stage in STAGES},
        }, 201)
        self.url = f"{self.book}/blueprints/{self.blueprint['id']}"
        self.adoption = self.url + "/adoption"

    def get(self, path, expected=200):
        response = self.client.get(path)
        self.assertEqual(response.status_code, expected, response.text)
        return response.json()

    def post(self, path, payload, expected=200):
        response = self.client.post(path, json=payload)
        self.assertEqual(response.status_code, expected, response.text)
        return response.json()

    def edit(self, stage, content):
        response = self.client.put(f"{self.url}/modules/{stage}", json={
            "revision": self.blueprint["revision"], "content": content, "decision": "accepted",
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.blueprint = response.json()

    def publish(self, **modules):
        for stage, content in modules.items():
            self.edit(stage, content)
        self.blueprint = self.post(self.url + "/publish", {
            "revision": self.blueprint["revision"], "stages": list(modules), "confirm_publish": True,
        })
        return self.preview()

    def preview(self):
        data = self.get(self.adoption)
        self.assertEqual(set(data), {"novel_id", "blueprint_id", "revision", "published_revision", "items", "warnings"})
        self.assertEqual((data["novel_id"], data["blueprint_id"]), (self.novel, self.blueprint["id"]))
        self.assertEqual(data["revision"], self.blueprint["revision"])
        self.assertEqual(data["published_revision"], (self.blueprint["published"] or {}).get("revision"))
        self.assertIsInstance(data["items"], list)
        self.assertIsInstance(data["warnings"], list)
        self.assertTrue(all(isinstance(warning, str) and warning for warning in data["warnings"]))
        keys = [item["key"] for item in data["items"]]
        self.assertTrue(all(isinstance(key, str) and key.strip() for key in keys))
        self.assertEqual(len(keys), len(set(keys)))
        return data

    @staticmethod
    def selection(preview, *keys):
        return {
            "revision": preview["revision"], "published_revision": preview["published_revision"],
            "keys": list(keys), "confirm_create": True,
        }

    def records(self, book=None):
        book = book or self.book
        return self.get(book)["entities"], self.get(book + "/plot-lines")

    def audit(self):
        with main.unit_of_work() as work:
            return [record_values(event) | {"details": json.loads(event.details)}
                    for event in work.session.scalars(select(AuditEvent).order_by(AuditEvent.id))]

    def state(self):
        return self.get(self.url), self.records(), self.audit()

    def test_unpublished_accepted_modules_are_not_candidates(self):
        self.edit("world", "## 地点｜码头\n未发布的码头")
        before = self.state()
        preview = self.preview()
        self.assertIsNone(preview["published_revision"])
        self.assertEqual(preview["items"], [])
        self.post(self.adoption, self.selection(preview, "world-1") | {"published_revision": 1}, 409)
        self.assertEqual(self.state(), before)

    def test_partial_publication_skips_accepted_but_omitted_stages_and_warns_about_unsafe_text(self):
        self.edit("world", "## 地点｜东港\n已接受但不发布")
        preview = self.publish(
            characters="人物小传。\n## 人物简介\n不能建档\n## 阿水\n身份：船长\n身份：水手",
            plot="## 未知分类 | 归途\n跳过这条线",
            chapters="## 第一章\n不能建档", review="## 审校意见\n不能建档",
        )
        self.assertEqual(self.blueprint["modules"]["world"]["decision"], "accepted")
        self.assertNotIn("world", self.blueprint["published"]["modules"])
        self.assertIsNotNone(preview["published_revision"])
        self.assertEqual(preview["items"], [])
        for reason in ("简介", "身份", "分类"):
            self.assertTrue(any(reason in warning for warning in preview["warnings"]), preview["warnings"])
        self.assertEqual(self.records(), ([], []))

    def test_selected_entries_create_real_rule_character_and_plot_without_changing_blueprint(self):
        rule_body = "  起雾时不得离港。  \r\n\r\n### 例外\r\n- 救生艇"
        fields = {
            "身份": "守灯人", "职业": "引航员", "核心目标": "找到失踪的妹妹", "恐惧": "潮水倒流",
            "人物弧光": "从逃避到面对", "荣格八维": "直觉敏锐", "大五人格": "开放性高",
        }
        character_body = "\n".join(f"{label}：{value}" for label, value in fields.items())
        character_body += "\n\n随身携带旧船票。"
        plot_body = "灯塔突然熄灭。\n\n第二夜，船队返航。"
        chapters = self.get(self.book)["chapters"]
        preview = self.publish(
            concept="## 创意标题\n不能建档",
            world=f"## 世界规则｜闭港令\r\n{rule_body}\r\n## 岸灯\n未勾选的设定",
            characters=f"## 阿水\n{character_body}",
            plot=f"## 悬疑线 | 熄灯之谜\n{plot_body}\n## 潮声\n未勾选的支线",
        )
        self.assertEqual(preview["warnings"], [])
        expected = {
            "闭港令": ("world", "世界规则", rule_body, {}), "岸灯": ("world", "设定", "未勾选的设定", {}),
            "阿水": ("characters", "角色", character_body, fields),
            "熄灯之谜": ("plot", "悬疑线", plot_body, {}), "潮声": ("plot", "支线", "未勾选的支线", {}),
        }
        self.assertCountEqual([item["name"] for item in preview["items"]], expected.keys())
        keys = {item["name"]: item["key"] for item in preview["items"]}
        for item in preview["items"]:
            stage, kind, content, extracted = expected[item["name"]]
            self.assertEqual(item, {
                "key": keys[item["name"]], "stage": stage, "kind": kind, "name": item["name"],
                "content": content, "fields": extracted, "blocked": None,
            })
        self.assertEqual(self.records(), ([], []))
        self.assertEqual(self.preview(), preview)
        request = self.selection(preview, keys["阿水"], keys["熄灯之谜"], keys["闭港令"])
        result = self.post(self.adoption, request)
        entities, lines = self.records()
        self.assertCountEqual([entity["name"] for entity in entities], ["阿水", "闭港令"])
        self.assertEqual([line["name"] for line in lines], ["熄灯之谜"])
        for record in entities + lines:
            self.assertEqual((record["novel_id"], record["revision"]), (self.novel, 1))
            self.assertEqual(record["kind"], expected[record["name"]][1])
        for entity in entities:
            self.assertEqual(entity["status"], "待确认")
            self.assertEqual(entity["content"], expected[entity["name"]][2])
        by_name = {entity["name"]: entity for entity in entities}
        rule = by_name["闭港令"]
        self.assertEqual(rule["rule_revision"], 1)
        self.assertEqual(rule["rule"], {
            "conditions": [], "applicability": "", "exceptions": [], "related_rule_ids": [], "first_chapter_id": None,
        })
        person = by_name["阿水"]
        for label, field in (("身份", "role"), ("职业", "occupation"), ("核心目标", "external_goal"),
                             ("恐惧", "fear"), ("人物弧光", "arc")):
            self.assertEqual(person["character_profile"][field], fields[label])
        self.assertEqual(person["character_profile"]["identity"], fields["身份"])
        self.assertEqual(person["character_profile"]["core_goal"], fields["核心目标"])
        self.assertEqual(person["jung"]["notes"], fields["荣格八维"])
        self.assertEqual(person["ocean"]["notes"], fields["大五人格"])
        self.assertEqual(lines[0]["description"], plot_body)
        self.assertNotIn("status", lines[0])
        self.assertCountEqual(result.pop("created"), [
            {"key": keys[record["name"]], "id": record["id"], "kind": record["kind"], "name": record["name"]}
            for record in entities + lines
        ])
        metadata = ("novel_id", "blueprint_id", "revision", "published_revision")
        self.assertEqual(result, {key: preview[key] for key in metadata})
        self.assertEqual(self.get(self.url), self.blueprint)
        self.assertEqual(self.get(self.book)["chapters"], chapters)
        after = self.state()
        self.post(self.adoption, request, 409)
        self.assertEqual(self.state(), after)
        self.assertEqual({item["key"] for item in self.preview()["items"] if item["blocked"]}, set(request["keys"]))

    def test_draft_and_publication_revisions_are_checked_independently(self):
        first = self.publish(world="## 灯塔\n正式版正文")
        original = self.selection(first, first["items"][0]["key"])
        self.edit("world", "## 灯塔\n草稿替换内容\n## 新岛\n仅在草稿中")
        self.edit("characters", "## 未发布人物\n不能被导入")
        latest = self.preview()
        self.assertNotEqual(latest["revision"], latest["published_revision"])
        self.assertEqual(latest["items"], first["items"])
        self.post(self.adoption, original, 409)
        current = original | {"revision": latest["revision"]}
        self.post(self.adoption, current | {"published_revision": latest["revision"]}, 409)
        self.assertEqual(self.records(), ([], []))
        result = self.post(self.adoption, current)
        self.assertEqual(result["revision"], latest["revision"])
        self.assertEqual(result["published_revision"], first["published_revision"])
        entities, lines = self.records()
        entity, = entities
        self.assertEqual((entity["kind"], entity["name"], entity["content"]), ("设定", "灯塔", "正式版正文"))
        self.assertEqual(lines, [])
        self.assertEqual(self.get(self.url), self.blueprint)
        replacement = self.publish(world="## 新岛\n新的正式版")
        request = self.selection(replacement, replacement["items"][0]["key"])
        self.post(self.adoption, request | {"published_revision": first["published_revision"]}, 409)
        self.assertEqual(self.records(), (entities, []))
        self.post(self.adoption, request)
        self.assertCountEqual([item["name"] for item in self.records()[0]], ["灯塔", "新岛"])

    def test_explicit_confirmation_and_only_unmodified_known_keys_are_accepted(self):
        preview = self.publish(characters="## 阿水\n身份：引航员")
        item, = preview["items"]
        key = item["key"]
        valid = self.selection(preview, key)
        before = self.state()
        for missing in valid:
            with self.subTest(missing=missing):
                self.post(self.adoption, {field: value for field, value in valid.items() if field != missing}, 422)
        for field, invalid in {
            "confirm_create": [False, 1, "true", None],
            "keys": [[], [key, key], [" "], [key + "\x00"], [key, "unknown"], [key + " "], key, [1], [item]],
            "revision": [False, 0, str(valid["revision"]), 2**53],
            "published_revision": [True, -1, str(valid["published_revision"]), None, 2**53],
            "items": [[item | {"name": "改名"}]], "content": ["伪造正文"], "fields": [{"身份": "冒名者"}],
        }.items():
            for value in invalid:
                with self.subTest(field=field, value=value):
                    self.post(self.adoption, valid | {field: value}, 422)
        self.assertEqual(self.state(), before)

    def test_batch_limit_counts_valid_keys_across_modules(self):
        world = "\n".join(f"## 地点｜岛{index}\n岛屿{index}" for index in range(50))
        preview = self.publish(world=world, plot="## 寻岛\n全员启航")
        keys = [item["key"] for item in preview["items"] if item["stage"] == "world"]
        line, = [item for item in preview["items"] if item["stage"] == "plot"]
        self.assertEqual(len(keys), 50)
        self.post(self.adoption, self.selection(preview, *keys, line["key"]), 422)
        self.assertEqual(self.records(), ([], []))
        result = self.post(self.adoption, self.selection(preview, *keys))
        self.assertCountEqual([item["key"] for item in result["created"]], keys)
        entities, lines = self.records()
        self.assertCountEqual([item["name"] for item in entities], [f"岛{index}" for index in range(50)])
        self.assertEqual(lines, [])
        self.post(self.adoption, self.selection(preview, line["key"]))
        self.assertEqual(self.records()[1][0]["kind"], "支线")

    def test_conflicts_created_after_preview_block_the_whole_batch_but_not_other_kinds(self):
        preview = self.publish(
            world="## 地点｜灯塔\n新地点\n## 组织｜灯塔\n新组织",
            characters="## 阿水\n新人物", plot="## 主线｜返航\n新剧情",
        )
        keys = {item["kind"]: item["key"] for item in preview["items"]}
        self.assertTrue(all(item["blocked"] is None for item in preview["items"]))
        for kind, name in (("地点", "灯塔"), ("角色", "阿水")):
            self.post(self.book + "/entities", {
                "kind": kind, "name": name, "content": "人工原稿", "status": "已确认", "notes": "保留批注",
            }, 201)
        self.post(self.book + "/plot-lines", {"name": "返航", "kind": "主线", "description": "人工剧情"}, 201)
        before = self.state()
        for kind in ("地点", "角色", "主线"):
            with self.subTest(kind=kind):
                self.post(self.adoption, self.selection(preview, keys["组织"], keys[kind]), 409)
                self.assertEqual(self.state(), before)
        blocked = {item["kind"] for item in self.preview()["items"] if item["blocked"]}
        self.assertEqual(blocked, {"地点", "角色", "主线"})
        self.post(self.adoption, self.selection(preview, keys["组织"]))
        entities, lines = self.records()
        original_entities, original_lines = before[1]
        self.assertEqual([item for item in entities if item["kind"] != "组织"], original_entities)
        self.assertEqual(lines, original_lines)
        self.assertEqual([item["content"] for item in entities if item["kind"] == "组织"], ["新组织"])

    def test_duplicate_published_names_are_blocked_even_if_only_one_is_selected(self):
        preview = self.publish(world="## 地点｜Pier\n左岸\n## 地点 | PIER\n右岸", plot="## 归途\n甲\n## 归途\n乙")
        self.assertEqual(len(preview["items"]), 4)
        for item in preview["items"]:
            with self.subTest(key=item["key"]):
                self.assertTrue(item["blocked"])
                self.post(self.adoption, self.selection(preview, item["key"]), 409)
        self.assertEqual(self.records(), ([], []))

    def test_cross_book_requests_are_not_found_and_foreign_names_do_not_block(self):
        other = self.post("/api/novels", {"title": "群岛"}, 201)["id"]
        other_book = f"/api/novels/{other}"
        self.post(other_book + "/entities", {"name": "阿水", "kind": "角色", "content": "另一本书"}, 201)
        self.post(other_book + "/plot-lines", {"name": "归途", "description": "另一条线"}, 201)
        foreign = self.records(other_book)
        preview = self.publish(characters="## 阿水\n本书人物", plot="## 主线｜归途\n本书剧情")
        self.assertTrue(all(item["blocked"] is None for item in preview["items"]))
        request = self.selection(preview, *(item["key"] for item in preview["items"]))
        wrong = self.adoption.replace(self.book, other_book)
        self.get(wrong, 404)
        self.post(wrong, request, 404)
        self.assertEqual(self.records(), ([], []))
        self.post(self.adoption, request)
        entities, lines = self.records()
        self.assertEqual([item["content"] for item in entities], ["本书人物"])
        self.assertEqual([item["description"] for item in lines], ["本书剧情"])
        self.assertEqual(self.records(other_book), foreign)
        events = self.get(f"/api/audit-events?novel_id={other}")
        self.assertFalse(any(event["action"] == "blueprint.adopted" for event in events))

    def test_concurrent_overlapping_selections_create_only_the_winning_batch(self):
        preview = self.publish(
            world="## 地点｜东港\n东岸\n## 地点｜西港\n西岸", characters="## 阿水\n共用人物",
        )
        keys = {item["name"]: item["key"] for item in preview["items"]}
        barrier = Barrier(2)

        def adopt(port):
            request = self.selection(preview, keys[port], keys["阿水"])
            barrier.wait(timeout=10)
            return self.client.post(self.adoption, json=request)

        ports = ["东港", "西港"]
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(adopt, ports))
        self.assertCountEqual([response.status_code for response in results], [200, 409])
        winner, = [port for port, response in zip(ports, results) if response.is_success]
        entities, lines = self.records()
        self.assertCountEqual([entity["name"] for entity in entities], [winner, "阿水"])
        self.assertEqual(lines, [])
        self.assertEqual(self.get(self.url), self.blueprint)
        self.assertEqual(sum(event["action"] == "blueprint.adopted" for event in self.audit()), 1)

    def test_late_audit_failure_rolls_back_flushed_rows_and_events_then_allows_retry(self):
        preview = self.publish(
            world="## 世界规则｜宵禁\n日落关门", characters="## 阿水\n巡夜人", plot="## 暗道\n穿过水门",
        )
        request = self.selection(preview, *(item["key"] for item in preview["items"]))
        before = self.state()
        record = AuditRepository.record

        def fail_after_flush(repository, action, *args, **kwargs):
            record(repository, action, *args, **kwargs)
            if action == "blueprint.adopted":
                session = repository.session
                session.flush()
                entities = session.scalars(select(Entity.name).where(Entity.novel_id == self.novel))
                lines = session.scalars(select(StoryPlotLine.name).where(StoryPlotLine.novel_id == self.novel))
                self.assertCountEqual(entities, ["宵禁", "阿水"])
                self.assertEqual(list(lines), ["暗道"])
                raise sqlite3.OperationalError("模拟审计写入失败")

        with patch.object(AuditRepository, "record", fail_after_flush):
            error = self.post(self.adoption, request, 503)
        self.assertEqual(error["error"]["code"], "database_unavailable")
        self.assertEqual(self.state(), before)
        self.assertEqual(self.preview(), preview)
        self.assertEqual(len(self.post(self.adoption, request)["created"]), 3)

    def test_raw_and_public_audits_exclude_bodies_and_profile_fields(self):
        preview = self.publish(
            world="## 世界规则｜潮汐\n规则密文", characters="## 阿水\n恐惧：心理密文\n人物密文",
            plot="## 归途\n剧情密文",
        )
        self.edit("plot", "## 归途\n草稿密文")
        current = self.preview()
        result = self.post(self.adoption, self.selection(current, *(item["key"] for item in preview["items"])))
        raw = self.audit()
        adopted, = [event for event in raw if event["action"] == "blueprint.adopted"]
        self.assertEqual((adopted["target_type"], adopted["target_id"]), ("book_blueprint", self.blueprint["id"]))
        self.assertEqual(adopted["details"], {
            "novel_id": self.novel, "revision": current["revision"],
            "published_revision": preview["published_revision"], "count": 3,
        })
        for events in (raw, self.get("/api/audit-events"), self.get(f"/api/audit-events?novel_id={self.novel}")):
            targets = {event["target_id"] for event in events}
            self.assertTrue({item["id"] for item in result["created"]}.issubset(targets))
            self.assertIn(adopted["id"], {event["id"] for event in events})
            self.assertNotIn("密文", json.dumps(events, ensure_ascii=False))

    def test_invalid_snapshot_is_rejected_without_falling_back_to_draft(self):
        preview = self.publish(world="## 灯塔\n不得回退到草稿")
        request = self.selection(preview, preview["items"][0]["key"])
        before = self.audit()
        for invalid in (
            "{", {"revision": preview["published_revision"], "modules": self.blueprint["modules"]},
            {"revision": preview["revision"] + 1, "modules": {"world": "## 未发布\n错误版本"}},
            {"revision": preview["published_revision"], "modules": {}},
        ):
            with self.subTest(snapshot=type(invalid).__name__):
                with main.unit_of_work() as work:
                    blueprint = work.session.get(BookBlueprint, self.blueprint["id"])
                    blueprint.published_json = invalid if isinstance(invalid, str) else json.dumps(invalid)
                self.get(self.adoption, 422)
                self.post(self.adoption, request, 422)
                self.assertEqual(self.records(), ([], []))
                self.assertEqual(self.audit(), before)
