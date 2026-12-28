"""Collect complete, authorized report inputs and their ordered evidence manifest."""
import json
import math
from collections import defaultdict
from itertools import chain

from fastapi import HTTPException
from pydantic import TypeAdapter
from sqlalchemy import select
from sqlalchemy.orm import Session, aliased

from backend.app.models import (
    Chapter, CharacterDomainVersion, CharacterKnowledge, CharacterRelationship, CharacterState,
    Entity, Novel, StoryBranch, StoryPlotEdge, StoryPlotLine, StoryPlotNode, StoryPlotNodePlotLine,
)
from backend.app.models.volumes import ChapterVolume, VolumeChapter
from backend.app.schemas.plot import PlotCondition, PlotNodePosition
from backend.app.schemas.writing import (
    BaziProfile, CharacterProfile, CharacterStateVariable, EntityRelationship, JungProfile,
    OceanProfile, WorldRuleDefinition,
)
from backend.app.services.agent_capabilities import filter_agent_context
from backend.app.services.branch_report_sources import branch_report_materials, branch_report_targets
from backend.app.services.foreshadow_report_sources import foreshadow_materials


_REQUIRED = {
    "book": "read_chapters", "volume": "read_chapters", "chapter": "read_chapters",
    "character": "read_characters", "plot": "read_story_graph", "world": "read_world",
}
_GLOBAL_TITLES = {"book": "全书", "plot": "剧情", "world": "世界观"}
_PROFILES = {
    "character_profile": CharacterProfile, "jung": JungProfile, "bazi": BaziProfile, "ocean": OceanProfile,
}
_STATE_TEXT = ("story_time", "action", "goal", "mental_state")
_STATE_WORLD = ("location_entity_id", "faction_entity_id", "recent_event_entity_id")
_STATE_CHAPTERS = ("trigger_chapter_id", "next_appearance_chapter_id")
_TAGS = TypeAdapter(list[str])
_RELATIONS = TypeAdapter(list[EntityRelationship])
_VARIABLES = TypeAdapter(list[CharacterStateVariable])
_CONDITION = TypeAdapter(PlotCondition)


def _require_novel(session, novel_id):
    if session.scalar(select(Novel.id).where(Novel.id == novel_id)) is None:
        raise HTTPException(404, "作品不存在，或已被删除。")


def report_targets(session: Session, novel_id: str) -> list[dict]:
    has_branches = session.scalar(select(
        select(StoryBranch.id).where(StoryBranch.novel_id == Novel.id).exists(),
    ).select_from(Novel).where(Novel.id == novel_id))
    if has_branches is None:
        raise HTTPException(404, "作品不存在，或已被删除。")
    targets = [{"scope": "book", "target_id": None, "title": _GLOBAL_TITLES["book"]}]
    for scope, statement in (
        ("volume", select(ChapterVolume.id, ChapterVolume.title).where(
            ChapterVolume.novel_id == novel_id).order_by(ChapterVolume.position, ChapterVolume.id)),
        ("chapter", select(Chapter.id, Chapter.title).where(
            Chapter.novel_id == novel_id).order_by(Chapter.position, Chapter.id)),
        ("character", select(Entity.id, Entity.name).where(
            Entity.novel_id == novel_id, Entity.kind == "角色").order_by(Entity.name, Entity.id)),
    ):
        targets.extend({"scope": scope, "target_id": target_id, "title": title}
                       for target_id, title in session.execute(statement))
    targets.extend({"scope": scope, "target_id": None, "title": _GLOBAL_TITLES[scope]}
                   for scope in ("plot", "world"))
    if has_branches:
        targets.extend(branch_report_targets(session, novel_id))
    return targets


