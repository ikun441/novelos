"""Resolve and bound the exact project material available to an Agent run."""
import json
import math

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models import Chapter, DecisionRecord, Entity, Novel, ResearchDocument
from backend.app.schemas.research import ResearchDocumentSelection
from backend.app.services.agent_configuration import configuration_digest
from backend.app.services.map_context import map_source
from backend.app.services.version_context import version_sources
from backend.app.services.story_context import story_candidates, story_options
from backend.app.models.characters import (
    CharacterAppearance,
    CharacterDomainVersion,
    CharacterKnowledge,
    CharacterRelationship,
    CharacterState,
)

MAX_CONTEXT_CHARS = 50000
MAX_CONTEXT_TOKENS = 16000
PREVIEW_EXCLUSION_LIMIT = 100


def estimate_tokens(value: str) -> int:
    cjk_count = sum(1 for character in value if "\u3400" <= character <= "\u9fff")
    other_count = len(value) - cjk_count
    return cjk_count + math.ceil(other_count / 4)


def _entity_data(entity):
    data = {
        "id": entity.id, "name": entity.name, "kind": entity.kind,
        "status": entity.status, "content": entity.content,
        "tags": json.loads(entity.tags_json or "[]"), "scope": entity.scope,
        "relationships": json.loads(entity.relationships_json or "[]"),
        "notes": entity.notes,
    }
    for column, key in (("rule_json", "rule"), ("character_profile_json", "character_profile"),
                        ("jung_json", "jung"), ("bazi_json", "bazi"),
                        ("ocean_json", "ocean")):
        value = getattr(entity, column)
        if value:
            data[key] = json.loads(value)
    return data


def _item_size(item):
    encoded = json.dumps(item["content"], ensure_ascii=False, separators=(",", ":"))
    return len(encoded), estimate_tokens(encoded)


def _entity_reference(entities, entity_id):
    entity = entities.get(entity_id)
    return {"id": entity.id, "name": entity.name, "kind": entity.kind} if entity else None


def _chapter_reference(chapters, chapter_id):
    chapter = chapters.get(chapter_id)
    return {"id": chapter.id, "title": chapter.title, "position": chapter.position} if chapter else None


def _character_domain_data(session, character, novel_id, entity_by_id, chapter_by_id):
    state = session.scalar(select(CharacterState).where(CharacterState.character_id == character.id))
    state_data = None
    if state:
        try:
            variables = json.loads(state.variables_json or "[]")
        except (TypeError, ValueError):
            variables = []
        state_data = {
            "story_time": state.story_time,
            "location": _entity_reference(entity_by_id, state.location_entity_id),
            "faction": _entity_reference(entity_by_id, state.faction_entity_id),
            "action": state.action,
            "goal": state.goal,
            "mental_state": state.mental_state,
            "variables": variables,
            "trigger_chapter": _chapter_reference(chapter_by_id, state.trigger_chapter_id),
            "recent_event": _entity_reference(entity_by_id, state.recent_event_entity_id),
            "next_appearance": _chapter_reference(chapter_by_id, state.next_appearance_chapter_id),
            "revision": state.revision,
        }
    knowledge_rows = session.scalars(
        select(CharacterKnowledge).where(CharacterKnowledge.character_id == character.id)
        .order_by(CharacterKnowledge.updated_at.desc(), CharacterKnowledge.id.desc()).limit(20)
    )
    knowledge = [{
        "title": item.title, "description": item.description,
        "awareness": item.awareness, "certainty": item.certainty,
        "target": (_entity_reference(entity_by_id, item.target_id)
                   if item.target_type == "entity" else _chapter_reference(chapter_by_id, item.target_id)),
        "source_chapter": _chapter_reference(chapter_by_id, item.source_chapter_id),
        "story_time": item.story_time, "reason": item.reason,
    } for item in knowledge_rows]
    appearance_rows = session.scalars(
        select(CharacterAppearance).where(CharacterAppearance.character_id == character.id)
        .order_by(CharacterAppearance.updated_at.desc(), CharacterAppearance.id.desc()).limit(20)
    )
    appearances = [{
        "chapter": _chapter_reference(chapter_by_id, item.chapter_id),
        "event": _entity_reference(entity_by_id, item.event_entity_id),
        "story_time": item.story_time, "type": item.appearance_type,
        "role": item.role_in_scene, "summary": item.summary,
    } for item in appearance_rows]
    relationship_rows = session.scalars(
        select(CharacterRelationship).where(
            CharacterRelationship.novel_id == novel_id,
            (CharacterRelationship.left_character_id == character.id)
            | (CharacterRelationship.right_character_id == character.id),
        ).order_by(CharacterRelationship.updated_at.desc(), CharacterRelationship.id.desc()).limit(30)
    )
    relationships = [{
        "left": _entity_reference(entity_by_id, item.left_character_id),
        "right": _entity_reference(entity_by_id, item.right_character_id),
        "type": item.relation_type, "strength": item.strength,
        "public": item.is_public,
        "left_perception": item.left_perception,
        "right_perception": item.right_perception,
        "start_story_time": item.start_story_time,
        "end_story_time": item.end_story_time,
        "change_reason": item.change_reason,
        "status": item.status,
    } for item in relationship_rows]
    state_versions = session.scalars(
        select(CharacterDomainVersion).where(
            CharacterDomainVersion.character_id == character.id,
            CharacterDomainVersion.record_type == "state",
        ).order_by(CharacterDomainVersion.created_at.desc(), CharacterDomainVersion.id.desc()).limit(12)
    )
    state_history = []
    for version in state_versions:
        try:
            snapshot = json.loads(version.snapshot_json)
        except (TypeError, ValueError):
            continue
        state_history.append({
            "story_time": snapshot.get("story_time", ""),
            "action": snapshot.get("action", ""),
            "goal": snapshot.get("goal", ""),
            "mental_state": snapshot.get("mental_state", ""),
            "reason": version.reason,
        })
    return {
        "current_state": state_data,
        "knowledge_boundary": knowledge,
        "appearances_and_story_nodes": appearances,
        "relationships": relationships,
        "recent_state_changes": state_history,
    }


