import os
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import main
from backend.app.repositories.writing import AuditRepository
from backend.app.schemas.writing import RunCreate
from backend.app.schemas.proposals import ProposalReanalysisRequest
from backend.app.services.proposal_reanalysis import start_review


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
        self.decisions = f"/api/novels/{self.novel_id}/decisions"
        self.chapter_id = self.client.get(f"/api/novels/{self.novel_id}").json()["chapters"][0]["id"]

    def completed_task(self, output="Agent 建议正文。", novel_id=None, mode="model", role="writer", profile_id=None):
        with main.unit_of_work() as work:
            run = work.runs.create(RunCreate(
                novel_id=novel_id or self.novel_id, prompt="生成章节正文提案", roles=[role],
                agent_profile_ids={role: profile_id} if profile_id else {},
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

    def start_review(self, proposal, **changes):
        return self.client.post(f"/api/proposals/{proposal['id']}/reanalyses", json={
            "novel_id": self.novel_id, "target_revision": proposal["current_revision"], "reason": "遵循新版情节。",
        } | changes)

    def proposal_detail(self, proposal):
        response = self.client.get(f"/api/novels/{self.novel_id}/proposals/{proposal['id']}")
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def replacement(self, proposal, run_id):
        return self.client.post(f"/api/proposals/{proposal['id']}/reanalyses/{run_id}/replacement", json={
            "novel_id": self.novel_id, "target_revision": proposal["current_revision"],
        })

    def finish_review(self, proposal, output="  新复核稿。\n"):
        prompts = []

        async def generate(_client, _settings, _system, prompt, _limit, *_extra):
            prompts.append(prompt)
            return output

        with patch.object(main.SECRET_STORE, "get", return_value="test-only"), patch.object(main, "generate_text", generate):
            response = self.start_review(proposal)
            self.assertEqual(response.status_code, 202, response.text)
            run_id = response.json()["id"]
            for _attempt in range(100):
                run = self.client.get(f"/api/runs/{run_id}").json()
                if run["status"] not in ("queued", "running"):
                    break
                time.sleep(0.02)
            self.assertEqual(run["status"], "completed", run)
        self.assertEqual(len(prompts), 1)
        self.assertIn("遵循新版情节。", prompts[0])
        self.assertIn(proposal["suggested_content"], prompts[0])
        self.assertEqual([item["id"] for item in run["context"]["selected"]], [self.chapter_id])
        self.assertTrue(run["is_proposal_review"])
        return run

    def test_inbox_is_scoped_paginated_and_does_not_fetch_chapter_bodies(self):
        first, second = self.create_proposal().json(), self.create_proposal().json()
        path = f"/api/novels/{self.novel_id}/proposal-inbox?limit=1"
        inbox = self.client.get(path).json()
        self.assertEqual((inbox["pending_count"], inbox["total"]), (2, 2))
        self.assertEqual(inbox["items"][0]["id"], second["id"])
        self.assertNotIn("original_content", inbox["items"][0])
        self.assertEqual(self.client.get(path + "&offset=1").json()["items"][0]["id"], first["id"])
        self.assertEqual(self.client.get(path + "&status=rejected").json(), {"pending_count": 2, "total": 0, "items": []})
        self.assertEqual(self.client.get(f"/api/novels/missing/proposals/{first['id']}").status_code, 404)

    def test_review_requires_explicit_replacement_then_separate_approval(self):
        original = self.create_proposal().json()
        run = self.finish_review(original)
        self.assertEqual(self.client.get(self.decisions).json()["total"], 0)
        detail = self.proposal_detail(original)
        self.assertEqual(detail["reanalysis_count"], 1)
        self.assertEqual(detail["reanalysis"]["output"], "  新复核稿。\n")
        self.assertEqual(detail["status"], "pending")
        self.assertEqual(self.client.post(f"/api/runs/{run['id']}/apply").status_code, 409)
        self.assertEqual(self.create_proposal(task_id=run["tasks"][0]["id"]).status_code, 409)
        self.assertNotIn(run["id"], self.client.get(f"/api/novels/{self.novel_id}/proposal-sources").text)
        response = self.replacement(original, run["id"])
        self.assertEqual(response.status_code, 201, response.text)
        replacement = response.json()
        self.assertEqual(replacement["suggested_content"], "  新复核稿。\n")
        self.assertEqual(replacement["reason"], "遵循新版情节。")
        self.assertEqual(replacement["status"], "pending")
        self.assertEqual(self.proposal_detail(original)["status"], "superseded")
        self.assertEqual(self.client.get(self.decisions).json()["items"][0]["status"], "superseded")
        self.assertEqual(self.replacement(original, run["id"]).status_code, 409)
        self.assertEqual(self.proposal_detail(replacement)["current_revision"], original["base_revision"])
        approved = self.client.post(f"/api/proposals/{replacement['id']}/decision", json={
            "decision": "approve", "target_revision": original["base_revision"],
        })
        self.assertEqual(approved.status_code, 200, approved.text)
        self.assertEqual(approved.json()["current_revision"], original["base_revision"] + 1)

    def test_review_requires_model_access_and_respects_profile_capabilities(self):
        original = self.create_proposal().json()
        self.assertEqual(self.start_review(original).status_code, 409)
        self.assertEqual(self.start_review(original, novel_id="missing").status_code, 404)
        self.assertEqual(self.start_review(original, target_revision=True).status_code, 422)
        self.assertEqual(self.proposal_detail(original)["reanalysis_count"], 0)
        profile = self.client.post("/api/agent-studio/agents", json={
            "name": "限制读取", "role": "writer", "system_prompt": "审阅章节", "novel_id": self.novel_id,
        }).json()
        restricted = self.create_proposal(task_id=self.completed_task(profile_id=profile["id"])).json()
        with patch.object(main.SECRET_STORE, "get", return_value="test-only"):
            self.assertEqual(self.start_review(restricted).status_code, 403)
            oversized = self.create_proposal(suggested_content="稿" * 50000).json()
            self.assertEqual(self.start_review(oversized).status_code, 413)
        self.assertEqual(self.proposal_detail(restricted)["reanalysis_count"], 0)

    def test_latest_review_cannot_overwrite_changed_chapter_or_reuse_prior_results(self):
        original = self.create_proposal().json()
        first = self.finish_review(original)
        latest = self.finish_review(original)
        self.assertEqual(self.replacement(original, first["id"]).status_code, 409)
        updated = self.client.patch(f"/api/chapters/{self.chapter_id}", json={
            "revision": original["base_revision"], "title": "新版", "content": "作者新版正文",
        })
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(self.replacement(original, latest["id"]).status_code, 409)
        self.assertEqual(self.start_review(original).status_code, 409)
        stale = self.proposal_detail(original)
        self.assertEqual(stale["current_content"], "作者新版正文")
        refreshed = self.finish_review(stale)
        replacement = self.replacement(stale, refreshed["id"]).json()
        self.assertEqual(replacement["original_content"], "作者新版正文")
        self.assertEqual(replacement["base_revision"], updated.json()["revision"])

    def interrupted_review(self, original):
        with main.unit_of_work() as work, patch.object(main.SECRET_STORE, "get", return_value="test-only"):
            payload = ProposalReanalysisRequest(novel_id=self.novel_id, target_revision=original["current_revision"], reason="保留章节结尾。")
            run = start_review(work, original["id"], payload, main.settings_data(work.settings.values()), main.SECRET_STORE)
            work.runs.interrupt(run["id"])
        return run["id"]

    def test_resume_tracks_replacement_and_rejects_duplicate_promotion(self):
        original = self.create_proposal().json()
        previous_id = self.interrupted_review(original)
        payload = {"novel_id": self.novel_id, "confirm_retry": True}
        with patch.object(main.SECRET_STORE, "get", return_value="test-only"), patch.object(main, "generate_text", return_value="续跑复核正文"):
            response = self.client.post(f"/api/runs/{previous_id}/resume", json=payload)
            self.assertEqual(response.status_code, 202, response.text)
            resumed_id = response.json()["id"]
            for _attempt in range(100):
                latest = self.proposal_detail(original)["reanalysis"]
                if latest["status"] == "completed":
                    break
                time.sleep(0.02)
            self.assertEqual(latest["run_id"], resumed_id)
            self.assertEqual(latest["output"], "续跑复核正文")
            self.assertEqual(self.client.post(f"/api/runs/{previous_id}/resume", json=payload).status_code, 409)
        self.assertEqual(self.client.post(f"/api/runs/{resumed_id}/apply").status_code, 409)
        self.assertEqual(self.replacement(original, previous_id).status_code, 409)
        barrier = Barrier(2)

        def promote():
            barrier.wait(timeout=5)
            return self.replacement(original, resumed_id)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = [pool.submit(promote) for _attempt in range(2)]
            responses = [result.result(timeout=15) for result in results]
        self.assertCountEqual([result.status_code for result in responses], [201, 409])
        replacement = next(result.json() for result in responses if result.status_code == 201)
        self.assertEqual(replacement["reason"], "保留章节结尾。")
        self.assertEqual(self.proposal_detail(replacement)["current_revision"], original["base_revision"])

    def test_stale_or_revoked_review_cannot_resume_or_leak_a_new_run(self):
        profile = self.client.post("/api/agent-studio/agents", json={
            "name": "复核作者", "role": "writer", "system_prompt": "核对正文", "novel_id": self.novel_id,
            "capabilities": ["read_chapters"],
        }).json()
        original = self.create_proposal(task_id=self.completed_task(profile_id=profile["id"])).json()
        previous_id = self.interrupted_review(original)
        payload = {"novel_id": self.novel_id, "confirm_retry": True}
        with main.unit_of_work() as work:
            agent = work.agents.get(profile["id"], self.novel_id)
            agent.capabilities_json = "[]"
            agent.revision += 1
        with patch.object(main.SECRET_STORE, "get", return_value="test-only"), patch.object(main, "generate_text") as generate:
            self.assertEqual(self.start_review(original).status_code, 403)
            self.assertEqual(self.client.post(f"/api/runs/{previous_id}/resume", json=payload).status_code, 409)
            second = self.create_proposal().json()
            interrupted_id = self.interrupted_review(second)
            changed = self.client.patch(f"/api/chapters/{self.chapter_id}", json={
                "title": "新版本", "content": "不允许自动覆盖。", "revision": second["current_revision"],
            })
            self.assertEqual(changed.status_code, 200)
            self.assertEqual(self.client.post(f"/api/runs/{interrupted_id}/resume", json=payload).status_code, 409)
            generate.assert_not_called()
        for identifier in (previous_id, interrupted_id):
            self.assertIsNone(self.client.get(f"/api/runs/{identifier}").json()["resumed_as_id"])

    def test_review_start_and_replacement_roll_back_when_audit_fails(self):
        original = self.create_proposal().json()
        original_audit = AuditRepository.record

        def fail_audit(repository, action, *args, **kwargs):
            if action in ("proposal.reanalysis_started", "proposal.reanalysis_completed"):
                raise RuntimeError("simulated audit error")
            return original_audit(repository, action, *args, **kwargs)

        with patch.object(main.SECRET_STORE, "get", return_value="test-only"), patch.object(AuditRepository, "record", fail_audit):
            self.assertEqual(self.start_review(original).status_code, 500)
        self.assertEqual(self.proposal_detail(original)["reanalysis_count"], 0)
        run = self.finish_review(original)
        with patch.object(AuditRepository, "record", fail_audit):
            self.assertEqual(self.replacement(original, run["id"]).status_code, 500)
        self.assertEqual(self.proposal_detail(original)["status"], "pending")
        self.assertEqual(len(self.client.get(f"/api/novels/{self.novel_id}/proposals").json()), 1)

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
        self.assertIn("decision.proposal_recorded", actions)
        self.assertEqual(self.client.get(self.decisions).json()["items"][0]["status"], "accepted")

    def test_only_final_outcomes_create_decisions_and_revisions_preserve_both_texts(self):
        withdrawn = self.create_proposal().json()
        for action in ("reanalyse", "cancel"):
            response = self.client.post(f"/api/proposals/{withdrawn['id']}/actions", json={
                "decision": action, "reason": "作者需重新考虑。",
            })
            self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.client.get(self.decisions).json()["total"], 0)
        for choice in ("revise", "partial"):
            proposal = self.create_proposal().json()
            final_text = f"  {choice} 最终版本。\n"
            response = self.client.post(f"/api/proposals/{proposal['id']}/decision", json={
                "decision": choice, "target_revision": proposal["base_revision"], "reason": "保留伏笔。",
                "content": final_text,
            })
            self.assertEqual(response.status_code, 200, response.text)
            page = self.client.get(self.decisions, params={"target_type": "proposal", "target_id": proposal["id"]}).json()
            self.assertEqual(page["total"], 1)
            entry = self.client.get(self.decisions + "/" + page["items"][0]["id"]).json()
            self.assertEqual((entry["origin"], entry["status"]), ("proposal", "revised"))
            self.assertEqual(entry["original_content"], proposal["original_content"])
            self.assertEqual(entry["suggested_content"], final_text)
            self.assertEqual(entry["author_decision"], "保留伏笔。")
            self.assertEqual(entry["reason"], proposal["reason"])
            self.assertEqual({link["target_id"] for link in entry["links"]}, {proposal["id"], self.chapter_id})
            self.assertEqual(self.proposal_detail(proposal)["suggested_content"], proposal["suggested_content"])

    def test_rejection_blocks_reworded_metadata_and_reused_evidence_until_superseded(self):
        first = self.create_proposal(suggested_content="北门 A 开放。").json()
        rejected = self.client.post(f"/api/proposals/{first['id']}/actions", json={
            "decision": "reject", "reason": "城门已封闭。",
        })
        self.assertEqual(rejected.status_code, 200, rejected.text)
        attempt = {"title": "另一次建议", "suggested_content": "北门\u200b\nａ开放。"}
        self.assertEqual(self.create_proposal(**attempt).status_code, 409)
        chapter = self.client.get(f"/api/novels/{self.novel_id}").json()["chapters"][0]
        evidence = {"source_type": "chapter", "source_id": self.chapter_id, "label": "同书章节"}
        self.assertEqual(self.create_proposal(**attempt, evidence=[evidence | {"excerpt": "这段原文并不存在。"}]).status_code, 422)
        evidence["excerpt"] = chapter["content"][:32]
        renewed = self.create_proposal(**attempt, evidence=[evidence])
        self.assertEqual(renewed.status_code, 201, renewed.text)
        self.assertEqual(self.client.post(f"/api/proposals/{renewed.json()['id']}/actions", json={
            "decision": "reject", "reason": "仍缺少开门的理由。",
        }).status_code, 200)
        self.assertEqual(self.create_proposal(**attempt, evidence=[evidence | {"label": "改名"}]).status_code, 409)
        page = self.client.get(self.decisions, params={"status": "rejected"}).json()
        self.assertEqual(page["total"], 2)
        for entry in page["items"]:
            revised = self.client.post(f"{self.decisions}/{entry['id']}/supersede", json={
                "title": "决定重新评估", "status": "revised", "reason": "故事走向变化。", "author_decision": "允许复审。",
                "original_content": "城门封闭", "revision": entry["revision"],
            })
            self.assertEqual(revised.status_code, 201, revised.text)
        self.assertEqual(self.create_proposal(**attempt).status_code, 201)

    def test_decision_audit_failure_also_rolls_back_chapter_history_and_proposal(self):
        proposal = self.create_proposal().json()
        history_path = f"/api/chapters/{self.chapter_id}/history"
        before = self.client.get(history_path).json()
        original = AuditRepository.record

        def fail_decision(repository, action, *args, **kwargs):
            if action == "decision.proposal_recorded":
                raise RuntimeError("simulated decision audit failure")
            return original(repository, action, *args, **kwargs)

        with patch.object(AuditRepository, "record", fail_decision):
            response = self.client.post(f"/api/proposals/{proposal['id']}/decision", json={
                "decision": "approve", "target_revision": proposal["base_revision"],
            })
        self.assertEqual(response.status_code, 500)
        self.assertEqual(self.client.get(history_path).json(), before)
        self.assertEqual(self.proposal_detail(proposal)["status"], "pending")
        self.assertEqual(self.client.get(self.decisions).json()["total"], 0)
        self.assertNotIn("proposal.approve", self.client.get("/api/audit-events").text)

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
