import json
import sqlite3
import unittest
from collections.abc import Callable
from typing import cast
from unittest.mock import Mock, patch

from sqlalchemy import ColumnElement, create_engine, create_mock_engine, delete, func, insert, select, text, update
from sqlalchemy.engine import Connection
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from backend.app.models import Base, DecisionRecord, Entity
from backend.app.services.knowledge_index import (
    decision_matches, drop_knowledge_index, entity_matches, install_knowledge_index,
)


Model = type[Entity] | type[DecisionRecord]
Matcher = Callable[[Session, str, str], tuple[ColumnElement[bool], str]]
MATCHES: dict[Model, Matcher] = {Entity: entity_matches, DecisionRecord: decision_matches}
BODY: dict[Model, str] = {Entity: "content", DecisionRecord: "suggested_content"}


class KnowledgeIndexTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite:///:memory:")
        self.addCleanup(engine.dispose)
        self.connection = engine.connect()
        self.addCleanup(self.connection.close)
        self.connection.exec_driver_sql("PRAGMA foreign_keys = ON")
        self.connection.exec_driver_sql("CREATE TABLE novels(id TEXT PRIMARY KEY)")
        self.connection.exec_driver_sql("INSERT INTO novels VALUES ('book'), ('other')")
        for model in MATCHES:
            Base.metadata.tables[model.__tablename__].create(self.connection)
        self.connection.commit()
        self.session = Session(self.connection)
        self.addCleanup(self.session.close)

    def install(self):
        if not install_knowledge_index(self.connection):
            self.skipTest("SQLite FTS5 trigram is unavailable")

    def add(self, model, identifier, body="", novel_id="book", **fields):
        if model is Entity:
            values = {"name": "", "kind": "", "content": body}
        else:
            values = {
                "title": "", "author_decision": "", "suggested_content": body, "reason": "",
                "original_content": "", "origin": "author", "original_status": "accepted", "status": "accepted",
            }
        self.connection.execute(insert(model).values(
            id=identifier, novel_id=novel_id, created_at="created", updated_at="updated", **(values | fields),
        ))

    def search(self, model, query, mode="fts5", novel_id="book"):
        condition, actual = MATCHES[model](self.session, novel_id, query)
        self.assertEqual(actual, mode)
        return self.session.scalars(select(model.id).where(condition).order_by(model.id)).all()

    def hits(self, model, query):
        index = f"{model.__tablename__}_fts"
        return self.connection.scalar(text(f"SELECT count(*) FROM {index} WHERE {index} MATCH :query"),
                                      {"query": query})

    def check_literals(self, long_mode):
        long_text = "归航之前未曾停靠" * 15
        body = '旧港口 \n灯塔 🌊🧭船 ABC   甲乙，。！ "引号" AND NEAR(x) %_\\ * :-+ ^ """ ' + long_text + "。\x00尾部文字"
        for model in MATCHES:
            self.add(model, "hit", body)
            self.add(model, "miss", long_text[:-1] + "错")
            self.add(model, "outside", body, "other")
            self.assertEqual(self.search(model, "", "all"), ["hit", "miss"])
            self.assertEqual(self.search(model, "", "all", "missing"), [])
            for query in ("港", "灯塔", "%_", '"', "\\", "🧭船", "。\x00尾", "旧港口", " \n灯", "🌊🧭船", "ABC",
                          "   ", "，。！", '"引号"', "AND", "NEAR(x)", "%_\\", "* :-+ ^", '"""', long_text, "尾部文字"):
                with self.subTest(model=model.__name__, query=query):
                    mode = "substring" if len(query) < 3 or "\x00" in query else long_mode
                    self.assertEqual(self.search(model, query, mode), ["hit"])
            for query in ("abc", '" OR *', "旧港口 OR 灯塔", "name:旧港口", "' OR 1=1 --", "ABC  甲"):
                self.assertEqual(self.search(model, query, long_mode), [])
            self.assertEqual(self.search(model, "旧港口", long_mode, "other"), ["outside"])
            self.assertEqual(self.search(model, "灯塔", "substring", "other"), ["outside"])

    def test_literal_substrings_without_index(self):
        self.check_literals("substring")

    def test_literal_substrings_with_index(self):
        self.install()
        self.check_literals("fts5")

    def test_long_query_checks_the_entire_suffix_before_pagination(self):
        self.install()
        prefix = "风雪过后" * 1000
        for model in MATCHES:
            self.add(model, "a", prefix + "城门未开")
            self.add(model, "b", "旧日" * 90000 + prefix + "城门已开")
            self.add(model, "c", prefix + "城门已开", "other")
            condition, mode = MATCHES[model](self.session, "book", prefix + "城门已开")
            self.assertEqual(mode, "fts5")
            page = select(model.id).where(condition).order_by(model.id).limit(1)
            self.assertEqual(self.session.scalars(page).all(), ["b"])

    def test_tags_are_decoded_and_matched_individually(self):
        labels = ["海运码头", "灯塔守卫", '甲"乙', r"甲\乙", "[潮,汐]", "🌊🧭船", "一\n二"]
        self.add(Entity, "match", tags_json=json.dumps(labels))
        self.add(Entity, "other", novel_id="other", tags_json=json.dumps(labels, ensure_ascii=False))
        self.add(Entity, "invalid", tags_json="not-json")
        self.add(Entity, "not-labels", tags_json='[12345, ["海运码头"], {"name":"海运码头"}]')
        for long_mode in ("substring", "fts5"):
            if long_mode == "fts5":
                self.install()
            for query in (*labels, "运码头", "守卫", "[", ",", '"', "\\"):
                mode = "substring" if len(query) < 3 else long_mode
                self.assertEqual(self.search(Entity, query, mode), ["match"])
            for query in ('["海运', '", "', "码头灯塔", "码头\n灯塔", r'甲\"乙', r"甲\\乙", r"\u6d77", "12345", "not-json"):
                self.assertEqual(self.search(Entity, query, long_mode), [])
        self.assertEqual(self.hits(Entity, "海运码头"), 2)

    def test_only_requested_fields_are_searchable_and_updates_remove_old_terms(self):
        self.add(Entity, "entity", status="禁搜状态", character_profile_json='{"name":"禁搜隐私"}',
                 relationships_json='["禁搜关系"]')
        self.add(DecisionRecord, "decision", original_content="禁搜原文", evidence_json='["禁搜证据"]')
        fields: dict[Model, tuple[str, ...]] = {
            Entity: ("name", "kind", "content", "scope", "notes", "tags_json"),
            DecisionRecord: ("title", "author_decision", "suggested_content", "reason"),
        }
        excluded = {Entity: ("禁搜状态", "禁搜隐私", "禁搜关系"), DecisionRecord: ("禁搜原文", "禁搜证据")}
        for model, terms in excluded.items():
            for term in terms:
                self.assertEqual(self.search(model, term, "substring"), [])
        self.install()
        for model, names in fields.items():
            for term in excluded[model]:
                self.assertEqual(self.search(model, term), [])
                self.assertEqual(self.hits(model, term), 0)
            for field in names:
                with self.subTest(field=field):
                    for prefix in ("原有", "修改"):
                        term = prefix + field
                        value = json.dumps([term]) if field == "tags_json" else term
                        self.connection.execute(update(model).values({field: value}))
                        self.assertEqual(self.hits(model, term), 1)
                        self.assertEqual(self.search(model, term), ["entity" if model is Entity else "decision"])
                    self.assertEqual(self.hits(model, "原有" + field), 0)

    def test_rebuild_drop_and_missing_trigger_fallback(self):
        for model in MATCHES:
            self.add(model, "old", "迁移前资料")
        self.install()
        for model in MATCHES:
            self.assertEqual(self.search(model, "迁移前"), ["old"])
            self.connection.exec_driver_sql(f"DROP TRIGGER {model.__tablename__}_fts_insert")
            self.add(model, "new", "缺失触发器")
            self.assertEqual(self.search(model, "缺失触发器", "substring"), ["new"])
        self.install()
        self.install()
        for model in MATCHES:
            self.assertEqual(self.search(model, "缺失触发器"), ["new"])
            self.assertEqual(self.hits(model, "迁移前"), 1)
        drop_knowledge_index(self.connection)
        drop_knowledge_index(self.connection)
        for model in MATCHES:
            self.add(model, "after", "卸载之后")
            self.assertEqual(self.search(model, "卸载之后", "substring"), ["after"])
        self.assertEqual(self.connection.scalar(text("SELECT count(*) FROM sqlite_master WHERE name LIKE '%_fts%'")), 0)

    def test_rowid_reassignment_vacuum_move_delete_and_novel_cascade(self):
        self.install()
        for model in MATCHES:
            self.add(model, "deleted", "待删资料")
            self.add(model, "inside", "本书关键词")
            self.add(model, "outside", "他书关键词", "other")
            self.connection.execute(delete(model).where(model.id == "deleted"))
            self.assertEqual(self.hits(model, "待删资料"), 0)
            self.connection.exec_driver_sql(f"UPDATE {model.__tablename__} SET rowid = rowid + 100")
        self.connection.commit()
        self.connection.exec_driver_sql("VACUUM")
        for model in MATCHES:
            self.assertEqual(self.search(model, "本书关键词"), ["inside"])
            self.assertEqual(self.search(model, "他书关键词"), [])
            self.assertEqual(self.search(model, "他书关键词", novel_id="other"), ["outside"])
            self.connection.execute(update(model).where(model.id == "inside").values(
                id="renamed", novel_id="other",
            ))
            self.assertEqual(self.search(model, "本书关键词"), [])
            self.assertEqual(self.search(model, "本书关键词", novel_id="other"), ["renamed"])
        self.connection.exec_driver_sql("DELETE FROM novels WHERE id = 'other'")
        for model in MATCHES:
            self.assertEqual(self.hits(model, "关键词"), 0)

    def test_transaction_rollback_restores_data_index_and_schema(self):
        self.install()
        self.connection.rollback()
        self.assertEqual(self.search(Entity, "未提交", "substring"), [])
        self.session.close()
        self.install()
        for model in MATCHES:
            self.add(model, "kept", "保留正文")
            self.add(model, "removed", "即将删除")
        self.connection.commit()
        with self.session.begin_nested() as savepoint:
            for model in MATCHES:
                self.session.execute(update(model).where(model.id == "kept").values({BODY[model]: "更新正文"}))
                self.session.execute(delete(model).where(model.id == "removed"))
                self.add(model, "added", "新增正文")
                self.assertEqual(self.search(model, "更新正文"), ["kept"])
            drop_knowledge_index(self.connection)
            savepoint.rollback()
        for model in MATCHES:
            self.assertEqual(self.search(model, "保留正文"), ["kept"])
            self.assertEqual(self.search(model, "即将删除"), ["removed"])
            self.assertEqual(self.hits(model, "新增正文"), 0)
            self.assertEqual(self.hits(model, "更新正文"), 0)

    def test_replace_on_unique_proposal_and_later_id_reuse_do_not_mix_books(self):
        self.connection.exec_driver_sql("PRAGMA recursive_triggers = OFF")
        self.install()
        self.add(DecisionRecord, "old", "旧版决定", proposal_id="proposal")
        row = self.connection.execute(select(DecisionRecord.__table__)).mappings().one()
        self.connection.execute(insert(DecisionRecord).prefix_with("OR REPLACE").values(
            dict(row) | {"id": "new", "suggested_content": "新版决定"},
        ))
        self.add(DecisionRecord, "old", "复用编号", "other")
        self.assertEqual(self.search(DecisionRecord, "旧版决定"), [])
        self.assertEqual(self.search(DecisionRecord, "新版决定"), ["new"])
        self.assertEqual(self.search(DecisionRecord, "复用编号", novel_id="other"), ["old"])
        self.assertEqual(self.search(DecisionRecord, "旧版决定", novel_id="other"), [])
        self.install()
        self.assertEqual(self.hits(DecisionRecord, "旧版决定"), 0)

    def test_status_filter_is_left_to_caller_and_does_not_reindex(self):
        self.install()
        for model in MATCHES:
            self.add(model, "first", "共有内容")
            self.add(model, "second", "共有内容")
            self.add(model, "third", "共有内容", "other")
        self.connection.commit()
        for model in MATCHES:
            status = "待确认" if model is Entity else "superseded"
            before = self.connection.scalar(text("SELECT total_changes()"))
            self.connection.execute(update(model).where(model.id == "first").values(
                status=status, revision=2, **{BODY[model]: getattr(model, BODY[model])},
            ))
            self.assertEqual(self.connection.scalar(text("SELECT total_changes()")) - before, 1)
            self.assertEqual(self.search(model, "共有内容"), ["first", "second"])
            condition, _ = MATCHES[model](self.session, "book", "共有内容")
            count = select(func.count()).select_from(model).where(condition, model.status == status)
            self.assertEqual(self.session.scalar(count), 1)

    def test_missing_fts_or_tokenizer_keeps_search_and_writes_available(self):
        for message in ("no such module: fts5", "no such tokenizer: trigram", "error in tokenizer constructor"):
            with self.subTest(message=message):
                error = OperationalError("CREATE", (), sqlite3.OperationalError(message))
                with patch.object(self.connection, "execute", side_effect=error):
                    self.assertFalse(install_knowledge_index(self.connection))
                for model in MATCHES:
                    self.add(model, message, message)
                    with patch.object(self.session, "execute", side_effect=error):
                        condition, mode = MATCHES[model](self.session, "book", message)
                    self.assertEqual(mode, "substring")
                    self.assertEqual(self.session.scalars(select(model.id).where(condition)).all(), [message])

    def test_failed_second_index_restores_or_disables_both_trigger_sets(self):
        self.install()
        execute = self.connection.execute

        def fail_second(statement):
            if "CREATE VIRTUAL TABLE IF NOT EXISTS decision_records_fts" in str(statement):
                raise OperationalError("CREATE", (), sqlite3.OperationalError(message))
            return execute(statement)

        for message, mode in (("database is locked", "fts5"), ("no such module: fts5", "substring")):
            with patch.object(self.connection, "execute", side_effect=fail_second):
                if mode == "fts5":
                    with self.assertRaises(OperationalError):
                        install_knowledge_index(self.connection)
                else:
                    self.assertFalse(install_knowledge_index(self.connection))
            for model in MATCHES:
                self.add(model, mode, message)
                self.assertEqual(self.search(model, message, mode), [mode])
        self.install()
        for model in MATCHES:
            self.assertEqual(self.search(model, "no such module"), ["substring"])

    def test_offline_bind_and_unrelated_database_errors(self):
        executor = Mock()
        offline = cast(Connection, create_mock_engine("sqlite://", executor))
        self.assertFalse(install_knowledge_index(offline))
        drop_knowledge_index(offline)
        executor.assert_not_called()
        error = OperationalError("SELECT", (), sqlite3.OperationalError("database is locked"))
        with patch.object(self.connection, "execute", side_effect=error), self.assertRaises(OperationalError):
            install_knowledge_index(self.connection)
        with patch.object(self.session, "execute", side_effect=error), self.assertRaises(OperationalError):
            entity_matches(self.session, "book", "长关键词")


if __name__ == "__main__":
    unittest.main()
