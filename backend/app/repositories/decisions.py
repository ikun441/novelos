from collections import defaultdict

from fastapi import HTTPException
from sqlalchemy import SQLColumnExpression, func, or_, select, update
from sqlalchemy.orm import InstrumentedAttribute

from backend.app.models import Chapter, Entity, Novel, Proposal, StoryPlotNode
from backend.app.models.decisions import DecisionLink, DecisionRecord, proposal_decision_values
from backend.app.repositories.mutations import affected_rows
from backend.app.schemas.decisions import DecisionCreate, DecisionSupersede


TARGETS: dict[str, tuple[
    type[Chapter | Entity | StoryPlotNode | Proposal],
    InstrumentedAttribute[str],
    SQLColumnExpression[str] | SQLColumnExpression[int],
]] = {
    "character": (Entity, Entity.name, Entity.name),
    "world": (Entity, Entity.name, Entity.name),
    "chapter": (Chapter, Chapter.title, Chapter.position),
    "plot_node": (StoryPlotNode, StoryPlotNode.title, StoryPlotNode.title),
    "proposal": (Proposal, Proposal.title, Proposal.created_at.desc()),
}
SUMMARY = (
    DecisionRecord.id, DecisionRecord.novel_id, DecisionRecord.title, DecisionRecord.reason,
    DecisionRecord.author_decision, DecisionRecord.status, DecisionRecord.original_status,
    DecisionRecord.origin, DecisionRecord.revision, DecisionRecord.supersedes_id,
    DecisionRecord.superseded_by_id, DecisionRecord.created_at, DecisionRecord.updated_at,
)


class DecisionRepository:
    def __init__(self, session, identifier, now, audit):
        self.session = session
        self.identifier = identifier
        self.now = now
        self.audit = audit

    def targets(self, novel_id, selected=None):
        items: list[dict[str, str]] = []
        for kind, (model, title, order) in TARGETS.items():
            if selected is not None and not selected.get(kind):
                continue
            query = select(model.id, title).where(model.novel_id == novel_id)
            if kind == "character":
                query = query.where(Entity.kind == "角色")
            elif kind == "world":
                query = query.where(Entity.kind != "角色")
            if selected is not None:
                query = query.where(model.id.in_(selected[kind]))
            items.extend({"target_type": kind, "target_id": row[0], "title": row[1]}
                         for row in self.session.execute(query.order_by(order, model.id)))
        return items

    def _with_links(self, novel_id, rows):
        records = {row["id"]: dict(row, links=[]) for row in rows}
        if not records:
            return []
        links = self.session.scalars(select(DecisionLink).where(
            DecisionLink.novel_id == novel_id, DecisionLink.decision_id.in_(list(records)),
        ).order_by(DecisionLink.target_type, DecisionLink.target_id)).all()
        selected = defaultdict(set)
        for link in links:
            selected[link.target_type].add(link.target_id)
        names = {(target["target_type"], target["target_id"]): target["title"]
                 for target in self.targets(novel_id, selected)}
        for link in links:
            records[link.decision_id]["links"].append({
                "target_type": link.target_type, "target_id": link.target_id,
                "title": names.get((link.target_type, link.target_id)),
            })
        return list(records.values())

    def list(self, novel_id, query, status, target_type, target_id, limit, offset):
        record = DecisionRecord
        filters = [record.novel_id == novel_id]
        if status:
            filters.append(record.status == status)
        if query:
            filters.append(or_(*(func.instr(func.lower(field), func.lower(query)) > 0 for field in (
                record.title, record.reason, record.author_decision, record.original_content, record.suggested_content,
            ))))
        if target_type:
            linked = select(1).select_from(DecisionLink).where(
                DecisionLink.decision_id == record.id, DecisionLink.novel_id == novel_id,
                DecisionLink.target_type == target_type,
            )
            if target_id:
                linked = linked.where(DecisionLink.target_id == target_id)
            filters.append(linked.exists())
        total = self.session.scalar(select(func.count()).select_from(record).where(*filters))
        rows = self.session.execute(select(*SUMMARY).where(*filters).order_by(
            record.created_at.desc(), record.id.desc(),
        ).offset(offset).limit(limit)).mappings()
        return {"novel_id": novel_id, "total": total, "items": self._with_links(novel_id, rows)}

    def detail(self, novel_id, decision_id):
        row = self.session.execute(select(
            *SUMMARY, DecisionRecord.original_content, DecisionRecord.suggested_content,
        ).where(DecisionRecord.novel_id == novel_id, DecisionRecord.id == decision_id)).mappings().first()
        if row is None:
            raise HTTPException(404, "当前作品中没有这条决策。")
        return self._with_links(novel_id, [row])[0]

    def _insert(self, values, links, action):
        record = DecisionRecord(**values)
        self.session.add(record)
        self.session.flush()
        self.session.add_all(DecisionLink(
            novel_id=record.novel_id, decision_id=record.id, target_type=kind, target_id=target_id,
        ) for kind, target_id in links)
        self.session.flush()
        self.audit.record(action, "decision", record.id, {
            "novel_id": record.novel_id, "revision": record.revision, "status": record.status,
            "link_count": len(links),
        })

    def from_proposal(self, proposal):
        values = proposal_decision_values(proposal)
        if proposal["entity_id"]:
            entity = self.session.get(Entity, proposal["entity_id"])
            target = ("character" if entity.kind == "角色" else "world", entity.id)
        else:
            target = ("chapter", proposal["chapter_id"])
        self._insert(values, [("proposal", proposal["id"]), target], "decision.proposal_recorded")

    def create(self, novel_id, payload: DecisionCreate, previous_id=None):
        decision_id = self.identifier("decision")
        stamp = self.now()
        if previous_id is not None:
            if not isinstance(payload, DecisionSupersede):
                raise HTTPException(422, "请提供被替代决策的版本。")
            changed = self.session.execute(update(DecisionRecord).where(
                DecisionRecord.novel_id == novel_id, DecisionRecord.id == previous_id,
                DecisionRecord.status != "superseded", DecisionRecord.superseded_by_id.is_(None),
                DecisionRecord.revision == payload.revision,
            ).values(status="superseded", superseded_by_id=decision_id, updated_at=stamp,
                     revision=DecisionRecord.revision + 1))
            if affected_rows(changed) != 1:
                self.detail(novel_id, previous_id)
                raise HTTPException(409, "原决策已变化或已被替代，请刷新后查看后继决策。")
        else:
            locked = self.session.execute(update(Novel).where(Novel.id == novel_id).values(updated_at=Novel.updated_at))
            if not affected_rows(locked):
                raise HTTPException(404, "作品不存在，或已被删除。")
        links = [(link.target_type, link.target_id) for link in payload.links]
        selected = defaultdict(set)
        for kind, target_id in links:
            selected[kind].add(target_id)
        if len(self.targets(novel_id, selected)) != len(links):
            raise HTTPException(422, "关联对象不存在、类型不符或不属于当前作品。")
        values = payload.model_dump(exclude={"links", "revision"}) | {
            "id": decision_id, "novel_id": novel_id, "original_status": payload.status, "origin": "author",
            "supersedes_id": previous_id, "revision": 1, "created_at": stamp, "updated_at": stamp,
        }
        self._insert(values, links, "decision.created")
        if previous_id is not None and isinstance(payload, DecisionSupersede):
            self.audit.record("decision.superseded", "decision", previous_id, {
                "novel_id": novel_id, "revision": payload.revision + 1, "replacement_id": decision_id,
            })
        return self.detail(novel_id, decision_id)
