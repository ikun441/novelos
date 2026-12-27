"""Read-only, novel-scoped search across entities, author decisions and research."""
from dataclasses import dataclass
from itertools import islice

from sqlalchemy import ColumnElement, Subquery, case, func, literal, or_, select, union_all
from sqlalchemy.orm import InstrumentedAttribute, Session

from backend.app.models import DecisionRecord, Entity, ResearchDocument
from backend.app.schemas.knowledge import (
    EXCERPT_LENGTH, SEMANTIC_LIMIT, KnowledgeCategory, KnowledgeItem, KnowledgeMode, KnowledgePage, KnowledgeType,
)
from backend.app.services.knowledge_index import decision_matches, entity_matches
from backend.app.services.research_search import ResearchRetriever, research_matches
from backend.app.services.semantic_retrieval import (
    Candidate, Category, HybridRetriever, Match, RetrievalResult, SourceType,
)


@dataclass(frozen=True)
class _Source:
    public_type: KnowledgeType
    model: type[Entity | DecisionRecord | ResearchDocument]
    categories: dict[str, Category]
    matcher: ResearchRetriever
    title: InstrumentedAttribute[str]
    fields: tuple[InstrumentedAttribute[str], ...]
    tags: InstrumentedAttribute[str] | None = None


_SOURCES: dict[SourceType, _Source] = {
    "entity": _Source(
        "entity", Entity, {"已确认": "official", "待确认": "pending", "待整理": "pending", "草稿": "pending"},
        entity_matches, Entity.name, (Entity.content, Entity.kind, Entity.scope, Entity.notes), Entity.tags_json,
    ),
    "decision": _Source(
        "decision", DecisionRecord, {"accepted": "official", "revised": "official"},
        decision_matches, DecisionRecord.title, (DecisionRecord.author_decision,),
    ),
    "research_document": _Source(
        "research", ResearchDocument, {"pending": "pending", "external": "external"},
        research_matches, ResearchDocument.title,
        (ResearchDocument.content, ResearchDocument.source, ResearchDocument.category), ResearchDocument.tags_json,
    ),
}
_Scope = dict[SourceType, ColumnElement[bool]]
_Scores = dict[Candidate, float | None]


def _visible(novel_id: str, category: KnowledgeCategory) -> _Scope:
    scope: _Scope = {}
    for kind, source in _SOURCES.items():
        statuses = [status for status, label in source.categories.items() if category in ("all", label)]
        if not statuses:
            continue
        model = source.model
        visible = (model.novel_id == novel_id) & model.status.in_(statuses)
        if kind == "decision":
            visible &= DecisionRecord.superseded_by_id.is_(None) & (func.trim(DecisionRecord.author_decision) != "")
        scope[kind] = visible
    return scope


def _references(session: Session, novel_id: str, scope: _Scope, query: str) -> tuple[Subquery, str]:
    statements = []
    engines = set()
    with Session(bind=session.connection(), join_transaction_mode="rollback_only") as reader:
        for kind, visible in scope.items():
            source = _SOURCES[kind]
            model = source.model
            if query:
                condition, engine = source.matcher(reader, novel_id, query)
                engines.add(engine)
                visible &= condition
                if kind == "decision":
                    visible &= or_(func.instr(DecisionRecord.title, query) > 0,
                                   func.instr(DecisionRecord.author_decision, query) > 0)
            statements.append(select(
                literal(kind).label("source_type"), model.id, model.status, model.revision, model.updated_at,
            ).where(visible))
    engine = engines.pop() if len(engines) == 1 else "literal"
    return union_all(*statements).subquery(), engine if query else "all"


def _candidate(novel_id: str, kind: SourceType, identifier: str, revision: int, status: str) -> Candidate:
    return Candidate(novel_id, kind, identifier, revision, _SOURCES[kind].categories[status])


def _candidates(session: Session, novel_id: str, rows: Subquery, limit: int | None = None,
                offset: int = 0) -> list[Candidate]:
    statement = select(rows.c.source_type, rows.c.id, rows.c.revision, rows.c.status)
    if limit is not None:
        statement = statement.order_by(rows.c.updated_at.desc(), rows.c.source_type, rows.c.id)
        statement = statement.offset(offset).limit(limit)
    return [_candidate(novel_id, *row) for row in session.execute(statement)]


