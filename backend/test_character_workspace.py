"""Character-only integration coverage, with no provider or external services."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend import main
from backend.app.schemas.writing import RunContextSelection, RunCreate
from backend.app.services.agent_capabilities import capabilities_for_context, filter_agent_context
from backend.app.services.run_context import resolve_run_context


class CharacterWorkspaceTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        for change in (
            patch.object(main, "DATABASE", Path(directory.name) / "character.sqlite3"),
            patch("backend.app.core.secrets.LOCAL_ENV_FILE", Path(directory.name) / ".env.local"),
            patch.dict(os.environ, {key: "" for key in ("OPENAI_API_KEY", "OPENAI_BASE_URL", "OPENAI_MODEL")}),
        ):
            change.start()
            self.addCleanup(change.stop)
        self.client = TestClient(main.app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        self.book = "/novels/" + self.post("/novels", {"title": "测试书"})["id"]
        self.chapter = self.get(self.book)["chapters"][0]["id"]

    def request(self, method, path, body=None, status=200):
        response = self.client.request(method, "/api" + path, json=body)
        self.assertEqual(response.status_code, status, response.text[:500])
        return response.json() if status != 204 else None

    def post(self, path, body):
        return self.request("POST", path, body, 201)

    def get(self, path):
        return self.request("GET", path)

    def entity(self, name, kind="角色", **fields):
        return self.post(self.book + "/entities", {"name": name, "kind": kind, "content": "简介", **fields})

    def test_profile_history_backup_and_capability_boundary(self):
        profile = {
            "role": "主角", "identity": "密使", "aliases": ["舟", "水手"], "appearance": "灰眼",
            "age": "十九", "gender": "女", "occupation": "向导", "origin": "旧港", "family": "独女",
            "growth": "跟船长远行", "personality": "沉稳", "core_goal": "完成使命", "external_goal": "启航",
            "core_desire": "回家", "fear": "大雾", "secret": "密信", "abilities": "辨星", "weaknesses": "晕船",
            "arc": "坦白身世", "ending": "归乡", "notes": "档案私注", "custom_fields": {"信物": "铜铃"},
        }
        functions = {key: {"strength": index * 14, "description": key + "描述", "preference": key + "偏好",
                           "evidence": key + "对白", "notes": key + "备注"}
                     for index, key in enumerate(("Ni", "Ne", "Si", "Se", "Ti", "Te", "Fi", "Fe"))}
        birth = {
            "birthDate": "2001-02-30", "calendar": "农历", "timeZone": "Asia/Shanghai",
            "pillars": {"year": {"stem": "甲", "branch": "子", "tenGod": "正印"},
                        "day": {"stem": "丁", "branch": "卯", "tenGod": "日主"}},
            "elements": {"金": 0, "木": 2}, "notes": "出生私注",
        }
        hero = self.entity("阿舟", character_profile=profile, jung={"functions": functions}, bazi=birth,
                           ocean={"openness": {"score": 0, "evidence": "查看地图", "chapter_id": self.chapter}})
        self.assertEqual(hero["jung"]["functions"], functions)
        self.assertEqual(hero["bazi"]["birthTime"], "")
        self.assertEqual(hero["bazi"]["pillars"]["year"]["tenGod"], "正印")
        self.assertEqual({key: hero["character_profile"][key] for key in profile}, profile)
        path = "/entities/" + hero["id"]
        updated = self.request("PUT", path, {
            "name": hero["name"], "kind": "角色", "content": "修订", "revision": 1,
            "jung": {"functions": functions | {"Ni": functions["Ni"] | {"strength": 100}}},
        })
        with main.unit_of_work() as work:
            sources = resolve_run_context(
                work.session, hero["novel_id"], RunContextSelection(mode="selected", entity_ids=[hero["id"]]),
                character_id=hero["id"], for_run=True,
            )["included"]
        public = filter_agent_context(sources, {"read_characters", "read_relationships", "read_story_graph"})
        self.assertNotIn("read_character_psychology", capabilities_for_context(public))
        for marker in ("铜铃", "密使", "密信", "完成使命", "Ni偏好", "Ni描述", "Ni对白", "Ni备注", "正印", "查看地图"):
            self.assertNotIn(marker, json.dumps(public, ensure_ascii=False))
        private = filter_agent_context(sources, {"read_characters", "read_character_psychology"})
        self.assertIn("read_character_psychology", capabilities_for_context(private))
        self.assertIn("Ni描述", json.dumps(private, ensure_ascii=False))
        backup = self.get(self.book + "/backup")
        copy = self.get("/novels/" + self.post("/backups/restore", backup)["id"])
        restored = copy["entities"][0]
        for key in ("character_profile", "bazi", "jung"):
            self.assertEqual(restored[key], updated[key])
        self.assertEqual(restored["ocean"]["openness"]["chapter_id"], copy["chapters"][0]["id"])
        copied_path = "/entities/" + restored["id"]
        history = self.get(copied_path + "/versions")[0]
        self.assertEqual(history["snapshot"]["jung"]["functions"], functions)
        self.assertEqual(history["snapshot"]["character_profile"], hero["character_profile"])
        self.assertEqual(history["snapshot"]["bazi"], hero["bazi"])
        reverted = self.request("POST", copied_path + "/versions/" + history["id"] + "/restore", {"revision": 2})
        self.assertEqual(reverted["jung"], hero["jung"])

    def test_legacy_empty_fields_and_input_limits(self):
        previous = {"strength": 0, "evidence": "原文"}
        character = self.entity("旧记录", jung={"functions": {"Ni": previous}},
                                character_profile={"role": "向导", "external_goal": "出海"})
        self.assertEqual(character["jung"]["functions"]["Ni"], previous)
        self.assertNotIn("core_goal", character["character_profile"])
        self.assertEqual(character["character_profile"]["external_goal"], "出海")
        invalid: list[dict] = [
            {"character_profile": {"custom_fields": {"  ": "值"}}},
            {"character_profile": {"custom_fields": {"物品": "甲" * 3001}}},
            {"character_profile": {"core_goal": "甲" * 1001}},
            {"jung": {"functions": {"Ti": {"description": "甲" * 1001}}}},
            {"jung": {"functions": {"Te": {"preference": "甲" * 1001}}}},
            {"bazi": {"pillars": {"day": {"tenGod": "甲" * 21}}}},
            {"bazi": {"calendar": "农历", "birthDate": "2001-02-31"}},
        ]
        for fields in invalid:
            with self.subTest(key=next(iter(fields))):
                self.request("POST", self.book + "/entities", {"name": "测试", "content": "测试", **fields}, 422)

    def test_state_links_and_aliases_are_checked_and_survive_restore(self):
        hero, place, event, team = (self.entity(kind, kind) for kind in ("角色", "地理", "剧情节点", "组织"))
        path = "/characters/" + hero["id"]
        other = self.post("/novels", {"title": "另一作品"})
        foreign = self.post("/novels/" + other["id"] + "/entities", {"name": "跨书", "content": "测试", "kind": "事件"})
        for invalid in [
            {"event_entity_id": foreign["id"]}, {"location_entity_id": event["id"]},
            {"faction_entity_id": hero["id"]}, {"recent_event_entity_id": place["id"]},
            {"recent_event_entity_id": event["id"], "event_entity_id": foreign["id"]},
            {"chapter_id": self.chapter, "trigger_chapter_id": "different"},
            {"variables": [{"key": "a", "label": "  "}]},
        ]:
            self.request("PUT", path + "/state", {"revision": 0, **invalid}, 422)
        for invalid in [{"story_time": "   "}, {"chapter_id": self.chapter, "event_entity_id": hero["id"]}]:
            self.request("POST", path + "/appearances", invalid, 422)
        partner = self.entity("伙伴")
        self.request("POST", self.book + "/character-relationships", {
            "left_character_id": hero["id"], "right_character_id": partner["id"],
            "relation_type": "盟友", "event_entity_id": place["id"],
        }, 422)
        state = self.request("PUT", path + "/state", {
            "revision": 0, "chapter_id": self.chapter, "event_entity_id": event["id"],
            "location_entity_id": place["id"], "faction_entity_id": team["id"],
            "variables": [{"key": "trust", "label": "信任", "value_type": "number", "value": "0"}],
            "reason": "当场质问", "story_time": "第一夜",
        })
        self.assertEqual(state["trigger_chapter_id"], self.chapter)
        self.assertEqual(state["recent_event_entity_id"], event["id"])
        self.assertEqual(self.get(path + "/history")[0]["reason"], "当场质问")
        self.request("PUT", path + "/state", {"revision": 1, "story_time": "第二夜"})
        snapshot = self.get(path + "/history")[-1]
        result = self.request("POST", path + "/history/" + snapshot["id"] + "/restore", {"revision": 2})
        self.assertEqual(result["revision"], 3)
        self.assertEqual(result["variables"], state["variables"])
        self.assertEqual(result["recent_event_entity_id"], event["id"])
        copied = self.get("/novels/" + self.post("/backups/restore", self.get(self.book + "/backup"))["id"])
        ids = {entity["name"]: entity["id"] for entity in copied["entities"]}
        copied_state = self.get("/characters/" + ids["角色"] + "/state")
        self.assertEqual(copied_state["recent_event_entity_id"], ids["剧情节点"])
        self.assertEqual(copied_state["trigger_chapter_id"], copied["chapters"][0]["id"])

    def test_restore_deleted_earlier_versions_appends_after_latest_for_both_owners(self):
        left, right = self.entity("左")["id"], self.entity("右")["id"]
        path = "/characters/" + left
        partner = "/characters/" + right
        scenarios: list[tuple[str, str, dict, dict]] = [
            ("knowledge", path + "/knowledge", {"title": "密函"}, {"title": "已拆封"}),
            ("appearance", path + "/appearances", {"chapter_id": self.chapter}, {"appearance_type": "planned"}),
            ("relationship", self.book + "/character-relationships",
             {"relation_type": "朋友", "left_perception": "信任", "right_perception": "利用"}, {"strength": 81}),
        ]
        for kind, endpoint, payload, change in scenarios:
            with self.subTest(kind=kind):
                owners = {"left_character_id": left, "right_character_id": right} if kind == "relationship" else {}
                record = self.post(endpoint, payload | owners)
                item = "/character-" + kind + ("" if kind == "knowledge" else "s") + "/" + record["id"]
                self.request("PUT", item, payload | change | {"revision": 1})
                self.request("DELETE", item + "?revision=2", status=204)
                owner = partner if owners else path
                first = self.get(owner + "/history?record_type=" + kind)[-1]
                restored = self.request("POST", owner + "/history/" + first["id"] + "/restore", {"revision": 0})
                self.assertEqual(restored["revision"], 3)
                self.assertEqual({key: restored[key] for key in payload}, payload)
                self.assertEqual([item["revision"] for item in self.get(path + "/history?record_type=" + kind)],
                                 [3, 2, 1])

    def test_old_same_book_category_is_preserved_but_new_invalid_links_are_rejected(self):
        actor = self.entity("旧档人物")
        event = self.entity("事件设定", "事件")
        path = "/characters/" + actor["id"]
        self.request("PUT", path + "/state", {"revision": 0, "recent_event_entity_id": event["id"]})
        self.request("PUT", "/entities/" + event["id"], {
            "name": "重新分类", "kind": "历史", "content": "保留旧关联", "revision": 1,
        })
        updated = self.request("PUT", path + "/state", {
            "revision": 1, "recent_event_entity_id": event["id"], "action": "启程",
        })
        self.assertEqual(updated["recent_event_entity_id"], event["id"])
        self.request("PUT", path + "/state", {"revision": 2})
        self.request("PUT", path + "/state", {"revision": 3, "recent_event_entity_id": event["id"]}, 422)

    def test_shared_story_anchor_is_atomic_scoped_and_remapped_with_the_book(self):
        hero = self.entity("船员", character_profile={"secret": "人设私密内容"})
        partner = self.entity("伙伴")
        path = "/characters/" + hero["id"]
        event = self.post(self.book + "/story-events", {
            "title": "抢滩", "description": "未公开情节", "world_time": "第二日",
            "world_time_order": 8, "narrative_mode": "flashback", "narrative_time": "回忆",
            "references": [
                {"target_type": "chapter", "target_id": self.chapter, "relation": "发生于", "evidence": "原有证据"},
                {"target_type": "entity", "target_id": hero["id"], "relation": "参与人物"},
            ],
        })
        anchor_path = path + "/story-events/" + event["id"] + "/anchor"
        other = self.post("/novels", {"title": "其他作品"})
        foreign = self.post("/novels/" + other["id"] + "/entities", {"kind": "事件", "name": "远航", "content": "返航"})
        for bad in [
            {"new_name": "  "}, {"entity_id": hero["id"]}, {"entity_id": partner["id"]},
            {"entity_id": foreign["id"]}, {"entity_id": foreign["id"], "new_name": "冲突"},
        ]:
            self.request("POST", anchor_path, {"revision": 1, **bad}, 422)
        self.request("POST", anchor_path.replace(hero["id"], partner["id"]), {"revision": 1, "new_name": "未参与"}, 422)
        with patch("backend.app.repositories.timelines.StoryTimelineRepository.update_event",
                   side_effect=HTTPException(409, "模拟并发冲突")):
            self.request("POST", anchor_path, {"revision": 1, "new_name": "应该回滚"}, 409)
        anchor = self.request("POST", anchor_path, {"revision": 1, "new_name": "抢滩记录"})
        self.assertEqual(anchor["content"], "抢滩记录")
        self.assertNotIn("私密", json.dumps(anchor, ensure_ascii=False))
        self.assertNotIn("未公开情节", json.dumps(anchor, ensure_ascii=False))
        self.request("POST", anchor_path, {"revision": 1, "new_name": "过期"}, 409)
        self.request("POST", anchor_path, {"revision": 2, "entity_id": anchor["id"]}, 409)
        self.assertEqual(len(self.get(self.book)["entities"]), 3)
        self.request("PUT", path + "/state", {
            "revision": 0, "recent_event_entity_id": anchor["id"], "trigger_chapter_id": self.chapter,
        })
        self.post(path + "/appearances", {"chapter_id": self.chapter, "event_entity_id": anchor["id"]})
        self.post(self.book + "/character-relationships", {
            "left_character_id": hero["id"], "right_character_id": partner["id"], "relation_type": "盟友",
            "left_perception": "信任", "right_perception": "戒备", "event_entity_id": anchor["id"],
        })
        line = self.post(self.book + "/timelines", {
            "name": "船员线", "kind": "character", "scope_id": hero["id"],
        })
        self.request("PUT", "/timelines/" + line["id"] + "/events", {"revision": 1, "event_ids": [event["id"]]})
        self.post(self.book + "/plot-nodes", {"title": "转折", "references": [
            {"target_type": "entity", "target_id": hero["id"], "relation": "参与人物"},
            {"target_type": "story_event", "target_id": event["id"], "relation": "事件"},
        ]})
        copied_book = "/novels/" + self.post("/backups/restore", self.get(self.book + "/backup"))["id"]
        copied = self.get(copied_book)
        ids = {item["name"]: item["id"] for item in copied["entities"]}
        copied_workspace = self.get("/characters/" + ids["船员"] + "/workspace")
        self.assertEqual(copied_workspace["state"]["recent_event_entity_id"], ids["抢滩记录"])
        self.assertEqual(copied_workspace["appearances"][0]["event_entity_id"], ids["抢滩记录"])
        self.assertEqual(copied_workspace["relationships"][0]["event_entity_id"], ids["抢滩记录"])
        timeline = self.get(copied_book + "/timelines")[0]
        self.assertEqual(timeline["scope_id"], ids["船员"])
        linked_event = timeline["events"][0]
        self.assertEqual(linked_event["world_time_order"], 8)
        self.assertEqual(linked_event["narrative_mode"], "flashback")
        refs = {item["target_id"]: item for item in linked_event["references"]}
        self.assertEqual(refs[ids["抢滩记录"]]["relation"], "事件设定")
        self.assertEqual(refs[copied["chapters"][0]["id"]]["evidence"], "原有证据")
        self.assertEqual({item["target_id"] for item in self.get(copied_book + "/plot-nodes")[0]["references"]},
                         {ids["船员"], linked_event["id"]})

    def test_state_suggestion_accepts_fence_used_by_prompt_but_waits_for_author(self):
        hero = self.entity("角色")
        with main.unit_of_work() as work:
            run = work.runs.create(RunCreate(
                novel_id=hero["novel_id"], character_id=hero["id"], prompt="【人物状态建议】测试", roles=["editor"],
                context=RunContextSelection(mode="selected", entity_ids=[hero["id"]]),
            ), "local")
            block = {"base_revision": 0, "changes": {"mental_state": "戒备"}, "reason": "风声", "evidence": "听到异响"}
            suggestion = work.characters.capture_state_suggestion(
                run["id"], hero["id"], "```novelo-state-proposal\n" + json.dumps(block) + "\n```",
            )
            self.assertIsNotNone(suggestion)
            self.assertEqual(work.characters.state(hero["id"])["revision"], 0)
            self.assertEqual(suggestion["status"], "pending")
