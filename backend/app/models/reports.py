"""Immutable report requests with a single active worker per novel."""
from sqlalchemy import CheckConstraint, ForeignKey, ForeignKeyConstraint, Index, Integer, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.models import Base


class AnalysisReport(Base):
    __tablename__ = "analysis_reports"
    __table_args__ = (
        UniqueConstraint("id", "novel_id", name="ux_analysis_report_novel"),
        ForeignKeyConstraint(["previous_id", "novel_id"], ["analysis_reports.id", "analysis_reports.novel_id"],
                             name="fk_analysis_report_previous", ondelete="CASCADE"),
        CheckConstraint("previous_id IS NULL OR previous_id <> id",
                        name="ck_analysis_report_parent"),
        CheckConstraint("(scope IN ('book','plot','world') AND target_id IS NULL) OR "
                        "(scope IN ('volume','chapter','character','branch') AND target_id IS NOT NULL)",
                        name="ck_analysis_report_target"),
        CheckConstraint("status IN ('queued','running','completed','failed','cancelled','interrupted')",
                        name="ck_analysis_report_status"),
        CheckConstraint("(status = 'running') = (worker_id IS NOT NULL)",
                        name="ck_analysis_report_worker"),
        Index("ux_analysis_report_active", "novel_id", unique=True,
              sqlite_where=text("status IN ('queued','running')")),
        Index("ix_analysis_report_history", "novel_id", "created_at", "id"),
        Index("ix_analysis_report_target", "novel_id", "scope", "target_id", "created_at", "id"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    novel_id: Mapped[str] = mapped_column(Text, ForeignKey("novels.id", ondelete="CASCADE"))
    previous_id: Mapped[str | None] = mapped_column(Text)
    target_id: Mapped[str | None] = mapped_column(Text)
    worker_id: Mapped[str | None] = mapped_column(Text)
    source_count: Mapped[int] = mapped_column(Integer)
    scope: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    profile_id: Mapped[str] = mapped_column(Text)
    profile_name: Mapped[str] = mapped_column(Text)
    model: Mapped[str] = mapped_column(Text)
    focus: Mapped[str] = mapped_column(Text)
    grants_json: Mapped[str] = mapped_column(Text)
    source_digest: Mapped[str] = mapped_column(Text)
    sources_json: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    content: Mapped[str] = mapped_column(Text)
    error: Mapped[str] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[str] = mapped_column(Text)
