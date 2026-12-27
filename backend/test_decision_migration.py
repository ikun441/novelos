import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from alembic import command
from alembic.config import Config
from pydantic import ValidationError

from backend.app.core.database import BACKEND_DIRECTORY, database_connection, make_engine
from backend.app.models.decisions import DecisionLink, DecisionRecord, proposal_decision_values
from backend.app.schemas.decisions import DecisionCreate, DecisionSupersede


EVIDENCE = '[{"source_type":"chapter", "source_id":"chapter", "label":"第七章", "excerpt":"旧灯塔"}]'
BEFORE = "  🌊原稿\r\n旧灯塔  \n"
SUGGESTION = "\t建议稿🧭\n"
FINAL = "  作者采纳的版本\n\n"


class DecisionMigrationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "decisions.sqlite3"
        self.config = Config(str(BACKEND_DIRECTORY / "alembic.ini"))
        self.config.set_main_option("sqlalchemy.url", f"sqlite:///{self.path}")
        command.upgrade(self.config, "0036_research_library")
        with database_connection(self.path) as connection:
            connection.executescript("""
                INSERT INTO novels(id,title,genre,cover,target,created_at,updated_at) VALUES
                    ('novel','海港','幻想','moon',30000,'created','updated'),
                    ('other','雪山','幻想','moon',30000,'created','updated');
                INSERT INTO chapters(id,novel_id,title,position,created_at,updated_at) VALUES
                    ('chapter','novel','第七章',0,'created','updated'),
                    ('other-chapter','other','第一章',0,'created','updated');
                INSERT INTO runs(id,novel_id,prompt,mode,status,created_at,updated_at)
                    VALUES ('run','novel','写作','model','completed','created','updated');
                INSERT INTO tasks(id,run_id,role,position,status) VALUES ('task','run','writer',0,'completed');
            """)
            connection.executemany("""
                INSERT INTO proposals(id,novel_id,chapter_id,task_id,agent_name,title,reason,
                    original_content,suggested_content,evidence_json,base_revision,status,
                    decision_type,decision_reason,accepted_content,created_at,updated_at,decided_at)
                VALUES (?,'novel','chapter','task','作者助手','海港改稿','补充航线',?,?,?,3,?,?,?,?,'created','updated',?)
            """, [
                (status, BEFORE, SUGGESTION, EVIDENCE, status, action, reason, accepted, decided)
                for status, action, reason, accepted, decided in [
                    ("approved", "approve", "", SUGGESTION, "approved-at"),
                    ("revised", "partial", "只保留航线", FINAL, "revised-at"),
                    ("rejected", "reject", "不符合人物设定", None, "rejected-at"),
                    ("superseded", "supersede", "交由新稿复核", None, None),
                    ("pending", "reanalyse", "再核对", None, None),
                    ("cancelled", "cancel", "撤回", None, None),
                ]
            ])

    def upgrade(self):
        command.upgrade(self.config, "0037_decision_log")

    def test_decided_proposals_become_snapshots_with_chapter_and_proposal_links(self):
        self.upgrade()
        self.upgrade()
        with database_connection(self.path) as connection:
            version = connection.execute("SELECT version_num FROM alembic_version").fetchone()[0]
            self.assertEqual(version, "0037_decision_log")
            records = {row["proposal_id"]: dict(row) for row in connection.execute("SELECT * FROM decision_records")}
            expected = {"approved": "accepted", "revised": "revised", "rejected": "rejected", "superseded": "superseded"}
            self.assertEqual({key: row["status"] for key, row in records.items()}, expected)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM proposals").fetchone()[0], 6)
            for key, record in records.items():
                proposal = dict(connection.execute("SELECT * FROM proposals WHERE id=?", (key,)).fetchone())
                self.assertEqual(record, proposal_decision_values(proposal))
                self.assertEqual(record["origin"], "proposal")
                self.assertEqual(record["original_status"], "revised" if key == "superseded" else expected[key])
                self.assertEqual(record["revision"], 1)
                self.assertEqual(record["original_content"], BEFORE)
                self.assertEqual(record["suggested_content"], FINAL if key == "revised" else SUGGESTION)
                self.assertEqual(record["reason"], "补充航线")
                self.assertEqual(record["created_at"], proposal["decided_at"] or "updated")
                self.assertEqual(record["updated_at"], record["created_at"])
                self.assertTrue(record["author_decision"])
                links = connection.execute(
                    "SELECT novel_id,target_type,target_id FROM decision_links WHERE decision_id=?", (record["id"],),
                )
                self.assertEqual({tuple(row) for row in links}, {("novel", "chapter", "chapter"), ("novel", "proposal", key)})
            self.assertEqual(records["rejected"]["author_decision"], "不符合人物设定")
            self.assertEqual(records["rejected"]["evidence_json"], EVIDENCE)
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_existing_decisions_and_their_links_are_not_overwritten(self):
        engine = make_engine(self.path)
        self.addCleanup(engine.dispose)
        with engine.begin() as connection:
            DecisionRecord.__table__.create(connection)
            DecisionLink.__table__.create(connection)
            connection.exec_driver_sql("""
                INSERT INTO decision_records(id,novel_id,title,original_content,suggested_content,reason,
                    author_decision,status,original_status,origin,proposal_id,revision,created_at,updated_at)
                VALUES ('existing','novel','已存记录','当时的原稿','','原理由','保留','superseded','rejected',
                        'proposal','rejected',2,'earlier','later')
            """)
            connection.exec_driver_sql("""
                INSERT INTO decision_links(decision_id,novel_id,target_type,target_id)
                VALUES ('existing','novel','character','past-character')
            """)
        self.upgrade()
        with database_connection(self.path) as connection:
            rows = connection.execute("""
                SELECT id,title,status,original_status,revision FROM decision_records WHERE proposal_id='rejected'
            """).fetchall()
            self.assertEqual([tuple(row) for row in rows], [("existing", "已存记录", "superseded", "rejected", 2)])
            self.assertEqual(connection.execute(
                "SELECT target_id FROM decision_links WHERE decision_id='existing'",
            ).fetchone()[0], "past-character")
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM decision_records").fetchone()[0], 4)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM decision_links").fetchone()[0], 7)

    def test_deleting_sources_preserves_history_but_deleting_the_novel_cascades(self):
        self.upgrade()
        with database_connection(self.path) as connection:
            connection.execute("DELETE FROM chapters WHERE id='chapter'")
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM proposals").fetchone()[0], 0)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM decision_records").fetchone()[0], 4)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM decision_links").fetchone()[0], 8)
            rejected = connection.execute("""
                SELECT original_content,suggested_content,evidence_json FROM decision_records WHERE proposal_id='rejected'
            """).fetchone()
            self.assertEqual(tuple(rejected), (BEFORE, SUGGESTION, EVIDENCE))
            connection.execute("DELETE FROM novels WHERE id='novel'")
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM decision_records").fetchone()[0], 0)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM decision_links").fetchone()[0], 0)
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_replacement_chain_is_scoped_and_can_be_appended_in_one_transaction(self):
        self.upgrade()
        insert_replacement = """
            INSERT INTO decision_records(id,novel_id,title,original_content,suggested_content,reason,
                author_decision,status,original_status,origin,supersedes_id,created_at,updated_at)
            VALUES ('next',?,'新决定','旧设定','新设定','新线索','修改','revised','revised',
                    'author','decision-rejected','later','later')
        """
        with self.assertRaises(sqlite3.IntegrityError), database_connection(self.path) as connection:
            connection.execute(insert_replacement, ("other",))
        with database_connection(self.path) as connection:
            connection.execute("""
                UPDATE decision_records SET status='superseded', superseded_by_id='next', revision=revision+1
                WHERE id='decision-rejected'
            """)
            connection.execute(insert_replacement, ("novel",))
        with database_connection(self.path) as connection:
            previous = connection.execute("""
                SELECT original_status,revision,evidence_json FROM decision_records WHERE superseded_by_id='next'
            """).fetchone()
            self.assertEqual(tuple(previous), ("rejected", 2, EVIDENCE))
            current = connection.execute("""
                SELECT supersedes_id,revision,evidence_json,proposal_id FROM decision_records WHERE id='next'
            """).fetchone()
            self.assertEqual(tuple(current), ("decision-rejected", 1, "[]", None))
            connection.execute("DELETE FROM novels WHERE id='novel'")
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM decision_records").fetchone()[0], 0)
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_backfill_and_foreign_keys_respect_ownership_and_uniqueness(self):
        with database_connection(self.path) as connection:
            connection.execute("UPDATE proposals SET chapter_id='other-chapter' WHERE id='revised'")
        self.upgrade()
        with database_connection(self.path) as connection:
            self.assertIsNone(connection.execute("SELECT 1 FROM decision_links WHERE target_id='other-chapter'").fetchone())
            for owner, kind, target in [
                ("other", "chapter", "other-chapter"), ("novel", "chapter", "chapter"), ("novel", "entity", "character"),
            ]:
                with self.subTest(owner=owner, kind=kind), self.assertRaises(sqlite3.IntegrityError):
                    connection.execute("""
                        INSERT INTO decision_links(decision_id,novel_id,target_type,target_id)
                        VALUES ('decision-approved',?,?,?)
                    """, (owner, kind, target))
            with self.assertRaises(sqlite3.IntegrityError):
                connection.execute("UPDATE decision_records SET proposal_id='rejected' WHERE proposal_id='approved'")
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])


