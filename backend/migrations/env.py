import sys
from logging.config import fileConfig
from pathlib import Path

from alembic import context
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import inspect
from sqlalchemy.engine import make_url


CONFIG = context.config
BACKEND_DIRECTORY = Path(CONFIG.config_file_name).resolve().parent
REPOSITORY_DIRECTORY = BACKEND_DIRECTORY.parent
if str(REPOSITORY_DIRECTORY) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_DIRECTORY))

from backend.app.core.database import (  # noqa: E402
    APPLICATION_TABLES,
    create_migration_backup,
    make_engine,
)
from backend.app.models import Base  # noqa: E402

if CONFIG.config_file_name is not None:
    fileConfig(CONFIG.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def run_connection(connection) -> None:
    tables = set(inspect(connection).get_table_names())
    application_tables = tables & APPLICATION_TABLES
    script = ScriptDirectory.from_config(CONFIG)
    migration_context = MigrationContext.configure(connection)
    current_revisions = set(migration_context.get_current_heads())
    target_revisions = set(script.get_heads())

    if application_tables and current_revisions != target_revisions:
        database_path = connection.engine.url.database
        if database_path and database_path != ":memory:":
            create_migration_backup(database_path)

    if application_tables and "alembic_version" not in tables:
        migration_context.stamp(script, "base")

    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        render_as_batch=True,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connection = CONFIG.attributes.get("connection")
    if connection is not None:
        run_connection(connection)
        return

    database_url = make_url(CONFIG.get_main_option("sqlalchemy.url"))
    if database_url.get_backend_name() != "sqlite":
        raise RuntimeError("NovelOS Phase 1 migrations currently support SQLite only.")

    database_path = database_url.database
    if database_path and database_path != ":memory:":
        database_path = Path(database_path).expanduser()
        if not database_path.is_absolute():
            database_path = BACKEND_DIRECTORY / database_path
        database_path.parent.mkdir(parents=True, exist_ok=True)
        engine = make_engine(database_path)
    else:
        from sqlalchemy import create_engine

        engine = create_engine(database_url)

    try:
        with engine.begin() as connection:
            run_connection(connection)
    finally:
        engine.dispose()


if context.is_offline_mode():
    raise RuntimeError("Offline SQL generation is unsupported; run migrations against a local SQLite database.")
run_migrations_online()
