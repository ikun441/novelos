"""Transactional story event and timeline persistence."""
from collections import defaultdict
from datetime import datetime, timezone
from itertools import chain, pairwise

from fastapi import HTTPException
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from backend.app.models import Chapter, Entity, ForeshadowingLink, Novel, StoryEvent, StoryEventReference, StoryPlotLine, StoryTimeline, StoryTimelineEvent
from backend.app.repositories.mutations import affected_rows
from backend.app.repositories.writing import AuditRepository, record_values
from backend.app.schemas.timelines import StoryEventCreate, StoryEventReferenceInput, StoryEventUpdate, StoryTimelineCreate, StoryTimelineUpdate
from backend.app.services.timeline_lifecycle import lifecycle_conflicts
from backend.app.services.timeline_locations import location_conflicts


class StoryTimelineRepository:
    def __init__(self, session: Session, identifier, now, audit: AuditRepository):
        self.session = session
        self.identifier = identifier
        self.now = now
        self.audit = audit

    def _require_novel(self, novel_id: str) -> None:
        if self.session.get(Novel, novel_id) is None:
            raise HTTPException(404, "作品不存在，或已被删除。")

    def get_event(self, event_id: str) -> StoryEvent:
        event = self.session.get(StoryEvent, event_id)
        if event is None:
            raise HTTPException(404, "故事事件不存在，或已被删除。")
        self._require_novel(event.novel_id)
        return event

    def get_timeline(self, timeline_id: str) -> StoryTimeline:
        timeline = self.session.get(StoryTimeline, timeline_id)
        if timeline is None:
            raise HTTPException(404, "时间线不存在，或已被删除。")
        self._require_novel(timeline.novel_id)
        return timeline

    def _validate_references(self, novel_id: str, references: list[StoryEventReferenceInput]) -> None:
        for reference in references:
            record = (
                self.session.get(Entity, reference.target_id) if reference.target_type == "entity"
                else self.session.get(Chapter, reference.target_id)
            )
            if record is None or record.novel_id != novel_id:
                raise HTTPException(422, "事件关联目标不存在，或不属于当前作品。")

    def _replace_references(self, event: StoryEvent, references: list[StoryEventReferenceInput]) -> None:
        self._validate_references(event.novel_id, references)
        self.session.execute(delete(StoryEventReference).where(
            StoryEventReference.event_id == event.id,
            StoryEventReference.novel_id == event.novel_id,
        ))
        self._insert_references(event, references)

    def _insert_references(self, event: StoryEvent, references: list[StoryEventReferenceInput]) -> None:
        for reference in references:
            self.session.add(StoryEventReference(
                event_id=event.id, novel_id=event.novel_id,
                target_type=reference.target_type, target_id=reference.target_id,
                relation=reference.relation, evidence=reference.evidence,
            ))

    def event_view(self, event: StoryEvent) -> dict:
        result = record_values(event)
        rows = self.session.scalars(select(StoryEventReference).where(
            StoryEventReference.event_id == event.id,
            StoryEventReference.novel_id == event.novel_id,
        ).order_by(StoryEventReference.target_type, StoryEventReference.target_id))
        references = []
        for reference in rows:
            model: type[Entity | Chapter] = Entity if reference.target_type == "entity" else Chapter
            target = self.session.scalar(select(model).where(
                model.id == reference.target_id, model.novel_id == event.novel_id,
            ))
            if isinstance(target, Entity):
                target_name = target.name
            elif isinstance(target, Chapter):
                target_name = target.title
            else:
                target_name = reference.target_id
            references.append({
                "target_type": reference.target_type,
                "target_id": reference.target_id,
                "target_name": target_name,
                "relation": reference.relation,
                "evidence": reference.evidence,
            })
        result["references"] = references
        return result

    def list_events(self, novel_id: str) -> list[dict]:
        self._require_novel(novel_id)
        events = self.session.scalars(select(StoryEvent).where(
            StoryEvent.novel_id == novel_id
        ).order_by(StoryEvent.updated_at.desc(), StoryEvent.id.desc()))
        return [self.event_view(event) for event in events]

    def create_event(self, novel_id: str, payload: StoryEventCreate) -> StoryEvent:
        self._require_novel(novel_id)
        self._validate_references(novel_id, payload.references)
        stamp = self.now()
        event = StoryEvent(
            id=self.identifier("story-event"), novel_id=novel_id,
            title=payload.title, description=payload.description,
            world_time=payload.world_time, narrative_time=payload.narrative_time,
            author_time=payload.author_time, narrative_mode=payload.narrative_mode,
            world_time_order=payload.world_time_order, narrative_order=payload.narrative_order,
            revision=1, created_at=stamp, updated_at=stamp,
        )
        self.session.add(event)
        self.session.flush()
        self._replace_references(event, payload.references)
        self.audit.record("story_event.created", "story_event", event.id, {
            "novel_id": novel_id, "revision": event.revision,
            "reference_count": len(payload.references),
        })
        self.session.flush()
        return event

    def update_event(self, event_id: str, payload: StoryEventUpdate) -> StoryEvent:
        event = self.get_event(event_id)
        if event.revision != payload.revision:
            raise HTTPException(409, "故事事件已在其他窗口更新，请重新加载后再保存。")
        self._validate_references(event.novel_id, payload.references)
        values = {
            "title": payload.title,
            "description": payload.description,
            "world_time": payload.world_time,
            "narrative_time": payload.narrative_time,
        }
        for field in ("author_time", "narrative_mode", "world_time_order", "narrative_order"):
            if field in payload.model_fields_set:
                values[field] = getattr(payload, field)
        self._advance_event(event, payload.revision, values)
        self._replace_references(event, payload.references)
        self._record_update(event, len(payload.references))
        return event

    def append_chapter_references(self, novel_id: str, event_id: str, revision: int, chapters: list[str]) -> None:
        event = self.get_event(event_id)
        if event.novel_id != novel_id or event.revision != revision:
            raise HTTPException(409, "故事事件已变化，请重新核对章节分配。")
        existing = self.session.execute(select(
            StoryEventReference.target_type, StoryEventReference.target_id,
        ).where(StoryEventReference.event_id == event.id)).all()
        if (len(existing) + len(chapters) > 200 or len(set(chapters)) != len(chapters)
                or any(("chapter", chapter) in existing for chapter in chapters)):
            raise HTTPException(409, "故事事件已有该章节或关联将超过 200 项，请重新核对。")
        references = [StoryEventReferenceInput(target_type="chapter", target_id=chapter, relation="计划章节")
                      for chapter in chapters]
        self._validate_references(novel_id, references)
        self._advance_event(event, revision, {})
        self._insert_references(event, references)
        self._record_update(event, len(existing) + len(references))

    def _advance_event(self, event: StoryEvent, revision: int, values: dict) -> None:
        changed = self.session.execute(update(StoryEvent).where(
            StoryEvent.id == event.id, StoryEvent.novel_id == event.novel_id,
            StoryEvent.revision == revision,
        ).values(
            **values,
            revision=StoryEvent.revision + 1, updated_at=self.now(),
        ).execution_options(synchronize_session=False))
        if affected_rows(changed) != 1:
            raise HTTPException(409, "故事事件已在其他窗口更新，请重新加载后再保存。")

    def _record_update(self, event: StoryEvent, reference_count: int) -> None:
        self.session.flush()
        self.session.refresh(event)
        self.audit.record("story_event.updated", "story_event", event.id, {
            "novel_id": event.novel_id, "revision": event.revision,
            "reference_count": reference_count,
        })

    def delete_event(self, event_id: str, revision: int) -> None:
        event = self.get_event(event_id)
        if event.revision != revision:
            raise HTTPException(409, "故事事件已在其他窗口更新，请重新加载后再删除。")
        scoped_timeline = self.session.scalar(select(StoryTimeline.id).where(
            StoryTimeline.novel_id == event.novel_id,
            StoryTimeline.kind == "event",
            StoryTimeline.scope_id == event.id,
        ).limit(1))
        if scoped_timeline is not None:
            raise HTTPException(409, "该事件仍被时间线用作范围目标，请先修改或删除时间线后再删除。")
        foreshadowing_reference = self.session.scalar(select(ForeshadowingLink.foreshadowing_id).where(
            ForeshadowingLink.novel_id == event.novel_id,
            ForeshadowingLink.target_type == "story_event",
            ForeshadowingLink.target_id == event.id,
        ).limit(1))
        if foreshadowing_reference is not None:
            raise HTTPException(409, "该事件仍被伏笔引用，请先解除伏笔关联后再删除。")
        timeline_ids = list(self.session.scalars(select(StoryTimelineEvent.timeline_id).where(
            StoryTimelineEvent.event_id == event.id,
            StoryTimelineEvent.novel_id == event.novel_id,
        )))
        for timeline_id in timeline_ids:
            changed_timeline = self.session.execute(update(StoryTimeline).where(
                StoryTimeline.id == timeline_id, StoryTimeline.novel_id == event.novel_id,
            ).values(revision=StoryTimeline.revision + 1, updated_at=self.now()))
            if affected_rows(changed_timeline) == 1:
                self.session.execute(delete(StoryTimelineEvent).where(
                    StoryTimelineEvent.timeline_id == timeline_id,
                    StoryTimelineEvent.novel_id == event.novel_id,
                    StoryTimelineEvent.event_id == event.id,
                ))
                self.audit.record("story_timeline.event_removed", "story_timeline", timeline_id, {
                    "novel_id": event.novel_id, "event_id": event.id,
                })
        changed = self.session.execute(delete(StoryEvent).where(
            StoryEvent.id == event.id, StoryEvent.novel_id == event.novel_id,
            StoryEvent.revision == revision,
        ).execution_options(synchronize_session=False))
        if affected_rows(changed) != 1:
            raise HTTPException(409, "故事事件已在其他窗口更新，请重新加载后再删除。")
        self.audit.record("story_event.deleted", "story_event", event.id, {
            "novel_id": event.novel_id, "revision": revision,
        })

    def _validate_scope(self, novel_id: str, payload: StoryTimelineCreate) -> None:
        self._require_novel(novel_id)
        if payload.kind in ("global", "parallel"):
            if payload.scope_id is not None:
                raise HTTPException(422, "全局和并行时间线的 scope_id 必须为 null。")
            return
        if payload.scope_id is None:
            raise HTTPException(422, "该类时间线必须指定同作品范围目标。")
        if payload.kind == "event":
            event = self.session.get(StoryEvent, payload.scope_id)
            if event is None or event.novel_id != novel_id:
                raise HTTPException(422, "时间线范围事件不存在，或不属于当前作品。")
            return
        if payload.kind == "plotline":
            plot_line = self.session.get(StoryPlotLine, payload.scope_id)
            if plot_line is not None:
                if plot_line.novel_id != novel_id:
                    raise HTTPException(422, "剧情线时间线范围不存在，或不属于当前作品。")
                return
        target = self.session.get(Entity, payload.scope_id)
        if target is None or target.novel_id != novel_id:
            target_name = "剧情线" if payload.kind == "plotline" else "设定"
            raise HTTPException(422, f"时间线范围{target_name}不存在，或不属于当前作品。")
        if payload.kind == "character" and target.kind != "角色":
            raise HTTPException(422, "人物时间线必须关联人物条目。")
        if payload.kind == "location" and target.kind not in ("地理", "地点", "区域", "国家", "城市"):
            raise HTTPException(422, "地点时间线必须关联地点、区域、国家或城市条目。")

    def timeline_view(self, timeline: StoryTimeline) -> dict:
        result = record_values(timeline)
        memberships = self.session.scalars(select(StoryTimelineEvent).where(
            StoryTimelineEvent.timeline_id == timeline.id,
            StoryTimelineEvent.novel_id == timeline.novel_id,
        ).order_by(StoryTimelineEvent.position, StoryTimelineEvent.event_id))
        result["events"] = [
            self.event_view(event)
            for membership in memberships
            if (event := self.session.get(StoryEvent, membership.event_id)) is not None
        ]
        return result

    def list_timelines(self, novel_id: str) -> list[dict]:
        self._require_novel(novel_id)
        timelines = self.session.scalars(select(StoryTimeline).where(
            StoryTimeline.novel_id == novel_id
        ).order_by(StoryTimeline.kind, StoryTimeline.name, StoryTimeline.id))
        return [self.timeline_view(timeline) for timeline in timelines]

    def timeline_conflicts(self, novel_id: str) -> dict:
        self._require_novel(novel_id)
        events = list(self.session.scalars(select(StoryEvent).where(
            StoryEvent.novel_id == novel_id,
        ).order_by(StoryEvent.id)))
        timelines = list(self.session.scalars(select(StoryTimeline).where(
            StoryTimeline.novel_id == novel_id,
        ).order_by(StoryTimeline.id)))
        memberships = list(self.session.scalars(select(StoryTimelineEvent).where(
            StoryTimelineEvent.novel_id == novel_id,
        ).order_by(StoryTimelineEvent.timeline_id, StoryTimelineEvent.position, StoryTimelineEvent.event_id)))
        conflicts_by_severity: dict[str, list[dict]] = defaultdict(list)
        truncated = False

        def add(
            severity: str,
            code: str,
            message: str,
            event_ids=(),
            timeline_ids=(),
            evidence=(),
            chapter_ids=(),
            current_values=None,
            suggested_fields=(),
        ):
            nonlocal truncated
            if len(conflicts_by_severity[severity]) >= 2500:
                truncated = True
                return
            conflicts_by_severity[severity].append({
                "severity": severity, "code": code, "message": message,
                "event_ids": list(event_ids)[:20], "chapter_ids": list(chapter_ids)[:20],
                "timeline_ids": list(timeline_ids)[:20],
                "evidence": list(evidence),
                "current_values": {str(key): str(value) for key, value in (current_values or {}).items()},
                "suggested_fields": list(suggested_fields)[:20],
            })

        events_by_id = {event.id: event for event in events}
        chapters_by_id = {chapter.id: chapter for chapter in self.session.scalars(
            select(Chapter).where(Chapter.novel_id == novel_id)
        )}
        chapter_events: dict[str, dict[str, StoryEvent]] = defaultdict(dict)
        event_chapter_ids: dict[str, list[str]] = defaultdict(list)
        chapter_references = self.session.scalars(select(StoryEventReference).where(
            StoryEventReference.novel_id == novel_id,
            StoryEventReference.target_type == "chapter",
        ).order_by(StoryEventReference.target_id, StoryEventReference.event_id))
        for reference in chapter_references:
            chapter = chapters_by_id.get(reference.target_id)
            event = events_by_id.get(reference.event_id)
            if chapter is not None and event is not None:
                chapter_events[chapter.id][event.id] = event
                event_chapter_ids[event.id].append(chapter.id)

        timelines_by_event: dict[str, list[str]] = defaultdict(list)
        for membership in memberships:
            timelines_by_event[membership.event_id].append(membership.timeline_id)
        issues = chain(lifecycle_conflicts(self.session, novel_id, events_by_id), location_conflicts(self.session, novel_id, events_by_id))
        for issue in issues:
            targets = issue["event_ids"][:20]
            add(**issue, chapter_ids=dict.fromkeys(chapter for event in targets for chapter in event_chapter_ids[event]),
                timeline_ids=dict.fromkeys(timeline for event in targets for timeline in timelines_by_event[event]))

        for chapter_id, chapter_event_map in chapter_events.items():
            chapter = chapters_by_id[chapter_id]
            ordered_events = sorted(chapter_event_map.values(), key=lambda event: (event.narrative_order is None, event.narrative_order or 0, event.id))
            order_events: dict[int, list[str]] = defaultdict(list)
            for event in ordered_events:
                if event.narrative_order is not None:
                    order_events[event.narrative_order].append(event.id)
            for order, event_ids in order_events.items():
                if len(event_ids) > 1:
                    add(
                        "warning", "duplicate_chapter_narrative_order",
                        f"章节“{chapter.title}”中有 {len(event_ids)} 个事件使用叙事顺序值 {order}。",
                        event_ids, evidence=[str(order)], chapter_ids=[chapter_id],
                        current_values={"narrative_order": order},
                    )

        ordered_chapters = sorted(
            (chapter for chapter_id, chapter in chapters_by_id.items() if chapter_id in chapter_events),
            key=lambda chapter: (chapter.position, chapter.id),
        )
        highest_chapter_order: tuple[int, str, Chapter] | None = None
        for chapter in ordered_chapters:
            chapter_orders = [
                (event.narrative_order, event.id) for event in chapter_events[chapter.id].values()
                if event.narrative_order is not None
            ]
            if not chapter_orders:
                continue
            lowest_order, lowest_id = min(chapter_orders)
            highest_order, highest_id = max(chapter_orders)
            if highest_chapter_order is not None and lowest_order < highest_chapter_order[0]:
                previous_order, previous_id, previous_chapter = highest_chapter_order
                if previous_id != lowest_id:
                    add(
                        "warning", "chapter_narrative_order",
                        f"章节“{previous_chapter.title}”早于“{chapter.title}”，但关联事件的读者叙事顺序倒置。",
                        [previous_id, lowest_id],
                        evidence=[f"{previous_order} > {lowest_order}"],
                        chapter_ids=[previous_chapter.id, chapter.id],
                        current_values={"earlier_chapter_narrative_order": previous_order, "later_chapter_narrative_order": lowest_order},
                    )
            if highest_chapter_order is None or highest_order > highest_chapter_order[0]:
                highest_chapter_order = (highest_order, highest_id, chapter)

        members_by_timeline: dict[str, list[StoryTimelineEvent]] = defaultdict(list)
        for membership in memberships:
            members_by_timeline[membership.timeline_id].append(membership)
        for timeline in timelines:
            members = sorted(members_by_timeline[timeline.id], key=lambda item: (item.position, item.event_id))
            duplicate_orders: dict[int, list[str]] = defaultdict(list)
            duplicate_world_orders: dict[int, list[str]] = defaultdict(list)
            valid_events: list[StoryEvent] = []
            narrative_orders: list[tuple[int, str]] = []
            world_orders: list[tuple[int, str]] = []
            for member in members:
                event = events_by_id.get(member.event_id)
                if event is None:
                    add("error", "missing_event", f"时间线“{timeline.name}”包含不存在的事件。", timeline_ids=[timeline.id], evidence=[member.event_id])
                    continue
                valid_events.append(event)
                if event.narrative_order is not None:
                    duplicate_orders[event.narrative_order].append(event.id)
                    narrative_orders.append((event.narrative_order, event.id))
                if event.world_time_order is not None:
                    duplicate_world_orders[event.world_time_order].append(event.id)
                    world_orders.append((event.world_time_order, event.id))
            for order, event_ids in duplicate_orders.items():
                if len(event_ids) > 1:
                    add("warning", "duplicate_narrative_order", f"时间线“{timeline.name}”有 {len(event_ids)} 个事件使用叙事顺序 {order}。", event_ids, [timeline.id], [str(order)], current_values={"narrative_order": order})
            for order, event_ids in duplicate_world_orders.items():
                if len(event_ids) > 1:
                    add("info", "duplicate_world_time_order", f"时间线“{timeline.name}”有 {len(event_ids)} 个事件使用世界时间排序值 {order}，请确认这些事件是否同时发生。", event_ids, [timeline.id], [str(order)], current_values={"world_time_order": order})
            for previous_event, current_event in pairwise(valid_events):
                if previous_event.narrative_mode == "flashback" and current_event.narrative_mode == "linear":
                    add("info", "flashback_boundary", f"时间线“{timeline.name}”从闪回切回线性叙事，请确认切换点。", [previous_event.id, current_event.id], [timeline.id])
            for (previous_order, previous_id), (current_order, current_id) in pairwise(world_orders):
                if previous_order > current_order:
                    add(
                        "error", "world_time_order", f"时间线“{timeline.name}”的事件顺序与故事世界时间相反。",
                        [previous_id, current_id], [timeline.id],
                        [f"{previous_order} > {current_order}"],
                        current_values={"earlier_member_world_time_order": previous_order, "later_member_world_time_order": current_order},
                    )
            for (previous_order, previous_id), (current_order, current_id) in pairwise(narrative_orders):
                if previous_order > current_order:
                    add(
                        "warning", "narrative_order", f"时间线“{timeline.name}”的事件顺序与读者叙事顺序不一致。",
                        [previous_id, current_id], [timeline.id],
                        [f"{previous_order} > {current_order}"],
                        current_values={"earlier_member_narrative_order": previous_order, "later_member_narrative_order": current_order},
                    )
        for event in events:
            scoped_timeline_ids = timelines_by_event.get(event.id, [])
            scoped_chapter_ids = event_chapter_ids.get(event.id, [])
            if event.narrative_mode in ("flashback", "foreshadow", "jump") and not event.narrative_time.strip():
                add("warning", "missing_narrative_semantics", f"事件“{event.title}”标记为{event.narrative_mode}，但没有填写叙事时间说明。", [event.id], scoped_timeline_ids, chapter_ids=scoped_chapter_ids, suggested_fields=["narrative_time"])
            if event.world_time_order is None:
                suggested = ["world_time_order"]
                if not event.world_time.strip():
                    suggested.insert(0, "world_time")
                add("info", "missing_world_time_order", f"事件“{event.title}”缺少结构化故事世界顺序值，无法与同线事件进行顺序校验。", [event.id], scoped_timeline_ids, chapter_ids=scoped_chapter_ids, current_values={"world_time": event.world_time or "未填写"}, suggested_fields=suggested)
            if event.narrative_order is None:
                add("info", "missing_narrative_order", f"事件“{event.title}”缺少读者叙事顺序值，无法与其他事件或章节进行顺序校验。", [event.id], scoped_timeline_ids, chapter_ids=scoped_chapter_ids, current_values={"narrative_mode": event.narrative_mode}, suggested_fields=["narrative_order"])
            if not event.author_time.strip():
                add("info", "missing_author_time", f"事件“{event.title}”尚未记录作者创作时间。", [event.id], scoped_timeline_ids, chapter_ids=scoped_chapter_ids, suggested_fields=["author_time"])

        ranked = [item for severity in ("error", "warning", "info") for item in conflicts_by_severity[severity]]
        truncated = truncated or len(ranked) > 2500
        conflicts = ranked[:2500]
        summary = {"errors": 0, "warnings": 0, "infos": 0, "total": len(conflicts)}
        for conflict in conflicts:
            summary[{"error": "errors", "warning": "warnings", "info": "infos"}[conflict["severity"]]] += 1
        return {"novel_id": novel_id, "generated_at": datetime.now(timezone.utc).isoformat(), "conflicts": conflicts, "summary": summary, "truncated": truncated}

    def create_timeline(self, novel_id: str, payload: StoryTimelineCreate) -> StoryTimeline:
        self._validate_scope(novel_id, payload)
        stamp = self.now()
        timeline = StoryTimeline(
            id=self.identifier("story-timeline"), novel_id=novel_id,
            name=payload.name, kind=payload.kind, scope_id=payload.scope_id,
            description=payload.description, revision=1,
            created_at=stamp, updated_at=stamp,
        )
        self.session.add(timeline)
        self.session.flush()
        self.audit.record("story_timeline.created", "story_timeline", timeline.id, {
            "novel_id": novel_id, "kind": timeline.kind,
            "scope_id": timeline.scope_id, "revision": timeline.revision,
        })
        return timeline

    def update_timeline(self, timeline_id: str, payload: StoryTimelineUpdate) -> StoryTimeline:
        timeline = self.get_timeline(timeline_id)
        self._validate_scope(timeline.novel_id, payload)
        changed = self.session.execute(update(StoryTimeline).where(
            StoryTimeline.id == timeline.id, StoryTimeline.novel_id == timeline.novel_id,
            StoryTimeline.revision == payload.revision,
        ).values(
            name=payload.name, kind=payload.kind, scope_id=payload.scope_id,
            description=payload.description, revision=StoryTimeline.revision + 1,
            updated_at=self.now(),
        ).execution_options(synchronize_session=False))
        if affected_rows(changed) != 1:
            raise HTTPException(409, "时间线已在其他窗口更新，请重新加载后再保存。")
        self.session.flush()
        self.session.refresh(timeline)
        self.audit.record("story_timeline.updated", "story_timeline", timeline.id, {
            "novel_id": timeline.novel_id, "kind": timeline.kind,
            "scope_id": timeline.scope_id, "revision": timeline.revision,
        })
        return timeline

    def delete_timeline(self, timeline_id: str, revision: int) -> None:
        timeline = self.get_timeline(timeline_id)
        foreshadowing_reference = self.session.scalar(select(ForeshadowingLink.foreshadowing_id).where(
            ForeshadowingLink.novel_id == timeline.novel_id,
            ForeshadowingLink.target_type == "timeline",
            ForeshadowingLink.target_id == timeline.id,
        ).limit(1))
        if foreshadowing_reference is not None:
            raise HTTPException(409, "该时间线仍被伏笔引用，请先解除伏笔关联后再删除。")
        changed = self.session.execute(delete(StoryTimeline).where(
            StoryTimeline.id == timeline.id, StoryTimeline.novel_id == timeline.novel_id,
            StoryTimeline.revision == revision,
        ).execution_options(synchronize_session=False))
        if affected_rows(changed) != 1:
            raise HTTPException(409, "时间线已在其他窗口更新，请重新加载后再删除。")
        self.audit.record("story_timeline.deleted", "story_timeline", timeline.id, {
            "novel_id": timeline.novel_id, "revision": revision,
        })

    def set_timeline_events(self, timeline_id: str, revision: int, event_ids: list[str]) -> StoryTimeline:
        timeline = self.get_timeline(timeline_id)
        if timeline.revision != revision:
            raise HTTPException(409, "时间线已在其他窗口更新，请重新加载后再调整事件顺序。")
        self._require_novel(timeline.novel_id)
        if event_ids:
            found = set(self.session.scalars(select(StoryEvent.id).where(
                StoryEvent.novel_id == timeline.novel_id, StoryEvent.id.in_(event_ids),
            )))
            if found != set(event_ids):
                raise HTTPException(422, "时间线事件不存在，或不属于当前作品。")
        changed = self.session.execute(update(StoryTimeline).where(
            StoryTimeline.id == timeline.id, StoryTimeline.novel_id == timeline.novel_id,
            StoryTimeline.revision == revision,
        ).values(
            revision=StoryTimeline.revision + 1, updated_at=self.now(),
        ).execution_options(synchronize_session=False))
        if affected_rows(changed) != 1:
            raise HTTPException(409, "时间线已在其他窗口更新，请重新加载后再调整事件顺序。")
        self.session.execute(delete(StoryTimelineEvent).where(
            StoryTimelineEvent.timeline_id == timeline.id,
            StoryTimelineEvent.novel_id == timeline.novel_id,
        ))
        for position, event_id in enumerate(event_ids):
            self.session.add(StoryTimelineEvent(
                timeline_id=timeline.id, novel_id=timeline.novel_id,
                event_id=event_id, position=position,
            ))
        self.session.flush()
        self.session.refresh(timeline)
        self.audit.record("story_timeline.events_reordered", "story_timeline", timeline.id, {
            "novel_id": timeline.novel_id, "revision": timeline.revision,
            "event_count": len(event_ids),
        })
        return timeline
