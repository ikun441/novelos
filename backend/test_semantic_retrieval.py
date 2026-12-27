import json
import math
import unittest
from collections.abc import Iterator
from dataclasses import replace
from typing import Any
from unittest.mock import Mock

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from backend.app.models import Base, ResearchDocument
from backend.app.services.research_search import install_research_index
from backend.app.services.semantic_retrieval import (
    Candidate, EmbeddingProvider, HybridRetriever, InMemoryVectorIndex, Reranker, ScoredCandidate, VectorIndex,
)


OFFICIAL = Candidate("book", "entity", "city", 1, "official")
PENDING = Candidate("book", "research_document", "draft", 2, "pending")
EXTERNAL = Candidate("book", "research_document", "source", 1, "external")
ALL = (OFFICIAL, PENDING, EXTERNAL)


def interrupted_results() -> Iterator[ScoredCandidate]:
    yield ScoredCandidate(PENDING, 1.0)
    raise RuntimeError("private provider details")


class HybridRetrieverTests(unittest.TestCase):
    def setUp(self) -> None:
        self.provider = Mock(spec=EmbeddingProvider)
        self.provider.embed.return_value = (3.0, 4.0)
        self.index = Mock(spec=VectorIndex)
        self.reranker = Mock(spec=Reranker)

    def test_missing_components_never_invoke_partial_configuration(self) -> None:
        for retriever in (HybridRetriever(), HybridRetriever(self.provider), HybridRetriever(vector_index=self.index)):
            result = retriever.search("book", "古城", authorized=[OFFICIAL], literal_candidates=ALL)
            self.assertEqual(result.semantic_status, "not_configured")
            self.assertEqual(result.rerank_status, "not_configured")
            self.assertEqual(result.literal_engine, "literal")
            self.assertEqual([hit.candidate for hit in result.matches], [OFFICIAL])
            self.assertEqual(result.matches[0].sources, ("literal",))
            self.assertIsNone(result.matches[0].vector_score)
        self.provider.embed.assert_not_called()
        self.index.search.assert_not_called()

    def test_empty_scope_or_blank_query_skips_all_plugins(self) -> None:
        retriever = HybridRetriever(self.provider, self.index, self.reranker)
        literal = Mock(side_effect=AssertionError("no authorized candidates"))
        for result in (
            retriever.search("book", "古城", authorized=[], literal_candidates=iter(literal, None)),
            retriever.search("other", "古城", authorized=ALL, literal_candidates=ALL),
            retriever.search("book", "古城", authorized=ALL, literal_candidates=ALL, categories=[]),
            retriever.search("book", "古城", authorized=[PENDING], categories=["official"]),
        ):
            self.assertEqual(result.matches, ())
            self.assertEqual((result.semantic_status, result.rerank_status), ("skipped", "skipped"))
        result = retriever.search("book", "  ", authorized=ALL, literal_candidates=[PENDING])
        self.assertEqual(result.matches[0].candidate, PENDING)
        self.assertEqual((result.semantic_status, result.rerank_status), ("skipped", "skipped"))
        literal.assert_not_called()
        self.provider.embed.assert_not_called()
        self.index.search.assert_not_called()
        self.reranker.rerank.assert_not_called()

    def test_invalid_scope_and_limit_are_rejected_before_embedding(self) -> None:
        retriever = HybridRetriever(self.provider, self.index)
        for novel_id, limit in (("", 1), (" book", 10), ("book", 0), ("book", 101), ("book", True)):
            with self.assertRaises(ValueError):
                retriever.search(novel_id, "古城", authorized=ALL, limit=limit)
        self.provider.embed.assert_not_called()

    def test_scope_rejects_conflicts_and_research_cannot_be_official(self) -> None:
        promoted = replace(EXTERNAL, category="official")
        same_id = replace(OFFICIAL, source_type="chapter")
        authorized = [OFFICIAL, OFFICIAL, same_id, PENDING, replace(PENDING, revision=1), promoted,
                      replace(OFFICIAL, novel_id="other"), replace(OFFICIAL, source_id=" ")]
        self.index.search.return_value = [ScoredCandidate(item, 1) for item in authorized]
        result = HybridRetriever(self.provider, self.index).search(
            "book", "古城", authorized=authorized, literal_candidates=authorized, categories=["official", "pending"],
        )
        self.assertEqual({hit.candidate for hit in result.matches}, {OFFICIAL, same_id})
        self.assertEqual(self.index.search.call_args.kwargs["authorized"], frozenset([OFFICIAL, same_id]))
        conflict = replace(EXTERNAL, category="pending")
        result = HybridRetriever().search("book", "古城", authorized=[EXTERNAL, conflict],
                                          literal_candidates=[EXTERNAL], categories=["external"])
        self.assertEqual(result.matches, ())

    def test_injected_results_cannot_expand_scope_or_inflate_ranks(self) -> None:
        rejected = [replace(OFFICIAL, novel_id="other"), replace(OFFICIAL, source_id="hidden"),
                    replace(OFFICIAL, source_type="chapter"), replace(OFFICIAL, category="pending"),
                    replace(OFFICIAL, revision=True), replace(PENDING, revision=1), EXTERNAL]
        invalid_scores: tuple[Any, ...] = (math.nan, math.inf, -math.inf, -1, 0, 1.01, True, "0.9", None)
        self.index.search.return_value = [
            None, *[ScoredCandidate(item, 1.0) for item in rejected],
            *[ScoredCandidate(OFFICIAL, score) for score in invalid_scores],
            ScoredCandidate(PENDING, 0.2), ScoredCandidate(PENDING, 0.8), ScoredCandidate(PENDING, 0.3),
        ]
        result = HybridRetriever(self.provider, self.index).search(
            "book", "原始 查询", authorized=ALL, literal_candidates=[*rejected, OFFICIAL, OFFICIAL, PENDING],
            categories=["official", "pending"],
        )
        self.provider.embed.assert_called_once_with("原始 查询")
        self.index.search.assert_called_once_with(
            "book", (0.6, 0.8), authorized=frozenset([OFFICIAL, PENDING]), limit=60,
        )
        self.assertEqual(result.semantic_status, "ok")
        combined, literal = result.matches
        self.assertEqual((combined.candidate, combined.vector_score), (PENDING, 0.8))
        self.assertEqual(combined.sources, ("literal", "vector"))
        self.assertAlmostEqual(combined.score, 1 / 62 + 1 / 61)
        self.assertEqual((literal.candidate, literal.score, literal.sources), (OFFICIAL, 1 / 61, ("literal",)))

    def test_local_cosine_rrf_and_limit_after_fusion(self) -> None:
        self.provider.embed.return_value = [5.0, 0.0]
        index = InMemoryVectorIndex({OFFICIAL: (-1, 0), PENDING: (3, 4), EXTERNAL: (2, 0),
                                     replace(PENDING, revision=1): (1, 0), replace(EXTERNAL, novel_id="other"): (1, 0)})
        retriever = HybridRetriever(self.provider, index)
        result = retriever.search("book", "城池", authorized=ALL, literal_candidates=[OFFICIAL, PENDING])
        combined, literal, semantic = result.matches
        self.assertEqual((combined.candidate, combined.vector_score), (PENDING, 0.6))
        self.assertAlmostEqual(combined.score, 2 / 62)
        self.assertEqual((literal.candidate, literal.score), (OFFICIAL, 1 / 61))
        self.assertEqual((semantic.candidate, semantic.sources, semantic.vector_score), (EXTERNAL, ("vector",), 1.0))
        self.assertEqual(semantic.score, literal.score)
        top = retriever.search("book", "城池", authorized=ALL, literal_candidates=[OFFICIAL, PENDING], limit=1)
        self.assertEqual(top.matches, (combined,))

    def test_empty_vector_hits_are_not_semantic_recall(self) -> None:
        index = InMemoryVectorIndex({OFFICIAL: (4, -3), PENDING: (-3, -4), replace(EXTERNAL, revision=2): (3, 4)})
        result = HybridRetriever(self.provider, index).search("book", "古城", authorized=ALL)
        self.assertEqual(result.matches, ())
        self.assertEqual(result.semantic_status, "no_matches")

    def test_standalone_index_scopes_revisions_and_breaks_ties_stably(self) -> None:
        foreign = replace(OFFICIAL, novel_id="other")
        previous = replace(PENDING, revision=1)
        hidden = replace(OFFICIAL, source_id="hidden")
        index = InMemoryVectorIndex({item: (1, 0) for item in (*ALL, previous, foreign, hidden)})
        scope = frozenset([*ALL, previous, foreign])
        hits = index.search("book", (1, 0), authorized=scope, limit=10)
        self.assertEqual(hits, [ScoredCandidate(OFFICIAL, 1), ScoredCandidate(EXTERNAL, 1)])
        self.assertEqual(index.search("book", (1, 0), authorized=scope, limit=1), hits[:1])
        with self.assertRaises(ValueError):
            index.search("book", (1, 0), authorized=scope, limit=-1)

    def test_bad_embeddings_and_dimension_mismatch_fall_back(self) -> None:
        retriever = HybridRetriever(self.provider, InMemoryVectorIndex({OFFICIAL: [1, 0]}))
        for vector in ([], [0, 0], [math.inf, 1], [1, math.nan], [True, 0], ["1", 0], [1, 2, 3]):
            with self.subTest(vector=vector):
                self.provider.embed.return_value = vector
                result = retriever.search("book", "古城", authorized=ALL, literal_candidates=[OFFICIAL])
                self.assertEqual(result.semantic_status, "failed")
                self.assertEqual(result.matches[0].sources, ("literal",))
        with self.assertRaises(ValueError):
            InMemoryVectorIndex({OFFICIAL: [0, 0]})

    def test_rerank_can_only_reorder_fused_matches_and_preserves_rrf(self) -> None:
        self.index.search.return_value = [ScoredCandidate(PENDING, 0.8)]
        self.reranker.rerank.return_value = [
            ScoredCandidate(EXTERNAL, 1), ScoredCandidate(replace(PENDING, revision=1), 1),
            ScoredCandidate(OFFICIAL, math.nan), ScoredCandidate(OFFICIAL, 1.5),
            ScoredCandidate(OFFICIAL, 0.0), ScoredCandidate(PENDING, 0.9), ScoredCandidate(PENDING, 0.1),
        ]
        result = HybridRetriever(self.provider, self.index, self.reranker).search(
            "book", "旧日", authorized=ALL, literal_candidates=[OFFICIAL], limit=1,
        )
        query, matches = self.reranker.rerank.call_args.args
        self.assertEqual(query, "旧日")
        self.assertEqual([hit.candidate for hit in matches], [OFFICIAL, PENDING])
        self.assertEqual(result.rerank_status, "ok")
        self.assertEqual(result.matches, (replace(matches[1], rerank_score=0.9),))
        self.reranker.rerank.return_value = [ScoredCandidate(EXTERNAL, 1)]
        result = HybridRetriever(reranker=self.reranker).search(
            "book", "旧日", authorized=ALL, literal_candidates=[OFFICIAL, PENDING],
        )
        self.assertEqual(result.rerank_status, "no_matches")
        self.assertEqual([hit.candidate for hit in result.matches], [OFFICIAL, PENDING])

    def test_failed_stages_discard_partial_results_and_private_errors(self) -> None:
        self.index.search.return_value = interrupted_results()
        self.reranker.rerank.return_value = interrupted_results()
        retriever = HybridRetriever(self.provider, self.index, self.reranker)
        result = retriever.search("book", "城池", authorized=ALL, literal_candidates=[OFFICIAL, PENDING])
        self.assertEqual((result.semantic_status, result.rerank_status), ("failed", "failed"))
        self.assertEqual(result.matches, HybridRetriever().search(
            "book", "城池", authorized=ALL, literal_candidates=[OFFICIAL, PENDING],
        ).matches)
        self.assertNotIn("private provider details", repr(result))
        self.provider.embed.side_effect = RuntimeError("private provider details")
        result = retriever.search("book", "城池", authorized=ALL)
        self.assertEqual((result.semantic_status, result.rerank_status), ("failed", "skipped"))
        self.assertEqual(self.index.search.call_count, 1)


