import sqlite3
import tempfile
import unittest
from pathlib import Path

from alembic import command
from alembic.config import Config

from backend.app.core.database import BACKEND_DIRECTORY, upgrade_database


class BranchReportMigrationTests(unittest.TestCase):
    def test_upgrade_preserves_report_chain_audit_and_active_worker_rules(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / "reports.sqlite3"
        config = Config(str(BACKEND_DIRECTORY / "alembic.ini"))
        config.set_main_option("sqlalchemy.url", f"sqlite:///{path}")
        command.upgrade(config, "0041_story_branches")
        insert = """
            INSERT INTO analysis_reports (id, novel_id, previous_id, target_id, worker_id, source_count, scope,
                title, profile_id, profile_name, model, focus, grants_json, source_digest, sources_json,
                status, content, error, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, 1, ?, '报告', 'agent', '审读', 'local', '原始关注点', '{}', 'digest',
                '[]', ?, '保留正文 🌊', '', 'created', 'updated')
        """
        history = "SELECT * FROM analysis_reports ORDER BY id"
        audit = "SELECT * FROM audit_events ORDER BY id"
        with sqlite3.connect(path) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            connection.executemany("""
                INSERT INTO novels(id,title,genre,cover,target,created_at,updated_at)
                VALUES (?, '旧书', '幻想', 'moon', 2000, 'created', 'updated')
            """, [("book",), ("other",)])
            connection.executemany(insert, [
                ("root", "book", None, None, None, "book", "completed"),
                ("next", "book", "root", None, None, "book", "completed"),
                ("active", "book", "next", None, "worker", "book", "running"),
                ("other", "other", None, "chapter", None, "chapter", "cancelled"),
            ])
            connection.execute("""INSERT INTO audit_events(id,action,target_type,target_id,details,created_at)
                                VALUES ('event','report.completed','analysis_report','root','{}','created')""")
            before = connection.execute(history).fetchall()
            events = connection.execute(audit).fetchall()
            with self.assertRaises(sqlite3.IntegrityError):
                connection.execute(insert, ("new", "other", None, "branch", None, "branch", "queued"))
        upgrade_database(path)
        upgrade_database(path)
        with sqlite3.connect(path) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            self.assertEqual(connection.execute(history).fetchall(), before)
            self.assertEqual(connection.execute(audit).fetchall(), events)
            self.assertFalse(connection.execute("PRAGMA foreign_key_check").fetchall())
            indexes = {row[1] for row in connection.execute("PRAGMA index_list(analysis_reports)")}
            self.assertTrue({"ux_analysis_report_active", "ix_analysis_report_history", "ix_analysis_report_target"} <= indexes)
            for invalid in [
                ("no-target", "other", None, None, None, "branch", "completed"),
                ("cross", "other", "next", "branch", None, "branch", "completed"),
                ("busy", "book", None, "branch", None, "branch", "queued"),
            ]:
                with self.assertRaises(sqlite3.IntegrityError):
                    connection.execute(insert, invalid)
            connection.execute(insert, ("new", "other", None, "branch", None, "branch", "queued"))
            connection.execute("DELETE FROM analysis_reports WHERE id='root'")
            self.assertEqual([row[0] for row in connection.execute(history)], ["new", "other"])
            connection.execute("DELETE FROM novels WHERE id='other'")
            self.assertEqual(connection.execute(history).fetchall(), [])
