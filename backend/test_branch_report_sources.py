import json
import unittest
from typing import Any
from unittest.mock import Mock

from fastapi import HTTPException
from sqlalchemy import Result, create_engine, event
from sqlalchemy.orm import ORMExecuteState, Session

from backend.app.models import Base, Chapter, Novel, StoryBranch, StoryBranchVersion
from backend.app.services.branch_report_sources import branch_report_materials, branch_report_targets


STAMP = "2026-01-01T00:00:00Z"
LATER = "2026-01-02T00:00:00Z"
TIMES = {"created_at": STAMP, "updated_at": STAMP}
CHAPTERS = {"read_branches", "read_chapters"}
CHARACTERS = {"read_branches", "read_characters", "read_character_psychology"}
PLOT = {"read_branches", "read_story_graph"}
ALL = CHAPTERS | CHARACTERS | PLOT
Record = dict[str, Any]


def entry(kind: str, key: str = "same", draft: str = "实验稿", **values: Any) -> Record:
    return {"kind": kind, "target_id": key, "title": f"标题-{key}", "base": "保密基线", "base_revision": 41,
            "draft": draft} | values


def refs(items: list[Record]) -> list[Record]:
    return [{"kind": item["kind"], "target_id": item["target_id"]} for item in items]


def edge(**fields: Any) -> Record:
    return {"id": "route", "source": "same", "target": "end", "kind": "条件", "condition": "风停后"} | fields


