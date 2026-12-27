"""Local, novel-scoped literal search over current knowledge and writing records."""
from collections.abc import Collection

from sqlalchemy import ColumnElement, column, func, literal_column, or_, select, table, text
from sqlalchemy.engine import Connection
from sqlalchemy.engine.mock import MockConnection
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session


_KNOWLEDGE_FIELDS = {
    "entities": ("name", "kind", "content", "scope", "notes", "tags_json"),
    "decision_records": ("title", "author_decision", "suggested_content", "reason"),
}
_STORY_FIELDS = {
    "chapters": ("title", "content"),
    "story_plot_nodes": ("title", "summary", "kind"),
    "story_plot_lines": ("name", "description", "kind"),
}
_FIELDS = _KNOWLEDGE_FIELDS | _STORY_FIELDS
_OPERATIONS = ("insert", "delete", "update")
_UNSUPPORTED = ("no such module: fts5", "no such tokenizer: trigram", "error in tokenizer constructor")
_MAX_PHRASE = 64


def _tags(prefix: str) -> str:
    value = f"{prefix}.tags_json"
    return f"CASE WHEN json_valid({value}) THEN {value} ELSE '[]' END"


def _values(source: str, prefix: str) -> str:
    return ", ".join(
        f"(SELECT group_concat(value, char(10)) FROM json_each({_tags(prefix)}) "
        "WHERE type = 'text' AND typeof(key) = 'integer')"
        if field == "tags_json" else f"{prefix}.{field}"
        for field in _FIELDS[source]
    )


def _drop_triggers(connection: Connection, sources: Collection[str]) -> None:
    for source in sources:
        for operation in _OPERATIONS:
            connection.exec_driver_sql(f"DROP TRIGGER IF EXISTS {source}_fts_{operation}")


def _begin_ddl(connection: Connection) -> None:
    """Keep DDL and savepoints inside the caller's transaction in sqlite3 legacy mode."""
    driver = connection.connection.driver_connection
    if driver is not None and not driver.in_transaction:
        connection.exec_driver_sql("BEGIN")


def drop_knowledge_index(connection: Connection) -> None:
    if isinstance(connection, MockConnection):
        return
    _begin_ddl(connection)
    _drop_triggers(connection, _KNOWLEDGE_FIELDS)
    for source in _KNOWLEDGE_FIELDS:
        connection.exec_driver_sql(f"DROP TABLE IF EXISTS {source}_fts_keys")
        try:
            connection.exec_driver_sql(f"DROP TABLE IF EXISTS {source}_fts")
        except OperationalError as error:
            if not str(error.orig).lower().startswith(_UNSUPPORTED):
                raise


def _install(connection: Connection, source: str) -> None:
    """Map text IDs to explicit integer keys, never to VACUUM-sensitive source rowids.

    SQLite REPLACE may bypass delete triggers. Discard any old mapping on insertion
    and never recycle its docid, so leftover postings cannot identify a new record.
    """
    index = f"{source}_fts"
    keys = f"{index}_keys"
    fields = ", ".join(_FIELDS[source])
    connection.execute(text(f"""
        CREATE VIRTUAL TABLE IF NOT EXISTS {index} USING fts5(
            {fields}, content='', tokenize='trigram case_sensitive 1'
        )
    """))
    connection.execute(text(f"INSERT INTO {index}({index}) VALUES ('delete-all')"))
    connection.execute(text(f"""
        CREATE TABLE IF NOT EXISTS {keys} (
            docid INTEGER PRIMARY KEY AUTOINCREMENT, source_id TEXT NOT NULL UNIQUE, novel_id TEXT NOT NULL
        )
    """))
    connection.execute(text(f"DELETE FROM {keys}"))
    connection.execute(text(f"INSERT INTO {keys}(source_id, novel_id) SELECT id, novel_id FROM {source}"))
    connection.execute(text(f"""
        INSERT INTO {index}(rowid, {fields})
        SELECT keys.docid, {_values(source, 'src')}
        FROM {source} AS src JOIN {keys} AS keys ON keys.source_id = src.id
    """))

    remove = f"""
        INSERT INTO {index}({index}, rowid, {fields})
        SELECT 'delete', docid, {_values(source, 'old')} FROM {keys} WHERE source_id = old.id;
        DELETE FROM {keys} WHERE source_id = old.id;
    """
    add = f"""
        DELETE FROM {keys} WHERE source_id = new.id;
        INSERT INTO {keys}(source_id, novel_id) VALUES (new.id, new.novel_id);
        INSERT INTO {index}(rowid, {fields})
        SELECT docid, {_values(source, 'new')} FROM {keys} WHERE source_id = new.id;
    """
    watched = ("id", "novel_id", *_FIELDS[source])
    changed = " OR ".join(f"old.{field} IS NOT new.{field}" for field in watched)
    for operation, body in (("insert", add), ("delete", remove), ("update", remove + add)):
        event = f"UPDATE OF {', '.join(watched)}" if operation == "update" else operation
        guard = f"WHEN {changed}" if operation == "update" else ""
        connection.execute(text(f"""
            CREATE TRIGGER {index}_{operation} AFTER {event} ON {source} {guard} BEGIN
                {body}
            END
        """))


