"""Writing workspace routes backed by transactional repositories."""
from urllib.parse import quote

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response

from backend.app.repositories.writing import record_values
from backend.app.schemas.writing import (
    ChapterCreate,
    ChapterPatch,
    EntityCreate,
    EntityRestoreRequest,
    EntityUpdate,
    NoteCreate,
    NovelCreate,
    NovelPatch,
)


def writing_router(unit_of_work_factory):
    router = APIRouter(tags=["Writing workspace"])

    @router.post("/api/novels", status_code=201)
    def create_novel(payload: NovelCreate):
        title = payload.title.strip()
        if not title:
            raise HTTPException(422, "请为作品起一个名字。")
        with unit_of_work_factory() as unit_of_work:
            novel = unit_of_work.novels.create(payload, title)
            return unit_of_work.novels.view(novel)

    @router.patch("/api/novels/{novel_id}")
    def update_novel(novel_id: str, payload: NovelPatch):
        with unit_of_work_factory() as unit_of_work:
            novel = unit_of_work.novels.update(
                novel_id, payload.model_dump(exclude_none=True)
            )
            return unit_of_work.novels.view(novel)

    @router.delete("/api/novels/{novel_id}", status_code=204)
    def delete_novel(novel_id: str):
        with unit_of_work_factory() as unit_of_work:
            unit_of_work.novels.delete(novel_id)

    @router.get("/api/novels/{novel_id}")
    def get_novel(novel_id: str):
        with unit_of_work_factory() as unit_of_work:
            novel = unit_of_work.novels.get(novel_id)
            result = unit_of_work.novels.view(novel)
            result["chapters"] = [
                record_values(chapter)
                | {"word_count": unit_of_work.novels.words(chapter.content)}
                for chapter in unit_of_work.chapters.list_for_novel(novel_id)
            ]
            result["entities"] = [
                unit_of_work.entities.view(entity)
                for entity in unit_of_work.entities.list_for_novel(novel_id)
            ]
            return result

    @router.post("/api/novels/{novel_id}/chapters", status_code=201)
    def create_chapter(novel_id: str, payload: ChapterCreate):
        with unit_of_work_factory() as unit_of_work:
            return record_values(unit_of_work.chapters.create(novel_id, payload))

    @router.patch("/api/chapters/{chapter_id}")
    def save_chapter(chapter_id: str, payload: ChapterPatch):
        with unit_of_work_factory() as unit_of_work:
            return record_values(unit_of_work.chapters.update(chapter_id, payload))

    @router.get("/api/chapters/{chapter_id}/history")
    def chapter_history(chapter_id: str):
        with unit_of_work_factory() as unit_of_work:
            return [
                record_values(snapshot)
                for snapshot in unit_of_work.chapters.history(chapter_id)
            ]

    @router.post("/api/notes", status_code=201)
    def create_note(payload: NoteCreate):
        with unit_of_work_factory() as unit_of_work:
            return record_values(unit_of_work.notes.create(payload))

    @router.delete("/api/notes/{note_id}", status_code=204)
    def delete_note(note_id: str):
        with unit_of_work_factory() as unit_of_work:
            unit_of_work.notes.delete(note_id)

    @router.put("/api/notes/{note_id}")
    def update_note(note_id: str, payload: NoteCreate):
        with unit_of_work_factory() as unit_of_work:
            return record_values(unit_of_work.notes.update(note_id, payload))

    @router.post("/api/novels/{novel_id}/entities", status_code=201)
    def create_entity(novel_id: str, payload: EntityCreate):
        with unit_of_work_factory() as unit_of_work:
            entity = unit_of_work.entities.create(novel_id, payload)
            return unit_of_work.entities.view(entity)

    @router.get("/api/entities/{entity_id}/versions")
    def entity_versions(entity_id: str):
        with unit_of_work_factory() as unit_of_work:
            return unit_of_work.entities.versions(entity_id)

    @router.post("/api/entities/{entity_id}/versions/{version_id}/restore")
    def restore_entity_version(entity_id: str, version_id: str, payload: EntityRestoreRequest):
        with unit_of_work_factory() as unit_of_work:
            entity = unit_of_work.entities.restore(entity_id, version_id, payload.revision)
            return unit_of_work.entities.view(entity)

    @router.get("/api/entities/{entity_id}/impact")
    def entity_impact(entity_id: str):
        with unit_of_work_factory() as unit_of_work:
            return unit_of_work.entities.impact(entity_id)

    @router.delete("/api/entities/{entity_id}", status_code=204)
    def delete_entity(entity_id: str):
        with unit_of_work_factory() as unit_of_work:
            unit_of_work.entities.delete(entity_id)

    @router.put("/api/entities/{entity_id}")
    def update_entity(entity_id: str, payload: EntityUpdate):
        with unit_of_work_factory() as unit_of_work:
            entity = unit_of_work.entities.update(entity_id, payload)
            return unit_of_work.entities.view(entity)

    @router.get("/api/novels/{novel_id}/export")
    def export_novel(novel_id: str):
        with unit_of_work_factory() as unit_of_work:
            novel = unit_of_work.novels.get(novel_id)
            chapters = unit_of_work.chapters.list_for_novel(novel_id)
            content = f"# {novel.title}\n\n{novel.description}\n\n" + "\n\n---\n\n".join(
                f"## {chapter.title}\n\n{chapter.content}" for chapter in chapters
            )
            return Response(
                content,
                media_type="text/markdown; charset=utf-8",
                headers={
                    "Content-Disposition": f"attachment; filename*=UTF-8''{quote(novel.title)}.md"
                },
            )

    return router
