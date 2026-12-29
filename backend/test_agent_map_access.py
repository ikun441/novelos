import asyncio
import base64
import json
import unittest
from io import BytesIO
from unittest.mock import patch

from PIL import Image

from backend import main, test_maps as map_fixture
from backend.app.models import AgentProfile, Run
from backend.app.services.agent_configuration import configuration_digest
from backend.app.services.agent_runtime import execute_run


NOVEL = "novel-moon"
BASE = f"/api/novels/{NOVEL}"
READ = "read_world_map"


class AgentMapAccessTests(unittest.TestCase):
    def setUp(self):
        self.fixture = map_fixture.WorldMapApiTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.client = self.fixture.client
        self.workspace = self.enterContext(patch.object(main.SECRET_STORE, "get", return_value="offline-test-only"))
        self.provider = self.enterContext(patch.object(main.SECRET_STORE, "has_for_reference", return_value=False))
        self.enterContext(patch.object(main.SECRET_STORE, "get_for_reference", return_value="offline-independent"))
        self.schedule = self.enterContext(patch.object(main, "schedule_run"))
        document = map_fixture.map_document([{
            "target_type": "entity", "target_id": self.fixture.create_place()["id"], "evidence": "私人绑定依据",
        }])
        image = BytesIO()
        Image.new("RGB", (2, 2)).save(image, "PNG")
        document["background"] = {"width": 100, "height": 100,
                                  "data_url": "data:image/png;base64," + base64.b64encode(image.getvalue()).decode()}
        document["layers"].append({"id": "secret", "name": "隐藏图层", "kind": "plot", "visible": False})
        document["objects"][0].update(name="雾港 ABC", x=34.567, notes="不能公开的备注", text="对象正文")
        document["objects"].extend([
            {"id": "region", "name": "旧城", "layer_id": "layer-one", "kind": "polygon", "x": -4, "y": 2.416,
             "points": [{"x": 10, "y": 20}, {"x": 50, "y": 0}, {"x": 25, "y": 65}]},
            {"id": "hidden", "layer_id": "secret", "kind": "marker", "name": "隐藏地点"},
            {"id": "empty", "layer_id": "layer-one", "kind": "marker", "name": " "},
            {"id": "label", "layer_id": "layer-one", "kind": "label", "name": "作者标注"},
            {"id": "route", "layer_id": "layer-one", "kind": "path", "name": "秘密小路", "path_data": "M0 0L10 10"},
            {"id": "other", "layer_id": "layer-one", "kind": "marker", "name": "未选地点"},
        ])
        self.record = self.fixture.create_map(document=document)
        self.options = BASE + "/maps/" + self.record["id"] + "/context-objects"
        self.reference = {"map_id": self.record["id"], "revision": 1, "object_ids": ["region", "object-one"]}
        self.context = {"world_map": self.reference}

    def request(self, method, path, expected=200, **options):
        response = self.client.request(method, path, **options)
        self.assertEqual(response.status_code, expected, response.text)
        return response.json() if response.content else None

    def profile(self, name, *grants, **options):
        return self.request("POST", "/api/agent-studio/agents", 201, json={
            "novel_id": NOVEL, "name": name, "role": "writer", "system_prompt": "核对位置。",
            "capabilities": list(grants), **options,
        })

    def preview(self, context, expected=200):
        return self.request("POST", BASE + "/context-preview", expected, json=context)

    def payload(self, profiles, context=None):
        context = self.context if context is None else context
        preview = self.preview(context)["preview"]
        roles = ["planner", "world", "writer", "editor"][:len(profiles)]
        body = {"novel_id": NOVEL, "context": context, "prompt": "核对地点", "roles": roles,
                "agent_profile_ids": {role: item["id"] for role, item in zip(roles, profiles) if item}}
        if "map_snapshot" in preview:
            body["expected_map_snapshot"] = preview["map_snapshot"]
            body["expected_map_recipients"] = {item["id"]: item["revision"] for item in profiles
                                               if item and READ in item["capabilities"]} or {"none": 1}
        if "story_snapshot" in preview:
            body["expected_story_snapshot"] = preview["story_snapshot"]
        return body

    def submit(self, body, expected=201):
        return self.request("POST", "/api/runs", expected, json=body)

    def resume(self, run, expected=202):
        return self.request("POST", f"/api/runs/{run['id']}/resume", expected,
                            json={"novel_id": NOVEL, "confirm_retry": True})

    def execute(self, run, status="completed", on_call=None):
        calls = []

        async def generate(_client, _settings, system, prompt, *_args):
            sources = json.loads(prompt.split("参考材料：", 1)[1])
            calls.append((system, sources))
            if on_call:
                on_call()
            return "仅地图产物" if "world_map" in system else "普通分析"

        asyncio.run(execute_run(run["id"], main.unit_of_work, main.settings_data, main.ROLES,
                                main.local_analysis, generate, secret_store=main.SECRET_STORE))
        result = self.request("GET", f"/api/runs/{run['id']}")
        self.assertEqual(result["status"], status, result)
        return calls

    def test_catalog_lists_only_named_visible_objects_and_paginates_after_search(self):
        page = self.request("GET", self.options + "?revision=1&offset=1&limit=1")
        self.assertEqual((page["total"], page["offset"], page["novel_id"], page["map_id"]), (3, 1, NOVEL, self.record["id"]))
        self.assertEqual(page["items"], [{"id": "region", "name": "旧城", "kind": "polygon",
                                          "bounds": {"left": 6, "top": 2.42, "right": 46, "bottom": 67.42}}])
        places = self.request("GET", self.options, params={"revision": 1, "q": "  abc "})
        self.assertEqual(places["total"], 1)
        self.assertEqual(places["items"], [{"id": "object-one", "kind": "marker", "name": "雾港 ABC", "x": 34.57, "y": 120}])
        self.assertNotIn("background", places)
        for query in ("", "revision=0", "revision=1&limit=101", "revision=1&offset=-1", "revision=1&q=" + "a" * 121):
            self.request("GET", self.options + "?" + query, 422)
        self.request("GET", self.options.replace(NOVEL, "novel-sea") + "?revision=1", 404)
        self.request("POST", "/api/novels/novel-sea/context-preview", 404, json=self.context)

    def test_invalid_or_invisible_references_and_wrong_context_rejected(self):
        for value in ([], [""], [" "], [True], ["a\x00b"], ["region", "region"], ["hidden"], ["empty"], ["label"],
                      ["route"], ["gone"], ["region", "hidden"], ["a" * 121], [str(index) for index in range(33)]):
            self.preview({"world_map": self.reference | {"object_ids": value}}, 422)
        for invalid in ({"revision": True}, {"revision": 0}, {"revision": "1"}, {"revision": 2**53},
                        {"map_id": " "}, {"notes": "另附"}, {"object_ids": "region"}):
            self.preview({"world_map": self.reference | invalid}, 422)
        self.request("POST", BASE + "/context-preview?character_id=person", 422, json=self.context)
        self.schedule.assert_not_called()

    def test_map_only_preview_and_delivery_exclude_sensitive_material_and_object_ids(self):
        result = self.preview(self.context)
        preview = result["preview"]
        self.assertEqual(preview["selection"]["mode"], "selected")
        self.assertIsNone(preview["selection"]["anchor_chapter_id"])
        self.assertEqual([row["type"] for row in preview["selected"]], ["project", "world_map"])
        self.assertEqual(preview["selection"]["world_map"], self.reference)
        self.assertNotIn("story_snapshot", preview)
        safe = result["available"]["map_selection"]
        self.assertEqual([item["name"] for item in safe["objects"]], ["旧城", "雾港 ABC"])
        self.assertEqual((safe["width"], safe["height"], safe["revision"]), (1200, 800, 1))
        reader = self.profile("制图师", READ)
        run = self.submit(self.payload([reader, self.profile("世界观", "read_world"), None, reader]))
        self.assertNotIn("map_recipients", json.dumps(run))
        self.assertNotIn("雾港 ABC", json.dumps(run, ensure_ascii=False))
        first, world, builtin, last = self.execute(run)
        self.assertIn("包围盒", first[0])
        self.assertEqual(first[1]["selected_sources"], [{"type": "world_map", "content": safe}])
        self.assertEqual([item["output"] for item in last[1]["previous_agents"]], ["仅地图产物", "普通分析"])
        for ignored in (world, builtin):
            self.assertNotIn("world_map", str(ignored))
            self.assertNotIn("仅地图产物", str(ignored))
        for hidden in ("私人绑定依据", "不能公开的备注", "隐藏地点", "对象正文", "作者标注", "秘密小路", "未选地点",
                       "object-one", "region", "layer-one", "data:image", self.record["id"]):
            self.assertNotIn(hidden, str(first))

    def test_default_full_book_and_unselected_map_never_grant_map_contents(self):
        reader = self.profile("全图", READ)
        for context in ({}, {"mode": "full_book"}):
            result = self.preview(context)
            self.assertNotIn("map_selection", result["available"])
            self.assertNotIn("map_snapshot", result["preview"])
            self.assertNotIn("world_map", result["preview"]["selection"])
            body = self.payload([reader], context)
            self.submit(body | {"expected_map_recipients": {reader["id"]: 1}}, 422)
            self.assertEqual(self.execute(self.submit(body))[0][1]["selected_sources"], [])

    def test_missing_recipient_digest_or_revision_mismatch_never_schedules(self):
        reader = self.profile("制图师", READ)
        other = self.profile("观察员", READ)
        body = self.payload([reader, other])
        for field in ("expected_map_snapshot", "expected_map_recipients"):
            self.submit({key: value for key, value in body.items() if key != field}, 422)
        for bad in ({}, {reader["id"]: True}, {reader["id"]: 0}, {" ": 1}):
            self.submit(body | {"expected_map_recipients": bad}, 422)
        for bad in ({reader["id"]: 1}, {reader["id"]: 2, other["id"]: 1}):
            self.submit(body | {"expected_map_recipients": bad}, 409)
        self.submit(body | {"character_id": "person"}, 422)
        self.submit(body | {"expected_map_snapshot": "0" * 64}, 409)
        self.submit(body | {"context": {"world_map": self.reference | {"object_ids": ["object-one", "region"]}}}, 409)
        self.submit(self.payload([None]), 403)
        self.submit(self.payload([self.profile("普通档案", "read_world", "read_story_graph")]), 403)
        self.workspace.return_value = ""
        self.submit(self.payload([None]), 403)
        self.submit(body, 400)
        self.schedule.assert_not_called()

    def test_provider_added_after_dispatch_does_not_expand_frozen_readers(self):
        provider = self.request("POST", "/api/agent-studio/providers", 201, json={
            "name": "独立模型", "base_url": "https://provider.invalid/v1", "model": "offline",
        })
        reader = self.profile("本地制图师", READ)
        pending = self.profile("未配置", READ, provider_id=provider["id"])
        self.submit(self.payload([pending]), 403)
        run = self.submit(self.payload([reader, pending]) | {"expected_map_recipients": {reader["id"]: 1}})
        self.provider.return_value = True
        first, second = self.execute(run)
        self.assertIn("world_map", str(first))
        self.assertNotIn("world_map", str(second))
        self.assertFalse(second[1]["previous_agents"])

    def test_parallel_team_combines_plot_research_and_map_without_crossing_domains(self):
        line = self.request("POST", BASE + "/plot-lines", 201, json={"name": "渡口案"})
        document = self.request("POST", BASE + "/research", 201, json={"title": "史料", "content": "私人史料"})
        context = self.context | {"plot_line_ids": [line["id"]], "include_plot_graph": False,
                                  "research_documents": [{"id": document["id"], "revision": 1}]}
        readers = [self.profile("制图师", READ), self.profile("史官", "read_research_documents", "read_plotlines"),
                   self.profile("校对", READ, "read_research_documents", "read_plotlines")]
        team = self.request("POST", "/api/agent-studio/teams", 201, json={
            "novel_id": NOVEL, "name": "核对", "leader_profile_id": readers[2]["id"], "members": [
                {"profile_id": reader["id"], "responsibility": reader["name"],
                 "depends_on": [previous["id"] for previous in readers[:index]]} for index, reader in enumerate(readers)
            ],
        })
        body = self.payload(readers, context)
        self.assertEqual(body["expected_map_snapshot"], body["expected_story_snapshot"])
        run = self.submit(body | {"team_id": team["id"], "team_parallel": True, "agent_profile_ids": {}})
        first, second, third = self.execute(run)
        self.assertEqual([row["type"] for row in first[1]["selected_sources"]], ["world_map"])
        self.assertEqual([row["type"] for row in second[1]["selected_sources"]], ["plot_line", "research_document"])
        self.assertEqual(second[1]["previous_agents"], [])
        self.assertNotIn("私人史料", str(first))
        self.assertNotIn("雾港 ABC", str(second))
        self.assertEqual(len(third[1]["previous_agents"]), 2)

    def test_stale_revision_blocks_directory_preview_enqueue_and_resume(self):
        body = self.payload([self.profile("制图师", READ)])
        run = self.submit(body)
        with main.unit_of_work() as work:
            work.runs.interrupt(run["id"])
        updated = self.fixture.update_map(self.record, "新版")
        self.request("GET", self.options + "?revision=1", 409)
        self.preview(self.context, 409)
        self.submit(body, 409)
        self.resume(run, 409)
        self.request("DELETE", f"/api/maps/{updated['id']}?revision=2", 204)
        self.preview(self.context, 404)
        self.resume(run, 409)
        self.schedule.assert_called_once()

    def test_inflight_map_change_rejects_output_and_stops_further_calls(self):
        reader = self.profile("制图师", READ)
        run = self.submit(self.payload([reader, reader]))
        calls = self.execute(run, "failed", lambda: self.fixture.update_map(self.record, "新版"))
        self.assertEqual(len(calls), 1)
        self.assertFalse(self.request("GET", f"/api/runs/{run['id']}")["tasks"][0]["output"])

    def test_map_change_during_retry_cannot_send_again(self):
        run = self.submit(self.payload([self.profile("制图师", READ, failure_policy="retry")]))

        def change():
            self.fixture.update_map(self.record, "已变更")
            raise OSError("offline retry")

        self.assertEqual(len(self.execute(run, "failed", change)), 1)

    def test_key_or_permission_revoked_before_dispatch_blocks_delivery(self):
        reader = self.profile("制图师", READ)
        body = self.payload([reader])
        run = self.submit(body)
        self.workspace.return_value = ""
        self.assertEqual(self.execute(run, "failed"), [])
        self.workspace.return_value = "offline-test-only"
        run = self.submit(body)
        with main.unit_of_work() as work:
            work.session.get(AgentProfile, reader["id"]).capabilities_json = "[]"
        self.assertEqual(self.execute(run, "failed"), [])

    def test_altered_sources_or_missing_frozen_grants_prevent_dispatch(self):
        body = self.payload([self.profile("制图师", READ)])
        for variant in ("missing", "revision", "flag", "additional", "changed"):
            run = self.submit(body)
            with main.unit_of_work() as work:
                saved = work.session.get(Run, run["id"])
                frozen = json.loads(saved.context_json)
                if variant == "missing":
                    del frozen["map_recipients"]
                elif variant == "revision":
                    frozen["map_recipients"] = {next(iter(frozen["map_recipients"])): True}
                elif variant == "flag":
                    profile = json.loads(saved.tasks[0].agent_profile_snapshot_json)
                    del profile["map_recipient"]
                    saved.tasks[0].agent_profile_snapshot_json = json.dumps(profile)
                else:
                    objects = frozen["included"][-1]["content"]["objects"]
                    if variant == "additional":
                        objects.append(objects[0])
                    else:
                        objects[0]["notes"] = "未授权备注"
                    frozen["preview"]["map_snapshot"] = configuration_digest([
                        NOVEL, frozen["preview"]["selection"], frozen["included"],
                    ])
                saved.context_json = json.dumps(frozen)
            self.assertEqual(self.execute(run, "failed"), [])

    def test_resume_keeps_completed_map_output_only_for_readers(self):
        reader = self.profile("制图师", READ)
        run = self.submit(self.payload([reader, None, reader]))
        with main.unit_of_work() as work:
            work.runs.start(run["id"])
            task_id = run["tasks"][0]["id"]
            work.runs.start_task(run["id"], task_id)
            work.runs.finish_task(run["id"], task_id, "已完成的地图分析")
            work.runs.interrupt(run["id"])
        builtin, last = self.execute(self.resume(run))
        self.assertNotIn("已完成的地图分析", str(builtin))
        self.assertEqual([row["output"] for row in last[1]["previous_agents"]], ["已完成的地图分析"])
