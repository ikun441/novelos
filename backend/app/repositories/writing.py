"""Transactional repositories for writing workspace records."""
from __future__ import annotations

import builtins
import hashlib
import json
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from backend.app.models import (
    AnalysisReport,
    AuditEvent,
    BookBlueprint,
    BookBlueprintRun,
    Chapter,
    ChapterDeletionArchive,
    ChapterVersion,
    ChapterVolume,
    CharacterAppearance,
    CharacterDomainVersion,
    CharacterKnowledge,
    CharacterRelationship,
    CharacterState,
    CharacterStateSuggestion,
    DecisionLink,
    DecisionRecord,
    Entity,
    EntityVersion,
    Foreshadowing,
    Note,
    Novel,
    ResearchDocument,
    Run,
    Snapshot,
    StoryBranch,
    StoryEvent,
    StoryEventReference,
    StoryPlotNode,
    StoryPlotNodeReference,
    StoryTimeline,
    VolumeChapter,
    WorldMap,
    WorldMapVersion,
    WorldRuleEvidence,
    WritingLog,
    ForeshadowingLink,
)
from backend.app.repositories.mutations import affected_rows


def record_values(record) -> dict:
    return {column.name: getattr(record, column.name) for column in record.__table__.columns}


class AuditRepository:
    _summary_fields = (
        "revision", "base_revision", "result_revision", "target_revision", "source_revision",
        "restored_from_revision", "rule_revision", "chapter_revision", "structure_revision",
        "reanalysis_count", "published_revision",
    )
    _metadata_fields = {
        "id", "novel_id", "chapter_id", "entity_id", "task_id", "run_id", "replacement_id",
        "character_id", "left_character_id", "right_character_id", "event_entity_id", "event_id",
        "suggestion_id", "scope_id", "item_id", "version_id", "node_id", "archive_id",
        "resumed_from_id", "leader_profile_id", "source_novel_id", "project_type_id",
        "source", "target", "kind", "mode", "role", "algorithm", "evidence_type", "status",
    }
    _count_fields = {
        "count", "node_count", "object_count", "layer_count", "member_count", "link_count",
        "event_count", "reference_count", "unlinked_node_count", "unlinked_reference_count",
        "deleted_edge_count", "context_items", "estimated_tokens", "queued_tasks", "reused_tasks",
        "chapters", "snapshots", "entities", "notes", "world_maps", "world_map_versions",
        "world_rule_evidence", "story_events", "story_timelines", "plot_nodes", "plot_lines",
        "plot_node_lines", "plot_node_references", "plot_edges", "plot_node_versions",
        "plot_edge_versions", "character_records", "chapter_versions", "chapter_archives", "foreshadowings",
        "volumes", "research_documents", "research_citations",
        "plot_levels", "decision_records", "decision_links", "story_branches", "story_branch_versions", "blueprints",
    }

    def __init__(self, session: Session, identifier, now):
        self.session = session
        self.identifier = identifier
        self.now = now

    @staticmethod
    def _novel_scope(novel_id: str):
        from sqlalchemy import case

        from backend.app.models import AgentProfile, AgentTeam, Proposal, StoryPlotEdge, StoryPlotLine, Task, Workflow, WorkflowRun

        target = AuditEvent.target_id
        details = case((func.json_valid(AuditEvent.details), AuditEvent.details), else_="null")
        declared = func.json_extract(details, "$.novel_id")

        def owner(model, identifier=target):
            return select(model.novel_id).where(model.id == identifier).scalar_subquery()

        chapter_archive = select(ChapterDeletionArchive.novel_id).where(
            ChapterDeletionArchive.original_chapter_id == target
        ).scalar_subquery()
        task_owner = select(Run.novel_id).join(Task, Task.run_id == Run.id).where(
            Task.id == target
        ).scalar_subquery()
        evidence_owner = select(Entity.novel_id).join(
            WorldRuleEvidence, WorldRuleEvidence.entity_id == Entity.id
        ).where(WorldRuleEvidence.id == target).scalar_subquery()
        profile_owner = select(func.coalesce(AgentProfile.novel_id, "")).where(
            AgentProfile.id == target
        ).scalar_subquery()
        resource_owner = case({
            "novel": target,
            "chapter_volumes": target,
            "story_plot_levels": target,
            "analysis_report": owner(AnalysisReport),
            "story_branch": owner(StoryBranch),
            "chapter": func.coalesce(owner(Chapter), chapter_archive),
            "entity": case(
                (AuditEvent.action.startswith("character.relationship_", autoescape=True), owner(CharacterRelationship)),
                else_=owner(Entity),
            ),
            "world_rule_evidence": func.coalesce(evidence_owner, owner(Entity, func.json_extract(details, "$.entity_id"))),
            "story_event": owner(StoryEvent),
            "story_timeline": owner(StoryTimeline),
            "story_plot_node": owner(StoryPlotNode),
            "story_plot_edge": owner(StoryPlotEdge),
            "story_plot_line": owner(StoryPlotLine),
            "foreshadowing": owner(Foreshadowing),
            "world_map": owner(WorldMap),
            "agent_profile": profile_owner,
            "agent_project_memory": target,
            "agent_team": owner(AgentTeam),
            "proposal": owner(Proposal),
            "workflow": owner(Workflow),
            "workflow_run": owner(WorkflowRun),
            "book_blueprint": owner(BookBlueprint),
            "book_blueprint_run": owner(BookBlueprintRun),
            "research_document": owner(ResearchDocument),
            "decision": owner(DecisionRecord),
            "run": owner(Run),
            "task": task_owner,
        }, value=AuditEvent.target_type, else_="")
        return (
            (func.json_type(details) == "object")
            & (func.json_type(details, "$.novel_id").is_(None) | (declared == novel_id))
            & (func.coalesce(resource_owner, declared) == novel_id)
        )

    @classmethod
    def _public_details(cls, raw, novel_id):
        try:
            details = json.loads(raw)
        except (ValueError, RecursionError):
            return {}
        if not isinstance(details, dict):
            return {}
        if novel_id is not None:
            return {"novel_id": novel_id} | {
                key: details[key] for key in cls._summary_fields
                if type(details.get(key)) is int and 0 <= details[key] <= 2**53 - 1
            }

        def metadata(values, keys):
            return {key: value for key, value in values.items()
                    if key in keys and (value is None or isinstance(value, (str, int)))}

        result = metadata(details, cls._metadata_fields)
        for key, value in details.items():
            if key in cls._summary_fields or key in cls._count_fields:
                if value is None or type(value) is int:
                    result[key] = value
            elif key in ("roles", "fields", "capabilities", "changed_fields", "plot_line_ids") and isinstance(value, list):
                result[key] = [item for item in value if isinstance(item, str)]
            elif key == "agent_profiles" and isinstance(value, list):
                result[key] = [metadata(item, {"role", "profile_id", "revision"})
                               for item in value if isinstance(item, dict)]
            elif key == "agent_team" and (value is None or isinstance(value, dict)):
                result[key] = None if value is None else metadata(value, {"team_id", "revision", "team_parallel"})
            elif key == "reason" and value == "dependency_not_completed":
                result[key] = value
        return result

    def list(self, limit=50, before=None, *, novel_id=None, before_id=None):
        statement = select(AuditEvent)
        if novel_id is not None:
            if not self.session.scalar(select(Novel.id).where(Novel.id == novel_id)):
                raise HTTPException(404, "作品不存在，或已被删除。")
            statement = statement.where(self._novel_scope(novel_id))
        if before:
            older = AuditEvent.created_at < before
            if before_id is not None:
                older |= (AuditEvent.created_at == before) & (AuditEvent.id < before_id)
            statement = statement.where(older)
        events = self.session.scalars(
            statement.order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc()).limit(limit)
        )
        return [record_values(event) | {"details": self._public_details(event.details, novel_id)} for event in events]

    def _record_owner(self, action, target_type, target_id, details):
        from backend.app.models import AgentProfile, Proposal

        if target_type == "world_rule_evidence":
            target_id = details.get("entity_id")
        if not target_id:
            return None
        with self.session.no_autoflush:
            resource: Entity | CharacterRelationship | AgentProfile | Proposal | None
            if target_type == "entity" and action.startswith("character.relationship_"):
                resource = self.session.get(CharacterRelationship, target_id)
            elif target_type in ("entity", "world_rule_evidence"):
                resource = self.session.get(Entity, target_id)
            elif target_type == "agent_profile":
                resource = self.session.get(AgentProfile, target_id)
            elif target_type == "proposal":
                resource = self.session.get(Proposal, target_id)
            else:
                return None
            return resource.novel_id if resource is not None else None

    def record(self, action: str, target_type: str, target_id: str, details=None) -> None:
        details = details or {}
        if "novel_id" not in details:
            novel_id = self._record_owner(action, target_type, target_id, details)
            if novel_id:
                details = {**details, "novel_id": novel_id}
        self.session.add(
            AuditEvent(
                id=self.identifier("event"),
                action=action,
                target_type=target_type,
                target_id=target_id,
                details=json.dumps(details, ensure_ascii=False),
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

    def context_preview(self, novel_id: str, selection, *, character_id: str | None = None):
        from backend.app.services.run_context import resolve_run_context

        return resolve_run_context(self.session, novel_id, selection, character_id=character_id)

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

    def search(self, novel_id: str, query: str, limit: int = 100) -> builtins.list[dict]:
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

    def _require_novel(self, novel_id: str) -> Novel:
        novel = self.session.get(Novel, novel_id)
        if novel is None:
            raise HTTPException(404, "内容不存在，或已被删除。")
        return novel

    def create(self, novel_id: str, payload) -> Chapter:
        self._require_novel(novel_id)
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
        novel = self._require_novel(novel_id)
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

    def update(self, chapter_id: str, payload, action: str = "chapter.saved", *, content_only: bool = False) -> Chapter:
        chapter = self.get(chapter_id)
        if chapter.revision != payload.revision:
            raise HTTPException(409, "这一章节已在其他窗口更新。请先复制当前内容，再重新加载。")
        title = chapter.title if content_only else payload.title.strip()
        if not title.strip():
            raise HTTPException(422, "章节标题不能为空。")
        if content_only and payload.status != chapter.status:
            raise HTTPException(409, "章节状态已变化，请重新核对。")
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
        if affected_rows(result) != 1:
            raise HTTPException(409, "这一章节已在其他窗口更新。请先复制当前内容，再重新加载。")
        self.session.add(ChapterVersion(
            id=self.identifier("chapter-version"), chapter_id=chapter_id,
            revision=payload.revision + 1, title=title, content=payload.content,
            status=payload.status, source=payload.source,
            summary=payload.summary.strip() or self._summary(old_title, old_content, title, payload.content),
            created_at=stamp,
        ))
        novel = self._require_novel(chapter.novel_id)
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

    def deletion_impact(self, chapter_id: str) -> dict:
        chapter = self.get(chapter_id)
        references = []
        fingerprints = []

        def add_reference(reference_type: str, label: str, rows) -> None:
            items = sorted(set(rows))
            if items:
                fingerprints.append({"type": reference_type, "ids": items})
                references.append({
                    "type": reference_type,
                    "label": label,
                    "count": len(items),
                    "ids": items[:50],
                })

        add_reference(
            "chapter_volume", "章节所属卷",
            self.session.scalars(select(VolumeChapter.volume_id).where(
                VolumeChapter.novel_id == chapter.novel_id, VolumeChapter.chapter_id == chapter.id,
            )),
        )
        add_reference(
            "story_event", "故事事件",
            self.session.scalars(select(StoryEventReference.event_id).where(
                StoryEventReference.novel_id == chapter.novel_id,
                StoryEventReference.target_type == "chapter",
                StoryEventReference.target_id == chapter.id,
            )).all(),
        )
        add_reference(
            "plot_node", "剧情节点",
            self.session.scalars(select(StoryPlotNodeReference.node_id).where(
                StoryPlotNodeReference.novel_id == chapter.novel_id,
                StoryPlotNodeReference.target_type == "chapter",
                StoryPlotNodeReference.target_id == chapter.id,
            )).all(),
        )
        add_reference(
            "world_rule_evidence", "世界规则正文证据",
            self.session.scalars(select(WorldRuleEvidence.id).where(
                WorldRuleEvidence.chapter_id == chapter.id,
            )).all(),
        )
        add_reference(
            "character_knowledge", "人物认知来源或目标",
            self.session.scalars(select(CharacterKnowledge.id).where(
                (CharacterKnowledge.source_chapter_id == chapter.id) |
                ((CharacterKnowledge.target_type == "chapter") & (CharacterKnowledge.target_id == chapter.id)),
            )).all(),
        )
        add_reference(
            "character_appearance", "人物出场记录",
            self.session.scalars(select(CharacterAppearance.id).where(
                CharacterAppearance.chapter_id == chapter.id,
            )).all(),
        )
        add_reference(
            "character_state", "人物状态锚点",
            self.session.scalars(select(CharacterState.id).where(
                (CharacterState.trigger_chapter_id == chapter.id) |
                (CharacterState.next_appearance_chapter_id == chapter.id),
            )).all(),
        )
        add_reference(
            "foreshadowing", "伏笔埋设或回收",
            self.session.scalars(select(Foreshadowing.id).where(
                (Foreshadowing.setup_chapter_id == chapter.id) |
                (Foreshadowing.planned_resolution_chapter_id == chapter.id) |
                (Foreshadowing.actual_resolution_chapter_id == chapter.id),
            )).all(),
        )
        def decode(value, expected_type):
            try:
                parsed = json.loads(value) if value else expected_type()
            except (TypeError, ValueError) as error:
                raise HTTPException(409, "作品关联数据损坏，无法安全确认章节删除影响。") from error
            if not isinstance(parsed, expected_type):
                raise HTTPException(409, "作品关联数据格式无效，无法安全确认章节删除影响。")
            return parsed

        def ocean_references_chapter(ocean):
            return any(
                isinstance(trait, dict) and trait.get("chapter_id") == chapter.id
                for trait in ocean.values()
            )

        entity_ids = []
        rule_ids = []
        ocean_ids = []
        for entity in self.session.scalars(select(Entity).where(Entity.novel_id == chapter.novel_id)):
            relationships = decode(entity.relationships_json, list)
            if any(
                item.get("target_type") == "chapter" and item.get("target_id") == chapter.id
                for item in relationships if isinstance(item, dict)
            ):
                entity_ids.append(entity.id)
            if decode(entity.rule_json, dict).get("first_chapter_id") == chapter.id:
                rule_ids.append(entity.id)
            if ocean_references_chapter(decode(entity.ocean_json, dict)):
                ocean_ids.append(entity.id)
        add_reference("entity", "设定章节关联", entity_ids)
        add_reference("world_rule", "世界规则首次出现章节", rule_ids)
        add_reference("ocean_evidence", "人物人格证据", ocean_ids)

        suggestion_ids = []
        for suggestion in self.session.scalars(select(CharacterStateSuggestion).join(
            Entity, Entity.id == CharacterStateSuggestion.character_id,
        ).where(Entity.novel_id == chapter.novel_id)):
            changes = decode(suggestion.changes_json, dict)
            if any(
                changes.get(field) == chapter.id for field in ("trigger_chapter_id", "next_appearance_chapter_id")
            ):
                suggestion_ids.append(suggestion.id)
        add_reference("character_state_suggestion", "人物状态建议及审批记录", suggestion_ids)

        map_ids = []
        for world_map in self.session.scalars(select(WorldMap).where(WorldMap.novel_id == chapter.novel_id)):
            document = decode(world_map.document_json, dict)
            if any(
                binding.get("target_type") == "chapter" and binding.get("target_id") == chapter.id
                for item in document.get("objects", []) if isinstance(item, dict)
                for binding in item.get("bindings", []) if isinstance(binding, dict)
            ):
                map_ids.append(world_map.id)
        add_reference("world_map", "地图区域绑定", map_ids)

        run_ids = []
        for run in self.session.scalars(select(Run).where(Run.novel_id == chapter.novel_id)):
            context = decode(run.context_json, dict)
            preview = context.get("preview")
            selection = preview.get("selection") if isinstance(preview, dict) else None
            selected_chapters = selection.get("chapter_ids", []) if isinstance(selection, dict) else []
            if (any(isinstance(item, dict) and item.get("type") == "chapter" and item.get("id") == chapter.id
                    for item in context.get("included", []))
                    or isinstance(preview, dict) and any(
                        isinstance(item, dict) and item.get("type") == "chapter" and item.get("id") == chapter.id
                for item in (preview.get("selected", []) if isinstance(preview.get("selected", []), list) else [])
                + (preview.get("excluded", []) if isinstance(preview.get("excluded", []), list) else [])
                    )
                    or isinstance(selection, dict) and (
                        selection.get("anchor_chapter_id") == chapter.id
                        or bool(self._selected_version_ids(selection, chapter.id))
                        or isinstance(selected_chapters, list) and chapter.id in selected_chapters
                    )):
                run_ids.append(run.id)
        add_reference("agent_context", "Agent 执行上下文", run_ids)

        archive_preview = self._archive_payload(chapter, references)
        impact_token = hashlib.sha256(json.dumps(
            archive_preview, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str,
        ).encode("utf-8")).hexdigest()
        return {
            "chapter_id": chapter.id,
            "novel_id": chapter.novel_id,
            "chapter_title": chapter.title,
            "revision": chapter.revision,
            "structure_revision": self._require_novel(chapter.novel_id).structure_revision,
            "has_references": bool(references),
            "references": references,
            "summary": {"reference_groups": len(references), "reference_count": sum(item["count"] for item in references)},
            "can_delete": True,
            "archive_required": True,
            "impact_token": impact_token,
        }

    @staticmethod
    def _decode_reference_json(value: str | None, expected_type, message: str):
        try:
            parsed = json.loads(value) if value else expected_type()
        except (TypeError, ValueError) as error:
            raise HTTPException(409, message) from error
        if not isinstance(parsed, expected_type):
            raise HTTPException(409, message)
        return parsed

    @staticmethod
    def _selected_version_ids(selection: dict, chapter_id: str) -> set[str]:
        selected = selection.get("chapter_versions")
        return {item["id"] for item in selected if isinstance(item, dict) and item.get("chapter_id") == chapter_id
                and isinstance(item.get("id"), str)} if isinstance(selected, list) else set()

    def _archive_payload(self, chapter: Chapter, references: list[dict]) -> dict:
        chapter_id = chapter.id
        entities = list(self.session.scalars(select(Entity).where(Entity.novel_id == chapter.novel_id)))
        impacted_entities = []
        for entity in entities:
            relationships = self._decode_reference_json(entity.relationships_json, list, "设定关联数据损坏，无法安全归档。")
            rule = self._decode_reference_json(entity.rule_json, dict, "世界规则数据损坏，无法安全归档。")
            ocean = self._decode_reference_json(entity.ocean_json, dict, "人物人格数据损坏，无法安全归档。")
            if (any(isinstance(item, dict) and item.get("target_type") == "chapter" and item.get("target_id") == chapter_id for item in relationships)
                    or rule.get("first_chapter_id") == chapter_id
                    or any(isinstance(item, dict) and item.get("chapter_id") == chapter_id for item in ocean.values())):
                impacted_entities.append({
                    "id": entity.id, "revision": entity.revision,
                    "relationships_json": entity.relationships_json, "rule_json": entity.rule_json,
                    "ocean_json": entity.ocean_json,
                })

        maps = []
        for world_map in self.session.scalars(select(WorldMap).where(WorldMap.novel_id == chapter.novel_id)):
            document = self._decode_reference_json(world_map.document_json, dict, "地图数据损坏，无法安全归档。")
            if any(isinstance(binding, dict) and binding.get("target_type") == "chapter" and binding.get("target_id") == chapter_id
                   for item in document.get("objects", []) if isinstance(item, dict)
                   for binding in item.get("bindings", []) if isinstance(binding, dict)):
                maps.append({"id": world_map.id, "revision": world_map.revision, "document_json": world_map.document_json})

        suggestions = []
        for suggestion in self.session.scalars(select(CharacterStateSuggestion).join(
            Entity, Entity.id == CharacterStateSuggestion.character_id,
        ).where(Entity.novel_id == chapter.novel_id)):
            changes = self._decode_reference_json(suggestion.changes_json, dict, "人物状态建议数据损坏，无法安全归档。")
            if any(changes.get(field) == chapter_id for field in ("trigger_chapter_id", "next_appearance_chapter_id")):
                suggestions.append(record_values(suggestion))

        runs = []
        for run in self.session.scalars(select(Run).where(Run.novel_id == chapter.novel_id)):
            context = self._decode_reference_json(run.context_json, dict, "Agent 执行上下文损坏，无法安全归档。")
            preview = context.get("preview")
            has_reference = any(isinstance(item, dict) and item.get("type") == "chapter" and item.get("id") == chapter_id
                                for item in context.get("included", []))
            if isinstance(preview, dict):
                has_reference = has_reference or any(
                    isinstance(item, dict) and item.get("type") == "chapter" and item.get("id") == chapter_id
                    for item in preview.get("selected", []) + preview.get("excluded", [])
                )
                selection = preview.get("selection")
                if isinstance(selection, dict):
                    has_reference = has_reference or selection.get("anchor_chapter_id") == chapter_id
                    has_reference = has_reference or bool(self._selected_version_ids(selection, chapter_id))
                    selected_chapters = selection.get("chapter_ids", [])
                    has_reference = has_reference or isinstance(selected_chapters, list) and chapter_id in selected_chapters
            if has_reference:
                runs.append({"id": run.id, "context_json": run.context_json})

        return {
            "schema_version": 1,
            "chapter": record_values(chapter),
            "versions": [record_values(item) for item in self.session.scalars(
                select(ChapterVersion).where(ChapterVersion.chapter_id == chapter_id).order_by(ChapterVersion.revision, ChapterVersion.id)
            )],
            "snapshots": [record_values(item) for item in self.session.scalars(
                select(Snapshot).where(Snapshot.chapter_id == chapter_id).order_by(Snapshot.created_at, Snapshot.id)
            )],
            "references": {
                "summary": references,
                "story_event_references": [record_values(item) for item in self.session.scalars(select(StoryEventReference).where(
                    StoryEventReference.novel_id == chapter.novel_id, StoryEventReference.target_type == "chapter", StoryEventReference.target_id == chapter_id,
                ))],
                "plot_node_references": [record_values(item) for item in self.session.scalars(select(StoryPlotNodeReference).where(
                    StoryPlotNodeReference.novel_id == chapter.novel_id, StoryPlotNodeReference.target_type == "chapter", StoryPlotNodeReference.target_id == chapter_id,
                ))],
                "world_rule_evidence": [record_values(item) for item in self.session.scalars(select(WorldRuleEvidence).where(
                    WorldRuleEvidence.chapter_id == chapter_id,
                ))],
                "character_knowledge": [record_values(item) for item in self.session.scalars(select(CharacterKnowledge).join(
                    Entity, Entity.id == CharacterKnowledge.character_id,
                ).where(Entity.novel_id == chapter.novel_id, (CharacterKnowledge.source_chapter_id == chapter_id) |
                        ((CharacterKnowledge.target_type == "chapter") & (CharacterKnowledge.target_id == chapter_id))))],
                "character_appearances": [record_values(item) for item in self.session.scalars(select(CharacterAppearance).join(
                    Entity, Entity.id == CharacterAppearance.character_id,
                ).where(Entity.novel_id == chapter.novel_id, CharacterAppearance.chapter_id == chapter_id))],
                "character_states": [record_values(item) for item in self.session.scalars(select(CharacterState).join(
                    Entity, Entity.id == CharacterState.character_id,
                ).where(Entity.novel_id == chapter.novel_id, (CharacterState.trigger_chapter_id == chapter_id) |
                        (CharacterState.next_appearance_chapter_id == chapter_id)))],
                "foreshadowings": [record_values(item) for item in self.session.scalars(select(Foreshadowing).where(
                    Foreshadowing.novel_id == chapter.novel_id, (Foreshadowing.setup_chapter_id == chapter_id) |
                    (Foreshadowing.planned_resolution_chapter_id == chapter_id) | (Foreshadowing.actual_resolution_chapter_id == chapter_id)))],
                "entities": impacted_entities, "maps": maps,
                "suggestions": suggestions, "runs": runs,
            },
        }

    def delete(self, chapter_id: str, revision: int, structure_revision: int, confirmed: bool, policy: str, impact_token: str) -> str:
        chapter = self.get(chapter_id)
        if chapter.revision != revision:
            raise HTTPException(409, "章节已在其他窗口更新，请刷新后再删除。")
        if not confirmed:
            raise HTTPException(428, "删除章节需要明确确认，请先查看删除影响后再次提交。")
        if policy != "unlink_archive":
            raise HTTPException(422, "请明确选择“解除关联并归档”后再删除章节。")
        preview_impact = self.deletion_impact(chapter_id)
        if preview_impact["impact_token"] != impact_token:
            raise HTTPException(409, "章节引用已变化，请重新查看影响后确认。")
        stamp = self.now()
        structure_change = self.session.execute(update(Novel).where(
            Novel.id == chapter.novel_id, Novel.structure_revision == structure_revision,
        ).values(structure_revision=Novel.structure_revision + 1, updated_at=stamp))
        if affected_rows(structure_change) != 1:
            raise HTTPException(409, "章节目录已在其他窗口变更，请重新查看删除影响。")
        impact = self.deletion_impact(chapter_id)
        if impact["impact_token"] != impact_token:
            raise HTTPException(409, "章节引用已变化，请重新查看影响后确认。")
        archive_id = self.identifier("chapter-archive")
        archive_payload = self._archive_payload(chapter, impact["references"])
        self.session.add(ChapterDeletionArchive(
            id=archive_id, novel_id=chapter.novel_id, original_chapter_id=chapter.id,
            chapter_title=chapter.title, deleted_at=stamp,
            archive_json=json.dumps(archive_payload, ensure_ascii=False, separators=(",", ":")),
        ))

        for entity in self.session.scalars(select(Entity).where(Entity.novel_id == chapter.novel_id)):
            relationships = self._decode_reference_json(entity.relationships_json, list, "设定关联数据损坏，无法安全解除。")
            rule = self._decode_reference_json(entity.rule_json, dict, "世界规则数据损坏，无法安全解除。")
            ocean = self._decode_reference_json(entity.ocean_json, dict, "人物人格数据损坏，无法安全解除。")
            filtered_relationships = [item for item in relationships if not (
                isinstance(item, dict) and item.get("target_type") == "chapter" and item.get("target_id") == chapter.id
            )]
            changed_entity = filtered_relationships != relationships
            if rule.get("first_chapter_id") == chapter.id:
                rule["first_chapter_id"] = None
                changed_entity = True
            for trait in ocean.values():
                if isinstance(trait, dict) and trait.get("chapter_id") == chapter.id:
                    trait["chapter_id"] = None
                    changed_entity = True
            if changed_entity:
                current_view = {
                    "id": entity.id, "novel_id": entity.novel_id, "name": entity.name, "kind": entity.kind,
                    "content": entity.content, "created_at": entity.created_at, "updated_at": entity.updated_at,
                    "status": entity.status, "revision": entity.revision, "rule_revision": entity.rule_revision,
                    "tags": self._decode_reference_json(entity.tags_json, list, "人物标签数据损坏。"),
                    "scope": entity.scope, "relationships": relationships, "notes": entity.notes,
                    "rule": self._decode_reference_json(entity.rule_json, dict, "世界规则数据损坏。") if entity.rule_json else None,
                    "character_profile": self._decode_reference_json(entity.character_profile_json, dict, "人物档案数据损坏。") if entity.character_profile_json else None,
                    "jung": self._decode_reference_json(entity.jung_json, dict, "人物心理数据损坏。") if entity.jung_json else None,
                    "bazi": self._decode_reference_json(entity.bazi_json, dict, "人物八字数据损坏。") if entity.bazi_json else None,
                    "ocean": self._decode_reference_json(entity.ocean_json, dict, "人物人格数据损坏。") if entity.ocean_json else None,
                }
                self.session.add(EntityVersion(
                    id=self.identifier("entity-version"), entity_id=entity.id, revision=entity.revision,
                    snapshot_json=json.dumps(current_view, ensure_ascii=False), created_at=stamp,
                ))
                entity.relationships_json = json.dumps(filtered_relationships, ensure_ascii=False)
                entity.rule_json = json.dumps(rule, ensure_ascii=False) if entity.rule_json else None
                entity.ocean_json = json.dumps(ocean, ensure_ascii=False) if entity.ocean_json else None
                entity.revision += 1
                entity.updated_at = stamp

        for record in self.session.scalars(select(CharacterKnowledge).join(
            Entity, Entity.id == CharacterKnowledge.character_id,
        ).where(Entity.novel_id == chapter.novel_id, (CharacterKnowledge.source_chapter_id == chapter.id) |
                ((CharacterKnowledge.target_type == "chapter") & (CharacterKnowledge.target_id == chapter.id)))):
            if record.source_chapter_id == chapter.id:
                record.source_chapter_id = None
            if record.target_type == "chapter" and record.target_id == chapter.id:
                record.target_type, record.target_id = None, None
            record.revision += 1
            record.updated_at = stamp
            self.session.add(CharacterDomainVersion(
                id=self.identifier("character-version"), character_id=record.character_id,
                record_type="knowledge", record_id=record.id, revision=record.revision,
                snapshot_json=json.dumps(record_values(record), ensure_ascii=False),
                reason="刪除章节并解除关联", created_at=stamp,
            ))
        for appearance in self.session.scalars(select(CharacterAppearance).join(
            Entity, Entity.id == CharacterAppearance.character_id,
        ).where(Entity.novel_id == chapter.novel_id, CharacterAppearance.chapter_id == chapter.id)):
            appearance.chapter_id = None
            appearance.revision += 1
            appearance.updated_at = stamp
            self.session.add(CharacterDomainVersion(
                id=self.identifier("character-version"), character_id=appearance.character_id,
                record_type="appearance", record_id=appearance.id, revision=appearance.revision,
                snapshot_json=json.dumps(record_values(appearance), ensure_ascii=False),
                reason="删除章节并解除关联", created_at=stamp,
            ))
        for state in self.session.scalars(select(CharacterState).join(
            Entity, Entity.id == CharacterState.character_id,
        ).where(Entity.novel_id == chapter.novel_id, (CharacterState.trigger_chapter_id == chapter.id) |
                (CharacterState.next_appearance_chapter_id == chapter.id))):
            if state.trigger_chapter_id == chapter.id:
                state.trigger_chapter_id = None
            if state.next_appearance_chapter_id == chapter.id:
                state.next_appearance_chapter_id = None
            state.revision += 1
            state.updated_at = stamp
            state_snapshot = record_values(state)
            state_snapshot["variables"] = self._decode_reference_json(state_snapshot.pop("variables_json"), list, "人物状态变量数据损坏。")
            self.session.add(CharacterDomainVersion(
                id=self.identifier("character-version"), character_id=state.character_id,
                record_type="state", record_id=state.id, revision=state.revision,
                snapshot_json=json.dumps(state_snapshot, ensure_ascii=False),
                reason="删除章节并解除关联", created_at=stamp,
            ))
        for foreshadowing in self.session.scalars(select(Foreshadowing).where(
            Foreshadowing.novel_id == chapter.novel_id, (Foreshadowing.setup_chapter_id == chapter.id) |
            (Foreshadowing.planned_resolution_chapter_id == chapter.id) | (Foreshadowing.actual_resolution_chapter_id == chapter.id))):
            for field in ("setup_chapter_id", "planned_resolution_chapter_id", "actual_resolution_chapter_id"):
                if getattr(foreshadowing, field) == chapter.id:
                    setattr(foreshadowing, field, None)
            foreshadowing.revision += 1
            foreshadowing.updated_at = stamp

        for suggestion in self.session.scalars(select(CharacterStateSuggestion).join(
            Entity, Entity.id == CharacterStateSuggestion.character_id,
        ).where(Entity.novel_id == chapter.novel_id)):
            changes = self._decode_reference_json(suggestion.changes_json, dict, "人物状态建议数据损坏，无法安全解除。")
            changed_suggestion = False
            for field in ("trigger_chapter_id", "next_appearance_chapter_id"):
                if changes.get(field) == chapter.id:
                    changes[field] = None
                    changed_suggestion = True
            if changed_suggestion:
                suggestion.changes_json = json.dumps(changes, ensure_ascii=False)
                suggestion.updated_at = stamp
        for world_map in self.session.scalars(select(WorldMap).where(WorldMap.novel_id == chapter.novel_id)):
            document = self._decode_reference_json(world_map.document_json, dict, "地图数据损坏，无法安全解除。")
            changed_map = False
            for item in document.get("objects", []):
                if not isinstance(item, dict) or not isinstance(item.get("bindings"), list):
                    continue
                bindings = item["bindings"]
                retained = [binding for binding in bindings if not (
                    isinstance(binding, dict) and binding.get("target_type") == "chapter" and binding.get("target_id") == chapter.id
                )]
                if retained != bindings:
                    item["bindings"] = retained
                    changed_map = True
            if changed_map:
                self.session.add(WorldMapVersion(
                    id=self.identifier("map-version"), map_id=world_map.id, novel_id=world_map.novel_id,
                    name=world_map.name, document_json=world_map.document_json, revision=world_map.revision,
                    source="update", restored_from_revision=None, created_at=stamp,
                ))
                world_map.document_json = json.dumps(document, ensure_ascii=False, separators=(",", ":"))
                world_map.revision += 1
                world_map.updated_at = stamp
        for run in self.session.scalars(select(Run).where(Run.novel_id == chapter.novel_id)):
            context = self._decode_reference_json(run.context_json, dict, "Agent 执行上下文损坏，无法安全解除。")
            preview = context.get("preview")
            selection = preview.get("selection") if isinstance(preview, dict) else None
            version_ids = self._selected_version_ids(selection, chapter.id) if isinstance(selection, dict) else set()

            def references_removed_chapter(item):
                return isinstance(item, dict) and (
                    (item.get("type") == "chapter" and item.get("id") == chapter.id)
                    or (item.get("type") == "chapter_version" and item.get("id") in version_ids)
                )

            changed_context = False
            if isinstance(context.get("included"), list):
                included = [item for item in context["included"] if not references_removed_chapter(item)]
                changed_context = changed_context or len(included) != len(context["included"])
                context["included"] = included
            if isinstance(preview, dict):
                for key in ("selected", "excluded"):
                    if isinstance(preview.get(key), list):
                        items = [item for item in preview[key] if not references_removed_chapter(item)]
                        changed_context = changed_context or len(items) != len(preview[key])
                        preview[key] = items
                selection = preview.get("selection")
                if isinstance(selection, dict):
                    if version_ids:
                        selection["chapter_versions"] = [item for item in selection["chapter_versions"]
                                                         if not isinstance(item, dict) or item.get("id") not in version_ids]
                        changed_context = True
                    if selection.get("anchor_chapter_id") == chapter.id:
                        selection["anchor_chapter_id"] = None
                        changed_context = True
                    if isinstance(selection.get("chapter_ids"), list):
                        ids = [item for item in selection["chapter_ids"] if item != chapter.id]
                        changed_context = changed_context or len(ids) != len(selection["chapter_ids"])
                        selection["chapter_ids"] = ids
            if changed_context:
                run.context_json = json.dumps(context, ensure_ascii=False, separators=(",", ":"))

        self.session.execute(delete(StoryEventReference).where(
            StoryEventReference.novel_id == chapter.novel_id,
            StoryEventReference.target_type == "chapter", StoryEventReference.target_id == chapter.id,
        ))
        self.session.execute(delete(StoryPlotNodeReference).where(
            StoryPlotNodeReference.novel_id == chapter.novel_id,
            StoryPlotNodeReference.target_type == "chapter", StoryPlotNodeReference.target_id == chapter.id,
        ))
        changed = self.session.execute(delete(Chapter).where(
            Chapter.id == chapter.id, Chapter.novel_id == chapter.novel_id, Chapter.revision == revision,
        ).execution_options(synchronize_session=False))
        if affected_rows(changed) != 1:
            raise HTTPException(409, "章节已在其他窗口更新，请刷新后再删除。")
        remaining = list(self.session.scalars(
            select(Chapter).where(Chapter.novel_id == chapter.novel_id).order_by(Chapter.position, Chapter.id)
        ))
        for position, remaining_chapter in enumerate(remaining):
            if remaining_chapter.position != position:
                remaining_chapter.position = position
        self.audit.record("chapter.deleted", "chapter", chapter.id, {
            "novel_id": chapter.novel_id, "revision": revision,
            "structure_revision": structure_revision + 1,
            "archive_id": archive_id, "unlinked_reference_count": impact["summary"]["reference_count"],
        })
        self.session.flush()
        return archive_id

    def list_archives(self, novel_id: str) -> list[dict]:
        if self.session.get(Novel, novel_id) is None:
            raise HTTPException(404, "作品不存在，或已被删除。")
        archives = self.session.scalars(select(ChapterDeletionArchive).where(
            ChapterDeletionArchive.novel_id == novel_id,
        ).order_by(ChapterDeletionArchive.deleted_at.desc(), ChapterDeletionArchive.id.desc()))
        result = []
        for archive in archives:
            payload = self._decode_reference_json(archive.archive_json, dict, "章节归档数据损坏。")
            summary = payload.get("references", {}).get("summary", [])
            result.append({
                "id": archive.id, "novel_id": archive.novel_id,
                "original_chapter_id": archive.original_chapter_id,
                "chapter_title": archive.chapter_title, "deleted_at": archive.deleted_at,
                "revision_count": len(payload.get("versions", [])),
                "snapshot_count": len(payload.get("snapshots", [])),
                "reference_count": sum(item.get("count", 0) for item in summary if isinstance(item, dict)),
                "restorable": self.session.get(Chapter, archive.original_chapter_id) is None,
            })
        return result

    def get_archive(self, archive_id: str) -> dict:
        archive = self.session.get(ChapterDeletionArchive, archive_id)
        if archive is None:
            raise HTTPException(404, "章节归档不存在，或已被移除。")
        payload = self._decode_reference_json(archive.archive_json, dict, "章节归档数据损坏，无法读取。")
        chapter = payload.get("chapter")
        if not isinstance(chapter, dict) or chapter.get("id") != archive.original_chapter_id:
            raise HTTPException(409, "章节归档缺少有效正文，无法读取。")
        novel = self.session.get(Novel, archive.novel_id)
        if novel is None:
            raise HTTPException(404, "作品不存在，或已被删除。")
        return {
            "id": archive.id, "novel_id": archive.novel_id,
            "original_chapter_id": archive.original_chapter_id,
            "chapter_title": archive.chapter_title, "deleted_at": archive.deleted_at,
            "chapter": chapter,
            "versions": payload.get("versions", []),
            "snapshots": payload.get("snapshots", []),
            "references": payload.get("references", {}).get("summary", []),
            "restorable": self.session.get(Chapter, archive.original_chapter_id) is None,
            "structure_revision": novel.structure_revision,
        }

    def restore_archive(self, archive_id: str, confirmed: bool, structure_revision: int) -> dict:
        archive = self.session.get(ChapterDeletionArchive, archive_id)
        if archive is None:
            raise HTTPException(404, "章节归档不存在，或已被移除。")
        if not confirmed:
            raise HTTPException(428, "恢复章节归档需要再次确认。")
        if self.session.get(Chapter, archive.original_chapter_id) is not None:
            raise HTTPException(409, "此归档对应的章节已存在，请先移除正文目录中的同一章节。")
        payload = self._decode_reference_json(archive.archive_json, dict, "章节归档数据损坏，无法恢复。")
        chapter_data = payload.get("chapter")
        if not isinstance(chapter_data, dict) or chapter_data.get("id") != archive.original_chapter_id:
            raise HTTPException(409, "章节归档缺少有效正文，无法恢复。")
        novel = self.session.get(Novel, archive.novel_id)
        if novel is None:
            raise HTTPException(404, "作品不存在，或已被删除。")
        structure_change = self.session.execute(update(Novel).where(
            Novel.id == archive.novel_id, Novel.structure_revision == structure_revision,
        ).values(
            structure_revision=Novel.structure_revision + 1, updated_at=self.now(),
        ).execution_options(synchronize_session=False))
        if affected_rows(structure_change) != 1:
            raise HTTPException(409, "章节目录已在其他窗口变更，请重新检查归档后再恢复。")
        novel.structure_revision = structure_revision + 1
        chapter_data = dict(chapter_data)
        chapter_data["position"] = self.session.scalar(select(func.max(Chapter.position)).where(
            Chapter.novel_id == archive.novel_id,
        ))
        chapter_data["position"] = 0 if chapter_data["position"] is None else chapter_data["position"] + 1
        self.session.add(Chapter(**chapter_data))
        self.session.flush()
        restoration_warnings = []
        for item in payload.get("versions", []):
            self.session.add(ChapterVersion(**item))
        for item in payload.get("snapshots", []):
            self.session.add(Snapshot(**item))
        references = payload.get("references", {})
        for group in references.get("summary", []):
            if group.get("type") != "chapter_volume":
                continue
            volume_ids = group.get("ids", [])
            if not isinstance(volume_ids, list) or len(volume_ids) != 1 or not isinstance(volume_ids[0], str):
                raise HTTPException(409, "章节归档的卷归属损坏，无法恢复。")
            volume = self.session.get(ChapterVolume, volume_ids[0])
            if volume is not None and volume.novel_id == archive.novel_id:
                self.session.add(VolumeChapter(
                    chapter_id=archive.original_chapter_id, volume_id=volume.id, novel_id=archive.novel_id,
                ))
            else:
                restoration_warnings.append("原卷已不存在，恢复的章节暂未分卷。")
        for item in references.get("story_event_references", []):
            event = self.session.get(StoryEvent, item.get("event_id"))
            if event is not None and event.novel_id == archive.novel_id:
                self.session.add(StoryEventReference(**item))
            else:
                restoration_warnings.append("原故事事件已不存在或已移出本作品，未恢复该事件关联。")
        for item in references.get("plot_node_references", []):
            node = self.session.get(StoryPlotNode, item.get("node_id"))
            if node is not None and node.novel_id == archive.novel_id:
                self.session.add(StoryPlotNodeReference(**item))
            else:
                restoration_warnings.append("原剧情节点已不存在或已移出本作品，未恢复该节点关联。")
        for group, model, fields in (
            ("character_knowledge", CharacterKnowledge, ("source_chapter_id", "target_type", "target_id")),
            ("character_appearances", CharacterAppearance, ("chapter_id",)),
            ("character_states", CharacterState, ("trigger_chapter_id", "next_appearance_chapter_id")),
        ):
            for item in references.get(group, []):
                current = self.session.get(model, item.get("id"))
                if not isinstance(current, model):
                    restoration_warnings.append("部分人物认知、出场或状态记录已移除，未恢复其章节关联。")
                    continue
                owner = self.session.get(Entity, current.character_id)
                if owner is None or owner.novel_id != archive.novel_id:
                    restoration_warnings.append("部分人物记录已移出本作品，未恢复其章节关联。")
                    continue
                changed_record = False
                for field in fields:
                    previous = item.get(field)
                    if previous is None:
                        continue
                    value = getattr(current, field)
                    if value is None:
                        setattr(current, field, previous)
                        changed_record = True
                    elif value != previous:
                        raise HTTPException(409, "关联记录已在章节删除后更新，无法安全恢复原关联。")
                if changed_record:
                    current.revision += 1
                    if hasattr(current, "updated_at"):
                        current.updated_at = self.now()
                    record_snapshot = record_values(current)
                    if hasattr(current, "variables_json"):
                        record_snapshot["variables"] = self._decode_reference_json(
                            record_snapshot.pop("variables_json"), list, "人物状态变量数据损坏。"
                        )
                    record_type = {
                        "character_knowledge": "knowledge",
                        "character_appearances": "appearance",
                        "character_states": "state",
                    }.get(group)
                    if record_type:
                        self.session.add(CharacterDomainVersion(
                            id=self.identifier("character-version"), character_id=current.character_id,
                            record_type=record_type, record_id=current.id, revision=current.revision,
                            snapshot_json=json.dumps(record_snapshot, ensure_ascii=False),
                            reason="恢复章节归档并重新关联", created_at=self.now(),
                        ))
        for item in references.get("foreshadowings", []):
            record = self.session.get(Foreshadowing, item.get("id"))
            if record is None:
                restoration_warnings.append("部分伏笔记录已移除，未恢复其章节关联。")
                continue
            if record.novel_id != archive.novel_id:
                restoration_warnings.append("部分伏笔记录已移出本作品，未恢复其章节关联。")
                continue
            changed_record = False
            for field in ("setup_chapter_id", "planned_resolution_chapter_id", "actual_resolution_chapter_id"):
                previous = item.get(field)
                if previous != archive.original_chapter_id:
                    continue
                current = getattr(record, field)
                if current is None:
                    setattr(record, field, previous)
                    changed_record = True
                elif current != previous:
                    raise HTTPException(409, "伏笔章节关联已在删除后更新，无法安全恢复原关联。")
            if changed_record:
                record.revision += 1
                record.updated_at = self.now()
        for item in references.get("world_rule_evidence", []):
            entity = self.session.get(Entity, item.get("entity_id"))
            if entity is not None and entity.novel_id == archive.novel_id:
                existing_evidence = self.session.get(WorldRuleEvidence, item.get("id"))
                if existing_evidence is None:
                    self.session.add(WorldRuleEvidence(**item))
            else:
                restoration_warnings.append("原世界规则已不存在或已移出本作品，未恢复对应正文证据。")
        for item in references.get("entities", []):
            entity = self.session.get(Entity, item.get("id"))
            if entity is None:
                restoration_warnings.append("部分设定记录已移除，未恢复其章节关联。")
                continue
            if entity.novel_id != archive.novel_id:
                restoration_warnings.append("部分设定记录已移出本作品，未恢复其章节关联。")
                continue
            before_relationships = self._decode_reference_json(item.get("relationships_json"), list, "归档中的设定关联数据损坏。")
            current_relationships = self._decode_reference_json(entity.relationships_json, list, "设定关联数据损坏，无法恢复。")
            merged_relationships = current_relationships + [entry for entry in before_relationships if entry not in current_relationships and entry.get("target_type") == "chapter" and entry.get("target_id") == archive.original_chapter_id]
            before_rule = self._decode_reference_json(item.get("rule_json"), dict, "归档中的世界规则数据损坏。")
            current_rule = self._decode_reference_json(entity.rule_json, dict, "世界规则数据损坏，无法恢复。")
            if before_rule.get("first_chapter_id") == archive.original_chapter_id and current_rule.get("first_chapter_id") is None:
                current_rule["first_chapter_id"] = archive.original_chapter_id
            before_ocean = self._decode_reference_json(item.get("ocean_json"), dict, "归档中的人物人格数据损坏。")
            current_ocean = self._decode_reference_json(entity.ocean_json, dict, "人物人格数据损坏，无法恢复。")
            previous_ocean = self._decode_reference_json(entity.ocean_json, dict, "人物人格数据损坏，无法恢复。")
            for key, trait in before_ocean.items():
                if isinstance(trait, dict) and trait.get("chapter_id") == archive.original_chapter_id and isinstance(current_ocean.get(key), dict) and current_ocean[key].get("chapter_id") is None:
                    current_ocean[key]["chapter_id"] = archive.original_chapter_id
            entity_view = {
                "id": entity.id, "novel_id": entity.novel_id, "name": entity.name, "kind": entity.kind,
                "content": entity.content, "created_at": entity.created_at, "updated_at": entity.updated_at,
                "status": entity.status, "revision": entity.revision, "rule_revision": entity.rule_revision,
                "tags": self._decode_reference_json(entity.tags_json, list, "人物标签数据损坏。"),
                "scope": entity.scope, "relationships": current_relationships, "notes": entity.notes,
                "rule": self._decode_reference_json(entity.rule_json, dict, "世界规则数据损坏。") if entity.rule_json else None,
                "character_profile": self._decode_reference_json(entity.character_profile_json, dict, "人物档案数据损坏。") if entity.character_profile_json else None,
                "jung": self._decode_reference_json(entity.jung_json, dict, "人物心理数据损坏。") if entity.jung_json else None,
                "bazi": self._decode_reference_json(entity.bazi_json, dict, "人物八字数据损坏。") if entity.bazi_json else None,
                "ocean": previous_ocean if entity.ocean_json else None,
            }
            self.session.add(EntityVersion(
                id=self.identifier("entity-version"), entity_id=entity.id, revision=entity.revision,
                snapshot_json=json.dumps(entity_view, ensure_ascii=False), created_at=self.now(),
            ))
            entity.relationships_json = json.dumps(merged_relationships, ensure_ascii=False)
            entity.rule_json = json.dumps(current_rule, ensure_ascii=False) if entity.rule_json else None
            entity.ocean_json = json.dumps(current_ocean, ensure_ascii=False) if entity.ocean_json else None
            entity.revision += 1
            entity.updated_at = self.now()
        for item in references.get("maps", []):
            world_map = self.session.get(WorldMap, item.get("id"))
            if world_map is None:
                restoration_warnings.append("原地图已移除，未恢复地图区域关联。")
                continue
            if world_map.novel_id != archive.novel_id:
                restoration_warnings.append("原地图已移出本作品，未恢复地图区域关联。")
                continue
            original = self._decode_reference_json(item.get("document_json"), dict, "归档中的地图数据损坏。")
            current = self._decode_reference_json(world_map.document_json, dict, "地图数据损坏，无法恢复。")
            original_bindings = {
                (obj.get("id"), json.dumps(binding, sort_keys=True, ensure_ascii=False))
                for obj in original.get("objects", []) if isinstance(obj, dict)
                for binding in obj.get("bindings", []) if isinstance(binding, dict)
                and binding.get("target_type") == "chapter" and binding.get("target_id") == archive.original_chapter_id
            }
            current_objects = {obj.get("id"): obj for obj in current.get("objects", []) if isinstance(obj, dict)}
            added = False
            for object_id, binding_json in original_bindings:
                target_object = current_objects.get(object_id)
                if target_object is None:
                    restoration_warnings.append("部分地图区域已移除，未恢复对应区域关联。")
                    continue
                binding = json.loads(binding_json)
                target_object.setdefault("bindings", [])
                if binding not in target_object["bindings"]:
                    target_object["bindings"].append(binding)
                    added = True
            if added:
                self.session.add(WorldMapVersion(
                    id=self.identifier("map-version"), map_id=world_map.id, novel_id=world_map.novel_id,
                    name=world_map.name, document_json=world_map.document_json, revision=world_map.revision,
                    source="restore", restored_from_revision=None, created_at=self.now(),
                ))
                world_map.document_json = json.dumps(current, ensure_ascii=False, separators=(",", ":"))
                world_map.revision += 1
                world_map.updated_at = self.now()
        for item in references.get("suggestions", []):
            suggestion = self.session.get(CharacterStateSuggestion, item.get("id"))
            if suggestion is None:
                restoration_warnings.append("部分人物状态建议已移除，未恢复其章节关联。")
                continue
            owner = self.session.get(Entity, suggestion.character_id)
            if owner is None or owner.novel_id != archive.novel_id:
                restoration_warnings.append("部分人物状态建议已移出本作品，未恢复其章节关联。")
                continue
            old_changes = self._decode_reference_json(item.get("changes_json"), dict, "归档中的人物建议数据损坏。")
            changes = self._decode_reference_json(suggestion.changes_json, dict, "人物建议数据损坏，无法恢复。")
            for field in ("trigger_chapter_id", "next_appearance_chapter_id"):
                if old_changes.get(field) == archive.original_chapter_id and changes.get(field) is None:
                    changes[field] = archive.original_chapter_id
            suggestion.changes_json = json.dumps(changes, ensure_ascii=False)
            suggestion.updated_at = self.now()
        for item in references.get("runs", []):
            run = self.session.get(Run, item.get("id"))
            if run is not None and run.novel_id == archive.novel_id:
                run.context_json = item.get("context_json", run.context_json)
            else:
                restoration_warnings.append("原 Agent 执行记录已不存在，未恢复其章节上下文。")
        novel.updated_at = self.now()
        self.audit.record("chapter.archive_restored", "chapter", archive.original_chapter_id, {
            "novel_id": archive.novel_id, "archive_id": archive.id,
            "revision": chapter_data["revision"], "structure_revision": structure_revision + 1,
        })
        self.session.flush()
        return {
            "chapter_id": archive.original_chapter_id,
            "archive_id": archive.id,
            "title": archive.chapter_title,
            "restoration_warnings": list(dict.fromkeys(restoration_warnings)),
        }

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

        payload = ChapterPatch.model_validate({
            "title": version.title, "content": version.content, "status": version.status,
            "revision": expected_revision, "source": "restore",
            "summary": f"恢复第 {version.revision} 版",
        })
        return self.update(chapter_id, payload, action="chapter.restored")

    def reorder(self, novel_id: str, payload) -> list[Chapter]:
        novel = self._require_novel(novel_id)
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
        if affected_rows(result) != 1:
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
            target: Entity | Chapter | None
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

    def _sync_decision_links(self, entity: Entity, previous_kind: str) -> None:
        # A change of category does not change the identity of a linked entry.
        if (previous_kind == "角色") != (entity.kind == "角色"):
            self.session.execute(update(DecisionLink).where(
                DecisionLink.novel_id == entity.novel_id, DecisionLink.target_id == entity.id,
                DecisionLink.target_type == ("character" if previous_kind == "角色" else "world"),
            ).values(target_type="character" if entity.kind == "角色" else "world"))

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
            if affected_rows(result) != 1:
                raise HTTPException(409, "这条设定已在其他窗口更新，请重新加载后再保存。")
            self.audit.record("worldbuilding.updated", "entity", entity.id, {
                "revision": current_revision + 1,
                "rule_revision": next_rule_revision,
            })
            self.session.refresh(entity)
            self._sync_decision_links(entity, current["kind"])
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
        if affected_rows(result) != 1:
            raise HTTPException(409, "这条设定已在其他窗口更新，请重新加载后再恢复。")
        self.audit.record("worldbuilding.restored", "entity", entity.id, {"source_revision": version.revision})
        self.session.refresh(entity)
        self._sync_decision_links(entity, current["kind"])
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

        def entity_name(identifier: str | None) -> str:
            entry = entry_by_id.get(identifier) if identifier is not None else None
            return entry.name if entry is not None else ""

        def chapter_title(identifier: str | None) -> str:
            chapter = chapter_by_id.get(identifier) if identifier is not None else None
            return chapter.title if chapter is not None else ""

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
                    "target_name": target.name if isinstance(target, Entity) else target.title,
                    "kind": target.kind if isinstance(target, Entity) else "章节",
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
                        "location": entity_name(state.location_entity_id),
                        "faction": entity_name(state.faction_entity_id),
                        "recent_event": entity_name(state.recent_event_entity_id),
                        "trigger_chapter": chapter_title(state.trigger_chapter_id),
                        "next_appearance_chapter": chapter_title(state.next_appearance_chapter_id),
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
            context = "；".join(value for value in (knowledge.title, knowledge.description, knowledge.reason) if value)
            add_incoming(
                character, "人物认知关联", context, "character_knowledge",
                knowledge.id, "target_id", knowledge.revision, {
                    "title": knowledge.title,
                    "description": knowledge.description,
                    "awareness": knowledge.awareness,
                    "certainty": knowledge.certainty,
                    "target": entity_name(knowledge.target_id),
                    "source_chapter": chapter_title(knowledge.source_chapter_id),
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
            context = "；".join(value for value in (appearance.story_time, appearance.role_in_scene, appearance.summary) if value)
            add_incoming(
                character, "人物出场关联事件", context, "character_appearance",
                appearance.id, "event_entity_id", appearance.revision, {
                    "chapter": chapter_title(appearance.chapter_id),
                    "event": entity_name(appearance.event_entity_id),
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
            context = "；".join(value for value in (
                relationship.change_reason,
                relationship.start_story_time,
                relationship.left_perception,
                relationship.right_perception,
            ) if value)
            for character in characters:
                add_incoming(
                    character, f"人物关系变化事件（{relationship.relation_type}）", context,
                    "character_relationship", relationship.id, "event_entity_id",
                    relationship.revision, {
                        "left_character": entity_name(relationship.left_character_id),
                        "right_character": entity_name(relationship.right_character_id),
                        "relation_type": relationship.relation_type,
                        "strength": relationship.strength,
                        "is_public": relationship.is_public,
                        "left_perception": relationship.left_perception,
                        "right_perception": relationship.right_perception,
                        "start_story_time": relationship.start_story_time,
                        "end_story_time": relationship.end_story_time,
                        "change_reason": relationship.change_reason,
                        "event": entity_name(relationship.event_entity_id),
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