def _chapters(session, novel_id, scope, target_id):
    statement = select(Chapter.id, Chapter.title, Chapter.revision, Chapter.content).where(Chapter.novel_id == novel_id)
    if scope == "volume":
        volume = session.execute(select(
            ChapterVolume.title, ChapterVolume.summary, Novel.structure_revision,
        ).join(Novel, Novel.id == ChapterVolume.novel_id).where(
            ChapterVolume.novel_id == novel_id, ChapterVolume.id == target_id,
        )).one_or_none()
        if volume is None:
            raise HTTPException(404, "卷不存在，或已被删除。")
        yield "volume", target_id, volume.title, volume.structure_revision, volume.summary
        statement = statement.join(VolumeChapter).where(
            VolumeChapter.novel_id == novel_id, VolumeChapter.volume_id == target_id,
        )
    elif scope == "chapter":
        statement = statement.where(Chapter.id == target_id)
    found = has_text = False
    statement = statement.order_by(Chapter.position, Chapter.id).execution_options(yield_per=128)
    for chapter in session.execute(statement):
        found = True
        if chapter.content and not chapter.content.isspace():
            has_text = True
        yield "chapter", chapter.id, chapter.title, chapter.revision, chapter.content
    if scope == "chapter" and not found:
        raise HTTPException(404, "章节不存在，或已被删除。")
    if not has_text:
        raise HTTPException(422, "所选范围还没有可分析的章节正文。")


def _json(raw, schema):
    try:
        if isinstance(schema, TypeAdapter):
            parsed = schema.validate_json(raw, strict=True)
            return schema.dump_python(parsed, mode="json", exclude_unset=True)
        return schema.model_validate_json(raw, strict=True).model_dump(mode="json", exclude_unset=True)
    except (TypeError, ValueError, RecursionError):
        raise HTTPException(409, "分析材料中的结构化数据损坏，请检查后重试。") from None


def _relationships(raw, entities, chapters):
    return [relation for relation in _json(raw, _RELATIONS)
            if relation["target_id"] in (entities if relation["target_type"] == "entity" else chapters)]


def _world_kinds(session, novel_id):
    return dict(session.execute(select(Entity.id, Entity.kind).where(
        Entity.novel_id == novel_id, Entity.kind != "角色",
    )).all())


def _world(session, novel_id, capabilities):
    relations = "read_relationships" in capabilities
    columns = [Entity.id, Entity.name, Entity.kind, Entity.revision, Entity.status, Entity.scope,
               Entity.tags_json, Entity.content, Entity.notes, Entity.rule_json]
    if relations:
        columns.append(Entity.relationships_json)
    kinds = _world_kinds(session, novel_id) if relations else {}
    chapters = _chapter_ids(session, novel_id, capabilities) if relations else set()
    rows = session.execute(select(*columns).where(
        Entity.novel_id == novel_id, Entity.kind != "角色",
    ).order_by(Entity.kind, Entity.name, Entity.id).execution_options(yield_per=128))
    for row in rows:
        content = {"name": row.name, "kind": row.kind, "status": row.status, "scope": row.scope,
                   "tags": _json(row.tags_json, _TAGS), "content": row.content, "notes": row.notes}
        if relations:
            content["relationships"] = _relationships(row.relationships_json, kinds, chapters)
        if row.kind == "世界规则" and row.rule_json:
            rule = _json(row.rule_json, WorldRuleDefinition)
            related = rule.pop("related_rule_ids", [])
            if relations:
                rule["related_rule_ids"] = [key for key in related if kinds.get(key) == "世界规则"]
            if rule.get("first_chapter_id") not in chapters:
                rule.pop("first_chapter_id", None)
            content["rule"] = rule
        yield "entity", row.id, row.name, row.revision, content


def _chapter_ids(session, novel_id, capabilities):
    if "read_chapters" not in capabilities:
        return set()
    return set(session.scalars(select(Chapter.id).where(Chapter.novel_id == novel_id)))


