import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from sqlalchemy import create_engine

from backend.app.core.database import database_connection
from backend.app.repositories.mutations import affected_rows


class DatabaseMutationTests(unittest.TestCase):
    def test_row_counts_distinguish_conflict_and_reject_unconfirmed_results(self):
        engine = create_engine("sqlite:///:memory:")
        self.addCleanup(engine.dispose)
        with engine.begin() as connection:
            connection.exec_driver_sql("CREATE TABLE records (revision INTEGER NOT NULL)")
            self.assertEqual(affected_rows(connection.exec_driver_sql("INSERT INTO records VALUES (1), (2)")), 2)
            saved = connection.exec_driver_sql("UPDATE records SET revision = 3 WHERE revision = 1")
            self.assertEqual(affected_rows(saved), 1)
            stale = connection.exec_driver_sql("DELETE FROM records WHERE revision = 1")
            self.assertEqual(affected_rows(stale), 0)
            with self.assertRaises(RuntimeError):
                affected_rows(connection.exec_driver_sql("SELECT * FROM records"))
            with self.assertRaises(RuntimeError):
                affected_rows(Mock(rowcount=1))

    def test_connection_commits_success_and_rolls_back_interrupted_work(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "standalone.sqlite3"
            with database_connection(database) as connection:
                connection.execute("CREATE TABLE records (title TEXT)")
                connection.execute("INSERT INTO records VALUES ('saved')")
            with self.assertRaises(KeyboardInterrupt), database_connection(database) as connection:
                connection.execute("INSERT INTO records VALUES ('aborted')")
                raise KeyboardInterrupt
            with database_connection(database) as connection:
                self.assertIsInstance(connection, sqlite3.Connection)
                self.assertEqual([row["title"] for row in connection.execute("SELECT * FROM records")], ["saved"])
                self.assertEqual(connection.execute("PRAGMA foreign_keys").fetchone()[0], 1)

    def test_failed_checkout_or_detached_driver_releases_resources(self):
        with patch("backend.app.core.database.make_engine") as factory:
            engine = factory.return_value
            pool_entry = engine.raw_connection.return_value
            pool_entry.driver_connection = None
            with self.assertRaisesRegex(RuntimeError, "SQLite"), database_connection("unused"):
                self.fail("Detached driver was yielded")
            pool_entry.close.assert_called_once()
            engine.dispose.assert_called_once()
            engine.reset_mock()
            engine.raw_connection.side_effect = sqlite3.OperationalError("busy")
            with self.assertRaises(sqlite3.OperationalError), database_connection("unused"):
                self.fail("Checkout failure was suppressed")
            engine.dispose.assert_called_once()
