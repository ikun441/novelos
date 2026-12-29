import json
import unittest
from typing import Any
from unittest.mock import Mock

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from backend.app.models import (
    Base, Chapter, Novel, StoryEvent, StoryEventReference, StoryPlotEdge, StoryPlotLine, StoryPlotNode,
    StoryPlotNodePlotLine, StoryPlotNodeReference,
)
from backend.app.schemas.story_context import StoryContextSelection
from backend.app.services.story_context import story_candidates, story_options


STAMP = "2026-01-01T00:00:00Z"
TIMES = {"created_at": STAMP, "updated_at": STAMP}


class FullBookSelection(StoryContextSelection):
    mode: str = "full_book"


class StorySelectionTests(unittest.TestCase):
    def test_defaults_distinct_ids_and_signed_boundary(self) -> None:
        self.assertEqual(StoryContextSelection().model_dump(), {
            "plot_line_ids": [], "include_plot_graph": True, "time_range": None,
        })
        identifiers = [str(index) for index in range(30)]
        self.assertEqual(StoryContextSelection(plot_line_ids=identifiers).plot_line_ids, identifiers)
        for axis in ("world", "narrative"):
            period = {"axis": axis, "start": -1_000_000_000, "end": 1_000_000_000}
            selection = StoryContextSelection.model_validate({"plot_line_ids": ["b", "a", "b"], "time_range": period})
            self.assertEqual(selection.model_dump(), {
                "plot_line_ids": ["b", "a"], "include_plot_graph": True, "time_range": period,
            })

    def test_invalid_selection(self) -> None:
        for identifiers in (None, "line", [""], [" \t"], ["a\x00"], ["a" * 121], [1], list(map(str, range(31)))):
            with self.subTest(ids=identifiers), self.assertRaises(ValidationError):
                StoryContextSelection.model_validate({"plot_line_ids": identifiers})
        with self.assertRaises(ValidationError):
            StoryContextSelection.model_validate({"include_all": True})
        period = {"axis": "world", "start": 0, "end": 0}
        invalid: list[dict[str, object]] = [
            {"axis": "author"}, {"start": 1}, {"start": -1_000_000_001}, {"end": 1_000_000_001}, {"other": 1},
        ]
        invalid.extend({field: value} for field in ("start", "end") for value in (False, 0.0, "0", None))
        for value in [{}, {"axis": "world", "start": 1}, *(period | change for change in invalid)]:
            with self.subTest(period=value), self.assertRaises(ValidationError):
                StoryContextSelection.model_validate({"time_range": value})


