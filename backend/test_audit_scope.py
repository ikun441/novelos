import json
import unittest
from contextlib import contextmanager
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from backend.app.api.audit import audit_router
from backend.app.models import (
    AgentProfile, AuditEvent, Base, Chapter, ChapterDeletionArchive, Entity, Novel, Proposal, Run, Task,
)
from backend.app.repositories.writing import AuditRepository


STAMP = "2026-01-01T10:00:00.123456+00:00"
OLDER = "2026-01-01T09:59:59+00:00"


class AuditScopeTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool,
        )
        self.addCleanup(self.engine.dispose)
        Base.metadata.create_all(self.engine)
        with Session(self.engine) as session, session.begin():
            for novel_id in ("book", "book-two"):
                session.add(Novel(
                    id=novel_id, title="作品名称", genre="奇幻", cover="moon", target=100,
                    created_at=STAMP, updated_at=STAMP,
                    chapters=[Chapter(id=f"chapter-{novel_id}", title="章节标题", content="正文",
                                      position=0, created_at=STAMP, updated_at=STAMP)],
                    entities=[Entity(id=f"entity-{novel_id}", name="人物", kind="角色",
                                     content="人物设定", created_at=STAMP)],
                    runs=[Run(id=f"run-{novel_id}", prompt="保密提示词", mode="model", status="completed",
                              created_at=STAMP, updated_at=STAMP, tasks=[Task(
                                  id=f"task-{novel_id}", role="writer", position=0,
                                  status="completed", output="保密产物",
                              )])],
                ))
                session.flush()
                session.add(Proposal(
                    id=f"proposal-{novel_id}", novel_id=novel_id, chapter_id=f"chapter-{novel_id}",
                    task_id=f"task-{novel_id}", title="提案标题", agent_name="作者",
                    original_content="旧正文", suggested_content="新正文", base_revision=1,
                    created_at=STAMP, updated_at=STAMP,
                ))
        app = FastAPI()
        app.include_router(audit_router(self.work))
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    @contextmanager
    def work(self):
        with Session(self.engine) as session, session.begin():
            yield SimpleNamespace(audit=AuditRepository(session, None, None))

    def record(self, event_id, action, target_type, target_id, details=None, stamp=STAMP):
        with Session(self.engine) as session, session.begin():
            session.add(AuditEvent(
                id=event_id, action=action, target_type=target_type, target_id=target_id,
                details=details if isinstance(details, str) else json.dumps(details or {}), created_at=stamp,
            ))

    def events(self, **params):
        response = self.client.get("/api/audit-events", params={"novel_id": "book"} | params)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_scopes_legacy_targets_and_excludes_global_or_conflicting_events(self):
        targets = {
            "chapter": "proposal.applied", "proposal": "proposal.approve", "entity": "character.state_saved",
            "run": "run.completed", "task": "task.started",
        }
        for resource, action in targets.items():
            self.record(resource, action, resource, f"{resource}-book")
            self.record(f"other-{resource}", action, resource, f"{resource}-book-two")
        self.record("novel", "chapters.reordered", "novel", "book")
        self.record("legacy", "proposal.reanalysis_requested", "proposal", "proposal-book", {"reanalysis_count": 2})
        self.record("conflict", "run.created", "run", "run-book-two", {"novel_id": "book"})
        self.record("mismatch", "proposal.created", "proposal", "proposal-book", {"novel_id": "book-two"})
        self.record("other", "backup.restored", "novel", "book-two", {"source_novel_id": "book"})
        self.record("unknown", "run.completed", "run", "missing", {"task_id": "task-book"})
        for resource in ("profile", "settings", "agent_provider", "unknown"):
            self.record(f"global-{resource}", "profile.updated", resource, "book", {"novel_id": "book"})
        rows = self.events()
        self.assertEqual({row["id"] for row in rows}, set(targets) | {"novel", "legacy"})
        self.assertTrue(all(row["details"]["novel_id"] == "book" for row in rows))
        self.assertEqual(
            {row["id"] for row in self.events(novel_id="book-two")},
            {"other"} | {f"other-{resource}" for resource in targets},
        )

    def test_reanalysis_and_redaction_keep_only_numeric_summary(self):
        for phase in ("started", "completed"):
            self.record(phase, f"proposal.reanalysis_{phase}", "proposal", "proposal-book", {
                "novel_id": "book", "run_id": "run-book", "target_revision": 8,
                "replacement_id": "replacement", "prompt": "保密提示词", "original_content": "正文",
                "api_key": "secret", "revision": True, "source_revision": "secret",
                "base_revision": {"key": "secret"}, "result_revision": -1,
                "evidence": [{"excerpt": "正文"}], "error": "secret", "output": "保密产物",
            })
        self.record("decision", "proposal.partial", "proposal", "proposal-book", {
            "base_revision": 8, "result_revision": 9, "decision_reason": "secret",
        })
        rows = self.events()
        self.assertEqual([row["id"] for row in rows], ["started", "decision", "completed"])
        self.assertEqual(rows[1]["details"], {"novel_id": "book", "base_revision": 8, "result_revision": 9})
        for row in (rows[0], rows[2]):
            self.assertEqual(row["details"], {"novel_id": "book", "target_revision": 8})
        self.assertNotRegex(json.dumps(rows, ensure_ascii=False), "保密|正文|secret|prompt|api_key|evidence")
        self.assertEqual(self.events(novel_id="book-two"), [])

    def test_archive_and_deleted_targets_require_reliable_scope(self):
        with Session(self.engine) as session, session.begin():
            session.add(ChapterDeletionArchive(
                id="archive", original_chapter_id="lost", chapter_title="档案",
                novel_id="book", deleted_at=STAMP, archive_json="{}",
            ))
            session.add(AgentProfile(
                id="shared", name="共享配置", role="writer", system_prompt="私有配置",
                created_at=STAMP, updated_at=STAMP,
            ))
        self.record("old", "chapter.saved", "chapter", "lost")
        self.record("gone", "chapter.deleted", "chapter", "lost", {"novel_id": "book"})
        self.record("map", "world_map.deleted", "world_map", "missing", {"novel_id": "book"})
        self.record("review", "proposal.reanalysis_completed", "proposal", "deleted", {"novel_id": "book"})
        self.record("global", "agent_profile.updated", "agent_profile", "shared", {"novel_id": "book"})
        self.record("broken", "run.completed", "run", "run-book", "not JSON")
        self.record("array", "chapter.saved", "chapter", "chapter-book", '["private"]')
        self.assertEqual({row["id"] for row in self.events()}, {"old", "gone", "map", "review"})
        self.assertEqual(self.events(novel_id="book-two"), [])

    def test_new_events_retain_scope_after_resource_deletion(self):
        with Session(self.engine) as session, session.begin():
            identifiers = iter(("saved", "removed", "request"))
            audit = AuditRepository(session, lambda prefix: next(identifiers), lambda: STAMP)
            entity = session.get(Entity, "entity-book")
            audit.record("worldbuilding.updated", "entity", entity.id, {"revision": 2})
            audit.record("worldbuilding.deleted", "entity", entity.id, {"kind": "角色"})
            session.delete(entity)
            proposal = session.get(Proposal, "proposal-book")
            audit.record("proposal.reanalysis_requested", "proposal", proposal.id, {"reanalysis_count": 1})
            session.delete(proposal)
        self.assertEqual({row["id"] for row in self.events()}, {"saved", "removed", "request"})
        self.assertEqual(self.events(novel_id="book-two"), [])

    def test_legacy_metadata_is_compatible_without_sensitive_fields(self):
        self.record("run", "run.created", "run", "run-book", {
            "mode": "model", "roles": ["writer"], "prompt": "secret", "estimated_tokens": 32,
            "agent_profiles": [{"role": "writer", "revision": 2, "system_prompt": "secret"}],
            "agent_team": {"team_parallel": False, "api_key": "secret"}, "output": "secret",
        })
        self.record("settings", "settings.updated", "settings", "model", {"fields": ["daily_goal"]})
        self.record("malformed", "profile.updated", "profile", "author", "invalid")
        events = self.client.get("/api/audit-events").json()
        self.assertEqual([row["details"] for row in events], [
            {"fields": ["daily_goal"]},
            {"mode": "model", "roles": ["writer"], "estimated_tokens": 32,
             "agent_profiles": [{"role": "writer", "revision": 2}], "agent_team": {"team_parallel": False}},
            {},
        ])
        self.assertEqual(self.events()[0]["details"], {"novel_id": "book"})

    def test_cursor_is_exclusive_and_filters_before_limit(self):
        for identifier in ("a", "b", "c", "d"):
            self.record(identifier, "novel.saved", "novel", "book")
        self.record("z", "novel.saved", "novel", "book-two")
        self.record("cc", "profile.updated", "profile", "author", {"revision": 3})
        self.record("e", "novel.saved", "novel", "book", stamp=OLDER)
        first = self.events(limit=2)
        self.assertEqual([row["id"] for row in first], ["d", "c"])
        self.record("f", "novel.saved", "novel", "book")
        second = self.events(before=first[-1]["created_at"], before_id=first[-1]["id"], limit=2)
        self.assertEqual([row["id"] for row in second], ["b", "a"])
        self.assertEqual(self.events(before=STAMP, before_id="a"), self.events(before=STAMP))
        self.assertEqual([row["id"] for row in self.events(before=STAMP)], ["e"])
        self.assertEqual(self.events(before=OLDER, before_id="e"), [])
        legacy = self.client.get("/api/audit-events").json()
        self.assertEqual([row["id"] for row in legacy], ["z", "f", "d", "cc", "c", "b", "a", "e"])
        self.assertEqual(legacy[3]["details"], {"revision": 3})
        self.assertEqual(self.client.get("/api/audit-events", params={"before": STAMP}).json(), legacy[-1:])

    def test_invalid_scope_or_incomplete_cursor_never_falls_back_to_global(self):
        self.record("global", "settings.updated", "settings", "model")
        for params in ({"novel_id": ""}, {"before_id": "a"}, {"limit": 0}, {"limit": 201}):
            with self.subTest(params=params):
                self.assertEqual(self.client.get("/api/audit-events", params=params).status_code, 422)
        self.assertEqual(self.client.get("/api/audit-events?novel_id=missing").status_code, 404)
