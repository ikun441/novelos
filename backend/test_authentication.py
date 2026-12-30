"""Offline account, origin and project access integration checks with invented data."""
import io
import os
import sqlite3
import tempfile
import unittest
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import main
from backend.app.core.auth.__main__ import main as configure
from backend.app.core.auth.access import COOKIE, RequestBudget, WorkspaceAccess
from backend.app.core.auth.storage import Accounts, SESSION_SECONDS


HOST = "http://localhost"
ORIGIN = {"Origin": HOST}
PASSWORD = "fictional passphrase 824"
LOGIN = "/api/auth/login"
STATUS = "/api/auth/status"
LOGOUT = "/api/auth/logout"
LIBRARY = "/api/auth/library"
CHAPTER = "/api/auth/chapter"


def login(client: TestClient, name: str = "作者", password: str = PASSWORD):
    return client.post(LOGIN, json={"username": name, "password": password}, headers=ORIGIN)


class AuthFixture(unittest.TestCase):
    def setUp(self):
        stack = self.stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.database = self.root / "独立 workspace #1.sqlite3"
        self.store = Accounts(self.database)
        stack.enter_context(patch.dict(os.environ, {
            "NOVELOS_DATABASE": str(self.database), "NOVELOS_REQUIRE_AUTH": "",
            "OPENAI_API_KEY": "", "OPENAI_BASE_URL": "", "OPENAI_API_FORMAT": "", "OPENAI_MODEL": "",
        }))
        stack.enter_context(patch("backend.app.core.secrets.LOCAL_ENV_FILE", self.root / "unused"))
        stack.enter_context(patch.multiple(
            main, DATABASE=self.database, NOVELS=(), NOTES=(), WORKERS=set(), REPORT_WORKERS={},
        ))
        for owner, name in (
            (main, "generate_text"), (httpx.HTTPTransport, "handle_request"),
            (httpx.AsyncHTTPTransport, "handle_async_request"),
        ):
            guard = stack.enter_context(patch.object(owner, name, side_effect=AssertionError(name)))
            stack.callback(guard.assert_not_called)

    def client(self, app: FastAPI = main.app, url: str = HOST) -> TestClient:
        return self.stack.enter_context(TestClient(app, base_url=url, follow_redirects=False))


