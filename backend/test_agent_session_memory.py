import asyncio
import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from backend import main
from backend.app.schemas.agents import AgentProfileCreate, AgentTeamCreate
from backend.app.schemas.writing import RunCreate
from backend.app.services.agent_runtime import execute_run
from backend.app.services.agent_session_memory import bounded_session_outputs


class SessionMemoryBudgetTests(unittest.TestCase):
    def test_empty_memory_has_zero_metadata(self):
        self.assertEqual(bounded_session_outputs([]), ([], {"included_count": 0, "omitted_count": 0, "truncated_count": 0, "output_characters": 0}))

    def test_short_outputs_retain_existing_shape_and_order(self):
        values = [{"agent": "上游甲", "output": "原始结果"}, {"agent": "上游乙", "output": "后续结果"}]
        result, metadata = bounded_session_outputs(values)
        self.assertEqual(result, values)
        self.assertEqual(metadata["included_count"], 2)
        self.assertEqual(metadata["omitted_count"], 0)
        self.assertEqual(metadata["truncated_count"], 0)

    def test_last_eight_eligible_outputs_win_in_declared_order(self):
        values = [{"agent": "审阅" + str(index), "output": str(index)} for index in range(64)]
        result, metadata = bounded_session_outputs(values)
        self.assertEqual(result, values[-8:])
        self.assertEqual(metadata["omitted_count"], 56)
        self.assertNotIn("审阅0", json.dumps(result, ensure_ascii=False))

    def test_single_output_has_an_explicit_four_thousand_character_prefix(self):
        result, metadata = bounded_session_outputs([{"agent": "审阅", "output": "证" * 4001}])
        self.assertEqual(result, [{"agent": "审阅", "output": "证" * 4000, "truncated": True}])
        self.assertEqual(metadata["output_characters"], 4000)
        self.assertEqual(metadata["truncated_count"], 1)

    def test_many_long_outputs_share_the_budget_without_starving_a_selected_parent(self):
        values = [{"agent": str(index), "output": "长" * 20000} for index in range(8)]
        result, metadata = bounded_session_outputs(values)
        self.assertEqual([len(item["output"]) for item in result], [2000] * 8)
        self.assertEqual(metadata, {"included_count": 8, "omitted_count": 0, "truncated_count": 8, "output_characters": 16000})

    def test_exact_limits_do_not_falsely_mark_complete_outputs_as_truncated(self):
        values = [{"agent": str(index), "output": "文" * 2000} for index in range(8)]
        result, metadata = bounded_session_outputs(values)
        self.assertEqual(result, values)
        self.assertEqual(metadata["truncated_count"], 0)
        self.assertEqual(metadata["output_characters"], 16000)

    def test_unicode_characters_are_not_sliced_as_utf8_bytes(self):
        result, metadata = bounded_session_outputs([{"agent": "作者", "output": "🌘" * 4001}])
        self.assertEqual(result[0]["output"], "🌘" * 4000)
        self.assertEqual(metadata["output_characters"], 4000)

    def test_input_is_not_mutated_and_unexpected_fields_are_not_forwarded(self):
        values = [{"agent": "审阅", "output": "文" * 5000, "unexpected": "不能转发"}]
        before = copy.deepcopy(values)
        result, _ = bounded_session_outputs(values)
        self.assertEqual(values, before)
        self.assertEqual(set(result[0]), {"agent", "output", "truncated"})

    def test_malformed_internal_results_fail_instead_of_synthesizing_text(self):
        for values in (None, {}, "text", [None], [{}], [{"agent": 1, "output": "text"}], [{"agent": "agent", "output": None}]):
            with self.subTest(values=values):
                with self.assertRaises(ValueError):
                    bounded_session_outputs(values)


class SessionMemoryRuntimeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(main, "DATABASE", directory / "memory.sqlite3"))
        self.enterContext(patch("backend.app.core.secrets.LOCAL_ENV_FILE", directory / "unused"))
        self.secrets = Mock()
        self.secrets.get_for_reference.return_value = "local-test-only"
        self.settings = lambda _values: {"base_url": "https://offline.invalid/v1", "model": "offline", "api_format": "responses", "streaming": False, "api_key": "local-test-only"}
        main.initialize()

    def create_run(self, parents=1, private=False, parallel=False, retry=False):
        with main.unit_of_work() as work:
            profiles = [work.agents.create(AgentProfileCreate(name="上游" + str(index), role="writer", system_prompt="上游指令", capabilities=["read_world"] if private else [])) for index in range(parents)]
            target = work.agents.create(AgentProfileCreate(name="接收者", role="writer", system_prompt="接收指令", failure_policy="retry" if retry else "stop"))
            team = work.agent_teams.create(AgentTeamCreate(novel_id="novel-moon", name="容量核对团队", members=[
                *[{"profile_id": profile["id"], "depends_on": []} for profile in profiles],
                {"profile_id": target["id"], "depends_on": [profile["id"] for profile in profiles]},
            ]))
            return work.runs.create(RunCreate(novel_id="novel-moon", prompt="检查会话参考", team_id=team["id"], team_parallel=parallel, context={"mode": "full_book"} if private else {}), "model", self.settings({}))

    async def execute(self, run, model):
        await execute_run(run["id"], main.unit_of_work, self.settings, main.ROLES, main.local_analysis, model, secret_store=self.secrets)
        with main.unit_of_work() as work:
            return work.runs.view(run["id"])

    @staticmethod
    def materials(prompt):
        return json.loads(prompt.split("参考材料：", 1)[1])

    async def test_short_results_are_complete_without_a_capacity_warning(self):
        captured = []
        async def model(_client, _settings, system, prompt, *args):
            if "接收者" in system:
                captured.append((system, self.materials(prompt)))
            return "完整短稿"
        current = await self.execute(self.create_run(), model)
        self.assertEqual(current["status"], "completed")
        self.assertEqual(captured[0][1]["previous_agents"], [{"agent": "上游0", "output": "完整短稿"}])
        self.assertNotIn("会话参考受容量限制", captured[0][0])

    async def test_long_results_are_bounded_but_full_saved_artifacts_are_untouched(self):
        captured = []
        async def model(_client, _settings, system, prompt, *args):
            if "接收者" in system:
                captured.append((system, self.materials(prompt)))
                return "最终结果"
            return "证" * 5000 + "完整尾部"
        current = await self.execute(self.create_run(), model)
        self.assertEqual(current["status"], "completed")
        self.assertTrue(current["tasks"][0]["output"].endswith("完整尾部"))
        self.assertEqual(len(captured[0][1]["previous_agents"][0]["output"]), 4000)
        self.assertIs(captured[0][1]["previous_agents"][0]["truncated"], True)
        self.assertIn("不要推测缺失内容", captured[0][0])
        self.assertNotIn("完整尾部", captured[0][1]["previous_agents"][0]["output"])

    async def test_parallel_results_use_dependency_order_not_completion_order(self):
        captured = []
        async def model(_client, _settings, system, prompt, *args):
            if "接收者" in system:
                captured.append(self.materials(prompt))
                return "最终结果"
            name = system.split("你是 NovelOS 的", 1)[1].split("。", 1)[0]
            await asyncio.sleep(0.01 if name.endswith("0") else 0)
            return name + "稿" * 4000
        current = await self.execute(self.create_run(parents=9, parallel=True), model)
        self.assertEqual(current["status"], "completed")
        self.assertEqual([item["agent"] for item in captured[0]["previous_agents"]], ["上游" + str(index) for index in range(1, 9)])
        self.assertEqual(captured[0]["session_memory"], {"included_count": 8, "omitted_count": 1, "truncated_count": 8, "output_characters": 16000})

    async def test_permission_filter_precedes_budget_and_never_discloses_private_counts(self):
        captured = []
        async def model(_client, _settings, system, prompt, *args):
            if "接收者" in system:
                captured.append(self.materials(prompt))
            return "私有结果" * 2000
        current = await self.execute(self.create_run(private=True), model)
        self.assertEqual(current["status"], "completed")
        self.assertEqual(captured[0]["previous_agents"], [])
        self.assertEqual(captured[0]["session_memory"], {"included_count": 0, "omitted_count": 0, "truncated_count": 0, "output_characters": 0})
        self.assertNotIn("私有结果", json.dumps(captured[0], ensure_ascii=False))

    async def test_retries_reuse_the_identical_bounded_memory(self):
        captured = []
        async def model(_client, _settings, system, prompt, *args):
            if "接收者" in system:
                captured.append(prompt)
                if len(captured) == 1:
                    raise ValueError("offline retry")
                return "重试结果"
            return "长" * 5000
        current = await self.execute(self.create_run(retry=True), model)
        self.assertEqual(current["status"], "completed")
        self.assertEqual(len(captured), 2)
        self.assertEqual(captured[0], captured[1])
