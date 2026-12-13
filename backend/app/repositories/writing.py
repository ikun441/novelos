"""Transactional repositories for writing workspace records."""
import json
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from backend.app.models import AuditEvent, Chapter, Entity, Note, Novel, Snapshot, WritingLog


def record_values(record) -> dict:
    return {column.name: getattr(record, column.name) for column in record.__table__.columns}


class AuditRepository:
    def __init__(self, session: Session, identifier, now):
        self.session = session
        self.identifier = identifier
        self.now = now

    def record(self, action: str, target_type: str, target_id: str, details=None) -> None:
        self.session.add(
            AuditEvent(
                id=self.identifier("event"),
                action=action,
                target_type=target_type,
                target_id=target_id,
                details=json.dumps(details or {}, ensure_ascii=False),
                created_at=self.now(),
            )
        )


class NovelRepository:
    def __init__(self, session: Session, identifier, now, words, audit: AuditRepository):
        self.session = session
        self.identifier = identifier
        self.now = now
        self.words = words
        self.audit = audit

    def get(self, novel_id: str) -> Novel:
        novel = self.session.get(Novel, novel_id)
        if novel is None:
            raise HTTPException(404, "内容不存在，或已被删除。")
        return novel

    def list(self) -> list[Novel]:
        return list(self.session.scalars(select(Novel).order_by(Novel.updated_at.desc())))

    def view(self, novel: Novel | str) -> dict:
        if isinstance(novel, str):
            novel = self.get(novel)
        chapters = list(
            self.session.scalars(
                select(Chapter).where(Chapter.novel_id == novel.id).order_by(Chapter.position)
            )
        )
        result = record_values(novel)
        result.pop("project_type_id", None)
        result.pop("custom_fields", None)
        result["word_count"] = sum(self.words(chapter.content) for chapter in chapters)
        result["chapter_count"] = len(chapters)
        result["completed_chapters"] = sum(chapter.status == "已完成" for chapter in chapters)
        result["last_chapter_id"] = next(
            (chapter.id for chapter in chapters if chapter.status == "写作中"),
            chapters[0].id if chapters else None,
        )
        return result

    def create(self, payload, title: str) -> Novel:
        stamp = self.now()
        novel = Novel(
            id=self.identifier("novel"),
            title=title,
            description=payload.description,
            genre=payload.genre,
            cover=payload.cover,
            target=payload.target,
            created_at=stamp,
            updated_at=stamp,
        )
        self.session.add(novel)
        self.session.flush()
        self.session.add(
            Chapter(
                id=self.identifier("chapter"),
                novel_id=novel.id,
                title="第一章 · 故事的开始",
                position=0,
                created_at=stamp,
                updated_at=stamp,
            )
        )
        self.audit.record("novel.saved", "novel", novel.id)
        return novel

    def update(self, novel_id: str, changes: dict) -> Novel:
        novel = self.get(novel_id)
        if "title" in changes and not changes["title"].strip():
            raise HTTPException(422, "作品名不能为空。")
        for key, value in changes.items():
            setattr(novel, key, int(value) if key == "archived" else value)
        novel.updated_at = self.now()
        self.audit.record("novel.saved", "novel", novel_id)
        self.session.flush()
        return novel

    def delete(self, novel_id: str) -> None:
        novel = self.get(novel_id)
        self.audit.record("novel.deleted", "novel", novel_id)
        self.session.delete(novel)


