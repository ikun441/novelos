import json
import shutil
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError

from backend.app.api.branches import branches_router
from backend.app.core.database import upgrade_database
from backend.app.core.unit_of_work import UnitOfWork
from backend.app.models import AuditEvent, Chapter, ChapterVersion, Novel, StoryBranch, StoryBranchVersion, WritingLog
from backend.app.schemas.writing import ChapterCreate
from backend.app.services.branch_sources import apply_source


STAMP = "2026-01-01T00:00:00Z"


class BranchTransactionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.template = Path(directory.name) / "template.sqlite3"
        upgrade_database(cls.template)

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        database = Path(directory.name) / "working.sqlite3"
        shutil.copyfile(self.template, database)
        self.factory = partial(UnitOfWork, database, lambda: STAMP, lambda kind: f"{kind}-{uuid4().hex}", len)
        app = FastAPI()
        app.include_router(branches_router(self.factory))
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        with self.factory() as work:
            work.session.add_all(Novel(id=owner, title="临时作品", genre="悬疑", cover="moon", target=10,
                                       created_at=STAMP, updated_at=STAMP) for owner in ("book", "other"))
            work.session.flush()
            self.targets = [{"kind": "chapter", "target_id": work.chapters.create(
                "book", ChapterCreate(title=f"章节{index}", content="不可泄露的原稿"),
            ).id} for index in range(3)]
        self.url = "/api/novels/book/branches"
        created = self.client.post(self.url, json={"name": "私有分支名称", "targets": self.targets[:2]})
        self.assertEqual(created.status_code, 201, created.text)
        self.branch = created.json()["id"]
        self.path = self.url + "/" + self.branch
        self.edit = {"revision": 1, "changes": [target | {"draft": "不可泄露的实验稿"} for target in self.targets[:2]]}
        self.merge = {"revision": 2, "confirm_merge": True,
                      "targets": [target | {"current_revision": 1} for target in self.targets[:2]]}

    def test_same_revision_writers_and_reviewers_cannot_both_win(self):
        def race(method, path, payload):
            barrier = Barrier(2)

            def submit():
                barrier.wait(timeout=5)
                return self.client.request(method, path, json=payload).status_code

            with ThreadPoolExecutor(2) as pool:
                attempts = [pool.submit(submit) for _ in range(2)]
                self.assertCountEqual([attempt.result(timeout=15) for attempt in attempts], [200, 409])

        race("PUT", self.path, self.edit)
        race("POST", self.path + "/merge", self.merge)
        detail = self.client.get(self.path).json()
        self.assertEqual([item["current_revision"] for item in detail["items"]], [2, 2])
        self.assertEqual([entry["action"] for entry in detail["history"]], ["merged", "edited", "created"])
        with self.factory() as work:
            records = work.session.scalars(select(AuditEvent).where(AuditEvent.target_type == "story_branch")).all()
            self.assertEqual(len(records), 3)
            for event in records:
                self.assertEqual(set(json.loads(event.details)), {"novel_id", "revision", "count"})
            self.assertEqual(len([entry for entry in work.audit.list(novel_id="book") if entry["target_id"] == self.branch]), 3)
            self.assertFalse(work.audit.list(novel_id="other"))
            self.assertEqual(sorted(work.session.scalars(select(ChapterVersion.revision))), [1, 1, 1, 2, 2])

    def test_failure_after_first_formal_update_rolls_back_every_table(self):
        before = self.client.put(self.path, json=self.edit).json()
        revisions = []

        def fail_second(work, novel_id, item):
            if revisions:
                raise HTTPException(409, "模拟第二条写入失败")
            revisions.append(apply_source(work, novel_id, item))
            return revisions[0]

        with patch("backend.app.repositories.branches.apply_source", side_effect=fail_second):
            self.assertEqual(self.client.post(self.path + "/merge", json=self.merge).status_code, 409)
        self.assertEqual(revisions, [2])
        self.assertEqual(self.client.get(self.path).json(), before)
        with self.factory() as work:
            self.assertIsNone(work.session.scalar(select(WritingLog)))
            self.assertIsNone(work.session.scalar(select(ChapterVersion).where(ChapterVersion.revision > 1)))
            self.assertIsNone(work.session.scalar(select(AuditEvent).where(AuditEvent.action == "branch.merged")))
            self.assertEqual(len(work.session.scalars(select(AuditEvent)).all()), 5)
        self.assertEqual(self.client.post(self.path + "/merge", json=self.merge).status_code, 200)

    def test_foreign_keys_immutable_history_and_book_cascade(self):
        child = self.client.post(self.path + "/fork", json={"revision": 1, "name": "子分支"}).json()["id"]
        with self.factory() as work:
            work.session.add(StoryBranch(id="foreign", novel_id="other", revision=1, name="其他作品", item_count=1,
                                         edges_json="[]", created_at=STAMP, updated_at=STAMP))
            work.session.flush()
            work.session.add(StoryBranchVersion(novel_id="other", branch_id="foreign", revision=1, action="created",
                                               targets_json="[{}]", items_json="[{}]", created_at=STAMP))
        for values in ({"parent_id": "foreign"}, {"parent_revision": 42}, {"parent_id": None}, {"parent_id": child}):
            with self.assertRaises(IntegrityError), self.factory() as work:
                work.session.execute(update(StoryBranch).where(StoryBranch.id == child).values(**values))
        with self.assertRaises(IntegrityError), self.factory() as work:
            work.session.execute(update(StoryBranchVersion).values(action="merged"))
        with self.factory() as work:
            work.session.execute(delete(Novel).where(Novel.id == "book"))
        with self.factory() as work:
            self.assertEqual(work.session.scalars(select(StoryBranch.id)).all(), ["foreign"])
            self.assertEqual(work.session.scalars(select(StoryBranchVersion.branch_id)).all(), ["foreign"])
            self.assertFalse(work.session.connection().exec_driver_sql("PRAGMA foreign_key_check").all())
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(self.client.get(self.path + "/versions/1").status_code, 404)

    def test_reject_noop_unknown_targets_stale_and_coerced_confirmation(self):
        self.assertEqual(self.client.get(self.path + "/versions/0").status_code, 422)
        self.assertEqual(self.client.get(self.path + "/versions/2").status_code, 404)
        for revision in [0, True, "1", 1.0, 2**53]:
            self.assertEqual(self.client.put(self.path, json=self.edit | {"revision": revision}).status_code, 422)
        change = self.edit["changes"][0]
        for fields in ([change, change], [change, self.targets[2] | {"draft": "未选择"}], [change | {"base": "改写"}]):
            self.assertEqual(self.client.put(self.path, json=self.edit | {"changes": fields}).status_code, 422)
        empty = self.edit | {"changes": [change | {"draft": "不可泄露的原稿"}]}
        self.assertEqual(self.client.put(self.path, json=empty).status_code, 409)
        saved = self.client.put(self.path, json=self.edit).json()
        review = self.merge["targets"][0]
        for action in ("merge", "rebase"):
            url = self.path + "/" + action
            for confirm in [1, "true", False, "1", None]:
                payload = {"revision": 2, "targets": [review], "confirm_" + action: confirm}
                self.assertEqual(self.client.post(url, json=payload).status_code, 422)
            for targets in ([], [review, review], [review | {"current_revision": True}],
                            [review | {"current_revision": 1, **self.targets[2]}]):
                payload = {"revision": 2, "targets": targets, "confirm_" + action: True}
                self.assertEqual(self.client.post(url, json=payload).status_code, 422)
        self.assertEqual(self.client.get(self.path).json(), saved)

    def test_unversioned_formal_change_is_a_conflict(self):
        self.client.put(self.path, json=self.edit)
        with self.factory() as work:
            work.session.get(Chapter, self.targets[0]["target_id"]).content = "版本号未变，正文有变动"
        self.assertEqual(self.client.post(self.path + "/merge", json=self.merge).status_code, 409)
        detail = self.client.get(self.path).json()
        self.assertEqual([entry["state"] for entry in detail["items"]], ["conflict", "changed"])
        self.assertEqual(detail["revision"], 2)


if __name__ == "__main__":
    unittest.main()
