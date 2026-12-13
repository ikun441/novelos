"""Legacy project metadata validation used only by backup import and export."""
import json
import math
import re
from datetime import date

from fastapi import HTTPException
def validate_legacy_custom_fields(schema, values):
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


