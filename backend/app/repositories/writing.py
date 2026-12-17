"""Transactional repositories for writing workspace records."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from backend.app.models import (
    AuditEvent,
    Chapter,
    ChapterVersion,
    CharacterAppearance,
    CharacterKnowledge,
    CharacterRelationship,
    CharacterState,
    Entity,
    EntityVersion,
    Note,
    Novel,
    StoryEvent,
    StoryEventReference,
    StoryTimeline,
    WorldMap,
    WorldRuleEvidence,
    WritingLog,
    ForeshadowingLink,
)


def record_values(record) -> dict:
    return {column.name: getattr(record, column.name) for column in record.__table__.columns}


class AuditRepository:
    def __init__(self, session: Session, identifier, now):
        self.session = session
        self.identifier = identifier
        self.now = now

    def list(self, limit=50, before=None):
        statement = select(AuditEvent)
        if before:
            statement = statement.where(AuditEvent.created_at < before)
        events = self.session.scalars(
            statement.order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc()).limit(limit)
        )
        return [record_values(event) | {"details": json.loads(event.details)} for event in events]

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

    def context_preview(self, novel_id: str, selection):
        from backend.app.services.run_context import resolve_run_context

        return resolve_run_context(self.session, novel_id, selection)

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
        first_chapter = Chapter(
            id=self.identifier("chapter"),
            novel_id=novel.id,
            title="第一章 · 故事的开始",
            position=0,
            created_at=stamp,
            updated_at=stamp,
        )
        self.session.add(first_chapter)
        self.session.flush()
        self.session.add(ChapterVersion(
            id=self.identifier("chapter-version"), chapter_id=first_chapter.id,
            revision=1, title=first_chapter.title, content=first_chapter.content,
            status=first_chapter.status, source="system", summary="创建章节",
            created_at=stamp,
        ))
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

    def search(self, novel_id: str, query: str, limit: int = 100) -> list[dict]:
        self.get(novel_id)
        needle = query.strip()
        if not needle:
            return []
        expression = func.instr(func.lower(Chapter.content), needle.lower()) > 0
        title_expression = func.instr(func.lower(Chapter.title), needle.lower()) > 0
        chapters = self.session.scalars(
            select(Chapter).where(
                Chapter.novel_id == novel_id, expression | title_expression
            ).order_by(Chapter.position).limit(limit)
        )
        results = []
        for chapter in chapters:
            title_position = chapter.title.lower().find(needle.lower())
            content_position = chapter.content.lower().find(needle.lower())
            position = content_position if content_position >= 0 else max(0, title_position)
            source = chapter.content if content_position >= 0 else chapter.title
            start = max(0, position - 80)
            end = min(len(source), position + len(needle) + 120)
            results.append({
                "chapter_id": chapter.id, "chapter_title": chapter.title,
                "position": chapter.position, "match_index": max(0, position),
                "match_length": len(needle), "matched_title": title_position >= 0,
                "snippet": source[start:end],
            })
        return results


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
        novel = self.session.get(Novel, novel_id)
        novel.updated_at = stamp
        novel.structure_revision += 1
        self.session.flush()
        self.session.add(ChapterVersion(
            id=self.identifier("chapter-version"), chapter_id=chapter.id,
            revision=chapter.revision, title=chapter.title, content=chapter.content,
            status=chapter.status, source=payload.source,
            summary=payload.summary.strip() or "创建章节", created_at=stamp,
        ))
        self.audit.record("chapter.saved", "chapter", chapter.id)
        self.session.flush()
        return chapter

    @staticmethod
    def _summary(old_title: str, old_content: str, new_title: str, new_content: str) -> str:
        changes = []
        if old_title != new_title:
            changes.append("修改标题")
        if old_content != new_content:
            delta = len(new_content) - len(old_content)
            changes.append(f"正文字符数 {delta:+,}")
        return "、".join(changes) or "更新章节状态"

    def update(self, chapter_id: str, payload, action: str = "chapter.saved") -> Chapter:
        chapter = self.get(chapter_id)
        if chapter.revision != payload.revision:
            raise HTTPException(409, "这一章节已在其他窗口更新。请先复制当前内容，再重新加载。")
        title = payload.title.strip()
        if not title:
            raise HTTPException(422, "章节标题不能为空。")
        old_title = chapter.title
        old_content = chapter.content
        old_status = chapter.status
        if (old_title == title and old_content == payload.content and old_status == payload.status
                and payload.source == "editor" and action == "chapter.saved"):
            return chapter
        stamp = self.now()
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
        self.session.add(ChapterVersion(
            id=self.identifier("chapter-version"), chapter_id=chapter_id,
            revision=payload.revision + 1, title=title, content=payload.content,
            status=payload.status, source=payload.source,
            summary=payload.summary.strip() or self._summary(old_title, old_content, title, payload.content),
            created_at=stamp,
        ))
        novel = self.session.get(Novel, chapter.novel_id)
        novel.updated_at = stamp
        delta = max(0, self.words(payload.content) - self.words(old_content))
        day = (datetime.now(timezone.utc) + timedelta(minutes=payload.utc_offset)).date().isoformat()
        self.session.execute(
            insert(WritingLog)
            .values(day=day, count=delta)
            .on_conflict_do_update(
                index_elements=[WritingLog.day],
                set_={"count": WritingLog.count + delta},
            )
        )
        self.audit.record(action, "chapter", chapter_id, {"revision": payload.revision + 1, "source": payload.source})
        self.session.flush()
        self.session.expire(chapter)
        return self.get(chapter_id)

    def list_for_novel(self, novel_id: str) -> list[Chapter]:
        return list(
            self.session.scalars(
                select(Chapter).where(Chapter.novel_id == novel_id).order_by(Chapter.position)
            )
        )

    def history(self, chapter_id: str) -> list[ChapterVersion]:
        self.get(chapter_id)
        return list(
            self.session.scalars(
                select(ChapterVersion)
                .where(ChapterVersion.chapter_id == chapter_id)
                .order_by(ChapterVersion.revision.desc(), ChapterVersion.created_at.desc(), ChapterVersion.id.desc())
            )
        )

    def mark_version(self, chapter_id: str, version_id: str, payload) -> ChapterVersion:
        chapter = self.get(chapter_id)
        if chapter.revision != payload.revision:
            raise HTTPException(409, "章节已在其他窗口更新，请刷新后再标记。")
        version = self.session.scalar(
            select(ChapterVersion).where(
                ChapterVersion.id == version_id, ChapterVersion.chapter_id == chapter_id,
            )
        )
        if version is None:
            raise HTTPException(404, "章节版本不存在。")
        version.label = payload.label
        self.audit.record("chapter.version_marked", "chapter", chapter_id, {"revision": version.revision})
        self.session.flush()
        return version

    def restore_version(self, chapter_id: str, version_id: str, expected_revision: int) -> Chapter:
        chapter = self.get(chapter_id)
        if chapter.revision != expected_revision:
            raise HTTPException(409, "章节已在其他窗口更新，请刷新后再恢复。")
        version = self.session.scalar(select(ChapterVersion).where(
            ChapterVersion.id == version_id, ChapterVersion.chapter_id == chapter_id
        ))
        if version is None:
            raise HTTPException(404, "章节版本不存在。")
        from backend.app.schemas.writing import ChapterPatch

        payload = ChapterPatch(
            title=version.title, content=version.content, status=version.status,
            revision=expected_revision, source="restore",
            summary=f"恢复第 {version.revision} 版",
        )
        return self.update(chapter_id, payload, action="chapter.restored")

    def reorder(self, novel_id: str, payload) -> list[Chapter]:
        novel = self.session.get(Novel, novel_id)
        if novel is None:
            raise HTTPException(404, "内容不存在，或已被删除。")
        if novel.structure_revision != payload.structure_revision:
            raise HTTPException(409, "章节目录已在其他窗口变更，请刷新后再排序。")
        chapters = self.list_for_novel(novel_id)
        current_ids = {chapter.id for chapter in chapters}
        if set(payload.chapter_ids) != current_ids or len(payload.chapter_ids) != len(chapters):
            raise HTTPException(422, "排序必须包含当前作品的全部章节，且不能包含其他作品章节。")
        stamp = self.now()
        result = self.session.execute(
            update(Novel).where(
                Novel.id == novel_id, Novel.structure_revision == payload.structure_revision
            ).values(structure_revision=Novel.structure_revision + 1, updated_at=stamp)
        )
        if result.rowcount != 1:
            raise HTTPException(409, "章节目录已在其他窗口变更，请刷新后再排序。")
        for position, chapter_id in enumerate(payload.chapter_ids):
            self.session.execute(
                update(Chapter).where(Chapter.id == chapter_id, Chapter.novel_id == novel_id)
                .values(position=position)
            )
        self.audit.record("chapters.reordered", "novel", novel_id, {"count": len(chapters)})
        self.session.flush()
        return self.list_for_novel(novel_id)


class NoteRepository:
    def __init__(self, session: Session, identifier, now):
        self.session = session
        self.identifier = identifier
        self.now = now

    def list(self):
        return list(self.session.scalars(select(Note).order_by(Note.created_at.desc())))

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
    def __init__(self, session: Session, identifier, now, audit: AuditRepository):
        self.session = session
        self.identifier = identifier
        self.now = now
        self.audit = audit

    @staticmethod
    def _decode(value, fallback):
        try:
            parsed = json.loads(value) if value else fallback
        except (TypeError, ValueError):
            return fallback
        if fallback is None:
            return parsed if isinstance(parsed, dict) else fallback
        return parsed if isinstance(parsed, type(fallback)) else fallback

    def view(self, entity: Entity) -> dict:
        result = record_values(entity)
        result["tags"] = self._decode(entity.tags_json, [])
        result["relationships"] = self._decode(entity.relationships_json, [])
        result["rule"] = self._decode(entity.rule_json, None) if entity.rule_json else None
        result["character_profile"] = self._decode(entity.character_profile_json, None) if entity.character_profile_json else None
        result["jung"] = self._decode(entity.jung_json, None) if entity.jung_json else None
        result["bazi"] = self._decode(entity.bazi_json, None) if entity.bazi_json else None
        result["ocean"] = self._decode(entity.ocean_json, None) if entity.ocean_json else None
        for key in ("tags_json", "relationships_json", "rule_json", "character_profile_json", "jung_json", "bazi_json", "ocean_json"):
            result.pop(key, None)
        return result

    def _validate_relations(self, novel_id: str, relationships: list[dict], rule: dict | None, entity_id: str | None = None):
        seen = set()
        for relation in relationships:
            target_type = relation["target_type"]
            target_id = relation["target_id"]
            key = (target_type, target_id, relation["relation"])
            if key in seen:
                raise HTTPException(422, "关联目标重复。")
            seen.add(key)
            if target_type == "entity":
                if target_id == entity_id:
                    raise HTTPException(422, "设定不能关联自身。")
                target = self.session.get(Entity, target_id)
            else:
                target = self.session.get(Chapter, target_id)
            if target is None or target.novel_id != novel_id:
                raise HTTPException(422, "关联对象必须属于当前作品。")

        if rule is None:
            return
        chapter_id = rule.get("first_chapter_id")
        if chapter_id:
            chapter = self.session.get(Chapter, chapter_id)
            if chapter is None or chapter.novel_id != novel_id:
                raise HTTPException(422, "规则首次出现章节必须属于当前作品。")
        for rule_id in rule.get("related_rule_ids", []):
            related_rule = self.session.get(Entity, rule_id)
            if related_rule is None or related_rule.novel_id != novel_id or related_rule.kind != "世界规则":
                raise HTTPException(422, "关联规则必须属于当前作品。")

    def _values(self, data: dict, entity: Entity | None = None) -> dict:
        current_rule = self._decode(entity.rule_json, None) if entity and entity.rule_json else None
        values = {
            "name": data.get("name", entity.name if entity else ""),
            "kind": data.get("kind", entity.kind if entity else ""),
            "content": data.get("content", entity.content if entity else ""),
            "status": data.get("status", entity.status if entity else "草稿") or (entity.status if entity else "草稿"),
            "tags": data.get("tags", self._decode(entity.tags_json, []) if entity else []),
            "scope": data.get("scope", entity.scope if entity else "") or "",
            "relationships": data.get("relationships", self._decode(entity.relationships_json, []) if entity else []),
            "notes": data.get("notes", entity.notes if entity else "") or "",
            "rule": data.get("rule", current_rule),
            "character_profile": data.get("character_profile", self._decode(entity.character_profile_json, None) if entity and entity.character_profile_json else None),
            "jung": data.get("jung", self._decode(entity.jung_json, None) if entity and entity.jung_json else None),
            "bazi": data.get("bazi", self._decode(entity.bazi_json, None) if entity and entity.bazi_json else None),
            "ocean": data.get("ocean", self._decode(entity.ocean_json, None) if entity and entity.ocean_json else None),
        }
        if values["kind"] == "世界规则" and values["rule"] is None:
            values["rule"] = {
                "conditions": [],
                "applicability": "",
                "exceptions": [],
                "related_rule_ids": [],
                "first_chapter_id": None,
            }
        if values["kind"] != "世界规则":
            values["rule"] = None
        if values["kind"] != "角色":
            if any(data.get(key) is not None for key in ("character_profile", "jung", "bazi", "ocean")):
                raise HTTPException(422, "人物档案、心理模型和生辰八字仅适用于角色。")
            values["character_profile"] = None
            values["jung"] = None
            values["bazi"] = None
            values["ocean"] = None
        return values

    def _validate_values(self, novel_id: str, values: dict, entity_id: str | None = None) -> None:
        self._validate_relations(novel_id, values["relationships"], values["rule"], entity_id)
        if values["ocean"]:
            chapter_ids = {
                values["ocean"][key]["chapter_id"]
                for key in ("openness", "conscientiousness", "extraversion", "agreeableness", "neuroticism")
                if values["ocean"][key]["chapter_id"]
            }
            for chapter_id in chapter_ids:
                chapter = self.session.get(Chapter, chapter_id)
                if chapter is None or chapter.novel_id != novel_id:
                    raise HTTPException(422, "大五人格证据章节必须属于当前作品。")

    def _snapshot(self, entity: Entity) -> None:
        self.session.add(
            EntityVersion(
                id=self.identifier("entity-version"),
                entity_id=entity.id,
                revision=entity.revision,
                snapshot_json=json.dumps(self.view(entity), ensure_ascii=False),
                created_at=self.now(),
            )
        )

    def _trim_versions(self, entity_id: str) -> None:
        old_versions = list(
            self.session.scalars(
                select(EntityVersion)
                .where(EntityVersion.entity_id == entity_id)
                .order_by(EntityVersion.revision.desc(), EntityVersion.id.desc())
                .offset(50)
            )
        )
        for version in old_versions:
            self.session.delete(version)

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
        values = self._values(payload.model_dump())
        self._validate_values(novel_id, values)
        stamp = self.now()
        entity = Entity(
            id=self.identifier("entity"),
            novel_id=novel_id,
            created_at=stamp,
            updated_at=stamp,
            revision=1,
            name=values["name"],
            kind=values["kind"],
            content=values["content"],
            status=values["status"],
            tags_json=json.dumps(values["tags"], ensure_ascii=False),
            scope=values["scope"],
            relationships_json=json.dumps(values["relationships"], ensure_ascii=False),
            notes=values["notes"],
            rule_json=json.dumps(values["rule"], ensure_ascii=False) if values["rule"] else None,
            character_profile_json=json.dumps(values["character_profile"], ensure_ascii=False) if values["character_profile"] else None,
            jung_json=json.dumps(values["jung"], ensure_ascii=False) if values["jung"] else None,
            bazi_json=json.dumps(values["bazi"], ensure_ascii=False) if values["bazi"] else None,
            ocean_json=json.dumps(values["ocean"], ensure_ascii=False) if values["ocean"] else None,
            rule_revision=1 if values["rule"] else 0,
        )
        self.session.add(entity)
        self.session.flush()
        self.audit.record("worldbuilding.created", "entity", entity.id, {"kind": entity.kind})
        return entity

    def update(self, entity_id: str, payload) -> Entity:
        entity = self.get(entity_id)
        data = payload.model_dump(include=payload.model_fields_set)
        expected_revision = data.pop("revision", None)
        if expected_revision is not None and entity.revision != expected_revision:
            raise HTTPException(409, "这条设定已在其他窗口更新，请重新加载后再保存。")
        values = self._values(data, entity)
        self._validate_values(entity.novel_id, values, entity.id)
        current = self.view(entity)
        changed = any(
            values[key] != current[key]
            for key in ("name", "kind", "content", "status", "tags", "scope", "relationships", "notes", "rule", "character_profile", "jung", "bazi", "ocean")
        )
        if changed:
            current_revision = entity.revision
            rule_changed = (
                entity.kind == "世界规则" or values["kind"] == "世界规则"
            ) and any(values[key] != current[key] for key in ("kind", "content", "scope", "rule"))
            next_rule_revision = entity.rule_revision + int(rule_changed)
            self._snapshot(entity)
            self.session.flush()
            result = self.session.execute(
                update(Entity)
                .where(Entity.id == entity_id, Entity.revision == current_revision)
                .values(
                    name=values["name"],
                    kind=values["kind"],
                    content=values["content"],
                    status=values["status"],
                    tags_json=json.dumps(values["tags"], ensure_ascii=False),
                    scope=values["scope"],
                    relationships_json=json.dumps(values["relationships"], ensure_ascii=False),
                    notes=values["notes"],
                    rule_json=json.dumps(values["rule"], ensure_ascii=False) if values["rule"] else None,
                    character_profile_json=json.dumps(values["character_profile"], ensure_ascii=False) if values["character_profile"] else None,
                    jung_json=json.dumps(values["jung"], ensure_ascii=False) if values["jung"] else None,
                    bazi_json=json.dumps(values["bazi"], ensure_ascii=False) if values["bazi"] else None,
                    ocean_json=json.dumps(values["ocean"], ensure_ascii=False) if values["ocean"] else None,
                    rule_revision=next_rule_revision,
                    revision=current_revision + 1,
                    updated_at=self.now(),
                )
            )
            if result.rowcount != 1:
                raise HTTPException(409, "这条设定已在其他窗口更新，请重新加载后再保存。")
            self.audit.record("worldbuilding.updated", "entity", entity.id, {
                "revision": current_revision + 1,
                "rule_revision": next_rule_revision,
            })
            self.session.refresh(entity)
            self._trim_versions(entity.id)
        self.session.flush()
        return entity

    def versions(self, entity_id: str) -> list[dict]:
        self.get(entity_id)
        versions = self.session.scalars(
            select(EntityVersion)
            .where(EntityVersion.entity_id == entity_id)
            .order_by(EntityVersion.revision.desc(), EntityVersion.id.desc())
        )
        return [
            {
                "id": version.id,
                "revision": version.revision,
                "created_at": version.created_at,
                "snapshot": json.loads(version.snapshot_json),
            }
            for version in versions
        ]

    def restore(self, entity_id: str, version_id: str, expected_revision: int) -> Entity:
        entity = self.get(entity_id)
        if entity.revision != expected_revision:
            raise HTTPException(409, "这条设定已在其他窗口更新，请重新加载后再恢复。")
        version = self.session.scalar(
            select(EntityVersion).where(
                EntityVersion.id == version_id, EntityVersion.entity_id == entity_id
            )
        )
        if version is None:
            raise HTTPException(404, "设定版本不存在，或已被清理。")
        snapshot = json.loads(version.snapshot_json)
        for key in ("character_profile", "jung", "bazi", "ocean"):
            snapshot.setdefault(key, None)
        values = self._values(snapshot, entity)
        self._validate_values(entity.novel_id, values, entity.id)
        current_revision = entity.revision
        current = self.view(entity)
        rule_changed = (
            entity.kind == "世界规则" or values["kind"] == "世界规则"
        ) and any(values[key] != current[key] for key in ("kind", "content", "scope", "rule"))
        next_rule_revision = entity.rule_revision + int(rule_changed)
        self._snapshot(entity)
        self.session.flush()
        result = self.session.execute(
            update(Entity)
            .where(Entity.id == entity_id, Entity.revision == current_revision)
            .values(
                name=values["name"],
                kind=values["kind"],
                content=values["content"],
                status=values["status"],
                tags_json=json.dumps(values["tags"], ensure_ascii=False),
                scope=values["scope"],
                relationships_json=json.dumps(values["relationships"], ensure_ascii=False),
                notes=values["notes"],
                rule_json=json.dumps(values["rule"], ensure_ascii=False) if values["rule"] else None,
                character_profile_json=json.dumps(values["character_profile"], ensure_ascii=False) if values["character_profile"] else None,
                jung_json=json.dumps(values["jung"], ensure_ascii=False) if values["jung"] else None,
                bazi_json=json.dumps(values["bazi"], ensure_ascii=False) if values["bazi"] else None,
                ocean_json=json.dumps(values["ocean"], ensure_ascii=False) if values["ocean"] else None,
                rule_revision=next_rule_revision,
                revision=current_revision + 1,
                updated_at=self.now(),
            )
        )
        if result.rowcount != 1:
            raise HTTPException(409, "这条设定已在其他窗口更新，请重新加载后再恢复。")
        self.audit.record("worldbuilding.restored", "entity", entity.id, {"source_revision": version.revision})
        self.session.refresh(entity)
        self._trim_versions(entity.id)
        return entity

    def impact(self, entity_id: str) -> dict:
        entity = self.get(entity_id)
        entries = self.list_for_novel(entity.novel_id)
        chapters = list(self.session.scalars(
            select(Chapter).where(Chapter.novel_id == entity.novel_id).order_by(Chapter.position)
        ))
        entry_by_id = {item.id: item for item in entries}
        chapter_by_id = {item.id: item for item in chapters}
        links = []

        def add_incoming(
            character: Entity,
            relation: str,
            evidence: str,
            source_type: str,
            source_id: str,
            source_field: str,
            source_revision: int,
            source_details: dict | None = None,
        ) -> None:
            link = {
                "direction": "incoming",
                "relation": relation,
                "evidence": evidence,
                "target_type": "entity",
                "target_id": character.id,
                "target_name": character.name,
                "kind": character.kind,
                "source_type": source_type,
                "source_id": source_id,
                "source_field": source_field,
                "source_revision": source_revision,
            }
            if source_details is not None:
                link["source_details"] = source_details
            links.append(link)

        for index, relation in enumerate(self.view(entity)["relationships"]):
            target = entry_by_id.get(relation["target_id"]) if relation["target_type"] == "entity" else chapter_by_id.get(relation["target_id"])
            if target:
                links.append({
                    "direction": "outgoing", "relation": relation["relation"],
                    "evidence": relation["evidence"], "target_type": relation["target_type"],
                    "target_id": target.id,
                    "target_name": target.name if relation["target_type"] == "entity" else target.title,
                    "kind": target.kind if relation["target_type"] == "entity" else "章节",
                    "source_type": "entity", "source_id": entity.id,
                    "source_field": f"relationships[{index}]", "source_revision": entity.revision,
                })
        rule = self._decode(entity.rule_json, {}) if entity.rule_json else {}
        for index, rule_id in enumerate(rule.get("related_rule_ids", [])):
            target = entry_by_id.get(rule_id)
            if target:
                links.append({
                    "direction": "outgoing", "relation": "关联规则", "evidence": "",
                    "target_type": "entity", "target_id": target.id,
                    "target_name": target.name, "kind": target.kind,
                    "source_type": "entity", "source_id": entity.id,
                    "source_field": f"rule.related_rule_ids[{index}]",
                    "source_revision": entity.revision,
                })
        if rule.get("first_chapter_id") in chapter_by_id:
            target = chapter_by_id[rule["first_chapter_id"]]
            links.append({
                "direction": "outgoing", "relation": "首次出现", "evidence": "",
                "target_type": "chapter", "target_id": target.id,
                "target_name": target.title, "kind": "章节",
                "source_type": "entity", "source_id": entity.id,
                "source_field": "rule.first_chapter_id", "source_revision": entity.revision,
            })
        evidence_rows = self.session.execute(
            select(WorldRuleEvidence, Chapter)
            .join(Chapter, Chapter.id == WorldRuleEvidence.chapter_id)
            .where(WorldRuleEvidence.entity_id == entity.id)
            .order_by(WorldRuleEvidence.created_at.desc(), WorldRuleEvidence.id.desc())
        )
        for evidence, chapter in evidence_rows:
            evidence_type = {
                "supports": "支持证据",
                "contradicts": "反例证据",
                "exception": "例外证据",
            }.get(evidence.evidence_type, "正文证据")
            links.append({
                "direction": "outgoing",
                "relation": f"规则正文证据 · {evidence_type}",
                "evidence": evidence.excerpt,
                "target_type": "chapter",
                "target_id": chapter.id,
                "target_name": chapter.title,
                "kind": "章节",
                "rule_revision": evidence.rule_revision,
                "chapter_revision": evidence.chapter_revision,
                "is_stale": evidence.rule_revision != entity.rule_revision or evidence.chapter_revision != chapter.revision,
                "source_type": "world_rule_evidence",
                "source_id": evidence.id,
                "source_field": "excerpt",
                "source_revision": evidence.chapter_revision,
                "source_details": {
                    "evidence_type": evidence_type,
                    "note": evidence.note,
                    "chapter_title": chapter.title,
                    "quote_start": evidence.quote_start,
                    "quote_end": evidence.quote_end,
                },
            })
        chapter_text_candidate_count = 0
        search_term = entity.name.strip()
        if search_term:
            for chapter in chapters:
                first_match = chapter.content.find(search_term)
                if first_match < 0:
                    continue
                mention_count = 0
                offset = 0
                while True:
                    match = chapter.content.find(search_term, offset)
                    if match < 0:
                        break
                    mention_count += 1
                    offset = match + 1
                excerpt_start = max(0, first_match - 72)
                excerpt_end = min(len(chapter.content), first_match + len(search_term) + 72)
                excerpt = chapter.content[excerpt_start:excerpt_end].strip()
                links.append({
                    "direction": "incoming",
                    "relation": "正文名称提及（待核验）",
                    "evidence": excerpt,
                    "target_type": "chapter",
                    "target_id": chapter.id,
                    "target_name": chapter.title,
                    "kind": "章节",
                    "source_type": "chapter_text",
                    "source_id": chapter.id,
                    "source_field": "content",
                    "source_revision": chapter.revision,
                    "mention_count": mention_count,
                })
                chapter_text_candidate_count += 1
        for source in entries:
            if source.id == entity.id:
                continue
            source_view = self.view(source)
            for index, relation in enumerate(source_view["relationships"]):
                if relation["target_type"] == "entity" and relation["target_id"] == entity.id:
                    add_incoming(
                        source, relation["relation"], relation["evidence"],
                        "entity", source.id, f"relationships[{index}]", source.revision,
                    )
            source_rule = source_view["rule"] or {}
            for index, rule_id in enumerate(source_rule.get("related_rule_ids", [])):
                if rule_id == entity.id:
                    add_incoming(
                        source, "关联规则", "", "entity", source.id,
                        f"rule.related_rule_ids[{index}]", source.revision,
                    )

        event_references = self.session.execute(
            select(StoryEventReference, StoryEvent)
            .join(
                StoryEvent,
                (StoryEvent.id == StoryEventReference.event_id)
                & (StoryEvent.novel_id == StoryEventReference.novel_id),
            )
            .where(
                StoryEventReference.novel_id == entity.novel_id,
                StoryEventReference.target_type == "entity",
                StoryEventReference.target_id == entity.id,
            )
            .order_by(StoryEvent.updated_at.desc(), StoryEvent.id)
        )
        for reference, story_event in event_references:
            links.append({
                "direction": "incoming",
                "relation": reference.relation,
                "evidence": reference.evidence,
                "target_type": "event",
                "target_id": story_event.id,
                "target_name": story_event.title,
                "kind": "故事事件",
                "source_type": "story_event",
                "source_id": story_event.id,
                "source_field": f"references.entity:{entity.id}",
                "source_revision": story_event.revision,
                "source_details": {
                    "event_title": story_event.title,
                    "event_description": story_event.description,
                    "world_time": story_event.world_time,
                    "narrative_time": story_event.narrative_time,
                },
            })

        state_references = self.session.execute(
            select(CharacterState, Entity)
            .join(Entity, Entity.id == CharacterState.character_id)
            .where(
                Entity.novel_id == entity.novel_id,
                (CharacterState.location_entity_id == entity.id)
                | (CharacterState.faction_entity_id == entity.id)
                | (CharacterState.recent_event_entity_id == entity.id),
            )
        )
        for state, character in state_references:
            for field, label in (
                ("location_entity_id", "人物当前所在地点"),
                ("faction_entity_id", "人物所属阵营"),
                ("recent_event_entity_id", "人物最近事件"),
            ):
                if getattr(state, field) == entity.id:
                    context = "；".join(value for value in (state.story_time, state.action, state.mental_state) if value)
                    variables = self._decode(state.variables_json, [])
                    state_details = {
                        "story_time": state.story_time,
                        "action": state.action,
                        "goal": state.goal,
                        "mental_state": state.mental_state,
                        "location": entry_by_id.get(state.location_entity_id).name if state.location_entity_id in entry_by_id else "",
                        "faction": entry_by_id.get(state.faction_entity_id).name if state.faction_entity_id in entry_by_id else "",
                        "recent_event": entry_by_id.get(state.recent_event_entity_id).name if state.recent_event_entity_id in entry_by_id else "",
                        "trigger_chapter": chapter_by_id.get(state.trigger_chapter_id).title if state.trigger_chapter_id in chapter_by_id else "",
                        "next_appearance_chapter": chapter_by_id.get(state.next_appearance_chapter_id).title if state.next_appearance_chapter_id in chapter_by_id else "",
                        "variables": "；".join(
                            f"{variable.get('label') or variable.get('key')}: {variable.get('value')}"
                            for variable in variables
                            if isinstance(variable, dict) and (variable.get("label") or variable.get("key"))
                        ),
                    }
                    add_incoming(
                        character, label, context, "character_state", state.id,
                        field, state.revision, state_details,
                    )

        knowledge_references = self.session.execute(
            select(CharacterKnowledge, Entity)
            .join(Entity, Entity.id == CharacterKnowledge.character_id)
            .where(
                Entity.novel_id == entity.novel_id,
                CharacterKnowledge.target_type == "entity",
                CharacterKnowledge.target_id == entity.id,
            )
        )
        for knowledge, character in knowledge_references:
            evidence = "；".join(value for value in (knowledge.title, knowledge.description, knowledge.reason) if value)
            source_chapter = chapter_by_id.get(knowledge.source_chapter_id)
            target = entry_by_id.get(knowledge.target_id) if knowledge.target_type == "entity" else chapter_by_id.get(knowledge.target_id)
            add_incoming(
                character, "人物认知关联", evidence, "character_knowledge",
                knowledge.id, "target_id", knowledge.revision, {
                    "title": knowledge.title,
                    "description": knowledge.description,
                    "awareness": knowledge.awareness,
                    "certainty": knowledge.certainty,
                    "target": target.name if target else "",
                    "source_chapter": source_chapter.title if source_chapter else "",
                    "story_time": knowledge.story_time,
                    "reason": knowledge.reason,
                },
            )

        appearance_references = self.session.execute(
            select(CharacterAppearance, Entity)
            .join(Entity, Entity.id == CharacterAppearance.character_id)
            .where(
                Entity.novel_id == entity.novel_id,
                CharacterAppearance.event_entity_id == entity.id,
            )
        )
        for appearance, character in appearance_references:
            evidence = "；".join(value for value in (appearance.story_time, appearance.role_in_scene, appearance.summary) if value)
            chapter = chapter_by_id.get(appearance.chapter_id)
            event = entry_by_id.get(appearance.event_entity_id)
            add_incoming(
                character, "人物出场关联事件", evidence, "character_appearance",
                appearance.id, "event_entity_id", appearance.revision, {
                    "chapter": chapter.title if chapter else "",
                    "event": event.name if event else "",
                    "story_time": appearance.story_time,
                    "appearance_type": appearance.appearance_type,
                    "role_in_scene": appearance.role_in_scene,
                    "summary": appearance.summary,
                },
            )

        relationships = self.session.scalars(
            select(CharacterRelationship).where(
                CharacterRelationship.novel_id == entity.novel_id,
                CharacterRelationship.event_entity_id == entity.id,
            )
        )
        for relationship in relationships:
            character_ids = {relationship.left_character_id, relationship.right_character_id}
            characters = self.session.scalars(
                select(Entity).where(Entity.novel_id == entity.novel_id, Entity.id.in_(character_ids))
            )
            evidence = "；".join(value for value in (
                relationship.change_reason,
                relationship.start_story_time,
                relationship.left_perception,
                relationship.right_perception,
            ) if value)
            for character in characters:
                add_incoming(
                    character, f"人物关系变化事件（{relationship.relation_type}）", evidence,
                    "character_relationship", relationship.id, "event_entity_id",
                    relationship.revision, {
                        "left_character": entry_by_id.get(relationship.left_character_id).name if relationship.left_character_id in entry_by_id else "",
                        "right_character": entry_by_id.get(relationship.right_character_id).name if relationship.right_character_id in entry_by_id else "",
                        "relation_type": relationship.relation_type,
                        "strength": relationship.strength,
                        "is_public": relationship.is_public,
                        "left_perception": relationship.left_perception,
                        "right_perception": relationship.right_perception,
                        "start_story_time": relationship.start_story_time,
                        "end_story_time": relationship.end_story_time,
                        "change_reason": relationship.change_reason,
                        "event": entry_by_id.get(relationship.event_entity_id).name if relationship.event_entity_id in entry_by_id else "",
                        "status": relationship.status,
                    },
                )
        map_references = []
        maps = self.session.scalars(
            select(WorldMap).where(WorldMap.novel_id == entity.novel_id)
            .order_by(WorldMap.updated_at.desc(), WorldMap.id)
        )
        for world_map in maps:
            document = self._decode(world_map.document_json, {})
            for object_index, item in enumerate(document.get("objects", [])):
                for binding_index, binding in enumerate(item.get("bindings", [])):
                    if binding.get("target_type") == "entity" and binding.get("target_id") == entity.id:
                        map_references.append({
                            "map_id": world_map.id, "map_name": world_map.name,
                            "object_id": item["id"], "object_name": item.get("name", ""),
                            "relation": binding.get("relation", "关联"),
                            "evidence": binding.get("evidence", ""),
                            "source_type": "map_object",
                            "source_id": item["id"],
                            "source_field": f"objects[{object_index}].bindings[{binding_index}].target_id",
                            "source_revision": world_map.revision,
                        })
        return {
            "entry": self.view(entity), "references": links, "map_references": map_references,
            "count": len(links) + len(map_references),
            "candidate_count": chapter_text_candidate_count,
            "mutates_data": False,
        }

    def delete(self, entity_id: str) -> None:
        entity = self.get(entity_id)
        for source in self.list_for_novel(entity.novel_id):
            if source.id == entity.id:
                continue
            source_view = self.view(source)
            rule = source_view["rule"] or {}
            if any(item["target_type"] == "entity" and item["target_id"] == entity.id for item in source_view["relationships"]) or entity.id in rule.get("related_rule_ids", []):
                raise HTTPException(409, "该设定仍被其他条目引用，请先解除关联后再删除。")
        event_reference = self.session.scalar(
            select(StoryEventReference.event_id)
            .where(
                StoryEventReference.novel_id == entity.novel_id,
                StoryEventReference.target_type == "entity",
                StoryEventReference.target_id == entity.id,
            )
            .limit(1)
        )
        if event_reference is not None:
            raise HTTPException(409, "该设定仍被故事事件引用，请先解除事件关联后再删除。")
        foreshadowing_reference = self.session.scalar(
            select(ForeshadowingLink.foreshadowing_id)
            .where(
                ForeshadowingLink.novel_id == entity.novel_id,
                ForeshadowingLink.target_type == "entity",
                ForeshadowingLink.target_id == entity.id,
            )
            .limit(1)
        )
        if foreshadowing_reference is not None:
            raise HTTPException(409, "该设定仍被伏笔引用，请先解除伏笔关联后再删除。")
        scoped_timeline = self.session.scalar(
            select(StoryTimeline.id)
            .where(
                StoryTimeline.novel_id == entity.novel_id,
                StoryTimeline.kind.in_(("character", "location", "plotline")),
                StoryTimeline.scope_id == entity.id,
            )
            .limit(1)
        )
        if scoped_timeline is not None:
            raise HTTPException(409, "该设定仍被时间线用作范围目标，请先修改或删除时间线后再删除。")
        self.audit.record("worldbuilding.deleted", "entity", entity.id, {"kind": entity.kind})
        self.session.delete(entity)