class DecisionInputTests(unittest.TestCase):
    def setUp(self):
        self.fields = {
            "title": "保留航线", "original_content": BEFORE, "suggested_content": SUGGESTION,
            "reason": "对应旧灯塔", "author_decision": "采用", "status": "accepted", "links": [],
        }

    def test_content_preserves_whitespace_and_counts_unicode_code_points(self):
        links = [{"target_type": "chapter", "target_id": str(index)} for index in range(50)]
        fields = self.fields | {"suggested_content": "🧭" * 200000, "links": links}
        self.assertEqual(DecisionCreate(**fields).model_dump(), fields)
        self.assertEqual(DecisionSupersede(**self.fields, revision=1).model_dump(), self.fields | {"revision": 1})
        for key in ("original_content", "suggested_content"):
            self.assertEqual(DecisionCreate(**(self.fields | {key: ""})).model_dump()[key], "")

    def test_rejects_invalid_metadata_content_links_and_server_owned_fields(self):
        target = {"target_type": "chapter", "target_id": "chapter"}
        for changes in [
            {"title": " "}, {"title": "字" * 161}, {"reason": "\n"}, {"reason": "字" * 4001},
            {"author_decision": ""}, {"author_decision": "字" * 4001}, {"original_content": "", "suggested_content": " \n"},
            {"original_content": "字" * 200001}, {"suggested_content": "字" * 200001}, {"status": "superseded"},
            {"links": [target, target | {"target_id": " chapter "}]}, {"links": [target | {"title": "伪造"}]},
            {"links": [target | {"target_id": str(index)} for index in range(51)]},
            {"links": [target | {"target_type": "entity"}]}, {"links": [target | {"target_id": " "}]},
            {"origin": "proposal"}, {"proposal_id": "approved"}, {"evidence_json": "[]"}, {"revision": 1},
        ]:
            with self.subTest(field=next(iter(changes))), self.assertRaises(ValidationError):
                DecisionCreate(**(self.fields | changes))
        for revision in (0, True, "1", 2**53):
            with self.subTest(revision=revision), self.assertRaises(ValidationError):
                DecisionSupersede(**self.fields, revision=revision)

    def test_proposal_view_preserves_rejection_evidence_and_excludes_undecided_work(self):
        proposal = {
            "id": "source", "novel_id": "novel", "status": "rejected", "title": "海港改稿",
            "original_content": BEFORE, "suggested_content": SUGGESTION, "decision_reason": "不合适",
            "reason": "", "created_at": "created", "evidence": json.loads(EVIDENCE),
        }
        record = proposal_decision_values(proposal)
        self.assertEqual(set(record), set(DecisionRecord.__table__.columns.keys()))
        self.assertEqual(json.loads(record["evidence_json"]), proposal["evidence"])
        self.assertTrue(record["reason"])
        self.assertEqual(record["created_at"], "created")
        for status in ("pending", "cancelled"):
            with self.subTest(status=status), self.assertRaises(ValueError):
                proposal_decision_values(proposal | {"status": status})


if __name__ == "__main__":
    unittest.main()
