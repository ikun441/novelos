import json
import shutil
import tempfile
import unittest
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from threading import Barrier
from typing import Any
from unittest.mock import Mock, patch
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import event, select, update

from backend.app.core.database import upgrade_database
from backend.app.core.unit_of_work import UnitOfWork
from backend.app.models import (
    AuditEvent, Chapter, ChapterVersion, ChapterVolume, Entity, EntityVersion, Novel, ResearchCitation,
    ResearchDocument, StoryPlotEdge, StoryPlotNode, StoryPlotNodeReference, StoryPlotNodeVersion,
    VolumeChapter, WritingLog,
)
from backend.app.schemas.plot import PlotLineCreate, PlotNodeCreate, PlotNodePlotLinesUpdate, PlotNodeReferenceInput
from backend.app.schemas.writing import ChapterCreate, CharacterProfile, EntityCreate
from backend.app.services.branch_sources import apply_source, branch_targets, current_sources, snapshot_sources


STAMP = "2026-01-01T00:00:00Z"
TIMES = {"created_at": STAMP, "updated_at": STAMP}
KINDS = ("chapter", "character", "plot_node")


def ref(kind: str, identifier: str = "same") -> dict[str, Any]:
    return {"kind": kind, "target_id": identifier}


def chapter(identifier: str = "same", **fields: Any) -> Chapter:
    values = dict(id=identifier, novel_id="book", title="第一章", position=0, content="旧正文", **TIMES)
    return Chapter(**(values | fields))


def character(identifier: str = "same", **fields: Any) -> Entity:
    values = dict(id=identifier, novel_id="book", name="渡船人", kind="角色", content="人物设定", **TIMES)
    return Entity(**(values | fields))


def node(identifier: str = "same", **fields: Any) -> StoryPlotNode:
    values = dict(id=identifier, novel_id="book", title="归港", summary="旧梗概", **TIMES)
    return StoryPlotNode(**(values | fields))


def edge(identifier: str, source: str, target: str, **fields: Any) -> StoryPlotEdge:
    values = dict(id=identifier, novel_id="book", source=source, target=target, **TIMES)
    return StoryPlotEdge(**(values | fields))


