import json
import unittest

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.app.models import AgentProfile, AgentProvider, Base, Novel, ProjectType
from backend.app.schemas.workflows import (
    WorkflowDraft, WorkflowEdge, WorkflowNode, WorkflowUpdate, validate_workflow,
)


STAMP = "2026-01-01T00:00:00+00:00"


def node(node_id: str, kind: str = "report", **settings) -> dict:
    return {"id": node_id, "kind": kind, "title": node_id, **settings}


def edge(source: str, target: str, branch: str = "always") -> dict:
    return {"source": source, "target": target, "branch": branch}


def chain(*nodes: dict) -> WorkflowDraft:
    return WorkflowDraft(
        name="逐步处理", nodes=list(nodes),
        edges=[edge(before["id"], after["id"]) for before, after in zip(nodes, nodes[1:])],
    )


class WorkflowContractTests(unittest.TestCase):
    def test_defaults_and_revision_are_separate_from_the_draft(self):
        payload = {"name": "  章节审阅  ", "nodes": [node("done", "end")]}
        draft = WorkflowDraft.model_validate(payload)
        self.assertEqual((draft.name, draft.description, draft.edges), ("章节审阅", "", []))
        self.assertIsNone(draft.nodes[0].profile_id)
        self.assertEqual(WorkflowEdge(source="start", target="done").branch, "always")
        update = WorkflowUpdate(**payload, revision=1)
        self.assertEqual(update.model_dump(exclude={"revision"}), draft.model_dump())
        with self.assertRaises(ValidationError):
            WorkflowUpdate(**payload)
        for revision in (0, -1, True, 1.0, "1"):
            with self.subTest(revision=revision), self.assertRaises(ValidationError):
                WorkflowUpdate(**payload, revision=revision)
        for changes in (
            {"name": "  "}, {"name": "名" * 101}, {"description": "述" * 1001},
            {"nodes": []}, {"revision": 1}, {"novel_id": "other"},
        ):
            with self.subTest(fields=list(changes)), self.assertRaises(ValidationError):
                WorkflowDraft.model_validate(payload | changes)

    def test_node_and_edge_limits_types_and_unknown_fields(self):
        valid = node("A_3-" + "a" * 60, "agent", title="题" * 100, profile_id="writer",
                     prompt="文" * 4000, x=8000, y=0.5, retries=3, timeout_seconds=900)
        WorkflowNode.model_validate(valid)
        for changes in (
            {"id": "1task"}, {"id": "x "}, {"id": "A" * 65}, {"id": "中文"},
            {"kind": "script"}, {"title": "  "}, {"title": "文" * 101},
            {"x": -1}, {"y": 8000.1}, {"x": True}, {"y": "2"},
            {"x": float("nan")}, {"y": float("inf")}, {"keyword": "字" * 201},
            {"prompt": "文" * 4001}, {"retries": -1}, {"retries": 4}, {"retries": True},
            {"timeout_seconds": 4}, {"timeout_seconds": 901}, {"timeout_seconds": 5.0},
            {"expression": "output != ''"},
        ):
            with self.subTest(fields=list(changes)), self.assertRaises(ValidationError):
                WorkflowNode.model_validate(valid | changes)
        for changes in ({"source": "#"}, {"target": ""}, {"branch": "maybe"}, {"when": "true"}):
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                WorkflowEdge.model_validate(edge("first", "last") | changes)

    def test_node_settings_depend_on_kind(self):
        for invalid in (
            node("job", "agent", prompt="审阅"), node("job", "agent", profile_id="writer", prompt="  "),
            node("job", "agent", profile_id="  ", prompt="检查"),
            node("find", "search", keyword="雾"), node("find", "search", profile_id="reader", keyword="  "),
            node("find", "knowledge", keyword="雾"), node("find", "knowledge", profile_id="reader"),
            node("find", "search", keyword="雾", profile_id="reader", retries=1),
            node("review", "approval", profile_id="writer"), node("done", "end", retries=1),
            node("check", "condition"), node("check", "condition", condition="contains"),
            node("check", "condition", condition="not_contains", keyword="  "),
            node("check", "condition", condition="output != ''"),
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValidationError):
                WorkflowNode.model_validate(invalid)
        for condition in ("contains", "not_contains"):
            tested = WorkflowNode(**node("check", "condition", condition=condition, keyword=".*[0]"))
            self.assertEqual(tested.keyword, ".*[0]")


class WorkflowValidationTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite:///:memory:")
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine, tables=[
            ProjectType.__table__, Novel.__table__, AgentProvider.__table__, AgentProfile.__table__,
        ])
        self.session = Session(engine)
        self.addCleanup(self.session.close)
        for novel_id in ("book", "other"):
            self.session.add(Novel(
                id=novel_id, title="测试作品", genre="奇幻", cover="moon", target=100,
                created_at=STAMP, updated_at=STAMP,
            ))
        self.session.flush()

    def profile(self, profile_id, novel_id=None, capabilities=(), enabled=True):
        profile = AgentProfile(
            id=profile_id, novel_id=novel_id, name="测试档案", role="writer", system_prompt="检查设定",
            enabled=enabled, capabilities_json=json.dumps(capabilities), created_at=STAMP, updated_at=STAMP,
        )
        self.session.add(profile)
        self.session.flush()
        return profile

    def assert_rejected(self, draft, status=422, novel_id="book"):
        with self.assertRaises(HTTPException) as caught:
            validate_workflow(self.session, novel_id, draft)
        self.assertEqual(caught.exception.status_code, status)

    def test_multiple_roots_branches_and_least_privilege_agent(self):
        self.profile("chapters", "book", ["read_chapters"])
        self.profile("world", capabilities=["read_world"])
        self.profile("writer", "book")
        draft = WorkflowUpdate(name="分支审阅", revision=2, nodes=[
            node("done", "end"), node("check", "condition", condition="nonempty"),
            node("join", "merge"), node("split", "parallel"), node("start", "approval"),
            node("text", "search", profile_id="chapters", keyword="雾港"),
            node("setting", "knowledge", profile_id="world", keyword="雾港"),
            node("write", "agent", profile_id="writer", prompt="核对", retries=1, timeout_seconds=5),
            node("report"),
        ], edges=[
            edge("check", "done", "no"), edge("check", "report", "yes"), edge("report", "done"),
            edge("join", "check"), edge("write", "join"), edge("start", "join"),
            edge("setting", "write"), edge("text", "write"), edge("split", "setting"), edge("split", "text"),
        ])
        order = validate_workflow(self.session, "book", draft)
        self.assertEqual(order, ["split", "start", "text", "setting", "write", "join", "check", "report", "done"])
        self.assertEqual(validate_workflow(self.session, "book", draft), order)

    def test_graph_size_boundaries(self):
        nodes = [node(f"n{index}") for index in range(49)] + [node("n49", "end")]
        edges = [edge(f"n{start}", f"n{start + step}") for step in range(1, 5) for start in range(50 - step)]
        draft = WorkflowDraft(name="名" * 100, description="述" * 1000, nodes=nodes, edges=edges[:150])
        self.assertEqual(validate_workflow(self.session, "book", draft), [item["id"] for item in nodes])
        with self.assertRaises(ValidationError):
            WorkflowDraft(name="超限", nodes=nodes + [node("extra")], edges=edges[:150])
        with self.assertRaises(ValidationError):
            WorkflowDraft(name="超限", nodes=nodes, edges=edges[:151])

    def test_invalid_endpoints_cycles_and_degrees(self):
        first, second, done = node("first"), node("second"), node("done", "end")
        finish = edge("first", "done")
        cycle = [edge("first", "second"), edge("second", "first")]
        for nodes, edges in (
            ([first], []), ([done, node("other", "end")], []), ([first, first, done], [finish]),
            ([first, done], [edge("missing", "first"), finish]), ([first, done], [edge("first", "missing")]),
            ([first, done], [finish, finish]), ([first, done], [edge("first", "first"), finish]),
            ([first, second, done], [finish]), ([first, done], [finish, edge("done", "first")]),
            ([first, second, done], cycle), ([first, second, done], cycle + [finish]),
            ([first, done], [edge("first", "done", "yes")]), ([node("first", "parallel"), done], [finish]),
            ([first, node("second", "merge"), done], [edge("first", "second"), edge("second", "done")]),
        ):
            with self.subTest(nodes=nodes, edges=edges):
                self.assert_rejected(WorkflowDraft(name="无效图", nodes=nodes, edges=edges))

    def test_condition_requires_input_and_exactly_two_distinct_branches(self):
        nodes = [node("check", "condition", condition="contains", keyword="雾"), node("show"), node("done", "end")]
        yes, no = edge("check", "show", "yes"), edge("check", "done", "no")
        finish = edge("show", "done")
        self.assert_rejected(WorkflowDraft(name="缺少上游", nodes=nodes, edges=[yes, no, finish]))
        for branches in (
            [yes], [yes, edge("check", "done", "yes")], [yes, edge("check", "show", "no")],
            [yes, edge("check", "done")], [yes, no, edge("check", "extra", "no")],
        ):
            with self.subTest(branches=branches):
                self.assert_rejected(WorkflowDraft(
                    name="错误分支", nodes=[node("input"), *nodes, node("extra")],
                    edges=[edge("input", "check"), *branches, finish, edge("extra", "done")],
                ))

    def test_novel_must_exist_even_without_profiles(self):
        draft = chain(node("approval", "approval"), node("end", "end"))
        self.assertEqual(validate_workflow(self.session, "book", draft), ["approval", "end"])
        self.assert_rejected(draft, 404, "missing")

    def test_foreign_disabled_and_missing_profiles_are_unavailable_for_all_kinds(self):
        capabilities = ["read_chapters", "read_world"]
        self.profile("foreign", "other", capabilities)
        self.profile("disabled", None, capabilities, enabled=False)
        for kind in ("agent", "search", "knowledge"):
            for profile_id in ("foreign", "disabled", "missing"):
                with self.subTest(kind=kind, profile=profile_id):
                    task = node("job", kind, profile_id=profile_id, prompt="分析", keyword="雾")
                    self.assert_rejected(chain(task, node("done", "end")))

    def test_read_grants_are_specific_to_each_node_and_rechecked(self):
        reader = self.profile("reader", capabilities=["read_chapters", "read_world"])
        search = node("text", "search", profile_id="reader", keyword="雾")
        knowledge = node("places", "knowledge", profile_id="reader", keyword="港")
        draft = chain(search, knowledge, node("done", "end"))
        self.assertEqual(validate_workflow(self.session, "book", draft), ["text", "places", "done"])
        for raw in ('["read_world"]', '["read_chapters"]', '[]'):
            with self.subTest(raw=raw):
                reader.capabilities_json = raw
                self.session.flush()
                self.assert_rejected(draft, 403)

    def test_profiles_cannot_pool_their_read_grants(self):
        self.profile("chapters", capabilities=["read_chapters"])
        self.profile("world", "book", ["read_world"])
        draft = chain(
            node("text", "search", profile_id="world", keyword="雾"),
            node("setting", "knowledge", profile_id="chapters", keyword="港"),
            node("done", "end"),
        )
        self.assert_rejected(draft, 403)

    def test_malformed_or_partial_grant_names_do_not_authorize_search(self):
        reader = self.profile("reader")
        draft = chain(node("text", "search", profile_id="reader", keyword="雾"), node("done", "end"))
        for raw in ('"read_chapters"', '{"read_chapters":true}', '["read_chapters_extra"]', 'null', 'bad'):
            with self.subTest(raw=raw):
                reader.capabilities_json = raw
                self.session.flush()
                self.assert_rejected(draft, 403)
