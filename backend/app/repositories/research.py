import json

from fastapi import HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.orm import InstrumentedAttribute

from backend.app.models import Chapter, Entity, ResearchCitation, ResearchDocument, StoryPlotNode
from backend.app.repositories.mutations import affected_rows
from backend.app.schemas.research import CitationCreate, ResearchFields, TargetType
from backend.app.services.research_search import research_matches


TARGETS: dict[TargetType, tuple[
    type[Chapter | Entity | StoryPlotNode],
    InstrumentedAttribute[str],
    InstrumentedAttribute[str] | InstrumentedAttribute[int],
]] = {
    "chapter": (Chapter, Chapter.title, Chapter.position),
    "entity": (Entity, Entity.name, Entity.name),
    "plot_node": (StoryPlotNode, StoryPlotNode.title, StoryPlotNode.title),
}


def fields(payload: ResearchFields):
    return {
        "title": payload.title, "source": payload.source, "category": payload.category,
        "tags_json": json.dumps(payload.tags, ensure_ascii=False),
        "status": payload.status, "content": payload.content,
    }


def metadata(document):
    return {
        "id": document.id, "novel_id": document.novel_id, "revision": document.revision,
        "title": document.title, "source": document.source, "category": document.category,
        "tags": json.loads(document.tags_json), "status": document.status, "format": document.format,
        "created_at": document.created_at, "updated_at": document.updated_at,
    }