class StoryContextTests(unittest.TestCase):
    def setUp(self) -> None:
        engine = create_engine("sqlite:///:memory:")
        self.addCleanup(engine.dispose)
        with engine.begin() as connection:
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            Base.metadata.create_all(connection)
        self.session = Session(engine)
        self.addCleanup(self.session.close)
        self.session.add_all(Novel(id=key, title=key, genre="悬疑", cover="moon", target=1000, **TIMES)
                             for key in ("book", "foreign"))
        self.session.flush()
        self.session.add_all([
            StoryPlotLine(id="foreign-line", novel_id="foreign", name="外书剧情线", **TIMES),
            StoryEvent(id="foreign-event", novel_id="foreign", title="外书事件", world_time_order=-99,
                       narrative_order=99, **TIMES),
        ])
        self.session.flush()
        self.queries = Mock()
        event.listen(engine, "before_cursor_execute", self.queries)

    def statements(self) -> str:
        return " ".join(call.args[2].lower() for call in self.queries.call_args_list)

    def collect(self, **fields: Any) -> list[dict[str, Any]]:
        self.session.flush()
        self.queries.reset_mock()
        selection = StoryContextSelection.model_validate(fields)
        result = story_candidates(self.session, "book", selection)
        for item in result:
            self.assertEqual(set(item), {"type", "id", "title", "source", "content", "selected"})
            self.assertIs(item["selected"], True)
            self.assertEqual(item["content"]["id"], item["id"])
            self.assertIn(item["title"], item["source"])
            self.assertIn(f"r{item['content']['revision']}", item["source"])
        self.assertNotRegex(json.dumps(result, ensure_ascii=False), "外书|foreign|保密|hidden")
        return result

    def graph(self) -> None:
        self.session.add_all([
            StoryPlotLine(id="main", novel_id="book", name="主线", description="风暴将至", revision=3, **TIMES),
            StoryPlotLine(id="side", novel_id="book", name="支线", kind="支线", **TIMES),
            StoryPlotLine(id="hidden", novel_id="book", name="保密剧情线", description="保密设定", **TIMES),
            Chapter(id="secret", novel_id="book", title="保密章节", position=0, content="保密正文", **TIMES),
        ])
        self.session.add_all(StoryPlotNode(id=key, novel_id="book", title=title, summary=f"{title}梗概",
                                           kind="转折", status="计划中", level="A", revision=4, **TIMES)
                             for key, title in (("c", "返航"), ("b", "迷航"), ("a", "出海"), ("hidden", "保密节点")))
        self.session.flush()
        self.session.add_all(StoryPlotNodePlotLine(novel_id="book", node_id=node, plot_line_id=line, created_at=STAMP)
                             for node, line in (("a", "main"), ("b", "main"), ("b", "side"), ("c", "side"),
                                                ("b", "hidden"), ("hidden", "hidden")))
        self.session.add_all([
            StoryPlotNodeReference(id="ref", novel_id="book", node_id="a", target_type="chapter", target_id="secret",
                                   relation="关联", evidence="保密引文", **TIMES),
            StoryPlotEdge(id="route", novel_id="book", source="a", target="b", kind="条件", condition="保密文本",
                          condition_json='{"op":"equals","field":"reference.target_id","value":"secret"}',
                          revision=5, **TIMES),
            StoryPlotEdge(id="parallel", novel_id="book", source="a", target="b", kind="平行", **TIMES),
            StoryPlotEdge(id="cross", novel_id="book", source="a", target="c", **TIMES),
            StoryPlotEdge(id="in", novel_id="book", source="hidden", target="a", **TIMES),
            StoryPlotEdge(id="out", novel_id="book", source="b", target="hidden", **TIMES),
        ])

    def events(self) -> None:
        self.session.add_all(StoryEvent(
            id=key, novel_id="book", title=f"事件{key}", description=f"事件说明{key}", world_time="零时",
            narrative_time="回忆", narrative_mode="flashback", author_time="保密笔记", revision=6,
            world_time_order=world, narrative_order=narrative, **TIMES,
        ) for key, world, narrative in (("z", 0, 1), ("a", -3, 3), ("b", 0, None), ("c", None, 0), ("d", None, None)))
        self.session.flush()
        self.session.add(StoryEventReference(novel_id="book", event_id="a", target_type="chapter", target_id="secret",
                                             relation="对应", evidence="保密证据"))

    def test_options_only_read_scoped_metadata_and_independent_bounds(self) -> None:
        self.assertEqual(story_options(self.session, "book"), {
            "plot_lines": [], "ranges": {"world": None, "narrative": None},
        })
        self.session.add_all([
            StoryPlotLine(id="last", novel_id="book", name="北", position=1, kind="支线", revision=5, **TIMES),
            StoryPlotLine(id="first", novel_id="book", name="南", description="保密", **TIMES),
            StoryEvent(id="zero", novel_id="book", title="零点", world_time_order=0, **TIMES),
        ])
        self.session.flush()
        self.queries.reset_mock()
        self.assertEqual(story_options(self.session, "book"), {
            "plot_lines": [{"id": "first", "name": "南", "kind": "主线", "revision": 1},
                           {"id": "last", "name": "北", "kind": "支线", "revision": 5}],
            "ranges": {"world": {"min": 0, "max": 0}, "narrative": None},
        })
        self.assertEqual(self.queries.call_count, 2)
        self.assertNotRegex(self.statements(), "description|author_time|story_events.title|story_plot_nodes")
        self.events()
        self.assertEqual(story_options(self.session, "book")["ranges"], {
            "world": {"min": -3, "max": 0}, "narrative": {"min": 0, "max": 3},
        })

    def test_overview_skips_membership_nodes_edges_and_reference_queries(self) -> None:
        self.graph()
        overview = self.collect(plot_line_ids=["side", "main"], include_plot_graph=False)
        self.assertEqual([row["id"] for row in overview], ["side", "main"])
        self.assertEqual(overview[1]["content"]["description"], "风暴将至")
        self.assertEqual(self.queries.call_count, 1)
        self.assertNotRegex(self.statements(), "story_plot_node|story_plot_edge|story_event|chapter")

    def test_full_book_does_not_opt_in(self) -> None:
        self.graph()
        self.events()
        self.session.flush()
        self.queries.reset_mock()
        for selection in (StoryContextSelection(), FullBookSelection()):
            self.assertEqual(story_candidates(self.session, "book", selection), [])
        self.queries.assert_not_called()

    def test_only_selected_lines_memberships_and_internal_edges(self) -> None:
        self.graph()
        self.events()
        result = self.collect(plot_line_ids=["main"])
        self.assertEqual([item["id"] for item in result], ["main", "a", "b", "parallel", "route"])
        self.assertEqual(result[0]["content"], {
            "id": "main", "name": "主线", "description": "风暴将至", "kind": "主线", "revision": 3,
        })
        self.assertEqual(result[2]["content"], {
            "id": "b", "title": "迷航", "summary": "迷航梗概", "level": "A", "kind": "转折",
            "status": "计划中", "revision": 4, "plot_line_ids": ["main"],
        })
        self.assertEqual(result[-1]["title"], "出海 → 迷航")
        self.assertEqual(result[-1]["content"], {
            "id": "route", "source": "a", "target": "b", "kind": "条件", "revision": 5,
        })
        self.assertNotRegex(self.statements(), "references|condition|chapters|entities|story_events|position_json")
        both = self.collect(plot_line_ids=["side", "main", "side"])
        self.assertEqual([item["id"] for item in both], ["side", "main", "a", "b", "c", "parallel", "route", "cross"])
        self.assertEqual(both[3]["content"]["plot_line_ids"], ["main", "side"])
        self.assertEqual(both, self.collect(plot_line_ids=["side", "main"]))

    def test_time_range_uses_one_numeric_axis_with_inclusive_endpoints(self) -> None:
        self.events()
        for axis, start, end, expected in (
            ("world", -3, 0, ["a", "b", "z"]), ("world", 0, 0, ["b", "z"]),
            ("narrative", 0, 1, ["c", "z"]), ("narrative", 3, 3, ["a"]),
        ):
            with self.subTest(axis=axis, start=start, end=end):
                result = self.collect(time_range={"axis": axis, "start": start, "end": end})
                self.assertEqual([(item["type"], item["id"]) for item in result],
                                 [("story_event", key) for key in expected])
                self.assertEqual(self.queries.call_count, 1)
                self.assertNotRegex(self.statements(),
                                    "references|chapters|entities|story_plot|story_timeline|author_time")
                self.assertEqual(result[0]["content"]["description"], f"事件说明{expected[0]}")
                self.assertEqual(result[0]["content"]["revision"], 6)

    def test_explicit_union_keeps_shared_ids_and_empty_line(self) -> None:
        self.graph()
        self.events()
        self.session.add(StoryPlotLine(id="empty", novel_id="book", name="待规划", **TIMES))
        self.assertEqual([item["id"] for item in self.collect(plot_line_ids=["empty"])], ["empty"])
        result = self.collect(plot_line_ids=["main"], time_range={"axis": "world", "start": -99, "end": -3})
        self.assertEqual([(item["type"], item["id"]) for item in result], [
            ("plot_line", "main"), ("plot_node", "a"), ("plot_node", "b"), ("plot_edge", "parallel"),
            ("plot_edge", "route"), ("story_event", "a"),
        ])

    def test_missing_foreign_or_empty_range_rejects_entire_request(self) -> None:
        self.graph()
        self.events()
        for fields in (
            {"plot_line_ids": ["main", "foreign-line"]}, {"plot_line_ids": ["missing"]},
            {"time_range": {"axis": "world", "start": -99, "end": -99}},
            {"time_range": {"axis": "narrative", "start": 4, "end": 99}, "plot_line_ids": ["main"]},
        ):
            with self.subTest(selection=fields), self.assertRaises(HTTPException) as caught:
                self.collect(**fields)
            self.assertEqual(caught.exception.status_code, 422)
            self.assertNotRegex(caught.exception.detail, "foreign|missing|保密")

    def test_batch_reads_keep_complete_text_and_bounded_bind_counts(self) -> None:
        self.session.add(StoryPlotLine(id="long", novel_id="book", name="长线", **TIMES))
        text = " 🌊\n" * 4000
        identifiers = [f"node-{index:04}" for index in range(1050)]
        self.session.add_all(StoryPlotNode(id=key, novel_id="book", title=key, summary=text if index < 5 else "",
                                           **TIMES) for index, key in enumerate(identifiers))
        self.session.flush()
        self.session.add_all(StoryPlotNodePlotLine(novel_id="book", node_id=key, plot_line_id="long", created_at=STAMP)
                             for key in identifiers)
        self.session.add(StoryPlotEdge(id="edge", novel_id="book", source=identifiers[0],
                                       target=identifiers[-1], **TIMES))
        result = self.collect(plot_line_ids=["long"])
        self.assertEqual(len(result), len(identifiers) + 2)
        self.assertEqual([item["content"]["summary"] for item in result[1:6]], [text] * 5)
        self.assertEqual(result[-1]["id"], "edge")
        self.assertLessEqual(self.queries.call_count, 4)
        self.assertTrue(all(len(call.args[3]) < 100 for call in self.queries.call_args_list))

    def test_invalid_selected_material_does_not_echo_content(self) -> None:
        self.session.add(StoryPlotLine(id="bad", novel_id="book", name="异常", description="保密" * 2001, **TIMES))
        with self.assertRaises(HTTPException) as caught:
            self.collect(plot_line_ids=["bad"])
        self.assertEqual(caught.exception.status_code, 409)
        self.assertNotIn("保密", caught.exception.detail)