def _excerpt(source: _Source, query: str) -> ColumnElement[str]:
    beginning = func.substr(source.fields[0], 1, EXCERPT_LENGTH)
    if not query:
        return beginning
    fallback = beginning
    if source.tags is not None:
        values = case((func.json_valid(source.tags), source.tags), else_="[]")
        tags = func.json_each(values).table_valued("key", "type", "value")
        tag = select(func.substr(tags.c.value, 1, EXCERPT_LENGTH)).where(
            tags.c.type == "text", func.typeof(tags.c.key) == "integer", func.instr(tags.c.value, query) > 0,
        ).limit(1).scalar_subquery()
        fallback = func.coalesce(tag, beginning)
    fragments = []
    for field in source.fields:
        position = func.instr(field, query)
        start = func.max(1, func.min(position - 30, func.length(field) - EXCERPT_LENGTH + 1))
        fragments.append((position > 0, func.substr(field, start, EXCERPT_LENGTH)))
    return case(*fragments, else_=fallback)


def _items(session: Session, novel_id: str, scope: _Scope, query: str, scores: _Scores) -> list[KnowledgeItem]:
    items = {}
    for kind, visible in scope.items():
        ids = [item.source_id for item in scores if item.source_type == kind]
        if not ids:
            continue
        source = _SOURCES[kind]
        model = source.model
        statement = select(model.id, model.revision, model.status, source.title, _excerpt(source, query)).where(
            visible, model.id.in_(ids),
        )
        for identifier, revision, status, title, excerpt in session.execute(statement):
            candidate = _candidate(novel_id, kind, identifier, revision, status)
            if candidate in scores:
                items[candidate] = KnowledgeItem(
                    id=identifier, type=source.public_type, title=title, category=candidate.category, status=status,
                    excerpt=excerpt.strip(), revision=revision, score=scores[candidate],
                )
    return [items[item] for item in scores if item in items]


def _ranked(retriever: HybridRetriever, novel_id: str, query: str, mode: KnowledgeMode,
            authorized: frozenset[Candidate], literal_candidates: list[Candidate]) -> _Scores | None:
    if not authorized:
        return {}
    try:
        result = retriever.search(novel_id, query, authorized=authorized, literal_candidates=literal_candidates,
                                  limit=SEMANTIC_LIMIT)
    except Exception:
        return None
    if not isinstance(result, RetrievalResult) or result.rerank_status == "failed":
        return None
    if result.semantic_status not in ("ok", "no_matches"):
        return None
    scores: _Scores = {}
    for hit in result.matches:
        if not isinstance(hit, Match) or type(hit.candidate) is not Candidate:
            continue
        item = hit.candidate
        if type(item.revision) is not int or item not in authorized or item in scores:
            continue
        if mode == "semantic" and "vector" not in hit.sources:
            continue
        score = hit.rerank_score
        if score is None:
            score = hit.vector_score if mode == "semantic" else hit.score
        if score is not None and type(score) in (int, float) and 0 <= score <= 1:
            scores[item] = score
            if len(scores) == SEMANTIC_LIMIT:
                break
    return scores


def search_knowledge(session: Session, novel_id: str, query: str, *, category: KnowledgeCategory = "all",
                     mode: KnowledgeMode = "literal", limit: int = 20, offset: int = 0,
                     retriever: HybridRetriever | None = None) -> KnowledgePage:
    query = query.strip()
    scope = _visible(novel_id, category)
    if retriever is not None and (retriever.embedding_provider is None or retriever.vector_index is None):
        retriever = None
    if query and mode != "literal" and retriever is not None:
        visible, _ = _references(session, novel_id, scope, "")
        authorized = frozenset(_candidates(session, novel_id, visible))
        literal_candidates = []
        if mode == "hybrid":
            rows, _ = _references(session, novel_id, scope, query)
            literal_candidates = _candidates(session, novel_id, rows, SEMANTIC_LIMIT)
        ranked = _ranked(retriever, novel_id, query, mode, authorized, literal_candidates)
        if ranked is not None:
            scores = dict(islice(ranked.items(), offset, offset + limit))
            return KnowledgePage(novel_id=novel_id, query=query, mode=mode, semantic_available=True, engine=mode,
                                 total=len(ranked), items=_items(session, novel_id, scope, query, scores))
        retriever = None

    rows, engine = _references(session, novel_id, scope, query)
    total = session.scalar(select(func.count()).select_from(rows)) or 0
    page = _candidates(session, novel_id, rows, limit, offset)
    return KnowledgePage(novel_id=novel_id, query=query, mode="literal", semantic_available=retriever is not None,
                         engine=engine, total=total, items=_items(session, novel_id, scope, query, dict.fromkeys(page)))