def _directory(session, novel_id):
    chapters = session.execute(select(Chapter.id, Chapter.title, Chapter.position, Chapter.status, Chapter.revision).where(
        Chapter.novel_id == novel_id,
    ).order_by(Chapter.position, Chapter.id)).all()
    entities = session.execute(select(Entity.id, Entity.name, Entity.kind, Entity.status, Entity.revision).where(
        Entity.novel_id == novel_id,
    ).order_by(Entity.kind, Entity.name, Entity.id)).all()
    return chapters, entities


def run_context_options(session, novel_id, directory=None, chapter_ids=(), entity_ids=()):
    chapters, entities = directory if directory is not None else _directory(session, novel_id)
    return {
        "chapters": [dict(row._mapping, selected=row.id in chapter_ids) for row in chapters],
        "entities": [dict(row._mapping, selected=row.id in entity_ids) for row in entities],
        "story": story_options(session, novel_id),
    }


def research_sources(session: Session, novel_id: str, documents: list[ResearchDocumentSelection]) -> list[dict]:
    document_ids = [document.id for document in documents]
    rows = session.execute(select(
        ResearchDocument.id, ResearchDocument.title, ResearchDocument.category, ResearchDocument.source,
        ResearchDocument.status, ResearchDocument.revision, ResearchDocument.content,
    ).where(ResearchDocument.novel_id == novel_id, ResearchDocument.id.in_(document_ids))).mappings()
    by_id = {row["id"]: dict(row) for row in rows}
    if len(by_id) != len(documents):
        raise HTTPException(422, "所选研究资料不存在或不属于当前作品，请取消后重新勾选。")
    sources = []
    for document in documents:
        content = by_id[document.id]
        if content["revision"] != document.revision:
            raise HTTPException(409, "研究资料已变化，请取消选择并重新勾选最新修订。")
        status = "外部参考" if content["status"] == "external" else "待确认"
        sources.append({
            "type": "research_document", "id": document.id, "title": content["title"],
            "source": f"研究资料 · {status}（非正式设定） · {content['title']} · r{document.revision}",
            "content": content,
        })
    return sources


