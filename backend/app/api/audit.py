"""Read bounded audit history. Mutations are recorded inside domain transactions."""
import json
from fastapi import APIRouter, Query


def audit_router(database_factory):
    router = APIRouter(prefix="/api/audit-events", tags=["Audit"])

    @router.get("")
    def list_events(limit: int = Query(default=50, ge=1, le=200), before: str | None = None):
        with database_factory() as connection:
            query = "SELECT * FROM audit_events"
            params = []
            if before:
                query += " WHERE created_at<?"
                params.append(before)
            query += " ORDER BY created_at DESC LIMIT ?"
            params.append(limit)
            return [dict(row) | {"details": json.loads(row["details"])} for row in connection.execute(query, params)]

    return router
