"""Foreshadowing CRUD routes."""
from fastapi import APIRouter, Query
from fastapi.responses import Response

from backend.app.schemas.foreshadowing import ForeshadowingCreate, ForeshadowingRecord, ForeshadowingUpdate


def foreshadowing_router(unit_of_work_factory):
    router = APIRouter(tags=["Foreshadowing"])

    @router.get("/api/novels/{novel_id}/foreshadowing", response_model=list[ForeshadowingRecord])
    def list_foreshadowing(novel_id: str):
        with unit_of_work_factory() as work:
            return work.foreshadowing.list_for_novel(novel_id)

    @router.post("/api/novels/{novel_id}/foreshadowing", status_code=201, response_model=ForeshadowingRecord)
    def create_foreshadowing(novel_id: str, payload: ForeshadowingCreate):
        with unit_of_work_factory() as work:
            return work.foreshadowing.create(novel_id, payload)

    @router.put("/api/foreshadowing/{item_id}", response_model=ForeshadowingRecord)
    def update_foreshadowing(item_id: str, payload: ForeshadowingUpdate):
        with unit_of_work_factory() as work:
            return work.foreshadowing.update(item_id, payload)

    @router.delete("/api/foreshadowing/{item_id}", status_code=204)
    def delete_foreshadowing(item_id: str, revision: int = Query(ge=1)):
        with unit_of_work_factory() as work:
            work.foreshadowing.delete(item_id, revision)
        return Response(status_code=204)

    return router
