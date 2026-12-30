"""Persist reviewable Agent proposals against authored chapters and entities."""
from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.models import Base


class Proposal(Base):
    __tablename__ = "proposals"
    __table_args__ = (
        CheckConstraint("length(title) BETWEEN 1 AND 160 AND length(trim(title)) >= 1", name="ck_proposals_title"),
        CheckConstraint("length(reason) <= 4000", name="ck_proposals_reason"),
        CheckConstraint("length(original_content) <= 200000 AND length(suggested_content) <= 200000", name="ck_proposals_content"),
        CheckConstraint("json_valid(evidence_json) AND json_type(evidence_json) = 'array'", name="ck_proposals_evidence"),
        CheckConstraint("status IN ('pending', 'approved', 'rejected', 'revised', 'superseded', 'cancelled')", name="ck_proposals_status"),
        CheckConstraint("typeof(base_revision) = 'integer' AND base_revision >= 1", name="ck_proposals_base_revision"),
        CheckConstraint("typeof(reanalysis_count) = 'integer' AND reanalysis_count >= 0", name="ck_proposals_reanalysis_count"),
        Index("ix_proposals_novel_status_created", "novel_id", "status", "created_at"),
        CheckConstraint(
            "(change_type = 'chapter_body' AND chapter_id IS NOT NULL AND entity_id IS NULL) OR "
            "(change_type IN ('character_content','world_content') AND entity_id IS NOT NULL "
            "AND chapter_id IS NULL AND length(original_content) <= 20000 AND length(suggested_content) <= 20000 "
            "AND (accepted_content IS NULL OR length(accepted_content) <= 20000))", name="ck_proposals_target",
        ),
        Index("ix_proposals_entity_status", "entity_id", "status"),
        Index("ix_proposals_chapter_status", "chapter_id", "status"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    novel_id: Mapped[str] = mapped_column(Text, ForeignKey("novels.id", ondelete="CASCADE"), nullable=False)
    chapter_id: Mapped[str | None] = mapped_column(Text, ForeignKey("chapters.id", ondelete="CASCADE"))
    entity_id: Mapped[str | None] = mapped_column(Text, ForeignKey("entities.id", ondelete="CASCADE"))
    task_id: Mapped[str] = mapped_column(Text, ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False)
    agent_profile_id: Mapped[str | None] = mapped_column(Text, ForeignKey("agent_profiles.id", ondelete="SET NULL"))
    agent_name: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    change_type: Mapped[str] = mapped_column(Text, nullable=False, default="chapter_body")
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    original_content: Mapped[str] = mapped_column(Text, nullable=False)
    suggested_content: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    base_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="pending")
    decision_type: Mapped[str | None] = mapped_column(Text)
    decision_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    accepted_content: Mapped[str | None] = mapped_column(Text)
    reanalysis_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reanalysis_requested_at: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)
    decided_at: Mapped[str | None] = mapped_column(Text)


class ProposalReanalysis(Base):
    __tablename__ = "proposal_reanalyses"
    __table_args__ = (
        CheckConstraint("typeof(target_revision) = 'integer' AND target_revision >= 1", name="ck_reanalysis_revision"),
        Index("ix_reanalysis_proposal_created", "proposal_id", "created_at"),
    )

    run_id: Mapped[str] = mapped_column(Text, ForeignKey("runs.id", ondelete="CASCADE"), primary_key=True)
    proposal_id: Mapped[str] = mapped_column(Text, ForeignKey("proposals.id", ondelete="CASCADE"), nullable=False)
    target_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    replacement_id: Mapped[str | None] = mapped_column(Text, ForeignKey("proposals.id", ondelete="SET NULL"), unique=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
