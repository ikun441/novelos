import json
import unittest
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, update
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from backend.app.api.knowledge import knowledge_router
from backend.app.models import Base, DecisionRecord, Entity, Novel, ResearchDocument
from backend.app.services.knowledge_index import install_knowledge_index
from backend.app.services.research_search import install_research_index
from backend.app.services.semantic_retrieval import (
    Candidate, EmbeddingProvider, HybridRetriever, InMemoryVectorIndex, Match, Reranker, RetrievalResult,
    ScoredCandidate, VectorIndex,
)


STAMP = "2026-01-01T00:00:00Z"
TIMES = {"created_at": STAMP, "updated_at": STAMP}
URL = "/api/novels/book/knowledge/search"


def entity(identifier: str, status: str = "已确认", **fields: Any) -> Entity:
    values = dict(id=identifier, novel_id="book", name="港口", kind="地点", content="城中港口", status=status,
                  revision=3, **TIMES)
    return Entity(**(values | fields))


def research(identifier: str, status: str = "external", **fields: Any) -> ResearchDocument:
    values = dict(id=identifier, novel_id="book", title="海图", status=status, source="航海日志", category="official",
                  tags_json="[]", format="note", content="古代海图", revision=2, **TIMES)
    return ResearchDocument(**(values | fields))


def decision(identifier: str, status: str = "accepted", **fields: Any) -> DecisionRecord:
    values = dict(id=identifier, novel_id="book", title="渡口决策", status=status, origin="author", revision=1,
                  original_status="accepted" if status == "superseded" else status, original_content="旧稿独有",
                  suggested_content="未采用建议", reason="提议原因", author_decision="保留渡船", **TIMES)
    return DecisionRecord(**(values | fields))


class KnowledgeSearchTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine(
            "sqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False},
        )
        self.addCleanup(self.engine.dispose)
        with self.engine.begin() as connection:
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            for table in ("project_types", "novels", "entities", "decision_records", "research_documents"):
                Base.metadata.tables[table].create(connection)
        self.insert(*(Novel(id=identifier, title="本书", genre="历史", cover="moon", target=100, **TIMES)
                      for identifier in ("book", "other")))
        self.hook = Mock(side_effect=AssertionError("must not delegate literal queries"))
        self.addCleanup(self.hook.assert_not_called)
        self.provider = Mock(spec=EmbeddingProvider)
        self.provider.embed.return_value = (1.0, 0.0)
        self.client = self.make_client()

    @contextmanager
    def work(self) -> Iterator[SimpleNamespace]:
        with Session(self.engine, info={"research_retriever": self.hook}) as session:
            def get(novel_id: str) -> Novel:
                novel = session.get(Novel, novel_id)
                if novel is None:
                    raise HTTPException(404, "作品不存在")
                return novel

            yield SimpleNamespace(session=session, novels=SimpleNamespace(get=get))

    def make_client(self, retriever: HybridRetriever | None = None) -> TestClient:
        app = FastAPI()
        app.include_router(knowledge_router(self.work, retriever))
        client = TestClient(app)
        self.addCleanup(client.close)
        return client

    def insert(self, *records: Base) -> None:
        with Session(self.engine) as session:
            session.add_all(records)
            session.commit()

    def install(self) -> None:
        with self.engine.begin() as connection:
            if not install_knowledge_index(connection) or not install_research_index(connection):
                self.skipTest("SQLite FTS5 trigram is unavailable")

    def page(self, **params: Any) -> dict[str, Any]:
        response = self.client.get(URL, params=params)
        self.assertEqual(response.status_code, 200, response.text)
        page: dict[str, Any] = response.json()
        self.assertEqual(page["novel_id"], "book")
        self.assertEqual(page["query"], params.get("q", "").strip())
        self.assertLessEqual(len(page["items"]), params.get("limit", 20))
        return page

    def test_browse_uses_current_novel_and_status_not_topic_or_shared_id(self) -> None:
        self.insert(
            entity("same"), entity("draft", "草稿"), entity("unsorted", "待整理"), entity("check", "待确认"),
            entity("archived", "已归档"), entity("unknown", "未定义"), entity("foreign", novel_id="other"),
            research("same"), research("pending", "pending"), research("foreign", novel_id="other"),
            decision("same"), decision("revised", "revised"), decision("denied", "rejected"),
            decision("old", "superseded", superseded_by_id="revised"), decision("foreign", novel_id="other"),
        )
        expected = {
            "official": {("entity", "same"), ("decision", "same"), ("decision", "revised")},
            "pending": {("entity", "draft"), ("entity", "unsorted"), ("entity", "check"), ("research", "pending")},
            "external": {("research", "same")},
        }
        page = self.page()
        self.assertEqual(set(page), {"novel_id", "query", "mode", "semantic_available", "engine", "total", "items"})
        self.assertEqual((page["mode"], page["engine"], page["semantic_available"], page["total"]),
                         ("literal", "all", False, 8))
        self.assertEqual({(item["type"], item["id"]) for item in page["items"]}, set().union(*expected.values()))
        for category, keys in expected.items():
            page = self.page(category=category)
            self.assertEqual(page["total"], len(keys))
            self.assertEqual({(item["type"], item["id"]) for item in page["items"]}, keys)
            for item in page["items"]:
                self.assertEqual(set(item), {
                    "id", "type", "title", "category", "status", "revision", "excerpt", "score",
                })
                self.assertEqual(item["category"], category)
                self.assertIsNone(item["score"])

    def assert_decisions(self, engine: str) -> None:
        for query in ("旧稿独有", "未采用建议", "提议原因", "已拒绝决定", "已替代决定", "其他作品决定", "原始证据"):
            with self.subTest(query=query, engine=engine):
                page = self.page(q=query)
                self.assertEqual((page["engine"], page["total"], page["items"]), (engine, 0, []))
        for query in ("渡口决策", "保留渡船"):
            page = self.page(q=query, category="official")
            self.assertEqual((page["engine"], page["total"]), (engine, 2))
            self.assertEqual({item["status"] for item in page["items"]}, {"accepted", "revised"})
            self.assertTrue(all(item["excerpt"] == "保留渡船" for item in page["items"]))

    def test_only_decision_title_and_author_choice_can_match_or_appear(self) -> None:
        self.insert(
            decision("adopted", evidence_json='["原始证据"]'), decision("revision", "revised", origin="proposal"),
            decision("denied", "rejected", author_decision="已拒绝决定"),
            decision("old", "superseded", author_decision="已替代决定"),
            decision("foreign", novel_id="other", author_decision="其他作品决定"),
        )
        self.assert_decisions("substring")
        self.install()
        self.assert_decisions("fts5")

    def assert_fields(self, engine: str) -> None:
        for query, identifier in (("天文馆", "site"), ("观星场所", "site"), ("北方海岸", "site"), ("保留旧址", "site"),
                                  ("正式名称", "site"), ("星图旧版", "paper"), ("外来文献", "paper"),
                                  ("观测记载", "paper"), ("航海笔记", "paper")):
            with self.subTest(query=query, engine=engine):
                page = self.page(q="  " + query + "  ")
                self.assertEqual((page["engine"], page["total"]), (engine, 1))
                item = page["items"][0]
                self.assertEqual(item["id"], identifier)
                self.assertIn(query, item["title"] + item["excerpt"])
        for query in ('标"签\\字', 'OR +%_'):
            page = self.page(q=query)
            self.assertEqual((page["engine"], page["total"]), (engine, 2))
            self.assertTrue(all(query in item["excerpt"] for item in page["items"]))
        for query in ("[", "]", ",", "观星", '"'):
            page = self.page(q=query)
            self.assertEqual(page["engine"], "substring")
            self.assertEqual(page["total"], {"观星": 1, '"': 2}.get(query, 0))

    def test_real_indexes_and_substring_share_literal_metadata_and_tag_semantics(self) -> None:
        tags = json.dumps(['标"签\\字', "OR +%_"], ensure_ascii=False)
        self.insert(
            entity("site", "待确认", name="天文馆", kind="观星场所", content="正式名称", scope="北方海岸",
                   notes="保留旧址", tags_json=tags),
            research("paper", title="星图旧版", source="外来文献", category="观测记载", content="航海笔记", tags_json=tags),
            entity("other", novel_id="other", content="天文馆", tags_json=tags),
            research("private", novel_id="other", content="观测记载", tags_json=tags),
        )
        self.assert_fields("substring")
        self.install()
        self.assert_fields("fts5")

    def test_excerpt_preserves_unicode_match_and_never_returns_long_or_private_fields(self) -> None:
        query = "🌙" * 120
        body = "🌅" * 220 + query + "海" * 180 + "不应泄漏的结尾"
        self.insert(entity("site", content=body, jung_json='{"secret":"未公开档案"}'),
                    research("paper", content=body), decision("choice", author_decision=body))
        page = self.page(q=query)
        self.assertEqual(page["total"], 3)
        for item in page["items"]:
            self.assertEqual(item["excerpt"], "🌅" * 30 + query + "海" * 30)
        self.assertNotIn("不应泄漏的结尾", str(page))
        self.assertEqual(self.page(q="未公开档案")["total"], 0)
        self.assertTrue(all(len(item["excerpt"]) <= 180 for item in self.page()["items"]))

    def test_literal_paginates_entire_union_without_semantic_cutoff(self) -> None:
        self.insert(*(entity(f"item-{number:03}", name="检索示例") for number in range(120)),
                    research("recent", title="检索示例", updated_at="2026-02-02T00:00:00Z"),
                    decision("choice", title="检索示例"), entity("hidden", "已归档", name="检索示例"))
        for query in ("", "检索示例"):
            pages = [self.page(q=query, offset=offset) for offset in range(0, 140, 20)]
            self.assertTrue(all(page["total"] == 122 for page in pages))
            self.assertEqual([item["id"] for page in pages for item in page["items"]],
                             ["recent", "choice", *(f"item-{number:03}" for number in range(120))])
            self.assertEqual(self.page(q=query, offset=2**53 - 1)["items"], [])

    def test_invalid_requests_and_unknown_novel(self) -> None:
        for params in ({"q": "🌙" * 121}, {"q": "越\x00界"}, {"category": "unknown"}, {"mode": "vector"},
                       {"limit": 0}, {"limit": 101}, {"offset": -1}, {"offset": 2**53}, {"offset": "0.5"}):
            with self.subTest(params=params):
                self.assertEqual(self.client.get(URL, params=params).status_code, 422)
        self.assertEqual(self.client.get(URL.replace("book", "unknown")).status_code, 404)
        self.assertEqual(self.client.post(URL).status_code, 405)

    def test_empty_queries_literal_requests_and_missing_components_never_embed(self) -> None:
        self.insert(entity("site"))
        for mode in ("hybrid", "semantic"):
            page = self.page(q="港口", mode=mode)
            self.assertEqual((page["mode"], page["engine"], page["semantic_available"]),
                             ("literal", "substring", False))
        self.client = self.make_client(HybridRetriever(self.provider))
        self.assertFalse(self.page(q="港口", mode="semantic")["semantic_available"])
        self.client = self.make_client(HybridRetriever(self.provider, InMemoryVectorIndex({})))
        for mode in ("literal", "hybrid", "semantic"):
            page = self.page(q="  ", mode=mode)
            self.assertEqual((page["mode"], page["engine"], page["semantic_available"]), ("literal", "all", True))
        self.assertEqual(self.page(q="港口")["mode"], "literal")
        self.assertEqual(self.page(q="港口", category="external", mode="semantic")["items"], [])
        self.provider.embed.assert_not_called()

    def test_vector_only_and_rrf_hybrid_keep_distinct_sources_scores_and_modes(self) -> None:
        self.insert(entity("same", content="古代港口"), research("same", content="渡船档案"),
                    decision("choice", author_decision="古代航线"))
        location = Candidate("book", "entity", "same", 3, "official")
        paper = Candidate("book", "research_document", "same", 2, "external")
        index = InMemoryVectorIndex({location: (3, 4), paper: (1, 0)})
        self.client = self.make_client(HybridRetriever(self.provider, index))
        page = self.page(q=" 古代 ", mode="semantic")
        self.assertEqual((page["mode"], page["engine"], page["semantic_available"]), ("semantic", "semantic", True))
        self.assertEqual([(item["type"], item["score"]) for item in page["items"]],
                         [("research", 1.0), ("entity", 0.6)])
        self.provider.embed.assert_called_once_with("古代")
        page = self.page(q="古代", mode="hybrid")
        self.assertEqual((page["mode"], page["engine"], page["total"]), ("hybrid", "hybrid", 3))
        self.assertEqual([item["type"] for item in page["items"]], ["entity", "decision", "research"])
        self.assertAlmostEqual(page["items"][0]["score"], 2 / 62)
        self.client = self.make_client(HybridRetriever(self.provider, InMemoryVectorIndex({})))
        page = self.page(q="古代", mode="semantic")
        self.assertEqual((page["mode"], page["total"]), ("semantic", 0))

    def test_scope_precedes_vector_lookup_and_filters_leaked_or_stale_results(self) -> None:
        self.insert(entity("visible"), entity("draft", "草稿"), entity("gone", "已归档"),
                    entity("foreign", novel_id="other"), decision("denied", "rejected"),
                    decision("old", "superseded"), decision("current", "revised"), research("paper"))
        allowed = Candidate("book", "entity", "visible", 3, "official")
        choice = Candidate("book", "decision", "current", 1, "official")
        illegal = [replace(allowed, novel_id="other"), replace(allowed, revision=2),
                   replace(allowed, category="pending"), replace(allowed, source_id="foreign"),
                   replace(allowed, source_id="gone"),
                   replace(choice, source_id="denied"), replace(choice, source_id="old"),
                   Candidate("book", "research_document", "paper", 2, "external")]
        index = Mock(spec=VectorIndex)
        index.search.return_value = [*[ScoredCandidate(item, 1) for item in illegal], ScoredCandidate(allowed, 0.6),
                                     ScoredCandidate(allowed, 0.3), ScoredCandidate(choice, float("nan"))]
        self.client = self.make_client(HybridRetriever(self.provider, index))
        page = self.page(q="不存在", category="official", mode="semantic")
        self.assertEqual(index.search.call_args.kwargs["authorized"], frozenset([allowed, choice]))
        self.assertEqual((page["total"], page["items"][0]["id"], page["items"][0]["score"]), (1, "visible", 0.6))
        page = self.page(q="不存在", category="pending", mode="semantic")
        self.assertEqual(index.search.call_args.kwargs["authorized"], frozenset([
            Candidate("book", "entity", "draft", 3, "pending"),
        ]))
        self.assertEqual(page["total"], 0)

    def test_read_only_search_rechecks_changed_statuses_even_with_old_index_entries(self) -> None:
        self.install()
        self.insert(entity("site", name="北方海峡"), research("paper", title="北方海峡"),
                    decision("choice", author_decision="北方海峡"))
        index = InMemoryVectorIndex({
            Candidate("book", "entity", "site", 3, "official"): (1, 0),
            Candidate("book", "decision", "choice", 1, "official"): (1, 0),
            Candidate("book", "research_document", "paper", 2, "external"): (1, 0),
        })
        self.client = self.make_client(HybridRetriever(self.provider, index))
        self.assertEqual(self.page(q="北方海峡", mode="semantic")["total"], 3)
        with self.engine.begin() as connection:
            connection.execute(update(Entity).values(status="已归档"))
            connection.execute(update(DecisionRecord).values(status="superseded"))
            connection.execute(update(ResearchDocument).values(status="pending", revision=3))
            connection.exec_driver_sql("PRAGMA query_only=ON")
        page = self.page(q="北方海峡")
        self.assertEqual((page["engine"], page["total"]), ("fts5", 1))
        self.assertEqual((page["items"][0]["category"], page["items"][0]["revision"]), ("pending", 3))
        self.assertEqual(self.page(q="北方海峡", mode="semantic")["total"], 0)
        self.assertEqual(self.page(q="北方海峡", mode="hybrid")["total"], 1)

    def test_final_authorization_and_scores_do_not_trust_retriever_output(self) -> None:
        self.insert(decision("choice"), decision("hidden", "rejected"))
        choice = Candidate("book", "decision", "choice", 1, "official")
        retriever = Mock(spec=HybridRetriever)
        retriever.search.return_value = RetrievalResult((
            Match(replace(choice, revision=True), 1, ("vector",), 1),
            Match(replace(choice, source_id="hidden"), 1, ("vector",), 1),
            Match(replace(choice, novel_id="other"), 1, ("vector",), 1),
            Match(choice, 1, ("literal",)), Match(choice, 1, ("vector",), float("inf")),
            Match(choice, 1, ("vector",), 0.4), Match(choice, 1, ("vector",), 0.3),
        ), "literal", "ok", "not_configured")
        self.client = self.make_client(retriever)
        page = self.page(q="渡口", mode="semantic")
        self.assertEqual((page["total"], page["items"][0]["score"]), (1, 0.4))
        retriever.search.return_value = None
        self.assertEqual(self.page(q="渡口", mode="semantic")["mode"], "literal")

    def test_top_100_is_applied_after_ranking_not_to_authorization(self) -> None:
        self.insert(*(entity(f"site-{number:03}") for number in range(130)))
        index = Mock(spec=VectorIndex)
        index.search.return_value = [ScoredCandidate(Candidate("book", "entity", f"site-{number:03}", 3, "official"),
                                                     (number + 1) / 130) for number in range(130)]
        self.client = self.make_client(HybridRetriever(self.provider, index))
        for mode in ("hybrid", "semantic"):
            page = self.page(mode=mode, q="渡船", offset=80)
            self.assertEqual(len(index.search.call_args.kwargs["authorized"]), 130)
            self.assertEqual((page["total"], len(page["items"]), page["items"][-1]["id"]), (100, 20, "site-030"))
            self.assertEqual(self.page(mode=mode, q="渡船", offset=100)["items"], [])

    def test_stage_failures_return_real_literal_page_without_plugin_details(self) -> None:
        self.insert(*(entity(f"site-{number:03}") for number in range(105)))
        local = self.page(q="港口", offset=100)
        self.assertEqual((local["total"], len(local["items"])), (105, 5))
        failure = RuntimeError("private plugin error")
        provider = Mock(spec=EmbeddingProvider)
        provider.embed.side_effect = failure
        index = Mock(spec=VectorIndex)
        index.search.side_effect = failure
        reranker = Mock(spec=Reranker)
        reranker.rerank.side_effect = failure
        vectors = InMemoryVectorIndex({Candidate("book", "entity", "site-001", 3, "official"): (1, 0)})
        for retriever in (HybridRetriever(provider, vectors), HybridRetriever(self.provider, index),
                          HybridRetriever(self.provider, vectors, reranker)):
            self.client = self.make_client(retriever)
            for mode in ("hybrid", "semantic"):
                self.assertEqual(self.page(q="港口", mode=mode, offset=100), local)


if __name__ == "__main__":
    unittest.main()
