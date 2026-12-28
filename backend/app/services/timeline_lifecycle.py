from collections import defaultdict
from collections.abc import Iterator

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models import Entity, StoryEvent, StoryEventReference

_ROLES = {"出生人物": "birth", "死亡人物": "death", "参与人物": "participation", "移动人物": "participation"}


def lifecycle_conflicts(session: Session, novel_id: str, events: dict[str, StoryEvent]) -> Iterator[dict]:
    reference = StoryEventReference
    rows = session.execute(select(Entity.id, Entity.name, reference.event_id, reference.relation).join(
        reference, reference.target_id == Entity.id,
    ).where(
        Entity.novel_id == novel_id, Entity.kind == "角色", reference.novel_id == novel_id,
        reference.target_type == "entity", reference.relation.in_(_ROLES),
    ).order_by(Entity.id, reference.event_id))
    people: dict[tuple[str, str], dict[str, list[StoryEvent]]] = defaultdict(lambda: defaultdict(list))
    for identifier, name, event_id, role in rows:
        event = events.get(event_id)
        if event is not None:
            people[identifier, name][_ROLES[role]].append(event)
    for (_, name), roles in people.items():
        yield from _character_conflicts(name, roles)


def _issue(name: str, severity: str, code: str, message: str, events: list[StoryEvent], **values) -> dict:
    return {
        "severity": severity, "code": code, "message": f"人物“{name}”{message}",
        "event_ids": [event.id for event in events],
        "evidence": [f"{event.title} · 世界顺序 {event.world_time_order if event.world_time_order is not None else '未填写'}"
                     for event in events[:20]],
        "current_values": {"人物": name, **values},
    }


def _character_conflicts(name: str, roles: dict[str, list[StoryEvent]]) -> Iterator[dict]:
    bounds: dict[str, tuple[StoryEvent, int]] = {}
    for role, label in (("birth", "出生"), ("death", "死亡")):
        events = roles.get(role, [])
        if len(events) > 1:
            yield _issue(name, "warning", "ambiguous_character_" + role,
                         f"有 {len(events)} 个{label}事件，请确认后再校验这一生命边界。", events, 事件数=len(events))
        if len(events) == 1:
            order = events[0].world_time_order
            if order is not None:
                bounds[role] = events[0], order
        for event in events:
            if event.world_time_order is None:
                yield _issue(name, "warning", "character_life_time_missing",
                             f"的{label}事件缺少世界时间排序值。", [event]) | {"suggested_fields": ["world_time_order"]}
    birth, death = bounds.get("birth"), bounds.get("death")
    if birth is not None and death is not None:
        if birth[1] > death[1]:
            yield _issue(name, "error", "character_death_before_birth", "的死亡事件早于出生事件。", [birth[0], death[0]])
        elif birth[1] == death[1]:
            yield _issue(name, "warning", "character_life_same_order",
                         "的出生与死亡使用相同世界顺序值，请确认时间粒度。", [birth[0], death[0]])
    for participation in roles.get("participation", []):
        order = participation.world_time_order
        if order is None:
            if roles.get("birth") or roles.get("death"):
                yield _issue(name, "warning", "character_participation_time_missing",
                             "的参与事件缺少世界时间排序值，无法核对生命边界。", [participation]) | {
                                 "suggested_fields": ["world_time_order"],
                             }
            continue
        for role, (boundary, boundary_order) in bounds.items():
            before_birth = role == "birth" and order < boundary_order
            after_death = role == "death" and order > boundary_order
            if before_birth or after_death:
                label = "出生前" if before_birth else "死亡后"
                code = "character_event_before_birth" if before_birth else "character_event_after_death"
                yield _issue(name, "error", code, f"在{label}参与事件“{participation.title}”，请复核世界时间与人物关系。",
                             [boundary, participation])
            elif order == boundary_order:
                label = "出生" if role == "birth" else "死亡"
                yield _issue(name, "warning", "character_life_boundary_order",
                             f"的参与事件与{label}事件使用相同世界顺序值，请确认先后。", [boundary, participation])
