"""Project backup download and restore endpoints."""
import json
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response

from backend.app.services.backup_agents import agent_counts
from backend.app.services.backups import (
    MAX_BACKUP_BYTES,
    _validated_package,
    build_archive,
    build_backup,
    parse_import_document,
    restore_backup,
)


def backups_router(database_factory):
    router = APIRouter(tags=["Backups"])

    @router.get("/api/novels/{novel_id}/backup")
    def download_project_backup(
        novel_id: str, format: Literal["json", "zip"] = Query(default="json"),
        include_agents: Literal["true", "false"] = Query(default="true"),
    ):
        with database_factory() as connection:
            connection.execute("BEGIN")
            document = build_backup(connection, novel_id, include_agents=include_agents == "true")
        if format == "zip":
            content = build_archive(document)
            filename = quote(f"novel-backup-{novel_id}.novelos.zip", safe="")
            return Response(
                content=content,
                media_type="application/zip",
                headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
            )
        content = json.dumps(document, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(content) > MAX_BACKUP_BYTES:
            raise HTTPException(413, "备份超过 10 MB 限制。")
        filename = quote(f"novel-backup-{novel_id}.json", safe="")
        return Response(
            content=content,
            media_type="application/json",
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
        )

    @router.post("/api/backups/preview")
    async def preview_project_backup(request: Request):
        content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        raw_body = await request.body()
        document = parse_import_document(raw_body, content_type)
        package, _, _, _ = _validated_package(document)
        with database_factory() as connection:
            same_title_count = connection.execute(
                "SELECT COUNT(*) FROM novels WHERE title=? COLLATE NOCASE",
                (package.novel.title,),
            ).fetchone()[0]
            matches = connection.execute(
                "SELECT id,title FROM novels WHERE title=? COLLATE NOCASE ORDER BY id LIMIT 10",
                (package.novel.title,),
            ).fetchall()
        return {
            "title": package.novel.title,
            "version": package.version,
            "chapters": len(package.chapters),
            "volumes": len(package.volumes),
            "research_documents": len(package.research_documents),
            "research_citations": len(package.research_citations),
            "story_branches": len(package.story_branches),
            "story_branch_versions": len(package.story_branch_versions),
            "decision_records": len(package.decision_records),
            "decision_links": len(package.decision_links),
            "blueprints": len(package.blueprints),
            **agent_counts(package),
            "plot_levels": len(package.plot_levels.levels) if package.plot_levels else 0,
            "chapter_versions": len(package.chapter_versions),
            "chapter_archives": len(package.chapter_archives),
            "entities": len(package.entities),
            "entity_versions": len(package.entity_versions),
            "world_maps": len(package.world_maps),
            "world_map_versions": len(package.world_map_versions),
            "world_rule_evidence": len(package.world_rule_evidence),
            "story_events": len(package.story_events),
            "story_timelines": len(package.story_timelines),
            "plot_nodes": len(package.plot_nodes),
            "plot_lines": len(package.plot_lines),
            "plot_node_lines": len(package.plot_node_lines),
            "plot_node_references": len(package.plot_node_references),
            "plot_edges": len(package.plot_edges),
            "plot_node_versions": len(package.plot_node_versions),
            "plot_edge_versions": len(package.plot_edge_versions),
            "plot_line_versions": len(package.plot_line_versions),
            "foreshadowings": len(package.foreshadowings),
            "notes": len(package.notes),
            "same_title_count": same_title_count,
            "same_title_projects": [{"id": row["id"], "title": row["title"]} for row in matches],
            "restore_mode": "new_copy",
        }

    @router.post("/api/backups/restore", status_code=201)
    async def restore_project_backup(request: Request):
        content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        raw_body = await request.body()
        if len(raw_body) > MAX_BACKUP_BYTES:
            raise HTTPException(413, "备份包不能超过 10 MB。")
        document = parse_import_document(raw_body, content_type)
        with database_factory() as connection:
            return restore_backup(connection, document)

    return router