class BranchReportSourcesTests(unittest.TestCase):
    def setUp(self) -> None:
        engine = create_engine("sqlite:///:memory:")
        self.addCleanup(engine.dispose)
        with engine.begin() as connection:
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            Base.metadata.create_all(connection)
        self.session = Session(engine)
        self.addCleanup(self.session.close)
        self.session.add_all(Novel(id=key, title="保密作品名", genre="幻想", cover="moon", target=1000, **TIMES)
                             for key in ("book", "foreign"))
        self.session.flush()
        self.queries = Mock()
        event.listen(engine, "before_cursor_execute", self.queries)
        self.create("foreign-branch", [entry("chapter", draft="外书正文")], owner="foreign")

    def create(self, key: str, items: list[Record], edges: list[Record] | None = None, *, owner: str = "book",
               targets: list[Record] | None = None, action: str = "created") -> StoryBranch:
        branch = StoryBranch(id=key, novel_id=owner, name=f"分支-{key}", revision=1, item_count=len(items),
                             edges_json=json.dumps(edges or [], ensure_ascii=False), **TIMES)
        self.session.add(branch)
        self.session.flush()
        self.save(branch, items, targets or refs(items), action)
        return branch

    def save(self, branch: StoryBranch, items: list[Any], targets: list[Record], action: str = "edited") -> None:
        if action not in ("created", "forked"):
            branch.revision += 1
            branch.updated_at = LATER
        self.session.add(StoryBranchVersion(
            novel_id=branch.novel_id, branch_id=branch.id, revision=branch.revision, action=action,
            items_json=json.dumps(items), targets_json=json.dumps(targets), created_at=branch.updated_at,
        ))
        self.session.flush()
        self.queries.reset_mock()

    def statements(self) -> str:
        return " ".join(call.args[2].lower() for call in self.queries.call_args_list)

    def collect(self, key: str, grants: set[str] = ALL) -> Record:
        self.queries.reset_mock()
        result = branch_report_materials(self.session, "book", key, grants)
        self.assertEqual(set(result), {"title", "sources", "materials"})
        self.assertEqual(result["title"], result["sources"][0]["title"])
        revision = result["sources"][0]["revision"]
        for source, material in zip(result["sources"], result["materials"], strict=True):
            self.assertEqual(set(material), {"type", "id", "title", "content"})
            identity = {field: material[field] for field in ("type", "id", "title")}
            self.assertEqual(source, identity | {"revision": revision})
        self.assertNotRegex(json.dumps(result, ensure_ascii=False), "外书|foreign|保密|旧稿|base_revision|current")
        self.assertNotRegex(self.statements(), "novels|chapters|entities|story_plot|chapter_volumes|volume_chapters")
        self.assertLessEqual(self.queries.call_count, 2)
        return result

    def reject(self, status: int, key: Any, grants: Any = ALL, novel_id: str = "book") -> str:
        self.queries.reset_mock()
        with self.assertRaises(HTTPException) as caught:
            branch_report_materials(self.session, novel_id, key, grants)
        self.assertEqual(caught.exception.status_code, status)
        self.assertNotRegex(caught.exception.detail, "外书|foreign|保密|旧稿|实验稿内容|missing")
        return str(caught.exception.detail)

    def mixed(self) -> StoryBranch:
        items = [entry("chapter", title="替代结局", draft="旧稿"), entry("character", title="船长", draft="独自远行"),
                 entry("plot_node", title="离港"), entry("plot_node", "end", title="重逢")]
        branch = self.create("mixed", items, [edge(), edge(id="second", kind="平行", condition="")])
        items[0]["draft"] = "  潮汐\r\n" + "船🌊" * 90000 + "\n终章  "
        self.save(branch, items, refs(items[:1]))
        return branch

    def test_options_only_query_first_manifest_and_header_in_branch_order(self) -> None:
        self.assertEqual(branch_report_targets(self.session, "book"), [])
        self.mixed()
        self.create("plot", [entry("plot_node")])
        self.create("chapter", [entry("chapter")])
        self.create("fate", [entry("character")], action="forked")
        self.assertEqual(branch_report_targets(self.session, "book"), [
            {"scope": "branch", "target_id": key, "title": f"分支-{key} · r{revision}",
             "required_capabilities": sorted(required)}
            for key, revision, required in (("mixed", 2, ALL), ("plot", 1, PLOT), ("fate", 1, CHARACTERS),
                                            ("chapter", 1, CHAPTERS))
        ])
        self.assertEqual(self.queries.call_count, 1)
        self.assertIn("targets_json", self.statements())
        self.assertNotRegex(self.statements(), "items_json|edges_json|novels|chapters|entities|story_plot")

    def test_all_permissions_are_required_before_payload_reads(self) -> None:
        self.mixed()
        for missing in ALL:
            with self.subTest(missing=missing):
                self.reject(403, "mixed", ALL - {missing})
                self.assertNotRegex(self.statements(), "items_json|edges_json")
                self.assertEqual(self.queries.call_count, int(missing != "read_branches"))
        for malformed in (None, list(ALL), "read_branches", {"read_project", "read_world"}):
            self.reject(403, "mixed", malformed)
            self.queries.assert_not_called()
        self.create("fate", [entry("character")])
        self.reject(403, "fate", {"read_branches", "read_characters"})
        self.assertNotRegex(self.statements(), "items_json|edges_json")
        self.assertEqual(self.collect("fate", CHARACTERS)["materials"][1]["type"], "branch_character")

    def test_latest_saved_drafts_shared_ids_and_parallel_edges_are_complete(self) -> None:
        self.mixed()
        result = self.collect("mixed")
        self.assertEqual(result["sources"][0], {
            "type": "branch", "id": "mixed", "title": "分支-mixed · r2", "revision": 2,
        })
        self.assertEqual([(row["type"], row["id"], row["title"]) for row in result["sources"][1:]], [
            ("branch_chapter", "same", "替代结局"), ("branch_character", "same", "船长"),
            ("branch_plot_node", "same", "离港"), ("branch_plot_node", "end", "重逢"),
            ("branch_plot_edge", "route", "离港 → 重逢"), ("branch_plot_edge", "second", "离港 → 重逢"),
        ])
        contents = [row["content"] for row in result["materials"]]
        self.assertEqual(contents[0], {"id": "mixed", "name": "分支-mixed", "revision": 2, "read_only": True})
        self.assertEqual(contents[1], "  潮汐\r\n" + "船🌊" * 90000 + "\n终章  ")
        self.assertEqual(contents[2:5], ["独自远行", "实验稿", "实验稿"])
        self.assertEqual(contents[5], {"source": "same", "target": "end", "kind": "条件", "condition": "风停后"})
        self.assertEqual(result, self.collect("mixed"))

    def test_official_changes_do_not_affect_materials_but_even_rebase_changes_revision(self) -> None:
        chapter = Chapter(id="same", novel_id="book", title="保密正式标题", content="保密正式稿", position=0, **TIMES)
        self.session.add(chapter)
        items = [entry("chapter")]
        branch = self.create("experiment", items)
        original = self.collect(branch.id, CHAPTERS)
        chapter.title, chapter.content, chapter.revision = "保密新标题", "保密新正文", 2
        self.session.flush()
        self.assertEqual(self.collect(branch.id, CHAPTERS), original)
        self.session.delete(chapter)
        self.session.flush()
        self.assertEqual(self.collect(branch.id, CHAPTERS), original)
        self.save(branch, [items[0] | {"base_revision": 42, "base": "保密新基线"}], refs(items), "rebased")
        updated = self.collect(branch.id, CHAPTERS)
        self.assertNotEqual(updated, original)
        self.assertEqual(updated["materials"][1:], original["materials"][1:])
        self.assertEqual([row["revision"] for row in updated["sources"]], [2, 2])

    def test_invalid_absent_and_foreign_targets(self) -> None:
        self.create("local", [entry("chapter")])
        invalid_ids: tuple[Any, ...] = (None, 1, [], "", " \n\t", "a\x00", "x" * 121, "\ud800")
        for invalid in invalid_ids:
            self.reject(422, invalid)
            self.queries.assert_not_called()
        missing = self.reject(404, "missing")
        self.assertEqual(self.reject(404, "foreign-branch"), missing)
        self.assertEqual(self.reject(404, "local", novel_id="foreign"), missing)
        self.assertNotRegex(self.statements(), "items_json|edges_json")

    def test_blank_branch_is_not_rescued_by_metadata_base_or_edge_text(self) -> None:
        nodes = [entry("plot_node", draft="\t \u3000"), entry("plot_node", "end", draft="")]
        self.create("blank", nodes, [edge()])
        self.reject(422, "blank", PLOT)
        self.create("partial", nodes + [entry("chapter")], [edge()])
        self.reject(403, "partial", CHAPTERS)
        result = self.collect("partial", PLOT | CHAPTERS)
        self.assertEqual([item["content"] for item in result["materials"][1:4]], ["\t \u3000", "", "实验稿"])

    def test_incomplete_or_damaged_manifest_fails_before_payload_reads(self) -> None:
        items = [entry("chapter"), entry("character")]
        for index, targets in enumerate((refs(items[:1]), refs(items[:1]) * 2,
                                         refs(items[:1]) + [{"kind": "unknown", "target_id": "same"}])):
            key = f"broken-{index}"
            self.create(key, items, targets=targets)
            self.reject(409, key)
            self.assertNotRegex(self.statements(), "items_json|edges_json")
        with self.assertRaises(HTTPException) as caught:
            branch_report_targets(self.session, "book")
        self.assertEqual(caught.exception.status_code, 409)
        self.assertNotRegex(self.statements(), "items_json|edges_json")

    def test_inconsistent_head_never_falls_back_to_an_older_draft(self) -> None:
        branch = self.create("missing-version", [entry("chapter")])
        branch.revision = 2
        self.session.flush()
        self.reject(409, branch.id)
        self.assertNotRegex(self.statements(), "items_json|edges_json")
        branch = self.mixed()
        branch.revision = 1
        self.session.flush()
        self.reject(409, branch.id)
        self.assertNotRegex(self.statements(), "items_json|edges_json")

    def test_revision_change_between_authorization_and_snapshot_requires_fresh_read(self) -> None:
        branch = self.create("race", [entry("chapter", draft="旧稿")])
        updated = [entry("chapter", draft="新稿")]

        def advance(state: ORMExecuteState) -> Result[Any]:
            result = state.invoke_statement()
            self.save(branch, updated, refs(updated))
            return result

        event.listen(self.session, "do_orm_execute", advance, once=True, retval=True)
        self.reject(409, branch.id, CHAPTERS)
        result = self.collect(branch.id, CHAPTERS)
        self.assertEqual(result["materials"][1]["content"], "新稿")
        self.assertEqual([source["revision"] for source in result["sources"]], [2, 2])

    def test_damaged_items_do_not_expand_permissions_or_leak_other_fields(self) -> None:
        original = [entry("chapter")]
        cases: list[list[Any]] = [
            [entry("character", draft="保密命运")], [entry("chapter", "other")], original * 2, [False],
            [entry("chapter", draft="\ud800")], [entry("chapter", draft="a\x00")],
            [entry("chapter", draft="a" * 200001)],
            [entry("chapter", title="  ")], [entry("chapter", current="保密正文")], [entry("chapter", base_revision=True)],
        ]
        for index, malformed in enumerate(cases):
            with self.subTest(index=index):
                branch = self.create(f"branch-{index}", original)
                self.save(branch, malformed, refs(original))
                self.reject(409, branch.id, CHAPTERS)

    def test_damaged_edges_cannot_reach_non_nodes_or_unselected_relations(self) -> None:
        items = [entry("plot_node"), entry("plot_node", "end"), entry("character", "hero")]
        for index, invalid in enumerate((
            [edge(source="absent")], [edge(target="hero")], [edge(target="same")], [edge(), edge()],
            [edge(id=" ")], [edge(kind="无效")], [edge(condition="保密\x00")], [edge(references=["保密引用"])],
        )):
            with self.subTest(index=index):
                branch = self.create(f"invalid-{index}", items, invalid)
                self.reject(409, branch.id)
        self.create("no-nodes", [entry("chapter")], [edge()])
        self.reject(409, "no-nodes", CHAPTERS)