class ResearchRetrievalTests(unittest.TestCase):
    def setUp(self) -> None:
        engine = create_engine("sqlite:///:memory:")
        self.addCleanup(engine.dispose)
        with engine.begin() as connection:
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            connection.exec_driver_sql("CREATE TABLE novels(id TEXT PRIMARY KEY)")
            connection.exec_driver_sql("INSERT INTO novels VALUES ('book'), ('other')")
            Base.metadata.tables["research_documents"].create(connection)
        self.session = Session(engine)
        self.addCleanup(self.session.close)
        self.provider = Mock(spec=EmbeddingProvider)
        self.provider.embed.return_value = (1.0, 0.0)

    def document(self, item: Candidate, content: str, *tags: str) -> ResearchDocument:
        document = ResearchDocument(
            id=item.source_id, novel_id=item.novel_id, revision=item.revision, status=item.category,
            title="资料", source="", category="official", format="note", content=content,
            tags_json=json.dumps(tags, ensure_ascii=False), created_at="2026-01-01", updated_at="2026-01-01",
        )
        self.session.add(document)
        self.session.flush()
        return document

    def test_fts5_real_hybrid_recall_ignores_session_hook_and_preserves_transaction(self) -> None:
        self.document(PENDING, "远古城池正文")
        self.document(EXTERNAL, "古代堡垒正文")
        self.document(replace(PENDING, source_id="hidden"), "远古城池正文")
        if not install_research_index(self.session.connection()):
            self.skipTest("SQLite FTS5 trigram is unavailable")
        hook = Mock(side_effect=AssertionError("must not reuse the injected search hook"))
        self.session.info["research_retriever"] = hook
        retriever = HybridRetriever(self.provider, InMemoryVectorIndex({EXTERNAL: (3, 0)}))
        result = retriever.search_research(self.session, "book", "远古城", authorized=ALL)
        self.assertEqual((result.literal_engine, result.semantic_status), ("fts5", "ok"))
        self.assertEqual([(hit.candidate, hit.sources) for hit in result.matches],
                         [(PENDING, ("literal",)), (EXTERNAL, ("vector",))])
        self.provider.embed.assert_called_once_with("远古城")
        self.assertNotIn("正文", repr(result))
        hook.assert_not_called()
        self.assertIs(self.session.info["research_retriever"], hook)
        self.session.rollback()
        self.assertEqual(self.session.scalar(select(func.count()).select_from(ResearchDocument)), 0)

    def test_substring_tags_empty_query_and_status_not_topic(self) -> None:
        self.document(EXTERNAL, "第一份资料", '文"献\\原稿')
        self.document(PENDING, "第二份资料").updated_at = "2026-01-02"
        for query, expected in [('文"献\\原稿', [EXTERNAL]), ('"', [EXTERNAL]), ("[", []), ("份资料", [PENDING, EXTERNAL])]:
            with self.subTest(query=query):
                result = HybridRetriever().search_research(self.session, "book", query, authorized=ALL)
                self.assertEqual((result.literal_engine, result.semantic_status), ("substring", "not_configured"))
                self.assertEqual([hit.candidate for hit in result.matches], expected)
        retriever = HybridRetriever(self.provider, InMemoryVectorIndex({EXTERNAL: [1, 0]}))
        result = retriever.search_research(self.session, "book", "", authorized=ALL, categories=["pending"])
        self.assertEqual((result.literal_engine, result.semantic_status), ("all", "skipped"))
        self.assertEqual([hit.candidate for hit in result.matches], [PENDING])
        result = retriever.search_research(self.session, "book", "资料", authorized=ALL, categories=["official"])
        self.assertEqual((result.literal_engine, result.matches), ("skipped", ()))
        self.provider.embed.assert_not_called()

    def test_rechecks_database_before_disclosing_any_ids_to_index(self) -> None:
        stale = replace(EXTERNAL, source_id="old")
        removed = replace(EXTERNAL, source_id="removed")
        foreign = replace(EXTERNAL, source_id="foreign", novel_id="other")
        hidden = replace(EXTERNAL, source_id="hidden")
        self.document(EXTERNAL, "古城")
        self.document(foreign, "古城")
        self.document(hidden, "古城")
        outdated = self.document(stale, "古城")
        changed = self.document(PENDING, "古城")
        deleted = self.document(removed, "古城")
        outdated.revision += 1
        changed.status = "external"
        self.session.delete(deleted)
        authorized = [*ALL, stale, removed, foreign, replace(foreign, novel_id="book")]
        index = Mock(spec=VectorIndex)
        index.search.return_value = [ScoredCandidate(item, 1) for item in [*authorized, hidden]]
        retriever = HybridRetriever(self.provider, index)
        result = retriever.search_research(self.session, "book", "古城", authorized=authorized)
        self.assertEqual(index.search.call_args.kwargs["authorized"], frozenset([EXTERNAL]))
        self.assertEqual([(hit.candidate, hit.sources) for hit in result.matches], [(EXTERNAL, ("literal", "vector"))])
        result = retriever.search_research(self.session, "book", "古城", authorized=[stale, removed, PENDING])
        self.assertEqual((result.semantic_status, result.matches), ("skipped", ()))
        self.provider.embed.assert_called_once_with("古城")


if __name__ == "__main__":
    unittest.main()
