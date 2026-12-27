import json
import unittest
from datetime import date

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from backend.app.models import (
    Base, Chapter, CharacterAppearance, CharacterRelationship, CharacterState, Entity, Foreshadowing,
    Novel, StoryPlotEdge, StoryPlotLine, StoryPlotNode, StoryPlotNodePlotLine, StoryPlotNodeReference,
)
from backend.app.repositories.insight_domains import character_insights, plot_insights


STAMP = "2026-03-01T00:00:00+00:00"
TODAY = date(2026, 5, 1)


class InsightDomainTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        self.addCleanup(self.engine.dispose)
        with self.engine.begin() as connection:
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            Base.metadata.create_all(connection)
        self.session = Session(self.engine)
        self.addCleanup(self.session.close)
        for novel_id in ("book", "other"):
            self.session.add(Novel(
                id=novel_id, title=novel_id, genre="悬疑", cover="moon", target=1000,
                created_at=STAMP, updated_at=STAMP,
            ))
        self.session.flush()

    def chapter(self, chapter_id, position, status="草稿", novel_id="book"):
        self.session.add(Chapter(
            id=chapter_id, novel_id=novel_id, title=chapter_id, position=position,
            status=status, created_at=STAMP, updated_at=STAMP,
        ))

    def character(self, character_id, profile=None, revision=1, novel_id="book", kind="角色"):
        self.session.add(Entity(
            id=character_id, novel_id=novel_id, kind=kind, name=character_id, content="非人物弧光",
            character_profile_json=profile, revision=revision, created_at=STAMP, updated_at=STAMP,
        ))

    def node(self, node_id, kind="冲突", status="进行中", stamp=STAMP, novel_id="book"):
        self.session.add(StoryPlotNode(
            id=node_id, novel_id=novel_id, title=node_id, kind=kind, status=status,
            created_at=STAMP, updated_at=stamp,
        ))

    def line(self, line_id, node_ids, stamp=STAMP, position=0, novel_id="book"):
        self.session.add(StoryPlotLine(
            id=line_id, novel_id=novel_id, name=line_id, kind="支线", position=position,
            created_at=STAMP, updated_at=stamp,
        ))
        self.session.flush()
        for node_id in node_ids:
            self.session.add(StoryPlotNodePlotLine(
                novel_id=novel_id, node_id=node_id, plot_line_id=line_id, created_at=stamp,
            ))

    def test_empty_snapshot(self):
        self.assertEqual(character_insights(self.session, "book", {}), [])
        self.assertEqual(plot_insights(self.session, "book", TODAY, 480), {
            "node_count": 0, "completed_nodes": 0, "branch_points": 0, "branch_edges": 0,
            "turns": [], "lines": [],
            "foreshadowing": {"open": 0, "partial": 0, "resolved": 0, "abandoned": 0, "overdue": 0},
        })

    def test_actual_and_planned_counts_and_distinct_chapter_coverage(self):
        arc = "  从怀疑到信任。\n仍然有所保留。  "
        self.character("hero", json.dumps({"arc": arc}), revision=7)
        self.character("unmarked")
        self.character("place", kind="地点")
        self.character("outsider", novel_id="other")
        self.chapter("start", 0)
        self.chapter("end", 1)
        self.chapter("future", 2)
        self.chapter("foreign", 3, novel_id="other")
        self.session.flush()
        for index, (owner, chapter, appearance_type) in enumerate([
            ("hero", "end", "actual"), ("hero", "start", "actual"), ("hero", "start", "actual"),
            ("hero", None, "actual"), ("hero", "future", "planned"), ("hero", None, "planned"),
            ("hero", "foreign", "actual"), ("hero", "foreign", "planned"),
            ("outsider", "foreign", "actual"), ("place", "start", "actual"),
        ]):
            self.session.add(CharacterAppearance(
                id=str(index), character_id=owner, chapter_id=chapter, story_time="清晨",
                appearance_type=appearance_type, created_at=STAMP, updated_at=STAMP,
            ))
        words = {"end": 70, "start": 50, "future": 400, "foreign": 800}
        self.assertEqual(character_insights(self.session, "book", words), [
            {"id": "hero", "name": "hero", "revision": 7, "appearances": 4, "planned": 2,
             "chapter_ids": ["start", "end"], "covered_words": 120, "relationships": 0,
             "relationship_changes": 0, "state_changes": 0, "arc": arc},
            {"id": "unmarked", "name": "unmarked", "revision": 1, "appearances": 0, "planned": 0,
             "chapter_ids": [], "covered_words": 0, "relationships": 0,
             "relationship_changes": 0, "state_changes": 0, "arc": ""},
        ])

    def test_changes_exclude_initial_revisions_and_require_both_endpoints(self):
        self.character("first", "{invalid")
        self.character("second", "[]")
        self.character("third", '{"arc": 99}')
        self.character("outsider", novel_id="other")
        self.session.flush()
        for owner, revision in [("first", 5), ("second", 1), ("outsider", 9)]:
            self.session.add(CharacterState(id=owner, character_id=owner, revision=revision, updated_at=STAMP))
        for index, (novel_id, left, right, revision) in enumerate([
            ("book", "first", "second", 3), ("book", "third", "first", 4),
            ("book", "second", "third", 1), ("book", "first", "outsider", 8),
            ("other", "second", "first", 9),
        ]):
            self.session.add(CharacterRelationship(
                id=str(index), novel_id=novel_id, left_character_id=left, right_character_id=right,
                relation_type="伙伴", revision=revision, created_at=STAMP, updated_at=STAMP,
            ))
        rows = character_insights(self.session, "book", {})
        self.assertEqual([
            (row["id"], row["relationships"], row["relationship_changes"], row["state_changes"], row["arc"])
            for row in rows
        ], [("first", 2, 5, 4, ""), ("second", 2, 2, 0, ""), ("third", 2, 3, 0, "")])

    def test_distinct_successors_turns_and_shared_nodes(self):
        self.chapter("start", 0)
        self.chapter("end", 1)
        self.chapter("foreign", 0, novel_id="other")
        self.node("fork", "转折", "已完成")
        self.node("left")
        self.node("right", "转折")
        self.node("final", "结局", "已完成")
        self.node("outside", "转折", "已完成", novel_id="other")
        self.line("main", ["fork", "left"])
        self.line("alternate", ["fork", "right"], position=1)
        self.line("excluded", ["outside"], novel_id="other")
        for index, (source, target) in enumerate([
            ("fork", "left"), ("fork", "left"), ("fork", "right"), ("fork", "final"),
            ("left", "right"), ("left", "final"), ("right", "final"), ("right", "final"),
        ]):
            self.session.add(StoryPlotEdge(
                id=str(index), novel_id="book", source=source, target=target,
                created_at=STAMP, updated_at=STAMP,
            ))
        for index, (node_id, target_type, target_id) in enumerate([
            ("fork", "chapter", "end"), ("fork", "chapter", "start"), ("fork", "chapter", "foreign"),
            ("fork", "chapter", "missing"), ("right", "entity", "start"), ("left", "chapter", "end"),
        ]):
            self.session.add(StoryPlotNodeReference(
                id=str(index), novel_id="book", node_id=node_id, target_type=target_type,
                target_id=target_id, relation="关联", created_at=STAMP, updated_at=STAMP,
            ))
        result = plot_insights(self.session, "book", TODAY, 0)
        self.assertEqual((result["node_count"], result["completed_nodes"]), (4, 2))
        self.assertEqual((result["branch_points"], result["branch_edges"]), (2, 5))
        self.assertEqual(result["turns"], [
            {"id": "fork", "title": "fork", "chapter_ids": ["start", "end"]},
            {"id": "right", "title": "right", "chapter_ids": []},
        ])
        self.assertEqual([(line["id"], line["node_count"], line["completed"]) for line in result["lines"]],
                         [("main", 2, 1), ("alternate", 2, 1)])

    def test_stalled_uses_latest_line_or_node_in_local_calendar_days(self):
        boundary = "2026-04-01T15:59:59Z"
        recent = "2026-04-01T16:00:00+00:00"
        self.node("unfinished", stamp=boundary)
        self.node("done", status="已完成", stamp=recent)
        self.node("unknown", stamp="invalid")
        self.line("stale", ["unfinished"], "2026-04-02T01:00:00+10:00")
        self.line("node-edit", ["unfinished", "done"])
        self.line("line-edit", ["unfinished"], recent)
        self.line("complete", ["done"])
        self.line("empty", [])
        self.line("undated", ["unknown"], "")
        lines = {line["id"]: line for line in plot_insights(self.session, "book", TODAY, 480)["lines"]}
        self.assertEqual(lines["stale"], {
            "id": "stale", "name": "stale", "kind": "支线", "node_count": 1, "completed": 0,
            "last_activity": boundary, "idle_days": 30, "stalled": True,
        })
        for line_id in ("node-edit", "line-edit"):
            self.assertEqual(lines[line_id]["last_activity"], recent)
            self.assertEqual(lines[line_id]["idle_days"], 29)
            self.assertFalse(lines[line_id]["stalled"])
        self.assertIsNone(lines["undated"]["last_activity"])
        self.assertIsNone(lines["undated"]["idle_days"])
        self.assertFalse(lines["undated"]["stalled"])
        west = {line["id"]: line for line in plot_insights(self.session, "book", TODAY, -720)["lines"]}
        self.assertTrue(west["node-edit"]["stalled"])
        self.assertFalse(west["complete"]["stalled"])
        self.assertFalse(west["empty"]["stalled"])

    def test_only_unresolved_plans_before_latest_completed_chapter_are_overdue(self):
        self.chapter("early", 0)
        self.chapter("latest", 1)
        self.chapter("later", 2)
        self.chapter("outside", 0, novel_id="other")
        self.chapter("outside-done", 9, "已完成", "other")
        self.session.flush()
        for index, (status, planned) in enumerate([
            ("open", "early"), ("partial", "early"), ("resolved", "early"), ("abandoned", "early"),
            ("open", "latest"), ("partial", "later"), ("open", None), ("open", "outside"),
        ]):
            self.session.add(Foreshadowing(
                id=str(index), novel_id="book", title="线索", status=status,
                planned_resolution_chapter_id=planned, created_at=STAMP, updated_at=STAMP,
            ))
        self.session.add(Foreshadowing(
            id="other", novel_id="other", title="另一作品", planned_resolution_chapter_id="outside",
            created_at=STAMP, updated_at=STAMP,
        ))
        self.assertEqual(plot_insights(self.session, "book", TODAY, 480)["foreshadowing"]["overdue"], 0)
        self.session.get(Chapter, "latest").status = "已完成"
        self.assertEqual(plot_insights(self.session, "book", TODAY, 480)["foreshadowing"], {
            "open": 4, "partial": 2, "resolved": 1, "abandoned": 1, "overdue": 2,
        })

    def test_query_count_is_independent_of_snapshot_size(self):
        statements = []

        @event.listens_for(self.engine, "before_cursor_execute")
        def record_query(connection, cursor, statement, parameters, context, executemany):
            statements.append(statement)

        def measure():
            self.session.flush()
            statements.clear()
            character_insights(self.session, "book", {})
            character_queries = len(statements)
            plot_insights(self.session, "book", TODAY, 480)
            self.assertTrue(all(statement.startswith("SELECT") for statement in statements))
            return character_queries, len(statements) - character_queries

        self.character("first")
        self.node("start", "转折")
        self.line("main", ["start"])
        baseline = measure()
        for index in range(20):
            self.character(f"character-{index}")
            self.node(f"node-{index}", "转折")
            self.line(f"line-{index}", ["start", f"node-{index}"])
        self.assertEqual(measure(), baseline)


if __name__ == "__main__":
    unittest.main()
