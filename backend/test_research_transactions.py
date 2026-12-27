import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from backend import main
from backend.app.models import AuditEvent, Novel, ResearchCitation, ResearchDocument
from backend.app.repositories.writing import AuditRepository


class ResearchTransactions(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(main, "DATABASE", root / "library.sqlite3"))
        stack.enter_context(patch("backend.app.core.secrets.LOCAL_ENV_FILE", root / "unused"))
        self.client = stack.enter_context(TestClient(main.app))
        self.novel = self.client.post("/api/novels", json={"title": "临时研究项目"}).raise_for_status().json()
        self.base = f"/api/novels/{self.novel['id']}/research"
        self.fields = {"title": "观测记录", "content": "港湾潮汐记录🔭", "tags": ["潮汐史"]}
        self.saved = self.client.post(self.base, json=self.fields).raise_for_status().json()
        self.detail = f"{self.base}/{self.saved['id']}"
        self.quote = {"revision": 1, "start": 2, "end": 4, "quote": "潮汐"}

    def test_text_change_and_quote_compete_for_the_same_revision(self):
        barrier = threading.Barrier(2)

        def modify(method, url, payload):
            barrier.wait(timeout=10)
            return self.client.request(method, url, json=payload)

        with ThreadPoolExecutor(max_workers=2) as pool:
            edit = pool.submit(modify, "PUT", self.detail, self.fields | {"revision": 1, "content": "不同的记录"})
            cite = pool.submit(modify, "POST", self.detail + "/citations", self.quote)
            results = [edit.result(), cite.result()]
        self.assertEqual(sum(response.status_code == 409 for response in results), 1)
        winner, = [response.raise_for_status().json() for response in results if response.is_success]
        self.assertEqual(winner["revision"], 2)
        self.assertEqual(self.client.get(self.detail).json(), winner)
        self.assertEqual(bool(winner["citations"]), winner["content"] == self.saved["content"])
        with main.unit_of_work() as work:
            self.assertEqual(work.session.scalar(select(func.count()).select_from(AuditEvent).where(
                AuditEvent.target_id == self.saved["id"],
            )), 2)

    def test_invalid_link_and_failed_audit_roll_back_all_writes_and_search(self):
        bad = self.quote | {"target_type": "entity", "target_id": "missing"}
        self.assertEqual(self.client.post(self.detail + "/citations", json=bad).status_code, 404)
        self.assertEqual(self.client.delete(self.detail + "/citations/missing?revision=1").status_code, 404)
        with patch.object(AuditRepository, "record", side_effect=RuntimeError("audit unavailable")):
            with self.assertRaisesRegex(RuntimeError, "audit unavailable"):
                self.client.put(self.detail, json=self.fields | {"revision": 1, "content": "这段文字应回滚"})
            with self.assertRaisesRegex(RuntimeError, "audit unavailable"):
                self.client.post(self.detail + "/citations", json=self.quote)
        self.assertEqual(self.client.get(self.detail).json(), self.saved)
        self.assertEqual(self.client.get(self.base, params={"q": "应回滚"}).json()["total"], 0)
        self.assertEqual(self.client.get(self.base, params={"q": "港湾潮汐"}).json()["total"], 1)

    def test_document_deletion_and_novel_cascade_remove_only_owned_data(self):
        first = self.client.post(self.detail + "/citations", json=self.quote).raise_for_status().json()
        second = self.client.post(self.base, json=self.fields).raise_for_status().json()
        second_path = self.base + "/" + second["id"]
        self.assertEqual(self.client.delete(second_path + "/citations/" + first["citations"][0]["id"],
                                            params={"revision": 1}).status_code, 404)
        self.assertEqual(self.client.delete(second_path, params={"revision": 1}).json(), {"deleted": True})
        self.assertEqual(self.client.get(self.detail).json(), first)
        self.assertEqual(self.client.get(self.base, params={"q": "港湾潮汐"}).json()["total"], 1)
        with main.unit_of_work() as work:
            work.session.delete(work.session.get(Novel, self.novel["id"]))
        with main.unit_of_work() as work:
            for model in (ResearchDocument, ResearchCitation):
                self.assertEqual(work.session.scalar(select(func.count()).select_from(model)), 0)
        self.assertEqual(self.client.get(self.detail).status_code, 404)
        self.assertEqual(self.client.get(self.base).status_code, 404)

    def test_invalid_inputs_are_bounded_and_never_echo_excerpts(self):
        for fields in (
            {"title": "   "}, {"category": "\t"}, {"source": "字" * 501}, {"tags": [" "]},
            {"tags": ["标签"] * 17}, {"tags": ["字" * 41]}, {"content": "字" * 200001},
            {"content": "正文\0不允许"}, {"format": "rtf"}, {"novel_id": "override"},
        ):
            with self.subTest(field=list(fields)):
                response = self.client.post(self.base, json=self.fields | fields)
                self.assertEqual(response.status_code, 422)
                self.assertNotIn("港湾潮汐", response.text)
        for params in ({"limit": 101}, {"offset": -1}, {"q": "字" * 121}, {"status": "canon"}, {"q": "\x00"}):
            with self.subTest(params=params):
                self.assertEqual(self.client.get(self.base, params=params).status_code, 422)
        for extra in ({"start": -1}, {"revision": True}, {"target_type": "chapter"}, {"target_id": "bad"},
                      {"end": 2}, {"end": 2003, "quote": "字" * 2001}, {"note": "字" * 501}):
            with self.subTest(field=list(extra)):
                self.assertEqual(self.client.post(self.detail + "/citations", json=self.quote | extra).status_code, 422)
        self.assertEqual(self.client.get(self.detail).json(), self.saved)

    def test_extract_limits_before_parsing_or_persisting(self):
        with patch("backend.app.api.research.extract_research") as parse:
            for encoded, expected in (("{%invalid%}", 422), ("中文", 422), ("A" * 2_800_000, 413)):
                response = self.client.post(self.base + "/extract", json={"filename": "note.txt", "data_base64": encoded})
                self.assertEqual(response.status_code, expected)
                self.assertNotIn(encoded, response.text)
            parse.assert_not_called()
        raw = base64.b64encode(b"A" * (2 * 1024 * 1024 + 1)).decode()
        response = self.client.post(self.base + "/extract", json={"filename": "note.txt", "data_base64": raw})
        self.assertEqual(response.status_code, 413)
        self.assertEqual(self.client.get(self.base).json()["total"], 1)
