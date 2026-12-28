from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import groupby, islice

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models import Entity, StoryEvent, StoryEventReference

_ACTORS = ("参与人物", "出生人物", "死亡人物", "移动人物")
_PLACES = ("发生地点", "出发地点", "到达地点")
_LOCATION_KINDS = ("地理", "地点", "区域", "国家", "城市")
Target = tuple[str, str]


@dataclass(frozen=True)
class Movement:
    event: StoryEvent
    origin: Target
    destination: Target


def _notice(code: str, message: str, events: list[StoryEvent], person: str = "", places=(), fields=()) -> dict:
    return {
        "severity": "warning", "code": code, "message": message,
        "event_ids": [event.id for event in events[:20]],
        "evidence": [f"{event.title} · 世界顺序 {event.world_time_order if event.world_time_order is not None else '未填写'}"
                     for event in events[:20]],
        "current_values": ({"人物": person} if person else {}) | ({"地点": "、".join(islice(places, 20))} if places else {}),
        "suggested_fields": list(fields),
    }


def location_conflicts(session: Session, novel_id: str, events: dict[str, StoryEvent]) -> Iterator[dict]:
    reference = StoryEventReference
    rows = session.execute(select(Entity.id, Entity.name, Entity.kind, reference.event_id, reference.relation).join(
        reference, reference.target_id == Entity.id,
    ).where(
        Entity.novel_id == novel_id, reference.novel_id == novel_id,
        reference.target_type == "entity", reference.relation.in_((*_ACTORS, *_PLACES)),
    ).order_by(reference.event_id, reference.relation, Entity.id))
    references: dict[str, dict[str, list[Target]]] = defaultdict(lambda: defaultdict(list))
    for identifier, name, kind, event_id, relation in rows:
        if event_id in events and ((relation in _ACTORS and kind == "角色") or (relation in _PLACES and kind in _LOCATION_KINDS)):
            references[event_id][relation].append((identifier, name))
    movements: dict[Target, list[Movement]] = defaultdict(list)
    unsequenced_people: set[Target] = set()
    observations: dict[Target, dict[int, list[tuple[StoryEvent, Target]]]] = defaultdict(lambda: defaultdict(list))
    for event_id, roles in references.items():
        event = events[event_id]
        actors, origins, destinations = [roles.get(role, []) for role in ("移动人物", "出发地点", "到达地点")]
        if actors or origins or destinations:
            if not actors:
                yield _notice("movement_actor_missing", f"事件“{event.title}”标记了移动地点，但没有显式关联移动人物。",
                              [event], fields=["references"])
            for endpoints, role, label in ((origins, "origin", "出发"), (destinations, "destination", "到达")):
                if len(endpoints) != 1:
                    code = "movement_" + role + ("_missing" if not endpoints else "_ambiguous")
                    reason = "缺少" if not endpoints else "包含多个"
                    yield _notice(code, f"移动事件“{event.title}”{reason}{label}地点，请核对显式关联。",
                                  [event], places=[name for _, name in endpoints], fields=["references"])
            if event.world_time_order is None:
                yield _notice("movement_time_missing", f"移动事件“{event.title}”缺少世界时间排序，无法核对移动顺序。",
                              [event], fields=["world_time_order"])
            if actors and len(origins) == len(destinations) == 1 and event.world_time_order is not None:
                for person in actors:
                    movements[person].append(Movement(event, origins[0], destinations[0]))
            else:
                unsequenced_people.update(actors)
        places = roles.get("发生地点", [])
        participants = [person for role in _ACTORS if role != "移动人物" for person in roles.get(role, [])]
        if len(places) > 1 and participants:
            yield _notice("character_event_locations_ambiguous", f"事件“{event.title}”关联多个发生地点，不能确定每名人物所在的位置。",
                          [event], places=[name for _, name in places], fields=["references"])
        elif len(places) == 1 and event.world_time_order is not None:
            for person in participants:
                observations[person][event.world_time_order].append((event, places[0]))
    for person, moves in movements.items():
        yield from _movement_conflicts(person[1], moves, person not in unsequenced_people)
    for (_, name), ordered in observations.items():
        for order, observations_at_order in sorted(ordered.items()):
            distinct = dict(place for _, place in observations_at_order)
            if len(distinct) > 1:
                yield _notice("character_location_same_order", f"人物“{name}”在世界顺序 {order} 的不同事件中关联不同地点，请核对时间粒度、地点包含关系或平行叙事。",
                              [event for event, _ in observations_at_order], name, distinct.values())


def _movement_conflicts(name: str, movements: list[Movement], check_gaps: bool = True) -> Iterator[dict]:
    ordered = sorted(movements, key=lambda move: (move.event.world_time_order or 0, move.event.id))
    previous: Movement | None = None
    for order, group in groupby(ordered, key=lambda move: move.event.world_time_order):
        records = list(group)
        if len(records) > 1:
            yield _notice("character_movement_same_order", f"人物“{name}”有多个移动事件使用世界顺序 {order}，请明确先后后再校验衔接。",
                          [move.event for move in records], name)
            previous = None
            continue
        current = records[0]
        if check_gaps and previous is not None and previous.destination[0] != current.origin[0]:
            yield _notice("character_movement_gap", f"人物“{name}”上次到达与下次出发地点不同，请核对是否漏记移动、地点层级或分支；不据此判定无法到达。",
                          [previous.event, current.event], name, [previous.destination[1], current.origin[1]])
        previous = current
