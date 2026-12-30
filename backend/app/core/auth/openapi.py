"""OpenAPI contract for the workspace endpoints handled before body parsing."""
from typing import Any

from fastapi import FastAPI

from .access import COOKIE


def _record(**properties: dict) -> dict:
    return {"type": "object", "required": list(properties), "additionalProperties": False,
            "properties": properties}


def _json(schema: dict) -> dict:
    return {"content": {"application/json": {"schema": schema}}}


def _operation(name: str, summary: str, result: dict, *, public: bool = False, **extra: Any) -> dict:
    return {
        "operationId": "workspace_" + name,
        "tags": ["Workspace"],
        "summary": summary,
        "security": [] if public else [{"WorkspaceSession": []}],
        "responses": {
            "200": {"description": "请求成功", **_json(result)},
            "401": {"description": "凭据无效或登录已过期"},
            "403": {"description": "角色或请求来源不允许此操作"},
            "404": {"description": "未启用保护或无权查看对应章节"},
            "429": {"description": "请求过于频繁，请按 Retry-After 等待"},
            "503": {"description": "认证存储不可用"},
        },
        **extra,
    }


class WorkspaceAPI(FastAPI):
    def openapi(self) -> dict[str, Any]:
        if self.openapi_schema is not None:
            return self.openapi_schema
        spec = super().openapi()
        spec["components"].setdefault("securitySchemes", {})["WorkspaceSession"] = {
            "type": "apiKey", "in": "cookie", "name": COOKIE,
            "description": "本机可选保护。启用后，业务请求需要所有者身份，写请求还须携带同源 Origin。",
        }
        spec["security"] = [{}, {"WorkspaceSession": []}]
        string = {"type": "string"}
        user = _record(username=string, role={"type": "string", "enum": ["owner", "reader"]},
                       expires={"type": "integer", "description": "Unix 到期时间（秒）"})
        status = _record(enabled={"type": "boolean"}, user={"anyOf": [user, {"type": "null"}]})
        login = _record(username={**string, "minLength": 1, "maxLength": 48},
                        password={**string, "format": "password", "writeOnly": True,
                                  "minLength": 1, "maxLength": 256})
        chapter = _record(id=string, title=string)
        book = _record(id=string, title=string, chapters={"type": "array", "items": chapter})
        spec["paths"].update({
            "/api/auth/status": {"get": _operation("status", "查看保护状态和当前账号", status, public=True)},
            "/api/auth/login": {"post": _operation(
                "login", "登录并设置 HttpOnly 会话 Cookie", status, public=True,
                requestBody={"required": True, **_json(login)},
            )},
            "/api/auth/logout": {"post": _operation("logout", "撤销本次登录", status)},
            "/api/auth/library": {"get": _operation(
                "library", "读者的授权作品与章节目录", {"type": "array", "items": book},
            )},
            "/api/auth/chapter": {"get": _operation(
                "chapter", "读者查看授权作品的当前章节", _record(id=string, title=string, content=string),
                parameters=[{"name": name, "in": "query", "required": True, "schema": string}
                            for name in ("novel_id", "chapter_id")],
            )},
        })
        return spec
