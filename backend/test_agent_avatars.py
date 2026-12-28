import base64
import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from threading import Barrier
from unittest.mock import AsyncMock, Mock, patch

from alembic import command
from alembic.config import Config
from PIL import Image

from backend import main, test_agent_profiles as profile_fixture, test_agent_runtime_profiles as run_fixture
from backend import test_blueprint_api as blueprint_fixture, test_reports as report_fixture
from backend import test_agent_behavior as behavior_fixture, test_workflow_api as workflow_fixture
from backend.app.core.database import BACKEND_DIRECTORY, upgrade_database
from backend.app.models import WorkflowRun
from backend.app.repositories.writing import AuditRepository
from backend.app.schemas.workflows import WorkflowStart
from backend.app.services import agent_runtime, blueprint_runtime, report_runtime, workflow_runtime
from backend.app.services.workflow_actions import start_workflow


def picture(kind="PNG", size=(48, 24)):
    image = Image.new("RGB", size, (40, 90, 120))
    output = BytesIO()
    exif = image.getexif()
    exif[270] = "private-source-metadata"
    image.save(output, format=kind, exif=exif)
    return "data:image/" + {"PNG": "png", "JPEG": "jpeg", "WEBP": "webp", "GIF": "png"}[kind] + ";base64," + base64.b64encode(output.getvalue()).decode()


def upload(client, profile, data, expected=200, novel_id=None):
    query = "?novel_id=" + novel_id if novel_id else ""
    response = client.put("/api/agent-studio/agents/" + profile["id"] + "/avatar" + query, json={"revision": profile["revision"], "avatar_data_url": data})
    if response.status_code != expected:
        raise AssertionError(f"expected {expected}, got {response.status_code}: {response.text[:500]}")
    return response.json()


