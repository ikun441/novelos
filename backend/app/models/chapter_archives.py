"""Recoverable chapter archives retaining authored text and its dependent history."""
from sqlalchemy import CheckConstraint, ForeignKey, Index, Text
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.models import Base


class ChapterDeletionArchive(Base):
    __tablename__ = "chapter_deletion_archives"
    __table_args__ = (
        CheckConstraint("length(chapter_title) BETWEEN 1 AND 120", name="ck_chapter_deletion_archives_title"),
        CheckConstraint("json_valid(archive_json) AND json_type(archive_json) = 'object'", name="ck_chapter_deletion_archives_json"),
        Index("ix_chapter_deletion_archives_novel_deleted", "novel_id", "deleted_at", "id"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    novel_id: Mapped[str] = mapped_column(Text, ForeignKey("novels.id", ondelete="CASCADE"), nullable=False)
    original_chapter_id: Mapped[str] = mapped_column(Text, nullable=False)
    chapter_title: Mapped[str] = mapped_column(Text, nullable=False)
    deleted_at: Mapped[str] = mapped_column(Text, nullable=False)
    archive_json: Mapped[str] = mapped_column(Text, nullable=False)