def _character(session, novel_id, character_id, capabilities):
    psychology = "read_character_psychology" in capabilities
    relations = "read_relationships" in capabilities
    columns = [Entity.name, Entity.kind, Entity.revision, Entity.status, Entity.scope, Entity.tags_json]
    if psychology:
        columns.extend([Entity.content, Entity.notes, Entity.character_profile_json,
                        Entity.jung_json, Entity.bazi_json, Entity.ocean_json])
    if relations:
        columns.append(Entity.relationships_json)
    scope = (Entity.novel_id == novel_id, Entity.id == character_id, Entity.kind == "角色")
    character = session.execute(select(*columns).where(*scope)).one_or_none()
    if character is None:
        raise HTTPException(404, "人物不存在，或已被删除。")
    chapters = _chapter_ids(session, novel_id, capabilities)
    entities = set()
    if relations:
        entities.update(session.scalars(select(Entity.id).where(
            Entity.novel_id == novel_id, Entity.kind == "角色",
        )))
    world = _world_kinds(session, novel_id) if "read_world" in capabilities and (relations or psychology) else {}
    if relations:
        entities.update(world)
    content = {"name": character.name, "kind": character.kind, "status": character.status,
               "scope": character.scope, "tags": _json(character.tags_json, _TAGS)}
    if psychology:
        content.update(content=character.content, notes=character.notes)
        for field, schema in _PROFILES.items():
            raw = getattr(character, field + "_json")
            if raw:
                content[field] = _json(raw, schema)
        for trait in content.get("ocean", {}).values():
            if isinstance(trait, dict) and trait.get("chapter_id") not in chapters:
                trait.pop("chapter_id", None)
    if relations:
        content["relationships"] = _relationships(character.relationships_json, entities, chapters)
    yield "entity", character_id, character.name, character.revision, content

    owner = select(Entity.id).where(*scope).scalar_subquery()
    yield from _knowledge(session, owner, entities, chapters)
    if psychology:
        yield from _states(session, owner, character.name, world, chapters)
    if relations:
        yield from _character_links(session, novel_id, character_id, world)


def _knowledge(session, owner, entities, chapters):
    columns = [CharacterKnowledge.id, CharacterKnowledge.title, CharacterKnowledge.revision,
               CharacterKnowledge.description, CharacterKnowledge.awareness, CharacterKnowledge.certainty,
               CharacterKnowledge.story_time, CharacterKnowledge.reason]
    if chapters:
        columns.append(CharacterKnowledge.source_chapter_id)
    if chapters or entities:
        columns.extend([CharacterKnowledge.target_type, CharacterKnowledge.target_id])
    knowledge = session.execute(select(*columns).where(
        CharacterKnowledge.character_id == owner,
    ).order_by(CharacterKnowledge.created_at, CharacterKnowledge.id).execution_options(yield_per=128)).mappings()
    for item in knowledge:
        facts = {key: item[key] for key in ("title", "description", "awareness", "certainty", "story_time", "reason")}
        if item.get("source_chapter_id") in chapters:
            facts["source_chapter_id"] = item["source_chapter_id"]
        if ((item.get("target_type") == "entity" and item["target_id"] in entities)
                or (item.get("target_type") == "chapter" and item["target_id"] in chapters)):
            facts.update(target_type=item["target_type"], target_id=item["target_id"])
        yield "character_domain", item["id"], item["title"], item["revision"], {"knowledge_boundary": [facts]}


def _character_links(session, novel_id, character_id, world):
    left, right = aliased(Entity), aliased(Entity)
    columns = [CharacterRelationship.id, CharacterRelationship.revision,
               CharacterRelationship.left_character_id, CharacterRelationship.right_character_id,
               CharacterRelationship.relation_type, CharacterRelationship.strength, CharacterRelationship.is_public,
               CharacterRelationship.left_perception, CharacterRelationship.right_perception,
               CharacterRelationship.start_story_time, CharacterRelationship.end_story_time,
               CharacterRelationship.change_reason, CharacterRelationship.status,
               left.name.label("left_name"), right.name.label("right_name")]
    if world:
        columns.append(CharacterRelationship.event_entity_id)
    links = session.execute(select(*columns).select_from(CharacterRelationship).join(
        left, left.id == CharacterRelationship.left_character_id,
    ).join(right, right.id == CharacterRelationship.right_character_id).where(
        CharacterRelationship.novel_id == novel_id, left.novel_id == novel_id, right.novel_id == novel_id,
        left.kind == "角色", right.kind == "角色", (left.id == character_id) | (right.id == character_id),
    ).order_by(CharacterRelationship.created_at, CharacterRelationship.id).execution_options(yield_per=128))
    for link in links:
        relation = {
            "left": {"id": link.left_character_id, "name": link.left_name},
            "right": {"id": link.right_character_id, "name": link.right_name},
            "type": link.relation_type, "strength": link.strength, "public": link.is_public,
            "left_perception": link.left_perception, "right_perception": link.right_perception,
            "start_story_time": link.start_story_time, "end_story_time": link.end_story_time,
            "change_reason": link.change_reason, "status": link.status,
        }
        if world and link.event_entity_id in world:
            relation["event_entity_id"] = link.event_entity_id
        title = f"{link.left_name} · {link.right_name}"
        yield "character_domain", link.id, title, link.revision, {"relationships": [relation]}


