import hmac
import json
import re
from collections import Counter
from dataclasses import dataclass
from secrets import token_bytes

from sqlalchemy import case, func, select

from backend.app.core.unit_of_work import UnitOfWork
from backend.app.models import AuditEvent, Entity, StoryEvent, StoryPlotLine, StoryPlotNode, StoryTimeline
from backend.app.schemas.blueprints import BlueprintAdoptionItem, BlueprintAdoptionPreview
from backend.app.schemas.timelines import StoryEventCreate, StoryEventReferenceInput, StoryTimelineCreate
from backend.app.services.blueprint_time_fields import (
    ENTITY_RELATIONS, EVENT_KIND, EVENT_REFS, LINE_TYPES, NARRATIVE_MODES, TIMELINE_KINDS,
)

TIMELINE_KEY = re.compile(r"(?:event|timeline)-[0-9a-f]{64}")
_PREVIEW_SECRET = token_bytes(32)
_LOCATIONS = ("地理", "地点", "区域", "国家", "城市")
Target = tuple[str, str]
Endpoint = tuple[str, int]


@dataclass(frozen=True)
class TimelineAdoption:
    payload: StoryEventCreate | StoryTimelineCreate
    event_ids: tuple[str, ...] = ()

    def create(self, work: UnitOfWork, novel_id: str) -> str:
        if isinstance(self.payload, StoryEventCreate):
            return work.timelines.create_event(novel_id, self.payload).id
        timeline = work.timelines.create_timeline(novel_id, self.payload)
        work.timelines.set_timeline_events(timeline.id, timeline.revision, list(self.event_ids))
        return timeline.id


def _targets(item: BlueprintAdoptionItem) -> list[Target]:
    fields = item.fields
    if item.kind == EVENT_KIND:
        return [(label, name) for label in EVENT_REFS if label in fields for name in fields[label].split("、")]
    scope = [(fields["类型"], fields["范围"])] if "范围" in fields else []
    return scope + [("事件", name) for name in fields["事件"].split("、")]


def _matches(work: UnitOfWork, novel_id: str, wanted: set[Target]) -> dict[Target, Endpoint | None]:
    matches: dict[Target, Endpoint | None] = {}
    labels = {label for label, _ in wanted}

    def add(label: str, name: str, identifier: str, revision: int) -> None:
        target = label, name.strip().casefold()
        if target in wanted:
            matches[target] = None if target in matches else (identifier, revision)

    if labels.intersection(("人物", "地点")):
        rows = work.session.execute(select(Entity.kind, Entity.name, Entity.id, Entity.revision).where(
            Entity.novel_id == novel_id, Entity.kind.in_(("角色", *_LOCATIONS)),
        ))
        for kind, name, identifier, revision in rows:
            add("人物" if kind == "角色" else "地点", name, identifier, revision)
    for label, model, column in (
        ("事件", StoryEvent, StoryEvent.title), ("时间线", StoryTimeline, StoryTimeline.name),
        ("剧情线", StoryPlotLine, StoryPlotLine.name), ("剧情节点", StoryPlotNode, StoryPlotNode.title),
    ):
        if label in labels:
            for name, identifier, revision in work.session.execute(select(column, model.id, model.revision).where(
                model.novel_id == novel_id,
            )):
                add(label, name, identifier, revision)
    return matches


def _name_changes(work: UnitOfWork, novel_id: str) -> dict[str, int]:
    details = case((func.json_valid(AuditEvent.details), AuditEvent.details), else_="{}")
    rows = work.session.execute(select(AuditEvent.target_type, func.count()).where(
        AuditEvent.action.in_(("story_event.updated", "story_event.deleted", "story_timeline.updated", "story_timeline.deleted")),
        func.json_extract(details, "$.novel_id") == novel_id,
    ).group_by(AuditEvent.target_type))
    return {target: count for target, count in rows}


