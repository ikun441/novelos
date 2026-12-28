import json
import unittest

from sqlalchemy import select, update

from backend import main, test_report_sources, test_reports
from backend.app.models import AgentProfile, Chapter, Foreshadowing, StoryPlotNode, StoryPlotNodeReference
from backend.app.services.agent_capabilities import capabilities_for_context, filter_agent_context, validate_capability_values
from backend.app.services.report_access import digest
from backend.app.services.report_sources import report_materials


class ForeshadowSourceTests(unittest.TestCase):
    def setUp(self):
        self.fixture = test_report_sources.ReportSourceTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.session = self.fixture.session
        for identifier, position, body, owner in (
            ("setup", 0, "埋设正文", "book"), ("planned", 1, "计划正文", "book"),
            ("actual", 2, "实际正文", "book"), ("unrelated", 3, "无关正文", "book"),
            ("foreign-chapter", 0, "外书秘密", "foreign"),
        ):
            self.fixture.chapter(identifier, position, body, owner)
        self.session.flush()
        self.record = Foreshadowing(
            id="hint", novel_id="book", title="铜铃", description="埋在对话里", surface_meaning="普通饰品",
            true_meaning="身份凭证", setup_chapter_id="setup", setup_paragraph=2,
            planned_resolution_chapter_id="planned", actual_resolution_chapter_id="actual",
            notes="作者未确认回收", revision=4, **test_report_sources.TIMES,
        )
        self.session.add_all([
            self.record, Foreshadowing(id="foreign", novel_id="foreign", title="外书伏笔", notes="外书秘密", **test_report_sources.TIMES),
            StoryPlotNode(id="node", novel_id="book", title="揭晓", **test_report_sources.TIMES),
            StoryPlotNode(id="foreign-node", novel_id="foreign", title="外书节点", **test_report_sources.TIMES),
        ])
        self.session.flush()
        self.session.add_all([
            StoryPlotNodeReference(id="local-ref", novel_id="book", node_id="node", target_type="foreshadowing", target_id="hint", relation="回收", **test_report_sources.TIMES),
            StoryPlotNodeReference(id="foreign-ref", novel_id="foreign", node_id="foreign-node", target_type="foreshadowing", target_id="hint", relation="错误跨书关联", **test_report_sources.TIMES),
        ])
        self.session.flush()
        self.fixture.queries.clear()

    def collect(self, chapters=False):
        return report_materials(self.session, "book", "plot", None, {"read_story_graph", "read_foreshadowing"} | ({"read_chapters"} if chapters else set()))

    def hint(self, report):
        return next(row["content"] for row in report["materials"] if row["type"] == "foreshadowing")

    def test_old_graph_grants_never_gain_foreshadowing_access_implicitly(self):
        report = report_materials(self.session, "book", "plot", None, {"read_story_graph", "read_chapters"})
        self.assertEqual([source["type"] for source in report["sources"]], ["plot_node"])
        self.assertNotIn("foreshadowings", " ".join(self.fixture.queries))
        source = {"type": "foreshadowing", "id": "hint", "content": {"true_meaning": "身份凭证"}}
        self.assertEqual(filter_agent_context([source], {"read_story_graph", "read_chapters"}), [])
        self.assertEqual(filter_agent_context([source], {"read_foreshadowing"}), [source])
        self.assertEqual(capabilities_for_context([source]), {"read_foreshadowing"})
        self.assertEqual(validate_capability_values(["read_foreshadowing"]), ["read_foreshadowing"])

    def test_downstream_filter_requires_the_same_cross_domain_evidence_permissions(self):
        source = {"type": "foreshadowing", "id": "hint", "content": self.hint(self.collect(True))}
        original = json.loads(json.dumps(source))
        self.assertEqual(capabilities_for_context([source]), {"read_foreshadowing", "read_chapters", "read_story_graph"})
        self.assertEqual(filter_agent_context([source], {"read_story_graph", "read_chapters"}), [])
        trimmed = filter_agent_context([source], {"read_foreshadowing"})[0]["content"]
        self.assertEqual(trimmed, {
            "description": "埋在对话里", "surface_meaning": "普通饰品", "true_meaning": "身份凭证",
            "status": "open", "importance": 3, "notes": "作者未确认回收", "chapter_evidence_authorized": False,
        })
        self.assertEqual(capabilities_for_context([{"type": "foreshadowing", "content": trimmed}]), {"read_foreshadowing"})
        self.assertEqual(source, original)
        self.assertEqual(filter_agent_context([source], {"read_foreshadowing", "read_chapters", "read_story_graph"}), [source])

    def test_graph_only_omits_chapter_ids_content_and_progress(self):
        report = self.collect()
        self.assertEqual([source["type"] for source in report["sources"]], ["plot_node", "foreshadowing"])
        self.assertEqual(report["sources"][-1], {"type": "foreshadowing", "id": "hint", "title": "铜铃", "revision": 4})
        content = self.hint(report)
        self.assertEqual((content["true_meaning"], content["status"], content["plot_node_ids"]), ("身份凭证", "open", ["node"]))
        self.assertFalse(content["chapter_evidence_authorized"])
        serialized = json.dumps(report, ensure_ascii=False)
        for marker in ("外书", "foreign", "setup_chapter", "planned_resolution", "actual_resolution", "埋设正文", "无关正文", "setup_paragraph", "is_overdue"):
            self.assertNotIn(marker, serialized)
        self.assertNotIn("chapters", " ".join(self.fixture.queries))

    def test_chapter_permission_sends_only_direct_same_book_evidence_in_order(self):
        self.session.execute(update(Chapter).where(Chapter.id == "actual").values(status="已完成"))
        report = self.collect(True)
        self.assertEqual([source["id"] for source in report["sources"]], ["node", "hint", "setup", "planned", "actual"])
        content = self.hint(report)
        self.assertEqual(content["setup_paragraph"], 2)
        self.assertEqual(content["planned_resolution_chapter"]["position"], 1)
        self.assertTrue(content["is_overdue"])
        self.assertEqual(content["latest_completed_position"], 2)
        self.assertTrue(content["chapter_evidence_authorized"])
        serialized = json.dumps(report, ensure_ascii=False)
        for marker in ("外书", "无关正文", "unrelated", "错误跨书关联"):
            self.assertNotIn(marker, serialized)
        for marker in ("埋设正文", "计划正文", "实际正文"):
            self.assertIn(marker, serialized)

    def test_unlinked_completion_progress_is_cited_without_sending_its_body(self):
        self.session.execute(update(Chapter).where(Chapter.id == "unrelated").values(status="已完成"))
        report = self.collect(True)
        self.assertEqual(report["sources"][-1]["id"], "unrelated")
        self.assertEqual(report["materials"][-1]["content"], {"progress_only": True, "position": 3, "status": "已完成"})
        self.assertEqual(self.hint(report)["latest_completed_chapter_id"], "unrelated")
        self.assertTrue(self.hint(report)["is_overdue"])
        self.assertNotIn("无关正文", json.dumps(report, ensure_ascii=False))

    def test_changes_refresh_digest_without_using_cached_objects_or_auto_resolving(self):
        before = self.collect(True)
        self.session.execute(update(Foreshadowing).where(Foreshadowing.id == "hint").values(notes="新作者意见"))
        changed = self.collect(True)
        self.assertNotEqual(digest(before), digest(changed))
        self.assertEqual(self.hint(changed)["notes"], "新作者意见")
        self.session.execute(update(Chapter).where(Chapter.id == "actual").values(content="修订正文", revision=8, status="已完成"))
        revised = self.collect(True)
        self.assertNotEqual(digest(changed), digest(revised))
        self.session.execute(update(Chapter).where(Chapter.id == "planned").values(position=8))
        reordered = self.collect(True)
        self.assertNotEqual(digest(revised), digest(reordered))
        self.assertFalse(self.hint(reordered)["is_overdue"])
        record = self.session.get(Foreshadowing, "hint")
        assert record is not None
        self.assertEqual(record.status, "open")

    def test_foreign_chapter_references_never_expand_even_if_legacy_data_is_corrupted(self):
        self.session.execute(update(Foreshadowing).where(Foreshadowing.id == "hint").values(
            setup_chapter_id="foreign-chapter", planned_resolution_chapter_id="foreign-chapter", actual_resolution_chapter_id=None,
        ))
        report = self.collect(True)
        self.assertEqual([source["type"] for source in report["sources"]], ["plot_node", "foreshadowing"])
        self.assertNotIn("foreign", json.dumps(report))
        self.assertNotIn("setup_paragraph", self.hint(report))


