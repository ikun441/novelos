"""SQLite connection management and safe Alembic migration entry points."""
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import URL, create_engine, event
from sqlalchemy.engine import Engine


BACKEND_DIRECTORY = Path(__file__).resolve().parents[2]
APPLICATION_TABLES = {
    "novels",
    "chapters",
    "chapter_versions",
    "chapter_deletion_archives",
    "snapshots",
    "entities",
    "entity_versions",
    "notes",
    "runs",
    "tasks",
    "settings",
    "writing_log",
    "project_types",
    "audit_events",
    "agent_profiles",
    "agent_project_memories",
    "agent_long_term_memories",
    "agent_providers",
    "agent_teams",
    "agent_team_members",
    "proposals",
    "proposal_reanalyses",
    "workflows", "workflow_runs", "workflow_tasks", "workflow_logs",
    "book_blueprints", "book_blueprint_runs",
    "research_documents", "research_citations",
    "decision_records", "decision_links",
    "chapter_volumes", "volume_chapters",
    "analysis_reports",
    "story_branches", "story_branch_versions",
    "character_states",
    "character_knowledge",
    "character_appearances",
    "character_relationships",
    "character_domain_versions",
    "character_state_suggestions",
    "world_maps",
    "world_map_versions",
    "world_rule_evidence",
    "story_events",
    "story_event_references",
    "story_timelines",
    "story_timeline_events",
    "foreshadowings",
    "foreshadowing_links",
    "story_plot_levels",
    "story_plot_nodes",
    "story_plot_edges",
    "story_plot_node_references",
    "story_plot_line_versions",
    "story_plot_node_versions",
    "story_plot_edge_versions",
}


def _configure_sqlite(connection, _record) -> None:
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")


def make_engine(database_path: str | Path) -> Engine:
    path = Path(database_path).expanduser().resolve()
    engine = create_engine(
        URL.create("sqlite", database=str(path)),
        connect_args={"timeout": 15, "check_same_thread": False},
    )
    event.listen(engine, "connect", _configure_sqlite)
    return engine


@contextmanager
def database_connection(database_path: str | Path) -> Iterator[sqlite3.Connection]:
    engine = make_engine(database_path)
    try:
        with closing(engine.raw_connection()) as pooled_connection:
            connection = pooled_connection.driver_connection
            if not isinstance(connection, sqlite3.Connection):
                raise RuntimeError("无法取得 SQLite 数据库连接。")
            with connection:
                yield connection
    finally:
        engine.dispose()


def create_migration_backup(database_path: str | Path) -> Path | None:
    path = Path(database_path).expanduser().resolve()
    if not path.is_file():
        return None

    backup_directory = path.parent / "backups"
    backup_directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    backup_path = backup_directory / f"{path.stem}.pre-migration.{timestamp}.sqlite3"
    try:
        with sqlite3.connect(path) as source, sqlite3.connect(backup_path) as destination:
            source.backup(destination)
        backup_path.chmod(0o600)
    except BaseException:
        backup_path.unlink(missing_ok=True)
        raise
    return backup_path


def upgrade_database(database_path: str | Path) -> None:
    path = Path(database_path).expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    engine = make_engine(path)
    configuration = Config(str(BACKEND_DIRECTORY / "alembic.ini"))
    try:
        with engine.connect() as connection:
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            configuration.attributes["connection"] = connection
            try:
                command.upgrade(configuration, "head")
                connection.commit()
            except BaseException:
                connection.rollback()
                raise
    finally:
        engine.dispose()
