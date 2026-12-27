import base64
import json
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import select

from backend import main
from backend.app.models import AuditEvent


def document(**changes):
    return {
        "title": "灯塔口述史", "source": "船员访谈", "category": "航海", "tags": ["口述", "灯塔"],
        "status": "external", "content": "  🌊夜航\n守灯人点亮🧭信号灯。\n潮汐转向。  \n", **changes,
    }


def edit(detail, **changes):
    return {key: detail[key] for key in document()} | {"revision": detail["revision"]} | changes


def citation(detail, quote, *, note="原始摘录", target_type=None, target_id=None):
    start = detail["content"].index(quote)
    return {
        "revision": detail["revision"], "start": start, "end": start + len(quote), "quote": quote,
        "note": note, "target_type": target_type, "target_id": target_id,
    }


class ResearchApiTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(main, "DATABASE", root / "research.sqlite3"))
        stack.enter_context(patch.object(main, "WORKERS", set()))
        stack.enter_context(patch("backend.app.core.secrets.LOCAL_ENV_FILE", root / "unused"))
        for method in ("get_for_reference", "set_for_reference", "delete_for_reference"):
            store = stack.enter_context(patch.object(main.SECRET_STORE, method, side_effect=AssertionError("禁止访问密钥")))
            stack.callback(store.assert_not_called)
        self.client = stack.enter_context(TestClient(main.app))
        self.novel = self.request("POST", "/api/novels", 201, json={"title": "海上来信"})
        self.base = f"/api/novels/{self.novel['id']}"
        self.url = self.base + "/research"

    def request(self, method, url, expected=200, **options):
        response = self.client.request(method, url, **options)
        statuses = expected if isinstance(expected, tuple) else (expected,)
        self.assertIn(response.status_code, statuses, f"{method} {url}: {response.text}")
        if response.is_success and response.status_code != 204:
            return response.json()

    def create(self, **changes):
        return self.request("POST", self.url, 201, json=document(**changes))

    def read(self, **params):
        result = self.request("GET", self.url, params=params)
        self.assertEqual(result["novel_id"], self.novel["id"])
        self.assertIn(result["engine"], ("fts5", "substring") if params.get("q") else ("all",))
        return result

    def add_citation(self, detail, quote, **options):
        payload = citation(detail, quote, **options)
        updated = self.request("POST", f"{self.url}/{detail['id']}/citations", (200, 201), json=payload)
        self.assertEqual(updated["revision"], detail["revision"] + 1)
        previous = {item["id"] for item in detail["citations"]}
        self.assertEqual(len(updated["citations"]), len(previous) + 1)
        added, = [item for item in updated["citations"] if item["id"] not in previous]
        self.assertTrue(added["id"] and added["created_at"])
        self.assertIs(added["stale"], False)
        self.assertEqual(added["source_revision"], detail["revision"])
        for key in ("start", "end", "quote", "note", "target_type", "target_id"):
            self.assertEqual(added[key], payload[key])
        return updated, added

    def test_create_edit_and_read_keep_original_text_and_separate_summaries(self):
        created = self.create()
        url = f"{self.url}/{created['id']}"
        self.assertTrue(created["id"] and created["created_at"] and created["updated_at"])
        self.assertEqual(created, document() | {
            "novel_id": self.novel["id"], "id": created["id"], "revision": 1, "format": "note",
            "created_at": created["created_at"], "updated_at": created["updated_at"], "citations": [],
        })
        self.assertEqual(self.request("GET", url), created)
        changes = edit(created, title="修订访谈", source="馆藏手记", category="地方志", tags=["港口"],
                       status="pending", content="\n  新的记录 🐋\r\n第二行\t  ")
        updated = self.request("PUT", url, json=changes)
        self.assertEqual(updated, created | changes | {"revision": 2, "updated_at": updated["updated_at"]})
        self.assertEqual(self.request("GET", url), updated)
        summary, = self.read()["items"]
        self.assertIn("新的记录", summary["excerpt"])
        metadata = {key: value for key, value in updated.items() if key not in ("content", "citations")}
        self.assertEqual(summary, metadata | {"excerpt": summary["excerpt"], "citation_count": 0})

    def test_search_facets_filter_combinations_and_pagination(self):
        first = self.create(content="白鲸经过北部航道。")
        second = self.create(title="航行日志", tags=["灯塔史"], status="pending", content="北部航道结冰。")
        third = self.create(title="旧城照片", category="地方志", tags=["灯塔"], content="旧码头的街道。")
        listing = self.read()
        self.assertEqual(listing["total"], 3)
        self.assertCountEqual(listing["categories"], ["航海", "地方志"])
        self.assertCountEqual(listing["tags"], ["口述", "灯塔", "灯塔史"])
        for params, expected in (
            ({"q": "北部航道"}, [first, second]), ({"q": "白鲸"}, [first]),
            ({"q": "不存在的资料"}, []), ({"category": "地方志"}, [third]),
            ({"tag": "灯塔"}, [first, third]), ({"status": "pending"}, [second]),
            ({"q": "北部航道", "category": "航海", "tag": "灯塔", "status": "external"}, [first]),
            ({"q": "北部航道", "category": "地方志"}, []),
        ):
            with self.subTest(params=params):
                result = self.read(**params)
                self.assertEqual(result["total"], len(expected))
                self.assertCountEqual([item["id"] for item in result["items"]], [item["id"] for item in expected])
        for offset in (0, 2):
            page = self.read(limit=2, offset=offset)
            self.assertEqual(page["total"], 3)
            self.assertEqual(page["items"], listing["items"][offset:offset + 2])

    def test_extraction_is_only_a_preview_until_the_author_saves(self):
        text = "  # 北港调查\n\n夜航记录 🌙  \n"
        preview = self.request("POST", self.url + "/extract", json={
            "filename": "航线.MD", "data_base64": base64.b64encode(text.encode("utf-8-sig")).decode("ascii"),
        })
        self.assertEqual(preview, {"format": "md", "content": text})
        self.assertEqual(self.read()["total"], 0)
        self.assertEqual(self.read(q="北港调查")["items"], [])
        saved = self.create(**preview)
        self.assertEqual(self.read()["total"], 1)
        summary, = self.read(q="北港调查")["items"]
        self.assertEqual((summary["id"], summary["format"]), (saved["id"], "md"))
        url = f"{self.url}/{saved['id']}"
        self.assertEqual(self.request("GET", url)["content"], text)
        self.assertEqual(self.request("PUT", url, json=edit(saved, title="核对航线"))["format"], "md")

    def test_targets_unicode_quotes_and_deleted_target_preserve_history(self):
        chapter = self.request("POST", self.base + "/chapters", 201, json={"title": "初航"})
        entity = self.request("POST", self.base + "/entities", 201, json={"name": "阿潮", "content": "守灯人"})
        node = self.request("POST", self.base + "/plot-nodes", 201, json={"title": "迷航", "kind": "转折"})
        targets = self.request("GET", self.url + "/targets")["items"]
        choices = {(item["target_type"], item["target_id"]): item for item in targets}
        detail = self.create()
        url = f"{self.url}/{detail['id']}"
        for kind, target, title, quote in (
            ("chapter", chapter, "初航", "夜航"), ("entity", entity, "阿潮", "守灯人"),
            ("plot_node", node, "迷航", "点亮🧭信号灯"),
        ):
            choice = choices[kind, target["id"]]
            self.assertEqual(choice["title"], title)
            self.assertEqual(choice["kind"], target.get("kind", "章节"))
            detail, added = self.add_citation(detail, quote, target_type=kind, target_id=target["id"])
            self.assertEqual(added["target_title"], title)
        self.assertEqual(self.request("GET", url), detail)
        self.assertEqual(self.read()["items"][0]["citation_count"], 3)
        self.request("DELETE", f"/api/entities/{entity['id']}", 204)
        current = self.request("GET", url)
        stale, = [item for item in current["citations"] if item["stale"]]
        self.assertEqual((stale["quote"], stale["note"], stale["target_id"]), ("守灯人", "原始摘录", entity["id"]))
        remaining = self.request("GET", self.url + "/targets")["items"]
        self.assertNotIn(entity["id"], [item["target_id"] for item in remaining])
        removed = self.request("DELETE", f"{url}/citations/{stale['id']}", params={"revision": current["revision"]})
        self.assertEqual(removed["revision"], current["revision"] + 1)
        self.assertEqual(removed["citations"], [item for item in current["citations"] if not item["stale"]])
        self.assertEqual(self.request("GET", url), removed)
        self.assertEqual(self.read()["items"][0]["citation_count"], 2)
        self.assertEqual(self.request("DELETE", url, params={"revision": removed["revision"]}), {"deleted": True})
        self.request("GET", url, 404)
        self.assertEqual(self.read()["total"], 0)

    def test_standalone_excerpt_becomes_stale_only_when_its_text_moves(self):
        detail = self.create()
        url = f"{self.url}/{detail['id']}"
        quote = "夜航\n守灯人点亮🧭"
        mismatch = citation(detail, quote) | {"quote": quote.replace("夜", "日")}
        self.request("POST", url + "/citations", 422, json=mismatch)
        self.assertEqual(self.request("GET", url), detail)
        cited, added = self.add_citation(detail, quote)
        self.assertIsNone(added["target_title"])
        renamed = self.request("PUT", url, json=edit(cited, title="校订标题"))
        self.assertEqual(renamed["citations"], [added])
        moved = self.request("PUT", url, json=edit(renamed, content="补记：" + detail["content"]))
        self.assertEqual(moved["citations"], [added | {"stale": True}])
        self.assertEqual(self.request("GET", url), moved)

    def test_old_revision_cannot_change_document_or_citations(self):
        original = self.create()
        url = f"{self.url}/{original['id']}"
        cited, added = self.add_citation(original, "夜航")
        stale = {"revision": original["revision"]}
        self.request("PUT", url, 409, json=edit(original, title="过期修改"))
        self.request("POST", url + "/citations", 409, json=citation(original, "潮汐"))
        self.request("DELETE", f"{url}/citations/{added['id']}", 409, params=stale)
        self.request("DELETE", url, 409, params=stale)
        self.assertEqual(self.request("GET", url), cited)

    def test_other_novel_cannot_read_mutate_or_link_private_research(self):
        other = self.request("POST", "/api/novels", 201, json={"title": "另一部作品"})
        other_url = f"/api/novels/{other['id']}/research"
        detail, added = self.add_citation(self.create(), "夜航")
        for params in ({}, {"q": "信号灯"}):
            listing = self.request("GET", other_url, params=params)
            self.assertEqual(listing["novel_id"], other["id"])
            self.assertEqual(listing["total"], 0)
            for key in ("items", "categories", "tags"):
                self.assertEqual(listing[key], [])
        targets = self.request("GET", other_url + "/targets")["items"]
        self.assertNotIn(self.novel["last_chapter_id"], [item["target_id"] for item in targets])
        foreign = f"{other_url}/{detail['id']}"
        self.request("GET", foreign, 404)
        self.request("PUT", foreign, 404, json=edit(detail, title="不能越界修改"))
        self.request("POST", foreign + "/citations", 404, json=citation(detail, "潮汐"))
        revision = {"revision": detail["revision"]}
        self.request("DELETE", f"{foreign}/citations/{added['id']}", 404, params=revision)
        self.request("DELETE", foreign, 404, params=revision)
        url = f"{self.url}/{detail['id']}"
        cross_link = citation(detail, "潮汐", target_type="chapter", target_id=other["last_chapter_id"])
        self.request("POST", url + "/citations", 404, json=cross_link)
        other_doc = self.request("POST", other_url, 201, json=document(title="其他作品笔记", content="山间纪事"))
        other_doc_url = f"{other_url}/{other_doc['id']}"
        self.request("DELETE", f"{other_doc_url}/citations/{added['id']}", 404,
                     params={"revision": other_doc["revision"]})
        self.assertEqual(self.request("GET", other_doc_url), other_doc)
        self.assertEqual(self.request("GET", url), detail)

    def test_research_never_promotes_itself_to_canon_or_changes_the_manuscript(self):
        entity = self.request("POST", self.base + "/entities", 201, json={
            "name": "阿潮", "content": "原有正式设定", "status": "已确认",
        })
        before = self.request("GET", self.base)
        self.request("POST", self.url, 422, json=document(status="canon"))
        linked, _ = self.add_citation(self.create(), "守灯人", target_type="entity", target_id=entity["id"])
        url = f"{self.url}/{linked['id']}"
        pending = self.request("PUT", url, json=edit(linked, status="pending"))
        self.request("PUT", url, 422, json=edit(pending, status="canon"))
        self.assertEqual(self.request("GET", url)["status"], "pending")
        self.assertEqual(self.read()["total"], 1)
        after = self.request("GET", self.base)
        self.assertEqual(after["entities"], before["entities"])
        self.assertEqual(after["chapters"], before["chapters"])

    def test_audit_records_research_actions_but_no_source_text_quotes_or_notes(self):
        created = self.create(content="PRIVATE_ORIGINAL")
        url = f"{self.url}/{created['id']}"
        edited = self.request("PUT", url, json=edit(created, content="PRIVATE_UPDATE\nPRIVATE_QUOTE"))
        cited, added = self.add_citation(edited, "PRIVATE_QUOTE", note="PRIVATE_NOTE")
        removed = self.request("DELETE", f"{url}/citations/{added['id']}", params={"revision": cited["revision"]})
        self.request("DELETE", url, params={"revision": removed["revision"]})
        with main.unit_of_work() as work:
            stored = work.session.scalars(select(AuditEvent)).all()
            self.assertNotIn("PRIVATE_", str([event.details for event in stored]))
            event_ids = {event.id for event in stored if event.target_type == "research_document"
                         and event.target_id == created["id"]}
        events = self.request("GET", "/api/audit-events", params={"novel_id": self.novel["id"]})
        self.assertNotIn("PRIVATE_", json.dumps(events))
        research = [event for event in events if event["target_type"] == "research_document"]
        self.assertEqual({event["id"] for event in research}, event_ids)
        self.assertCountEqual([event["action"] for event in research], [
            "research.created", "research.updated", "research.citation_added",
            "research.citation_removed", "research.deleted",
        ])
