"""Ordered volumes and single-volume membership in a novel's chapter directory."""
from sqlalchemy import CheckConstraint, ForeignKey, ForeignKeyConstraint, Index, Integer, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.models import Base
from backend.app.models.content import Chapter


Index("ux_chapters_id_novel", Chapter.id, Chapter.novel_id, unique=True)


class ChapterVolume(Base):
    __tablename__ = "chapter_volumes"
    __table_args__ = (
        UniqueConstraint("id", "novel_id", name="ux_chapter_volumes_id_novel"),
        UniqueConstraint("novel_id", "title", name="ux_chapter_volumes_title"),
        UniqueConstraint("novel_id", "position", name="ux_chapter_volumes_position"),
        CheckConstraint("length(title) BETWEEN 1 AND 100 AND title = trim(title)", name="ck_chapter_volumes_title"),
        CheckConstraint("length(summary) <= 4000", name="ck_chapter_volumes_summary"),
        CheckConstraint("typeof(position) = 'integer' AND position BETWEEN 0 AND 499", name="ck_chapter_volumes_position"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    novel_id: Mapped[str] = mapped_column(Text, ForeignKey("novels.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(Text)
    summary: Mapped[str] = mapped_column(Text, default="", server_default="")
    position: Mapped[int] = mapped_column(Integer)


class VolumeChapter(Base):
    __tablename__ = "volume_chapters"
    __table_args__ = (
        ForeignKeyConstraint(
            ["volume_id", "novel_id"], ["chapter_volumes.id", "chapter_volumes.novel_id"],
            ondelete="CASCADE", name="fk_volume_chapters_volume_novel",
        ),
        ForeignKeyConstraint(
            ["chapter_id", "novel_id"], ["chapters.id", "chapters.novel_id"],
            ondelete="CASCADE", name="fk_volume_chapters_chapter_novel",
        ),
        Index("ix_volume_chapters_novel_volume", "novel_id", "volume_id"),
    )

    chapter_id: Mapped[str] = mapped_column(Text, primary_key=True)
    volume_id: Mapped[str] = mapped_column(Text)
    novel_id: Mapped[str] = mapped_column(Text)
