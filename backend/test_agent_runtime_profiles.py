import json
import os
import tempfile
import unittest
import asyncio
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend import main
from backend.app.schemas.writing import RunCreate
from backend.app.services.agent_runtime import execute_run


class AgentRuntimeProfileTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        for target, value in [
            ("backend.main.DATABASE", Path(directory.name) / "agent-runs.sqlite3"),
            ("backend.app.core.secrets.LOCAL_ENV_FILE", Path(directory.name) / ".env.local"),
        ]:
            change = patch(target, value)
            change.start()
            self.addCleanup(change.stop)
        environment = patch.dict(os.environ, {
            "OPENAI_API_KEY": "", "OPENAI_BASE_URL": "", "OPENAI_MODEL": "", "OPENAI_API_FORMAT": "",
        })
        environment.start()
        self.addCleanup(environment.stop)
        self.client = TestClient(main.app, raise_server_exceptions=False)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def create_profile(self, failure_policy="stop", novel_id="novel-moon", capabilities=None):
        response = self.client.post("/api/agent-studio/agents", json={
            "novel_id": novel_id,
            "capabilities": capabilities or [],
            "name": "自定义审阅员", "role": "continuity-reviewer",
            "description": "检查故事连续性", "system_prompt": "只依据所选资料分析并标注证据。",
            "model": "profile-model",
            "model_params": {"temperature": 0.3, "top_p": 0.8, "max_output_tokens": 777, "reasoning_effort": "medium"},
            "failure_policy": failure_policy, "enabled": True,
        })
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def create_run(self, profile, roles=None):
        roles = roles or ["writer"]
        with main.unit_of_work() as work:
            return work.runs.create(RunCreate(
                novel_id="novel-moon", prompt="写出有证据支持的建议", roles=roles,
                agent_profile_ids={roles[0]: profile["id"]},
            ), "model")

    def test_profile_selection_is_validated_and_frozen_for_reproducible_runs(self):
        profile = self.create_profile()
        with self.assertRaises(HTTPException) as invalid_role:
            with main.unit_of_work() as work:
                work.runs.create(RunCreate.model_validate({
                "novel_id": "novel-moon", "prompt": "run", "roles": ["writer"],
                "agent_profile_ids": {"planner": profile["id"]},
                }), "model")
        self.assertEqual(invalid_role.exception.status_code, 422)
        with self.assertRaises(Exception):
            with main.unit_of_work() as work:
                work.runs.create(RunCreate(
                    novel_id="novel-moon", prompt="run", roles=["planner"],
                    agent_profile_ids={"planner": "missing-profile"},
                ), "model")

        run = self.create_run(profile)
        with main.unit_of_work() as work:
            snapshot = work.runs.view(run["id"], include_context_payload=True)["tasks"][0]["_agent_profile_config"]
        self.assertEqual(snapshot["revision"], 1)
        self.assertEqual(snapshot["capabilities"], [])
        self.assertEqual(snapshot["system_prompt"], profile["system_prompt"])
        changed = {
            key: profile[key]
            for key in (
                "name", "role", "description", "system_prompt",
                "model", "model_params", "failure_policy", "enabled",
            )
        }
        changed["system_prompt"] = "后续版本的新指令。"
        changed["revision"] = profile["revision"]
        calls = []

        async def generate(_client, settings, system_prompt, _user_prompt, max_tokens, model_params=None):
            calls.append((settings, system_prompt, max_tokens, model_params))
            return "基于证据的配置档案输出。"

        asyncio.run(execute_run(
            run["id"], main.unit_of_work, main.settings_data, main.ROLES, main.local_analysis, generate,
        ))
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0]["model"], "profile-model")
        self.assertIn(profile["system_prompt"], calls[0][1])
        self.assertNotIn("后续版本的新指令", calls[0][1])
        self.assertEqual(calls[0][2], 777)
        self.assertEqual(calls[0][3]["temperature"], 0.3)
        updated = self.client.put(f"/api/agent-studio/agents/{profile['id']}", json=changed)
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(updated.json()["revision"], 2)
        with main.unit_of_work() as work:
            saved = work.runs.view(run["id"], include_context_payload=True)
        self.assertEqual(saved["tasks"][0]["agent_profile"], {
            "id": profile["id"], "name": profile["name"],
            "role": profile["role"], "revision": 1,
        })
        audit = json.dumps(self.client.get("/api/audit-events").json(), ensure_ascii=False)
        self.assertNotIn(profile["system_prompt"], audit)
        self.assertEqual(saved["status"], "completed")

    def test_disabled_profiles_and_local_fallback_are_rejected_for_profile_runs(self):
        profile = self.create_profile()
        disabled = {
            key: profile[key]
            for key in (
                "name", "role", "description", "system_prompt",
                "model", "model_params", "failure_policy",
            )
        }
        disabled["enabled"] = False
        disabled["revision"] = profile["revision"]
        response = self.client.put(f"/api/agent-studio/agents/{profile['id']}", json=disabled)
        self.assertEqual(response.status_code, 200, response.text)
        with self.assertRaises(Exception):
            self.create_run(profile)

        with patch.object(main, "settings_data", side_effect=lambda values: {"api_key": ""}), \
                patch.object(main, "execute_run"):
            response = self.client.post("/api/runs", json={
                "novel_id": "novel-moon", "prompt": "use profile", "roles": ["writer"],
                "agent_profile_ids": {"writer": profile["id"]},
            })
        self.assertEqual(response.status_code, 400, response.text)

    def test_run_rejects_profile_bound_to_another_novel(self):
        other_novel = self.client.post("/api/novels", json={"title": "另一部作品"}).json()
        profile = self.create_profile(novel_id=other_novel["id"])
        with self.assertRaises(HTTPException) as foreign_profile:
            self.create_run(profile)
        self.assertEqual(foreign_profile.exception.status_code, 422)

    def test_runtime_filters_sources_images_and_cross_agent_outputs_by_capability(self):
        chapter_reader = self.create_profile(capabilities=["read_chapters", "read_images"])
        project_reader = self.create_profile(capabilities=["read_project"])
        with main.unit_of_work() as work:
            run = work.runs.create(RunCreate(
                novel_id="novel-moon", prompt="检查已授权资料",
                roles=["planner", "writer"],
                agent_profile_ids={"planner": chapter_reader["id"], "writer": project_reader["id"]},
            ), "model")
            stored_run = work.runs.get(run["id"])
            stored_run.context_json = json.dumps({"included": [
                {"type": "project", "id": "novel-moon", "title": "项目资料",
                 "source": "作品资料", "content": {"title": "项目私密标题", "genre": "奇幻", "description": "项目私密简介"}},
                {"type": "chapter", "id": "chapter-secret", "title": "密室章节",
                 "source": "章节 · 第 1 章", "content": {"id": "chapter-secret", "title": "密室章节",
                 "status": "草稿", "position": 0, "content": "章节私密正文"}},
            ], "preview": {"selected": []}}, ensure_ascii=False)
        calls = []

        async def generate(_client, _settings, _system_prompt, user_prompt, _max_tokens, _model_params=None, **kwargs):
            calls.append({"prompt": user_prompt, "images": kwargs.get("images")})
            return "章节权限产物" if len(calls) == 1 else "作品资料产物"

        asyncio.run(execute_run(
            run["id"], main.unit_of_work, main.settings_data, main.ROLES, main.local_analysis, generate,
            images=["临时图片上下文"],
        ))
        self.assertEqual(len(calls), 2)
        self.assertIn("章节私密正文", calls[0]["prompt"])
        self.assertNotIn("项目私密标题", calls[0]["prompt"])
        self.assertEqual(calls[0]["images"], ["临时图片上下文"])
        self.assertIn("项目私密标题", calls[1]["prompt"])
        self.assertNotIn("章节私密正文", calls[1]["prompt"])
        self.assertNotIn("章节权限产物", calls[1]["prompt"])
        self.assertIsNone(calls[1]["images"])

    def story_source(self, resource, **fields):
        response = self.client.post(f"/api/novels/novel-moon/{resource}", json=fields)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def story_fixture(self):
        line = self.story_source("plot-lines", name="渡口案", description="失踪支线证词")
        nodes = []
        for title in ("渡船靠岸", "密信浮现"):
            node = self.story_source("plot-nodes", title=title, summary="只属于剧情线的证据")
            linked = self.client.put(f"/api/plot-nodes/{node['id']}/plot-lines", json={
                "revision": node["revision"], "plot_line_ids": [line["id"]],
            })
            self.assertEqual(linked.status_code, 200, linked.text)
            nodes.append(node["id"])
        self.story_source("plot-edges", source=nodes[0], target=nodes[1], kind="条件", condition="私密条件")
        self.story_source("story-events", title="风雪", description="冰封渡口的证据", world_time_order=-3,
                          narrative_order=3, author_time="仅限作者的备忘")
        self.story_source("story-events", title="春汛", description="另一段时间的证据", world_time_order=6,
                          narrative_order=1)
        return {"mode": "selected", "plot_line_ids": [line["id"]],
                "time_range": {"axis": "world", "start": -3, "end": -3}}

    def story_preview(self, selection, character_id=None):
        response = self.client.post("/api/novels/novel-moon/context-preview", json=selection,
                                    params={"character_id": character_id} if character_id else {})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["preview"]

    def test_story_directory_preview_and_submission_are_scoped_and_bounded(self):
        selection = self.story_fixture()
        directory = self.client.get("/api/novels/novel-moon/context-options").json()
        self.assertEqual(directory["story"]["ranges"], {"world": {"min": -3, "max": 6}, "narrative": {"min": 1, "max": 3}})
        self.assertEqual(set(directory["story"]["plot_lines"][0]), {"id", "name", "kind", "revision"})
        for group in ("chapters", "entities"):
            self.assertTrue(all("content" not in item for item in directory[group]))
        self.assertEqual(self.client.get("/api/novels/missing/context-options").status_code, 404)
        full = self.story_preview({"mode": "full_book"})
        self.assertNotIn("story_snapshot", full)
        self.assertTrue(all(item["type"] in ("project", "chapter", "entity") for item in full["selected"]))
        preview = self.story_preview(selection)
        self.assertEqual([item["type"] for item in preview["selected"]], [
            "project", "plot_line", "plot_node", "plot_node", "plot_edge", "story_event",
        ])
        self.assertEqual(preview["selected"][-1]["title"], "风雪")
        self.assertEqual(len(preview["story_snapshot"]), 64)
        narrative = self.story_preview({"mode": "selected", "time_range": {"axis": "narrative", "start": 1, "end": 1}})
        self.assertEqual(narrative["selected"][-1]["title"], "春汛")
        encoded = json.dumps([directory, preview], ensure_ascii=False)
        for private in ("失踪支线证词", "只属于剧情线的证据", "私密条件", "冰封渡口的证据", "仅限作者的备忘"):
            self.assertNotIn(private, encoded)
        other = self.client.post("/api/novels", json={"title": "外书"}).json()["id"]
        for target, context in ((other, selection), ("novel-moon", selection | {
            "time_range": {"axis": "world", "start": 0, "end": 0},
        })):
            self.assertEqual(self.client.post(f"/api/novels/{target}/context-preview", json=context).status_code, 422)
        request = {"novel_id": "novel-moon", "prompt": "复核", "context": selection}
        with self.assertRaises(HTTPException) as review, main.unit_of_work() as work:
            work.runs.create(RunCreate.model_validate(request), "model", review_suggestion="仅复核一章")
        self.assertEqual(review.exception.status_code, 422)
        for title in ("暴雪", "冰河"):
            self.story_source("story-events", title=title, description="船" * 10000, world_time_order=-3)
        large = self.story_preview(selection)
        self.assertFalse(large["can_run"])
        self.assertNotIn("story_snapshot", large)
        self.assertEqual(large["excluded"][0]["type"], "story_event")
        self.assertGreater(large["excluded_capacity_count"], 0)
        self.assertEqual(self.client.post("/api/runs", json=request).status_code, 413)

    def test_story_snapshot_conflicts_and_frozen_team_sources(self):
        selection = self.story_fixture()
        allowed = self.create_profile(capabilities=["read_story_graph"])
        denied = self.create_profile(capabilities=["read_project", "read_chapters", "read_decisions"])
        team = self.client.post("/api/agent-studio/teams", json={
            "novel_id": "novel-moon", "name": "剧情组", "leader_profile_id": allowed["id"], "members": [
                {"profile_id": allowed["id"], "responsibility": "分析剧情"},
                {"profile_id": denied["id"], "responsibility": "复核", "depends_on": [allowed["id"]]},
            ],
        })
        self.assertEqual(team.status_code, 201, team.text)
        request = {"novel_id": "novel-moon", "prompt": "分析", "context": selection}
        snapshot = self.story_preview(selection)["story_snapshot"]
        with patch.object(main.SECRET_STORE, "get", return_value="test-only"), patch.object(main, "schedule_run") as schedule:
            for bindings in ({}, {"writer": denied["id"]}):
                response = self.client.post("/api/runs", json=request | {
                    "agent_profile_ids": bindings, "expected_story_snapshot": snapshot,
                })
                self.assertEqual(response.status_code, 403, response.text)
            request.update(team_id=team.json()["id"], team_parallel=True)
            self.assertEqual(self.client.post("/api/runs", json=request).status_code, 409)
            self.story_source("story-events", title="新证人", description="雪地脚印", world_time_order=-3)
            stale = self.client.post("/api/runs", json=request | {"expected_story_snapshot": snapshot})
            self.assertEqual(stale.status_code, 409, stale.text)
            self.assertIn("重新核对", stale.json()["error"]["message"])
            schedule.assert_not_called()
            with main.unit_of_work() as work:
                self.assertEqual(work.runs.recent(), [])
            snapshot = self.story_preview(selection)["story_snapshot"]
            self.story_source("story-events", title="范围以外", world_time_order=9)
            created = self.client.post("/api/runs", json=request | {"expected_story_snapshot": snapshot})
            self.assertEqual(created.status_code, 201, created.text)
            schedule.assert_called_once()
        self.assertNotIn("雪地脚印", created.text)
        self.story_source("story-events", title="排队后插入", world_time_order=-3)
        calls = []

        async def generate(_client, _settings, _system, prompt, *_args):
            calls.append(json.loads(prompt.split("参考材料：", 1)[1]))
            return "含剧情的产物"

        with patch.object(main.SECRET_STORE, "get", return_value="test-only"):
            asyncio.run(execute_run(created.json()["id"], main.unit_of_work, main.settings_data,
                                    main.ROLES, main.local_analysis, generate))
        self.assertEqual(len(calls), 2)
        self.assertEqual([item["type"] for item in calls[0]["selected_sources"]], [
            "plot_line", "plot_node", "plot_node", "plot_edge", "story_event", "story_event",
        ])
        for value in ("失踪支线证词", "只属于剧情线的证据", "冰封渡口的证据", "雪地脚印"):
            self.assertIn(value, json.dumps(calls[0], ensure_ascii=False))
            self.assertNotIn(value, json.dumps(calls[1], ensure_ascii=False))
        self.assertEqual(calls[1]["previous_agents"], [])
        for value in ("私密条件", "仅限作者的备忘", "范围以外", "另一段时间的证据", "排队后插入"):
            self.assertNotIn(value, json.dumps(calls, ensure_ascii=False))

    def test_story_context_needs_one_eligible_profile_and_is_not_forwarded_by_appearance_access(self):
        selection = self.story_fixture()
        directory = self.client.get("/api/novels/novel-moon/context-options").json()
        character = next(item for item in directory["entities"] if item["kind"] == "角色")
        allowed = self.create_profile(capabilities=["read_story_graph"])
        provider = self.client.post("/api/agent-studio/providers", json={
            "name": "普通模型", "base_url": "https://provider.example/v1", "model": "writer",
        }).json()
        denied = self.client.post("/api/agent-studio/agents", json={
            "novel_id": "novel-moon", "name": "写手", "role": "writer", "provider_id": provider["id"],
            "system_prompt": "只看章节。", "capabilities": ["read_chapters"],
        }).json()
        request = {"novel_id": "novel-moon", "prompt": "分析", "roles": ["planner", "writer"],
                   "context": selection, "character_id": character["id"],
                   "agent_profile_ids": {"planner": allowed["id"], "writer": denied["id"]},
                   "expected_story_snapshot": self.story_preview(selection, character["id"])["story_snapshot"]}
        with patch.object(main.SECRET_STORE, "has_for_reference", return_value=True), patch.object(main, "schedule_run") as schedule:
            denied_run = self.client.post("/api/runs", json=request)
            self.assertEqual(denied_run.status_code, 403, denied_run.text)
            self.assertIn("同时配置", denied_run.json()["error"]["message"])
            schedule.assert_not_called()
            with main.unit_of_work() as work:
                self.assertEqual(work.runs.recent(), [])
        with patch.object(main.SECRET_STORE, "get", return_value="test-only"), patch.object(main, "schedule_run"):
            created = self.client.post("/api/runs", json=request | {"agent_profile_ids": {"planner": allowed["id"]}})
            self.assertEqual(created.status_code, 201, created.text)
        calls = []

        async def generate(_client, _settings, _system, prompt, *_args):
            calls.append(prompt)
            return "敏感剧情输出"

        with patch.object(main.SECRET_STORE, "get", return_value="test-only"):
            asyncio.run(execute_run(created.json()["id"], main.unit_of_work, main.settings_data,
                                    main.ROLES, main.local_analysis, generate))
        self.assertEqual(len(calls), 2)
        self.assertIn("只属于剧情线的证据", calls[0])
        self.assertIn("appearances_and_story_nodes", calls[1])
        self.assertNotIn("只属于剧情线的证据", calls[1])
        self.assertNotIn("敏感剧情输出", calls[1])

    def create_decision(self, **changes):
        response = self.client.post("/api/novels/novel-moon/decisions", json={
            "title": "关于密道的决定", "reason": "禁用密道的理由", "author_decision": "换成水路。",
            "original_content": "不发送的旧章节", "suggested_content": "不发送的新章节", "status": "rejected",
        } | changes)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def test_decision_context_is_opt_in_bounded_and_same_novel_only(self):
        entry = self.create_decision()
        route = "/api/novels/novel-moon/context-preview"
        full = self.client.post(route, json={"mode": "full_book"}).json()["preview"]
        self.assertEqual(full["selection"]["decision_ids"], [])
        self.assertNotIn("decision", {source["type"] for source in full["selected"]})
        selection = {"mode": "selected", "decision_ids": [entry["id"]]}
        preview = self.client.post(route, json=selection)
        self.assertEqual(preview.status_code, 200, preview.text)
        data = preview.json()["preview"]
        self.assertEqual(data["excluded_capacity_count"], 0)
        self.assertEqual([source["type"] for source in data["selected"]], ["project", "decision"])
        for field in ("original_content", "suggested_content", "reason", "author_decision"):
            self.assertNotIn(entry[field], preview.text)
        other = self.client.post("/api/novels", json={"title": "另一部作品"}).json()
        self.assertEqual(self.client.post(f"/api/novels/{other['id']}/context-preview", json=selection).status_code, 422)
        for ids in ([entry["id"]] * 2, [str(index) for index in range(31)], [" "], ["missing"]):
            self.assertEqual(self.client.post(route, json=selection | {"decision_ids": ids}).status_code, 422)
        large = [self.create_decision(reason="船" * 4000, author_decision="桥" * 4000)["id"] for _ in range(3)]
        selection["decision_ids"] = large
        limited = self.client.post(route, json=selection).json()["preview"]
        self.assertFalse(limited["can_run"])
        self.assertGreater(limited["excluded_capacity_count"], 0)
        self.assertEqual(limited["excluded"][0]["type"], "decision")
        self.assertEqual(self.client.post("/api/runs", json={
            "novel_id": "novel-moon", "prompt": "查看决策", "context": selection,
        }).status_code, 413)

    def test_selected_decisions_reach_only_authorized_profiles_and_never_as_raw_text(self):
        entry = self.create_decision()
        allowed = self.create_profile(capabilities=["read_decisions"])
        denied = self.create_profile(capabilities=["read_project", "read_chapters"])
        payload = {"novel_id": "novel-moon", "prompt": "分析决定", "roles": ["planner", "world", "writer"],
                   "context": {"mode": "selected", "decision_ids": [entry["id"]]}}
        with patch.object(main.SECRET_STORE, "get", return_value="test-only"), patch.object(main, "schedule_run") as schedule:
            for bindings in ({}, {"planner": denied["id"]}):
                rejected = self.client.post("/api/runs", json=payload | {"agent_profile_ids": bindings})
                self.assertEqual(rejected.status_code, 403, rejected.text)
            schedule.assert_not_called()
            created = self.client.post("/api/runs", json=payload | {
                "agent_profile_ids": {"planner": allowed["id"], "world": denied["id"]},
            })
            self.assertEqual(created.status_code, 201, created.text)
            schedule.assert_called_once()
        self.assertNotIn(entry["author_decision"], created.text)
        calls = []

        async def generate(_client, _settings, system, prompt, *_args):
            calls.append((system, json.loads(prompt.split("参考材料：", 1)[1])))
            return "含有历史决定的输出" if len(calls) == 1 else "普通输出"

        asyncio.run(execute_run(created.json()["id"], main.unit_of_work, main.settings_data,
                                main.ROLES, main.local_analysis, generate))
        self.assertEqual(len(calls), 3)
        self.assertIn("已否决", calls[0][0])
        self.assertEqual(len(calls[0][1]["selected_sources"]), 1)
        summary = calls[0][1]["selected_sources"][0]["content"]
        self.assertEqual(set(summary), {"id", "title", "status", "original_status", "revision", "reason", "author_decision", "created_at"})
        self.assertEqual(summary["author_decision"], entry["author_decision"])
        for _, context in calls[1:]:
            encoded = json.dumps(context, ensure_ascii=False)
            for value in (entry["title"], entry["author_decision"], entry["reason"], "含有历史决定的输出"):
                self.assertNotIn(value, encoded)
        for field in ("original_content", "suggested_content"):
            self.assertNotIn(entry[field], json.dumps(calls, ensure_ascii=False))

    def test_decision_permission_and_available_model_must_belong_to_the_same_role(self):
        provider = self.client.post("/api/agent-studio/providers", json={
            "name": "仅规划模型", "base_url": "https://provider.example/v1", "model": "planner",
            "api_format": "responses", "streaming": False,
        }).json()
        planner = self.client.post("/api/agent-studio/agents", json={
            "novel_id": "novel-moon", "name": "规划", "role": "planner", "provider_id": provider["id"],
            "system_prompt": "只看作品资料。", "capabilities": ["read_project"],
        }).json()
        writer = self.create_profile(capabilities=["read_decisions"])
        entry = self.create_decision()
        with patch.object(main.SECRET_STORE, "has_for_reference", return_value=True), patch.object(main, "schedule_run") as schedule:
            response = self.client.post("/api/runs", json={
                "novel_id": "novel-moon", "prompt": "查看决定", "roles": ["planner", "writer"],
                "agent_profile_ids": {"planner": planner["id"], "writer": writer["id"]},
                "context": {"mode": "selected", "decision_ids": [entry["id"]]},
            })
            self.assertEqual(response.status_code, 403, response.text)
            self.assertIn("同时配置", response.json()["error"]["message"])
            schedule.assert_not_called()
        with main.unit_of_work() as work:
            self.assertEqual(work.runs.recent(), [])

    def test_unusable_generation_does_not_complete_or_feed_another_task(self):
        profile = self.create_profile()
        for invalid in (None, "  ", {"text": "unexpected"}):
            with self.subTest(response=invalid):
                run = self.create_run(profile, ["writer", "editor"])
                calls = []

                async def generate(*args, **kwargs):
                    calls.append(True)
                    return invalid

                asyncio.run(execute_run(
                    run["id"], main.unit_of_work, main.settings_data, main.ROLES, main.local_analysis, generate,
                ))
                with main.unit_of_work() as work:
                    saved = work.runs.view(run["id"])
                self.assertEqual(len(calls), 1)
                self.assertEqual(saved["status"], "failed")
                self.assertEqual([task["status"] for task in saved["tasks"]], ["failed", "skipped"])
                self.assertFalse(any(task["output"] for task in saved["tasks"]))

    def test_retry_and_continue_policies_are_applied_to_task_failures(self):
        retry_profile = self.create_profile("retry")
        retry_run = self.create_run(retry_profile)
        attempts = 0

        async def retrying_generate(*_arguments):
            nonlocal attempts
            attempts += 1
            if attempts < 3:
                raise ValueError("transient output failure")
            return "retry succeeded"

        asyncio.run(execute_run(
            retry_run["id"], main.unit_of_work, main.settings_data, main.ROLES, main.local_analysis, retrying_generate,
        ))
        self.assertEqual(attempts, 3)
        self.assertEqual(self.client.get(f"/api/runs/{retry_run['id']}").json()["status"], "completed")

        continue_profile = self.create_profile("continue")
        continue_run = self.create_run(continue_profile, ["planner", "editor"])
        calls = 0

        async def continuing_generate(*_arguments):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise ValueError("first task failed")
            return "second task completed"

        asyncio.run(execute_run(
            continue_run["id"], main.unit_of_work, main.settings_data, main.ROLES, main.local_analysis, continuing_generate,
        ))
        saved = self.client.get(f"/api/runs/{continue_run['id']}").json()
        self.assertEqual(saved["status"], "completed")
        self.assertEqual([task["status"] for task in saved["tasks"]], ["failed", "completed"])
        self.assertEqual(saved["tasks"][1]["output"], "second task completed")
        applied = self.client.post(f"/api/runs/{continue_run['id']}/apply")
        self.assertEqual(applied.status_code, 201, applied.text)
        self.assertEqual(applied.json()["kind"], "note")
        notes = self.client.get("/api/bootstrap").json()["notes"]
        applied_note = next(note for note in notes if note["id"] == applied.json()["id"])
        self.assertIn("second task completed", applied_note["content"])
        self.assertNotIn("first task failed", applied_note["content"])
        self.assertTrue(self.client.get(f"/api/runs/{continue_run['id']}").json()["applied"])
        events = [event["action"] for event in self.client.get("/api/audit-events").json()]
        self.assertIn("run.task_failed_continued", events)


if __name__ == "__main__":
    unittest.main()
