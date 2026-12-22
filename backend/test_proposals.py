import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import main
from backend.app.repositories.writing import AuditRepository
from backend.app.schemas.writing import RunCreate


class ProposalApiTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        for target, value in [
            ("backend.main.DATABASE", Path(directory.name) / "proposals.sqlite3"),
            ("backend.app.core.secrets.LOCAL_ENV_FILE", Path(directory.name) / ".env.local"),
        ]:
            change = patch(target, value)
            change.start()
            self.addCleanup(change.stop)
        environment = patch.dict(os.environ, {
            "OPENAI_API_KEY": "", "OPENAI_BASE_URL": "",
            "OPENAI_MODEL": "", "OPENAI_API_FORMAT": "",
        })
        environment.start()
        self.addCleanup(environment.stop)
        self.client = TestClient(main.app, raise_server_exceptions=False)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        self.novel_id = "novel-moon"
        self.chapter_id = self.client.get(f"/api/novels/{self.novel_id}").json()["chapters"][0]["id"]

    def completed_task(self, output="Agent 建议正文。", novel_id=None, mode="model", role="writer"):
        with main.unit_of_work() as work:
            run = work.runs.create(RunCreate(
                novel_id=novel_id or self.novel_id, prompt="生成章节正文提案", roles=[role],
            ), mode, main.settings_data(work.settings.values()))
            self.assertTrue(work.runs.start(run["id"]))
            task = run["tasks"][0]
            self.assertTrue(work.runs.start_task(run["id"], task["id"]))
            self.assertTrue(work.runs.finish_task(run["id"], task["id"], output))
            self.assertTrue(work.runs.complete(run["id"]))
        return task["id"]

    def create_proposal(self, task_id=None, novel_id=None, chapter_id=None, **changes):
        payload = {
            "task_id": task_id or self.completed_task(),
            "target_revision": self.client.get(f"/api/novels/{self.novel_id}").json()["chapters"][0]["revision"],
            "title": "补充章节动机", "reason": "建立行动因果。",
            "suggested_content": "已审阅的新章节正文。",
        } | changes
        return self.client.post(
            f"/api/novels/{novel_id or self.novel_id}/chapters/{chapter_id or self.chapter_id}/proposals",
            json=payload,
        )

    def test_create_requires_completed_same_novel_task_and_preserves_base(self):
        task_id = self.completed_task()
        created = self.create_proposal(task_id=task_id, evidence=[{
            "source_type": "chapter", "source_id": self.chapter_id,
            "label": "原章节",
        }])
        self.assertEqual(created.status_code, 201, created.text)
        proposal = created.json()
        chapter = self.client.get(f"/api/novels/{self.novel_id}").json()["chapters"][0]
        self.assertEqual(proposal["base_revision"], chapter["revision"])
        self.assertEqual(proposal["current_revision"], chapter["revision"])
        self.assertFalse(proposal["is_stale"])
        self.assertEqual(proposal["original_content"], chapter["content"])
        self.assertEqual(proposal["evidence"][0]["label"], "原章节")
        self.assertEqual(self.client.get(
            f"/api/novels/{self.novel_id}/proposals?status=pending"
        ).json(), [proposal])

        other_novel = self.client.post("/api/novels", json={"title": "另一本作品"}).json()
        response = self.create_proposal(task_id=task_id, novel_id=other_novel["id"])
        self.assertEqual(response.status_code, 404)

    def test_only_completed_task_and_in_scope_evidence_can_create(self):
        with main.unit_of_work() as work:
            run = work.runs.create(RunCreate(
                novel_id=self.novel_id, prompt="未完成", roles=["writer"],
            ), "local", main.settings_data(work.settings.values()))
            task_id = run["tasks"][0]["id"]
            work.runs.cancel(run["id"])
        self.assertEqual(self.create_proposal(task_id=task_id).status_code, 409)
        other = self.client.post("/api/novels", json={"title": "证据隔离作品"}).json()
        foreign_chapter = other["last_chapter_id"]
        response = self.create_proposal(evidence=[{
            "source_type": "chapter", "source_id": foreign_chapter,
            "label": "跨作品章节",
        }])
        self.assertEqual(response.status_code, 422)

    def test_approval_updates_chapter_version_and_audit_atomically(self):
        proposal = self.create_proposal().json()
        before = self.client.get(f"/api/novels/{self.novel_id}").json()["chapters"][0]
        response = self.client.post(f"/api/proposals/{proposal['id']}/decision", json={
            "decision": "approve", "target_revision": before["revision"],
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["status"], "approved")
        after = self.client.get(f"/api/novels/{self.novel_id}").json()["chapters"][0]
        self.assertEqual(after["content"], "已审阅的新章节正文。")
        self.assertEqual(after["revision"], before["revision"] + 1)
        history = self.client.get(f"/api/chapters/{self.chapter_id}/history").json()
        self.assertEqual(history[0]["content"], after["content"])
        actions = [event["action"] for event in self.client.get("/api/audit-events").json()]
        self.assertIn("proposal.applied", actions)
        self.assertIn("proposal.approve", actions)

    def test_sources_only_include_completed_tasks_for_the_requested_novel(self):
        task_id = self.completed_task()
        other = self.client.post("/api/novels", json={"title": "来源隔离"}).json()
        foreign_task = self.completed_task(novel_id=other["id"])
        self.completed_task(output="   ")
        response = self.client.get(f"/api/novels/{self.novel_id}/proposal-sources")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual([item["task_id"] for item in response.json()], [task_id])
        self.assertNotIn(foreign_task, response.text)
        self.assertEqual(response.json()[0]["output_preview"], "Agent 建议正文。")
        self.assertNotIn("output", response.json()[0])
        self.assertNotIn("agent_profile_snapshot_json", response.text)
        self.assertEqual(self.client.get("/api/novels/missing/proposal-sources").status_code, 404)

    def test_content_whitespace_is_preserved_and_empty_decisions_are_rejected(self):
        content = "  保留缩进。\n\n第二段。\n"
        created = self.create_proposal(suggested_content=content)
        self.assertEqual(created.status_code, 201, created.text)
        proposal = created.json()
        self.assertEqual(proposal["suggested_content"], content)
        for decision in ("revise", "partial"):
            response = self.client.post(f"/api/proposals/{proposal['id']}/decision", json={
                "decision": decision, "target_revision": proposal["base_revision"], "content": " \n ",
            })
            self.assertEqual(response.status_code, 422, response.text)
        for revision in (True, 1.5, "1"):
            response = self.client.post(f"/api/proposals/{proposal['id']}/decision", json={
                "decision": "approve", "target_revision": revision,
            })
            self.assertEqual(response.status_code, 422, response.text)
        response = self.client.post(f"/api/proposals/{proposal['id']}/decision", json={
            "decision": "approve", "target_revision": proposal["base_revision"], "content": "隐式替换",
        })
        self.assertEqual(response.status_code, 422, response.text)
        revised = "  作者调整。\n\n保留段落与末尾换行。\n"
        response = self.client.post(f"/api/proposals/{proposal['id']}/decision", json={
            "decision": "revise", "target_revision": proposal["base_revision"], "content": revised,
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["accepted_content"], revised)
        chapter = self.client.get(f"/api/novels/{self.novel_id}").json()["chapters"][0]
        self.assertEqual(chapter["content"], revised)

    def test_creation_rejects_stale_revision_and_fabricated_evidence(self):
        chapter = self.client.get(f"/api/novels/{self.novel_id}").json()["chapters"][0]
        changed = self.client.patch(f"/api/chapters/{self.chapter_id}", json={
            "title": chapter["title"], "content": "作者最新正文", "status": chapter["status"],
            "revision": chapter["revision"],
        })
        self.assertEqual(changed.status_code, 200, changed.text)
        stale = self.create_proposal(target_revision=chapter["revision"])
        self.assertEqual(stale.status_code, 409, stale.text)
        task_id = self.completed_task()
        response = self.create_proposal(task_id=task_id, evidence=[{
            "source_type": "task", "source_id": task_id, "label": "任务证据",
            "excerpt": "来源没有提供的摘录",
        }])
        self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(self.client.get(f"/api/novels/{self.novel_id}/proposals").json(), [])

    def test_local_and_non_writer_tasks_are_not_chapter_proposal_sources(self):
        for mode, role in (("local", "writer"), ("model", "editor")):
            task_id = self.completed_task(mode=mode, role=role)
            response = self.create_proposal(task_id=task_id)
            self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(self.client.get(f"/api/novels/{self.novel_id}/proposal-sources").json(), [])

    def test_reanalysis_audit_matches_persisted_request_count(self):
        proposal = self.create_proposal().json()
        recorded_counts = []
        original = AuditRepository.record

        def capture(repository, action, target_type, target_id, metadata):
            if action == "proposal.reanalysis_requested":
                recorded_counts.append(metadata["reanalysis_count"])
            return original(repository, action, target_type, target_id, metadata)

        with patch.object(AuditRepository, "record", capture):
            for count in (1, 2):
                response = self.client.post(f"/api/proposals/{proposal['id']}/actions", json={
                    "decision": "reanalyse", "reason": "重新检查证据",
                })
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()["reanalysis_count"], count)
        self.assertEqual(recorded_counts, [1, 2])

    def test_stale_proposal_cannot_overwrite_new_chapter_revision(self):
        proposal = self.create_proposal().json()
        chapter = self.client.get(f"/api/novels/{self.novel_id}").json()["chapters"][0]
        changed = self.client.patch(f"/api/chapters/{self.chapter_id}", json={
            "title": chapter["title"], "content": "作者的新版本",
            "status": chapter["status"], "revision": chapter["revision"],
        })
        self.assertEqual(changed.status_code, 200, changed.text)
        response = self.client.post(f"/api/proposals/{proposal['id']}/decision", json={
            "decision": "approve", "target_revision": changed.json()["revision"],
        })
        self.assertEqual(response.status_code, 409)
        latest = self.client.get(f"/api/novels/{self.novel_id}").json()["chapters"][0]
        self.assertEqual(latest["content"], "作者的新版本")
        self.assertEqual(self.client.get(f"/api/proposals/{proposal['id']}").json()["status"], "pending")
        stale_view = self.client.get(f"/api/proposals/{proposal['id']}").json()
        self.assertTrue(stale_view["is_stale"])
        self.assertEqual(stale_view["current_revision"], changed.json()["revision"])

    def test_revised_and_partial_acceptance_are_item_scoped(self):
        first = self.create_proposal().json()
        second = self.create_proposal().json()
        chapter = self.client.get(f"/api/novels/{self.novel_id}").json()["chapters"][0]
        changed = self.client.post(f"/api/proposals/{first['id']}/decision", json={
            "decision": "partial", "target_revision": chapter["revision"],
            "content": "作者只接受其中一部分。", "reason": "保留作者語氣。",
        })
        self.assertEqual(changed.status_code, 200, changed.text)
        self.assertEqual(changed.json()["status"], "revised")
        self.assertEqual(changed.json()["decision_type"], "partial")
        self.assertEqual(self.client.get(f"/api/proposals/{second['id']}").json()["status"], "pending")
        chapter_after = self.client.get(f"/api/novels/{self.novel_id}").json()["chapters"][0]
        rejected = self.client.post(f"/api/proposals/{second['id']}/actions", json={
            "decision": "reject", "reason": "与作者设定冲突。",
        })
        self.assertEqual(rejected.status_code, 200, rejected.text)
        self.assertEqual(rejected.json()["status"], "rejected")
        self.assertEqual(self.client.get(f"/api/novels/{self.novel_id}").json()["chapters"][0], chapter_after)
        self.assertEqual(self.client.post(f"/api/proposals/{second['id']}/actions", json={
            "decision": "cancel", "reason": "撤销",
        }).status_code, 409)

    def test_reanalysis_is_logged_without_applying_content_and_audit_failure_rolls_back(self):
        proposal = self.create_proposal().json()
        chapter_before = self.client.get(f"/api/novels/{self.novel_id}").json()["chapters"][0]
        result = self.client.post(f"/api/proposals/{proposal['id']}/actions", json={
            "decision": "reanalyse", "reason": "请更关注人物动机。",
        })
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()["reanalysis_count"], 1)
        self.assertEqual(result.json()["status"], "pending")
        self.assertEqual(self.client.get(f"/api/novels/{self.novel_id}").json()["chapters"][0], chapter_before)

        another = self.create_proposal().json()
        original = AuditRepository.record

        def fail_proposal_approval(repository, action, *args, **kwargs):
            if action == "proposal.approve":
                raise RuntimeError("audit write failed")
            return original(repository, action, *args, **kwargs)

        with patch.object(AuditRepository, "record", fail_proposal_approval):
            response = self.client.post(f"/api/proposals/{another['id']}/decision", json={
                "decision": "approve", "target_revision": chapter_before["revision"],
            })
        self.assertEqual(response.status_code, 500)
        self.assertEqual(self.client.get(f"/api/proposals/{another['id']}").json()["status"], "pending")
        self.assertEqual(self.client.get(f"/api/novels/{self.novel_id}").json()["chapters"][0], chapter_before)


if __name__ == "__main__":
    unittest.main()