class WorkspaceTests(AuthFixture):
    def setUp(self):
        super().setUp()
        self.browser = self.client()

    def test_local_upgrade_is_cli_only_and_protects_existing_data_immediately(self):
        self.assertEqual(self.browser.get(STATUS).json(), {"enabled": False, "user": None})
        self.assertEqual(self.browser.get("/api/bootstrap").status_code, 200)
        for path in ("/api/auth/setup", "/api/auth/init", LOGIN):
            self.assertEqual(self.browser.post(path, headers=ORIGIN).status_code, 404)
        self.assertFalse(self.store.enabled())
        self.store.initialize("作者", PASSWORD)
        self.assertEqual(self.browser.get(STATUS).json(), {"enabled": True, "user": None})
        self.assertEqual(self.browser.get("/api/health").status_code, 200)
        for method, path in (
            ("GET", "/api/bootstrap"), ("GET", "/api/health/"), ("POST", "/api/health"),
            ("POST", "/api/auth/setup"), ("POST", "/api/auth/register"), ("GET", STATUS + "/"),
            ("GET", "/docs"), ("GET", "/openapi.json"), ("POST", LOGOUT),
            ("GET", "/api/novels/x/backup"), ("PUT", "/api/settings"), ("GET", "/api/runs/x"),
        ):
            with self.subTest(method=method, path=path):
                response = self.browser.request(method, path, headers=ORIGIN)
                self.assertEqual(response.status_code, 401)
                self.assertEqual(response.headers["X-Request-ID"], response.json()["error"]["request_id"])
        self.assertEqual(login(self.browser).status_code, 200)
        with patch.dict(os.environ, {"OPENAI_API_KEY": "fake-key-not-for-browser"}):
            bootstrap = self.browser.get("/api/bootstrap")
            self.assertTrue(bootstrap.json()["settings"]["has_key"])
            self.assertNotIn("fake-key-not-for-browser", bootstrap.text)
            self.assertNotIn("api_key", bootstrap.json()["settings"])
            self.assertIn("no-store", bootstrap.headers["cache-control"])
        with main.database() as db:
            self.assertFalse(db.execute(
                "SELECT name FROM sqlite_master WHERE name IN ('accounts', 'sessions', 'grants')"
            ).fetchall())

    def test_openapi_describes_cookie_access_under_the_same_protection(self):
        public = self.browser.get("/api/openapi.json").json()
        self.assertEqual(public["components"]["securitySchemes"]["WorkspaceSession"]["name"], COOKIE)
        for endpoint in (LOGIN, LOGOUT, CHAPTER, LIBRARY, STATUS):
            self.assertIn(endpoint, public["paths"])
        self.assertEqual(public["paths"][STATUS]["get"]["security"], [])
        self.assertEqual(public["paths"][LIBRARY]["get"]["security"], [{"WorkspaceSession": []}])
        self.store.initialize("作者", PASSWORD)
        self.assertEqual(self.browser.get("/api/openapi.json").status_code, 401)
        self.assertEqual(login(self.browser).status_code, 200)
        self.assertEqual(self.browser.get("/api/openapi.json").json(), public)
        self.assertEqual(self.browser.post(LOGOUT, headers=ORIGIN).status_code, 200)
        self.store.set_reader("读者", [], new_password=PASSWORD)
        self.assertEqual(login(self.browser, "读者").status_code, 200)
        self.assertEqual(self.browser.get("/api/openapi.json").status_code, 403)

    def test_unavailable_keyring_returns_a_sanitized_recoverable_error(self):
        from backend.app.core.keyring_store import KeyringStoreError
        with patch.object(main.SECRET_STORE, "get", side_effect=KeyringStoreError("sensitive backend error")):
            response = self.browser.get("/api/bootstrap")
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("sensitive", response.text)
        self.assertEqual(response.json()["error"]["code"], "credentials_unavailable")

    def test_session_cookie_persistence_rotation_and_logout(self):
        self.store.initialize("作者", PASSWORD)
        response = login(self.browser)
        self.assertEqual(response.json()["user"]["role"], "owner")
        token = self.browser.cookies[COOKIE]
        for attribute in ("HttpOnly", "SameSite=strict", "Path=/api", f"Max-Age={SESSION_SECONDS}"):
            self.assertIn(attribute, response.headers["set-cookie"])
        self.assertNotIn(token, response.text)
        self.assertNotIn(PASSWORD, response.text)
        self.assertNotIn(PASSWORD.encode(), self.store.path.read_bytes())
        self.assertNotIn(token.encode(), self.store.path.read_bytes())
        persisted = Accounts(self.database).session(token)
        assert persisted is not None
        self.assertEqual(persisted.username, "作者")
        self.assertEqual(login(self.browser).status_code, 409)
        self.assertEqual(self.browser.post(LOGOUT, headers=ORIGIN).status_code, 200)
        self.assertNotIn(COOKIE, self.browser.cookies)
        self.assertIsNone(self.store.session(token))
        self.assertEqual(self.browser.get("/api/bootstrap").status_code, 401)
        self.assertEqual(login(self.browser).status_code, 200)
        self.assertNotEqual(self.browser.cookies[COOKIE], token)
        self.store.change_password("作者", "new invented password")
        self.assertIsNone(self.browser.get(STATUS).json()["user"])
        self.assertEqual(login(self.browser).status_code, 401)
        self.assertEqual(login(self.browser, password="new invented password").status_code, 200)

    def add_book(self, title: str) -> tuple[str, str]:
        book = self.browser.post("/api/novels", headers=ORIGIN, json={
            "title": title, "genre": "幻想", "cover": "moon", "target": 80000,
            "description": "内部笔记，不能进入阅读页",
        })
        self.assertEqual(book.status_code, 201, book.text)
        novel_id = book.json()["id"]
        chapter = self.browser.post(f"/api/novels/{novel_id}/chapters", headers=ORIGIN, json={
            "title": title + "开篇", "content": title + "正文",
        })
        self.assertEqual(chapter.status_code, 201, chapter.text)
        return novel_id, chapter.json()["id"]

    def test_reader_has_only_granted_manuscripts_and_no_workspace_api_access(self):
        self.store.initialize("作者", PASSWORD)
        self.assertEqual(login(self.browser).status_code, 200)
        book, chapter = self.add_book("共享")
        other, private = self.add_book("私有")
        original = self.browser.get(f"/api/novels/{book}").json()["chapters"][0]
        self.assertEqual(self.browser.get(f"/api/novels/{book}/backup").status_code, 200)
        self.assertEqual(self.browser.post(LOGOUT, headers=ORIGIN).status_code, 200)
        self.store.set_reader("读者", [book], new_password=PASSWORD)
        self.assertEqual(login(self.browser, "读者").json()["user"]["role"], "reader")
        self.assertEqual(self.browser.get(LIBRARY).json(), [
            {"id": book, "title": "共享", "chapters": [
                {"id": original["id"], "title": original["title"]},
                {"id": chapter, "title": "共享开篇"},
            ]},
        ])
        readable = self.browser.get(CHAPTER, params={"novel_id": book, "chapter_id": chapter})
        self.assertEqual(readable.json(), {"id": chapter, "title": "共享开篇", "content": "共享正文"})
        for novel_id, chapter_id in ((other, private), (book, private), (other, chapter), ("", "")):
            response = self.browser.get(CHAPTER, params={"novel_id": novel_id, "chapter_id": chapter_id})
            self.assertEqual(response.status_code, 404)
            self.assertNotIn("私有", response.text)
        # Normal browsers do not send a Path=/api cookie to the API schema.
        self.assertEqual(self.browser.get("/openapi.json").status_code, 401)
        schema = self.browser.get("/openapi.json", headers={
            "Cookie": f"{COOKIE}={self.browser.cookies[COOKIE]}",
        })
        self.assertEqual(schema.status_code, 403)
        for method, path in (
            ("GET", "/api/bootstrap"), ("GET", "/api/profile"),
            ("GET", "/api/agent-studio/providers"), ("GET", "/api/runs/1"),
            ("GET", f"/api/novels/{other}"), ("GET", f"/api/novels/{book}"),
            ("GET", f"/api/novels/{book}/backup"), ("POST", "/api/backups/restore"),
            ("POST", "/api/settings/test"), ("PUT", "/api/settings"), ("POST", "/api/runs"),
            ("DELETE", f"/api/novels/{book}"), ("PATCH", f"/api/chapters/{chapter}"),
            ("POST", LIBRARY), ("GET", LIBRARY + "/"), ("GET", "/api/future-feature"),
        ):
            with self.subTest(path=path, method=method):
                result = self.browser.request(method, path, headers=ORIGIN)
                self.assertEqual(result.status_code, 403)
        with self.assertRaises(ValueError):
            self.store.set_reader("读者", [other, "missing"])
        self.assertEqual(self.browser.get(LIBRARY).json()[0]["id"], book)
        self.store.set_reader("读者", [other])
        self.assertEqual(self.browser.get(LIBRARY).status_code, 401)
        self.assertEqual(login(self.browser, "读者").status_code, 200)
        self.assertEqual(self.browser.get(LIBRARY).json()[0]["id"], other)
        with main.database() as db:
            db.execute("UPDATE novels SET created_at = 'replacement' WHERE id = ?", (other,))
        self.assertEqual(self.browser.get(LIBRARY).json(), [])
        self.store.remove_reader("读者")
        self.assertEqual(self.browser.get(LIBRARY).status_code, 401)

    def test_cli_uses_matching_database_and_cannot_replace_owner(self):
        book, _ = self.add_book("读者样书")

        def cli(*args: str, expected: int = 0) -> str:
            output = io.StringIO()
            with redirect_stderr(output), redirect_stdout(output), patch(
                "getpass.getpass", side_effect=[PASSWORD, PASSWORD]
            ):
                self.assertEqual(configure(list(args)), expected)
            self.assertNotIn(PASSWORD, output.getvalue())
            return output.getvalue()

        cli("init", "owner")
        self.assertTrue(self.store.enabled())
        cli("init", "other", expected=1)
        self.assertIn(book, cli("projects"))
        cli("add-reader", "guest", "--novel", book)
        self.assertEqual(login(self.browser, "guest").status_code, 200)
        self.assertEqual(self.browser.get(LIBRARY).json()[0]["id"], book)
        cli("access", "guest", "--clear")
        self.assertEqual(self.browser.get(LIBRARY).status_code, 401)
        cli("passwd", "guest")
        cli("remove-reader", "guest")
        cli("remove-reader", "owner", expected=1)
        self.assertEqual(login(self.browser, "owner").status_code, 200)

    def test_two_reader_sessions_keep_separate_grants_and_revocation(self):
        first, chapter = self.add_book("独立书架甲")
        second, other_chapter = self.add_book("独立书架乙")
        self.store.initialize("作者", PASSWORD)
        self.store.set_reader("甲", [first], new_password=PASSWORD)
        self.store.set_reader("乙", [second], new_password=PASSWORD)
        self.assertEqual(login(self.browser, "甲").status_code, 200)
        other = TestClient(main.app, base_url=HOST)
        self.addCleanup(other.close)
        self.assertEqual(login(other, "乙").status_code, 200)
        for client, granted, blocked, blocked_chapter in (
            (self.browser, first, second, other_chapter), (other, second, first, chapter)
        ):
            self.assertEqual([book["id"] for book in client.get(LIBRARY).json()], [granted])
            self.assertEqual(client.get(
                CHAPTER, params={"novel_id": blocked, "chapter_id": blocked_chapter}
            ).status_code, 404)
        self.store.set_reader("甲", [])
        self.assertEqual(self.browser.get(LIBRARY).status_code, 401)
        self.assertEqual(other.get(
            CHAPTER, params={"novel_id": second, "chapter_id": other_chapter}
        ).json()["content"], "独立书架乙正文")


