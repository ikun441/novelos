"""Foreshadowing records and authored story links."""
from sqlalchemy import CheckConstraint, ForeignKey, ForeignKeyConstraint, Integer, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.models import Base


class Foreshadowing(Base):
    __tablename__ = "foreshadowings"
    __table_args__ = (
        UniqueConstraint("id", "novel_id", name="ux_foreshadowings_id_novel"),
        CheckConstraint("status IN ('open', 'partial', 'resolved', 'abandoned')", name="ck_foreshadowings_status"),
        CheckConstraint("importance BETWEEN 1 AND 5", name="ck_foreshadowings_importance"),
        CheckConstraint("typeof(revision) = 'integer' AND revision >= 1", name="ck_foreshadowings_revision"),
        CheckConstraint("setup_paragraph IS NULL OR setup_paragraph >= 1", name="ck_foreshadowings_setup_paragraph"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    novel_id: Mapped[str] = mapped_column(Text, ForeignKey("novels.id", ondelete="CASCADE"), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    setup_chapter_id: Mapped[str | None] = mapped_column(Text, ForeignKey("chapters.id", ondelete="SET NULL"))
    setup_paragraph: Mapped[int | None] = mapped_column(Integer)
    surface_meaning: Mapped[str] = mapped_column(Text, nullable=False, default="")
    true_meaning: Mapped[str] = mapped_column(Text, nullable=False, default="")
    planned_resolution_chapter_id: Mapped[str | None] = mapped_column(Text, ForeignKey("chapters.id", ondelete="SET NULL"))
    actual_resolution_chapter_id: Mapped[str | None] = mapped_column(Text, ForeignKey("chapters.id", ondelete="SET NULL"))
    status: Mapped[str] = mapped_column(Text, nullable=False, default="open", server_default="open")
    importance: Mapped[int] = mapped_column(Integer, nullable=False, default=3, server_default="3")
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)


class ForeshadowingLink(Base):
    __tablename__ = "foreshadowing_links"
    __table_args__ = (
        ForeignKeyConstraint(
            ["foreshadowing_id", "novel_id"],
            ["foreshadowings.id", "foreshadowings.novel_id"],
            ondelete="CASCADE",
            name="fk_foreshadowing_links_foreshadowing_novel",
        ),
        CheckConstraint("target_type IN ('entity', 'story_event', 'timeline', 'plot_node', 'plot_line')", name="ck_foreshadowing_links_target_type"),
        CheckConstraint("length(relation) BETWEEN 1 AND 80 AND length(trim(relation)) >= 1", name="ck_foreshadowing_links_relation"),
    )

    foreshadowing_id: Mapped[str] = mapped_column(Text, primary_key=True)
    target_type: Mapped[str] = mapped_column(Text, primary_key=True)
    target_id: Mapped[str] = mapped_column(Text, primary_key=True)
    novel_id: Mapped[str] = mapped_column(Text, nullable=False)
    relation: Mapped[str] = mapped_column(Text, nullable=False, default="关联")