class ChapterRepository:
    def __init__(self, session: Session, identifier, now, words, audit: AuditRepository):
        self.session = session
        self.identifier = identifier
        self.now = now
        self.words = words
        self.audit = audit

    def get(self, chapter_id: str) -> Chapter:
        chapter = self.session.get(Chapter, chapter_id)
        if chapter is None:
            raise HTTPException(404, "内容不存在，或已被删除。")
        return chapter

    def create(self, novel_id: str, payload) -> Chapter:
        if self.session.get(Novel, novel_id) is None:
            raise HTTPException(404, "内容不存在，或已被删除。")
        position = self.session.scalar(
            select(func.coalesce(func.max(Chapter.position), -1) + 1).where(
                Chapter.novel_id == novel_id
            )
        )
        stamp = self.now()
        chapter = Chapter(
            id=self.identifier("chapter"),
            novel_id=novel_id,
            title=payload.title,
            content=payload.content,
            position=position,
            created_at=stamp,
            updated_at=stamp,
        )
        self.session.add(chapter)
        self.session.get(Novel, novel_id).updated_at = stamp
        self.audit.record("chapter.saved", "chapter", chapter.id)
        self.session.flush()
        return chapter

    def update(self, chapter_id: str, payload) -> Chapter:
        chapter = self.get(chapter_id)
        if chapter.revision != payload.revision:
            raise HTTPException(409, "这一章节已在其他窗口更新。请先复制当前内容，再重新加载。")
        title = payload.title.strip()
        if not title:
            raise HTTPException(422, "章节标题不能为空。")
        stamp = self.now()
        if chapter.content != payload.content or chapter.title != title:
            self.session.add(
                Snapshot(
                    id=self.identifier("snapshot"),
                    chapter_id=chapter.id,
                    title=chapter.title,
                    content=chapter.content,
                    created_at=stamp,
                )
            )
        result = self.session.execute(
            update(Chapter)
            .where(Chapter.id == chapter_id, Chapter.revision == payload.revision)
            .values(
                title=title,
                content=payload.content,
                status=payload.status,
                revision=Chapter.revision + 1,
                updated_at=stamp,
            )
            .execution_options(synchronize_session=False)
        )
        if result.rowcount != 1:
            raise HTTPException(409, "这一章节已在其他窗口更新。请先复制当前内容，再重新加载。")
        if chapter.content != payload.content or chapter.title != title:
            old_snapshots = self.session.scalars(
                select(Snapshot)
                .where(Snapshot.chapter_id == chapter_id)
                .order_by(Snapshot.created_at.desc(), Snapshot.id.desc())
                .offset(25)
            )
            self.session.execute(delete(Snapshot).where(Snapshot.id.in_([item.id for item in old_snapshots])))
        novel = self.session.get(Novel, chapter.novel_id)
        novel.updated_at = stamp
        delta = max(0, self.words(payload.content) - self.words(chapter.content))
        day = (datetime.now(timezone.utc) + timedelta(minutes=payload.utc_offset)).date().isoformat()
        self.session.execute(
            insert(WritingLog)
            .values(day=day, count=delta)
            .on_conflict_do_update(
                index_elements=[WritingLog.day],
                set_={"count": WritingLog.count + delta},
            )
        )
        self.audit.record("chapter.saved", "chapter", chapter_id)
        self.session.flush()
        self.session.expire(chapter)
        return self.get(chapter_id)

    def list_for_novel(self, novel_id: str) -> list[Chapter]:
        return list(
            self.session.scalars(
                select(Chapter).where(Chapter.novel_id == novel_id).order_by(Chapter.position)
            )
        )

    def history(self, chapter_id: str) -> list[Snapshot]:
        self.get(chapter_id)
        return list(
            self.session.scalars(
                select(Snapshot)
                .where(Snapshot.chapter_id == chapter_id)
                .order_by(Snapshot.created_at.desc(), Snapshot.id.desc())
            )
        )


class NoteRepository:
    def __init__(self, session: Session, identifier, now):
        self.session = session
        self.identifier = identifier
        self.now = now

    def get(self, note_id: str) -> Note:
        note = self.session.get(Note, note_id)
        if note is None:
            raise HTTPException(404, "内容不存在，或已被删除。")
        return note

    def create(self, payload) -> Note:
        if payload.novel_id and self.session.get(Novel, payload.novel_id) is None:
            raise HTTPException(404, "内容不存在，或已被删除。")
        note = Note(id=self.identifier("note"), created_at=self.now(), **payload.model_dump())
        self.session.add(note)
        self.session.flush()
        return note

    def update(self, note_id: str, payload) -> Note:
        note = self.get(note_id)
        if payload.novel_id and self.session.get(Novel, payload.novel_id) is None:
            raise HTTPException(404, "内容不存在，或已被删除。")
        for key, value in payload.model_dump().items():
            setattr(note, key, value)
        self.session.flush()
        return note

    def delete(self, note_id: str) -> None:
        self.session.delete(self.get(note_id))


class EntityRepository:
    def __init__(self, session: Session, identifier, now):
        self.session = session
        self.identifier = identifier
        self.now = now

    def get(self, entity_id: str) -> Entity:
        entity = self.session.get(Entity, entity_id)
        if entity is None:
            raise HTTPException(404, "内容不存在，或已被删除。")
        return entity

    def list_for_novel(self, novel_id: str) -> list[Entity]:
        return list(
            self.session.scalars(
                select(Entity)
                .where(Entity.novel_id == novel_id)
                .order_by(Entity.created_at, Entity.id)
            )
        )

    def create(self, novel_id: str, payload) -> Entity:
        if self.session.get(Novel, novel_id) is None:
            raise HTTPException(404, "内容不存在，或已被删除。")
        entity = Entity(
            id=self.identifier("entity"),
            novel_id=novel_id,
            created_at=self.now(),
            **payload.model_dump(),
        )
        self.session.add(entity)
        self.session.flush()
        return entity

    def update(self, entity_id: str, payload) -> Entity:
        entity = self.get(entity_id)
        for key, value in payload.model_dump().items():
            setattr(entity, key, value)
        self.session.flush()
        return entity

    def delete(self, entity_id: str) -> None:
        self.session.delete(self.get(entity_id))
