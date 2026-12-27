"""Authored evidence linking world rules to versioned chapter text."""
import json

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.models import Chapter, Entity, WorldRuleEvidence


class WorldRuleEvidenceRepository:
    MAX_EVIDENCE_PER_RULE = 500

    def __init__(self, session: Session, identifier, now, audit):
        self.session = session
        self.identifier = identifier
        self.now = now
        self.audit = audit

    def _rule(self, entity_id: str) -> Entity:
        entity = self._entity(entity_id)
        if entity.kind != "世界规则":
            raise HTTPException(409, "该条目当前不是世界规则，无法读取规则证据。")
        return entity

    def _entity(self, entity_id: str) -> Entity:
        entity = self.session.get(Entity, entity_id)
        if entity is None:
            raise HTTPException(404, "内容不存在，或已被删除。")
        return entity

    @staticmethod
    def _view(item: WorldRuleEvidence, entity: Entity, chapter: Chapter) -> dict:
        stale_reasons = []
        if item.rule_revision != entity.rule_revision:
            stale_reasons.append("rule_updated")
        if item.chapter_revision != chapter.revision:
            stale_reasons.append("chapter_updated")
        rule_snapshot = json.loads(item.rule_snapshot_json)
        rule_snapshot.setdefault("kind", "世界规则")
        return {
            "id": item.id,
            "entity_id": item.entity_id,
            "chapter_id": item.chapter_id,
            "chapter_title": chapter.title,
            "rule_revision": item.rule_revision,
            "current_rule_revision": entity.rule_revision,
            "chapter_revision": item.chapter_revision,
            "current_chapter_revision": chapter.revision,
            "excerpt": item.excerpt,
            "quote_start": item.quote_start,
            "quote_end": item.quote_end,
            "evidence_type": item.evidence_type,
            "note": item.note,
            "rule_snapshot": rule_snapshot,
            "is_stale": bool(stale_reasons),
            "stale_reasons": stale_reasons,
            "created_at": item.created_at,
        }

    def list_for_entity(self, entity_id: str) -> list[dict]:
        entity = self._entity(entity_id)
        rows = self.session.execute(
            select(WorldRuleEvidence, Chapter)
            .join(Chapter, Chapter.id == WorldRuleEvidence.chapter_id)
            .where(WorldRuleEvidence.entity_id == entity_id)
            .order_by(WorldRuleEvidence.created_at.desc(), WorldRuleEvidence.id.desc())
        ).all()
        if entity.kind != "世界规则" and not rows:
            raise HTTPException(409, "该条目当前不是世界规则，无法读取规则证据。")
        return [self._view(item, entity, chapter) for item, chapter in rows]

    def create(self, entity_id: str, payload) -> dict:
        entity = self._rule(entity_id)
        chapter = self.session.get(Chapter, payload.chapter_id)
        if chapter is None or chapter.novel_id != entity.novel_id:
            raise HTTPException(422, "规则证据章节必须属于当前作品。")
        if payload.rule_revision != entity.rule_revision:
            raise HTTPException(409, "世界规则已更新，请刷新后重新核对规则版本。")
        if payload.chapter_revision != chapter.revision:
            raise HTTPException(409, "章节已更新，请刷新后重新选取证据原文。")
        excerpt = payload.excerpt
        quote_start = payload.quote_start
        if quote_start is None:
            quote_start = chapter.content.find(excerpt)
        if quote_start < 0 or chapter.content[quote_start:quote_start + len(excerpt)] != excerpt:
            raise HTTPException(422, "证据原文必须与所选章节当前版本中的连续文本完全一致。")
        evidence_count = self.session.execute(
            select(func.count()).select_from(WorldRuleEvidence).where(
                WorldRuleEvidence.entity_id == entity_id
            )
        ).scalar_one()
        if evidence_count >= self.MAX_EVIDENCE_PER_RULE:
            raise HTTPException(409, "单条世界规则最多保存 500 条正文证据。")
        try:
            rule = json.loads(entity.rule_json) if entity.rule_json else {
                "conditions": [],
                "applicability": "",
                "exceptions": [],
                "related_rule_ids": [],
                "first_chapter_id": None,
            }
            rule_snapshot = {
                "kind": "世界规则",
                "name": entity.name,
                "content": entity.content,
                "scope": entity.scope,
                "rule": rule,
            }
        except (TypeError, ValueError) as error:
            raise HTTPException(409, "世界规则数据损坏，暂时无法建立证据。") from error
        item = WorldRuleEvidence(
            id=self.identifier("rule-evidence"),
            entity_id=entity.id,
            chapter_id=chapter.id,
            rule_revision=entity.rule_revision,
            chapter_revision=chapter.revision,
            excerpt=excerpt,
            quote_start=quote_start,
            quote_end=quote_start + len(excerpt),
            evidence_type=payload.evidence_type,
            note=payload.note,
            rule_snapshot_json=json.dumps(rule_snapshot, ensure_ascii=False, sort_keys=True),
            created_at=self.now(),
        )
        self.session.add(item)
        self.audit.record(
            "world_rule.evidence_created",
            "world_rule_evidence",
            item.id,
            {
                "entity_id": entity.id,
                "chapter_id": chapter.id,
                "rule_revision": entity.rule_revision,
                "chapter_revision": chapter.revision,
                "evidence_type": item.evidence_type,
            },
        )
        self.session.flush()
        return self._view(item, entity, chapter)

    def delete(self, entity_id: str, evidence_id: str) -> None:
        entity = self.session.get(Entity, entity_id)
        if entity is None:
            raise HTTPException(404, "内容不存在，或已被删除。")
        item = self.session.scalar(
            select(WorldRuleEvidence).where(
                WorldRuleEvidence.id == evidence_id,
                WorldRuleEvidence.entity_id == entity_id,
            )
        )
        if item is None:
            raise HTTPException(404, "规则证据不存在，或已被删除。")
        self.audit.record(
            "world_rule.evidence_deleted",
            "world_rule_evidence",
            item.id,
            {"entity_id": entity_id, "evidence_type": item.evidence_type},
        )
        self.session.delete(item)
