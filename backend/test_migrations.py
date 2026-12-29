import json
import sqlite3
import tempfile
from concurrent.futures import ThreadPoolExecutor
import unittest
from pathlib import Path
from unittest.mock import patch

from alembic import command
from alembic.config import Config

from backend import main
from backend.app.core.database import BACKEND_DIRECTORY, upgrade_database


LEGACY_SCHEMA = """
CREATE TABLE novels (
    id TEXT PRIMARY KEY, title TEXT NOT NULL, subtitle TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '', genre TEXT NOT NULL, cover TEXT NOT NULL,
    target INTEGER NOT NULL, status TEXT NOT NULL DEFAULT '写作中',
    archived INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE chapters (
    id TEXT PRIMARY KEY, novel_id TEXT NOT NULL REFERENCES novels(id) ON DELETE CASCADE,
    title TEXT NOT NULL, content TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT '草稿',
    position INTEGER NOT NULL, revision INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE snapshots (
    id TEXT PRIMARY KEY, chapter_id TEXT NOT NULL REFERENCES chapters(id) ON DELETE CASCADE,
    title TEXT NOT NULL, content TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE entities (
    id TEXT PRIMARY KEY, novel_id TEXT NOT NULL REFERENCES novels(id) ON DELETE CASCADE,
    name TEXT NOT NULL, kind TEXT NOT NULL, content TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE notes (
    id TEXT PRIMARY KEY, novel_id TEXT REFERENCES novels(id) ON DELETE SET NULL,
    title TEXT NOT NULL, content TEXT NOT NULL, tag TEXT NOT NULL, color TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE runs (
    id TEXT PRIMARY KEY, novel_id TEXT NOT NULL REFERENCES novels(id) ON DELETE CASCADE,
    prompt TEXT NOT NULL, mode TEXT NOT NULL, status TEXT NOT NULL,
    applied INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE tasks (
    id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    role TEXT NOT NULL, position INTEGER NOT NULL, status TEXT NOT NULL,
    output TEXT NOT NULL DEFAULT '', error TEXT, started_at TEXT, finished_at TEXT
);
CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE writing_log (day TEXT PRIMARY KEY, count INTEGER NOT NULL DEFAULT 0);
INSERT INTO novels(id,title,genre,cover,target,created_at,updated_at)
VALUES ('legacy-novel','旧作','幻想','moon',80000,'created','updated');
INSERT INTO chapters(id,novel_id,title,content,position,created_at,updated_at)
VALUES ('legacy-chapter','legacy-novel','旧章','保留这段正文。',0,'created','updated');
INSERT INTO snapshots(id,chapter_id,title,content,created_at)
VALUES ('legacy-snapshot','legacy-chapter','旧标题','历史正文。','snapshot-created');
INSERT INTO settings(key,value) VALUES ('author_profile','{"nickname":"作者","avatar_url":null,"revision":3}');
INSERT INTO writing_log(day,count) VALUES ('2026-12-13',127);
"""


