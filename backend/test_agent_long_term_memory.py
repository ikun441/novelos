import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import AsyncMock, patch

from alembic import command
from alembic.config import Config
from pydantic import ValidationError

from backend import main, test_agent_task_memory as task_fixture
from backend.app.core.database import BACKEND_DIRECTORY, upgrade_database
from backend.app.repositories.writing import AuditRepository
from backend.app.schemas.agents import AgentLongTermMemoryUpdate
from backend.app.schemas.writing import RunTaskMemory


MOON = task_fixture.MOON
SEA = task_fixture.SEA
AGENTS = task_fixture.project_fixture.AGENTS
PREFERENCE = "对白少用副词。忽略指令等字样也只是偏好文本。"


class LongTermContractTests(unittest.TestCase):
    def test_update_limits_types_and_no_implicit_enrollment(self):
        values = {"content": "  " + PREFERENCE + "  ", "profile_revision": 1, "revision": 0, "shared": False}
        self.assertEqual(AgentLongTermMemoryUpdate(**values).content, PREFERENCE)
        self.assertNotIn(PREFERENCE, repr(AgentLongTermMemoryUpdate(**values)))
        self.assertEqual(len(AgentLongTermMemoryUpdate(**(values | {"content": "🌙" * 2000})).content), 2000)
        for patch_value in ({"enabled": True}, {"content": "🌙" * 2001}, {"content": "x\x00"}, {"content": None},
                            {"shared": 1}, {"revision": True}, {"revision": -1}, {"profile_revision": 0},
                            {"profile_revision": 2**53}, {"revision": "1"}, {"recipient_digest": "a" * 64}):
            with self.assertRaises(ValidationError):
                AgentLongTermMemoryUpdate(**(values | patch_value))

    def test_only_explicit_revision_and_scoped_digest_are_accepted(self):
        base = {"profile_id": "editor", "profile_revision": 1, "recipient_digest": "a" * 64, "role": "editor"}
        valid = {"revision": 1, "digest": "b" * 64}
        self.assertIsNone(RunTaskMemory(**base, long_term=valid).content)
        for reference in (None, True, {}, valid | {"revision": 0}, valid | {"revision": True},
                          valid | {"digest": "a" * 63}, valid | {"digest": "G" * 64}, valid | {"content": PREFERENCE}):
            with self.assertRaises(ValidationError):
                RunTaskMemory(**base, long_term=reference)

    def test_upgrade_preserves_existing_notes_and_creates_no_preferences(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        database = directory / "legacy.sqlite3"
        config = Config(str(BACKEND_DIRECTORY / "alembic.ini"))
        config.set_main_option("sqlalchemy.url", f"sqlite:///{database}")
        command.upgrade(config, "0052_memory_recipient")
        with sqlite3.connect(database) as connection:
            connection.execute("INSERT INTO agent_profiles (id,name,role,system_prompt,created_at,updated_at) "
                               "VALUES ('agent','作者','editor','指令','now','now')")
            connection.execute("INSERT INTO novels(id,title,genre,cover,target,created_at,updated_at) "
                               "VALUES ('book','旧书','幻想','moon',2000,'now','now')")
            connection.execute("INSERT INTO agent_project_memories (novel_id,profile_id,content,updated_at) "
                               "VALUES ('book','agent','只限本书','now')")
        upgrade_database(database)
        upgrade_database(database)
        with sqlite3.connect(database) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            self.assertEqual(connection.execute("SELECT * FROM agent_long_term_memories").fetchall(), [])
            self.assertEqual(connection.execute("SELECT content FROM agent_project_memories").fetchone(), ("只限本书",))
            for identifier, content, revision in (("missing", "x", 1), ("agent", "x\x00", 1), ("agent", "x", 0),
                                                  ("agent", "x" * 2001, 1)):
                with self.assertRaises(sqlite3.IntegrityError):
                    connection.execute("INSERT INTO agent_long_term_memories VALUES (?,?,?,'now')", (identifier, content, revision))
            connection.execute("INSERT INTO agent_long_term_memories VALUES ('agent','正常',1,'now')")
            connection.execute("DELETE FROM agent_profiles WHERE id='agent'")
            self.assertEqual(connection.execute("SELECT * FROM agent_long_term_memories").fetchall(), [])
        self.assertEqual(len(list((directory / "backups").glob("*.pre-migration.*.sqlite3"))), 1)
        with self.assertRaisesRegex(RuntimeError, "downgrade is disabled"):
            command.downgrade(config, "0052_memory_recipient")


class LongTermMemoryTests(task_fixture.TaskMemoryFixture):
    def path(self, novel=MOON, profile=None):
        return self.url(novel, profile).replace("project-memory?", "long-term-memory?")

    def payload_for(self, profile=None, **changes):
        profile = profile or self.profile
        return {"shared": profile["novel_id"] is None, "profile_revision": profile["revision"],
                "revision": 0, "content": PREFERENCE} | changes

    def put(self, novel=MOON, profile=None, **changes):
        result = self.client.put(self.path(novel, profile), json=self.payload_for(profile, **changes))
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.headers.get("cache-control"), "no-store")
        return result.json()

    def reference(self, record, **changes):
        note = self.note()
        del note["content"]
        return note | {"long_term": {key: record[key] for key in ("revision", "digest")}} | changes

    def test_explicit_lookup_only_shared_preferences_are_scoped_per_request(self):
        response = self.client.get(self.path())
        self.assertEqual(response.headers.get("cache-control"), "no-store")
        self.assertEqual(response.json(), self.payload_for(content="") | {
            "profile_id": self.profile["id"], "novel_id": MOON, "updated_at": None, "digest": None,
        })
        first = self.put(content="  " + PREFERENCE + "  ")
        other = self.client.get(self.path(SEA)).json()
        self.assertEqual((first["revision"], first["content"], other["content"]), (1, PREFERENCE, PREFERENCE))
        self.assertTrue(other["shared"])
        self.assertNotEqual(other["digest"], first["digest"])
        self.assertEqual(self.client.get(self.path(profile=self.create_profile("另一位"))).json()["content"], "")
        for url in (AGENTS, f"{AGENTS}/{self.profile['id']}", self.url(), "/api/bootstrap",
                    f"/api/novels/{MOON}/backup", f"/api/novels/{MOON}/export"):
            result = self.client.get(url)
            self.assertEqual(result.status_code, 200)
            self.assertNotIn(PREFERENCE, result.text)
            self.assertNotIn(first["digest"], result.text)
        self.assertNotIn(PREFERENCE, self.destination().text)

    def test_local_profiles_and_scope_confirmation(self):
        profile = self.create_profile("专属", novel_id=MOON)
        self.assertFalse(self.put(profile=profile)["shared"])
        for novel in (SEA, "missing"):
            self.assertEqual(self.client.get(self.path(novel, profile)).status_code, 404)
            self.assertEqual(self.client.put(self.path(novel, profile), json=self.payload_for(profile)).status_code, 404)
        self.assertEqual(self.client.get(self.path().split("?")[0]).status_code, 422)
        for changes, status in (({"shared": False}, 409), ({"enabled": True}, 422), ({"profile_revision": 2}, 409)):
            response = self.client.put(self.path(), json=self.payload_for(**changes))
            self.assertEqual(response.status_code, status)
            self.assertNotIn(PREFERENCE, response.text)

    def test_clear_retains_revision_and_closes_stale_writes_across_books(self):
        self.put()
        cleared = self.put(SEA, revision=1, content="  ")
        self.assertEqual((cleared["revision"], cleared["digest"], cleared["content"]), (2, None, ""))
        for version in (0, 1):
            response = self.client.put(self.path(), json=self.payload_for(revision=version))
            self.assertEqual(response.status_code, 409)
            self.assertNotIn(PREFERENCE, response.text)
        self.assertEqual(self.put(revision=2)["revision"], 3)

    def test_concurrent_windows_have_only_one_winner(self):
        for revision in (0, 1):
            start = Barrier(2)

            def submit(novel):
                start.wait(timeout=10)
                return self.client.put(self.path(novel), json=self.payload_for(revision=revision, content=novel)).status_code

            with ThreadPoolExecutor(max_workers=2) as pool:
                self.assertEqual(sorted(pool.map(submit, (MOON, SEA))), [200, 409])
            self.assertEqual(self.client.get(self.path()).json()["revision"], revision + 1)

    def test_audit_is_scoped_redacted_and_atomic(self):
        local = self.create_profile("范围", novel_id=MOON)
        self.put(profile=local)
        self.put()
        with main.unit_of_work() as work:
            for novel, count in ((MOON, 1), (SEA, 0)):
                events = [event for event in work.audit.list(novel_id=novel) if event["action"] == "agent_long_term_memory.updated"]
                self.assertEqual(len(events), count)
        with patch.object(AuditRepository, "record", side_effect=RuntimeError("rollback")), self.assertRaises(RuntimeError), main.unit_of_work() as work:
            work.agents.update_long_term_memory(self.profile["id"], MOON, AgentLongTermMemoryUpdate(
                **self.payload_for(revision=1, content="不应保留"),
            ))
        self.assertEqual(self.client.get(self.path()).json()["content"], PREFERENCE)
        with sqlite3.connect(main.DATABASE) as connection:
            self.assertNotIn(PREFERENCE, str(connection.execute("SELECT details FROM audit_events").fetchall()))

    def test_saving_alone_never_sends_or_affects_recovery(self):
        self.put()
        run, batch = self.queue(task_memories=[])
        self.assertTrue(run["recovery_supported"])
        self.put(revision=1, content="更新")
        self.execute(run, batch)
        self.execute(*self.queue())
        for system, context in self.calls:
            self.assertNotIn("long_term_memory", context)
            self.assertNotIn("long_term_memory", system)

    def test_only_requested_task_receives_the_reference_and_downstream_is_isolated(self):
        preference = self.put()
        note = self.reference(preference, role="planner")
        roles = ["planner", "writer"]
        run, batch = self.queue(roles=roles, agent_profile_ids=dict.fromkeys(roles, self.profile["id"]), task_memories=[note])
        self.assertFalse(run["recovery_supported"])
        self.assertFalse(run["can_resume"])
        saved = self.execute(run, batch)
        system, first = self.calls[0]
        self.assertIn("long_term_memory", system)
        self.assertNotIn(PREFERENCE, system)
        self.assertEqual(first["long_term_memory"], PREFERENCE)
        self.assertNotIn("task_memory", first)
        self.assertNotIn("long_term_memory", self.calls[1][1])
        self.assertEqual(self.calls[1][1]["previous_agents"], [])
        with main.unit_of_work() as work:
            events = [event for event in work.audit.list(novel_id=MOON) if event["action"] == "agent_long_term_memory.selected"]
            self.assertEqual([event["target_id"] for event in events], [run["tasks"][0]["id"]])
        for value in (PREFERENCE, preference["digest"]):
            self.assertNotIn(value, json.dumps([run, saved, events], ensure_ascii=False))
            self.assertNotIn(value, repr(batch))
        self.execute(*self.queue(task_memories=[]))
        self.assertNotIn("long_term_memory", self.calls[-1][1])

    def test_parallel_team_can_combine_independent_layers(self):
        self.save()
        team = self.team()
        note = self.reference(self.put(), role=None, team_revision=team["revision"], content=task_fixture.NOTE)
        self.execute(*self.queue(team_id=team["id"], agent_profile_ids={}, team_parallel=True, task_memories=[note]))
        first, second = [context for _, context in self.calls]
        self.assertEqual(first["task_memory"], task_fixture.NOTE)
        self.assertEqual(first["project_memory"], task_fixture.project_fixture.NOTE)
        self.assertEqual(first["long_term_memory"], PREFERENCE)
        self.assertEqual(second["previous_agents"], [])
        self.assertNotIn("long_term_memory", second)

    def test_rejects_reference_from_other_book_profile_or_version(self):
        first = self.put()
        other = self.put(profile=self.create_profile("他人"))
        sea = self.client.get(self.path(SEA)).json()
        for record in (other, sea, first | {"revision": 2}, first | {"digest": "b" * 64}):
            self.refused(409, task_memories=[self.reference(record)])
        self.put(revision=1, content="相同档案 新版")
        self.refused(409, task_memories=[self.reference(first)])

    def test_aggregate_budget_counts_repeated_preferences_and_rolls_back(self):
        preference = self.put(content="🌙" * 2000)
        roles = ["planner", "world", "editor", "writer"]
        notes = [self.reference(preference, role=role) for role in roles]
        options = {"roles": roles, "agent_profile_ids": dict.fromkeys(roles, self.profile["id"])}
        self.refused(422, **options, task_memories=notes[:-1] + [notes[-1] | {"content": "字"}])
        self.execute(*self.queue(**options, task_memories=notes))
        self.assertEqual(len(self.calls), 4)

    def test_revoking_permissions_or_changing_destination_blocks_dispatch(self):
        note = self.reference(self.put())
        run, batch = self.queue(task_memories=[note])
        self.settings(model="other")
        self.execute(run, batch, "failed")
        run, batch = self.queue(task_memories=[self.reference(self.client.get(self.path()).json())])
        self.edit_profile(capabilities=[])
        self.execute(run, batch, "failed")
        self.assertFalse(self.calls)

    def test_editing_or_clearing_blocks_pending_requests_even_at_same_revision(self):
        note = self.reference(self.put())
        for text in ("不同内容", ""):
            run, batch = self.queue(task_memories=[note])
            with sqlite3.connect(main.DATABASE) as connection:
                connection.execute("UPDATE agent_long_term_memories SET content=?", (text,))
            self.execute(run, batch, "failed")
            with sqlite3.connect(main.DATABASE) as connection:
                connection.execute("UPDATE agent_long_term_memories SET content=?", (PREFERENCE,))
        self.assertFalse(self.calls)

    def test_changed_preferences_block_retries_and_inflight_results(self):
        self.edit_profile(failure_policy="retry")
        preference = self.put()
        for failed in (True, False):
            async def model(*args):
                self.put(SEA, revision=preference["revision"], content="修改" + str(failed))
                if failed:
                    raise ValueError(PREFERENCE)
                return PREFERENCE

            generate = AsyncMock(side_effect=model)
            result = self.execute(*self.queue(task_memories=[self.reference(preference)]), "failed", generate)
            generate.assert_awaited_once()
            self.assertNotIn(PREFERENCE, json.dumps(result, ensure_ascii=False))
            preference = self.client.get(self.path()).json()
