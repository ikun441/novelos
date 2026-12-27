import json
import unittest

from fastapi import HTTPException
from sqlalchemy import create_engine, event, update
from sqlalchemy.orm import Session

from backend.app.models import (
    Base, Chapter, CharacterDomainVersion, CharacterKnowledge, CharacterRelationship, CharacterState,
    Entity, Novel, StoryPlotEdge, StoryPlotLine, StoryPlotNode, StoryPlotNodePlotLine, StoryPlotNodeReference,
)
from backend.app.models.volumes import ChapterVolume, VolumeChapter
from backend.app.services.agent_capabilities import AGENT_CAPABILITY_CODES, capabilities_for_context
from backend.app.services.report_sources import report_materials, report_targets


STAMP = "2026-01-01T00:00:00+00:00"
TIMES = {"created_at": STAMP, "updated_at": STAMP}
ALL = set(AGENT_CAPABILITY_CODES)
TEXT = "  潮水\r\n" + "🌊旧航线" * 18000 + "\n最后一行  "


def encoded(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def links(*targets):
    return encoded([{"target_type": kind, "target_id": identifier, "relation": "参照", "evidence": evidence}
                    for kind, identifier, evidence in targets])


class ReportSourceTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite:///:memory:")
        self.addCleanup(engine.dispose)
        with engine.begin() as connection:
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            Base.metadata.create_all(connection)
        self.session = Session(engine)
        self.addCleanup(self.session.close)
        self.session.add_all([
            Novel(id=identifier, title="作品标题保密", description="作品简介保密", genre="幻想", cover="moon",
                  target=1000, structure_revision=8, **TIMES)
            for identifier in ("book", "foreign")
        ])
        self.session.flush()
        self.queries = []
        event.listen(engine, "before_cursor_execute", self.capture)

    def capture(self, connection, cursor, statement, parameters, context, executemany):
        self.queries.append(statement.lower())

    def chapter(self, identifier, position, text, owner="book"):
        self.session.add(Chapter(id=identifier, novel_id=owner, title=f"章节{identifier}", content=text,
                                 position=position, revision=position + 1, **TIMES))

    def entity(self, identifier, kind="角色", owner="book", **values):
        self.session.add(Entity(id=identifier, novel_id=owner, name=f"名称{identifier}", kind=kind,
                                revision=6, **({"content": f"正文{identifier}"} | values), **TIMES))

    def directory(self):
        self.chapter("last", 4, TEXT)
        self.chapter("unassigned", 2, "未入卷内容")
        self.chapter("first", 1, "首章")
        self.chapter("foreign-chapter", 0, "外书正文", "foreign")
        self.session.add_all([
            ChapterVolume(id="empty", novel_id="book", title="空卷", position=1),
            ChapterVolume(id="voyage", novel_id="book", title="出航", summary="  本卷摘要\n", position=0),
            ChapterVolume(id="foreign-volume", novel_id="foreign", title="外书卷名", position=0),
        ])
        self.session.flush()
        self.session.add_all([
            VolumeChapter(chapter_id="last", volume_id="voyage", novel_id="book"),
            VolumeChapter(chapter_id="first", volume_id="voyage", novel_id="book"),
            VolumeChapter(chapter_id="foreign-chapter", volume_id="foreign-volume", novel_id="foreign"),
        ])
        self.session.flush()
        self.queries.clear()

    def collect(self, scope, target=None, grants=ALL):
        result = report_materials(self.session, "book", scope, target, grants)
        self.assertEqual(set(result), {"sources", "materials", "title"})
        self.assertTrue(result["sources"])
        self.assertEqual(len(result["sources"]), len(result["materials"]))
        for source, material in zip(result["sources"], result["materials"], strict=True):
            self.assertEqual(set(source), {"type", "id", "title", "revision"})
            self.assertEqual(set(material), {"type", "id", "title", "content"})
            self.assertEqual({key: source[key] for key in ("type", "id", "title")},
                             {key: material[key] for key in ("type", "id", "title")})
            self.assertTrue(source["revision"] is None or type(source["revision"]) is int)
        serialized = encoded(result)
        for marker in ("foreign", "外书", "作品标题保密", "作品简介保密"):
            self.assertNotIn(marker, serialized)
        return result

    def reject(self, code, scope, target=None, grants=ALL, novel_id="book"):
        with self.assertRaises(HTTPException) as caught:
            report_materials(self.session, novel_id, scope, target, grants)
        self.assertEqual(caught.exception.status_code, code)
        self.assertNotIn("foreign", caught.exception.detail)
        self.assertNotIn("保密", caught.exception.detail)

    def test_targets_project_metadata_only_in_directory_order(self):
        self.directory()
        self.entity("hero")
        self.entity("foreign-hero", owner="foreign")
        self.entity("island", "地点")
        self.session.flush()
        self.queries.clear()
        targets = report_targets(self.session, "book")
        self.assertEqual([(item["scope"], item["target_id"]) for item in targets], [
            ("book", None), ("volume", "voyage"), ("volume", "empty"), ("chapter", "first"),
            ("chapter", "unassigned"), ("chapter", "last"), ("character", "hero"), ("plot", None), ("world", None),
        ])
        for item in targets:
            self.assertEqual(set(item), {"scope", "target_id", "title"})
            self.assertTrue(item["title"])
        self.assertNotIn("保密", encoded(targets))
        self.assertNotIn("foreign", encoded(targets))
        self.assertLessEqual(len(self.queries), 4)
        for column in (".content", ".summary", ".notes", "_json", "novels.title"):
            self.assertNotIn(column, " ".join(self.queries))
        with self.assertRaises(HTTPException) as caught:
            report_targets(self.session, "missing")
        self.assertEqual(caught.exception.status_code, 404)

    def test_book_volume_and_chapter_use_complete_text_and_exact_membership(self):
        self.directory()
        book = self.collect("book")
        self.assertEqual([item["id"] for item in book["materials"]], ["first", "unassigned", "last"])
        self.assertEqual({item["type"] for item in book["sources"]}, {"chapter"})
        self.assertNotIn("本卷摘要", encoded(book))
        self.assertNotIn("entities", " ".join(self.queries))
        self.queries.clear()
        volume = self.collect("volume", "voyage", {"read_chapters"})
        self.assertEqual(volume["title"], "出航")
        self.assertEqual([item["id"] for item in volume["materials"]], ["voyage", "first", "last"])
        self.assertEqual([item["content"] for item in volume["materials"]], ["  本卷摘要\n", "首章", TEXT])
        self.assertEqual([item["revision"] for item in volume["sources"]], [8, 2, 5])
        self.assertLessEqual(len(self.queries), 3)
        chapter = self.collect("chapter", "last", {"read_chapters"})
        self.assertEqual(chapter["title"], "章节last")
        self.assertEqual(chapter["materials"], [book["materials"][-1]])
        self.assertEqual(chapter["sources"], [volume["sources"][-1]])
        self.assertEqual(book, self.collect("book"))
        self.reject(422, "volume", "empty")

    def test_denied_or_malformed_requests_do_not_query_materials(self):
        for scope, target, required in (
            ("book", None, "read_chapters"), ("volume", "volume", "read_chapters"),
            ("chapter", "chapter", "read_chapters"), ("character", "hero", "read_characters"),
            ("plot", None, "read_story_graph"), ("world", None, "read_world"),
        ):
            with self.subTest(scope=scope):
                self.reject(403, scope, target, ALL - {required})
                self.reject(403, scope, target, required)
                self.reject(422, scope, None if target else "unexpected")
        self.reject(422, "character", "  ")
        self.reject(422, "unknown")
        self.assertEqual(self.queries, [])

    def test_nonexistent_wrong_kind_and_foreign_targets_are_indistinguishable(self):
        self.directory()
        self.entity("foreign-hero", owner="foreign")
        self.entity("island", "地点")
        self.reject(404, "book", novel_id="missing")
        self.reject(404, "character", "island")
        for scope, target in (
            ("volume", "foreign-volume"), ("chapter", "foreign-chapter"), ("character", "foreign-hero"),
        ):
            self.reject(404, scope, target)
            self.reject(404, scope, "missing")

    def test_empty_scopes_and_blank_manuscripts(self):
        for scope in ("book", "plot", "world"):
            self.reject(422, scope)
        self.chapter("blank", 0, " \t\r\n\u3000")
        self.entity("hero")
        self.reject(422, "chapter", "blank")
        self.reject(422, "book")
        self.reject(422, "world")

    def cast(self):
        self.directory()
        self.entity("hero", content="私密正文", notes="私密备注", tags_json='["领航员"]',
                    character_profile_json='{"secret":"私密档案"}', jung_json='{"notes":"私密荣格"}',
                    bazi_json='{"notes":"私密生辰"}',
                    ocean_json='{"openness":{"evidence":"私密人格","chapter_id":"foreign-chapter"}}',
                    relationships_json=links(("entity", "peer", "旧友证据"), ("entity", "foreign-hero", "外书关系"),
                                             ("chapter", "first", "本章关系"), ("entity", "island", "地点关系")))
        self.entity("peer", content="同伴私密正文")
        self.entity("island", "地点")
        self.entity("foreign-hero", owner="foreign")
        self.entity("foreign-place", "地点", "foreign")
        self.session.flush()
        self.session.add(CharacterState(
            id="state", character_id="hero", mental_state="私密心理", revision=15,
            trigger_chapter_id="foreign-chapter", location_entity_id="foreign-place",
            variables_json='[{"key":"trust","label":"私密变量","value":"5"}]', updated_at=STAMP,
        ))
        for index in range(15):
            self.session.add(CharacterDomainVersion(
                id=f"change-{index}", character_id="hero", record_type="state", record_id="state", revision=index + 1,
                snapshot_json=encoded({
                    "id": "state", "character_id": "hero", "mental_state": f"私密历史{index}",
                    "relationships": "不应读取历史关系", "location_entity_id": "foreign-place",
                    "variables": [{"key": "trust", "label": "私密历史变量", "value": str(index)}],
                }),
                reason="私密变动", created_at=STAMP,
            ))
        for index in range(25):
            self.session.add(CharacterKnowledge(
                id=f"fact-{index}", character_id="hero", title=f"认知{index}", awareness="known", revision=3,
                target_type="entity", target_id="foreign-place", source_chapter_id="foreign-chapter", **TIMES,
            ))
        for identifier, peer, owner in (("bond", "peer", "book"), ("foreign-bond", "foreign-hero", "book"),
                                        ("foreign-owner", "peer", "foreign")):
            self.session.add(CharacterRelationship(
                id=identifier, novel_id=owner, left_character_id=peer, right_character_id="hero",
                relation_type="盟友", change_reason="相识经过", event_entity_id="foreign-place", revision=4, **TIMES,
            ))
        self.session.flush()
        self.queries.clear()

    def test_basic_character_access_omits_sensitive_columns_and_unbounded_knowledge_is_retained(self):
        self.cast()
        grants = {"read_characters"}
        report = self.collect("character", "hero", grants)
        self.assertEqual(report["title"], "名称hero")
        self.assertEqual(capabilities_for_context(report["materials"]), grants)
        self.assertEqual(len(report["sources"]), 26)
        self.assertEqual(report["sources"][0], {"type": "entity", "id": "hero", "title": "名称hero", "revision": 6})
        self.assertIn("领航员", encoded(report))
        for field in ("私密", "相识经过", "旧友证据", "名称peer", "relationships", "current_state"):
            self.assertNotIn(field, encoded(report))
        sql = " ".join(self.queries)
        for column in ("entities.content", "entities.notes", "character_profile_json", "jung_json", "bazi_json",
                       "ocean_json", "relationships_json", "character_relationships", "character_states",
                       "character_domain_versions", "chapters.", "character_knowledge.target_id",
                       "character_knowledge.source_chapter_id"):
            self.assertNotIn(column, sql)
        self.assertLessEqual(len(self.queries), 3)

    def test_evidence_and_materials_follow_database_updates_despite_cached_objects(self):
        self.cast()
        node = StoryPlotNode(id="node", novel_id="book", title="旧线索", revision=1, **TIMES)
        self.session.add(node)
        self.session.flush()
        fact = self.session.get(CharacterKnowledge, "fact-0")
        bond = self.session.get(CharacterRelationship, "bond")
        for record, values in (
            (node, {"revision": 2, "title": "新线索", "summary": "新剧情"}),
            (fact, {"revision": 7, "title": "新认知", "description": "新事实"}),
            (bond, {"revision": 9, "change_reason": "新关系原因"}),
        ):
            table = record.__table__
            self.session.execute(update(table).where(table.c.id == record.id).values(**values))
        plot = self.collect("plot")
        self.assertEqual(plot["sources"][0], {"type": "plot_node", "id": "node", "title": "新线索", "revision": 2})
        self.assertEqual(plot["materials"][0]["content"]["summary"], "新剧情")
        character = self.collect("character", "hero")
        revisions = {source["id"]: source["revision"] for source in character["sources"]}
        self.assertEqual((revisions["fact-0"], revisions["bond"]), (7, 9))
        for marker in ("新认知", "新事实", "新关系原因"):
            self.assertIn(marker, encoded(character["materials"]))

    def test_psychology_and_relationship_grants_are_independent_and_scoped(self):
        self.cast()
        psychology = {"read_characters", "read_character_psychology"}
        result = self.collect("character", "hero", psychology)
        self.assertEqual(capabilities_for_context(result["materials"]), psychology)
        for field in (
            "私密正文", "私密备注", "私密档案", "私密心理", "私密变量", "私密生辰", "私密人格",
            "私密荣格", "私密历史14", "私密历史变量",
        ):
            self.assertIn(field, encoded(result))
        self.assertEqual(len(result["sources"]), 42)
        self.assertNotIn("关系", encoded(result))
        self.assertNotIn("同伴", encoded(result))
        relationships = {"read_characters", "read_relationships"}
        related = self.collect("character", "hero", relationships)
        self.assertEqual(capabilities_for_context(related["materials"]), relationships)
        for field in ("旧友证据", "名称peer", "相识经过"):
            self.assertIn(field, encoded(related))
        for field in ("私密", "本章关系", "地点关系"):
            self.assertNotIn(field, encoded(related))
        self.assertEqual(related["sources"][-1]["id"], "bond")
        self.assertEqual(related["sources"][-1]["revision"], 4)
        self.queries.clear()
        complete = self.collect("character", "hero")
        self.assertLessEqual(len(self.queries), 9)
        self.assertNotIn("同伴私密正文", encoded(complete))
        self.assertNotIn("不应读取历史关系", encoded(complete))
        self.assertIn("地点关系", encoded(complete))
        self.assertIn("本章关系", encoded(complete))
        self.assertEqual(complete, self.collect("character", "hero"))

    def test_character_references_require_their_own_grants_without_fetching_referenced_text(self):
        self.cast()
        state = self.session.get(CharacterState, "state")
        state.location_entity_id = "island"
        state.trigger_chapter_id = "first"
        fact = self.session.get(CharacterKnowledge, "fact-0")
        fact.source_chapter_id = "first"
        fact.target_id = "peer"
        bond = self.session.get(CharacterRelationship, "bond")
        bond.event_entity_id = "island"
        self.session.flush()
        self.queries.clear()
        psychology = {"read_characters", "read_character_psychology"}
        private = self.collect("character", "hero", psychology)
        for field in ("location_entity_id", "trigger_chapter_id", "target_id", "source_chapter_id"):
            self.assertNotIn(field, encoded(private))
            self.assertNotIn(field, " ".join(self.queries))
        self.queries.clear()
        complete = self.collect("character", "hero")
        records = {item["id"]: item["content"] for item in complete["materials"]}
        self.assertEqual(records["state"]["current_state"]["location_entity_id"], "island")
        self.assertEqual(records["state"]["current_state"]["trigger_chapter_id"], "first")
        self.assertEqual(records["fact-0"]["knowledge_boundary"][0]["target_id"], "peer")
        self.assertEqual(records["fact-0"]["knowledge_boundary"][0]["source_chapter_id"], "first")
        self.assertEqual(records["bond"]["relationships"][0]["event_entity_id"], "island")
        self.assertNotIn("chapters.content", " ".join(self.queries))
        for marker in ("正文island", "首章", "同伴私密"):
            self.assertNotIn(marker, encoded(complete))

    def test_world_excludes_characters_and_filters_nested_relations(self):
        self.directory()
        self.entity("hero", content="人物隐私")
        self.entity("foreign-rule", "世界规则", "foreign")
        self.entity("rule", "世界规则", rule_json=encoded({
            "conditions": ["潮涨"], "related_rule_ids": ["hero", "foreign-rule", "tide"],
            "first_chapter_id": "foreign-chapter",
        }), character_profile_json='{"secret":"人物隐私"}', relationships_json=links(
            ("entity", "hero", "人物隐私"), ("entity", "tide", "关联潮汐"), ("entity", "foreign-rule", "外书关系"),
            ("chapter", "first", "章节关系"), ("chapter", "foreign-chapter", "外书引文"),
        ))
        self.entity("tide", "世界规则")
        self.session.flush()
        self.queries.clear()
        basic = self.collect("world", grants={"read_world"})
        self.assertEqual([source["id"] for source in basic["sources"]], ["rule", "tide"])
        self.assertIn("潮涨", encoded(basic))
        for key in ("hero", "人物隐私", "relationships", "related_rule_ids", "关联潮汐", "章节关系"):
            self.assertNotIn(key, encoded(basic))
        for column in ("character_profile_json", "relationships_json", "chapters."):
            self.assertNotIn(column, " ".join(self.queries))
        related = self.collect("world", grants={"read_world", "read_relationships"})
        self.assertNotIn("章节关系", encoded(related))
        self.assertIn("关联潮汐", encoded(related))
        complete = self.collect("world")
        self.assertEqual(complete["materials"][0]["content"]["rule"]["related_rule_ids"], ["tide"])
        self.assertIn("章节关系", encoded(complete))
        for marker in ("hero", "人物隐私", "首章", "未入卷内容"):
            self.assertNotIn(marker, encoded(complete))

    def test_plot_uses_batched_graph_only_with_membership_and_conditions(self):
        self.entity("hero")
        self.session.add_all([
            StoryPlotLine(id="line", novel_id="book", name="潮汐线", description="潮水退去", revision=4, **TIMES),
            StoryPlotLine(id="foreign-line", novel_id="foreign", name="外书线", **TIMES),
            StoryPlotNode(id="foreign-node", novel_id="foreign", title="外书节点", **TIMES),
        ])
        for index in reversed(range(100)):
            self.session.add(StoryPlotNode(id=f"node-{index:03}", novel_id="book", title=f"线索{index}",
                                           summary=f"起因{index}", revision=3, **TIMES))
        self.session.flush()
        expression = {"op": "equals", "field": "node.status", "value": "已完成"}
        self.session.add_all([
            StoryPlotNodePlotLine(novel_id="book", node_id="node-000", plot_line_id="line", created_at=STAMP),
            StoryPlotEdge(id="edge", novel_id="book", source="node-000", target="node-099", kind="条件",
                          condition="潮汐已退", condition_json=encoded(expression), revision=7, **TIMES),
            StoryPlotNodeReference(id="ref", novel_id="book", node_id="node-000", target_type="entity",
                                   target_id="hero", relation="出现", evidence="保密引文", **TIMES),
        ])
        self.session.flush()
        self.queries.clear()
        plot = self.collect("plot", grants={"read_story_graph"})
        self.assertLessEqual(len(self.queries), 5)
        self.assertEqual(len(plot["sources"]), 102)
        self.assertEqual([item["type"] for item in plot["sources"]],
                         ["plot_line"] + ["plot_node"] * 100 + ["plot_edge"])
        self.assertEqual(plot["materials"][1]["content"]["plot_line_ids"], ["line"])
        self.assertEqual(plot["materials"][-1]["content"]["condition_expression"], expression)
        self.assertEqual(plot["sources"][-1]["revision"], 7)
        for marker in ("hero", "保密引文"):
            self.assertNotIn(marker, encoded(plot))
        for table in ("entities", "chapters", "story_plot_node_references"):
            self.assertNotIn(table, " ".join(self.queries))
        self.assertEqual(plot, self.collect("plot"))

    def test_nested_plot_predicates_never_forward_target_ids_or_nonfinite_numbers(self):
        for node_id in ("start", "finish"):
            self.session.add(StoryPlotNode(id=node_id, novel_id="book", title=node_id, **TIMES))
        self.session.flush()
        public = {"op": "equals", "field": "node.kind", "value": "开端"}
        private = {"op": "equals", "field": "reference.target_id", "value": "foreign-hero"}
        edge = StoryPlotEdge(
            id="edge", novel_id="book", source="start", target="finish", kind="条件",
            condition_json=encoded({"op": "all", "items": [public, {"op": "not", "item": private}]}), **TIMES,
        )
        self.session.add(edge)
        plot = self.collect("plot", grants={"read_story_graph"})
        predicates = plot["materials"][-1]["content"]["condition_expression"]["items"]
        self.assertEqual(predicates[0], public)
        self.assertNotIn("value", predicates[1]["item"])
        edge.condition_json = '{"op":"equals","field":"node.status","value":1e999}'
        self.reject(409, "plot")

    def test_mismatched_character_state_history_is_not_accepted(self):
        self.cast()
        version = self.session.get(CharacterDomainVersion, "change-0")
        version.snapshot_json = encoded({"character_id": "foreign-hero", "mental_state": "外书保密心理"})
        self.collect("character", "hero", {"read_characters"})
        self.reject(409, "character", "hero", {"read_characters", "read_character_psychology"})

    def test_private_json_is_neither_parsed_without_grants_nor_echoed_on_failure(self):
        self.entity("hero", character_profile_json="保密资料无效", relationships_json="保密关系无效")
        self.collect("character", "hero", {"read_characters"})
        for grant in ("read_character_psychology", "read_relationships"):
            self.reject(409, "character", "hero", {"read_characters", grant})
