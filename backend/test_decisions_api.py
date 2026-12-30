import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import main
from backend.app.models import Proposal, Run, Task
from backend.app.repositories.writing import AuditRepository


def decision(**changes):
    return {
        "title": "渡口的去留", "original_content": "旧码头仍在。", "suggested_content": "改走北门。",
        "reason": "避开涨潮时段", "author_decision": "保留渡船", "status": "rejected", "links": [], **changes,
    }


def link(kind, identifier):
    return {"target_type": kind, "target_id": identifier}


class DecisionApiTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(main, "DATABASE", root / "decisions.sqlite3"))
        stack.enter_context(patch.object(main, "WORKERS", set()))
        stack.enter_context(patch("backend.app.core.secrets.LOCAL_ENV_FILE", root / "unused"))
        for method in ("get_for_reference", "set_for_reference", "delete_for_reference"):
            store = stack.enter_context(patch.object(main.SECRET_STORE, method, side_effect=AssertionError("禁止访问密钥")))
            stack.callback(store.assert_not_called)
        self.client = stack.enter_context(TestClient(main.app, raise_server_exceptions=False))
        novel = self.request("POST", "/api/novels", 201, json={"title": "河岸"})
        self.novel_id = novel["id"]
        self.base = f"/api/novels/{self.novel_id}"
        self.url = self.base + "/decisions"
        self.chapter = link("chapter", novel["last_chapter_id"])

    def request(self, method, url, expected=200, **options):
        response = self.client.request(method, url, **options)
        self.assertEqual(response.status_code, expected, f"{method} {url}: {response.text}")
        if expected != 204:
            return response.json()

    def create(self, **changes):
        return self.request("POST", self.url, 201, json=decision(**changes))

    def read(self, **params):
        page = self.request("GET", self.url, params=params)
        self.assertEqual(page["novel_id"], self.novel_id)
        return page

    def detail(self, record):
        return self.request("GET", f"{self.url}/{record['id']}")

    def supersede(self, record, expected=201, **changes):
        payload = decision(revision=record["revision"]) | changes
        return self.request("POST", f"{self.url}/{record['id']}/supersede", expected, json=payload)

    def make_targets(self, novel_id):
        base = f"/api/novels/{novel_id}"
        chapter = self.request("GET", base)["chapters"][0]
        character = self.request("POST", base + "/entities", 201, json={"name": "林舟", "content": "摆渡人"})
        node = self.request("POST", base + "/plot-nodes", 201, json={"title": "涨潮", "kind": "转折"})
        stamp = main.now()
        task = Task(id=main.identifier("task"), role="writer", position=0, status="completed", output="北门见。")
        with main.unit_of_work() as work:
            work.session.add(Run(
                id=main.identifier("run"), novel_id=novel_id, prompt="过河", mode="model", status="completed",
                created_at=stamp, updated_at=stamp, tasks=[task],
            ))
            work.session.flush()
            proposal = Proposal(
                id=main.identifier("proposal"), novel_id=novel_id, chapter_id=chapter["id"], task_id=task.id,
                agent_name="作者助手", title="更换路线", original_content=chapter["content"], suggested_content=task.output,
                base_revision=chapter["revision"], created_at=stamp, updated_at=stamp,
            )
            work.session.add(proposal)
        return [
            link("character", character["id"]) | {"title": character["name"]},
            link("chapter", chapter["id"]) | {"title": chapter["title"]},
            link("plot_node", node["id"]) | {"title": node["title"]},
            link("proposal", proposal.id) | {"title": proposal.title},
        ]

    def stored(self):
        with main.database() as connection:
            records = connection.execute("SELECT id FROM decision_records ORDER BY id").fetchall()
            links = connection.execute("SELECT * FROM decision_links ORDER BY decision_id, target_type, target_id").fetchall()
            events = connection.execute("""
                SELECT action, target_id, details FROM audit_events WHERE target_type='decision' ORDER BY id
            """).fetchall()
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
        return [row[0] for row in records], [dict(row) for row in links], [dict(row) for row in events]

    def test_manual_decision_preserves_text_and_only_detail_returns_bodies(self):
        self.assertEqual(self.read(), {"novel_id": self.novel_id, "items": [], "total": 0})
        payload = decision(title="  夜渡  ", reason=" 涨潮 ", author_decision=" 留船 ", original_content="  原文\n第二行  ")
        created = self.create(**payload)
        for key, value in (payload | {"title": "夜渡", "reason": "涨潮", "author_decision": "留船"}).items():
            self.assertEqual(created[key], value)
        self.assertEqual(created["novel_id"], self.novel_id)
        self.assertEqual((created["origin"], created["revision"], created["original_status"]), ("author", 1, "rejected"))
        self.assertIsNone(created["supersedes_id"])
        self.assertIsNone(created["superseded_by_id"])
        self.assertEqual(self.detail(created), created)
        summary, = self.read()["items"]
        self.assertEqual(summary, {key: value for key, value in created.items()
                                   if key not in ("original_content", "suggested_content")})
        self.assertEqual(self.create(original_content="")["original_content"], "")
        self.assertEqual(self.create(suggested_content="")["suggested_content"], "")
        self.request("GET", self.url + "/unknown", 404)

    def test_search_is_literal_across_fields_and_paging_has_a_stable_tie_break(self):
        with patch.object(main, "now", return_value="2026-03-01T00:00:00+00:00"):
            first = self.create(title="夜航 Atlas", reason="暴雨", author_decision="保留原稿",
                                original_content="船舱中", suggested_content='运力 90%_"甲"', status="accepted")
            second = self.create(title="夜航乙", suggested_content="运力 90XY甲", status="revised")
        with patch.object(main, "now", return_value="2026-03-02T00:00:00+00:00"):
            third = self.create(title="夜航丙", links=[self.chapter])
        for query in ("  aTLas ", "暴雨", "原稿", "船舱", '%_"甲"', "%", "_"):
            with self.subTest(query=query):
                result = self.read(q=query)
                self.assertEqual((result["total"], [row["id"] for row in result["items"]]), (1, [first["id"]]))
        ordered = [third["id"], *sorted([first["id"], second["id"]], reverse=True)]
        for offset in range(4):
            page = self.read(q="夜航", limit=1, offset=offset)
            self.assertEqual(page["total"], 3)
            self.assertEqual([row["id"] for row in page["items"]], ordered[offset:offset + 1])
        self.assertEqual(self.read(q="夜航", status="revised")["items"][0]["id"], second["id"])
        self.assertEqual(self.read(q="暴雨", status="rejected")["total"], 0)
        self.assertEqual(self.read(q="  ")["total"], 3)

    def test_all_four_link_types_and_filters_count_each_decision_once(self):
        targets = self.make_targets(self.novel_id)
        self.assertCountEqual(self.request("GET", self.url + "/targets")["items"], targets)
        links = [link(item["target_type"], item["target_id"]) for item in targets]
        extra = self.request("POST", self.base + "/chapters", 201, json={"title": "第二章"})
        another = link("chapter", extra["id"])
        record = self.create(links=links + [another])
        self.create(links=[another], status="accepted")
        self.assertCountEqual(record["links"], targets + [another | {"title": extra["title"]}])
        self.assertEqual(self.detail(record), record)
        self.assertEqual(self.read(target_type="chapter")["total"], 2)
        self.assertEqual(self.read(**another)["total"], 2)
        self.assertEqual(self.read(target_type="chapter", target_id="unknown")["total"], 0)
        for target in links:
            with self.subTest(target=target):
                page = self.read(**target, q="涨潮", status="rejected", limit=1)
                self.assertEqual(page["total"], 1)
                self.assertEqual(page["items"][0]["id"], record["id"])
                self.assertEqual(page["items"][0]["links"], record["links"])
                self.assertEqual(self.read(**target, status="accepted")["total"], 0)

    def test_invalid_input_wrong_target_kinds_and_duplicate_links_leave_no_records(self):
        place = self.request("POST", self.base + "/entities", 201, json={"name": "渡口", "kind": "地点", "content": "河岸"})
        targets = self.request("GET", self.url + "/targets")["items"]
        self.assertEqual([target["target_type"] for target in targets if target["target_id"] == place["id"]], ["world"])
        for invalid in (
            {"title": " "}, {"reason": "\t"}, {"author_decision": ""}, {"status": "superseded"}, {"origin": "proposal"},
            {"original_content": " ", "suggested_content": "\n"}, {"suggested_content": "有\x00空字符"}, {"title": 42},
            {"links": [link("character", place["id"])]}, {"links": [link("plot_node", self.chapter["target_id"])]},
            {"links": [link("entity", place["id"])]}, {"links": [self.chapter, link("chapter", "missing")]},
            {"links": [self.chapter, link("chapter", " " + self.chapter["target_id"])]},
            {"links": [link("chapter", " ")]}, {"links": [link("chapter", str(index)) for index in range(51)]},
        ):
            with self.subTest(invalid=invalid):
                self.request("POST", self.url, 422, json=decision(**invalid))
        for params in (
            {"limit": 0}, {"limit": 101}, {"offset": -1}, {"offset": 2**53}, {"q": "\x00"}, {"q": "词" * 121},
            {"status": "pending"}, {"target_type": "entity"}, {"target_id": self.chapter["target_id"]},
            {"target_type": "chapter", "target_id": " "}, {"target_type": "character", "target_id": "\x00"},
        ):
            with self.subTest(params=params):
                self.request("GET", self.url, 422, params=params)
        self.assertEqual(self.stored(), ([], [], []))

    def test_deleted_target_preserves_history_but_cannot_be_linked_again(self):
        character = self.request("POST", self.base + "/entities", 201, json={"name": "船长", "content": "掌舵"})
        target = link("character", character["id"])
        original = self.create(links=[target, self.chapter])
        self.request("DELETE", f"/api/entities/{character['id']}", 204)
        current = self.detail(original)
        self.assertIn(target | {"title": None}, current["links"])
        self.assertEqual(current["original_content"], original["original_content"])
        self.assertEqual(self.read(**target)["items"][0]["links"], current["links"])
        choices = self.request("GET", self.url + "/targets")["items"]
        self.assertNotIn(character["id"], [item["target_id"] for item in choices])
        self.request("POST", self.url, 422, json=decision(links=[target]))
        self.supersede(original, 422, links=[target])
        self.assertEqual(self.detail(original), current)
        self.assertEqual(self.read()["total"], 1)

    def test_other_novels_cannot_read_link_or_supersede_decisions(self):
        other = self.request("POST", "/api/novels", 201, json={"title": "另一部作品"})
        other_url = f"/api/novels/{other['id']}/decisions"
        targets = self.make_targets(other["id"])
        links = [link(item["target_type"], item["target_id"]) for item in targets]
        private = self.request("POST", other_url, 201, json=decision(title="另一部的专属决策", links=links))
        self.create(links=[self.chapter])
        self.assertEqual(self.read()["total"], 1)
        self.assertEqual(self.read(q="专属决策")["total"], 0)
        choices = self.request("GET", self.url + "/targets")["items"]
        self.assertTrue({item["target_id"] for item in choices}.isdisjoint(item["target_id"] for item in targets))
        for target in links:
            with self.subTest(target=target):
                self.assertEqual(self.read(**target)["total"], 0)
                self.request("POST", self.url, 422, json=decision(links=[self.chapter, target]))
        self.request("GET", f"{self.url}/{private['id']}", 404)
        self.supersede(private, 404)
        self.assertEqual(self.request("GET", f"{other_url}/{private['id']}"), private)
        self.assertEqual(self.read()["total"], 1)
        missing = "/api/novels/missing/decisions"
        self.request("GET", missing, 404)
        self.request("GET", missing + "/targets", 404)
        self.request("POST", missing, 404, json=decision())

    def test_supersession_chain_retains_original_outcomes_links_and_bodies(self):
        first = self.create(links=[self.chapter])
        url = f"{self.url}/{first['id']}/supersede"
        self.request("POST", url, 422, json=decision())
        for revision in (True, 0, "1", 2**53):
            self.supersede(first, 422, revision=revision)
        self.supersede(first, 409, revision=2)
        self.assertEqual(self.detail(first), first)
        second = self.supersede(first, status="revised", suggested_content="夜里开船。")
        third = self.supersede(second, status="accepted", suggested_content="清晨开船。", links=[self.chapter])
        for previous, successor in ((first, second), (second, third)):
            current = self.detail(previous)
            self.assertEqual(current, previous | {
                "status": "superseded", "revision": 2, "superseded_by_id": successor["id"],
                "updated_at": successor["created_at"],
            })
            self.assertEqual(successor["supersedes_id"], previous["id"])
            self.supersede(previous, 409)
            self.supersede(current, 409)
        self.assertEqual(self.detail(third), third)
        self.assertEqual((third["revision"], third["status"], third["superseded_by_id"]), (1, "accepted", None))
        self.assertEqual(second["links"], [])
        self.assertEqual(self.read(status="superseded")["total"], 2)
        self.assertEqual(self.read(status="rejected")["total"], 0)
        self.assertEqual(self.read(**self.chapter)["total"], 2)
        self.assertEqual(self.read()["total"], 3)

    def test_two_simultaneous_replacements_have_one_winner_and_one_conflict(self):
        first = self.create()
        barrier = Barrier(2)

        def replace(title):
            barrier.wait(timeout=5)
            return self.client.post(f"{self.url}/{first['id']}/supersede", json=decision(
                title=title, revision=first["revision"], status="accepted", links=[self.chapter],
            ))

        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [pool.submit(replace, title) for title in ("方案甲", "方案乙")]
            responses = [job.result(timeout=20) for job in jobs]
        self.assertCountEqual([response.status_code for response in responses], [201, 409])
        winner = next(response.json() for response in responses if response.status_code == 201)
        loser = next(response.json() for response in responses if response.status_code == 409)
        self.assertEqual(loser["error"]["code"], "http_409")
        self.assertEqual(self.detail(first)["superseded_by_id"], winner["id"])
        self.assertEqual(self.detail(winner)["supersedes_id"], first["id"])
        records, links, events = self.stored()
        self.assertCountEqual(records, [first["id"], winner["id"]])
        self.assertEqual(links, [self.chapter | {"decision_id": winner["id"], "novel_id": self.novel_id}])
        self.assertCountEqual([(item["action"], item["target_id"]) for item in events], [
            ("decision.created", first["id"]), ("decision.created", winner["id"]), ("decision.superseded", first["id"]),
        ])
        superseded = next(item for item in events if item["action"] == "decision.superseded")
        self.assertEqual(json.loads(superseded["details"])["replacement_id"], winner["id"])

    def test_audit_failure_rolls_back_creation_and_both_sides_of_replacement(self):
        original_audit = AuditRepository.record
        failed_writes = []

        def fail_after_write(repository, action, *args, **kwargs):
            original_audit(repository, action, *args, **kwargs)
            if action == failing_action:
                repository.session.flush()
                failed_writes.append(action)
                raise RuntimeError("模拟审计故障")

        failing_action = "decision.created"
        with patch.object(AuditRepository, "record", fail_after_write), self.assertLogs("novelos.errors", level="ERROR"):
            failure = self.request("POST", self.url, 500, json=decision(links=[self.chapter]))
        self.assertEqual(failure["error"]["code"], "internal_error")
        self.assertEqual(self.stored(), ([], [], []))
        first = self.create(links=[self.chapter])
        before = self.stored()
        failing_action = "decision.superseded"
        with patch.object(AuditRepository, "record", fail_after_write), self.assertLogs("novelos.errors", level="ERROR"):
            self.supersede(first, 500, status="accepted", links=[self.chapter])
        self.assertEqual(failed_writes, ["decision.created", "decision.superseded"])
        self.assertEqual(self.stored(), before)
        self.assertEqual(self.detail(first), first)
        self.assertEqual(self.supersede(first, status="accepted")["supersedes_id"], first["id"])

    def test_deleting_novel_cascades_through_linked_chain_only_in_that_novel(self):
        first = self.create(links=[self.chapter])
        self.supersede(first, status="accepted", links=[self.chapter])
        other = self.request("POST", "/api/novels", 201, json={"title": "另一部作品"})
        other_url = f"/api/novels/{other['id']}/decisions"
        other_link = link("chapter", other["last_chapter_id"])
        remaining = self.request("POST", other_url, 201, json=decision(links=[other_link]))
        self.assertEqual(self.read(**self.chapter)["total"], 2)
        self.request("DELETE", self.base, 204)
        self.request("GET", self.url, 404)
        self.request("GET", f"{self.url}/{first['id']}", 404)
        records, links, _events = self.stored()
        self.assertEqual(records, [remaining["id"]])
        self.assertEqual(links, [other_link | {"decision_id": remaining["id"], "novel_id": other["id"]}])
        self.assertEqual(self.request("GET", f"{other_url}/{remaining['id']}"), remaining)


if __name__ == "__main__":
    unittest.main()
