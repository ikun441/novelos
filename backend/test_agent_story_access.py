import asyncio
import json
import unittest
from unittest.mock import patch

from fastapi import HTTPException

from backend import main, test_agent_runtime_profiles as runtime_fixture
from backend.app.models import AgentProfile, Run
from backend.app.services.agent_capabilities import capabilities_for_context, filter_agent_context
from backend.app.services.agent_configuration import configuration_digest
from backend.app.services.agent_runtime import execute_run
from backend.app.services.report_sources import report_materials


NOVEL = "novel-moon"
OVERVIEW = "read_plotlines"
TIMELINE = "read_timeline"
GRAPH = "read_story_graph"


class AgentStoryAccessTests(unittest.TestCase):
    def setUp(self):
        self.fixture = runtime_fixture.AgentRuntimeProfileTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.client = self.fixture.client
        self.workspace = self.enterContext(patch.object(main.SECRET_STORE, "get", return_value="offline-test-only"))
        self.provider = self.enterContext(patch.object(main.SECRET_STORE, "has_for_reference", return_value=False))
        self.provider_key = self.enterContext(patch.object(main.SECRET_STORE, "get_for_reference", return_value=""))
        self.schedule = self.enterContext(patch.object(main, "schedule_run"))
        self.selection = self.fixture.story_fixture() | {"include_plot_graph": False}
        self.overview = self.selection | {"time_range": None}
        self.period = self.selection | {"plot_line_ids": []}

    def profile(self, name, *grants, **options):
        response = self.client.post("/api/agent-studio/agents", json={
            "novel_id": NOVEL, "name": name, "role": "writer", "system_prompt": "核对材料。",
            "capabilities": list(grants), **options,
        })
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def named_provider(self):
        response = self.client.post("/api/agent-studio/providers", json={
            "name": "独立模型", "base_url": "https://provider.invalid/v1", "model": "offline",
        })
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()["id"]

    def submit(self, selection, profiles, expected=201, **fields):
        payload = {"novel_id": NOVEL, "prompt": "检查叙事", "context": selection,
                   "expected_story_snapshot": self.fixture.story_preview(selection).get("story_snapshot")}
        if profiles:
            roles = ["planner", "world", "writer", "editor"][:len(profiles)]
            payload.update(roles=roles, agent_profile_ids={role: profile["id"]
                                                         for role, profile in zip(roles, profiles) if profile})
        response = self.client.post("/api/runs", json=payload | fields)
        self.assertEqual(response.status_code, expected, response.text)
        return response.json()

    def execute(self, run, status="completed", on_call=None):
        calls = []

        async def generate(_client, _settings, system, prompt, *_args):
            references = json.loads(prompt.split("参考材料：", 1)[1])
            name = system.split("的", 1)[1].split("。", 1)[0]
            calls.append((name, references))
            if on_call:
                on_call()
            return name + "的分析"

        asyncio.run(execute_run(run["id"], main.unit_of_work, main.settings_data, main.ROLES,
                                main.local_analysis, generate, secret_store=main.SECRET_STORE))
        saved = self.client.get(f"/api/runs/{run['id']}").json()
        self.assertEqual(saved["status"], status, saved)
        return calls

    def resume(self, run, expected=202):
        response = self.client.post(f"/api/runs/{run['id']}/resume", json={"novel_id": NOVEL, "confirm_retry": True})
        self.assertEqual(response.status_code, expected, response.text)
        return response.json()

    def test_selection_uses_strict_graph_switch_and_bounded_integer_revisions(self):
        for flag in (0, 1, None, "false", [], {}):
            response = self.client.post(f"/api/novels/{NOVEL}/context-preview", json=self.overview | {"include_plot_graph": flag})
            self.assertEqual(response.status_code, 422, response.text)
        for invalid in ({}, {"": 1}, {"profile": 0}, {"profile": True}, {"profile": "1"}, {"profile": 1.5},
                        {"profile": 2**53}, {str(index): 1 for index in range(65)}):
            self.submit(self.overview, [], 422, expected_story_recipients=invalid)
        self.submit({"mode": "full_book"}, [], 422, expected_story_recipients={"profile": 1})
        self.schedule.assert_not_called()

    def test_overview_does_not_expand_graph_or_consume_its_budget(self):
        overview = self.fixture.story_preview(self.overview)
        graph = self.fixture.story_preview({"mode": "selected", "plot_line_ids": self.overview["plot_line_ids"]})
        self.assertTrue(graph["selection"]["include_plot_graph"])
        self.assertFalse(overview["selection"]["include_plot_graph"])
        self.assertEqual([item["type"] for item in overview["selected"]], ["project", "plot_line"])
        self.assertLess(overview["chars"], graph["chars"])
        self.assertLess(overview["estimated_tokens"], graph["estimated_tokens"])
        self.assertNotEqual(overview["story_snapshot"], graph["story_snapshot"])
        self.assertFalse(self.fixture.story_preview(self.period | {"include_plot_graph": True})["selection"]["include_plot_graph"])
        reader = self.profile("全图", GRAPH)
        self.submit(self.overview, [reader], 409, expected_story_snapshot=graph["story_snapshot"])
        run = self.submit(self.overview, [reader])
        references = self.execute(run)[0][1]
        self.assertEqual([item["type"] for item in references["selected_sources"]], ["plot_line"])
        self.assertNotIn("只属于剧情线的证据", json.dumps(references, ensure_ascii=False))

    def test_independent_readers_receive_only_their_material_and_no_cross_domain_outputs(self):
        first = self.profile("概览", OVERVIEW)
        second = self.profile("事件", TIMELINE)
        run = self.submit(self.selection, [first, second, None], expected_story_recipients={first["id"]: 1, second["id"]: 1})
        self.assertNotIn("story_recipients", json.dumps(run))
        self.assertNotIn("失踪支线证词", json.dumps(run, ensure_ascii=False))
        with main.unit_of_work() as work:
            frozen = work.runs.view(run["id"], include_context_payload=True)
            self.assertEqual(frozen["_story_recipients"], {first["id"]: 1, second["id"]: 1})
        calls = self.execute(run)
        self.assertEqual(len(calls), 3)
        self.assertEqual([row["type"] for row in calls[0][1]["selected_sources"]], ["plot_line"])
        self.assertEqual([row["type"] for row in calls[1][1]["selected_sources"]], ["story_event"])
        self.assertEqual(calls[1][1]["selected_sources"][0]["title"], "风雪")
        self.assertEqual(calls[1][1]["previous_agents"], [])
        self.assertEqual(calls[2][1]["previous_agents"], [])
        self.assertNotIn("失踪支线证词", json.dumps(calls[1:], ensure_ascii=False))
        self.assertNotIn("冰封渡口的证据", json.dumps(calls[::2], ensure_ascii=False))
        for private in ("私密条件", "仅限作者的备忘", "另一段时间的证据", "只属于剧情线的证据"):
            self.assertNotIn(private, json.dumps(calls, ensure_ascii=False))

    def test_missing_domain_or_graph_permission_rejects_entire_run(self):
        line = self.profile("概览", OVERVIEW)
        event = self.profile("时段", TIMELINE)
        both = self.profile("双域", OVERVIEW, TIMELINE)
        for readers, selection, reason in (
            ([line], self.selection, "时间段事件"), ([event], self.selection, "剧情线概览"),
            ([line, event], self.selection | {"include_plot_graph": True}, "剧情节点与连线"),
            ([both], self.selection | {"include_plot_graph": True}, "剧情节点与连线"),
        ):
            self.assertIn(reason, self.submit(selection, readers, 403)["error"]["message"])
        self.schedule.assert_not_called()
        with main.unit_of_work() as work:
            self.assertEqual(work.runs.recent(), [])

    def test_late_provider_key_cannot_expand_frozen_recipients(self):
        line = self.profile("概览", OVERVIEW)
        event = self.profile("时段", TIMELINE, provider_id=self.named_provider())
        self.submit(self.selection, [line, event], 403)
        full = self.profile("综合", GRAPH)
        run = self.submit(self.selection, [full, event], expected_story_recipients={full["id"]: 1})
        self.provider.return_value = True
        self.provider_key.return_value = "offline-independent"
        first, second = self.execute(run)
        self.assertEqual(len(first[1]["selected_sources"]), 2)
        self.assertEqual(second[1]["selected_sources"], [])
        self.assertEqual(second[1]["previous_agents"], [])

    def test_recipient_revision_or_membership_drift_requires_reconfirmation(self):
        first = self.profile("概览", OVERVIEW)
        second = self.profile("综合", GRAPH)
        for stale in ({first["id"]: 1}, {first["id"]: 2, second["id"]: 1}, {first["id"]: 1, "gone": 1}):
            response = self.submit(self.overview, [first, second], 409, expected_story_recipients=stale)
            self.assertIn("接收档案", response["error"]["message"])
        self.schedule.assert_not_called()
        run = self.submit(self.overview, [first, first], expected_story_recipients={first["id"]: 1})
        first_call, second_call = self.execute(run)
        self.assertEqual(first_call[1]["selected_sources"], second_call[1]["selected_sources"])
        self.assertEqual(second_call[1]["previous_agents"][0]["output"], "概览的分析")

    def test_parallel_team_filters_dependencies_by_actual_materials_not_just_story_flag(self):
        overview = self.profile("线索", OVERVIEW)
        graph = self.profile("图谱", GRAPH)
        events = self.profile("年表", TIMELINE)
        both = self.profile("交叉复核", OVERVIEW, TIMELINE)
        response = self.client.post("/api/agent-studio/teams", json={
            "novel_id": NOVEL, "name": "分工", "leader_profile_id": graph["id"], "members": [
                {"profile_id": profile["id"], "responsibility": profile["name"],
                 "depends_on": [parent["id"] for parent in parents]}
                for profile, parents in ((overview, []), (events, []), (graph, [overview, events]),
                                         (both, [graph, overview, events]))
            ],
        })
        self.assertEqual(response.status_code, 201, response.text)
        run = self.submit(self.selection | {"include_plot_graph": True}, [], team_id=response.json()["id"], team_parallel=True)
        calls = dict(self.execute(run))
        self.assertEqual([row["type"] for row in calls["图谱"]["selected_sources"]],
                         ["plot_line", "plot_node", "plot_node", "plot_edge", "story_event"])
        for name in ("图谱", "交叉复核"):
            self.assertEqual({row["agent"] for row in calls[name]["previous_agents"]}, {"线索", "年表"})
        self.assertNotIn("只属于剧情线的证据", json.dumps(calls["交叉复核"], ensure_ascii=False))

    def test_narrow_grants_never_include_appearances_foreshadow_links_or_plot_reports(self):
        grants = {OVERVIEW, TIMELINE, "read_foreshadowing"}
        filtered = filter_agent_context([
            {"type": "character_domain", "content": {"appearances_and_story_nodes": ["出场记录"]}},
            {"type": "foreshadowing", "content": {"title": "线索", "plot_node_ids": ["node"], "plot_line_ids": ["line"]}},
        ], grants)
        self.assertEqual(filtered, [{"type": "foreshadowing", "content": {"title": "线索"}}])
        self.assertEqual(capabilities_for_context(filtered), {"read_foreshadowing"})
        with main.unit_of_work() as work, self.assertRaises(HTTPException) as blocked:
            report_materials(work.session, NOVEL, "plot", None, grants)
        self.assertEqual(blocked.exception.status_code, 403)

    def test_workspace_key_revoked_after_enqueue_prevents_dispatch(self):
        run = self.submit(self.period, [self.profile("年表", TIMELINE)])
        self.workspace.return_value = ""
        self.assertEqual(self.execute(run, "failed"), [])

    def test_retry_never_reuses_a_removed_workspace_key(self):
        run = self.submit(self.overview, [self.profile("线索", OVERVIEW, failure_policy="retry")])

        def revoke():
            self.workspace.return_value = ""
            raise OSError("offline retry")

        calls = self.execute(run, "failed", revoke)
        self.assertEqual(len(calls), 1)

    def test_inflight_profile_revocation_discards_result(self):
        reader = self.profile("线索", OVERVIEW)
        run = self.submit(self.overview, [reader])

        def revoke():
            with main.unit_of_work() as work:
                work.session.get(AgentProfile, reader["id"]).capabilities_json = "[]"

        self.assertEqual(len(self.execute(run, "failed", revoke)), 1)
        saved = self.client.get(f"/api/runs/{run['id']}").json()
        self.assertFalse(saved["tasks"][0]["output"])

    def test_changed_material_and_unselected_graph_fail_before_model_call(self):
        reader = self.profile("图谱", GRAPH)
        for recompute in (False, True):
            run = self.submit(self.overview, [reader])
            with main.unit_of_work() as work:
                saved = work.session.get(Run, run["id"])
                frozen = json.loads(saved.context_json)
                frozen["included"].append({"id": "extra", "type": "plot_node", "content": {"summary": "越界"}})
                if recompute:
                    frozen["preview"]["story_snapshot"] = configuration_digest([
                        NOVEL, frozen["preview"]["selection"], frozen["included"],
                    ])
                saved.context_json = json.dumps(frozen)
            self.assertEqual(self.execute(run, "failed"), [])

    def test_legacy_or_altered_recipient_information_blocks_resume(self):
        reader = self.profile("图谱", GRAPH)
        another = self.profile("外部", OVERVIEW, provider_id=self.named_provider())
        for variant in ("missing", "revision", "flag", "profile"):
            run = self.submit(self.overview, [reader, another])
            with main.unit_of_work() as work:
                work.runs.interrupt(run["id"])
                saved = work.session.get(Run, run["id"])
                frozen = json.loads(saved.context_json)
                if variant == "missing":
                    del frozen["story_recipients"]
                elif variant == "revision":
                    frozen["story_recipients"][reader["id"]] = True
                elif variant == "flag":
                    task = next(task for task in saved.tasks if task.role == "world")
                    profile = json.loads(task.agent_profile_snapshot_json)
                    profile["story_recipient"] = True
                    task.agent_profile_snapshot_json = json.dumps(profile)
                else:
                    work.session.get(AgentProfile, reader["id"]).revision += 1
                saved.context_json = json.dumps(frozen)
            self.provider.return_value = True
            self.resume(run, 409)
            self.provider.return_value = False
            self.assertEqual(self.client.get(f"/api/runs/{run['id']}").json()["status"], "interrupted")
        self.assertEqual(self.schedule.call_count, 4)

    def test_resumed_run_reuses_only_same_domain_results(self):
        line = self.profile("概览", OVERVIEW)
        event = self.profile("年表", TIMELINE)
        run = self.submit(self.selection, [line, event, line])
        with main.unit_of_work() as work:
            work.runs.start(run["id"])
            task_id = run["tasks"][0]["id"]
            work.runs.start_task(run["id"], task_id)
            work.runs.finish_task(run["id"], task_id, "原始概览产物")
            work.runs.interrupt(run["id"])
        self.fixture.story_source("story-events", title="后来补入", world_time_order=-3)
        resumed = self.resume(run)
        self.assertEqual(resumed["resumed_from_id"], run["id"])
        first, second = self.execute(resumed)
        self.assertEqual(first[1]["previous_agents"], [])
        self.assertEqual([row["title"] for row in first[1]["selected_sources"]], ["风雪"])
        self.assertEqual([row["output"] for row in second[1]["previous_agents"]], ["原始概览产物"])
