"""Bound incoming request bytes before JSON or image parsing."""
import uuid
from starlette.responses import JSONResponse


class RequestSizeLimit:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        limit = (10 if scope.get("path") in ("/api/backups/restore", "/api/backups/preview", "/api/runs") else 3) * 1024 * 1024
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            body.extend(message.get("body", b""))
            if len(body) > limit:
                request_id = uuid.uuid4().hex
                response = JSONResponse(
                    {"detail": f"请求超过 {limit // (1024 * 1024)} MB 限制。", "error": {"code": "request_too_large", "message": "请求内容过大。", "request_id": request_id}},
                    status_code=413, headers={"X-Request-ID": request_id},
                )
                return await response(scope, receive, send)
            if not message.get("more_body", False):
                break
        delivered = False

        async def bounded_receive():
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}
            return await receive()

        return await self.app(scope, bounded_receive, send)