def _install_indexes(connection: Connection, sources: Collection[str]) -> bool:
    """Rebuild one migration's indexes atomically without committing the caller's work."""
    if isinstance(connection, MockConnection):
        return False
    _begin_ddl(connection)
    try:
        with connection.begin_nested():
            _drop_triggers(connection, sources)
            for source in sources:
                _install(connection, source)
    except OperationalError as error:
        if not str(error.orig).lower().startswith(_UNSUPPORTED):
            raise
        _drop_triggers(connection, sources)
        return False
    return True


def install_knowledge_index(connection: Connection) -> bool:
    return _install_indexes(connection, _KNOWLEDGE_FIELDS)


def install_story_index(connection: Connection) -> bool:
    return _install_indexes(connection, _STORY_FIELDS)


def _available(session: Session, index: str) -> bool:
    try:
        session.execute(text(f"SELECT 1 FROM {index} JOIN {index}_keys ON docid = {index}.rowid LIMIT 0")).close()
        return session.scalar(text(f"""
            SELECT count(*) FROM sqlite_master WHERE type = 'trigger'
            AND name IN ('{index}_insert', '{index}_delete', '{index}_update')
        """)) == len(_OPERATIONS)
    except OperationalError as error:
        if str(error.orig).lower().startswith((*_UNSUPPORTED, f"no such table: {index}")):
            return False
        raise


def _matches(session: Session, source: str, novel_id: str, query: str) -> tuple[ColumnElement[bool], str]:
    """Bound trigram work, then verify the full query within one field or decoded tag."""
    scope = literal_column(f"{source}.novel_id") == novel_id
    if not query:
        return scope, "all"

    checks = [func.instr(literal_column(f"{source}.{field}"), query) > 0
              for field in _FIELDS[source] if field != "tags_json"]
    if source == "entities":
        tags = func.json_each(literal_column(_tags(source))).table_valued("key", "type", "value")
        checks.append(select(1).select_from(tags).where(
            tags.c.type == "text", func.typeof(tags.c.key) == "integer", func.instr(tags.c.value, query) > 0,
        ).exists())
    exact = or_(*checks)
    name = f"{source}_fts"
    if len(query) < 3 or "\x00" in query or not _available(session, name):
        return scope & exact, "substring"

    index = table(name, column("rowid"), column(name))
    keys = table(f"{name}_keys", column("docid"), column("source_id"), column("novel_id"))
    phrase = '"' + query[:_MAX_PHRASE].replace('"', '""') + '"'
    candidates = select(keys.c.source_id).select_from(index.join(keys, keys.c.docid == index.c.rowid)).where(
        keys.c.novel_id == novel_id, index.c[name].match(phrase),
    )
    return scope & literal_column(f"{source}.id").in_(candidates) & exact, "fts5"


def entity_matches(session: Session, novel_id: str, query: str) -> tuple[ColumnElement[bool], str]:
    return _matches(session, "entities", novel_id, query)


def decision_matches(session: Session, novel_id: str, query: str) -> tuple[ColumnElement[bool], str]:
    return _matches(session, "decision_records", novel_id, query)


def chapter_matches(session: Session, novel_id: str, query: str) -> tuple[ColumnElement[bool], str]:
    return _matches(session, "chapters", novel_id, query)


def plot_node_matches(session: Session, novel_id: str, query: str) -> tuple[ColumnElement[bool], str]:
    return _matches(session, "story_plot_nodes", novel_id, query)


def plot_line_matches(session: Session, novel_id: str, query: str) -> tuple[ColumnElement[bool], str]:
    return _matches(session, "story_plot_lines", novel_id, query)
