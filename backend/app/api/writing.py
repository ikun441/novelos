"""Writing workspace routes, independent from app lifecycle and Agent runtime."""
import json
from datetime import datetime, timedelta, timezone
from urllib.parse import quote
from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from backend.app.schemas.writing import NovelCreate, NovelPatch, ChapterCreate, ChapterPatch, NoteCreate, EntityCreate
from backend.app.services.project_types import validate_project_values
from backend.app.services.audit import record_event


def writing_router(database_factory, require, novel_data, now, identifier, words):
    router = APIRouter(tags=["Writing workspace"])
    @router.post("/api/novels", status_code=201)
    def create_novel(payload: NovelCreate):
        title = payload.title.strip()
        if not title:
            raise HTTPException(422, "请为作品起一个名字。")
        novel_id = identifier("novel")
        with database_factory() as connection:
            connection.execute("BEGIN IMMEDIATE")
            fields = validate_project_values(connection, payload.project_type_id, payload.custom_fields, expected_revision=payload.type_revision)
            connection.execute("INSERT INTO novels (id,title,description,genre,cover,target,created_at,updated_at,project_type_id,custom_fields) VALUES (?,?,?,?,?,?,?,?,?,?)", (novel_id, title, payload.description, payload.genre, payload.cover, payload.target, now(), now(), payload.project_type_id, json.dumps(fields, ensure_ascii=False)))
            connection.execute("INSERT INTO chapters (id,novel_id,title,position,created_at,updated_at) VALUES (?,?,?,?,?,?)", (identifier("chapter"), novel_id, "第一章 · 故事的开始", 0, now(), now()))
            record_event(connection, "novel.saved", "novel", novel_id)
            return novel_data(connection, require(connection, "novels", novel_id))


    @router.patch("/api/novels/{novel_id}")
    def update_novel(novel_id: str, payload: NovelPatch):
        with database_factory() as connection:
            connection.execute("BEGIN IMMEDIATE")
            current = require(connection, "novels", novel_id)
            if payload.custom_fields is not None:
                fields = validate_project_values(connection, current.get("project_type_id"), payload.custom_fields, novel_id, payload.type_revision)
                connection.execute("UPDATE novels SET custom_fields=?,updated_at=? WHERE id=?", (json.dumps(fields, ensure_ascii=False), now(), novel_id))
            for key, value in payload.model_dump(exclude_none=True, exclude={"custom_fields", "type_revision"}).items():
                if key == "title" and not value.strip():
                    raise HTTPException(422, "作品名不能为空。")
                connection.execute(f"UPDATE novels SET {key}=?,updated_at=? WHERE id=?", (value, now(), novel_id))
            record_event(connection, "novel.saved", "novel", novel_id)
            return novel_data(connection, require(connection, "novels", novel_id))


    @router.get("/api/novels/{novel_id}")
    def get_novel(novel_id: str):
        with database_factory() as connection:
            novel = novel_data(connection, require(connection, "novels", novel_id))
            novel["chapters"] = [dict(row) | {"word_count": words(row["content"])} for row in connection.execute("SELECT * FROM chapters WHERE novel_id=? ORDER BY position", (novel_id,))]
            novel["entities"] = [dict(row) for row in connection.execute("SELECT * FROM entities WHERE novel_id=? ORDER BY created_at", (novel_id,))]
            return novel


    @router.post("/api/novels/{novel_id}/chapters", status_code=201)
    def create_chapter(novel_id: str, payload: ChapterCreate):
        chapter_id = identifier("chapter")
        with database_factory() as connection:
            require(connection, "novels", novel_id)
            position = connection.execute("SELECT COALESCE(MAX(position),-1)+1 FROM chapters WHERE novel_id=?", (novel_id,)).fetchone()[0]
            connection.execute("INSERT INTO chapters (id,novel_id,title,content,position,created_at,updated_at) VALUES (?,?,?,?,?,?,?)", (chapter_id, novel_id, payload.title, payload.content, position, now(), now()))
            connection.execute("UPDATE novels SET updated_at=? WHERE id=?", (now(), novel_id))
            record_event(connection, "chapter.saved", "chapter", chapter_id)
            return require(connection, "chapters", chapter_id)


    @router.patch("/api/chapters/{chapter_id}")
    def save_chapter(chapter_id: str, payload: ChapterPatch):
        with database_factory() as connection:
            chapter = require(connection, "chapters", chapter_id)
            if chapter["revision"] != payload.revision:
                raise HTTPException(409, "这一章节已在其他窗口更新。请先复制当前内容，再重新加载。")
            if not payload.title.strip():
                raise HTTPException(422, "章节标题不能为空。")
            if chapter["content"] != payload.content or chapter["title"] != payload.title:
                connection.execute("INSERT INTO snapshots VALUES (?,?,?,?,?)", (identifier("snapshot"), chapter_id, chapter["title"], chapter["content"], now()))
                connection.execute("DELETE FROM snapshots WHERE chapter_id=? AND id NOT IN (SELECT id FROM snapshots WHERE chapter_id=? ORDER BY created_at DESC LIMIT 25)", (chapter_id, chapter_id))
            stamp = now()
            connection.execute("UPDATE chapters SET title=?,content=?,status=?,revision=revision+1,updated_at=? WHERE id=?", (payload.title.strip(), payload.content, payload.status, stamp, chapter_id))
            connection.execute("UPDATE novels SET updated_at=? WHERE id=?", (stamp, chapter["novel_id"]))
            delta = max(0, words(payload.content) - words(chapter["content"]))
            day = (datetime.now(timezone.utc) + timedelta(minutes=payload.utc_offset)).date().isoformat()
            connection.execute("INSERT INTO writing_log (day,count) VALUES (?,?) ON CONFLICT(day) DO UPDATE SET count=count+excluded.count", (day, delta))
            record_event(connection, "chapter.saved", "chapter", chapter_id)
            return require(connection, "chapters", chapter_id)


    @router.get("/api/chapters/{chapter_id}/history")
    def chapter_history(chapter_id: str):
        with database_factory() as connection:
            require(connection, "chapters", chapter_id)
            return [dict(row) for row in connection.execute("SELECT * FROM snapshots WHERE chapter_id=? ORDER BY created_at DESC", (chapter_id,))]


    @router.post("/api/notes", status_code=201)
    def create_note(payload: NoteCreate):
        note_id = identifier("note")
        with database_factory() as connection:
            if payload.novel_id:
                require(connection, "novels", payload.novel_id)
            connection.execute("INSERT INTO notes VALUES (?,?,?,?,?,?,?)", (note_id, payload.novel_id, payload.title, payload.content, payload.tag, payload.color, now()))
            return require(connection, "notes", note_id)


    @router.delete("/api/notes/{note_id}", status_code=204)
    def delete_note(note_id: str):
        with database_factory() as connection:
            require(connection, "notes", note_id)
            connection.execute("DELETE FROM notes WHERE id=?", (note_id,))


    @router.put("/api/notes/{note_id}")
    def update_note(note_id: str, payload: NoteCreate):
        with database_factory() as connection:
            require(connection, "notes", note_id)
            if payload.novel_id:
                require(connection, "novels", payload.novel_id)
            connection.execute("UPDATE notes SET novel_id=?,title=?,content=?,tag=?,color=? WHERE id=?", (payload.novel_id, payload.title, payload.content, payload.tag, payload.color, note_id))
            return require(connection, "notes", note_id)


    @router.post("/api/novels/{novel_id}/entities", status_code=201)
    def create_entity(novel_id: str, payload: EntityCreate):
        entity_id = identifier("entity")
        with database_factory() as connection:
            require(connection, "novels", novel_id)
            connection.execute("INSERT INTO entities VALUES (?,?,?,?,?,?)", (entity_id, novel_id, payload.name, payload.kind, payload.content, now()))
            return require(connection, "entities", entity_id)


    @router.delete("/api/entities/{entity_id}", status_code=204)
    def delete_entity(entity_id: str):
        with database_factory() as connection:
            require(connection, "entities", entity_id)
            connection.execute("DELETE FROM entities WHERE id=?", (entity_id,))


    @router.put("/api/entities/{entity_id}")
    def update_entity(entity_id: str, payload: EntityCreate):
        with database_factory() as connection:
            require(connection, "entities", entity_id)
            connection.execute("UPDATE entities SET name=?,kind=?,content=? WHERE id=?", (payload.name, payload.kind, payload.content, entity_id))
            return require(connection, "entities", entity_id)


    @router.get("/api/novels/{novel_id}/export")
    def export_novel(novel_id: str):
        with database_factory() as connection:
            novel = require(connection, "novels", novel_id)
            chapters = connection.execute("SELECT * FROM chapters WHERE novel_id=? ORDER BY position", (novel_id,)).fetchall()
            content = f"# {novel['title']}\n\n{novel['description']}\n\n" + "\n\n---\n\n".join(f"## {chapter['title']}\n\n{chapter['content']}" for chapter in chapters)
            return Response(content, media_type="text/markdown; charset=utf-8", headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(novel['title'])}.md"})

    return router
