from typing import Literal

from fastapi import APIRouter, HTTPException, Query

from backend.app.schemas.decisions import DecisionCreate, DecisionStatus, DecisionSupersede, TargetType


def decisions_router(work_factory):
    router = APIRouter(prefix="/api/novels/{novel_id}/decisions", tags=["Decision log"])

    @router.get("")
    def list_decisions(
        novel_id: str, q: str = Query("", max_length=120), status: DecisionStatus | Literal[""] = "",
        target_type: TargetType | Literal[""] = "", target_id: str = Query("", max_length=120),
        limit: int = Query(30, ge=1, le=100), offset: int = Query(0, ge=0, le=2**53 - 1),
    ):
        if "\x00" in q or "\x00" in target_id or (target_id and (not target_type or not target_id.strip())):
            raise HTTPException(422, "请核对搜索词与关联对象类型。")
        with work_factory() as work:
            work.session.connection().exec_driver_sql("BEGIN")
            work.novels.get(novel_id)
            return work.decisions.list(novel_id, q.strip(), status, target_type, target_id.strip(), limit, offset)

    @router.get("/targets")
    def targets(novel_id: str):
        with work_factory() as work:
            work.session.connection().exec_driver_sql("BEGIN")
            work.novels.get(novel_id)
            return {"items": work.decisions.targets(novel_id)}

    @router.get("/{decision_id}")
    def detail(novel_id: str, decision_id: str):
        with work_factory() as work:
            work.session.connection().exec_driver_sql("BEGIN")
            return work.decisions.detail(novel_id, decision_id)

    @router.post("", status_code=201)
    def create(novel_id: str, payload: DecisionCreate):
        with work_factory() as work:
            return work.decisions.create(novel_id, payload)

    @router.post("/{decision_id}/supersede", status_code=201)
    def supersede(novel_id: str, decision_id: str, payload: DecisionSupersede):
        with work_factory() as work:
            return work.decisions.create(novel_id, payload, decision_id)

    return router
