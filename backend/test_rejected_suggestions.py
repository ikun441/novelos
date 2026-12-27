import json
import unittest

from fastapi import HTTPException
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from backend.app.models import Base, Novel, ProjectType
from backend.app.models.decisions import DecisionLink, DecisionRecord
from backend.app.schemas.proposals import ProposalEvidence
from backend.app.services.rejected_suggestions import ensure_new_suggestion


STAMP = "2026-01-01T00:00:00+00:00"
SUGGESTION = "让信使从北门离开。"


def quote(excerpt, source_type="chapter", source_id="source", label="原文摘录"):
    return ProposalEvidence(source_type=source_type, source_id=source_id, label=label, excerpt=excerpt)


class RejectedSuggestionTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        self.addCleanup(self.engine.dispose)
        with self.engine.begin() as connection:
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            Base.metadata.create_all(connection, tables=[
                ProjectType.__table__, Novel.__table__, DecisionRecord.__table__, DecisionLink.__table__,
            ])
        self.session = Session(self.engine)
        self.addCleanup(self.session.close)
        for novel_id in ("book", "other"):
            self.session.add(Novel(
                id=novel_id, title=novel_id, genre="悬疑", cover="moon", target=1000,
                created_at=STAMP, updated_at=STAMP,
            ))
        self.session.flush()

    def decision(self, identifier, suggestion=SUGGESTION, evidence=(), novel_id="book", status="rejected",
                 targets=(("chapter", "gate"),), origin="proposal"):
        record = DecisionRecord(
            id=identifier, novel_id=novel_id, title="旧标题", original_content="门外无人。",
            suggested_content=suggestion, reason="旧建议原因", author_decision="作者的私密意见",
            status=status, original_status="rejected" if status == "superseded" else status, origin=origin,
            proposal_id=identifier if origin == "proposal" else None,
            evidence_json=json.dumps([item.model_dump() for item in evidence], ensure_ascii=False),
            created_at=STAMP, updated_at=STAMP,
        )
        self.session.add(record)
        self.session.flush()
        for target_type, target_id in targets:
            self.session.add(DecisionLink(
                decision_id=identifier, novel_id=novel_id, target_type=target_type, target_id=target_id,
            ))
        self.session.flush()
        return record

    def check(self, suggestion=SUGGESTION, evidence=(), chapter_id="gate", novel_id="book"):
        return ensure_new_suggestion(self.session, novel_id, chapter_id, suggestion, list(evidence))

    def blocked(self, **kwargs):
        with self.assertRaises(HTTPException) as caught:
            self.check(**kwargs)
        self.assertEqual(caught.exception.status_code, 409)
        self.assertIn("证据", caught.exception.detail)
        return caught.exception.detail

    def test_only_rejected_chapter_links_in_the_requested_novel_apply(self):
        self.assertIsNone(self.check())
        self.decision("foreign", novel_id="other")
        self.decision("next", targets=(("chapter", "next"),))
        self.decision("different-kind", targets=(("character", "gate"), ("plot_node", "gate"), ("proposal", "gate")))
        self.decision("unlinked", targets=())
        for status in ("accepted", "revised", "superseded"):
            self.decision(status, status=status)
        self.assertIsNone(self.check())
        self.blocked(novel_id="other")
        self.blocked(chapter_id="next")

    def test_author_decision_covers_each_link_until_superseded(self):
        record = self.decision("manual", origin="author", targets=(("chapter", "gate"), ("chapter", "bridge")))
        self.blocked()
        self.blocked(chapter_id="bridge")
        self.assertIsNone(self.check(chapter_id="road"))
        replacement = self.decision("replacement", status="accepted", origin="author")
        record.status = "superseded"
        record.superseded_by_id = replacement.id
        replacement.supersedes_id = record.id
        self.session.flush()
        self.assertIsNone(self.check())
        self.assertIsNone(self.check(chapter_id="bridge"))

    def test_normalization_preserves_meaningful_changes_and_keeps_details_private(self):
        previous = "北门 Café Straße ①!"
        self.decision("private-decision", previous, [quote("隐秘的旧证据")])
        equivalent = "\ufeff北\u200b门　ＣａＦｅ\u2060\n\u0301\tＳＴＲＡＳＳＥ\u200d１！\u200c"
        detail = self.blocked(suggestion=equivalent, evidence=[quote("隐秘的旧证据", label="另一个说法")])
        self.assertEqual(detail, self.blocked(suggestion=previous))
        for private in (previous, equivalent, "北门", "隐秘的旧证据", "另一个说法", "旧标题", "作者的私密意见", "private-decision"):
            self.assertNotIn(private, detail)
        self.assertIsNone(self.check(suggestion="南门 Café Straße ①!"))
        self.assertIsNone(self.check(suggestion="北门 Café Straße ①?"))

    def test_empty_excerpts_and_new_task_outputs_are_not_evidence(self):
        self.decision("old", evidence=[quote("上次任务的结论", "task", "old-task")])
        self.blocked()
        self.blocked(evidence=[quote("完全不同的任务结论", "task", "new-task", "最新依据")])
        self.blocked(evidence=[
            quote(""), quote(" \t　\n", "entity"), quote("\u200b\u200d\u2060\ufeff\ufe0f", "note"),
            quote("新任务自述", "task", "another-task"),
        ])
        self.blocked(evidence=[quote("上次任务的结论", "note", "copied")])
        self.blocked(evidence=[quote("。！？"), quote("让信使从北门离开。"), quote("上次任务的结论！")])

    def test_relabeling_copying_and_shortening_excerpts_do_not_bypass_rejection(self):
        self.decision("old", evidence=[quote("信使已在 Gate Ａ 的桥边等候。", "entity")])
        for excerpt in ("信使已在 Gate Ａ 的桥边等候。", "信使已在", "GATE a的桥边", "边等候。", "\u200b桥\u2060 边"):
            with self.subTest(excerpt=excerpt):
                self.blocked(evidence=[
                    quote(excerpt, "entity", "source", "重命名"), quote(excerpt, "chapter", "another"),
                    quote(excerpt, "note", "copied"), quote(excerpt, "note", "copied"),
                ])

    def test_one_fresh_verified_excerpt_is_sufficient_even_from_the_same_source(self):
        self.decision("old", evidence=[quote("桥已封闭")])
        for source_type in ("chapter", "entity", "note"):
            with self.subTest(source_type=source_type):
                self.assertIsNone(self.check(evidence=[
                    quote("桥已封闭"), quote("新结论", "task"), quote("桥已封闭，渡船仍在。", source_type),
                ]))
        self.assertIsNone(self.check(evidence=[quote("北门仍有守卫")]))

    def test_evidence_is_compared_against_all_matching_active_rejections_only(self):
        self.decision("first", evidence=[quote("城外暴雨")])
        self.decision("second", "让信使\n从北门离开。", [quote("河水上涨", "note")])
        self.decision("retired", evidence=[quote("仍有渡船")], status="superseded")
        self.decision("different", "让信使入城。", [quote("北门可通行")])
        self.decision("elsewhere", evidence=[quote("有人接应")], novel_id="other")
        self.blocked(evidence=[quote("城外暴雨"), quote("水上涨")])
        for excerpt in ("仍有渡船", "北门可通行", "有人接应", "暴雨河水"):
            with self.subTest(excerpt=excerpt):
                self.assertIsNone(self.check(evidence=[quote(excerpt)]))

    def test_large_repetitive_chapter_and_history_use_one_read(self):
        body = "城门" * 99999
        for index in range(20):
            self.decision(str(index), suggestion=f"另一条建议{index}")
        self.decision("long", body, [quote("河水" * 1000)])
        statements = []
        event.listen(self.engine, "before_cursor_execute", lambda conn, cursor, sql, *args: statements.append(sql))
        self.blocked(suggestion="\u200b" + body + "\n", evidence=[quote("河水" * 999)])
        self.assertEqual(len(statements), 1)
        self.assertTrue(statements[0].lstrip().upper().startswith("SELECT"))
        self.assertIsNone(self.check(suggestion=body + "开"))


if __name__ == "__main__":
    unittest.main()
