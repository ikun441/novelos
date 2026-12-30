"""Regression for early databases carrying an incomplete set of schema constraints."""
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy.exc import IntegrityError

from backend.app.core.database import BACKEND_DIRECTORY, upgrade_database


class LegacyIntegrityTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(folder) / "author.sqlite3"
        config = Config(str(BACKEND_DIRECTORY / "alembic.ini"))
        config.set_main_option("sqlalchemy.url", f"sqlite:///{self.path}")
        command.upgrade(config, "0053_agent_long_term_memory")
        with sqlite3.connect(self.path) as db:
            for kind in ("chapter", "entity", "novel"):
                db.execute(f"DROP TRIGGER tr_world_maps_{kind}_delete")
            for table in ("agent_team_members", "world_maps", "character_state_suggestions"):
                definition = db.execute("SELECT sql FROM sqlite_schema WHERE name=?", (table,)).fetchone()[0]
                indexes = db.execute("SELECT sql FROM sqlite_schema WHERE type='index' AND tbl_name=? AND sql IS NOT NULL",
                                     (table,)).fetchall()
                if table == "agent_team_members":
                    definition = "\n".join(line for line in definition.splitlines() if not any(
                        name in line for name in ("fk_agent_team_members_profile FOREIGN",
                                                  "ck_agent_team_members_dependencies", "ck_agent_team_members_profile_scope")
                    ))
                elif table == "world_maps":
                    definition = definition.replace("length(name) BETWEEN 1 AND 80 AND length(trim(name)) >= 1",
                                                    "length(trim(name)) BETWEEN 1 AND 80")
                else:
                    definition = definition.replace("run_id TEXT,", "run_id TEXT NOT NULL,")
                    definition = definition.replace("ON DELETE SET NULL", "ON DELETE CASCADE")
                db.execute(f"DROP TABLE {table}")
                db.execute(definition)
                for statement, in indexes:
                    db.execute(statement)
            db.execute("DROP INDEX ux_agent_profiles_id_novel")
            for kind in ("node", "edge"):
                table = "story_plot_" + kind + "_versions"
                index = "ix_" + table + "_" + kind + "_revision"
                db.execute("DROP INDEX " + index)
                db.execute(f"CREATE INDEX {index} ON {table}({kind}_id,revision)")
            db.executescript("""
                INSERT INTO novels(id,title,genre,cover,target,created_at,updated_at)
                    VALUES ('book','旧作','奇幻','moon',50000,'then','then');
                INSERT INTO entities(id,novel_id,name,kind,content,created_at)
                    VALUES ('person','book','守塔人','角色','值守','then');
                INSERT INTO chapters(id,novel_id,title,content,position,created_at,updated_at)
                    VALUES ('chapter','book','夜晚','灯亮了',0,'then','then');
                INSERT INTO agent_profiles(id,novel_id,name,role,system_prompt,created_at,updated_at)
                    VALUES ('shared',NULL,'编辑','writer','校对','then','then'),
                           ('scoped','book','主编','editor','审阅','then','then');
                INSERT INTO agent_teams(id,novel_id,name,created_at,updated_at) VALUES ('team','book','组','then','then');
                INSERT INTO agent_team_members(team_id,profile_id,novel_id,profile_novel_id,position,depends_on_json)
                    VALUES ('team','shared','book',NULL,0,'[]'), ('team','scoped','book','book',1,'["shared"]');
                INSERT INTO runs(id,novel_id,prompt,mode,status,created_at,updated_at)
                    VALUES ('run','book','分析','model','completed','then','then');
                INSERT INTO character_state_suggestions(id,character_id,run_id,base_revision,changes_json,reason,
                    evidence,created_at,updated_at) VALUES ('state','person','run',1,'{}','理由','原文','then','then');
            """)
            document = json.dumps({"width": 400, "height": 500, "background": None, "layers": [],
                                   "objects": [{"bindings": [{"target_type": "entity", "target_id": "person"},
                                                             {"target_type": "chapter", "target_id": "chapter"}]}]})
            db.execute("INSERT INTO world_maps VALUES ('map','book','港口',?,2,'then','then')", (document,))
            db.execute("INSERT INTO world_map_versions VALUES ('past','map','book','旧港',?,1,'update',NULL,'then')",
                       (document,))
            with self.assertRaisesRegex(sqlite3.OperationalError, "foreign key mismatch"):
                db.execute("PRAGMA foreign_key_check")

    def test_old_teams_maps_and_suggestions_survive_repair(self):
        upgrade_database(self.path)
        upgrade_database(self.path)
        backup, = (self.path.parent / "backups").glob("*.sqlite3")
        with sqlite3.connect(backup) as original:
            self.assertEqual(original.execute("SELECT version_num FROM alembic_version").fetchone()[0],
                             "0053_agent_long_term_memory")
            with sqlite3.connect(self.path) as db:
                db.execute("PRAGMA foreign_keys=ON")
                self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
                for table in ("agent_profiles", "agent_team_members", "world_maps", "world_map_versions",
                              "character_state_suggestions"):
                    query = f"SELECT * FROM {table} ORDER BY 1,2"
                    self.assertEqual(db.execute(query).fetchall(), original.execute(query).fetchall())
                for command_text in (
                    "DELETE FROM agent_profiles WHERE id='shared'",
                    "DELETE FROM agent_profiles WHERE id='scoped'",
                    "UPDATE agent_team_members SET depends_on_json='{}'",
                    "UPDATE world_maps SET name='  ' || printf('%080d',0)",
                    "DELETE FROM entities WHERE id='person'",
                    "DELETE FROM chapters WHERE id='chapter'",
                ):
                    with self.subTest(statement=command_text), self.assertRaises(sqlite3.IntegrityError):
                        db.execute(command_text)
                db.execute("DELETE FROM runs WHERE id='run'")
                self.assertEqual(db.execute("SELECT run_id FROM character_state_suggestions").fetchall(), [(None,)])
                db.execute("DELETE FROM agent_teams")
                db.execute("DELETE FROM novels")
                self.assertEqual(db.execute("SELECT count(*) FROM world_map_versions").fetchone()[0], 0)
                self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_duplicate_plot_history_blocks_upgrade_without_partial_changes(self):
        with sqlite3.connect(self.path) as db:
            db.executemany("INSERT INTO story_plot_edge_versions VALUES (?,'edge','book',1,'{}','update','then')",
                           [("first",), ("second",)])
        with self.assertRaises(IntegrityError):
            upgrade_database(self.path)
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT version_num FROM alembic_version").fetchone()[0],
                             "0053_agent_long_term_memory")
            self.assertEqual(db.execute("SELECT count(*) FROM story_plot_edge_versions").fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT name FROM world_map_versions").fetchone()[0], "旧港")
            self.assertEqual(db.execute("SELECT count(*) FROM agent_team_members").fetchone()[0], 2)
            self.assertNotIn("entity_id", [row[1] for row in db.execute("PRAGMA table_info(proposals)")])
            self.assertFalse(db.execute("SELECT name FROM sqlite_schema WHERE name LIKE '_alembic_tmp_%'").fetchall())
