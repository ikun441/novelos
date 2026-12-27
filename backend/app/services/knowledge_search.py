"""Read-only, novel-scoped search across current writing, plot and knowledge sources."""
from dataclasses import dataclass
from itertools import islice

from sqlalchemy import ColumnElement, Subquery, case, func, literal, or_, select, union_all
from sqlalchemy.orm import InstrumentedAttribute, Session

from backend.app.models import Chapter, DecisionRecord, Entity, ResearchDocument, StoryPlotLine, StoryPlotNode
from backend.app.schemas.knowledge import (
    EXCERPT_LENGTH, SEMANTIC_LIMIT, KnowledgeCategory, KnowledgeItem, KnowledgeMode, KnowledgePage,
    KnowledgeSource, KnowledgeType,
)
from backend.app.services.knowledge_index import (
    chapter_matches, decision_matches, entity_matches, plot_line_matches, plot_node_matches,
)
from backend.app.services.research_search import ResearchRetriever, research_matches
from backend.app.services.semantic_retrieval import (
    Candidate, Category, HybridRetriever, Match, RetrievalResult, SourceType,
)


@dataclass(frozen=True)
class _Source:
    public_type: KnowledgeType
    model: type[Entity | DecisionRecord | ResearchDocument | Chapter | StoryPlotNode | StoryPlotLine]
    status: InstrumentedAttribute[str] | ColumnElement[str]
    categories: dict[str, Category]
    matcher: ResearchRetriever
    title: InstrumentedAttribute[str]
    fields: tuple[InstrumentedAttribute[str], ...]
    tags: InstrumentedAttribute[str] | None = None


_SOURCES: dict[SourceType, _Source] = {
    "entity": _Source(
        "entity", Entity, Entity.status,
        {"已确认": "official", "待确认": "pending", "待整理": "pending", "草稿": "pending"},
        entity_matches, Entity.name, (Entity.content, Entity.kind, Entity.scope, Entity.notes), Entity.tags_json,
    ),
    "decision": _Source(
        "decision", DecisionRecord, DecisionRecord.status, {"accepted": "official", "revised": "official"},
        decision_matches, DecisionRecord.title, (DecisionRecord.author_decision,),
    ),
    "research_document": _Source(
        "research", ResearchDocument, ResearchDocument.status, {"pending": "pending", "external": "external"},
        research_matches, ResearchDocument.title,
        (ResearchDocument.content, ResearchDocument.source, ResearchDocument.category), ResearchDocument.tags_json,
    ),
    "chapter": _Source(
        "chapter", Chapter, Chapter.status, {"已完成": "official", "写作中": "pending", "草稿": "pending"},
        chapter_matches, Chapter.title, (Chapter.content,),
    ),
    "plot_node": _Source(
        "plot_node", StoryPlotNode, StoryPlotNode.status,
        {"已完成": "official", "草稿": "pending", "计划中": "pending", "进行中": "pending", "搁置": "pending"},
        plot_node_matches, StoryPlotNode.title, (StoryPlotNode.summary, StoryPlotNode.kind),
    ),
    "plot_line": _Source(
        "plot_line", StoryPlotLine, literal("待确认"), {"待确认": "pending"},
        plot_line_matches, StoryPlotLine.name, (StoryPlotLine.description, StoryPlotLine.kind),
    ),
}
_Scope = dict[SourceType, ColumnElement[bool]]
_Scores = dict[Candidate, float | None]


def _visible(novel_id: str, category: KnowledgeCategory, selected: KnowledgeSource) -> _Scope:
    scope: _Scope = {}
    for kind, source in _SOURCES.items():
        if selected not in ("all", source.public_type):
            continue
        statuses = [status for status, label in source.categories.items() if category in ("all", label)]
        if not statuses:
            continue
        model = source.model
        visible = (model.novel_id == novel_id) & source.status.in_(statuses)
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
                literal(kind).label("source_type"), model.id, source.status.label("status"),
                model.revision, model.updated_at,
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
        statement = select(model.id, model.revision, source.status, source.title, _excerpt(source, query)).where(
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
                     source: KnowledgeSource = "all", mode: KnowledgeMode = "literal", limit: int = 20, offset: int = 0,
                     retriever: HybridRetriever | None = None) -> KnowledgePage:
    query = query.strip()
    scope = _visible(novel_id, category, source)
    if retriever is not None and (retriever.embedding_provider is None or retriever.vector_index is None):
        retriever = None
    if not scope:
        effective_mode = mode if query and retriever is not None else "literal"
        return KnowledgePage(novel_id=novel_id, query=query, mode=effective_mode,
                             semantic_available=retriever is not None, engine=effective_mode if query else "all",
                             total=0, items=[])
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
