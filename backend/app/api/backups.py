"""Project backup download and restore endpoints."""
import json
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response

from backend.app.services.backups import MAX_BACKUP_BYTES, build_backup, parse_backup_document, restore_backup


def backups_router(database_factory):
    router = APIRouter(tags=["Backups"])

    @router.get("/api/novels/{novel_id}/backup")
    def download_project_backup(novel_id: str):
        with database_factory() as connection:
            connection.execute("BEGIN")
            document = build_backup(connection, novel_id)
        content = json.dumps(document, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(content) > MAX_BACKUP_BYTES:
            raise HTTPException(413, "备份超过 10 MB 限制。")
        filename = quote(f"novel-backup-{novel_id}.json", safe="")
        return Response(
            content=content,
            media_type="application/json",
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
        )

    @router.post("/api/backups/restore", status_code=201)
    async def restore_project_backup(request: Request):
        content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if content_type != "application/json":
            raise HTTPException(415, "请求必须使用 application/json。")
        chunks = []
        size = 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > MAX_BACKUP_BYTES:
                raise HTTPException(413, "备份包不能超过 10 MB。")
            chunks.append(chunk)
        document = parse_backup_document(b"".join(chunks))
        with database_factory() as connection:
            return restore_backup(connection, document)

    return router