class ResearchRepository:
    def __init__(self, session, identifier, now, audit):
        self.session = session
        self.identifier = identifier
        self.now = now
        self.audit = audit

    def list(self, novel_id, query, category, tag, status, limit, offset):
        document = ResearchDocument
        citation = ResearchCitation
        match, engine = research_matches(self.session, novel_id, query)
        scope = document.novel_id == novel_id
        conditions = [scope, match]
        if category:
            conditions.append(document.category == category)
        if status:
            conditions.append(document.status == status)
        labels = func.json_each(document.tags_json).table_valued("value", joins_implicitly=True)
        if tag:
            conditions.append(select(1).select_from(labels).where(labels.c.value == tag).exists())
        total = self.session.scalar(select(func.count()).select_from(document).where(*conditions))
        categories = self.session.scalars(select(document.category).where(scope).distinct().order_by(document.category)).all()
        tags = self.session.scalars(select(labels.c.value).select_from(document, labels)
                                    .where(scope).distinct().order_by(labels.c.value)).all()
        count = select(func.count()).select_from(citation).where(
            citation.novel_id == novel_id, citation.document_id == document.id,
        ).correlate(document).scalar_subquery()
        start = func.max(1, func.instr(document.content, query) - 32) if query else 1
        summaries = self.session.execute(select(
            document.id, document.novel_id, document.title, document.source, document.category,
            document.tags_json, document.status, document.format, document.revision,
            document.created_at, document.updated_at, func.substr(document.content, start, 180).label("excerpt"),
            count.label("citation_count"),
        ).where(*conditions).order_by(document.updated_at.desc(), document.id).limit(limit).offset(offset))
        return {
            "novel_id": novel_id, "engine": engine, "total": total, "categories": categories, "tags": tags,
            "items": [metadata(row) | {"excerpt": row.excerpt, "citation_count": row.citation_count} for row in summaries],
        }

    def targets(self, novel_id, selected=None):
        items = []
        for target_type, (model, title, order) in TARGETS.items():
            if selected is not None and not selected.get(target_type):
                continue
            columns = [model.id, title]
            if model is Entity:
                columns.append(Entity.kind)
            elif model is StoryPlotNode:
                columns.append(StoryPlotNode.kind)
            statement = select(*columns).where(model.novel_id == novel_id)
            if selected is not None:
                statement = statement.where(model.id.in_(selected[target_type]))
            for row in self.session.execute(statement.order_by(order, model.id)):
                items.append({
                    "target_type": target_type, "target_id": row.id, "title": row[1],
                    "kind": "章节" if model is Chapter else row.kind,
                })
        return items

    def get(self, novel_id, document_id, revision=None):
        scope = (ResearchDocument.id == document_id, ResearchDocument.novel_id == novel_id)
        if revision is not None:
            result = self.session.execute(update(ResearchDocument).where(
                *scope, ResearchDocument.revision == revision,
            ).values(revision=revision + 1, updated_at=self.now()))
            if not affected_rows(result) and self.session.scalar(select(ResearchDocument.id).where(*scope)):
                raise HTTPException(409, "资料已被修改，请重新对照最新版本。")
        document = self.session.scalar(select(ResearchDocument).where(*scope).execution_options(populate_existing=True))
        if document is None:
            raise HTTPException(404, "当前作品中没有这份资料。")
        return document

    def view(self, document):
        citations = self.session.scalars(select(ResearchCitation).where(
            ResearchCitation.novel_id == document.novel_id, ResearchCitation.document_id == document.id,
        ).order_by(ResearchCitation.start, ResearchCitation.created_at, ResearchCitation.id)).all()
        selected: dict[str, set[str]] = {}
        for item in citations:
            if item.target_type:
                selected.setdefault(item.target_type, set()).add(item.target_id)
        names = {(row["target_type"], row["target_id"]): row["title"]
                 for row in self.targets(document.novel_id, selected)}
        result = []
        for item in citations:
            title = names.get((item.target_type, item.target_id))
            result.append({
                "id": item.id, "source_revision": item.source_revision, "start": item.start,
                "end": item.end, "quote": item.quote, "note": item.note, "target_type": item.target_type,
                "target_id": item.target_id, "target_title": title, "created_at": item.created_at,
                "stale": (item.target_type is not None and title is None)
                         or document.content[item.start:item.end] != item.quote,
            })
        return metadata(document) | {"content": document.content, "citations": result}

    def record(self, document, action):
        self.session.flush()
        self.audit.record("research." + action, "research_document", document.id, {
            "novel_id": document.novel_id, "revision": document.revision,
        })

    def create(self, novel_id, payload):
        stamp = self.now()
        document = ResearchDocument(
            id=self.identifier("research"), novel_id=novel_id, format=payload.format,
            revision=1, created_at=stamp, updated_at=stamp, **fields(payload),
        )
        self.session.add(document)
        self.record(document, "created")
        return self.view(document)

    def edit(self, document, payload):
        for key, value in fields(payload).items():
            setattr(document, key, value)
        self.record(document, "updated")
        return self.view(document)

    def delete(self, document):
        self.session.delete(document)
        self.record(document, "deleted")
        return {"deleted": True}

    def cite(self, document, payload: CitationCreate):
        if document.content[payload.start:payload.end] != payload.quote:
            raise HTTPException(422, "引文与当前原文不符，请重新选取。")
        if payload.target_type is not None:
            model = TARGETS[payload.target_type][0]
            if not self.session.scalar(select(model.id).where(
                model.id == payload.target_id, model.novel_id == document.novel_id,
            )):
                raise HTTPException(404, "当前作品中没有此关联对象。")
        self.session.add(ResearchCitation(
            id=self.identifier("citation"), novel_id=document.novel_id, document_id=document.id,
            source_revision=payload.revision, created_at=self.now(), **payload.model_dump(exclude={"revision"}),
        ))
        self.record(document, "citation_added")
        return self.view(document)

    def remove_citation(self, document, citation_id):
        item = self.session.scalar(select(ResearchCitation).where(
            ResearchCitation.id == citation_id, ResearchCitation.novel_id == document.novel_id,
            ResearchCitation.document_id == document.id,
        ))
        if item is None:
            raise HTTPException(404, "这份资料中没有此引文。")
        self.session.delete(item)
        self.record(document, "citation_removed")
        return self.view(document)
