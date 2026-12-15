"""Resolve and bound the exact project material available to an Agent run."""
import json
import math

from fastapi import HTTPException
from sqlalchemy import select

from backend.app.models import Chapter, Entity, Novel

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


def resolve_run_context(session, novel_id, selection, *, for_run=False):
    novel = session.get(Novel, novel_id)
    if novel is None:
        raise HTTPException(404, "作品不存在，或已被删除。")
    chapters = list(session.scalars(
        select(Chapter).where(Chapter.novel_id == novel_id).order_by(Chapter.position, Chapter.id)
    ))
    entities = list(session.scalars(
        select(Entity).where(Entity.novel_id == novel_id).order_by(Entity.kind, Entity.name, Entity.id)
    ))
    chapter_by_id = {chapter.id: chapter for chapter in chapters}
    entity_by_id = {entity.id: entity for entity in entities}
    anchor_id = selection.anchor_chapter_id
    if anchor_id is None:
        anchor = next((chapter for chapter in reversed(chapters) if chapter.status == "写作中"), chapters[-1] if chapters else None)
        anchor_id = anchor.id if anchor else None
    if anchor_id and anchor_id not in chapter_by_id:
        raise HTTPException(422, "所选锚点章节不属于当前作品。")
    if selection.mode in ("current", "adjacent") and anchor_id is None:
        raise HTTPException(409, "作品中还没有章节，无法选择创作上下文。")
    if selection.mode == "current":
        selected_chapters = [chapter_by_id[anchor_id]]
    elif selection.mode == "selected":
        if not selection.chapter_ids:
            raise HTTPException(422, "请至少选择一个章节作为上下文。")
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
    selected_entity_ids = set(selection.entity_ids)
    if selection.mode == "full_book":
        selected_entity_ids = set(entity_by_id)
    if any(entity_id not in entity_by_id for entity_id in selected_entity_ids):
        raise HTTPException(422, "上下文包含不属于当前作品的设定或人物。")
    selected_entities = [entity for entity in entities if entity.id in selected_entity_ids]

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
            "position": chapter.position, "content": chapter.content,
        }, "selected": chapter.id in {item.id for item in selected_chapters},
    } for chapter in chapters)
    candidates.extend({
        "type": "entity", "id": entity.id, "title": entity.name,
        "source": f"{entity.kind} · {entity.name}",
        "content": _entity_data(entity), "selected": entity.id in selected_entity_ids,
    } for entity in entities)

    included = []
    excluded = []
    used_chars = 0
    used_tokens = 0
    requested_overflow = False
    for item in candidates:
        item_chars, item_tokens = _item_size(item)
        if not item["selected"]:
            excluded.append({
                "type": item["type"], "id": item["id"], "title": item["title"],
                "source": item["source"], "reason": "未选择",
            })
            continue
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

    included_ids = {item["id"] for item in included}
    preview_excluded = excluded
    preview = {
        "selected": [{key: item[key] for key in ("type", "id", "title", "source")} for item in included],
        "excluded": preview_excluded[:PREVIEW_EXCLUSION_LIMIT],
        "excluded_count": len(excluded),
        "excluded_capacity_count": len(preview_excluded),
        "exclusion_list_truncated": len(preview_excluded) > PREVIEW_EXCLUSION_LIMIT,
        "chars": used_chars, "estimated_tokens": used_tokens,
        "can_run": not requested_overflow,
        "selection": {
            "mode": selection.mode, "anchor_chapter_id": anchor_id,
            "chapter_ids": [chapter.id for chapter in selected_chapters],
            "entity_ids": [entity.id for entity in selected_entities],
            "neighbor_count": selection.neighbor_count,
        },
    }
    available = {
        "chapters": [{
            "id": chapter.id, "title": chapter.title, "position": chapter.position,
            "status": chapter.status, "selected": chapter.id in {item.id for item in selected_chapters},
        } for chapter in chapters],
        "entities": [{
            "id": entity.id, "name": entity.name, "kind": entity.kind,
            "status": entity.status, "selected": entity.id in selected_entity_ids,
        } for entity in entities],
    }
    if for_run and not preview["can_run"]:
        raise HTTPException(413, "所选上下文超过安全容量，请缩小所选章节或设定后再启动。")
    return {"included": included, "preview": preview, "available": available}
