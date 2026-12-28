import asyncio
import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import patch

from sqlalchemy import select

from backend import main
from backend.app.models import AgentProfile, AnalysisReport, AuditEvent, BookBlueprintRun
from backend.app.services.agent_configuration import configuration_digest
from backend.app.services import blueprint_runtime, report_runtime
from backend import test_blueprint_api as blueprint_fixture, test_reports as report_fixture


class ConfigurationDigestTests(unittest.TestCase):
    def test_digest_preserves_types_and_hides_configuration_text(self):
        self.assertEqual(configuration_digest({"a": 1, "b": "创作"}),
                         configuration_digest({"b": "创作", "a": 1}))
        self.assertNotEqual(configuration_digest({"revision": True}), configuration_digest({"revision": 1}))
        self.assertRegex(configuration_digest({"system_prompt": "不公开的创作规则"}), r"^[a-f0-9]{64}$")
        for value in (float("nan"), float("inf"), {"invalid"}):
            with self.subTest(value=value), self.assertRaises((ValueError, TypeError)):
                configuration_digest(value)


class BlueprintConfigurationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.fixture = blueprint_fixture.BlueprintApiTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()

    def change_profile(self, **changes):
        with main.unit_of_work() as work:
            profile = work.session.get(AgentProfile, self.fixture.writer)
            previous = {field: getattr(profile, field) for field in changes}
            for field, value in changes.items():
                setattr(profile, field, value)
            return previous

    async def execute(self):
        run_id = self.fixture.get()["run"]["id"]
        await blueprint_runtime.execute_blueprint(
            run_id, main.unit_of_work, main.settings_data, main.SECRET_STORE, self.fixture.model,
        )
        return self.fixture.get()

    def failed(self, current, stage="world"):
        self.assertEqual(current["run"]["status"], "failed")
        self.assertEqual(current["modules"][stage]["content"], "")
        self.assertNotIn("local-test-only", json.dumps(current, ensure_ascii=False))

    async def test_unversioned_profile_changes_before_dispatch_are_rejected(self):
        for changes in (
            {"system_prompt": "后来指令"}, {"model_params_json": '{"temperature": 0.7}'},
            {"capabilities_json": '["read_world"]'}, {"failure_policy": "continue"}, {"name": "新名"},
        ):
            with self.subTest(changes=changes):
                self.fixture.start(stage="world")
                previous = self.change_profile(**changes)
                self.failed(await self.execute())
                self.change_profile(**previous)
        self.fixture.model.assert_not_awaited()

    async def test_unversioned_profile_change_during_model_call_discards_output(self):
        self.fixture.start(stage="world")

        async def change(*args):
            self.change_profile(system_prompt="新的内部规则")
            return "不能写入的草稿"

        self.fixture.model.side_effect = change
        self.failed(await self.execute())
        self.fixture.model.assert_awaited_once()
        self.fixture.action("retry", 409, confirm_retry=True)

    async def test_unversioned_provider_metadata_changes_are_rejected(self):
        provider = self.fixture.post("/api/agent-studio/providers", {
            "name": "独立模型", "base_url": "https://offline.invalid/v1", "model": "原模型",
        }, 201)
        self.change_profile(provider_id=provider["id"])
        for field, value in (("name", "新连接名"), ("model", "新模型"), ("base_url", "https://changed.invalid/v1")):
            with self.subTest(field=field):
                self.fixture.start(stage="world")
                with main.unit_of_work() as work:
                    setattr(work.providers.get(provider["id"]), field, value)
                self.failed(await self.execute())
                with main.unit_of_work() as work:
                    setattr(work.providers.get(provider["id"]), field, provider[field])
        self.fixture.model.assert_not_awaited()

    async def test_old_and_boolean_confused_grants_do_not_resume(self):
        for mutation in ("legacy", "boolean", "null", "malformed"):
            with self.subTest(mutation=mutation):
                self.fixture.start(stage="world")
                with main.unit_of_work() as work:
                    run = work.session.get(BookBlueprintRun, self.fixture.get()["run"]["id"])
                    values = json.loads(run.grants_json)
                    if mutation == "legacy":
                        for profile in values["profiles"].values():
                            profile.pop("profile_configuration")
                    elif mutation == "boolean":
                        values["profiles"][self.fixture.writer]["revision"] = True
                    run.grants_json = ("null" if mutation == "null" else "{" if mutation == "malformed"
                                       else json.dumps(values))
                self.failed(await self.execute())
                self.fixture.action("retry", 409, confirm_retry=True)
        self.fixture.model.assert_not_awaited()

    async def test_runtime_grants_replacement_during_generation_is_rejected(self):
        self.fixture.start(stage="world")

        async def change(*args):
            with main.unit_of_work() as work:
                run = work.session.get(BookBlueprintRun, self.fixture.get()["run"]["id"])
                run.grants_json = json.dumps(json.loads(run.grants_json), indent=2)
            return "替换快照后的结果"

        self.fixture.model.side_effect = change
        self.failed(await self.execute())

    async def test_unversioned_blueprint_material_changes_reject_inflight_output(self):
        self.fixture.start(stage="world")

        async def change(*args):
            with main.unit_of_work() as work:
                work.blueprints.get(self.fixture.novel, self.fixture.draft["id"]).world = "未推进版本的后来输入"
            return "基于旧资料的结果"

        self.fixture.model.side_effect = change
        self.failed(await self.execute())

    async def test_provider_key_rotation_during_generation_discards_output(self):
        self.fixture.start(stage="world")

        async def rotate(*args):
            self.fixture.secret.return_value = "replacement-test-only-key"
            return "旧请求结果"

        self.fixture.model.side_effect = rotate
        self.failed(await self.execute())

    async def test_prior_completed_modules_remain_after_later_revocation(self):
        self.fixture.start()

        async def generate(*args):
            if self.fixture.model.await_count == 2:
                self.change_profile(system_prompt="变更后的规则")
                return "拒收世界模块"
            return "已确认接收的创意草稿"

        self.fixture.model.side_effect = generate
        current = await self.execute()
        self.failed(current)
        self.assertEqual(current["modules"]["concept"]["content"], "已确认接收的创意草稿")
        self.assertEqual(self.fixture.model.await_count, 2)

    async def test_snapshot_contains_digests_not_private_profile_text(self):
        self.fixture.start(stage="world")
        with main.unit_of_work() as work:
            run = work.session.get(BookBlueprintRun, self.fixture.get()["run"]["id"])
            for private in ("local-test-only", "内部创作指令"):
                self.assertNotIn(private, run.grants_json)
            self.assertIn("profile_configuration", run.grants_json)
        current = await self.execute()
        self.assertEqual(current["run"]["status"], "completed")
        self.assertNotIn("profile_configuration", json.dumps(current))
        self.assertNotIn("profile_configuration", self.fixture.client.get(
            f"/api/novels/{self.fixture.novel}/backup",
        ).text)

    async def test_receipt_configuration_check_holds_sqlite_write_lock(self):
        self.fixture.start(stage="world")
        run_id = self.fixture.get()["run"]["id"]
        with main.unit_of_work() as work:
            token = work.blueprints.claim(run_id)
            expected = blueprint_runtime._identity(work.session.get(BookBlueprintRun, run_id))
        checked, release, changing, changed = Event(), Event(), Event(), Event()

        def accept():
            with main.unit_of_work() as work:
                run = work.blueprints.owned(run_id, token)
                blueprint, _, _ = blueprint_runtime.current_configuration(
                    work, run, main.settings_data, main.SECRET_STORE, expected,
                )
                checked.set()
                self.assertTrue(release.wait(4))
                blueprint_runtime.finish_stage(work, run, blueprint, "撤权前原子接收")

        def revoke():
            self.assertTrue(checked.wait(4))
            changing.set()
            self.change_profile(enabled=False)
            changed.set()

        with ThreadPoolExecutor(max_workers=2) as pool:
            accepted, revoked = pool.submit(accept), pool.submit(revoke)
            self.assertTrue(changing.wait(4))
            try:
                self.assertFalse(changed.wait(0.12))
            finally:
                release.set()
            accepted.result(timeout=5)
            revoked.result(timeout=5)
        self.assertTrue(changed.is_set())
        self.assertEqual(self.fixture.get()["modules"]["world"]["content"], "撤权前原子接收")


class ReportConfigurationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.fixture = report_fixture.ReportApiTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()

    def change_profile(self, **changes):
        with main.unit_of_work() as work:
            profile = work.session.get(AgentProfile, self.fixture.profile)
            previous = {field: getattr(profile, field) for field in changes}
            for field, value in changes.items():
                setattr(profile, field, value)
            return previous

    async def execute(self, queued):
        await report_runtime.execute_report(
            queued["id"], main.unit_of_work, main.settings_data, main.SECRET_STORE, self.fixture.model,
        )
        return self.fixture.get(queued["id"])

    def failed(self, current):
        self.assertEqual(current["status"], "failed")
        self.assertEqual(current["content"], "")
        self.assertIn("变化", current["error"])
        self.assertNotIn("local-test-only", json.dumps(current))

    async def test_preview_becomes_stale_for_unversioned_profile_changes(self):
        for changes in (
            {"system_prompt": "新系统规则"}, {"model_params_json": '{"temperature":0.9}'},
            {"failure_policy": "continue"}, {"name": "新审读名"},
        ):
            with self.subTest(changes=changes):
                preview = self.fixture.preview()
                previous = self.change_profile(**changes)
                self.fixture.post(self.fixture.base, self.fixture.draft | {
                    "expected_snapshot": preview["snapshot"],
                }, 409)
                self.change_profile(**previous)
        self.fixture.model.assert_not_awaited()

    async def test_profile_change_after_queue_is_rejected_before_model(self):
        for changes in ({"system_prompt": "改版指令"}, {"model_params_json": '{"top_p":0.5}'}):
            with self.subTest(changes=changes):
                queued = self.fixture.queue()
                previous = self.change_profile(**changes)
                self.failed(await self.execute(queued))
                self.change_profile(**previous)
        self.fixture.model.assert_not_awaited()

    async def test_unversioned_profile_change_while_generating_rejects_content(self):
        queued = self.fixture.queue()

        async def generate(*args):
            self.change_profile(system_prompt="收稿时的新规则")
            return "不得保存的分析结果"

        self.fixture.model.side_effect = generate
        self.failed(await self.execute(queued))
        self.fixture.model.assert_awaited_once()

    async def test_provider_metadata_change_after_preview_is_rejected(self):
        provider = self.fixture.post("/api/agent-studio/providers", {
            "name": "分析模型", "base_url": "https://offline.invalid/v1", "model": "fixture",
        }, 201)
        self.change_profile(provider_id=provider["id"])
        preview = self.fixture.preview()
        with main.unit_of_work() as work:
            work.providers.get(provider["id"]).name = "未推进版本的连接改名"
        self.fixture.post(self.fixture.base, self.fixture.draft | {"expected_snapshot": preview["snapshot"]}, 409)
        self.fixture.model.assert_not_awaited()

    async def test_legacy_corrupt_or_boolean_grants_fail_without_output(self):
        for mutation in ("legacy", "boolean", "null", "malformed"):
            with self.subTest(mutation=mutation):
                queued = self.fixture.queue()
                with main.unit_of_work() as work:
                    report = work.session.get(AnalysisReport, queued["id"])
                    grants = json.loads(report.grants_json)
                    if mutation == "legacy":
                        grants.pop("profile_configuration")
                        grants.pop("provider_configuration")
                    elif mutation == "boolean":
                        grants["revision"] = True
                    report.grants_json = ("null" if mutation == "null" else "{" if mutation == "malformed"
                                          else json.dumps(grants))
                self.failed(await self.execute(queued))
        self.fixture.model.assert_not_awaited()

    async def test_report_identity_changes_while_model_is_inflight_reject_content(self):
        for field in ("focus", "grants_json", "sources_json"):
            with self.subTest(field=field):
                queued = self.fixture.queue()

                async def generate(*args):
                    with main.unit_of_work() as work:
                        report = work.session.get(AnalysisReport, queued["id"])
                        value = ("新的关注点" if field == "focus" else
                                 json.dumps(json.loads(getattr(report, field)), indent=2))
                        setattr(report, field, value)
                    return "快照替换后的报告"

                self.fixture.model.side_effect = generate
                self.failed(await self.execute(queued))
        self.assertEqual(self.fixture.model.await_count, 3)

    async def test_digests_stay_private_and_completed_old_report_remains_readable(self):
        queued = self.fixture.queue()
        completed = await self.execute(queued)
        self.assertEqual(completed["status"], "completed")
        with main.unit_of_work() as work:
            report = work.session.get(AnalysisReport, queued["id"])
            grants = json.loads(report.grants_json)
            self.assertIn("profile_configuration", grants)
            for secret in ("local-test-only", "内部审读要求"):
                self.assertNotIn(secret, report.grants_json)
            grants.pop("profile_configuration")
            grants.pop("provider_configuration")
            report.grants_json = json.dumps(grants)
        saved = self.fixture.get(queued["id"])
        self.assertEqual(saved["content"], completed["content"])
        self.assertNotIn("profile_configuration", json.dumps(saved))
        self.assertNotIn("profile_configuration", self.fixture.client.get(self.fixture.book + "/backup").text)

    async def test_explicit_rerun_uses_new_configuration_without_altering_old_report(self):
        first = await self.execute(self.fixture.queue())
        self.change_profile(system_prompt="新轮次明确采用的规则")
        rerun = self.fixture.queue(previous=first["id"])
        second = await self.execute(rerun)
        self.assertEqual(second["status"], "completed")
        self.assertEqual(second["previous_id"], first["id"])
        self.assertEqual(self.fixture.get(first["id"])["content"], first["content"])
        with main.unit_of_work() as work:
            reports = [work.session.get(AnalysisReport, item["id"]) for item in (first, second)]
            self.assertNotEqual(reports[0].grants_json, reports[1].grants_json)
            audits = list(work.session.scalars(select(AuditEvent).where(AuditEvent.target_id.in_(
                [first["id"], second["id"]],
            ))))
            self.assertNotIn("新轮次明确采用的规则", str([audit.details for audit in audits]))