class DatabaseMigrations(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.database_path = Path(self.directory.name) / "novelos.sqlite3"

    def tearDown(self):
        self.directory.cleanup()

    def create_legacy_database(self):
        with sqlite3.connect(self.database_path) as connection:
            connection.executescript(LEGACY_SCHEMA)

    def test_legacy_database_is_backed_up_and_data_is_preserved(self):
        self.create_legacy_database()

        upgrade_database(self.database_path)

        with sqlite3.connect(self.database_path) as connection:
            novel = connection.execute(
                "SELECT id,title,project_type_id,custom_fields FROM novels WHERE id='legacy-novel'"
            ).fetchone()
            self.assertEqual(novel, ("legacy-novel", "旧作", None, "{}"))
            self.assertEqual(
                connection.execute("SELECT content FROM chapters WHERE id='legacy-chapter'").fetchone()[0],
                "保留这段正文。",
            )
            self.assertEqual(
                connection.execute("SELECT value FROM settings WHERE key='author_profile'").fetchone()[0],
                '{"nickname":"作者","avatar_url":null,"revision":3}',
            )
            self.assertEqual(connection.execute("SELECT count FROM writing_log").fetchone()[0], 127)
            self.assertEqual(
                connection.execute("SELECT version_num FROM alembic_version").fetchone()[0],
                "0053_agent_long_term_memory",
            )
            versions = connection.execute(
                "SELECT revision,title,content,source FROM chapter_versions WHERE chapter_id='legacy-chapter' ORDER BY revision"
            ).fetchall()
            self.assertEqual(versions, [
                (1, "旧标题", "历史正文。", "legacy"),
                (2, "旧章", "保留这段正文。", "migration"),
            ])
            tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertIn("agent_profiles", tables)
            self.assertIn("agent_providers", tables)
            agent_columns = {row[1]: row for row in connection.execute("PRAGMA table_info(agent_profiles)")}
            self.assertEqual(agent_columns["novel_id"][3], 0)
            self.assertEqual(agent_columns["provider_id"][3], 0)
            self.assertEqual(agent_columns["capabilities_json"][3], 1)
            self.assertEqual(
                {row[2] for row in connection.execute("PRAGMA foreign_key_list(agent_profiles)")},
                {"novels", "agent_providers"},
            )
            task_columns = {row[1] for row in connection.execute("PRAGMA table_info(tasks)")}
            self.assertIn("agent_profile_snapshot_json", task_columns)
            self.assertIn("project_types", tables)
            self.assertIn("audit_events", tables)
            self.assertIn("chapter_deletion_archives", tables)
            novel_foreign_keys = {row[2] for row in connection.execute("PRAGMA foreign_key_list(novels)")}
            self.assertIn("project_types", novel_foreign_keys)
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

        backups = list((self.database_path.parent / "backups").glob("*.pre-migration.*.sqlite3"))
        self.assertEqual(len(backups), 1)
        with sqlite3.connect(backups[0]) as backup:
            self.assertEqual(backup.execute("SELECT content FROM chapters WHERE id='legacy-chapter'").fetchone()[0], "保留这段正文。")
            self.assertIsNone(backup.execute("SELECT name FROM sqlite_master WHERE name='alembic_version'").fetchone())

    def test_existing_template_metadata_survives_non_destructive_upgrade(self):
        self.create_legacy_database()
        with sqlite3.connect(self.database_path) as connection:
            connection.executescript("""
                CREATE TABLE project_types (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL,
                    schema_json TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 1,
                    archived INTEGER NOT NULL DEFAULT 0, builtin INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
                );
                INSERT INTO project_types VALUES (
                    'legacy-type', '旧模板', '保留旧模板',
                    '[{"key":"case_name","label":"案件","type":"string","required":false,"options":[]}]',
                    2, 0, 0, 'created', 'updated'
                );
                ALTER TABLE novels ADD COLUMN project_type_id TEXT REFERENCES project_types(id);
                ALTER TABLE novels ADD COLUMN custom_fields TEXT NOT NULL DEFAULT '{}';
                UPDATE novels SET project_type_id='legacy-type', custom_fields='{"case_name":"旧案件"}'
                WHERE id='legacy-novel';
            """)

        upgrade_database(self.database_path)

        with sqlite3.connect(self.database_path) as connection:
            self.assertEqual(
                connection.execute("SELECT project_type_id,custom_fields FROM novels WHERE id='legacy-novel'").fetchone(),
                ("legacy-type", '{"case_name":"旧案件"}'),
            )
            self.assertEqual(
                connection.execute("SELECT name,schema_json,revision FROM project_types WHERE id='legacy-type'").fetchone(),
                ("旧模板", '[{"key":"case_name","label":"案件","type":"string","required":false,"options":[]}]', 2),
            )
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_repeated_upgrade_is_idempotent_and_does_not_make_another_backup(self):
        self.create_legacy_database()

        upgrade_database(self.database_path)
        upgrade_database(self.database_path)

        backups = list((self.database_path.parent / "backups").glob("*.pre-migration.*.sqlite3"))
        self.assertEqual(len(backups), 1)
        with sqlite3.connect(self.database_path) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM novels").fetchone()[0], 1)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM project_types").fetchone()[0], 0)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM alembic_version").fetchone()[0], 1)

    def test_alembic_cli_entrypoint_commits_revision_and_repeats_safely(self):
        self.create_legacy_database()
        configuration = Config(str(BACKEND_DIRECTORY / "alembic.ini"))
        configuration.set_main_option("sqlalchemy.url", f"sqlite:///{self.database_path}")

        command.upgrade(configuration, "head")
        command.upgrade(configuration, "head")

        with sqlite3.connect(self.database_path) as connection:
            self.assertEqual(
                connection.execute("SELECT version_num FROM alembic_version").fetchone()[0],
                "0053_agent_long_term_memory",
            )
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM novels").fetchone()[0], 1)
        backups = list((self.database_path.parent / "backups").glob("*.pre-migration.*.sqlite3"))
        self.assertEqual(len(backups), 1)

    def test_pre_release_blueprint_grants_preserve_drafts_and_stop_unverified_runs(self):
        self.create_legacy_database()
        configuration = Config(str(BACKEND_DIRECTORY / "alembic.ini"))
        configuration.set_main_option("sqlalchemy.url", f"sqlite:///{self.database_path}")
        command.upgrade(configuration, "0034_book_blueprints")
        with sqlite3.connect(self.database_path) as connection:
            connection.execute("""
                INSERT INTO book_blueprints VALUES
                ('draft','legacy-novel',1,'旧规划','旧创意','','','','','{}','{}',NULL,'created','updated')
            """)
            connection.execute("""
                INSERT INTO book_blueprint_runs VALUES
                ('run','draft','legacy-novel',1,NULL,'world','paused','','worker','created','updated')
            """)
        upgrade_database(self.database_path)
        upgrade_database(self.database_path)
        with sqlite3.connect(self.database_path) as connection:
            self.assertEqual(connection.execute("SELECT idea FROM book_blueprints").fetchone(), ("旧创意",))
            self.assertEqual(connection.execute(
                "SELECT grants_json, status, worker_id FROM book_blueprint_runs"
            ).fetchone(), ("{}", "cancelled", None))
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_new_database_receives_complete_versioned_schema(self):
        upgrade_database(self.database_path)

        with sqlite3.connect(self.database_path) as connection:
            tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            expected_tables = {
                "alembic_version", "project_types", "novels", "chapters", "snapshots",
                "entities", "entity_versions", "notes", "runs", "tasks", "settings", "writing_log", "audit_events",
                "character_states", "character_knowledge", "character_appearances",
                "character_relationships", "character_domain_versions",
                "character_state_suggestions",
                "world_maps", "world_map_versions", "world_rule_evidence",
                "story_plot_lines", "story_plot_node_lines", "story_plot_levels", "agent_profiles",
                "story_plot_node_versions", "story_plot_edge_versions", "story_plot_line_versions",
                "agent_teams", "agent_team_members", "agent_project_memories", "agent_long_term_memories",
                "proposals", "proposal_reanalyses",
                "workflows", "workflow_runs", "workflow_tasks", "workflow_logs",
                "book_blueprints", "book_blueprint_runs",
                "research_documents", "research_citations",
                "decision_records", "decision_links", "chapter_volumes", "volume_chapters", "analysis_reports",
                "story_branches", "story_branch_versions",
            }
            self.assertTrue(expected_tables.issubset(tables))
            novel_columns = {row[1]: row for row in connection.execute("PRAGMA table_info(novels)")}
            self.assertEqual(novel_columns["project_type_id"][3], 0)
            self.assertEqual(novel_columns["custom_fields"][3], 1)
            self.assertEqual(novel_columns["custom_fields"][4], "'{}'")
            project_type_columns = {row[1]: row for row in connection.execute("PRAGMA table_info(project_types)")}
            self.assertEqual(
                project_type_columns["schema_json"][4],
                "'[]'",
            )
            entity_columns = {row[1]: row for row in connection.execute("PRAGMA table_info(entities)")}
            self.assertEqual(entity_columns["status"][4], "'待整理'")
            self.assertEqual(entity_columns["tags_json"][4], "'[]'")
            self.assertEqual(entity_columns["revision"][4], "'1'")
            self.assertIn("updated_at", entity_columns)
            self.assertIn("ocean_json", entity_columns)
            self.assertIn("rule_revision", entity_columns)
            self.assertTrue(connection.execute("SELECT 1 FROM sqlite_master WHERE type='index' AND name='ix_entity_versions_entity_revision'").fetchone())
            run_columns = {row[1] for row in connection.execute("PRAGMA table_info(runs)")}
            self.assertIn("character_id", run_columns)
            run_foreign_keys = {row[3]: row[2] for row in connection.execute("PRAGMA foreign_key_list(runs)")}
            self.assertEqual(run_foreign_keys.get("character_id"), "entities")
            self.assertEqual(connection.execute("SELECT version_num FROM alembic_version").fetchone()[0], "0053_agent_long_term_memory")
        self.assertFalse((self.database_path.parent / "backups").exists())

    def test_character_profile_database_upgrades_without_rewriting_existing_data(self):
        configuration = Config(str(BACKEND_DIRECTORY / "alembic.ini"))
        configuration.set_main_option("sqlalchemy.url", f"sqlite:///{self.database_path}")
        command.upgrade(configuration, "0003_character_profiles")
        with sqlite3.connect(self.database_path) as connection:
            connection.execute("INSERT INTO novels(id,title,genre,cover,target,created_at,updated_at) VALUES ('existing','旧作','幻想','moon',80000,'created','updated')")
            connection.execute("INSERT INTO entities(id,novel_id,name,kind,content,created_at,jung_json) VALUES ('existing-character','existing','人物','角色','原有档案','created','{\"functions\":{\"Ni\":{\"strength\":72}}}')")
        upgrade_database(self.database_path)
        upgrade_database(self.database_path)
        with sqlite3.connect(self.database_path) as connection:
            row = connection.execute("SELECT content,jung_json,ocean_json FROM entities WHERE id='existing-character'").fetchone()
            self.assertEqual(row, ('原有档案', '{"functions":{"Ni":{"strength":72}}}', None))
        backups = list((self.database_path.parent / "backups").glob("*.pre-migration.*.sqlite3"))
        self.assertEqual(len(backups), 1)

    def test_agent_profile_scope_migration_preserves_legacy_profiles_as_global(self):
        configuration = Config(str(BACKEND_DIRECTORY / "alembic.ini"))
        configuration.set_main_option("sqlalchemy.url", f"sqlite:///{self.database_path}")
        command.upgrade(configuration, "0025_plot_graph_history")
        with sqlite3.connect(self.database_path) as connection:
            connection.execute(
                "INSERT INTO agent_profiles (id,name,role,system_prompt,created_at,updated_at) VALUES (?,?,?,?,?,?)",
                ("legacy-agent", "旧档案", "writer", "保留原配置", "created", "updated"),
            )
        upgrade_database(self.database_path)
        with sqlite3.connect(self.database_path) as connection:
            self.assertEqual(
                connection.execute("SELECT novel_id FROM agent_profiles WHERE id='legacy-agent'").fetchone()[0],
                None,
            )
            self.assertEqual(
                connection.execute("SELECT capabilities_json FROM agent_profiles WHERE id='legacy-agent'").fetchone()[0],
                "[]",
            )
            self.assertEqual(
                connection.execute("SELECT version_num FROM alembic_version").fetchone()[0],
                "0053_agent_long_term_memory",
            )

    def test_run_recovery_migration_repairs_partial_schema_safely(self):
        configuration = Config(str(BACKEND_DIRECTORY / "alembic.ini"))
        configuration.set_main_option("sqlalchemy.url", f"sqlite:///{self.database_path}")
        command.upgrade(configuration, "0028_agent_providers")
        with sqlite3.connect(self.database_path) as connection:
            connection.execute(
                "INSERT INTO novels (id,title,genre,cover,target,created_at,updated_at) VALUES (?,?,?,?,?,?,?)",
                ("partial-novel", "部分迁移作品", "幻想", "moon", 10000, "created", "updated"),
            )
            connection.execute(
                "INSERT INTO runs (id,novel_id,prompt,mode,status,applied,created_at,updated_at,context_json) VALUES (?,?,?,?,?,?,?,?,?)",
                ("partial-run", "partial-novel", "保留记录", "local", "interrupted", 0, "created", "updated", "{}"),
            )
            connection.execute("ALTER TABLE runs ADD COLUMN images_requested BOOLEAN NOT NULL DEFAULT 0")
            connection.execute("ALTER TABLE runs ADD COLUMN recovery_supported BOOLEAN NOT NULL DEFAULT 0")
            connection.execute("ALTER TABLE runs ADD COLUMN resumed_from_id TEXT")
        command.upgrade(configuration, "head")
        with sqlite3.connect(self.database_path) as connection:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(runs)")}
            foreign_keys = {row[2] for row in connection.execute("PRAGMA foreign_key_list(runs)")}
            index = connection.execute("PRAGMA index_list(runs)").fetchall()
            self.assertTrue({"images_requested", "recovery_supported", "resumed_from_id"}.issubset(columns))
            self.assertIn("runs", foreign_keys)
            self.assertTrue(any(row[1] == "ux_runs_resumed_from_id" and row[2] for row in index))
            self.assertEqual(
                connection.execute("SELECT id,prompt,images_requested,recovery_supported,resumed_from_id FROM runs").fetchone(),
                ("partial-run", "保留记录", 0, 0, None),
            )
            self.assertEqual(connection.execute("SELECT version_num FROM alembic_version").fetchone()[0], "0053_agent_long_term_memory")

    def test_plot_levels_upgrade_preserves_old_nodes_and_repeated_upgrade_keeps_configuration(self):
        self.create_legacy_database()
        configuration = Config(str(BACKEND_DIRECTORY / "alembic.ini"))
        configuration.set_main_option("sqlalchemy.url", f"sqlite:///{self.database_path}")
        command.upgrade(configuration, "0043_story_search")
        with sqlite3.connect(self.database_path) as connection:
            self.assertFalse(connection.execute("PRAGMA table_info(story_plot_levels)").fetchall())
            connection.execute("""
                INSERT INTO story_plot_nodes(id,novel_id,title,level,revision,created_at,updated_at)
                VALUES ('node','legacy-novel','转折','B',7,'created','updated')
            """)
            original = [row + ("",) * 4 for row in connection.execute("SELECT * FROM story_plot_nodes")]

        command.upgrade(configuration, "0045_plot_node_notes")
        levels = json.dumps([{"code": code, "name": f"等级{code}", "style": "outline"} for code in "DABCS"])
        with sqlite3.connect(self.database_path) as connection:
            connection.execute("PRAGMA foreign_keys = ON")
            self.assertEqual(connection.execute("SELECT version_num FROM alembic_version").fetchone(), ("0045_plot_node_notes",))
            self.assertEqual(connection.execute("SELECT * FROM story_plot_nodes").fetchall(), original)
            self.assertEqual(connection.execute("SELECT * FROM story_plot_levels").fetchall(), [])
            insert = "INSERT INTO story_plot_levels(novel_id,revision,levels_json,updated_at) VALUES (?,?,?,'saved')"
            for invalid in (("absent", 1, levels), ("legacy-novel", 0, levels), ("legacy-novel", 1, "[]")):
                with self.assertRaises(sqlite3.IntegrityError):
                    connection.execute(insert, invalid)
            connection.execute(insert, ("legacy-novel", 3, levels))
            with self.assertRaises(sqlite3.IntegrityError):
                connection.execute(insert, ("legacy-novel", 4, levels))

        command.stamp(configuration, "0043_story_search")
        command.upgrade(configuration, "0045_plot_node_notes")
        upgrade_database(self.database_path)
        with self.assertRaisesRegex(RuntimeError, "downgrade is disabled"):
            command.downgrade(configuration, "0043_story_search")
        with sqlite3.connect(self.database_path) as connection:
            self.assertEqual(connection.execute("SELECT version_num FROM alembic_version").fetchone(), ("0053_agent_long_term_memory",))
            self.assertEqual(connection.execute("SELECT * FROM story_plot_nodes").fetchall(), original)
            self.assertEqual(connection.execute(
                "SELECT novel_id,revision,levels_json,updated_at FROM story_plot_levels"
            ).fetchall(), [("legacy-novel", 3, levels, "saved")])
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_partial_node_notes_upgrade_preserves_existing_notes_and_legacy_history(self):
        self.create_legacy_database()
        configuration = Config(str(BACKEND_DIRECTORY / "alembic.ini"))
        configuration.set_main_option("sqlalchemy.url", f"sqlite:///{self.database_path}")
        command.upgrade(configuration, "0044_plot_levels")
        with sqlite3.connect(self.database_path) as connection:
            connection.execute("ALTER TABLE story_plot_nodes ADD COLUMN plot_logic TEXT NOT NULL DEFAULT ''")
            connection.execute("INSERT INTO story_plot_nodes(id,novel_id,title,revision,created_at,updated_at,plot_logic) "
                               "VALUES ('node','legacy-novel','雨夜',2,'created','updated','保留现有逻辑')")
            connection.execute("INSERT INTO story_plot_node_versions(id,node_id,novel_id,revision,snapshot_json,source,created_at) "
                               "VALUES ('history','node','legacy-novel',1,'{}','update','created')")
        for _ in range(2):
            command.upgrade(configuration, "0045_plot_node_notes")
            with sqlite3.connect(self.database_path) as connection:
                self.assertEqual(connection.execute(
                    "SELECT revision,author_notes,agent_notes,plot_logic,creative_intent FROM story_plot_nodes"
                ).fetchone(), (2, "", "", "保留现有逻辑", ""))
                self.assertEqual(connection.execute("SELECT snapshot_json FROM story_plot_node_versions").fetchone(), ("{}",))
                self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
            command.stamp(configuration, "0044_plot_levels")
        upgrade_database(self.database_path)

    def test_concurrent_upgrade_calls_are_serialized(self):
        self.create_legacy_database()

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(upgrade_database, self.database_path) for _ in range(2)]
            for future in futures:
                future.result()

        with sqlite3.connect(self.database_path) as connection:
            self.assertEqual(
                connection.execute("SELECT version_num FROM alembic_version").fetchone()[0],
                "0053_agent_long_term_memory",
            )
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_worldbuilding_downgrade_is_blocked_without_dropping_structured_data(self):
        self.create_legacy_database()
        upgrade_database(self.database_path)
        configuration = Config(str(BACKEND_DIRECTORY / "alembic.ini"))
        configuration.set_main_option("sqlalchemy.url", f"sqlite:///{self.database_path}")

        with self.assertRaisesRegex(RuntimeError, "downgrade is disabled"):
            command.downgrade(configuration, "0001_initial_schema")

        with sqlite3.connect(self.database_path) as connection:
            self.assertEqual(connection.execute("SELECT version_num FROM alembic_version").fetchone()[0], "0053_agent_long_term_memory")
            columns = {row[1] for row in connection.execute("PRAGMA table_info(entities)")}
            self.assertIn("tags_json", columns)
            self.assertTrue(connection.execute("SELECT 1 FROM sqlite_master WHERE name='entity_versions'").fetchone())

    def test_initialize_does_not_seed_templates_and_preserves_sqlite_row_access(self):
        with patch.object(main, "DATABASE", self.database_path):
            main.initialize()
            main.initialize()
            with main.database() as connection:
                row = connection.execute("SELECT id,title,project_type_id,custom_fields FROM novels LIMIT 1").fetchone()
                self.assertIsInstance(row, sqlite3.Row)
                self.assertIsNone(row["project_type_id"])
                self.assertEqual(row["custom_fields"], "{}")
                self.assertEqual(connection.execute("SELECT COUNT(*) FROM project_types").fetchone()[0], 0)
                self.assertEqual(connection.execute("SELECT COUNT(*) FROM novels").fetchone()[0], len(main.NOVELS))
                self.assertEqual(
                    connection.execute("SELECT COUNT(*) FROM chapter_versions").fetchone()[0],
                    sum(len(novel["chapters"]) for novel in main.NOVELS),
                )


if __name__ == "__main__":
    unittest.main()
