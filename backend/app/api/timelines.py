"""Story event and multi-timeline CRUD routes."""
from fastapi import APIRouter, Query
from fastapi.responses import Response

from backend.app.schemas.timelines import (
    StoryEventCreate, StoryEventRecord, StoryEventUpdate,
    StoryTimelineCreate, StoryTimelineEventOrder, StoryTimelineRecord,
    StoryTimelineUpdate,
    TimelineConflictReport,
)


def timelines_router(unit_of_work_factory):
    router = APIRouter(tags=["Story events and timelines"])

    @router.get("/api/novels/{novel_id}/story-events", response_model=list[StoryEventRecord])
    def list_story_events(novel_id: str):
        with unit_of_work_factory() as work:
            return work.timelines.list_events(novel_id)

    @router.post("/api/novels/{novel_id}/story-events", status_code=201, response_model=StoryEventRecord)
    def create_story_event(novel_id: str, payload: StoryEventCreate):
        with unit_of_work_factory() as work:
            event = work.timelines.create_event(novel_id, payload)
            return work.timelines.event_view(event)

    @router.get("/api/story-events/{event_id}", response_model=StoryEventRecord)
    def get_story_event(event_id: str):
        with unit_of_work_factory() as work:
            return work.timelines.event_view(work.timelines.get_event(event_id))

    @router.put("/api/story-events/{event_id}", response_model=StoryEventRecord)
    def update_story_event(event_id: str, payload: StoryEventUpdate):
        with unit_of_work_factory() as work:
            event = work.timelines.update_event(event_id, payload)
            return work.timelines.event_view(event)

    @router.delete("/api/story-events/{event_id}", status_code=204)
    def delete_story_event(event_id: str, revision: int = Query(ge=1)):
        with unit_of_work_factory() as work:
            work.timelines.delete_event(event_id, revision)
        return Response(status_code=204)

    @router.get("/api/novels/{novel_id}/timelines", response_model=list[StoryTimelineRecord])
    def list_timelines(novel_id: str):
        with unit_of_work_factory() as work:
            return work.timelines.list_timelines(novel_id)

    @router.get("/api/novels/{novel_id}/timeline-conflicts", response_model=TimelineConflictReport)
    def timeline_conflicts(novel_id: str):
        with unit_of_work_factory() as work:
            return work.timelines.timeline_conflicts(novel_id)

    @router.post("/api/novels/{novel_id}/timelines", status_code=201, response_model=StoryTimelineRecord)
    def create_timeline(novel_id: str, payload: StoryTimelineCreate):
        with unit_of_work_factory() as work:
            timeline = work.timelines.create_timeline(novel_id, payload)
            return work.timelines.timeline_view(timeline)

    @router.get("/api/timelines/{timeline_id}", response_model=StoryTimelineRecord)
    def get_timeline(timeline_id: str):
        with unit_of_work_factory() as work:
            return work.timelines.timeline_view(work.timelines.get_timeline(timeline_id))

    @router.put("/api/timelines/{timeline_id}", response_model=StoryTimelineRecord)
    def update_timeline(timeline_id: str, payload: StoryTimelineUpdate):
        with unit_of_work_factory() as work:
            timeline = work.timelines.update_timeline(timeline_id, payload)
            return work.timelines.timeline_view(timeline)

    @router.delete("/api/timelines/{timeline_id}", status_code=204)
    def delete_timeline(timeline_id: str, revision: int = Query(ge=1)):
        with unit_of_work_factory() as work:
            work.timelines.delete_timeline(timeline_id, revision)
        return Response(status_code=204)

    @router.put("/api/timelines/{timeline_id}/events", response_model=StoryTimelineRecord)
    def set_timeline_events(timeline_id: str, payload: StoryTimelineEventOrder):
        with unit_of_work_factory() as work:
            timeline = work.timelines.set_timeline_events(
                timeline_id, payload.revision, payload.event_ids
            )
            return work.timelines.timeline_view(timeline)

    return router
