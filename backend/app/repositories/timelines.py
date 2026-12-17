"""Transactional story event and timeline persistence."""
from fastapi import HTTPException
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from backend.app.models import Chapter, Entity, ForeshadowingLink, Novel, StoryEvent, StoryEventReference, StoryTimeline, StoryTimelineEvent
from backend.app.repositories.writing import AuditRepository, record_values
from backend.app.schemas.timelines import StoryEventCreate, StoryEventUpdate, StoryTimelineCreate, StoryTimelineUpdate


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

    def _validate_references(self, novel_id: str, references) -> None:
        for reference in references:
            model = Entity if reference.target_type == "entity" else Chapter
            record = self.session.get(model, reference.target_id)
            if record is None or record.novel_id != novel_id:
                raise HTTPException(422, "事件关联目标不存在，或不属于当前作品。")

    def _replace_references(self, event: StoryEvent, references) -> None:
        self._validate_references(event.novel_id, references)
        self.session.execute(delete(StoryEventReference).where(
            StoryEventReference.event_id == event.id,
            StoryEventReference.novel_id == event.novel_id,
        ))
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
            model = Entity if reference.target_type == "entity" else Chapter
            target = self.session.scalar(select(model).where(
                model.id == reference.target_id, model.novel_id == event.novel_id,
            ))
            target_name = (target.name if isinstance(target, Entity) else target.title) if target else reference.target_id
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
        changed = self.session.execute(update(StoryEvent).where(
            StoryEvent.id == event.id, StoryEvent.novel_id == event.novel_id,
            StoryEvent.revision == payload.revision,
        ).values(
            title=payload.title, description=payload.description,
            world_time=payload.world_time, narrative_time=payload.narrative_time,
            revision=StoryEvent.revision + 1, updated_at=self.now(),
        ).execution_options(synchronize_session=False))
        if changed.rowcount != 1:
            raise HTTPException(409, "故事事件已在其他窗口更新，请重新加载后再保存。")
        self._replace_references(event, payload.references)
        self.session.flush()
        self.session.refresh(event)
        self.audit.record("story_event.updated", "story_event", event.id, {
            "novel_id": event.novel_id, "revision": event.revision,
            "reference_count": len(payload.references),
        })
        return event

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
            if changed_timeline.rowcount == 1:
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
        if changed.rowcount != 1:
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
            target = self.session.get(StoryEvent, payload.scope_id)
        else:
            target = self.session.get(Entity, payload.scope_id)
        if target is None or target.novel_id != novel_id:
            target_name = "事件" if payload.kind == "event" else "设定"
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
        if changed.rowcount != 1:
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
        if changed.rowcount != 1:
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
        if changed.rowcount != 1:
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
