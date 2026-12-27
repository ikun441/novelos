"""Current character and plot statistics for one novel."""
import json
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.models import (
    Chapter, CharacterAppearance, CharacterRelationship, CharacterState, Entity, Foreshadowing,
    StoryPlotEdge, StoryPlotLine, StoryPlotNode, StoryPlotNodePlotLine, StoryPlotNodeReference,
)


def _character_arc(profile_json: str | None) -> str:
    try:
        profile = json.loads(profile_json) if profile_json else None
    except (TypeError, ValueError):
        return ""
    arc = profile.get("arc") if isinstance(profile, dict) else None
    return arc if isinstance(arc, str) else ""


def character_insights(session: Session, novel_id: str, chapter_words: dict[str, int]) -> list[dict]:
    characters = {}
    for row in session.execute(
        select(Entity.id, Entity.name, Entity.revision, Entity.character_profile_json,
               CharacterState.revision.label("state_revision"))
        .outerjoin(CharacterState, CharacterState.character_id == Entity.id)
        .where(Entity.novel_id == novel_id, Entity.kind == "角色")
        .order_by(Entity.created_at, Entity.id)
    ):
        characters[row.id] = {
            "id": row.id, "name": row.name, "revision": row.revision,
            "appearances": 0, "planned": 0, "chapter_ids": [], "covered_words": 0,
            "relationships": 0, "relationship_changes": 0,
            "state_changes": max(0, (row.state_revision or 0) - 1),
            "arc": _character_arc(row.character_profile_json),
        }

    for character_id, chapter_id, appearance_type, count in session.execute(
        select(CharacterAppearance.character_id, CharacterAppearance.chapter_id,
               CharacterAppearance.appearance_type, func.count())
        .join(Entity, Entity.id == CharacterAppearance.character_id)
        .outerjoin(Chapter, Chapter.id == CharacterAppearance.chapter_id)
        .where(Entity.novel_id == novel_id, Entity.kind == "角色",
               CharacterAppearance.chapter_id.is_(None) | (Chapter.novel_id == novel_id))
        .group_by(CharacterAppearance.character_id, CharacterAppearance.chapter_id,
                  CharacterAppearance.appearance_type, Chapter.position)
        .order_by(Chapter.position, CharacterAppearance.chapter_id)
    ):
        character = characters[character_id]
        if appearance_type == "planned":
            character["planned"] += count
        elif appearance_type == "actual":
            character["appearances"] += count
            if chapter_id is not None:
                character["chapter_ids"].append(chapter_id)
                character["covered_words"] += chapter_words.get(chapter_id, 0)

    for left, right, revision in session.execute(select(
        CharacterRelationship.left_character_id, CharacterRelationship.right_character_id,
        CharacterRelationship.revision,
    ).where(CharacterRelationship.novel_id == novel_id)):
        if left not in characters or right not in characters:
            continue
        for character_id in {left, right}:
            characters[character_id]["relationships"] += 1
            characters[character_id]["relationship_changes"] += max(0, revision - 1)
    return list(characters.values())


def _line_activity(stamps: list[str], today: date, zone: timezone) -> tuple[str | None, int | None]:
    latest = None
    last_activity = None
    for stamp in stamps:
        try:
            instant = datetime.fromisoformat(stamp)
            if instant.tzinfo is None:
                instant = instant.replace(tzinfo=timezone.utc)
            local = instant.astimezone(zone)
        except (TypeError, ValueError, OverflowError):
            continue
        if latest is None or local > latest:
            latest = local
            last_activity = stamp
    return last_activity, max(0, (today - latest.date()).days) if latest else None


