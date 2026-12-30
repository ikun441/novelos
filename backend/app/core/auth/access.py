"""Authenticate before the application's body parser and all business routers."""
import json
import math
import os
import re
import sqlite3
import time
import uuid
from collections import OrderedDict, deque
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from threading import Lock

from starlette.concurrency import run_in_threadpool
from starlette.datastructures import MutableHeaders
from starlette.requests import ClientDisconnect, Request
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .storage import Accounts, SESSION_SECONDS, Session


COOKIE = "novelos_session"
LOGIN = ("POST", "/api/auth/login")
LOCAL_HOST = re.compile(r"(?:localhost|127\.0\.0\.1|\[::1\])(?::[1-9][0-9]{0,4})?")


class RequestBudget:
    """Bounded per-process sliding windows, independent of user-supplied account names."""

    def __init__(self, *, requests: int = 900, logins: int = 8, clock: Callable[[], float] = time.monotonic):
        self.requests = requests
        self.logins = logins
        self.clock = clock
        self._windows: OrderedDict[tuple[Path, str, str], deque[float]] = OrderedDict()
        self._lock = Lock()

    def retry_after(self, database: Path, client: str, login: bool) -> int:
        limits = [("requests", client, self.requests)]
        if login:
            limits.extend([("login", client, self.logins), ("workspace", "", self.logins * 4)])
        with self._lock:
            now = self.clock()
            for category, peer, limit in limits:
                key = (database, category, peer)
                window = self._windows.setdefault(key, deque())
                self._windows.move_to_end(key)
                if len(self._windows) > 1024:
                    self._windows.popitem(last=False)
                while window and window[0] <= now - 60:
                    window.popleft()
                if len(window) >= limit:
                    return max(1, math.ceil(window[0] + 60 - now))
                window.append(now)
        return 0


def _same_origin(request: Request, protected: bool) -> bool:
    headers = request.headers
    origin = headers.get("origin")
    site = headers.get("sec-fetch-site")
    if any(len(headers.getlist(name)) > 1 for name in ("host", "x-forwarded-host", "origin", "sec-fetch-site")):
        return False
    if site not in (None, "same-origin", "none"):
        return False
    if not protected and origin is None and site is None and "x-forwarded-host" not in headers:
        return True  # Legacy direct, non-browser API client.
    host = headers.get("host", "").lower()
    # Next's same-origin rewrite changes Host and explicitly forwards the original authority.
    public = headers.get("x-forwarded-host", host).lower()
    if not LOCAL_HOST.fullmatch(host) or not LOCAL_HOST.fullmatch(public):
        return False
    if origin is None:
        return request.method in ("GET", "HEAD") or not protected
    return origin == f"{request.scope['scheme']}://{public}"


def _error(status: int, message: str, *, retry: int = 0) -> JSONResponse:
    request_id = uuid.uuid4().hex
    return JSONResponse(
        {"detail": message, "error": {"code": f"http_{status}", "message": message, "request_id": request_id}},
        status_code=status, headers={"X-Request-ID": request_id, **({"Retry-After": str(retry)} if retry else {})},
    )


def _status(enabled: bool, session: Session | None = None) -> JSONResponse:
    return JSONResponse({"enabled": enabled, "user": asdict(session) if session else None})


async def _login(request: Request, accounts: Accounts) -> Response:
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
        return _error(415, "登录请求需要 JSON。")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 4096:
            return _error(413, "登录请求过大。")
        body.extend(chunk)
    try:
        data = json.loads(body.decode("utf-8"))
        if (not isinstance(data, dict) or data.keys() != {"username", "password"}
                or not isinstance(data["username"], str) or not 1 <= len(data["username"]) <= 48
                or not isinstance(data["password"], str) or not 1 <= len(data["password"]) <= 256):
            return _error(422, "请填写账号和密码。")
        result = await run_in_threadpool(accounts.login, data["username"], data["password"])
    except (ValueError, RecursionError):
        return _error(422, "登录数据无效。")
    if not result:
        return _error(401, "账号或密码不正确。")
    session, token = result
    response = _status(True, session)
    response.set_cookie(
        COOKIE, token, max_age=SESSION_SECONDS, httponly=True, samesite="strict",
        path="/api", secure=request.scope["scheme"] == "https",
    )
    return response


class WorkspaceAccess:
    def __init__(self, app: ASGIApp, database: Callable[[], Path], *,
                 budget: RequestBudget | None = None, accounts: Callable[[Path], Accounts] = Accounts):
        self.app = app
        self.database = database
        self.budget = budget or RequestBudget()
        self.accounts = accounts
        self._protected: set[Path] = set()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def private_send(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["Cache-Control"] = "no-store"
                headers["X-Content-Type-Options"] = "nosniff"
            await send(message)

        try:
            response = await self._authorize(Request(scope, receive))
        except ClientDisconnect:
            return
        except (OSError, sqlite3.Error, RuntimeError):
            response = _error(503, "账号服务暂不可用，请检查本机认证存储。")
        if response is None:
            await self.app(scope, receive, private_send)
        else:
            await response(scope, receive, private_send)

    async def _authorize(self, request: Request) -> Response | None:
        route = (request.method, request.scope["path"])
        database = self.database()
        client = request.client.host if request.client else ""
        retry = self.budget.retry_after(database, client, route == LOGIN)
        if retry:
            return _error(429, "请求过于频繁，请稍后再试。", retry=retry)
        accounts = self.accounts(database)
        protected = accounts.enabled()
        if protected:
            self._protected.add(database)
        elif database in self._protected or os.environ.get("NOVELOS_REQUIRE_AUTH") == "1":
            return _error(503, "缺少已启用的认证存储。")
        if not _same_origin(request, protected):
            return _error(403, "请通过同一个本机地址访问工作区。")
        if route == ("GET", "/api/health"):
            return None
        if not protected:
            if route == ("GET", "/api/auth/status"):
                return _status(False)
            if request.scope["path"].startswith("/api/auth/"):
                return _error(404, "请先在本机终端启用保护。")
            return None

        token = request.cookies.get(COOKIE, "")
        session = await run_in_threadpool(accounts.session, token)
        if route == ("GET", "/api/auth/status"):
            return _status(True, session)
        if route == LOGIN:
            if session:
                return _error(409, "请先退出当前账号。")
            return await _login(request, accounts)
        if session is None:
            return _error(401, "请登录工作区。")
        if route == ("POST", "/api/auth/logout"):
            await run_in_threadpool(accounts.logout, token)
            response = _status(True)
            response.delete_cookie(COOKIE, path="/api", httponly=True, samesite="strict",
                                   secure=request.scope["scheme"] == "https")
            return response
        if session.role == "owner":
            return None
        # A reader never reaches a general-purpose handler, even for new GET endpoints.
        if session.role == "reader":
            if route == ("GET", "/api/auth/library"):
                return JSONResponse(await run_in_threadpool(accounts.library, token))
            if route == ("GET", "/api/auth/chapter"):
                params = request.query_params
                chapter = await run_in_threadpool(
                    accounts.chapter, token, params.get("novel_id", ""), params.get("chapter_id", ""),
                )
                if chapter is None:
                    return _error(404, "找不到可阅读的章节。")
                return JSONResponse(chapter)
        return _error(403, "当前账号没有此权限。")
