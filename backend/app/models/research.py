from sqlalchemy import CheckConstraint, ForeignKey, ForeignKeyConstraint, Index, Integer, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.models import Base


class ResearchDocument(Base):
    __tablename__ = "research_documents"
    __table_args__ = (
        UniqueConstraint("id", "novel_id", name="ux_research_document_owner"),
        CheckConstraint("revision >= 1", name="ck_research_document_revision"),
        CheckConstraint("status IN ('external','pending')", name="ck_research_document_status"),
        CheckConstraint("format IN ('note','md','txt','pdf','docx')", name="ck_research_document_format"),
        Index("ix_research_documents_novel_updated", "novel_id", "updated_at", "id"),
    )

    rowid: Mapped[int] = mapped_column(Integer, primary_key=True)
    id: Mapped[str] = mapped_column(Text, unique=True)
    novel_id: Mapped[str] = mapped_column(Text, ForeignKey("novels.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(Text)
    tags_json: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    format: Mapped[str] = mapped_column(Text)
    content: Mapped[str] = mapped_column(Text)
    revision: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[str] = mapped_column(Text)


class ResearchCitation(Base):
    __tablename__ = "research_citations"
    __table_args__ = (
        ForeignKeyConstraint(["document_id", "novel_id"], ["research_documents.id", "research_documents.novel_id"], ondelete="CASCADE"),
        CheckConstraint("source_revision >= 1 AND start >= 0 AND end > start AND end - start = length(quote)", name="ck_research_range"),
        CheckConstraint("(target_type IS NULL AND target_id IS NULL) OR (target_type IS NOT NULL AND target_type IN ('chapter','entity','plot_node') AND target_id IS NOT NULL)", name="ck_research_target"),
        Index("ix_research_citations_document", "novel_id", "document_id", "start"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    document_id: Mapped[str] = mapped_column(Text)
    novel_id: Mapped[str] = mapped_column(Text)
    source_revision: Mapped[int] = mapped_column(Integer)
    start: Mapped[int] = mapped_column(Integer)
    end: Mapped[int] = mapped_column(Integer)
    quote: Mapped[str] = mapped_column(Text)
    note: Mapped[str] = mapped_column(Text)
    target_type: Mapped[str | None] = mapped_column(Text)
    target_id: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text)
