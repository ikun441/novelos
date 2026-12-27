import json
import sqlite3
import unittest
from unittest.mock import Mock, patch

from sqlalchemy import column, create_engine, func, select, table, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from backend.app.services.research_search import install_research_index, research_matches


DOCUMENTS = table(
    "research_documents", column("id"), column("novel_id"), column("title"), column("source"),
    column("category"), column("tags_json"), column("content"),
)


class ResearchSearchTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite:///:memory:")
        self.addCleanup(engine.dispose)
        self.connection = engine.connect()
        self.addCleanup(self.connection.close)
        self.connection.exec_driver_sql("PRAGMA foreign_keys=ON")
        self.connection.exec_driver_sql("BEGIN IMMEDIATE")
        self.connection.execute(text("CREATE TABLE novels(id TEXT PRIMARY KEY)"))
        self.connection.execute(text("INSERT INTO novels VALUES ('book'), ('other')"))
        self.connection.execute(text("""
            CREATE TABLE research_documents (
                rowid INTEGER PRIMARY KEY, id TEXT NOT NULL UNIQUE,
                novel_id TEXT NOT NULL REFERENCES novels(id) ON DELETE CASCADE,
                title TEXT NOT NULL, source TEXT NOT NULL, category TEXT NOT NULL,
                tags_json TEXT NOT NULL, content TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 1
            )
        """))
        self.session = Session(self.connection)
        self.addCleanup(self.session.close)

    def install(self):
        if not install_research_index(self.connection):
            self.skipTest("SQLite FTS5 trigram is unavailable")

    def document(self, document_id, novel_id="book", **fields):
        values = {"title": "", "source": "", "category": "", "tags_json": "[]", "content": ""}
        self.connection.execute(DOCUMENTS.insert().values(
            id=document_id, novel_id=novel_id, **(values | fields),
        ))

    def search(self, query, expected_mode, novel_id="book"):
        condition, mode = research_matches(self.session, novel_id, query)
        self.assertEqual(mode, expected_mode)
        return self.session.scalars(select(DOCUMENTS.c.id).where(condition).order_by(DOCUMENTS.c.id)).all()

    def index_hits(self, term):
        return self.connection.scalars(text("""
            SELECT rowid FROM research_documents_fts WHERE research_documents_fts MATCH :term ORDER BY rowid
        """), {"term": term}).all()

    def test_backfill_insert_update_delete_and_foreign_key_cascade(self):
        self.document("before", title="迁移前标题", content="初始正文")
        self.install()
        self.assertEqual(self.search("迁移前", "fts5"), ["before"])
        self.assertEqual(self.index_hits("初始正文"), [1])
        self.document("after", content="新建正文")
        self.document("outside", "other", content="新建正文")
        self.assertEqual(self.search("新建正文", "fts5"), ["after"])
        self.assertEqual(self.index_hits("新建正文"), [2, 3])
        self.connection.execute(text("""
            UPDATE research_documents SET title='改过标题', content='修改正文', rowid=10 WHERE id='before'
        """))
        self.assertEqual(self.index_hits("初始正文"), [])
        self.assertEqual(self.index_hits("迁移前"), [])
        self.assertEqual(self.index_hits("修改正文"), [10])
        self.assertEqual(self.search("改过标题", "fts5"), ["before"])
        self.connection.execute(DOCUMENTS.delete().where(DOCUMENTS.c.id == "after"))
        self.assertEqual(self.index_hits("新建正文"), [3])
        self.connection.execute(text("DELETE FROM novels WHERE id='book'"))
        self.assertEqual(self.index_hits("修改正文"), [])
        self.assertEqual(self.search("新建正文", "fts5", "other"), ["outside"])
        self.install()
        self.assertEqual(self.index_hits("新建正文"), [3])
        self.assertTrue(self.connection.in_transaction())

    def test_revision_and_unchanged_fields_do_not_write_the_index(self):
        self.install()
        self.document("cited", content="长篇资料" * 10000)
        self.connection.commit()
        for assignment in ("revision=revision+1", "content=content", "rowid=rowid"):
            with self.subTest(assignment=assignment):
                before = self.connection.scalar(text("SELECT total_changes()"))
                self.connection.execute(text(f"UPDATE research_documents SET {assignment} WHERE id='cited'"))
                self.connection.commit()
                self.assertEqual(self.connection.scalar(text("SELECT total_changes()")) - before, 1)
        self.assertEqual(self.search("长篇资料", "fts5"), ["cited"])

    def test_each_indexed_field_refreshes_its_terms(self):
        self.install()
        self.document("edited")
        for field in ("title", "source", "category", "tags_json", "content"):
            with self.subTest(field=field):
                for prefix in ("原始", "修改"):
                    term = prefix + field
                    value = json.dumps([term], ensure_ascii=False) if field == "tags_json" else term
                    self.connection.execute(DOCUMENTS.update().values({field: value}))
                    self.assertEqual(self.index_hits(term), [1])
                self.assertEqual(self.index_hits("原始" + field), [])
        self.connection.execute(text("""
            INSERT INTO research_documents_fts(research_documents_fts, rank) VALUES ('integrity-check', 1)
        """))

    def test_rowid_only_update_moves_terms_and_vacuum_preserves_hits(self):
        self.install()
        self.document("moved", source="史料来源")
        self.assertEqual(self.index_hits("史料来源"), [1])
        self.connection.execute(text("UPDATE research_documents SET rowid=42 WHERE id='moved'"))
        self.assertEqual(self.index_hits("史料来源"), [42])
        self.connection.commit()
        self.connection.exec_driver_sql("VACUUM")
        self.assertEqual(self.index_hits("史料来源"), [42])
        self.assertEqual(self.search("史料来源", "fts5"), ["moved"])

    def test_same_row_update_and_rollback_restore_index_terms(self):
        self.install()
        self.document("draft", tags_json='["古城地图"]', content="保留的正文")
        with self.session.begin_nested() as savepoint:
            self.session.execute(DOCUMENTS.update().where(DOCUMENTS.c.id == "draft").values(
                tags_json='["城防工事"]',
            ))
            self.assertEqual(self.search("古城地图", "fts5"), [])
            self.assertEqual(self.search("城防工事", "fts5"), ["draft"])
            self.assertEqual(self.search("保留的正文", "fts5"), ["draft"])
            savepoint.rollback()
        self.assertEqual(self.search("古城地图", "fts5"), ["draft"])
        self.assertEqual(self.index_hits("城防工事"), [])

    def check_literals(self, long_mode):
        fields = {
            "title": "城南旧事甲乙", "source": "丙报纸 Archive 9", "category": "地方志",
            "tags_json": json.dumps(["历史资料", "海运"], ensure_ascii=False),
            "content": '  中文 ABC   空格，。！ "引文" NEAR(foo) AND bar OR * : - + ^ %_\\ """ 末尾\n下一行 🌊🎣港',
        }
        self.document("hit", **fields)
        self.document("miss", content="城南 旧事 甲 乙 丙 ABCD foo bar 12 末尾下一行")
        self.document("outside", "other", **fields)
        self.assertEqual(self.search("", "all"), ["hit", "miss"])
        self.assertEqual(self.search("", "all", "missing"), [])
        for query in ["%", "_", "海运", "%_", '"', "  ", "\\", "城南旧", "报纸 A", "地方志", "历史资料",
                      "ABC   空", "   ", "，。！", '"引文"', '"""', "NEAR(foo)", "AND", "bar OR *",
                      ": - + ^", "%_\\", "末尾\n下", "🌊🎣港", " 中文 ", "城南旧事甲乙"]:
            with self.subTest(query=query):
                self.assertEqual(self.search(query, "substring" if len(query) < 3 else long_mode), ["hit"])
        for query in ["甲乙丙", "abc", '"海运"', "foo OR bar", '" OR *', "title:城南旧", "' OR 1=1 --", " 中文    "]:
            with self.subTest(query=query):
                self.assertEqual(self.search(query, long_mode), [])
        self.assertEqual(self.search("ABC", long_mode), ["hit", "miss"])
        self.assertEqual(self.search("历史资料", long_mode, "other"), ["outside"])
        self.assertEqual(self.search("南旧", "substring", "other"), ["outside"])

    def test_literal_substrings_without_index(self):
        self.check_literals("substring")

    def test_literal_substrings_with_trigram(self):
        self.install()
        self.check_literals("fts5")
        self.document("nul", content="开头中\x00末尾")
        self.assertEqual(self.search("中\x00末", "substring"), ["nul"])

    def check_tag_values(self, long_mode):
        self.document("empty")
        self.document("plain", tags_json=json.dumps(["港口", "海运"], ensure_ascii=False))
        self.document("punctuation", tags_json=json.dumps(["[甲,乙]"], ensure_ascii=False))
        self.document("quoted", tags_json=json.dumps(['甲"乙', '"海运"'], ensure_ascii=False))
        self.document("path", tags_json=json.dumps([r"甲\乙"], ensure_ascii=False))
        self.document("outside", "other", tags_json=json.dumps(['甲"乙', r"甲\乙", "[甲,乙]"], ensure_ascii=False))
        for query, expected in (
            ("[", ["punctuation"]), ("]", ["punctuation"]), (",", ["punctuation"]), (" ", []),
            ('"', ["quoted"]), ("\\", ["path"]), ('甲"乙', ["quoted"]), ('"海运"', ["quoted"]),
            (r"甲\乙", ["path"]), ("[甲,乙]", ["punctuation"]), ("海运", ["plain", "quoted"]),
            ("[]", []), ('["港口', []), ('运"]', []), ('", "', []), ('港口", "海运', []),
            (r'甲\"乙', []), (r"甲\\乙", []), ("港口海运", []),
        ):
            with self.subTest(query=query):
                self.assertEqual(self.search(query, "substring" if len(query) < 3 else long_mode), expected)

    def test_tag_values_without_index(self):
        self.check_tag_values("substring")

    def test_tag_values_with_trigram(self):
        self.install()
        self.check_tag_values("fts5")

    def test_composes_with_filters_counts_and_pagination(self):
        self.install()
        for document_id in ("alpha", "beta", "gamma"):
            self.document(document_id, content="同一关键词", category="档案")
        self.document("excluded", content="同一关键词", category="其他")
        self.document("outside", "other", content="同一关键词", category="档案")
        for query in ("", "关键", "关键词"):
            condition, mode = research_matches(self.session, "book", query)
            filters = (condition, DOCUMENTS.c.category == "档案")
            count = select(func.count()).select_from(DOCUMENTS).where(*filters)
            page = select(DOCUMENTS.c.id).where(*filters).order_by(DOCUMENTS.c.id).offset(1).limit(1)
            self.assertEqual(self.session.scalar(count), 3, mode)
            self.assertEqual(self.session.scalars(page).all(), ["beta"], mode)

    def test_missing_module_or_tokenizer_keeps_documents_searchable(self):
        self.document("original", source="纸质档案")
        for message in ("no such module: fts5", "no such tokenizer: trigram", "error in tokenizer constructor"):
            with self.subTest(message=message):
                error = OperationalError("CREATE VIRTUAL TABLE", (), sqlite3.OperationalError(message))
                with patch.object(self.connection, "execute", side_effect=error):
                    self.assertFalse(install_research_index(self.connection))
                with patch.object(self.session, "execute", side_effect=error):
                    condition, mode = research_matches(self.session, "book", "纸质档案")
                self.assertEqual(mode, "substring")
                self.assertEqual(self.session.scalars(select(DOCUMENTS.c.id).where(condition)).all(), ["original"])
        self.assertEqual(self.connection.scalar(text("SELECT count(*) FROM sqlite_master WHERE type='trigger'")), 0)
        self.document("later", title="纸质档案")
        self.assertEqual(self.search("纸质档案", "substring"), ["later", "original"])

    def test_unrelated_database_errors_are_not_silently_downgraded(self):
        error = OperationalError("CREATE VIRTUAL TABLE", (), sqlite3.OperationalError("database is locked"))
        with patch.object(self.connection, "execute", side_effect=error), self.assertRaises(OperationalError):
            install_research_index(self.connection)
        with patch.object(self.session, "execute", side_effect=error), self.assertRaises(OperationalError):
            research_matches(self.session, "book", "测试词")

    def test_replacement_retriever_cannot_remove_novel_scope(self):
        self.document("inside")
        self.document("outside", "other")
        retriever = Mock(return_value=(DOCUMENTS.c.id.in_(["inside", "outside"]), "vector"))
        self.session.info["research_retriever"] = retriever
        self.assertEqual(self.search("", "all"), ["inside"])
        retriever.assert_not_called()
        self.assertEqual(self.search("目标资料", "vector"), ["inside"])
        retriever.assert_called_once_with(self.session, "book", "目标资料")


if __name__ == "__main__":
    unittest.main()
