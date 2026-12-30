"""Consistent, non-sensitive HTTP error responses for FastAPI applications."""
import logging
import sqlite3
import uuid

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from sqlalchemy.exc import IntegrityError as SQLAlchemyIntegrityError
from sqlalchemy.exc import SQLAlchemyError
from backend.app.core.keyring_store import KeyringStoreError

logger = logging.getLogger("novelos.errors")


def _request_id(request):
    value = getattr(request.state, "request_id", None)
    if not value:
        value = uuid.uuid4().hex
        request.state.request_id = value
    return value


def _error(code, message, request_id, detail=None, status=500, headers=None):
    body = {"error": {"code": code, "message": message, "request_id": request_id}}
    if detail is not None:
        body["detail"] = detail
    return JSONResponse(body, status_code=status, headers={"X-Request-ID": request_id, **(headers or {})})


def install_error_handlers(app: FastAPI):
    if getattr(app.state, "novelos_error_handlers_installed", False):
        return app
    app.state.novelos_error_handlers_installed = True

    @app.middleware("http")
    async def request_id_middleware(request: Request, call_next):
        request.state.request_id = uuid.uuid4().hex
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        return response

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(request: Request, error: StarletteHTTPException):
        detail = error.detail
        message = detail if isinstance(detail, str) else "请求无法完成。"
        return _error(
            f"http_{error.status_code}", message, _request_id(request), detail,
            status=error.status_code, headers=error.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(request: Request, error: RequestValidationError):
        safe_detail = [
            {"loc": list(item.get("loc", ())), "msg": "输入值不符合要求。", "type": item.get("type", "value_error")}
            for item in error.errors()
        ]
        return _error(
            "validation_error", "请求数据不符合要求。", _request_id(request), safe_detail, status=422
        )

    @app.exception_handler(sqlite3.IntegrityError)
    @app.exception_handler(SQLAlchemyIntegrityError)
    async def handle_integrity_error(request: Request, error: sqlite3.IntegrityError):
        return _error(
            "database_conflict", "数据冲突，操作未完成。", _request_id(request),
            "数据冲突，操作未完成。", status=409,
        )

    @app.exception_handler(KeyringStoreError)
    async def handle_credential_error(request: Request, error: KeyringStoreError):
        return _error(
            "credentials_unavailable", "系统密钥库不可用，请检查依赖和访问权限。", _request_id(request),
            "系统密钥库不可用，请检查依赖和访问权限。", status=503,
        )

    @app.exception_handler(sqlite3.Error)
    @app.exception_handler(SQLAlchemyError)
    async def handle_database_error(request: Request, error: sqlite3.Error):
        return _error(
            "database_unavailable", "数据库暂时无法处理请求。", _request_id(request),
            "数据库暂时无法处理请求。", status=503,
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, error: Exception):
        logger.error(
            "Unhandled request error request_id=%s exception_type=%s",
            _request_id(request), type(error).__name__,
        )
        return _error(
            "internal_error", "服务器内部错误。", _request_id(request),
            "服务器内部错误。", status=500,
        )

    return app