class BoundaryTests(AuthFixture):
    def setUp(self):
        super().setUp()
        self.now = 1000.0
        self.store = Accounts(self.database, clock=lambda: self.now)
        self.store.initialize("作者", PASSWORD)

    def make_app(self, *, requests: int = 100, logins: int = 20) -> FastAPI:
        app = FastAPI()
        app.add_middleware(
            WorkspaceAccess, database=lambda: self.database, accounts=lambda _path: self.store,
            budget=RequestBudget(requests=requests, logins=logins, clock=lambda: self.now),
        )

        @app.post("/api/write")
        def write():
            return {"ok": True}

        return app

    def test_origins_direct_and_same_origin_next_rewrite(self):
        browser = self.client(self.make_app())
        for headers in (
            {}, {"Origin": "null"}, {"Origin": "https://untrusted.invalid"},
            {"Origin": "http://localhost:9101"}, {**ORIGIN, "Sec-Fetch-Site": "cross-site"},
            {"Host": "untrusted.invalid", "Origin": "http://untrusted.invalid"},
            {"X-Forwarded-Host": "untrusted.invalid", "Origin": "http://untrusted.invalid"},
            {"Origin": "http://localhost", "X-Forwarded-Host": "localhost:9101"},
        ):
            self.assertEqual(browser.post(LOGIN, headers=headers).status_code, 403)
        proxy = {"X-Forwarded-Host": "127.0.0.1:9101", "Origin": "http://127.0.0.1:9101",
                 "Sec-Fetch-Site": "same-origin"}
        self.assertEqual(browser.post(
            LOGIN, headers=proxy, json={"username": "作者", "password": PASSWORD},
        ).status_code, 200)
        self.assertEqual(browser.post("/api/write").status_code, 403)
        self.assertEqual(browser.post("/api/write", headers=proxy).status_code, 200)
        self.assertEqual(browser.post(LOGOUT, headers={"Origin": "null"}).status_code, 403)
        self.assertEqual(browser.get(STATUS, headers={"Sec-Fetch-Site": "cross-site"}).status_code, 403)
        self.assertEqual(browser.post(LOGOUT, headers=proxy).status_code, 200)

    def test_https_expiration_and_restart(self):
        client = self.client(self.make_app(), "https://localhost")
        logged_in = client.post(LOGIN, headers={"Origin": "https://localhost"},
                                json={"username": "作者", "password": PASSWORD})
        self.assertIn("Secure", logged_in.headers["set-cookie"])
        next_client = self.client(self.make_app(), "https://localhost")
        next_client.cookies.update(client.cookies)
        self.assertEqual(next_client.get(STATUS).json()["user"]["username"], "作者")
        self.now += SESSION_SECONDS
        self.assertIsNone(next_client.get(STATUS).json()["user"])
        self.assertEqual(next_client.post("/api/write", headers={"Origin": "https://localhost"}).status_code, 401)

    def test_malformed_requests_and_generic_login_failure(self):
        client = self.client(self.make_app())
        for data in ({}, {"username": "作者", "password": PASSWORD, "role": "owner"},
                     {"username": "作者", "password": PASSWORD * 20}, {"username": [], "password": 1}):
            response = client.post(LOGIN, json=data, headers=ORIGIN)
            self.assertEqual(response.status_code, 422)
            self.assertNotIn(PASSWORD, response.text)
        self.assertEqual(client.post(LOGIN, data={"username": "作者"}, headers=ORIGIN).status_code, 415)
        self.assertEqual(client.post(
            LOGIN, content=iter([b"x" * 2100] * 2), headers={**ORIGIN, "Content-Type": "application/json"},
        ).status_code, 413)
        invalid = login(client, "作者", "wrong")
        unknown = login(client, "unknown")
        self.assertEqual(invalid.status_code, 401)
        self.assertEqual(unknown.status_code, 401)
        self.assertEqual(invalid.json()["detail"], unknown.json()["detail"])
        self.assertNotIn(COOKIE, client.cookies)

    def test_rate_limit_has_separate_login_and_request_windows(self):
        browser = self.client(self.make_app(logins=1, requests=3))
        self.assertEqual(login(browser, "unknown").status_code, 401)
        limited = login(browser)
        self.assertEqual(limited.status_code, 429)
        self.assertEqual(limited.headers["Retry-After"], "60")
        self.assertEqual(browser.get(STATUS).status_code, 200)
        self.now += 30.5
        self.assertEqual(browser.get(STATUS).headers["Retry-After"], "30")
        self.now += 29.5
        self.assertEqual(login(browser).status_code, 200)

    def test_corrupt_or_lost_account_store_does_not_reopen_active_workspace(self):
        browser = self.client(self.make_app())
        self.assertTrue(browser.get(STATUS).json()["enabled"])
        self.store.path.unlink()
        self.assertEqual(browser.get(STATUS).status_code, 503)
        self.assertFalse(self.store.path.exists())
        self.store.directory.rmdir()
        self.assertEqual(browser.post("/api/write", headers=ORIGIN).status_code, 503)
        with patch.dict(os.environ, {"NOVELOS_REQUIRE_AUTH": "1"}):
            self.assertEqual(self.client(self.make_app()).get(STATUS).status_code, 503)

    def test_local_admin_validates_password_and_rejects_duplicate_owner(self):
        unused = Accounts(self.root / "not-initialized.db")
        with self.assertRaises(ValueError):
            unused.initialize("作者", "short")
        self.assertFalse(unused.enabled())
        with self.assertRaises(FileExistsError):
            self.store.initialize("other", PASSWORD)
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.set_reader("作者", [], new_password=PASSWORD)
        with self.assertRaises(ValueError):
            self.store.set_reader("作者", [])
        if os.name == "posix":
            self.assertEqual(self.store.directory.stat().st_mode & 0o777, 0o700)
            self.assertEqual(self.store.path.stat().st_mode & 0o777, 0o600)
            self.store.path.chmod(0o644)
            self.assertEqual(self.client(self.make_app()).get(STATUS).status_code, 503)
