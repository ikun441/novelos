"""Transactional author-managed foreshadowing records."""
from fastapi import HTTPException
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from backend.app.models import Chapter, Entity, Foreshadowing, ForeshadowingLink, Novel, StoryEvent, StoryTimeline, StoryPlotNode, StoryPlotLine
from backend.app.repositories.mutations import affected_rows
from backend.app.repositories.writing import AuditRepository, record_values
from backend.app.schemas.foreshadowing import ForeshadowingCreate, ForeshadowingUpdate


TARGET_MODELS: dict[str, type[Entity | StoryEvent | StoryTimeline | StoryPlotNode | StoryPlotLine]] = {
    "entity": Entity,
    "story_event": StoryEvent,
    "timeline": StoryTimeline,
    "plot_node": StoryPlotNode,
    "plot_line": StoryPlotLine,
}


class ForeshadowingRepository:
    def __init__(self, session: Session, identifier, now, audit: AuditRepository):
        self.session = session
        self.identifier = identifier
        self.now = now
        self.audit = audit

    def _require_novel(self, novel_id: str) -> None:
        if self.session.get(Novel, novel_id) is None:
            raise HTTPException(404, "作品不存在，或已被删除。")

    def get(self, item_id: str) -> Foreshadowing:
        item = self.session.get(Foreshadowing, item_id)
        if item is None:
            raise HTTPException(404, "伏笔记录不存在，或已被删除。")
        self._require_novel(item.novel_id)
        return item

    def _validate_payload(self, novel_id: str, payload: ForeshadowingCreate) -> None:
        self._require_novel(novel_id)
        for chapter_id in (
            payload.setup_chapter_id,
            payload.planned_resolution_chapter_id,
            payload.actual_resolution_chapter_id,
        ):
            if chapter_id is not None:
                chapter = self.session.get(Chapter, chapter_id)
                if chapter is None or chapter.novel_id != novel_id:
                    raise HTTPException(422, "伏笔章节必须属于当前作品。")
        for link in payload.links:
            target = self.session.get(TARGET_MODELS[link.target_type], link.target_id)
            if not isinstance(target, (Entity, StoryEvent, StoryTimeline, StoryPlotNode, StoryPlotLine)) or target.novel_id != novel_id:
                raise HTTPException(422, "伏笔关联目标不存在，或不属于当前作品。")

    def _replace_links(self, item: Foreshadowing, links) -> None:
        self.session.execute(delete(ForeshadowingLink).where(
            ForeshadowingLink.foreshadowing_id == item.id,
            ForeshadowingLink.novel_id == item.novel_id,
        ))
        for link in links:
            self.session.add(ForeshadowingLink(
                foreshadowing_id=item.id, novel_id=item.novel_id,
                target_type=link.target_type, target_id=link.target_id, relation=link.relation,
            ))

    def view(self, item: Foreshadowing) -> dict:
        result = record_values(item)
        chapter_ids = (
            item.setup_chapter_id, item.planned_resolution_chapter_id,
            item.actual_resolution_chapter_id,
        )
        chapters = {chapter.id: chapter for chapter in self.session.scalars(
            select(Chapter).where(Chapter.id.in_([chapter_id for chapter_id in chapter_ids if chapter_id]))
        )} if any(chapter_ids) else {}

        def chapter_title(chapter_id: str | None) -> str | None:
            chapter = chapters.get(chapter_id) if chapter_id is not None else None
            return chapter.title if chapter is not None else None

        result["setup_chapter_title"] = chapter_title(item.setup_chapter_id)
        result["planned_resolution_chapter_title"] = chapter_title(item.planned_resolution_chapter_id)
        result["actual_resolution_chapter_title"] = chapter_title(item.actual_resolution_chapter_id)
        links = self.session.scalars(select(ForeshadowingLink).where(
            ForeshadowingLink.foreshadowing_id == item.id,
            ForeshadowingLink.novel_id == item.novel_id,
        ).order_by(ForeshadowingLink.target_type, ForeshadowingLink.target_id))
        result["links"] = []
        for link in links:
            target = self.session.get(TARGET_MODELS[link.target_type], link.target_id)
            if isinstance(target, (StoryEvent, StoryPlotNode)):
                target_name = target.title
            elif isinstance(target, (Entity, StoryTimeline, StoryPlotLine)):
                target_name = target.name
            else:
                target_name = link.target_id
            result["links"].append({
                "target_type": link.target_type, "target_id": link.target_id,
                "target_name": target_name, "relation": link.relation,
            })
        overdue = False
        if item.status in ("open", "partial") and item.planned_resolution_chapter_id:
            planned = chapters.get(item.planned_resolution_chapter_id)
            if planned is not None:
                latest_completed = self.session.scalar(select(Chapter.position).where(
                    Chapter.novel_id == item.novel_id, Chapter.status == "已完成",
                ).order_by(Chapter.position.desc()).limit(1))
                overdue = latest_completed is not None and latest_completed > planned.position
        result["is_overdue"] = overdue
        result["overdue_reason"] = (
            "计划回收章节已早于当前最近完成章节，尚未标记为回收。" if overdue else None
        )
        return result

    def list_for_novel(self, novel_id: str) -> list[dict]:
        self._require_novel(novel_id)
        items = self.session.scalars(select(Foreshadowing).where(
            Foreshadowing.novel_id == novel_id,
        ).order_by(Foreshadowing.importance.desc(), Foreshadowing.updated_at.desc(), Foreshadowing.id))
        return [self.view(item) for item in items]

    def create(self, novel_id: str, payload: ForeshadowingCreate) -> dict:
        self._validate_payload(novel_id, payload)
        stamp = self.now()
        values = payload.model_dump(exclude={"links"})
        item = Foreshadowing(
            id=self.identifier("foreshadowing"), novel_id=novel_id, **values,
            revision=1, created_at=stamp, updated_at=stamp,
        )
        self.session.add(item)
        self.session.flush()
        self._replace_links(item, payload.links)
        self.audit.record("foreshadowing.created", "foreshadowing", item.id, {
            "novel_id": novel_id, "revision": item.revision, "link_count": len(payload.links),
        })
        self.session.flush()
        return self.view(item)

    def update(self, item_id: str, payload: ForeshadowingUpdate) -> dict:
        item = self.get(item_id)
        if item.revision != payload.revision:
            raise HTTPException(409, "伏笔已在其他窗口更新，请重新加载后再保存。")
        self._validate_payload(item.novel_id, payload)
        values = payload.model_dump(exclude={"links", "revision"})
        changed = self.session.execute(update(Foreshadowing).where(
            Foreshadowing.id == item.id, Foreshadowing.novel_id == item.novel_id,
            Foreshadowing.revision == payload.revision,
        ).values(**values, revision=Foreshadowing.revision + 1, updated_at=self.now()).execution_options(synchronize_session=False))
        if affected_rows(changed) != 1:
            raise HTTPException(409, "伏笔已在其他窗口更新，请重新加载后再保存。")
        self._replace_links(item, payload.links)
        self.session.flush()
        self.session.refresh(item)
        self.audit.record("foreshadowing.updated", "foreshadowing", item.id, {
            "novel_id": item.novel_id, "revision": item.revision, "link_count": len(payload.links),
        })
        return self.view(item)

    def delete(self, item_id: str, revision: int) -> None:
        item = self.get(item_id)
        if item.revision != revision:
            raise HTTPException(409, "伏笔已在其他窗口更新，请重新加载后再删除。")
        changed = self.session.execute(delete(Foreshadowing).where(
            Foreshadowing.id == item.id, Foreshadowing.novel_id == item.novel_id,
            Foreshadowing.revision == revision,
        ).execution_options(synchronize_session=False))
        if affected_rows(changed) != 1:
            raise HTTPException(409, "伏笔已在其他窗口更新，请重新加载后再删除。")
        self.audit.record("foreshadowing.deleted", "foreshadowing", item.id, {
            "novel_id": item.novel_id, "revision": revision,
        })
