from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Query

from backend.app.repositories.insights import novel_insights


def insights_router(work_factory):
    router = APIRouter(prefix="/api/novels/{novel_id}/insights", tags=["Writing insights"])

    @router.get("")
    def read_insights(novel_id: str, days: int = 30, utc_offset: int = Query(default=480, ge=-720, le=840)):
        if days not in (7, 30, 90):
            raise HTTPException(422, "统计范围仅支持 7、30 或 90 天。")
        with work_factory() as work:
            work.session.connection().exec_driver_sql("BEGIN")
            return novel_insights(work, novel_id, days, utc_offset, datetime.now(timezone.utc))

    return router