def _plot_lines(session: Session, novel_id: str, nodes: dict, today: date, utc_offset: int) -> list[dict]:
    zone = timezone(timedelta(minutes=utc_offset))
    members = defaultdict(list)
    for line_id, node_id in session.execute(select(
        StoryPlotNodePlotLine.plot_line_id, StoryPlotNodePlotLine.node_id,
    ).where(StoryPlotNodePlotLine.novel_id == novel_id)):
        if node_id in nodes:
            members[line_id].append(nodes[node_id])

    lines = []
    for line in session.execute(
        select(StoryPlotLine.id, StoryPlotLine.name, StoryPlotLine.kind, StoryPlotLine.updated_at)
        .where(StoryPlotLine.novel_id == novel_id)
        .order_by(StoryPlotLine.position, StoryPlotLine.name, StoryPlotLine.id)
    ):
        linked = members[line.id]
        completed = sum(node.status == "已完成" for node in linked)
        last_activity, idle_days = _line_activity(
            [line.updated_at, *(node.updated_at for node in linked)], today, zone,
        )
        lines.append({
            "id": line.id, "name": line.name, "kind": line.kind,
            "node_count": len(linked), "completed": completed,
            "last_activity": last_activity, "idle_days": idle_days,
            "stalled": completed < len(linked) and idle_days is not None and idle_days >= 30,
        })
    return lines


def _foreshadowing(session: Session, novel_id: str) -> dict:
    latest_completed = select(func.max(Chapter.position)).where(
        Chapter.novel_id == novel_id, Chapter.status == "已完成",
    ).correlate(None).scalar_subquery()
    counts = {"open": 0, "partial": 0, "resolved": 0, "abandoned": 0, "overdue": 0}
    for status, count, overdue in session.execute(
        select(Foreshadowing.status, func.count(), func.count().filter(Chapter.position < latest_completed))
        .outerjoin(Chapter, (Chapter.id == Foreshadowing.planned_resolution_chapter_id)
                   & (Chapter.novel_id == novel_id))
        .where(Foreshadowing.novel_id == novel_id)
        .group_by(Foreshadowing.status)
    ):
        counts[status] = count
        if status in ("open", "partial"):
            counts["overdue"] += overdue
    return counts


def plot_insights(session: Session, novel_id: str, today: date, utc_offset: int) -> dict:
    nodes = {node.id: node for node in session.execute(
        select(StoryPlotNode.id, StoryPlotNode.title, StoryPlotNode.kind,
               StoryPlotNode.status, StoryPlotNode.updated_at)
        .where(StoryPlotNode.novel_id == novel_id)
        .order_by(StoryPlotNode.level, StoryPlotNode.updated_at, StoryPlotNode.id)
    )}
    turns = {
        node.id: {"id": node.id, "title": node.title, "chapter_ids": []}
        for node in nodes.values() if node.kind == "转折"
    }
    node_ids = select(StoryPlotNode.id).where(StoryPlotNode.novel_id == novel_id)
    for node_id, chapter_id in session.execute(
        select(StoryPlotNodeReference.node_id, Chapter.id)
        .join(Chapter, Chapter.id == StoryPlotNodeReference.target_id)
        .where(StoryPlotNodeReference.novel_id == novel_id,
               StoryPlotNodeReference.node_id.in_(node_ids.where(StoryPlotNode.kind == "转折")),
               StoryPlotNodeReference.target_type == "chapter", Chapter.novel_id == novel_id)
        .order_by(Chapter.position, Chapter.id)
    ):
        if node_id in turns:
            turns[node_id]["chapter_ids"].append(chapter_id)

    successors = func.count(StoryPlotEdge.target.distinct())
    branches = (
        select(successors.label("successors"))
        .where(StoryPlotEdge.novel_id == novel_id,
               StoryPlotEdge.source.in_(node_ids), StoryPlotEdge.target.in_(node_ids))
        .group_by(StoryPlotEdge.source)
        .having(successors >= 2)
        .subquery()
    )
    branch_points, branch_edges = session.execute(select(
        func.count(), func.coalesce(func.sum(branches.c.successors), 0),
    )).one()
    return {
        "node_count": len(nodes),
        "completed_nodes": sum(node.status == "已完成" for node in nodes.values()),
        "branch_points": branch_points, "branch_edges": branch_edges,
        "turns": list(turns.values()),
        "lines": _plot_lines(session, novel_id, nodes, today, utc_offset),
        "foreshadowing": _foreshadowing(session, novel_id),
    }
