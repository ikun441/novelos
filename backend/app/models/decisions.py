"""Decision history with durable references to removable source material."""
import json

from sqlalchemy import CheckConstraint, ForeignKey, ForeignKeyConstraint, Index, Integer, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.models import Base


class DecisionRecord(Base):
    __tablename__ = "decision_records"
    __table_args__ = (
        UniqueConstraint("id", "novel_id", name="ux_decision_owner"),
        ForeignKeyConstraint(
            ["supersedes_id", "novel_id"], ["decision_records.id", "decision_records.novel_id"],
            deferrable=True, initially="DEFERRED",
        ),
        ForeignKeyConstraint(
            ["superseded_by_id", "novel_id"], ["decision_records.id", "decision_records.novel_id"],
            deferrable=True, initially="DEFERRED",
        ),
        CheckConstraint("typeof(revision) = 'integer' AND revision >= 1", name="ck_decision_revision"),
        CheckConstraint("origin IN ('author','proposal')", name="ck_decision_origin"),
        CheckConstraint("original_status IN ('accepted','rejected','revised')", name="ck_decision_original_status"),
        CheckConstraint("status = original_status OR status = 'superseded'", name="ck_decision_status"),
        CheckConstraint("supersedes_id IS NOT id AND superseded_by_id IS NOT id", name="ck_decision_no_self"),
        CheckConstraint("json_valid(evidence_json) AND json_type(evidence_json) = 'array'", name="ck_decision_evidence"),
        Index("ix_decision_novel_created", "novel_id", "created_at", "id"),
        Index("ix_decision_novel_status_created", "novel_id", "status", "created_at", "id"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    novel_id: Mapped[str] = mapped_column(Text, ForeignKey("novels.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(Text)
    original_content: Mapped[str] = mapped_column(Text)
    suggested_content: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text)
    author_decision: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    original_status: Mapped[str] = mapped_column(Text)
    origin: Mapped[str] = mapped_column(Text)
    supersedes_id: Mapped[str | None] = mapped_column(Text, unique=True)
    superseded_by_id: Mapped[str | None] = mapped_column(Text, unique=True)
    proposal_id: Mapped[str | None] = mapped_column(Text, unique=True)
    evidence_json: Mapped[str] = mapped_column(Text, default="[]", server_default="[]")
    revision: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    created_at: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[str] = mapped_column(Text)


class DecisionLink(Base):
    __tablename__ = "decision_links"
    __table_args__ = (
        ForeignKeyConstraint(
            ["decision_id", "novel_id"], ["decision_records.id", "decision_records.novel_id"], ondelete="CASCADE",
        ),
        CheckConstraint("target_type IN ('character','world','chapter','plot_node','proposal')", name="ck_decision_target"),
        Index("ix_decision_link_target", "novel_id", "target_type", "target_id", "decision_id"),
    )

    decision_id: Mapped[str] = mapped_column(Text, primary_key=True)
    target_type: Mapped[str] = mapped_column(Text, primary_key=True)
    target_id: Mapped[str] = mapped_column(Text, primary_key=True)
    novel_id: Mapped[str] = mapped_column(Text)


def proposal_decision_values(proposal: dict) -> dict:
    """Build the same snapshot from a persisted proposal or its repository view."""
    outcomes = {
        "approved": ("accepted", "批准提案"),
        "rejected": ("rejected", "拒绝提案"),
        "revised": ("revised", "部分接受提案" if proposal.get("decision_type") == "partial" else "修改后批准提案"),
        "superseded": ("superseded", "取代提案"),
    }
    if proposal["status"] not in outcomes:
        raise ValueError("只有已批准、修改、拒绝或被取代的提案可以生成决策记录。")
    status, description = outcomes[proposal["status"]]
    stamp = proposal.get("decided_at") or proposal.get("updated_at") or proposal["created_at"]
    evidence = proposal.get("evidence_json")
    if evidence is None:
        evidence = json.dumps(proposal.get("evidence", []), ensure_ascii=False)
    suggested = proposal["suggested_content"]
    if status == "revised" and proposal.get("accepted_content") is not None:
        suggested = proposal["accepted_content"]
    return {
        "id": "decision-" + proposal["id"], "novel_id": proposal["novel_id"],
        "title": proposal["title"], "original_content": proposal["original_content"],
        "suggested_content": suggested, "reason": proposal.get("reason") or "原提案未填写原因。",
        "author_decision": proposal.get("decision_reason") or description,
        "status": status, "original_status": "revised" if status == "superseded" else status,
        "origin": "proposal", "supersedes_id": None, "superseded_by_id": None,
        "proposal_id": proposal["id"], "evidence_json": evidence, "revision": 1,
        "created_at": stamp, "updated_at": stamp,
    }