class AgentAvatarApiTests(unittest.TestCase):
    def setUp(self):
        self.fixture = profile_fixture.AgentProfileApiTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.client = self.fixture.client
        self.profile = self.client.post("/api/agent-studio/agents", json=self.fixture.payload() | {"novel_id": "novel-moon"}).json()

    def get(self):
        return self.client.get("/api/agent-studio/agents/" + self.profile["id"]).json()

    def test_supported_images_are_reencoded_cropped_and_stripped_of_metadata(self):
        current = self.profile
        for kind in ("PNG", "JPEG", "WEBP"):
            with self.subTest(kind=kind):
                source = picture(kind)
                saved = upload(self.client, current, source)
                self.assertTrue(saved["avatar_url"].startswith("data:image/webp;base64,"))
                self.assertLess(len(saved["avatar_url"]), 500000)
                raw = base64.b64decode(saved["avatar_url"].split(",")[1])
                with Image.open(BytesIO(raw)) as image:
                    self.assertEqual(image.format, "WEBP")
                    self.assertEqual(image.size, (256, 256))
                    self.assertNotIn("exif", image.info)
                self.assertNotIn(b"private-source-metadata", raw)
                self.assertEqual(saved["revision"], current["revision"] + 1)
                for field in ("system_prompt", "description", "capabilities", "work_goal", "enabled", "created_at"):
                    self.assertEqual(saved[field], current[field])
                current = saved
        self.assertEqual(self.get(), current)
        self.assertEqual(self.client.get("/api/agent-studio/agents?novel_id=novel-moon").json(), [current])

    def test_explicit_clear_and_general_update_preserve_other_profile_configuration(self):
        saved = upload(self.client, self.profile, picture())
        writable = behavior_fixture.editable(saved)
        response = self.client.put("/api/agent-studio/agents/" + saved["id"], json=writable | {"enabled": False})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["avatar_url"], saved["avatar_url"])
        cleared = upload(self.client, response.json(), None)
        self.assertIsNone(cleared["avatar_url"])
        self.assertFalse(cleared["enabled"])
        self.assertEqual(cleared["revision"], 4)

    def test_stale_revision_cannot_replace_or_clear_avatar(self):
        saved = upload(self.client, self.profile, picture())
        upload(self.client, self.profile, None, 409)
        upload(self.client, self.profile, picture("JPEG"), 409)
        self.assertEqual(self.get(), saved)

    def test_body_is_strict_and_avatar_cannot_be_written_via_profile_api(self):
        url = "/api/agent-studio/agents/" + self.profile["id"] + "/avatar"
        for invalid in ({"revision": True, "avatar_data_url": None}, {"revision": 0, "avatar_data_url": None}, {"revision": 1}, {"revision": 1, "avatar_data_url": 3}, {"revision": 1, "avatar_data_url": None, "system_prompt": "不能写"}):
            with self.subTest(invalid=invalid):
                self.assertEqual(self.client.put(url, json=invalid).status_code, 422)
        response = self.client.put("/api/agent-studio/agents/" + self.profile["id"], json=behavior_fixture.editable(self.profile) | {"avatar_url": picture()})
        self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(self.get(), self.profile)

    def test_urls_svg_gif_corrupt_base64_and_unknown_images_are_rejected(self):
        for invalid in ("https://example.invalid/avatar.png", "data:image/svg+xml;base64,PHN2Zz48L3N2Zz4=", picture("GIF"), "data:image/png;base64,!!!!", "data:image/png;base64,aA==", ""):
            with self.subTest(invalid=invalid[:40]):
                upload(self.client, self.profile, invalid, 422)
        self.assertEqual(self.get(), self.profile)

    def test_source_byte_and_pixel_limits_leave_original_unchanged(self):
        oversized = "data:image/png;base64," + base64.b64encode(b"x" * (2 * 1024 * 1024 + 1)).decode()
        upload(self.client, self.profile, oversized, 413)
        upload(self.client, self.profile, picture(size=(4001, 3000)), 422)
        self.assertEqual(self.get(), self.profile)

    def test_foreign_scope_and_missing_profiles_cannot_be_modified(self):
        upload(self.client, self.profile, picture(), 404, "novel-sea")
        upload(self.client, self.profile, picture(), 404, "missing-book")
        upload(self.client, self.profile | {"id": "missing-profile"}, picture(), 404)
        self.assertEqual(self.get(), self.profile)

    def test_audit_and_book_package_do_not_include_avatar(self):
        saved = upload(self.client, self.profile, picture())
        events = self.client.get("/api/audit-events").json()
        event = next(event for event in events if event["action"] == "agent_profile.avatar_updated")
        self.assertNotIn("data:image", json.dumps(event))
        backup = self.client.get("/api/novels/novel-moon/backup")
        self.assertEqual(backup.status_code, 200, backup.text[:150])
        self.assertNotIn(saved["avatar_url"], backup.text)
        self.assertNotIn("avatar_url", backup.text)

    def test_audit_failure_rolls_back_avatar_and_revision(self):
        with patch.object(AuditRepository, "record", side_effect=RuntimeError("offline audit failure")):
            response = self.client.put("/api/agent-studio/agents/" + self.profile["id"] + "/avatar", json={"revision": 1, "avatar_data_url": picture()})
        self.assertEqual(response.status_code, 500)
        self.assertEqual(self.get(), self.profile)

    def test_concurrent_avatar_writes_have_one_optimistic_winner(self):
        barrier = Barrier(2)
        data = picture()
        def write():
            barrier.wait(timeout=5)
            return self.client.put("/api/agent-studio/agents/" + self.profile["id"] + "/avatar", json={"revision": 1, "avatar_data_url": data}).status_code
        with ThreadPoolExecutor(max_workers=2) as pool:
            statuses = list(pool.map(lambda _: write(), range(2)))
        self.assertEqual(sorted(statuses), [200, 409])
        self.assertEqual(self.get()["revision"], 2)

    def test_database_rejects_nonlocal_oversized_avatar_data(self):
        with sqlite3.connect(main.DATABASE) as connection:
            for invalid in ("https://example.invalid/avatar.webp", "data:image/svg+xml;base64,AA==", "data:image/webp;base64," + "A" * 500000):
                with self.assertRaises(sqlite3.IntegrityError):
                    connection.execute("UPDATE agent_profiles SET avatar_url=? WHERE id=?", (invalid, self.profile["id"]))
        self.assertEqual(self.get(), self.profile)

    def test_old_profile_database_migrates_without_inventing_avatars_or_revisions(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "legacy.sqlite3"
            config = Config(str(BACKEND_DIRECTORY / "alembic.ini"))
            config.set_main_option("sqlalchemy.url", f"sqlite:///{path}")
            command.upgrade(config, "0048_agent_behavior")
            with sqlite3.connect(path) as connection:
                connection.execute("INSERT INTO agent_profiles (id,name,role,system_prompt,work_goal,revision,created_at,updated_at) VALUES ('old','旧助手','writer','原指令','原目标',6,'created','updated')")
            upgrade_database(path)
            upgrade_database(path)
            with sqlite3.connect(path) as connection:
                self.assertEqual(connection.execute("SELECT avatar_url,system_prompt,work_goal,revision,created_at,updated_at FROM agent_profiles").fetchone(), (None, "原指令", "原目标", 6, "created", "updated"))
                self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
            with self.assertRaisesRegex(RuntimeError, "downgrade is disabled"):
                command.downgrade(config, "0048_agent_behavior")


class AgentAvatarRuntimeTests(unittest.IsolatedAsyncioTestCase):
    def fixture(self, cls):
        fixture = cls()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        return fixture

    async def test_collaboration_keeps_avatar_out_of_frozen_profile_and_model_payload(self):
        fixture = self.fixture(run_fixture.AgentRuntimeProfileTests)
        profile = fixture.create_profile()
        saved = upload(fixture.client, profile, picture())
        run = fixture.create_run(saved)
        with main.unit_of_work() as work:
            frozen = work.runs.view(run["id"], include_context_payload=True)["tasks"][0]["_agent_profile_config"]
            self.assertNotIn("avatar_url", frozen)
        generate = AsyncMock(return_value="离线结果")
        await agent_runtime.execute_run(run["id"], main.unit_of_work, main.settings_data, main.ROLES, main.local_analysis, generate)
        self.assertNotIn(saved["avatar_url"], str(generate.call_args))
        self.assertEqual(generate.await_count, 1)

    async def test_blueprint_configuration_and_model_payload_exclude_avatar(self):
        fixture = self.fixture(blueprint_fixture.BlueprintApiTests)
        profile = fixture.client.get("/api/agent-studio/agents/" + fixture.writer).json()
        saved = upload(fixture.client, profile, picture())
        fixture.start(stage="world")
        await blueprint_runtime.execute_blueprint(fixture.get()["run"]["id"], main.unit_of_work, main.settings_data, main.SECRET_STORE, fixture.model)
        self.assertEqual(fixture.get()["run"]["status"], "completed")
        self.assertNotIn(saved["avatar_url"], str(fixture.model.call_args))

    async def test_report_configuration_and_model_payload_exclude_avatar(self):
        fixture = self.fixture(report_fixture.ReportApiTests)
        profile = fixture.client.get("/api/agent-studio/agents/" + fixture.profile).json()
        saved = upload(fixture.client, profile, picture())
        fixture.write("港口的人物收到一封旧信。")
        report = fixture.queue()
        await report_runtime.execute_report(report["id"], main.unit_of_work, main.settings_data, main.SECRET_STORE, fixture.model)
        self.assertEqual(fixture.get(report["id"])["status"], "completed")
        self.assertNotIn(saved["avatar_url"], str(fixture.model.call_args))

    async def test_workflow_configuration_and_payload_exclude_avatar(self):
        fixture = self.fixture(workflow_fixture.WorkflowApiCase)
        profile = fixture.profile(fixture.book)
        saved = upload(fixture.client, profile, picture())
        definition = workflow_fixture.draft(workflow_fixture.node("agent", "agent", profile_id=profile["id"], prompt="核对头像隐私"))
        workflow = fixture.create(definition)
        def settings(_values):
            return {"base_url": "https://offline.invalid/v1", "model": "offline", "api_format": "responses", "streaming": False, "api_key": "offline-test-only"}
        secrets = Mock()
        model = AsyncMock(return_value="离线工作流结果")
        with main.unit_of_work() as work:
            run_id = start_workflow(work, fixture.book, workflow["id"], WorkflowStart(revision=workflow["revision"], confirm_run=True), settings, secrets).id
        await workflow_runtime.execute_workflow(run_id, main.unit_of_work, settings, secrets, model)
        with main.unit_of_work() as work:
            run = work.session.get(WorkflowRun, run_id)
            self.assertNotIn("avatar_url", run.grants_json)
            self.assertEqual(run.status, "completed")
        self.assertEqual(model.await_count, 1)
        self.assertNotIn(saved["avatar_url"], str(model.call_args))