def resolve_run_context(session, novel_id, selection, *, for_run=False, character_id=None, review_suggestion=None):
    novel = session.get(Novel, novel_id)
    if novel is None:
        raise HTTPException(404, "作品不存在，或已被删除。")
    if review_suggestion is not None and selection.has_story_selection:
        raise HTTPException(422, "提案复核不能附加剧情线或时间段。")
    if review_suggestion is not None and selection.research_documents:
        raise HTTPException(422, "提案复核不能附加研究资料。")
    if selection.world_map and (review_suggestion is not None or character_id is not None):
        raise HTTPException(422, "地图资料仅适用于普通协作。")
    if selection.chapter_versions and (review_suggestion is not None or character_id is not None):
        raise HTTPException(422, "章节历史仅适用于普通协作。")
    research = research_sources(session, novel_id, selection.research_documents) if selection.research_documents else []
    chapters, entities = _directory(session, novel_id)
    chapter_by_id = {chapter.id: chapter for chapter in chapters}
    entity_by_id = {entity.id: entity for entity in entities}
    anchor_id = selection.anchor_chapter_id
    explicit_sources = selection.has_story_selection or bool(selection.research_documents or selection.world_map or selection.chapter_versions)
    if anchor_id is None and not (explicit_sources and selection.mode in ("selected", "full_book")):
        anchor = next((chapter for chapter in reversed(chapters) if chapter.status == "写作中"), chapters[-1] if chapters else None)
        anchor_id = anchor.id if anchor else None
    if anchor_id and anchor_id not in chapter_by_id:
        raise HTTPException(422, "所选锚点章节不属于当前作品。")
    if selection.mode in ("current", "adjacent") and anchor_id is None:
        raise HTTPException(409, "作品中还没有章节，无法选择创作上下文。")
    if selection.mode == "current":
        selected_chapters = [chapter_by_id[anchor_id]]
    elif selection.mode == "selected":
        if not (selection.chapter_ids or selection.entity_ids or selection.decision_ids or explicit_sources):
            raise HTTPException(422, "请至少选择章节、章节历史、设定、地图、剧情线、时间段、决策或研究资料中的一项。")
        if any(chapter_id not in chapter_by_id for chapter_id in selection.chapter_ids):
            raise HTTPException(422, "上下文包含不属于当前作品的章节。")
        chapter_ids = set(selection.chapter_ids)
        selected_chapters = [chapter for chapter in chapters if chapter.id in chapter_ids]
    elif selection.mode == "adjacent":
        anchor_index = next(index for index, chapter in enumerate(chapters) if chapter.id == anchor_id)
        start = max(0, anchor_index - selection.neighbor_count)
        end = min(len(chapters), anchor_index + selection.neighbor_count + 1)
        selected_chapters = chapters[start:end]
    else:
        selected_chapters = chapters
    selected_chapter_ids = {chapter.id for chapter in selected_chapters}
    selected_entity_ids = set(selection.entity_ids)
    if selection.mode == "full_book":
        selected_entity_ids = set(entity_by_id)
    if any(entity_id not in entity_by_id for entity_id in selected_entity_ids):
        raise HTTPException(422, "上下文包含不属于当前作品的设定或人物。")
    selected_entities = [entity for entity in entities if entity.id in selected_entity_ids]
    chapter_query = select(Chapter.id, Chapter.content).where(Chapter.novel_id == novel_id)
    entity_query = select(Entity).where(Entity.novel_id == novel_id)
    if selection.mode != "full_book":
        chapter_query = chapter_query.where(Chapter.id.in_(selected_chapter_ids))
        entity_query = entity_query.where(Entity.id.in_(selected_entity_ids))
    chapter_contents = dict(session.execute(chapter_query).all()) if selected_chapter_ids else {}
    entity_contents = {row.id: _entity_data(row) for row in session.scalars(entity_query)} if selected_entity_ids else {}

    novel_data = {
        "title": novel.title, "subtitle": novel.subtitle,
        "description": novel.description, "genre": novel.genre,
    }
    candidates = [{
        "type": "project", "id": novel.id, "title": novel.title,
        "source": "作品资料", "content": novel_data, "selected": True,
    }]
    candidates.extend({
        "type": "chapter", "id": chapter.id, "title": chapter.title,
        "source": f"章节 · 第 {chapter.position + 1} 章",
        "content": {
            "id": chapter.id, "title": chapter.title, "status": chapter.status,
            "position": chapter.position, "content": chapter_contents.get(chapter.id),
        }, "selected": chapter.id in selected_chapter_ids,
    } for chapter in chapters)
    candidates.extend({
        "type": "entity", "id": entity.id, "title": entity.name,
        "source": f"{entity.kind} · {entity.name}",
        "content": entity_contents.get(entity.id), "selected": entity.id in selected_entity_ids,
    } for entity in entities)
    if character_id:
        character = entity_by_id.get(character_id)
        if character is None or character.kind != "角色":
            raise HTTPException(422, "分析人物必须属于当前作品。")
        candidates.append({
            "type": "character_domain", "id": character_id,
            "title": f"{character.name} · 动态人物资料",
            "source": f"人物动态资料 · {character.name}",
            "content": _character_domain_data(session, character, novel_id, entity_by_id, chapter_by_id),
            "selected": True,
        })

    if selection.has_story_selection:
        candidates.extend(story_candidates(session, novel_id, selection))

    selected_map = map_source(session, novel_id, selection.world_map) if selection.world_map else None
    if selected_map:
        candidates.append(selected_map | {"selected": True})

    if selection.decision_ids:
        if review_suggestion is not None:
            raise HTTPException(422, "提案复核不能附加决策记录。")
        rows = session.execute(select(
            DecisionRecord.id, DecisionRecord.title, DecisionRecord.status, DecisionRecord.original_status,
            DecisionRecord.revision, DecisionRecord.reason, DecisionRecord.author_decision, DecisionRecord.created_at,
        ).where(DecisionRecord.novel_id == novel_id, DecisionRecord.id.in_(selection.decision_ids))).mappings()
        decisions = {row["id"]: dict(row) for row in rows}
        if len(decisions) != len(selection.decision_ids):
            raise HTTPException(422, "所选创作决策不存在或不属于当前作品。")
        for decision_id in selection.decision_ids:
            item = decisions[decision_id]
            candidates.append({
                "type": "decision", "id": decision_id, "title": item["title"],
                "source": f"决策摘要 · {item['title']} · r{item['revision']}", "content": item, "selected": True,
            })

    candidates.extend(source | {"selected": True} for source in research)
    historical = version_sources(session, novel_id, selection.chapter_versions)
    candidates.extend(source | {"selected": True} for source in historical)

    if review_suggestion is not None:
        candidates = [item for item in candidates if item["type"] in ("chapter", "entity") and item["selected"]]
        if len(candidates) != 1:
            raise HTTPException(422, "重新分析必须指定唯一目标。")
        if candidates[0]["type"] == "entity":
            entry = candidates[0]["content"]
            candidates[0]["content"] = {key: entry[key] for key in ("name", "kind", "content")}
        candidates[0]["content"]["previous_suggestion"] = review_suggestion

    included = []
    excluded = []
    used_chars = 0
    used_tokens = 0
    requested_overflow = False
    for item in candidates:
        if not item["selected"]:
            excluded.append({
                "type": item["type"], "id": item["id"], "title": item["title"],
                "source": item["source"], "reason": "未选择",
            })
            continue
        item_chars, item_tokens = _item_size(item)
        if used_chars + item_chars > MAX_CONTEXT_CHARS or used_tokens + item_tokens > MAX_CONTEXT_TOKENS:
            requested_overflow = True
            excluded.append({
                "type": item["type"], "id": item["id"], "title": item["title"],
                "source": item["source"], "reason": "超过上下文容量",
            })
            continue
        included.append({
            "type": item["type"], "id": item["id"], "title": item["title"],
            "source": item["source"], "content": item["content"],
        })
        used_chars += item_chars
        used_tokens += item_tokens

    preview_excluded = sorted(excluded, key=lambda item: (item["reason"] == "未选择", item["type"] != "research_document"))
    preview = {
        "selected": [{key: item[key] for key in ("type", "id", "title", "source")} for item in included],
        "excluded": preview_excluded[:PREVIEW_EXCLUSION_LIMIT],
        "excluded_count": len(excluded),
        "excluded_capacity_count": sum(item["reason"] == "超过上下文容量" for item in excluded),
        "exclusion_list_truncated": len(preview_excluded) > PREVIEW_EXCLUSION_LIMIT,
        "chars": used_chars, "estimated_tokens": used_tokens,
        "can_run": not requested_overflow,
        "selection": {
            "mode": selection.mode, "anchor_chapter_id": anchor_id,
            "chapter_ids": [chapter.id for chapter in selected_chapters],
            "entity_ids": [entity.id for entity in selected_entities],
            "decision_ids": selection.decision_ids,
            "research_documents": [document.model_dump() for document in selection.research_documents],
            "plot_line_ids": selection.plot_line_ids,
            "include_plot_graph": bool(selection.plot_line_ids) and selection.include_plot_graph,
            "time_range": selection.time_range.model_dump() if selection.time_range else None,
            "neighbor_count": selection.neighbor_count,
        },
    }
    if for_run and not preview["can_run"]:
        raise HTTPException(413, "所选上下文超过安全容量，请减少所选资料后再启动。")
    if selection.world_map:
        preview["selection"]["world_map"] = selection.world_map.model_dump()
    if historical:
        preview["selection"]["chapter_versions"] = [item.model_dump() for item in selection.chapter_versions]
    if (selection.has_story_selection or selected_map or historical) and preview["can_run"]:
        digest = configuration_digest([novel_id, preview["selection"], included])
        if selection.has_story_selection:
            preview["story_snapshot"] = digest
        if selected_map:
            preview["map_snapshot"] = digest
        if historical:
            preview["version_snapshot"] = digest
    available = {} if for_run else run_context_options(
        session, novel_id, (chapters, entities), selected_chapter_ids, selected_entity_ids,
    )
    if selected_map and not for_run:
        available["map_selection"] = selected_map["content"]
    return {"included": included, "preview": preview, "available": available}