def _preview_key(
    preview: BlueprintAdoptionPreview, item: BlueprintAdoptionItem, endpoints: list[Endpoint], changes: int,
) -> str:
    binding = json.dumps([
        preview.novel_id, preview.blueprint_id, preview.revision, preview.published_revision,
        item.key, item.kind, item.name, item.fields, endpoints, changes, item.blocked is not None,
    ], sort_keys=True).encode()
    prefix = "event-" if item.kind == EVENT_KIND else "timeline-"
    return prefix + hmac.digest(_PREVIEW_SECRET, binding, "sha256").hex()


def _record(item: BlueprintAdoptionItem, targets: list[Target], endpoints: list[Endpoint]) -> TimelineAdoption:
    fields = item.fields
    if item.kind == EVENT_KIND:
        references = [StoryEventReferenceInput(
            target_type="entity", target_id=identifier, relation=ENTITY_RELATIONS[label],
        ) for (label, _), (identifier, _) in zip(targets, endpoints, strict=True)]
        return TimelineAdoption(StoryEventCreate.model_validate({
            "title": item.name, "description": fields["说明"], "world_time": fields["世界时间"],
            "world_time_order": int(fields["顺序"]), "narrative_time": fields.get("叙事时间", ""),
            "narrative_order": int(fields["叙事顺序"]) if "叙事顺序" in fields else None,
            "author_time": fields.get("作者时间", ""), "narrative_mode": NARRATIVE_MODES[fields["叙事模式"]],
            "references": references,
        }))
    identifiers = [identifier for identifier, _ in endpoints]
    scope = identifiers.pop(0) if "范围" in fields else None
    return TimelineAdoption(StoryTimelineCreate.model_validate({
        "name": item.name, "kind": LINE_TYPES[fields["类型"]], "scope_id": scope, "description": fields.get("说明", ""),
    }), tuple(identifiers))


def plan_timelines(work: UnitOfWork, preview: BlueprintAdoptionPreview) -> dict[str, TimelineAdoption]:
    items = [item for item in preview.items if item.kind in TIMELINE_KINDS]
    if not items:
        return {}
    targets = {item.key: _targets(item) for item in items}
    identities = [("事件" if item.kind == EVENT_KIND else "时间线", item.name.casefold()) for item in items]
    counts = Counter(identities)
    wanted = set(counts) | {(label, name.casefold()) for group in targets.values() for label, name in group}
    matches = _matches(work, preview.novel_id, wanted)
    changes = _name_changes(work, preview.novel_id)
    records = {}
    for item, identity in zip(items, identities, strict=True):
        group = targets[item.key]
        endpoints = []
        if identity in matches:
            item.blocked = f"本书已有同名{item.kind}，不能覆盖。"
        elif counts[identity] > 1:
            item.blocked = f"正式蓝图中有同名{item.kind}，请去重后重新发布。"
        else:
            for label, name in group:
                target = label, name.casefold()
                endpoint = matches.get(target)
                if endpoint is None:
                    if label == "剧情节点":
                        issue = "有同名" if target in matches else "缺少"
                        item.blocked = f"本书{issue}剧情节点「{name}」。"
                    elif target in matches:
                        item.blocked = f"本书有同名{label}「{name}」，请先区分重名，再刷新预览。"
                    else:
                        item.blocked = f"本书缺少{label}「{name}」，请先确认建档，再刷新预览。"
                    break
                endpoints.append(endpoint)
            if "剧情节点" in item.fields:
                item.blocked = (item.blocked or "") + (
                    "事件不能直接引用剧情节点。请移除「剧情节点」字段并重新发布，刷新预览后确认事件，再从剧情节点侧关联。"
                )
        record = None
        if not item.blocked:
            try:
                record = _record(item, group, endpoints)
            except ValueError:
                item.blocked = f"{item.kind}不符合建档要求，请检查字段与关联目标。"
        domain = "story_event" if item.kind == EVENT_KIND else "story_timeline"
        item.key = _preview_key(preview, item, endpoints, changes.get(domain, 0))
        if record is not None:
            records[item.key] = record
    return records
