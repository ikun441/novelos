"""Novel-scoped literal search over research documents."""
from collections.abc import Callable

from sqlalchemy import ColumnElement, column, func, or_, select, table, text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session


ResearchRetriever = Callable[[Session, str, str], tuple[ColumnElement[bool], str]]
_FIELDS = ("title", "source", "category", "tags_json", "content")
_INDEX = table("research_documents_fts", column("rowid"), column("research_documents_fts"))
_UNSUPPORTED = (
    "no such module: fts5", "no such tokenizer: trigram", "error in tokenizer constructor",
)


def install_research_index(connection: Connection) -> bool:
    fields = ", ".join(_FIELDS)
    try:
        connection.execute(text(f"""
            CREATE VIRTUAL TABLE IF NOT EXISTS research_documents_fts USING fts5(
                {fields}, content='research_documents', content_rowid='rowid',
                tokenize='trigram case_sensitive 1'
            )
        """))
    except OperationalError as error:
        if str(error.orig).lower().startswith(_UNSUPPORTED):
            return False
        raise

    old_fields = ", ".join(f"old.{field}" for field in _FIELDS)
    new_fields = ", ".join(f"new.{field}" for field in _FIELDS)
    remove = f"""
        INSERT INTO research_documents_fts(research_documents_fts, rowid, {fields})
        VALUES ('delete', old.rowid, {old_fields});
    """
    add = f"""
        INSERT INTO research_documents_fts(rowid, {fields})
        VALUES (new.rowid, {new_fields});
    """
    for operation, body in (("insert", add), ("delete", remove)):
        connection.execute(text(f"""
            CREATE TRIGGER IF NOT EXISTS research_documents_fts_{operation}
            AFTER {operation} ON research_documents BEGIN
                {body}
            END
        """))
    connection.execute(text("DROP TRIGGER IF EXISTS research_documents_fts_update"))
    connection.execute(text(f"""
        CREATE TRIGGER research_documents_fts_update
        AFTER UPDATE OF {fields}, rowid ON research_documents
        WHEN (old.rowid, {old_fields}) IS NOT (new.rowid, {new_fields})
        BEGIN
            {remove}
            {add}
        END
    """))
    connection.execute(text("INSERT INTO research_documents_fts(research_documents_fts) VALUES ('rebuild')"))
    return True


def _index_available(session: Session) -> bool:
    try:
        session.execute(text("SELECT rowid FROM research_documents_fts LIMIT 0")).close()
    except OperationalError as error:
        if str(error.orig).lower().startswith((*_UNSUPPORTED, "no such table: research_documents_fts")):
            return False
        raise
    return True


def research_matches(session: Session, novel_id: str, query: str) -> tuple[ColumnElement[bool], str]:
    scope = column("research_documents.novel_id", is_literal=True) == novel_id
    if not query:
        return scope, "all"

    retriever: ResearchRetriever | None = session.info.get("research_retriever")
    if retriever is not None:
        condition, mode = retriever(session, novel_id, query)
        return scope & condition, mode

    tags = func.json_each(column("research_documents.tags_json", is_literal=True)).table_valued("value")
    tag_match = select(1).select_from(tags).where(func.instr(tags.c.value, query) > 0).exists()
    if len(query) < 3 or "\x00" in query or not _index_available(session):
        condition = or_(*(func.instr(column(f"research_documents.{field}", is_literal=True), query) > 0
                          for field in _FIELDS if field != "tags_json"))
        return scope & (condition | tag_match), "substring"

    phrase = '-tags_json : "' + query.replace('"', '""') + '"'
    rowids = select(_INDEX.c.rowid).where(_INDEX.c.research_documents_fts.match(phrase))
    condition = column("research_documents.rowid", is_literal=True).in_(rowids)
    return scope & (condition | tag_match), "fts5"
