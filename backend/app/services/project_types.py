"""Typed, versioned metadata schemas for reusable writing project templates."""
import json
import math
import re
from datetime import date

from fastapi import HTTPException
from backend.app.schemas.project_types import TypeField, ProjectTypeCreate, ProjectTypeUpdate, ProjectTypeState

BUILTIN_TYPES = [
    ("type-novel", "长篇小说", "让人物与世界在长期叙事中逐渐生长。"),
    ("type-short", "短篇小说", "用凝练的情节和一个清晰的转折留下余韵。"),
    ("type-light", "轻小说", "以鲜明角色、对话和系列篇章推动故事。"),
    ("type-screenplay", "剧本", "围绕场景、角色动作与对白组织创作。"),
    ("type-game", "游戏剧情", "为任务、角色和玩家选择搭建叙事空间。"),
    ("type-interactive", "互动小说", "探索选择、分支与不同结局。"),
    ("type-worldbook", "世界观设定集", "有序积累规则、地点、历史和世界资料。"),
]


def seed_project_types(connection):
    from datetime import datetime, timezone
    stamp = datetime.now(timezone.utc).isoformat()
    connection.executemany(
        "INSERT INTO project_types(id,name,description,schema_json,revision,archived,builtin,created_at,updated_at) VALUES (?,?,?,'[]',1,0,1,?,?) ON CONFLICT(id) DO NOTHING",
        [(type_id, name, description, stamp, stamp) for type_id, name, description in BUILTIN_TYPES],
    )


def serialize_type(row):
    result = dict(row)
    result["fields"] = json.loads(result.pop("schema_json"))
    result["archived"] = bool(result["archived"])
    result["builtin"] = bool(result["builtin"])
    return result


def validate_custom_fields(schema, values):
    fields = schema if isinstance(schema, list) else json.loads(schema)
    if not isinstance(values, dict):
        raise HTTPException(422, "自定义字段必须是对象。")
    known = {item["key"]: item for item in fields}
    unknown = set(values) - known.keys()
    if unknown:
        raise HTTPException(422, f"未知字段：{', '.join(sorted(unknown))}。")
    clean = {}
    for key, spec in known.items():
        value = values.get(key)
        if value is None or value == "" or value == []:
            if spec["required"]:
                raise HTTPException(422, f"{spec['label']}为必填项。")
            continue
        kind = spec["type"]
        valid = True
        if kind in {"string", "text"}:
            valid = isinstance(value, str) and len(value) <= (10000 if kind == "text" else 500)
        elif kind == "number":
            try:
                valid = isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
            except OverflowError:
                valid = False
        elif kind == "boolean":
            valid = isinstance(value, bool)
        elif kind == "date":
            try:
                date.fromisoformat(value) if isinstance(value, str) else None
                valid = isinstance(value, str) and bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", value))
            except ValueError:
                valid = False
        elif kind == "select":
            valid = isinstance(value, str) and value in spec["options"]
        elif kind == "multi_select":
            valid = isinstance(value, list) and len(value) <= len(spec["options"]) and all(isinstance(item, str) and item in spec["options"] for item in value) and len(set(value)) == len(value)
        elif kind == "relation":
            valid = isinstance(value, str) and 1 <= len(value) <= 120
        elif kind == "json":
            try:
                encoded = json.dumps(value, ensure_ascii=False, allow_nan=False)
                valid = len(encoded) <= 20000
            except (TypeError, ValueError):
                valid = False
        if not valid:
            raise HTTPException(422, f"{spec['label']}的值不符合 {kind} 类型。")
        clean[key] = value
    return clean


def validate_project_values(connection, type_id, values, novel_id=None, expected_revision=None):
    if not type_id:
        if values:
            raise HTTPException(422, "请先选择作品模板再填写扩展字段。")
        return {}
    row = connection.execute("SELECT * FROM project_types WHERE id=?", (type_id,)).fetchone()
    if not row or (row["archived"] and not novel_id):
        raise HTTPException(422, "所选作品模板不可用。")
    if expected_revision is not None and row["revision"] != expected_revision:
        raise HTTPException(409, "作品模板已被修改，请重新选择类型后再保存。")
    fields = json.loads(row["schema_json"])
    clean = validate_custom_fields(fields, values)
    for spec in fields:
        if spec["type"] != "relation" or spec["key"] not in clean:
            continue
        value = clean[spec["key"]]
        project = connection.execute("SELECT id FROM novels WHERE id=?", (value,)).fetchone()
        entity = connection.execute("SELECT novel_id FROM entities WHERE id=? AND novel_id=?", (value, novel_id)).fetchone() if novel_id else None
        if not project and not entity:
            raise HTTPException(422, f"{spec['label']}关联的作品或本作品资料不存在。")
    return clean
