"""Permission-scoped rank fusion over source references, never document bodies."""
import json
import math
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Literal, Protocol, cast, get_args

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.models import ResearchDocument
from backend.app.services.research_search import research_matches


Category = Literal["official", "pending", "external"]
SourceType = Literal["entity", "chapter", "plot_node", "plot_line", "decision", "research_document"]
LiteralEngine = Literal["literal", "fts5", "substring", "all", "skipped"]
StageStatus = Literal["not_configured", "skipped", "ok", "no_matches", "failed"]
Vector = tuple[float, ...]
_CATEGORIES = get_args(Category)
_SOURCE_TYPES = get_args(SourceType)
_RRF_K = 60
_MIN_WINDOW = 60


@dataclass(frozen=True, slots=True, order=True)
class Candidate:
    novel_id: str
    source_type: SourceType
    source_id: str
    revision: int
    category: Category


@dataclass(frozen=True, slots=True)
class ScoredCandidate:
    """Provider score in [0, 1], higher is better; zero similarity is not a vector hit."""

    candidate: Candidate
    score: float


@dataclass(frozen=True, slots=True)
class Match:
    """Score is reciprocal rank fusion, independent of optional rerank ordering."""

    candidate: Candidate
    score: float
    sources: tuple[Literal["literal", "vector"], ...]
    vector_score: float | None = None
    rerank_score: float | None = None


@dataclass(frozen=True, slots=True)
class RetrievalResult:
    matches: tuple[Match, ...]
    literal_engine: LiteralEngine
    semantic_status: StageStatus
    rerank_status: StageStatus


class EmbeddingProvider(Protocol):
    def embed(self, query: str) -> Sequence[float]: ...


class VectorIndex(Protocol):
    def search(self, novel_id: str, vector: Vector, *, authorized: frozenset[Candidate],
               limit: int) -> Iterable[ScoredCandidate]: ...


class Reranker(Protocol):
    def rerank(self, query: str, matches: tuple[Match, ...]) -> Iterable[ScoredCandidate]: ...


def _identifier(value: str) -> bool:
    return type(value) is str and 0 < len(value) <= 120 and value == value.strip() and "\x00" not in value


def _valid(item: Candidate) -> bool:
    return (type(item) is Candidate and _identifier(item.novel_id) and _identifier(item.source_id)
            and type(item.revision) is int and 1 <= item.revision <= 2**53 - 1
            and type(item.source_type) is str and item.source_type in _SOURCE_TYPES
            and type(item.category) is str and item.category in _CATEGORIES
            and not (item.source_type == "research_document" and item.category == "official"))


def _scope(novel_id: str, authorized: Iterable[Candidate], categories: Collection[Category],
           limit: int) -> frozenset[Candidate]:
    if not _identifier(novel_id) or type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Invalid novel ID or retrieval limit")
    allowed = frozenset(categories)
    records: dict[tuple[str, str], Candidate | None] = {}
    for item in authorized:
        if not _valid(item) or item.novel_id != novel_id:
            continue
        key = (item.source_type, item.source_id)
        if records.setdefault(key, item) != item:
            records[key] = None
    return frozenset(item for item in records.values() if item is not None and item.category in allowed)


def _unit_vector(values: Sequence[float]) -> Vector:
    vector = tuple(values)
    if not vector or any(type(value) not in (int, float) for value in vector):
        raise ValueError("Expected numeric vector components")
    norm = math.hypot(*vector)
    if not norm or not math.isfinite(norm):
        raise ValueError("Expected a finite nonzero vector")
    return tuple(value / norm for value in vector)


class InMemoryVectorIndex:
    def __init__(self, vectors: Mapping[Candidate, Sequence[float]]) -> None:
        self._vectors = {item: _unit_vector(values) for item, values in vectors.items() if _valid(item)}

    def search(self, novel_id: str, vector: Vector, *, authorized: frozenset[Candidate],
               limit: int) -> list[ScoredCandidate]:
        scope = _scope(novel_id, authorized, _CATEGORIES, limit)
        query = _unit_vector(vector)
        hits = []
        for item in scope:
            stored = self._vectors.get(item)
            if stored is None:
                continue
            similarity = math.fsum(left * right for left, right in zip(query, stored, strict=True))
            if similarity > 0:
                hits.append(ScoredCandidate(item, min(similarity, 1.0)))
        return sorted(hits, key=lambda hit: (-hit.score, hit.candidate))[:limit]


