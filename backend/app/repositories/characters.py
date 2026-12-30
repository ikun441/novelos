"""Transactional persistence for the character domain."""
from __future__ import annotations

import json
import re

from fastapi import HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from backend.app.models import Chapter, Entity, Novel, Run
from backend.app.models.characters import (
    CharacterAppearance,
    CharacterDomainVersion,
    CharacterKnowledge,
    CharacterRelationship,
    CharacterState,
    CharacterStateSuggestion,
)
from backend.app.repositories.mutations import affected_rows
from backend.app.repositories.writing import record_values
from backend.app.schemas.writing import CharacterStateSuggestionProposal

STATE_SUGGESTION_PATTERN = re.compile(
    r"```novelos?-state-proposal\s*(\{.*?\})\s*```", re.DOTALL
)
REFERENCE_KINDS = {
    "location_entity_id": ("地理", "地点", "区域", "城市", "国家"),
    "faction_entity_id": ("阵营", "组织", "势力"),
    "recent_event_entity_id": ("事件", "剧情事件", "剧情节点"),
}


class CharacterRepository:
    def __init__(self, session: Session, identifier, now, audit):
        self.session = session
        self.identifier = identifier
        self.now = now
        self.audit = audit

    def get_character(self, character_id: str) -> Entity:
        character = self.session.get(Entity, character_id)
        if character is None or character.kind != "角色":
            raise HTTPException(404, "人物不存在，或已被删除。")
        return character

    def _check_novel(self, novel_id: str) -> Novel:
        novel = self.session.get(Novel, novel_id)
        if novel is None:
            raise HTTPException(404, "作品不存在，或已被删除。")
        return novel

    def _check_entity(
        self, novel_id: str, entity_id: str | None, field: str | None = None, *, previous: str | None = None,
    ) -> None:
        if entity_id is None:
            return
        entity = self.session.get(Entity, entity_id)
        if entity is None or entity.novel_id != novel_id:
            raise HTTPException(422, "人物关联的设定必须属于当前作品。")
        if field and previous != entity_id and entity.kind not in REFERENCE_KINDS[field]:
            raise HTTPException(422, "关联类型不匹配，请选择" + "、".join(REFERENCE_KINDS[field]) + "。")

    def _check_chapter(self, novel_id: str, chapter_id: str | None) -> None:
        if chapter_id is None:
            return
        chapter = self.session.get(Chapter, chapter_id)
        if chapter is None or chapter.novel_id != novel_id:
            raise HTTPException(422, "人物关联的章节必须属于当前作品。")

    def _version(self, character_id: str, record_type: str, record_id: str, revision: int, snapshot: dict, reason: str = "") -> None:
        self.session.add(CharacterDomainVersion(
            id=self.identifier("character-version"),
            character_id=character_id,
            record_type=record_type,
            record_id=record_id,
            revision=revision,
            snapshot_json=json.dumps(snapshot, ensure_ascii=False, allow_nan=False),
            reason=reason,
            created_at=self.now(),
        ))

    @staticmethod
    def _state_values(state: CharacterState | None) -> dict:
        if state is None:
            return {
                "location_entity_id": None, "story_time": "", "faction_entity_id": None,
                "trigger_chapter_id": None,
                "action": "", "goal": "", "mental_state": "",
                "recent_event_entity_id": None, "next_appearance_chapter_id": None,
                "variables": [], "revision": 0, "updated_at": None,
            }
        result = record_values(state)
        try:
            result["variables"] = json.loads(result.pop("variables_json") or "[]")
        except (TypeError, ValueError) as error:
            raise HTTPException(409, "人物状态变量数据损坏，请从历史记录恢复。") from error
        return result

    def state(self, character_id: str) -> dict:
        self.get_character(character_id)
        state = self.session.scalar(select(CharacterState).where(CharacterState.character_id == character_id))
        return self._state_values(state)

    def capture_state_suggestion(self, run_id: str, character_id: str, output: str) -> dict | None:
        run = self.session.get(Run, run_id)
        if (run is None or run.character_id != character_id
                or not run.prompt.startswith("【人物状态建议】")):
            return None
        match = STATE_SUGGESTION_PATTERN.search(output)
        if match is None:
            return None
        try:
            proposal = CharacterStateSuggestionProposal.model_validate_json(match.group(1))
        except (ValueError, TypeError):
            return None
        character = self.get_character(character_id)
        changes = proposal.changes.model_dump(mode="json", exclude_unset=True)
        for field in REFERENCE_KINDS:
            if field in changes:
                self._check_entity(character.novel_id, changes[field], field)
        for field in ("trigger_chapter_id", "next_appearance_chapter_id"):
            if field in changes:
                self._check_chapter(character.novel_id, changes[field])
        if self.session.scalar(select(CharacterStateSuggestion.id).where(
            CharacterStateSuggestion.run_id == run_id
        )):
            return None
        stamp = self.now()
        suggestion = CharacterStateSuggestion(
            id=self.identifier("character-state-suggestion"),
            character_id=character_id, run_id=run_id,
            base_revision=proposal.base_revision,
            changes_json=json.dumps(changes, ensure_ascii=False, allow_nan=False),
            reason=proposal.reason, evidence=proposal.evidence, status="pending",
            created_at=stamp, updated_at=stamp,
        )
        self.session.add(suggestion)
        self.session.flush()
        self.audit.record("character.state_suggestion_created", "entity", character_id, {
            "suggestion_id": suggestion.id, "run_id": run_id,
            "base_revision": proposal.base_revision,
            "changed_fields": sorted(changes),
        })
        return self._state_suggestion_view(suggestion)

    def state_suggestions(self, character_id: str) -> list[dict]:
        self.get_character(character_id)
        records = self.session.scalars(select(CharacterStateSuggestion).where(
            CharacterStateSuggestion.character_id == character_id
        ).order_by(CharacterStateSuggestion.created_at.desc(), CharacterStateSuggestion.id.desc()))
        return [self._state_suggestion_view(item) for item in records]

    def accept_state_suggestion(self, character_id: str, suggestion_id: str) -> dict:
        self.get_character(character_id)
        suggestion = self.session.scalar(select(CharacterStateSuggestion).where(
            CharacterStateSuggestion.id == suggestion_id,
            CharacterStateSuggestion.character_id == character_id,
        ))
        if suggestion is None:
            raise HTTPException(404, "人物状态建议不存在，或不属于当前人物。")
        claimed = self.session.execute(update(CharacterStateSuggestion).where(
            CharacterStateSuggestion.id == suggestion_id,
            CharacterStateSuggestion.character_id == character_id,
            CharacterStateSuggestion.status == "pending",
        ).values(status="accepting", updated_at=self.now()))
        if affected_rows(claimed) != 1:
            raise HTTPException(409, "此人物状态建议已处理，请刷新后查看。")
        current = self.session.scalar(select(CharacterState).where(
            CharacterState.character_id == character_id
        ))
        revision = current.revision if current else 0
        if revision != suggestion.base_revision:
            raise HTTPException(409, "人物状态已变化，此建议基于旧版本生成，请重新生成建议。")
        try:
            changes = json.loads(suggestion.changes_json)
        except (TypeError, ValueError) as error:
            raise HTTPException(409, "人物状态建议数据损坏，无法采纳。") from error
        current_values = self._state_values(current)
        payload = {
            key: current_values[key] for key in (
                "location_entity_id", "story_time", "trigger_chapter_id",
                "faction_entity_id", "action", "goal", "mental_state",
                "recent_event_entity_id", "next_appearance_chapter_id", "variables",
            )
        }
        payload.update(changes)
        payload.update(
            revision=revision,
            reason=f"采纳 Agent 状态建议：{suggestion.reason}"[:1000],
        )
        state = self.save_state(character_id, payload)
        self.session.execute(update(CharacterStateSuggestion).where(
            CharacterStateSuggestion.id == suggestion_id,
            CharacterStateSuggestion.status == "accepting",
        ).values(status="accepted", applied_revision=state["revision"], updated_at=self.now()))
        self.audit.record("character.state_suggestion_accepted", "entity", character_id, {
            "suggestion_id": suggestion_id, "run_id": suggestion.run_id,
            "revision": state["revision"],
        })
        self.session.refresh(suggestion)
        return {"suggestion": self._state_suggestion_view(suggestion), "state": state}

    def dismiss_state_suggestion(self, character_id: str, suggestion_id: str) -> dict:
        self.get_character(character_id)
        suggestion = self.session.scalar(select(CharacterStateSuggestion).where(
            CharacterStateSuggestion.id == suggestion_id,
            CharacterStateSuggestion.character_id == character_id,
        ))
        if suggestion is None:
            raise HTTPException(404, "人物状态建议不存在，或不属于当前人物。")
        changed = self.session.execute(update(CharacterStateSuggestion).where(
            CharacterStateSuggestion.id == suggestion_id,
            CharacterStateSuggestion.status == "pending",
        ).values(status="dismissed", updated_at=self.now()))
        if affected_rows(changed) != 1:
            raise HTTPException(409, "此人物状态建议已处理，请刷新后查看。")
        self.audit.record("character.state_suggestion_dismissed", "entity", character_id, {
            "suggestion_id": suggestion_id, "run_id": suggestion.run_id,
        })
        self.session.refresh(suggestion)
        return self._state_suggestion_view(suggestion)

    @staticmethod
    def _state_suggestion_view(suggestion: CharacterStateSuggestion) -> dict:
        try:
            changes = json.loads(suggestion.changes_json)
        except (TypeError, ValueError) as error:
            raise HTTPException(409, "人物状态建议数据损坏。") from error
        return {
            "id": suggestion.id, "character_id": suggestion.character_id,
            "run_id": suggestion.run_id, "base_revision": suggestion.base_revision,
            "changes": changes, "reason": suggestion.reason,
            "evidence": suggestion.evidence, "status": suggestion.status,
            "applied_revision": suggestion.applied_revision,
            "created_at": suggestion.created_at, "updated_at": suggestion.updated_at,
        }

    def save_state(self, character_id: str, payload: dict) -> dict:
        character = self.get_character(character_id)
        current = self.session.scalar(select(CharacterState).where(CharacterState.character_id == character_id))
        revision = current.revision if current else 0
        if revision != payload["revision"]:
            raise HTTPException(409, "人物当前状态已在其他窗口更新，请重新加载后再保存。")
        for field in REFERENCE_KINDS:
            self._check_entity(character.novel_id, payload.get(field), field, previous=getattr(current, field, None))
        for field in ("trigger_chapter_id", "next_appearance_chapter_id", "chapter_id"):
            self._check_chapter(character.novel_id, payload.get(field))
        stamp = self.now()
        next_revision = revision + 1
        variables = payload.get("variables", [])
        values = {
            key: payload.get(key)
            for key in (
                "location_entity_id", "story_time", "faction_entity_id", "action",
                "goal", "mental_state", "recent_event_entity_id",
                "trigger_chapter_id", "next_appearance_chapter_id",
            )
        }
        if values["trigger_chapter_id"] is None:
            values["trigger_chapter_id"] = payload.get("chapter_id")
        values["variables_json"] = json.dumps(variables, ensure_ascii=False, allow_nan=False)
        if current is None:
            current = CharacterState(
                id=self.identifier("character-state"), character_id=character_id,
                revision=next_revision, updated_at=stamp, **values,
            )
            self.session.add(current)
            self.session.flush()
        else:
            result = self.session.execute(
                update(CharacterState)
                .where(CharacterState.id == current.id, CharacterState.revision == revision)
                .values(**values, revision=next_revision, updated_at=stamp)
            )
            if affected_rows(result) != 1:
                raise HTTPException(409, "人物当前状态已在其他窗口更新，请重新加载后再保存。")
            self.session.refresh(current)
        snapshot = self._state_values(current)
        self._version(character_id, "state", current.id, next_revision, snapshot, payload.get("reason", ""))
        self.audit.record("character.state_saved", "entity", character_id, {
            "revision": next_revision,
            "chapter_id": values["trigger_chapter_id"],
            "event_entity_id": payload.get("recent_event_entity_id"),
        })
        return snapshot

    def history(self, character_id: str, record_type: str | None = "state", record_id: str | None = None) -> list[dict]:
        self.get_character(character_id)
        statement = select(CharacterDomainVersion).where(
            CharacterDomainVersion.character_id == character_id,
        )
        if record_type is not None:
            statement = statement.where(CharacterDomainVersion.record_type == record_type)
        if record_id:
            statement = statement.where(CharacterDomainVersion.record_id == record_id)
        versions = self.session.scalars(statement.order_by(
            CharacterDomainVersion.created_at.desc(), CharacterDomainVersion.id.desc()
        ))
        result = []
        for version in versions:
            result.append({
                "id": version.id, "record_id": version.record_id,
                "record_type": version.record_type, "revision": version.revision,
                "snapshot": json.loads(version.snapshot_json), "reason": version.reason,
                "created_at": version.created_at,
            })
        return result

    def restore_history(self, character_id: str, version_id: str, expected_revision: int) -> dict:
        self.get_character(character_id)
        version = self.session.scalar(select(CharacterDomainVersion).where(
            CharacterDomainVersion.id == version_id,
            CharacterDomainVersion.character_id == character_id,
        ))
        if version is None:
            raise HTTPException(404, "人物领域版本不存在，或不属于当前人物。")
        try:
            snapshot = json.loads(version.snapshot_json)
        except (TypeError, ValueError) as error:
            raise HTTPException(409, "人物领域历史版本数据损坏，无法恢复。") from error
        if not isinstance(snapshot, dict):
            raise HTTPException(409, "人物领域历史版本数据损坏，无法恢复。")
        reason = f"恢复第 {version.revision} 版"
        if version.record_type == "state":
            payload = {
                key: snapshot.get(key)
                for key in (
                    "location_entity_id", "story_time", "trigger_chapter_id", "faction_entity_id",
                    "action", "goal", "mental_state", "recent_event_entity_id",
                    "next_appearance_chapter_id", "variables",
                )
            }
            payload.update(revision=expected_revision, reason=reason)
            return self.save_state(character_id, payload)
        if version.record_type == "knowledge":
            record = self.session.get(CharacterKnowledge, version.record_id)
            if record is None:
                if expected_revision != 0:
                    raise HTTPException(409, "认知记录已被删除，请重新加载后再恢复。")
                return self._restore_deleted_knowledge(character_id, version.record_id, snapshot, reason)
            if record.character_id != character_id or record.revision != expected_revision:
                raise HTTPException(409, "认知记录已在其他窗口更新，请重新加载后再恢复。")
            return self.update_knowledge(record.id, self._knowledge_values(snapshot) | {"revision": expected_revision})
        if version.record_type == "appearance":
            appearance = self.session.get(CharacterAppearance, version.record_id)
            if appearance is None:
                if expected_revision != 0:
                    raise HTTPException(409, "出场记录已被删除，请重新加载后再恢复。")
                return self._restore_deleted_appearance(character_id, version.record_id, snapshot, reason)
            if appearance.character_id != character_id or appearance.revision != expected_revision:
                raise HTTPException(409, "出场记录已在其他窗口更新，请重新加载后再恢复。")
            return self.update_appearance(appearance.id, self._appearance_values(snapshot) | {"revision": expected_revision})
        if version.record_type == "relationship":
            relationship = self.session.get(CharacterRelationship, version.record_id)
            if relationship is None:
                if expected_revision != 0:
                    raise HTTPException(409, "人物关系已被删除，请重新加载后再恢复。")
                return self._restore_deleted_relationship(character_id, version.record_id, snapshot, reason)
            if character_id not in (relationship.left_character_id, relationship.right_character_id):
                raise HTTPException(404, "人物关系版本不存在，或不属于当前人物。")
            if relationship.revision != expected_revision:
                raise HTTPException(409, "人物关系已在其他窗口更新，请重新加载后再恢复。")
            return self.update_relationship(
                relationship.id, self._relationship_values(snapshot) | {"revision": expected_revision}
            )
        raise HTTPException(422, "不支持恢复此人物领域版本。")

    def _next_restored_revision(self, record_type: str, record_id: str) -> int:
        latest = self.session.scalar(select(func.max(CharacterDomainVersion.revision)).where(
            CharacterDomainVersion.record_type == record_type,
            CharacterDomainVersion.record_id == record_id,
        ))
        return (latest or 0) + 1

    def list_knowledge(self, character_id: str) -> list[dict]:
        self.get_character(character_id)
        rows = self.session.scalars(select(CharacterKnowledge).where(
            CharacterKnowledge.character_id == character_id
        ).order_by(CharacterKnowledge.created_at, CharacterKnowledge.id))
        return [record_values(row) for row in rows]

    def _knowledge_snapshot(self, record: CharacterKnowledge) -> dict:
        return record_values(record)

    def create_knowledge(self, character_id: str, payload: dict) -> dict:
        character = self.get_character(character_id)
        self._check_knowledge_refs(character.novel_id, payload)
        stamp = self.now()
        record = CharacterKnowledge(
            id=self.identifier("character-knowledge"), character_id=character_id,
            revision=1, created_at=stamp, updated_at=stamp, **self._knowledge_values(payload),
        )
        self.session.add(record)
        self.session.flush()
        self._version(character_id, "knowledge", record.id, record.revision, self._knowledge_snapshot(record), record.reason)
        self.audit.record("character.knowledge_created", "entity", character_id, {"item_id": record.id})
        return record_values(record)

    def update_knowledge(self, item_id: str, payload: dict) -> dict:
        record = self._knowledge(item_id)
        if record.revision != payload["revision"]:
            raise HTTPException(409, "认知记录已在其他窗口更新，请重新加载后再保存。")
        character = self.get_character(record.character_id)
        self._check_knowledge_refs(character.novel_id, payload)
        next_revision = record.revision + 1
        values = self._knowledge_values(payload)
        result = self.session.execute(update(CharacterKnowledge).where(
            CharacterKnowledge.id == item_id, CharacterKnowledge.revision == record.revision
        ).values(**values, revision=next_revision, updated_at=self.now()))
        if affected_rows(result) != 1:
            raise HTTPException(409, "认知记录已在其他窗口更新，请重新加载后再保存。")
        self.session.refresh(record)
        self._version(record.character_id, "knowledge", record.id, record.revision, self._knowledge_snapshot(record), record.reason)
        self.audit.record("character.knowledge_updated", "entity", record.character_id, {"item_id": record.id, "revision": record.revision})
        return record_values(record)

    def delete_knowledge(self, item_id: str, revision: int) -> None:
        record = self._knowledge(item_id)
        if record.revision != revision:
            raise HTTPException(409, "认知记录已在其他窗口更新，请重新加载后再删除。")
        self.audit.record("character.knowledge_deleted", "entity", record.character_id, {"item_id": item_id, "revision": revision})
        self.session.delete(record)

    def _knowledge(self, item_id: str) -> CharacterKnowledge:
        record = self.session.get(CharacterKnowledge, item_id)
        if record is None:
            raise HTTPException(404, "认知记录不存在，或已被删除。")
        return record

    def _restore_deleted_knowledge(self, character_id: str, record_id: str, snapshot: dict, reason: str) -> dict:
        character = self.get_character(character_id)
        if snapshot.get("character_id") != character_id:
            raise HTTPException(404, "认知记录版本不存在，或不属于当前人物。")
        self._check_knowledge_refs(character.novel_id, snapshot)
        stamp = self.now()
        revision = self._next_restored_revision("knowledge", record_id)
        record = CharacterKnowledge(
            id=record_id,
            character_id=character_id,
            revision=revision,
            created_at=snapshot.get("created_at") or stamp,
            updated_at=stamp,
            **self._knowledge_values(snapshot),
        )
        self.session.add(record)
        self.session.flush()
        self._version(character_id, "knowledge", record.id, record.revision, self._knowledge_snapshot(record), reason)
        self.audit.record("character.knowledge_restored", "entity", character_id, {"item_id": record.id, "revision": revision})
        return record_values(record)

    @staticmethod
    def _knowledge_values(payload: dict) -> dict:
        return {key: payload.get(key) for key in (
            "title", "description", "awareness", "certainty", "target_type",
            "target_id", "source_chapter_id", "story_time", "reason",
        )}

    def _check_knowledge_refs(self, novel_id: str, payload: dict) -> None:
        if payload.get("target_type") == "entity":
            self._check_entity(novel_id, payload.get("target_id"))
        elif payload.get("target_type") == "chapter":
            self._check_chapter(novel_id, payload.get("target_id"))
        self._check_chapter(novel_id, payload.get("source_chapter_id"))

    def list_appearances(self, character_id: str) -> list[dict]:
        self.get_character(character_id)
        rows = self.session.scalars(select(CharacterAppearance).where(
            CharacterAppearance.character_id == character_id
        ).order_by(CharacterAppearance.story_time, CharacterAppearance.created_at))
        return [record_values(row) for row in rows]

    def create_appearance(self, character_id: str, payload: dict) -> dict:
        character = self.get_character(character_id)
        self._check_chapter(character.novel_id, payload.get("chapter_id"))
        self._check_entity(character.novel_id, payload.get("event_entity_id"), "recent_event_entity_id")
        stamp = self.now()
        record = CharacterAppearance(
            id=self.identifier("character-appearance"), character_id=character_id,
            revision=1, created_at=stamp, updated_at=stamp, **self._appearance_values(payload),
        )
        self.session.add(record)
        self.session.flush()
        self._version(character_id, "appearance", record.id, record.revision, record_values(record))
        self.audit.record("character.appearance_created", "entity", character_id, {"item_id": record.id})
        return record_values(record)

    def update_appearance(self, item_id: str, payload: dict) -> dict:
        record = self._appearance(item_id)
        if record.revision != payload["revision"]:
            raise HTTPException(409, "出场记录已在其他窗口更新，请重新加载后再保存。")
        character = self.get_character(record.character_id)
        self._check_chapter(character.novel_id, payload.get("chapter_id"))
        self._check_entity(
            character.novel_id, payload.get("event_entity_id"), "recent_event_entity_id", previous=record.event_entity_id,
        )
        next_revision = record.revision + 1
        result = self.session.execute(update(CharacterAppearance).where(
            CharacterAppearance.id == item_id, CharacterAppearance.revision == record.revision
        ).values(**self._appearance_values(payload), revision=next_revision, updated_at=self.now()))
        if affected_rows(result) != 1:
            raise HTTPException(409, "出场记录已在其他窗口更新，请重新加载后再保存。")
        self.session.refresh(record)
        self._version(record.character_id, "appearance", record.id, record.revision, record_values(record))
        self.audit.record("character.appearance_updated", "entity", record.character_id, {"item_id": record.id, "revision": record.revision})
        return record_values(record)

    def delete_appearance(self, item_id: str, revision: int) -> None:
        record = self._appearance(item_id)
        if record.revision != revision:
            raise HTTPException(409, "出场记录已在其他窗口更新，请重新加载后再删除。")
        self.audit.record("character.appearance_deleted", "entity", record.character_id, {"item_id": item_id, "revision": revision})
        self.session.delete(record)

    def _appearance(self, item_id: str) -> CharacterAppearance:
        record = self.session.get(CharacterAppearance, item_id)
        if record is None:
            raise HTTPException(404, "出场记录不存在，或已被删除。")
        return record

    def _restore_deleted_appearance(self, character_id: str, record_id: str, snapshot: dict, reason: str) -> dict:
        character = self.get_character(character_id)
        if snapshot.get("character_id") != character_id:
            raise HTTPException(404, "出场记录版本不存在，或不属于当前人物。")
        self._check_chapter(character.novel_id, snapshot.get("chapter_id"))
        self._check_entity(character.novel_id, snapshot.get("event_entity_id"), "recent_event_entity_id")
        stamp = self.now()
        revision = self._next_restored_revision("appearance", record_id)
        record = CharacterAppearance(
            id=record_id,
            character_id=character_id,
            revision=revision,
            created_at=snapshot.get("created_at") or stamp,
            updated_at=stamp,
            **self._appearance_values(snapshot),
        )
        self.session.add(record)
        self.session.flush()
        self._version(character_id, "appearance", record.id, record.revision, record_values(record), reason)
        self.audit.record("character.appearance_restored", "entity", character_id, {"item_id": record.id, "revision": revision})
        return record_values(record)

    @staticmethod
    def _appearance_values(payload: dict) -> dict:
        return {key: payload.get(key) for key in (
            "chapter_id", "event_entity_id", "story_time", "appearance_type",
            "role_in_scene", "summary",
        )}

    def list_relationships(self, novel_id: str, character_id: str | None = None) -> list[dict]:
        self._check_novel(novel_id)
        statement = select(CharacterRelationship).where(CharacterRelationship.novel_id == novel_id)
        if character_id:
            character = self.get_character(character_id)
            if character.novel_id != novel_id:
                raise HTTPException(422, "人物必须属于当前作品。")
            statement = statement.where(
                (CharacterRelationship.left_character_id == character_id)
                | (CharacterRelationship.right_character_id == character_id)
            )
        rows = self.session.scalars(statement.order_by(
            CharacterRelationship.status, CharacterRelationship.created_at, CharacterRelationship.id
        ))
        result = []
        for row in rows:
            item = record_values(row)
            left = self.session.get(Entity, row.left_character_id)
            right = self.session.get(Entity, row.right_character_id)
            item["left_name"] = left.name if left else ""
            item["right_name"] = right.name if right else ""
            result.append(item)
        return result

    def create_relationship(self, novel_id: str, payload: dict) -> dict:
        self._check_novel(novel_id)
        left = self.get_character(payload["left_character_id"])
        right = self.get_character(payload["right_character_id"])
        if left.novel_id != novel_id or right.novel_id != novel_id:
            raise HTTPException(422, "关系双方必须属于当前作品。")
        self._check_entity(novel_id, payload.get("event_entity_id"), "recent_event_entity_id")
        stamp = self.now()
        record = CharacterRelationship(
            id=self.identifier("character-relationship"), novel_id=novel_id,
            left_character_id=left.id, right_character_id=right.id, revision=1,
            created_at=stamp, updated_at=stamp, **self._relationship_values(payload),
        )
        self.session.add(record)
        self.session.flush()
        self._version_relationship(record, record.change_reason)
        self.audit.record("character.relationship_created", "entity", record.id, {"novel_id": novel_id, "left_character_id": left.id, "right_character_id": right.id})
        return self._relationship_view(record)

    def update_relationship(self, relationship_id: str, payload: dict) -> dict:
        record = self._relationship(relationship_id)
        if record.revision != payload["revision"]:
            raise HTTPException(409, "人物关系已在其他窗口更新，请重新加载后再保存。")
        self._check_entity(
            record.novel_id, payload.get("event_entity_id"), "recent_event_entity_id", previous=record.event_entity_id,
        )
        next_revision = record.revision + 1
        result = self.session.execute(update(CharacterRelationship).where(
            CharacterRelationship.id == relationship_id, CharacterRelationship.revision == record.revision
        ).values(**self._relationship_values(payload), revision=next_revision, updated_at=self.now()))
        if affected_rows(result) != 1:
            raise HTTPException(409, "人物关系已在其他窗口更新，请重新加载后再保存。")
        self.session.refresh(record)
        self._version_relationship(record, record.change_reason)
        self.audit.record("character.relationship_updated", "entity", record.id, {"revision": record.revision})
        return self._relationship_view(record)

    def _relationship(self, relationship_id: str) -> CharacterRelationship:
        record = self.session.get(CharacterRelationship, relationship_id)
        if record is None:
            raise HTTPException(404, "人物关系不存在，或已被删除。")
        return record

    def _restore_deleted_relationship(self, character_id: str, record_id: str, snapshot: dict, reason: str) -> dict:
        left_id = snapshot.get("left_character_id")
        right_id = snapshot.get("right_character_id")
        if character_id not in (left_id, right_id):
            raise HTTPException(404, "人物关系版本不存在，或不属于当前人物。")
        novel_id = snapshot.get("novel_id")
        if not isinstance(novel_id, str):
            raise HTTPException(404, "作品不存在，或已被删除。")
        self._check_novel(novel_id)
        if not isinstance(left_id, str) or not isinstance(right_id, str):
            raise HTTPException(404, "人物不存在，或已被删除。")
        left = self.get_character(left_id)
        right = self.get_character(right_id)
        if left.novel_id != novel_id or right.novel_id != novel_id or left.id == right.id:
            raise HTTPException(422, "人物关系版本的双方必须属于同一作品且不能是同一人物。")
        self._check_entity(novel_id, snapshot.get("event_entity_id"), "recent_event_entity_id")
        stamp = self.now()
        revision = self._next_restored_revision("relationship", record_id)
        record = CharacterRelationship(
            id=record_id,
            novel_id=novel_id,
            left_character_id=left.id,
            right_character_id=right.id,
            revision=revision,
            created_at=snapshot.get("created_at") or stamp,
            updated_at=stamp,
            **self._relationship_values(snapshot),
        )
        self.session.add(record)
        self.session.flush()
        self._version_relationship(record, reason)
        self.audit.record("character.relationship_restored", "entity", record.id, {"revision": revision, "novel_id": novel_id})
        return self._relationship_view(record)

    def delete_relationship(self, relationship_id: str, revision: int) -> None:
        record = self._relationship(relationship_id)
        if record.revision != revision:
            raise HTTPException(409, "人物关系已在其他窗口更新，请重新加载后再删除。")
        self.audit.record("character.relationship_deleted", "entity", relationship_id, {
            "revision": revision,
            "left_character_id": record.left_character_id,
            "right_character_id": record.right_character_id,
        })
        self.session.delete(record)

    def _version_relationship(self, record: CharacterRelationship, reason: str = "") -> None:
        snapshot = record_values(record)
        for character_id in {record.left_character_id, record.right_character_id}:
            self._version(character_id, "relationship", record.id, record.revision, snapshot, reason)

    def _relationship_view(self, record: CharacterRelationship) -> dict:
        result = record_values(record)
        left = self.session.get(Entity, record.left_character_id)
        right = self.session.get(Entity, record.right_character_id)
        result["left_name"] = left.name if left else ""
        result["right_name"] = right.name if right else ""
        return result

    @staticmethod
    def _relationship_values(payload: dict) -> dict:
        return {key: payload.get(key) for key in (
            "relation_type", "strength", "is_public", "left_perception",
            "right_perception", "start_story_time", "end_story_time",
            "change_reason", "event_entity_id", "status",
        )}
