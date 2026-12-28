"""Read-only foreshadowing records and explicitly authorized chapter evidence."""
from itertools import chain

from sqlalchemy import select, union
from sqlalchemy.orm import Session

from backend.app.models import Chapter, Foreshadowing, ForeshadowingLink, StoryPlotLine, StoryPlotNode, StoryPlotNodeReference


_CHAPTER_FIELDS = ("setup_chapter_id", "planned_resolution_chapter_id", "actual_resolution_chapter_id")
_FIELDS = ("description", "surface_meaning", "true_meaning", "status", "importance", "notes")


def _chapters(session: Session, novel_id: str):
    targets = union(*(select(getattr(Foreshadowing, field)).where(Foreshadowing.novel_id == novel_id)
                      for field in _CHAPTER_FIELDS))
    return {row.id: row for row in session.execute(select(
        Chapter.id, Chapter.title, Chapter.revision, Chapter.position, Chapter.status, Chapter.content,
    ).where(Chapter.novel_id == novel_id, Chapter.id.in_(targets)).order_by(Chapter.position, Chapter.id))}


def _plot_nodes(session: Session, novel_id: str):
    references = StoryPlotNodeReference
    linked: dict[str, list[str]] = {}
    for target_id, node_id in session.execute(select(references.target_id, StoryPlotNode.id).join(
        StoryPlotNode, StoryPlotNode.id == references.node_id,
    ).where(
        references.novel_id == novel_id, StoryPlotNode.novel_id == novel_id,
        references.target_type == "foreshadowing",
    ).order_by(references.target_id, StoryPlotNode.id)):
        linked.setdefault(target_id, []).append(node_id)
    for target_id, node_id in session.execute(select(ForeshadowingLink.foreshadowing_id, StoryPlotNode.id).join(
        StoryPlotNode, StoryPlotNode.id == ForeshadowingLink.target_id,
    ).where(
        ForeshadowingLink.novel_id == novel_id, StoryPlotNode.novel_id == novel_id,
        ForeshadowingLink.target_type == "plot_node",
    )):
        linked.setdefault(target_id, []).append(node_id)
    return {key: sorted(set(values)) for key, values in linked.items()}


def _plot_lines(session: Session, novel_id: str):
    linked: dict[str, list[str]] = {}
    for target_id, line_id in session.execute(select(ForeshadowingLink.foreshadowing_id, StoryPlotLine.id).join(
        StoryPlotLine, StoryPlotLine.id == ForeshadowingLink.target_id,
    ).where(
        ForeshadowingLink.novel_id == novel_id, StoryPlotLine.novel_id == novel_id,
        ForeshadowingLink.target_type == "plot_line",
    ).order_by(ForeshadowingLink.foreshadowing_id, StoryPlotLine.id)):
        linked.setdefault(target_id, []).append(line_id)
    return linked


def foreshadow_materials(session: Session, novel_id: str, capabilities: set[str]):
    rows = iter(session.execute(select(Foreshadowing.__table__).where(
        Foreshadowing.novel_id == novel_id,
    ).order_by(Foreshadowing.created_at, Foreshadowing.id).execution_options(yield_per=128)))
    first = next(rows, None)
    if first is None:
        return
    chapters = _chapters(session, novel_id) if "read_chapters" in capabilities else {}
    latest = session.execute(select(Chapter.id, Chapter.title, Chapter.revision, Chapter.position, Chapter.status).where(
        Chapter.novel_id == novel_id, Chapter.status == "已完成",
    ).order_by(Chapter.position.desc(), Chapter.id).limit(1)).first() if chapters else None
    nodes = _plot_nodes(session, novel_id) if "read_story_graph" in capabilities else {}
    lines = _plot_lines(session, novel_id) if "read_story_graph" in capabilities else {}
    for record in chain((first,), rows):
        content = {field: getattr(record, field) for field in _FIELDS}
        if "read_story_graph" in capabilities:
            content["plot_node_ids"] = nodes.get(record.id, [])
            content["plot_line_ids"] = lines.get(record.id, [])
        content["chapter_evidence_authorized"] = "read_chapters" in capabilities
        for field in _CHAPTER_FIELDS:
            chapter = chapters.get(getattr(record, field))
            if chapter is not None:
                content[field] = chapter.id
                content[field.removesuffix("_id")] = {key: getattr(chapter, key) for key in ("title", "revision", "position", "status")}
        if record.setup_chapter_id in chapters:
            content["setup_paragraph"] = record.setup_paragraph
        planned = chapters.get(record.planned_resolution_chapter_id)
        if planned is not None:
            content["latest_completed_chapter_id"] = latest.id if latest is not None else None
            content["latest_completed_position"] = latest.position if latest is not None else None
            content["is_overdue"] = record.status in ("open", "partial") and latest is not None and latest.position > planned.position
        yield "foreshadowing", record.id, record.title, record.revision, content
    for chapter in chapters.values():
        yield "chapter", chapter.id, chapter.title, chapter.revision, chapter.content
    if latest is not None and latest.id not in chapters:
        yield "chapter", latest.id, latest.title, latest.revision, {
            "progress_only": True, "position": latest.position, "status": latest.status,
        }
