"""CRUD API for reusable writing formats with validated custom fields."""
import json
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Query

from backend.app.services.audit import record_event
from backend.app.services.project_types import ProjectTypeCreate, ProjectTypeUpdate, ProjectTypeState, serialize_type, validate_custom_fields


def project_types_router(database_factory):
    router = APIRouter(prefix="/api/project-types", tags=["Project types"])

    @router.get("")
    def list_types(include_archived: bool = False):
        with database_factory() as connection:
            where = "" if include_archived else "WHERE archived=0"
            rows = connection.execute(f"SELECT * FROM project_types {where} ORDER BY builtin DESC,name COLLATE NOCASE").fetchall()
            return [serialize_type(row) for row in rows]

    @router.post("", status_code=201)
    def create_type(payload: ProjectTypeCreate):
        project_type_id = "type-" + uuid.uuid4().hex[:12]
        stamp = datetime.now(timezone.utc).isoformat()
        with database_factory() as connection:
            connection.execute("BEGIN IMMEDIATE")
            if connection.execute("SELECT 1 FROM project_types WHERE name=? COLLATE NOCASE AND archived=0", (payload.name,)).fetchone():
                raise HTTPException(409, "已有同名作品类型。")
            connection.execute("INSERT INTO project_types (id,name,description,schema_json,revision,archived,builtin,created_at,updated_at) VALUES (?,?,?,?,1,0,0,?,?)", (project_type_id, payload.name, payload.description, json.dumps([field.model_dump() for field in payload.fields], ensure_ascii=False), stamp, stamp))
            record_event(connection, "project_type.created", "project_type", project_type_id)
            row = connection.execute("SELECT * FROM project_types WHERE id=?", (project_type_id,)).fetchone()
            return serialize_type(row)

    @router.put("/{project_type_id}")
    def update_type(project_type_id: str, payload: ProjectTypeUpdate):
        with database_factory() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute("SELECT * FROM project_types WHERE id=?", (project_type_id,)).fetchone()
            if not row:
                raise HTTPException(404, "作品类型不存在。")
            if row["builtin"]:
                raise HTTPException(409, "内置作品类型不可修改。")
            if row["revision"] != payload.revision:
                raise HTTPException(409, "类型已在其他窗口修改，请重新加载。")
            if connection.execute("SELECT 1 FROM project_types WHERE name=? COLLATE NOCASE AND id!=? AND archived=0", (payload.name, project_type_id)).fetchone():
                raise HTTPException(409, "已有同名作品类型。")
            fields = [field.model_dump() for field in payload.fields]
            for novel in connection.execute("SELECT custom_fields FROM novels WHERE project_type_id=?", (project_type_id,)):
                try:
                    validate_custom_fields(fields, json.loads(novel["custom_fields"]))
                except HTTPException as error:
                    raise HTTPException(409, "新的字段结构与既有作品不兼容，请创建一个新类型。") from error
            connection.execute("UPDATE project_types SET name=?,description=?,schema_json=?,revision=revision+1,updated_at=? WHERE id=?", (payload.name, payload.description, json.dumps(fields, ensure_ascii=False), datetime.now(timezone.utc).isoformat(), project_type_id))
            record_event(connection, "project_type.updated", "project_type", project_type_id)
            return serialize_type(connection.execute("SELECT * FROM project_types WHERE id=?", (project_type_id,)).fetchone())

    @router.delete("/{project_type_id}")
    def archive_type(project_type_id: str, revision: int = Query(ge=1)):
        with database_factory() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute("SELECT * FROM project_types WHERE id=?", (project_type_id,)).fetchone()
            if not row:
                raise HTTPException(404, "作品类型不存在。")
            if row["builtin"]:
                raise HTTPException(409, "内置作品类型不可归档。")
            if row["revision"] != revision:
                raise HTTPException(409, "类型已在其他窗口修改，请重新加载。")
            connection.execute("UPDATE project_types SET archived=1,revision=revision+1,updated_at=? WHERE id=?", (datetime.now(timezone.utc).isoformat(), project_type_id))
            record_event(connection, "project_type.updated", "project_type", project_type_id)
            return {"id": project_type_id, "archived": True}

    @router.patch("/{project_type_id}")
    def set_type_state(project_type_id: str, payload: ProjectTypeState):
        with database_factory() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute("SELECT * FROM project_types WHERE id=?", (project_type_id,)).fetchone()
            if not row:
                raise HTTPException(404, "作品类型不存在。")
            if row["builtin"] or row["revision"] != payload.revision:
                raise HTTPException(409, "内置类型不可修改，或类型已在其他窗口更新。")
            if not payload.archived and connection.execute("SELECT 1 FROM project_types WHERE name=? COLLATE NOCASE AND id!=? AND archived=0", (row["name"], project_type_id)).fetchone():
                raise HTTPException(409, "启用类型中已有同名类型，请先调整名称。")
            connection.execute("UPDATE project_types SET archived=?,revision=revision+1,updated_at=? WHERE id=?", (payload.archived, datetime.now(timezone.utc).isoformat(), project_type_id))
            record_event(connection, "project_type.updated", "project_type", project_type_id)
            return serialize_type(connection.execute("SELECT * FROM project_types WHERE id=?", (project_type_id,)).fetchone())

    @router.get("/references")
    def references(novel_id: str | None = None):
        with database_factory() as connection:
            items = [dict(row) for row in connection.execute("SELECT id,title AS label FROM novels WHERE archived=0 ORDER BY updated_at DESC")]
            if novel_id:
                items += [dict(row) for row in connection.execute("SELECT id,name AS label FROM entities WHERE novel_id=? ORDER BY name", (novel_id,))]
            return items

    return router
