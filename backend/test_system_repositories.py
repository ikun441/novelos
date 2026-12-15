import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend import __version__, main
from backend.app.models import Run, Task
from backend.app.repositories.writing import AuditRepository


class SystemRepositoryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        for target, value in [
            ("backend.main.DATABASE", self.root / "system.sqlite3"),
            ("backend.app.core.secrets.LOCAL_ENV_FILE", self.root / ".env.local"),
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

    def settings_payload(self):
        return {"base_url": "https://provider.example/v1/", "model": "test-model",
                "api_format": "chat_completions", "streaming": False, "daily_goal": 2400}

    def test_settings_contract_persistence_and_redacted_audit(self):
        secret = "local-provider-test-key"
        response = self.client.put("/api/settings", json=self.settings_payload() | {"api_key": secret})
        self.assertEqual(response.status_code, 200, response.text)
        settings = response.json()
        self.assertEqual(settings["base_url"], "https://provider.example/v1")
        self.assertFalse(settings["streaming"])
        self.assertTrue(settings["has_key"])
        self.assertNotIn(secret, response.text)
        main.initialize()
        bootstrap = self.client.get("/api/bootstrap").json()
        self.assertEqual(bootstrap["settings"], settings)
        self.assertEqual(bootstrap["stats"]["goal"], 2400)
        with main.unit_of_work() as work:
            self.assertNotIn("api_key", work.settings.values())
        events = self.client.get("/api/audit-events").json()
        event = next(event for event in events if event["action"] == "settings.updated")
        self.assertEqual(event["details"]["fields"], sorted(self.settings_payload()))
        self.assertNotIn(secret, json.dumps(events))

    def test_settings_and_audit_rollback_together(self):
        before = self.client.get("/api/bootstrap").json()["settings"]
        with patch.object(AuditRepository, "record", side_effect=RuntimeError("audit failure")):
            response = self.client.put("/api/settings", json=self.settings_payload())
        self.assertEqual(response.status_code, 500)
        self.assertEqual(self.client.get("/api/bootstrap").json()["settings"], before)
        self.assertEqual(self.client.get("/api/audit-events").json(), [])

    def test_profile_and_audit_rollback_together(self):
        before = self.client.get("/api/profile").json()
        with patch.object(AuditRepository, "record", side_effect=RuntimeError("audit failure")):
            response = self.client.put("/api/profile", json={"nickname": "未提交作者", "revision": 1})
        self.assertEqual(response.status_code, 500)
        self.assertEqual(self.client.get("/api/profile").json(), before)
        self.assertEqual(self.client.get("/api/audit-events").json(), [])

    def test_profile_concurrent_creation_and_update_have_one_winner(self):
        for expected_revision in (1, 2):
            with self.subTest(expected_revision=expected_revision):
                barrier = Barrier(2)

                def save_profile(nickname):
                    try:
                        with main.unit_of_work() as work:
                            self.assertEqual(work.profile.get()["revision"], expected_revision)
                            barrier.wait(timeout=5)
                            work.profile.update(nickname, None, expected_revision)
                        return 200
                    except HTTPException as error:
                        return error.status_code

                with ThreadPoolExecutor(max_workers=2) as executor:
                    statuses = list(executor.map(save_profile, ("作者甲", "作者乙")))
                self.assertEqual(sorted(statuses), [200, 409])
                self.assertEqual(self.client.get("/api/profile").json()["revision"], expected_revision + 1)
        events = self.client.get("/api/audit-events").json()
        self.assertEqual(len(events), 2)
        self.assertTrue(all(event["action"] == "profile.updated" for event in events))

    def test_bootstrap_preserves_statistics_notes_and_task_order(self):
        stamp = main.now()
        with main.unit_of_work() as work:
            work.session.add(Run(
                id="test-run", novel_id="novel-moon", prompt="测试顺序", mode="local", status="completed",
                created_at=stamp, updated_at=stamp,
                tasks=[Task(id="second-task", role="editor", position=1, status="completed"),
                       Task(id="first-task", role="planner", position=0, status="completed")],
            ))
        response = self.client.get("/api/bootstrap", params={"utc_offset": 480})
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual(len(data["stats"]["week"]), 7)
        self.assertGreater(len(data["notes"]), 0)
        self.assertEqual(data["stats"]["total_words"], sum(novel["word_count"] for novel in data["novels"]))
        self.assertEqual(data["stats"]["total_chapters"], sum(novel["chapter_count"] for novel in data["novels"]))
        run = next(run for run in data["runs"] if run["id"] == "test-run")
        self.assertEqual([task["role"] for task in run["tasks"]], ["planner", "editor"])
        self.assertNotIn("api_key", data["settings"])
        self.assertEqual(self.client.get("/api/bootstrap?utc_offset=9999").status_code, 422)

    def test_audit_pagination_is_bounded_and_exclusive(self):
        for revision in (1, 2, 3):
            response = self.client.put("/api/profile", json={"nickname": f"作者{revision}", "revision": revision})
            self.assertEqual(response.status_code, 200, response.text)
        events = self.client.get("/api/audit-events").json()
        self.assertEqual(len(events), 3)
        first_page = self.client.get("/api/audit-events?limit=1").json()
        self.assertEqual(first_page, events[:1])
        older = self.client.get("/api/audit-events", params={"before": events[1]["created_at"]}).json()
        self.assertEqual(older, events[2:])
        self.assertEqual(self.client.get("/api/audit-events?limit=201").status_code, 422)
        self.assertEqual(self.client.get("/api/audit-events?limit=0").status_code, 422)

    def test_unit_of_work_rolls_back_profile_and_audit_on_commit_failure(self):
        work = main.unit_of_work()
        with patch.object(work.session, "commit", side_effect=RuntimeError("commit failure")):
            with self.assertRaises(RuntimeError):
                with work:
                    work.profile.update("无法提交的作者", None, 1)
        self.assertEqual(self.client.get("/api/profile").json()["revision"], 1)
        self.assertEqual(self.client.get("/api/audit-events").json(), [])

    def test_version_contract_matches_package(self):
        package = json.loads((Path(__file__).resolve().parent.parent / "package.json").read_text())
        self.assertEqual(__version__, package["version"])
        self.assertEqual(self.client.get("/api/health").json()["version"], __version__)
        self.assertEqual(self.client.get("/openapi.json").json()["info"]["version"], __version__)