def _scores(hits: Iterable[ScoredCandidate], allowed: frozenset[Candidate]) -> dict[Candidate, float]:
    scores: dict[Candidate, float] = {}
    for hit in hits:
        if type(hit) is not ScoredCandidate or not _valid(hit.candidate) or hit.candidate not in allowed:
            continue
        if type(hit.score) not in (float, int) or not 0 <= hit.score <= 1:
            continue
        scores[hit.candidate] = max(scores.get(hit.candidate, 0.0), float(hit.score))
    return scores


def _fuse(literal: Iterable[Candidate], authorized: frozenset[Candidate], vectors: dict[Candidate, float],
          window: int) -> tuple[Match, ...]:
    if not authorized:
        return ()
    merged: dict[Candidate, Match] = {}
    for item in literal:
        if _valid(item) and item in authorized and item not in merged:
            merged[item] = Match(item, 1 / (_RRF_K + len(merged) + 1), ("literal",))
            if len(merged) == window:
                break
    ranked = sorted(vectors, key=lambda item: (-vectors[item], item))
    for rank, item in enumerate(ranked[:window], start=1):
        score = 1 / (_RRF_K + rank)
        if item in merged:
            merged[item] = Match(item, merged[item].score + score, ("literal", "vector"), vectors[item])
        else:
            merged[item] = Match(item, score, ("vector",), vectors[item])
    return tuple(sorted(merged.values(), key=lambda match: -match.score))


@dataclass(frozen=True, slots=True)
class HybridRetriever:
    embedding_provider: EmbeddingProvider | None = None
    vector_index: VectorIndex | None = None
    reranker: Reranker | None = None

    def search(self, novel_id: str, query: str, *, authorized: Iterable[Candidate],
               literal_candidates: Iterable[Candidate] = (), categories: Collection[Category] = _CATEGORIES,
               limit: int = 20) -> RetrievalResult:
        """Fuse ranked literal references against the caller's current permission snapshot."""
        scope = _scope(novel_id, authorized, categories, limit)
        return self._retrieve(novel_id, query, scope, literal_candidates, "literal", limit)

    def search_research(self, session: Session, novel_id: str, query: str, *, authorized: Iterable[Candidate],
                        categories: Collection[Category] = _CATEGORIES, limit: int = 20) -> RetrievalResult:
        """Recheck allowed research revisions and status before either retrieval path can use them."""
        scope = _scope(novel_id, authorized, categories, limit)
        documents = {item.source_id: item for item in scope if item.source_type == "research_document"}
        if not documents:
            return self._retrieve(novel_id, query, frozenset(), (), "skipped", limit)
        document = ResearchDocument
        permitted = func.json_each(json.dumps(list(documents))).table_valued("value")
        current = set()
        literal = []
        with Session(bind=session.connection(), join_transaction_mode="rollback_only") as reader:
            condition, engine = research_matches(reader, novel_id, query)
        statement = select(document.id, document.revision, document.status, condition).where(
            document.novel_id == novel_id, document.id.in_(select(permitted.c.value)),
        ).order_by(document.updated_at.desc(), document.id)
        for source_id, revision, status, matched in session.execute(statement):
            item = documents[source_id]
            if item.revision == revision and item.category == status:
                current.add(item)
                if matched:
                    literal.append(item)
        return self._retrieve(novel_id, query, frozenset(current), literal, cast(LiteralEngine, engine), limit)

    def _retrieve(self, novel_id: str, query: str, scope: frozenset[Candidate], literal: Iterable[Candidate],
                  engine: LiteralEngine, limit: int) -> RetrievalResult:
        window = max(_MIN_WINDOW, limit)
        vectors: dict[Candidate, float] = {}
        semantic: StageStatus = "not_configured"
        if self.embedding_provider is not None and self.vector_index is not None:
            semantic = "skipped"
            if scope and query.strip():
                try:
                    vector = _unit_vector(self.embedding_provider.embed(query))
                    hits = self.vector_index.search(novel_id, vector, authorized=scope, limit=window)
                    vectors = {item: score for item, score in _scores(hits, scope).items() if score > 0}
                    semantic = "ok" if vectors else "no_matches"
                except Exception:
                    semantic = "failed"

        matches = _fuse(literal, scope, vectors, window)
        rerank: StageStatus = "not_configured"
        if self.reranker is not None:
            rerank = "skipped"
            if matches and query.strip():
                try:
                    scores = _scores(self.reranker.rerank(query, matches), frozenset(hit.candidate for hit in matches))
                    ordered = sorted(matches, key=lambda hit: -scores.get(hit.candidate, -1.0))
                    matches = tuple(replace(hit, rerank_score=scores.get(hit.candidate)) for hit in ordered)
                    rerank = "ok" if scores else "no_matches"
                except Exception:
                    rerank = "failed"
        return RetrievalResult(matches[:limit], engine, semantic, rerank)
