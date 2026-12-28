from typing import NamedTuple

from sqlalchemy import select

from backend.app.core.unit_of_work import UnitOfWork
from backend.app.models import Chapter, Entity, StoryEvent, StoryPlotNode, StoryPlotLine, StoryTimeline


class Endpoint(NamedTuple):
    identifier: str
    revision: int


def resolve_targets(
    work: UnitOfWork, novel_id: str, names: dict[str, set[str]],
) -> dict[tuple[str, str], Endpoint | None]:
    queries = {
        "plot_line": select(StoryPlotLine.name, StoryPlotLine.id, StoryPlotLine.revision).where(StoryPlotLine.novel_id == novel_id),
        "entity": select(Entity.name, Entity.id, Entity.revision).where(Entity.novel_id == novel_id, Entity.kind == "角色"),
        "character": select(Entity.name, Entity.id, Entity.revision).where(
            Entity.novel_id == novel_id, Entity.kind == "角色", Entity.status != "已归档",
        ),
        "plot_node": select(StoryPlotNode.title, StoryPlotNode.id, StoryPlotNode.revision).where(
            StoryPlotNode.novel_id == novel_id,
        ),
        "story_event": select(StoryEvent.title, StoryEvent.id, StoryEvent.revision).where(StoryEvent.novel_id == novel_id),
        "timeline": select(StoryTimeline.name, StoryTimeline.id, StoryTimeline.revision).where(StoryTimeline.novel_id == novel_id),
        "chapter": select(Chapter.title, Chapter.id, Chapter.revision).where(Chapter.novel_id == novel_id),
    }
    matches: dict[tuple[str, str], Endpoint | None] = {}
    for target_type, requested in names.items():
        for name, identifier, revision in work.session.execute(queries[target_type]):
            normalized = name.strip().casefold()
            if normalized in requested:
                key = target_type, normalized
                matches[key] = None if key in matches else Endpoint(identifier, revision)
    return matches