class BranchSourcesTests(unittest.TestCase):
    template: Path

    @classmethod
    def setUpClass(cls) -> None:
        directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.template = Path(directory.name) / "template.sqlite3"
        upgrade_database(cls.template)

    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        database = Path(directory.name) / "branch-sources.sqlite3"
        shutil.copyfile(self.template, database)
        self.factory = partial(UnitOfWork, database, lambda: "2026-02-02T00:00:00Z",
                               lambda kind: f"{kind}-{uuid4().hex}", len)
        with self.work() as work:
            work.session.add_all(Novel(
                id=identifier, title=identifier, genre="悬疑", cover="moon", target=1000, **TIMES,
            ) for identifier in ("book", "other"))

    @contextmanager
    def work(self) -> Iterator[UnitOfWork]:
        with self.factory() as work:
            work.session.connection().exec_driver_sql("BEGIN IMMEDIATE")
            yield work

    @contextmanager
    def error(self, status: int) -> Iterator[None]:
        with self.assertRaises(HTTPException) as caught:
            yield
        self.assertEqual(caught.exception.status_code, status)
        self.assertRegex(caught.exception.detail, "[一-龥]")

    def test_options_order_and_scoped_batch_reads_with_shared_ids(self) -> None:
        with self.work() as work:
            session = work.session
            session.add_all([
                chapter("next", position=1), chapter(), character("place", kind="地点"), character("twin"),
                character("first", name="一舟", status="已归档"), node("later", created_at="2026-01-03"),
                character(character_profile_json='{"ending":"留守", "secret":"保密"}', revision=4), node(),
                node("early"), chapter("away", novel_id="other"), character("away", novel_id="other"),
                node("away", novel_id="other"),
            ])
            options = branch_targets(session, "book")
            self.assertEqual(options, [
                ref("chapter") | {"title": "第一章"}, ref("chapter", "next") | {"title": "第一章"},
                ref("character", "first") | {"title": "一舟"}, ref("character") | {"title": "渡船人"},
                ref("character", "twin") | {"title": "渡船人"}, ref("plot_node", "early") | {"title": "归港"},
                ref("plot_node") | {"title": "归港"}, ref("plot_node", "later") | {"title": "归港"},
            ])
            self.assertEqual(current_sources(session, "book", []), {})
            with self.error(404):
                branch_targets(session, "absent")
            unwanted = [ref(kind, identifier) for kind in KINDS for identifier in ("away", "missing")]
            unwanted.append(ref("character", "place"))
            counter = Mock()
            event.listen(session.connection(), "before_cursor_execute", counter)
            result = current_sources(session, "book", options + options + unwanted)
            self.assertLessEqual(counter.call_count, 3)
            self.assertEqual(set(result), {(item["kind"], item["target_id"]) for item in options})
            self.assertEqual(result["character", "same"], {"title": "渡船人", "revision": 4, "content": "留守"})
            self.assertEqual(result["character", "twin"]["content"], "")
            self.assertEqual(result["chapter", "same"]["content"], "旧正文")
            self.assertEqual(result["plot_node", "same"]["content"], "旧梗概")

    def test_snapshot_follows_only_outgoing_edges_and_keeps_internal_parallel_edges(self) -> None:
        with self.work() as work:
            session = work.session
            session.add_all([chapter(), character(), *(node(name) for name in ("root", "left", "right", "join", "up")),
                             node("foreign", novel_id="other"), node("other-root", novel_id="other")])
            session.flush()
            session.add_all([
                edge("in", "up", "root"), edge("route", "root", "left", kind="条件", condition="潮涨"),
                edge("parallel", "root", "left", kind="平行"), edge("fork", "root", "right"),
                edge("join1", "left", "join"), edge("join2", "right", "join"), edge("cycle", "join", "root"),
                edge("other", "other-root", "foreign", novel_id="other"),
                StoryPlotNodeReference(id="ref", novel_id="book", node_id="root", target_id="same",
                                       target_type="entity", relation="出场", **TIMES),
            ])
            selection = [ref("plot_node", "root"), ref("chapter"), ref("plot_node", "left")]
            items, edges = snapshot_sources(session, "book", selection, False)
            self.assertEqual(items, [
                selection[0] | dict(title="归港", base_revision=1, base="旧梗概", draft="旧梗概"),
                selection[1] | dict(title="第一章", base_revision=1, base="旧正文", draft="旧正文"),
                selection[2] | dict(title="归港", base_revision=1, base="旧梗概", draft="旧梗概"),
            ])
            self.assertEqual(edges, [
                dict(id="parallel", source="root", target="left", kind="平行", condition=""),
                dict(id="route", source="root", target="left", kind="条件", condition="潮涨"),
            ])
            expanded, internal = snapshot_sources(session, "book", selection, True)
            self.assertEqual(expanded[:3], items)
            self.assertEqual(sorted(item["target_id"] for item in expanded[3:]), ["join", "right"])
            self.assertEqual([item["id"] for item in internal],
                             ["cycle", "fork", "join1", "join2", "parallel", "route"])
            self.assertEqual(snapshot_sources(session, "book", [ref("chapter")], True), ([items[1]], []))
            expanded[1]["draft"] = "实验正文"
            self.assertEqual(session.get_one(Chapter, "same").content, "旧正文")
            self.assertIsNone(session.scalar(select(AuditEvent)))

    def test_expanded_limit_includes_non_graph_targets_and_uses_bounded_queries(self) -> None:
        with self.work() as work:
            session = work.session
            session.add(chapter())
            session.add_all(node(str(index)) for index in range(101))
            session.flush()
            session.add_all(edge(str(index), str(index), str(index + 1)) for index in range(100))
            session.flush()
            self.assertEqual(len(branch_targets(session, "book")), 102)
            counter = Mock()
            event.listen(session.connection(), "before_cursor_execute", counter)
            items, edges = snapshot_sources(session, "book", [ref("plot_node", "1")], True)
            self.assertLessEqual(counter.call_count, 3)
            self.assertEqual((len(items), len(edges)), (100, 99))
            targets = [ref("plot_node", str(index)) for index in range(101)]
            self.assertEqual(len(snapshot_sources(session, "book", targets[:100], False)[0]), 100)
            for selection in ([targets[0]], [targets[1], ref("chapter")], targets, [], [targets[0], targets[0]]):
                with self.error(422):
                    snapshot_sources(session, "book", selection, True)

    def test_rejects_missing_wrong_kind_and_other_novel_without_partial_results(self) -> None:
        with self.work() as work:
            session = work.session
            session.add_all([chapter(), character("place", kind="地点"), chapter("away", novel_id="other"),
                             character("away", novel_id="other"), node("away", novel_id="other")])
            invalid = [ref(kind, identifier) for kind in KINDS for identifier in ("away", "absent")]
            invalid.append(ref("character", "place"))
            for target in invalid:
                with self.error(422):
                    snapshot_sources(session, "book", [ref("chapter"), target], True)
                with self.error(409):
                    apply_source(work, "book", target | dict(base_revision=1, base="", draft="别写入"))
            self.assertIsNone(session.scalar(select(AuditEvent)))
            self.assertEqual([item["base_revision"] for item in snapshot_sources(
                session, "other", [ref(kind, "away") for kind in KINDS], False,
            )[0]], [1, 1, 1])

    def test_chapter_preserves_title_status_history_and_volume(self) -> None:
        with self.work() as work:
            session = work.session
            original = work.chapters.create("book", ChapterCreate(title="  原标题  ", content="旧稿", source="import"))
            session.add(ChapterVolume(id="vol", novel_id="book", title="第一卷", position=0))
            session.flush()
            session.add(VolumeChapter(chapter_id=original.id, novel_id="book", volume_id="vol"))
            session.scalars(select(ChapterVersion)).one().label = "保留标记"
            item = snapshot_sources(session, "book", [ref("chapter", original.id)], False)[0][0]
            revision = apply_source(work, "book", item | {"title": "不可采纳", "draft": "新结局\n"})
            self.assertEqual(revision, 2)
            session.expire_all()
            self.assertEqual((original.title, original.status, original.content), ("  原标题  ", "草稿", "新结局\n"))
            old, new = session.scalars(select(ChapterVersion).order_by(ChapterVersion.revision)).all()
            self.assertEqual((old.content, old.label, old.source), ("旧稿", "保留标记", "import"))
            self.assertEqual((new.title, new.status, new.content, new.source),
                             (original.title, "草稿", "新结局\n", "manual"))
            self.assertIn("分支", new.summary)
            self.assertEqual(session.scalars(select(VolumeChapter)).one().chapter_id, original.id)
            self.assertEqual(session.scalars(select(WritingLog)).one().count, 2)
            events = session.scalars(select(AuditEvent).where(AuditEvent.action == "chapter.saved")).all()
            self.assertEqual(len(events), 2)
            self.assertIn({"revision": 2, "source": "manual"}, [json.loads(record.details) for record in events])

    def test_deleted_or_reclassified_targets_disappear_and_cannot_be_recreated_by_merge(self) -> None:
        with self.work() as work:
            session = work.session
            session.add_all([chapter(), character(), node()])
            items, _ = snapshot_sources(session, "book", [ref(kind) for kind in KINDS], False)
            session.delete(session.get_one(Chapter, "same"))
            session.get_one(Entity, "same").kind = "地点"
            session.delete(session.get_one(StoryPlotNode, "same"))
            self.assertEqual(current_sources(session, "book", items), {})
            for item in items:
                with self.error(409):
                    apply_source(work, "book", item | {"draft": "不能恢复"})
            self.assertEqual(branch_targets(session, "book"), [])
            self.assertIsNone(session.scalar(select(AuditEvent)))

    def test_character_changes_ending_only_and_records_original_profile(self) -> None:
        with self.work() as work:
            session = work.session
            session.add(chapter())
            original = work.entities.create("book", EntityCreate.model_validate({
                "name": "一舟", "content": "人物正文", "tags": ["旧友"], "scope": "海上", "notes": "保密",
                "status": "已确认", "relationships": [{"target_type": "chapter", "target_id": "same", "evidence": "旧事"}],
                "character_profile": {"ending": "失踪", "arc": "归乡", "custom_fields": {"航向": "西"}},
                "jung": {"notes": "心理"}, "ocean": {"openness": {"chapter_id": "same", "evidence": "出航"}},
            }))
            before = work.entities.view(original)
            item = snapshot_sources(session, "book", [ref("character", original.id)], False)[0][0]
            self.assertEqual((item["base"], item["draft"]), ("失踪", "失踪"))
            self.assertEqual(apply_source(work, "book", item | {"draft": "归航"}), 2)
            version = session.scalars(select(EntityVersion)).one()
            self.assertEqual(json.loads(version.snapshot_json), before)
            expected = before | {"revision": 2, "character_profile": before["character_profile"] | {"ending": "归航"}}
            self.assertEqual(work.entities.view(original), expected)
            audit = session.scalars(select(AuditEvent).where(AuditEvent.action == "worldbuilding.updated")).one()
            self.assertEqual((audit.target_id, json.loads(audit.details)["revision"]), (original.id, 2))

    def test_missing_and_sparse_profiles_do_not_erase_character_material(self) -> None:
        with self.work() as work:
            session = work.session
            session.add_all([character(), character("legacy", character_profile_json='{"arc":"旧弧光"}')])
            selection = [ref("character"), ref("character", "legacy")]
            items, edges = snapshot_sources(session, "book", selection, True)
            self.assertEqual(edges, [])
            for item in items:
                self.assertEqual(item["base"], "")
                self.assertEqual(apply_source(work, "book", item | {"draft": "留在渡口"}), 2)
            self.assertEqual(work.entities.view(session.get_one(Entity, "same"))["character_profile"],
                             CharacterProfile(ending="留在渡口").model_dump())
            self.assertEqual(work.entities.view(session.get_one(Entity, "legacy"))["character_profile"],
                             {"arc": "旧弧光", "ending": "留在渡口"})
            self.assertEqual(session.get_one(Entity, "same").content, "人物设定")
            self.assertIsNone(json.loads(session.scalars(select(EntityVersion).where(
                EntityVersion.entity_id == "same",
            )).one().snapshot_json)["character_profile"])

    def test_plot_summary_preserves_reference_identity_lines_edges_citations_and_history(self) -> None:
        with self.work() as work:
            session = work.session
            session.add_all([chapter(), character(), node("end"), ResearchDocument(
                id="doc", novel_id="book", title="档案", source="志书", category="史料", tags_json="[]",
                status="external", format="note", content="新史料", revision=2, **TIMES,
            )])
            session.flush()
            references = [PlotNodeReferenceInput.model_validate({
                "target_type": kind, "target_id": "same", "relation": "依据", "evidence": f"原文 {kind}",
            }) for kind in ("entity", "chapter")]
            original = work.plot.create_node("book", PlotNodeCreate.model_validate({
                "title": "渡口", "kind": "转折", "summary": "原节点", "level": "S", "status": "已完成",
                "position": {"x": 12.5, "y": -4}, "references": references,
            }))
            identifier = original["id"]
            lines = [work.plot.create_plot_line("book", PlotLineCreate(name=name))["id"] for name in ("海", "岸")]
            work.plot.update_node_plot_lines(identifier, PlotNodePlotLinesUpdate(revision=1, plot_line_ids=lines))
            session.add_all([edge("crossing", identifier, "end", condition="潮汐"), ResearchCitation(
                id="cite", novel_id="book", document_id="doc", source_revision=1, start=0, end=3,
                quote="旧史料", note="保留", target_type="plot_node", target_id=identifier, created_at=STAMP,
            )])
            session.execute(update(StoryPlotNodeReference).values(created_at=STAMP, updated_at=STAMP))
            position = '{"x": 12.5, "y": -4}'
            original_node = work.plot.get_node(identifier)
            original_node.position_json = position
            original_node.title = " 渡口 "
            before = work.plot.node_view(original_node)
            item = snapshot_sources(session, "book", [ref("plot_node", identifier)], False)[0][0]
            self.assertEqual(apply_source(work, "book", item | {"draft": "新转折", "title": "勿改名"}), 3)
            session.expire_all()
            after = work.plot.node_view(work.plot.get_node(identifier))
            self.assertEqual(after, before | {"revision": 3, "summary": "新转折"})
            self.assertEqual(original_node.position_json, position)
            versions = session.scalars(select(StoryPlotNodeVersion).order_by(StoryPlotNodeVersion.revision)).all()
            self.assertEqual([version.revision for version in versions], [1, 2])
            history = json.loads(versions[1].snapshot_json)
            self.assertEqual((history["summary"], history["plot_line_ids"]), ("原节点", sorted(lines)))
            self.assertCountEqual(history["references"], [entry.model_dump() for entry in references])
            self.assertEqual(session.get_one(StoryPlotEdge, "crossing").condition, "潮汐")
            citation = session.get_one(ResearchCitation, "cite")
            self.assertEqual((citation.quote, citation.target_id, citation.source_revision), ("旧史料", identifier, 1))
            audit = session.scalars(select(AuditEvent).where(AuditEvent.action == "story_plot_node.updated")).one()
            self.assertEqual(json.loads(audit.details), {"novel_id": "book", "revision": 3})

    def test_nul_in_saved_content_title_or_internal_edge_blocks_snapshot(self) -> None:
        with self.work() as work:
            session = work.session
            session.add_all([
                chapter(content="旧\x00正文"), character(character_profile_json=json.dumps({"ending": "\x00"})),
                node(), node("next"), character("title", name="破\x00损"),
            ])
            session.flush()
            session.add(edge("bad", "same", "next", condition="潮\x00汐"))
            with self.error(422):
                branch_targets(session, "book")
            for kind in KINDS:
                with self.error(422):
                    snapshot_sources(session, "book", [ref(kind)], True)
            self.assertEqual(snapshot_sources(session, "book", [ref("plot_node")], False)[1], [])

    def test_limits_nul_invalid_revision_and_bad_profiles(self) -> None:
        with self.work() as work:
            session = work.session
            session.add_all([chapter(), character(), node(), character("bad", character_profile_json="{bad")])
            for target in (ref("chapter", ""), ref("other"), ref("character", "same\x00")):
                with self.error(422):
                    snapshot_sources(session, "book", [target], False)
            with self.error(409):
                current_sources(session, "book", [ref("character", "bad")])
            with self.error(409):
                apply_source(work, "book", ref("character", "bad") | dict(base_revision=1, base="", draft="覆盖"))
            for kind, limit in zip(KINDS, (200_000, 2_000, 12_000)):
                item = snapshot_sources(session, "book", [ref(kind)], False)[0][0]
                for invalid in ({"base_revision": True}, {"base_revision": 0}, {"draft": "界" * (limit + 1)},
                                {"draft": "新\x00稿"}, {"base": "\x00"}, {"title": "\x00"}, {"draft": None}):
                    with self.error(422):
                        apply_source(work, "book", item | invalid)
                with self.error(409):
                    apply_source(work, "book", item | {"base": "错误基线", "draft": "新稿"})
                with self.error(409):
                    apply_source(work, "book", item)
                self.assertEqual(apply_source(work, "book", item | {"draft": "界" * limit}), 2)

    def test_stale_cached_revision_is_rejected_even_if_content_matches(self) -> None:
        with self.work() as work:
            session = work.session
            cached = character()
            session.add(cached)
            item = snapshot_sources(session, "book", [ref("character")], False)[0][0]
            session.execute(update(Entity).values(revision=2, notes="上游变更")
                            .execution_options(synchronize_session=False))
            self.assertEqual(cached.revision, 1)
            with self.error(409):
                apply_source(work, "book", item | {"draft": "改写"})
            self.assertEqual((cached.revision, cached.notes), (2, "上游变更"))
            self.assertIsNone(session.scalar(select(EntityVersion)))

    def test_late_conflict_and_audit_failure_rollback_entire_caller_transaction(self) -> None:
        with self.work() as work:
            work.session.add_all([chapter(), character(), node()])
            items, _ = snapshot_sources(work.session, "book", [ref(kind) for kind in KINDS], False)
        with self.error(409), self.work() as work:
            apply_source(work, "book", items[0] | {"draft": "新稿"})
            apply_source(work, "book", items[1] | {"draft": "改写"})
            apply_source(work, "book", items[2] | {"draft": "修改", "base_revision": 2})
        with self.assertRaisesRegex(RuntimeError, "审计失败"), self.work() as work:
            apply_source(work, "book", items[0] | {"draft": "新稿"})
            with patch.object(work.audit, "record", side_effect=RuntimeError("审计失败")):
                apply_source(work, "book", items[2] | {"draft": "修改"})
        with self.work() as work:
            self.assertEqual(snapshot_sources(work.session, "book", [ref(kind) for kind in KINDS], False)[0], items)
            for model in (ChapterVersion, EntityVersion, StoryPlotNodeVersion, AuditEvent, WritingLog):
                self.assertIsNone(work.session.scalar(select(model)))

    def test_each_concurrent_pair_has_one_winner_and_one_conflict(self) -> None:
        with self.work() as work:
            work.session.add_all([chapter(), character(), node()])
            items, _ = snapshot_sources(work.session, "book", [ref(kind) for kind in KINDS], False)

        def merge(item: dict[str, Any], draft: str, start: Barrier) -> int:
            start.wait(timeout=10)
            try:
                with self.work() as writer:
                    return apply_source(writer, "book", item | {"draft": draft})
            except HTTPException as error:
                return error.status_code

        with ThreadPoolExecutor(max_workers=2) as workers:
            for item in items:
                start = Barrier(2)
                tasks = [workers.submit(merge, item, draft, start) for draft in ("结局甲", "结局乙")]
                self.assertCountEqual([task.result(timeout=20) for task in tasks], [2, 409])
        with self.work() as work:
            for source in current_sources(work.session, "book", items).values():
                self.assertEqual(source["revision"], 2)
                self.assertIn(source["content"], ("结局甲", "结局乙"))
            for model in (ChapterVersion, EntityVersion, StoryPlotNodeVersion):
                self.assertEqual(len(work.session.scalars(select(model)).all()), 1)
            self.assertEqual(len(work.session.scalars(select(AuditEvent)).all()), 3)