class ForeshadowReportApiTests(unittest.TestCase):
    def setUp(self):
        self.api = test_reports.ReportApiTests()
        self.addCleanup(self.api.doCleanups)
        self.api.setUp()
        self.record = self.api.post(self.api.book + "/foreshadowing", {
            "title": "铜铃伏笔", "description": "藏在钟楼的声音", "surface_meaning": "寻常钟声", "true_meaning": "身份线索",
            "setup_chapter_id": self.api.chapter, "planned_resolution_chapter_id": self.api.chapter,
        }, 201)
        self.api.profile = self.api.agent(novel_id=self.api.novel, capabilities=["read_story_graph", "read_foreshadowing", "read_chapters"])
        self.draft = self.api.draft | {"profile_id": self.api.profile} | {"scope": "plot", "target_id": None, "focus": "审查伏笔，不确认回收"}

    def test_existing_graph_profile_cannot_read_hints_even_with_chapter_permission(self):
        profile = self.api.agent(novel_id=self.api.novel, capabilities=["read_story_graph", "read_chapters"])
        self.api.preview(self.draft | {"profile_id": profile}, 422)
        self.api.model.assert_not_called()
        self.api.scheduled.assert_not_called()

    def test_revocation_before_execution_never_calls_the_model(self):
        original = ["read_story_graph", "read_foreshadowing", "read_chapters"]
        for revoked in ("read_foreshadowing", "read_chapters"):
            with self.subTest(revoked=revoked):
                with main.unit_of_work() as work:
                    work.session.execute(update(AgentProfile).where(AgentProfile.id == self.api.profile).values(capabilities_json=json.dumps(original)))
                queued = self.api.queue(self.draft)
                with main.unit_of_work() as work:
                    work.session.execute(update(AgentProfile).where(AgentProfile.id == self.api.profile).values(
                        capabilities_json=json.dumps([grant for grant in original if grant != revoked]),
                    ))
                result = self.api.execute(queued)
                self.assertEqual(result["status"], "failed")
                self.assertEqual(result["content"], "")
        self.api.model.assert_not_called()

    def test_midflight_permission_revocation_drops_the_result(self):
        async def revoke(*args):
            with main.unit_of_work() as work:
                work.session.execute(update(AgentProfile).where(AgentProfile.id == self.api.profile).values(
                    capabilities_json=json.dumps(["read_story_graph", "read_chapters"]),
                ))
            return "不得存档的晚到伏笔报告"
        self.api.model.side_effect = revoke
        result = self.api.execute(self.api.queue(self.draft))
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["content"], "")
        self.assertEqual(self.api.client.get(self.api.book + "/foreshadowing").json(), [self.record])

    def test_midflight_foreshadow_edits_drop_the_result_and_keep_author_data(self):
        async def revise(*args):
            with main.unit_of_work() as work:
                work.session.execute(update(Foreshadowing).where(Foreshadowing.id == self.record["id"]).values(notes="作者并发更新"))
            return "基于旧伏笔的晚到报告"
        self.api.model.side_effect = revise
        result = self.api.execute(self.api.queue(self.draft))
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["content"], "")
        current = self.api.client.get(self.api.book + "/foreshadowing").json()[0]
        self.assertEqual(current["notes"], "作者并发更新")
        self.assertEqual(current["status"], "open")

    def test_adversarial_model_output_cannot_change_official_foreshadow_or_chapters(self):
        self.api.model.return_value = '{"status":"resolved","actual_resolution_chapter_id":"agent-invented"}'
        before = self.api.client.get(self.api.book).json()
        queued = self.api.queue(self.draft)
        result = self.api.execute(queued)
        self.assertEqual(result["status"], "completed", result["error"])
        self.assertEqual({row["type"] for row in result["sources"]}, {"foreshadowing", "chapter"})
        self.assertFalse(result["stale"])
        self.assertEqual(self.api.client.get(self.api.book + "/foreshadowing").json(), [self.record])
        self.assertEqual(self.api.client.get(self.api.book).json(), before)
        call = self.api.model.await_args
        assert call is not None
        self.assertIn("正式回收须作者确认", call.args[2])
        self.assertIn("身份线索", call.args[3])
        with main.unit_of_work() as work:
            self.assertEqual(work.session.scalar(select(Foreshadowing.status).where(Foreshadowing.id == self.record["id"])), "open")

    def test_changed_record_or_chapter_invalidates_preview_and_requires_fresh_author_confirmation(self):
        preview = self.api.preview(self.draft)
        update_payload = {field: self.record[field] for field in (
            "title", "description", "surface_meaning", "true_meaning", "setup_chapter_id", "setup_paragraph",
            "planned_resolution_chapter_id", "actual_resolution_chapter_id", "status", "importance", "notes", "revision", "links",
        )}
        self.api.client.put("/api/foreshadowing/" + self.record["id"], json=update_payload | {"notes": "作者修改意见"}).raise_for_status()
        self.api.post(self.api.base, self.draft | {"expected_snapshot": preview["snapshot"]}, 409)
        preview = self.api.preview(self.draft)
        self.api.write("作者修改关联章节正文")
        self.api.post(self.api.base, self.draft | {"expected_snapshot": preview["snapshot"]}, 409)
        self.api.scheduled.assert_not_called()
        self.api.model.assert_not_called()

    def test_revoked_chapter_permission_leaves_only_the_foreshadow_record_and_graph_permission_is_required(self):
        graph = self.api.agent(novel_id=self.api.novel, capabilities=["read_story_graph", "read_foreshadowing"])
        draft = self.draft | {"profile_id": graph}
        result = self.api.execute(self.api.queue(draft))
        self.assertEqual(result["status"], "completed")
        self.assertEqual([row["type"] for row in result["sources"]], ["foreshadowing"])
        call = self.api.model.await_args
        assert call is not None
        self.assertNotIn(self.api.chapter, call.args[3])
        denied = self.api.agent(novel_id=self.api.novel, capabilities=["read_chapters"])
        self.api.preview(draft | {"profile_id": denied}, 403)
