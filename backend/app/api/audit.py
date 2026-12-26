"""Read bounded audit history. Mutations are recorded inside domain transactions."""
from fastapi import APIRouter, HTTPException, Query


def audit_router(unit_of_work_factory):
    router = APIRouter(prefix="/api/audit-events", tags=["Audit"])

    @router.get("")
    def list_events(
        limit: int = Query(default=50, ge=1, le=200),
        before: str | None = None,
        novel_id: str | None = Query(default=None, min_length=1, max_length=120),
        before_id: str | None = Query(default=None, min_length=1, max_length=120),
    ):
        if before_id is not None and not before:
            raise HTTPException(422, "事件游标缺少时间。")
        with unit_of_work_factory() as unit_of_work:
            return unit_of_work.audit.list(limit, before, novel_id=novel_id, before_id=before_id)

    return router