def _state_fields(values, world, chapters):
    result = {key: values[key] for key in _STATE_TEXT if isinstance(values.get(key), str)}
    for fields, permitted in ((_STATE_WORLD, world), (_STATE_CHAPTERS, chapters)):
        for field in fields:
            if isinstance(values.get(field), str) and values[field] in permitted:
                result[field] = values[field]
    return result


def _states(session, owner, name, world, chapters):
    fields = _STATE_TEXT + (_STATE_WORLD if world else ()) + (_STATE_CHAPTERS if chapters else ())
    state = session.execute(select(
        CharacterState.id, CharacterState.character_id, CharacterState.revision, CharacterState.variables_json,
        *(getattr(CharacterState, key) for key in fields),
    ).where(
        CharacterState.character_id == owner,
    )).mappings().one_or_none()
    if state is None:
        return
    current = _state_fields(state, world, chapters)
    current["variables"] = _json(state["variables_json"], _VARIABLES)
    yield "character_domain", state["id"], f"{name} · 当前状态", state["revision"], {"current_state": current}
    versions = session.execute(select(
        CharacterDomainVersion.id, CharacterDomainVersion.revision, CharacterDomainVersion.snapshot_json,
        CharacterDomainVersion.reason,
    ).where(
        CharacterDomainVersion.character_id == owner, CharacterDomainVersion.record_type == "state",
        CharacterDomainVersion.record_id == state["id"],
    ).order_by(CharacterDomainVersion.revision, CharacterDomainVersion.id).execution_options(yield_per=128))
    for version in versions:
        try:
            snapshot = json.loads(version.snapshot_json)
            if not isinstance(snapshot, dict) or any(
                key in snapshot and snapshot[key] != state[key] for key in ("character_id", "id")
            ):
                raise HTTPException(409, "人物状态历史归属异常，请检查后重试。")
            change = _state_fields(snapshot, world, chapters)
            if "variables" in snapshot:
                variables = _VARIABLES.validate_python(snapshot["variables"], strict=True)
                change["variables"] = _VARIABLES.dump_python(variables, mode="json", exclude_unset=True)
        except (ValueError, TypeError, RecursionError):
            raise HTTPException(409, "人物状态历史损坏，请检查后重试。") from None
        change["reason"] = version.reason
        yield ("character_domain", version.id, f"{name} · 状态记录", version.revision,
               {"recent_state_changes": [change]})


def _plot_condition(raw):
    expression = _json(raw, _CONDITION)
    pending = [expression]
    while pending:
        predicate = pending.pop()
        if predicate["op"] in ("all", "any"):
            pending.extend(predicate["items"])
        elif predicate["op"] == "not":
            pending.append(predicate["item"])
        elif predicate["field"] == "reference.target_id":
            predicate.pop("value", None)
        elif isinstance(predicate.get("value"), float) and not math.isfinite(predicate["value"]):
            raise HTTPException(409, "剧情条件包含无效数值，请检查后重试。")
    return expression


