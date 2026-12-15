"""Read bounded audit history. Mutations are recorded inside domain transactions."""
from fastapi import APIRouter, Query


def audit_router(unit_of_work_factory):
    router = APIRouter(prefix="/api/audit-events", tags=["Audit"])

    @router.get("")
    def list_events(limit: int = Query(default=50, ge=1, le=200), before: str | None = None):
        with unit_of_work_factory() as unit_of_work:
            return unit_of_work.audit.list(limit, before)

    return router
