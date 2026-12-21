import unittest

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from backend.app.core.errors import install_error_handlers
from backend.app.core.request_limits import RequestSizeLimit


class RequestLimits(unittest.TestCase):
    def setUp(self):
        app = FastAPI()
        install_error_handlers(app)
        app.add_middleware(RequestSizeLimit)

        @app.post("/api/content")
        @app.post("/api/backups/restore")
        @app.post("/api/runs")
        @app.post("/api/chapters/test/assist")
        async def content(request: Request):
            return {"bytes": len(await request.body())}

        self.client = TestClient(app)

    def tearDown(self):
        self.client.close()

    def test_normal_body_reaches_handler_unchanged(self):
        content = "故事".encode() * 100
        response = self.client.post("/api/content", content=content)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["bytes"], len(content))

    def test_chunked_request_is_bounded_without_content_length(self):
        response = self.client.post("/api/content", content=iter([b"x" * 1024 * 1024] * 4))
        self.assertEqual(response.status_code, 413)
        self.assertEqual(response.json()["error"]["code"], "request_too_large")
        self.assertEqual(response.headers["x-request-id"], response.json()["error"]["request_id"])

    def test_restore_has_separate_ten_megabyte_limit(self):
        response = self.client.post("/api/backups/restore", content=b"x" * 4 * 1024 * 1024)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["bytes"], 4 * 1024 * 1024)
        response = self.client.post("/api/backups/restore", content=b"x" * (10 * 1024 * 1024 + 1))
        self.assertEqual(response.status_code, 413)

    def test_agent_run_supports_bounded_image_payloads(self):
        response = self.client.post("/api/runs", content=b"x" * (8 * 1024 * 1024))
        self.assertEqual(response.status_code, 200)
        response = self.client.post("/api/runs", content=b"x" * (10 * 1024 * 1024 + 1))
        self.assertEqual(response.status_code, 413)

    def test_editor_assist_supports_bounded_image_payloads(self):
        response = self.client.post("/api/chapters/test/assist", content=b"x" * (8 * 1024 * 1024))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["bytes"], 8 * 1024 * 1024)
        response = self.client.post("/api/chapters/test/assist", content=b"x" * (10 * 1024 * 1024 + 1))
        self.assertEqual(response.status_code, 413)

    def test_declared_oversized_body_is_rejected_before_reading(self):
        received = []

        async def receive():
            received.append(True)
            return {"type": "http.request", "body": b"", "more_body": False}

        scope = {
            "type": "http", "method": "POST", "path": "/api/chapters/test/assist",
            "headers": [(b"content-length", str(10 * 1024 * 1024 + 1).encode())],
        }
        sent = []

        async def send(message):
            sent.append(message)

        import asyncio
        asyncio.run(RequestSizeLimit(lambda *_args: None)(scope, receive, send))
        self.assertEqual(received, [])
        self.assertEqual(sent[0]["status"], 413)


if __name__ == "__main__":
    unittest.main()
