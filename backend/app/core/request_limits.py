"""Bound incoming request bytes before JSON or image parsing."""
import uuid
from starlette.responses import JSONResponse


class RequestSizeLimit:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = scope.get("path", "")
        large_payload = path in ("/api/backups/restore", "/api/backups/preview", "/api/runs") or (
            scope.get("method") == "POST" and path.startswith("/api/chapters/") and path.endswith("/assist")
        )
        limit = (10 if large_payload else 3) * 1024 * 1024

        async def reject_oversized():
            request_id = uuid.uuid4().hex
            response = JSONResponse(
                {"detail": f"请求超过 {limit // (1024 * 1024)} MB 限制。", "error": {"code": "request_too_large", "message": "请求内容过大。", "request_id": request_id}},
                status_code=413, headers={"X-Request-ID": request_id},
            )
            return await response(scope, receive, send)

        content_length = next(
            (value for name, value in scope.get("headers", []) if name.lower() == b"content-length"),
            None,
        )
        if content_length is not None:
            try:
                if int(content_length) > limit:
                    return await reject_oversized()
            except ValueError:
                pass

        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            if len(body) + len(chunk) > limit:
                return await reject_oversized()
            body.extend(chunk)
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