def _plot(session, novel_id):
    lines = session.execute(select(StoryPlotLine.__table__).where(
        StoryPlotLine.novel_id == novel_id,
    ).order_by(StoryPlotLine.position, StoryPlotLine.id).execution_options(yield_per=128))
    line_ids = set()
    for line in lines:
        line_ids.add(line.id)
        yield "plot_line", line.id, line.name, line.revision, {
            "kind": line.kind, "description": line.description, "position": line.position, "color": line.color,
        }
    memberships = defaultdict(list)
    for node_id, line_id in session.execute(select(
        StoryPlotNodePlotLine.node_id, StoryPlotNodePlotLine.plot_line_id,
    ).where(StoryPlotNodePlotLine.novel_id == novel_id).order_by(
        StoryPlotNodePlotLine.node_id, StoryPlotNodePlotLine.plot_line_id,
    )):
        if line_id in line_ids:
            memberships[node_id].append(line_id)
    nodes = session.execute(select(StoryPlotNode.__table__).where(
        StoryPlotNode.novel_id == novel_id,
    ).order_by(StoryPlotNode.created_at, StoryPlotNode.id).execution_options(yield_per=128))
    titles = {}
    for node in nodes:
        titles[node.id] = node.title
        yield "plot_node", node.id, node.title, node.revision, {
            "summary": node.summary, "kind": node.kind, "level": node.level, "status": node.status,
            "position": _json(node.position_json, PlotNodePosition), "plot_line_ids": memberships[node.id],
        }
    edges = session.execute(select(StoryPlotEdge.__table__).where(
        StoryPlotEdge.novel_id == novel_id,
    ).order_by(StoryPlotEdge.source, StoryPlotEdge.target, StoryPlotEdge.id).execution_options(yield_per=128))
    for edge in edges:
        if edge.source not in titles or edge.target not in titles:
            continue
        title = f"{titles[edge.source]} → {titles[edge.target]}"
        yield "plot_edge", edge.id, title, edge.revision, {
            "source": edge.source, "target": edge.target, "kind": edge.kind, "condition": edge.condition,
            "condition_expression": _plot_condition(edge.condition_json) if edge.condition_json else None,
        }


def report_materials(
    session: Session, novel_id: str, scope: str, target_id: str | None, capabilities: set[str],
) -> dict:
    if scope == "branch":
        return branch_report_materials(session, novel_id, target_id, capabilities)
    if not isinstance(scope, str) or scope not in _REQUIRED:
        raise HTTPException(422, "不支持的分析范围。")
    if not isinstance(capabilities, (set, frozenset)) or _REQUIRED[scope] not in capabilities:
        raise HTTPException(403, "当前 Agent 没有所选范围的读取权限。")
    if scope in _GLOBAL_TITLES:
        if target_id is not None:
            raise HTTPException(422, "此分析范围不能指定单独目标。")
    elif not isinstance(target_id, str) or not target_id.strip():
        raise HTTPException(422, "请选择分析目标。")
    _require_novel(session, novel_id)
    if scope == "character":
        records = _character(session, novel_id, target_id, capabilities)
    elif scope == "world":
        records = _world(session, novel_id, capabilities)
    elif scope == "plot":
        records = chain(_plot(session, novel_id), foreshadow_materials(session, novel_id, capabilities)
                        if "read_foreshadowing" in capabilities else ())
    else:
        records = _chapters(session, novel_id, scope, target_id)

    sources, materials = [], []
    for kind, identifier, title, revision, content in records:
        identity = {"type": kind, "id": identifier, "title": title}
        material = identity | {"content": content}
        if kind in ("entity", "character_domain"):
            filtered = filter_agent_context([material], capabilities)
            if not filtered:
                raise HTTPException(403, "当前 Agent 没有所选材料的读取权限。")
            material = filtered[0]
        sources.append(identity | {"revision": revision})
        materials.append(material)
    if not sources:
        raise HTTPException(422, "所选范围还没有可分析的材料。")
    return {"sources": sources, "materials": materials, "title": _GLOBAL_TITLES.get(scope, sources[0]["title"])}
