"""Story events and ordered memberships across novel timelines."""
from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.models import Base


class StoryEvent(Base):
    __tablename__ = "story_events"
    __table_args__ = (
        UniqueConstraint("id", "novel_id", name="ux_story_events_id_novel"),
        CheckConstraint("length(title) BETWEEN 1 AND 160 AND length(trim(title)) >= 1", name="ck_story_events_title"),
        CheckConstraint("typeof(revision) = 'integer' AND revision >= 1", name="ck_story_events_revision"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    novel_id: Mapped[str] = mapped_column(
        Text, ForeignKey("novels.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    world_time: Mapped[str] = mapped_column(Text, nullable=False, default="")
    narrative_time: Mapped[str] = mapped_column(Text, nullable=False, default="")
    author_time: Mapped[str] = mapped_column(Text, nullable=False, default="")
    narrative_mode: Mapped[str] = mapped_column(Text, nullable=False, default="linear")
    world_time_order: Mapped[int | None] = mapped_column(Integer)
    narrative_order: Mapped[int | None] = mapped_column(Integer)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)


class StoryTimeline(Base):
    __tablename__ = "story_timelines"
    __table_args__ = (
        UniqueConstraint("id", "novel_id", name="ux_story_timelines_id_novel"),
        CheckConstraint("kind IN ('global', 'character', 'location', 'plotline', 'event', 'parallel')", name="ck_story_timelines_kind"),
        CheckConstraint("(kind IN ('global', 'parallel') AND scope_id IS NULL) OR (kind NOT IN ('global', 'parallel') AND scope_id IS NOT NULL)", name="ck_story_timelines_scope"),
        CheckConstraint("length(name) BETWEEN 1 AND 120 AND length(trim(name)) >= 1", name="ck_story_timelines_name"),
        CheckConstraint("typeof(revision) = 'integer' AND revision >= 1", name="ck_story_timelines_revision"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    novel_id: Mapped[str] = mapped_column(
        Text, ForeignKey("novels.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    scope_id: Mapped[str | None] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)


class StoryEventReference(Base):
    __tablename__ = "story_event_references"
    __table_args__ = (
        ForeignKeyConstraint(
            ["event_id", "novel_id"],
            ["story_events.id", "story_events.novel_id"],
            ondelete="CASCADE",
            name="fk_story_event_references_event_novel",
        ),
        CheckConstraint("target_type IN ('entity', 'chapter')", name="ck_story_event_references_target_type"),
        CheckConstraint("length(relation) BETWEEN 1 AND 80 AND length(trim(relation)) >= 1", name="ck_story_event_references_relation"),
    )

    event_id: Mapped[str] = mapped_column(Text, primary_key=True)
    target_type: Mapped[str] = mapped_column(Text, primary_key=True)
    target_id: Mapped[str] = mapped_column(Text, primary_key=True)
    novel_id: Mapped[str] = mapped_column(Text, nullable=False)
    relation: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[str] = mapped_column(Text, nullable=False, default="")


class StoryTimelineEvent(Base):
    __tablename__ = "story_timeline_events"
    __table_args__ = (
        ForeignKeyConstraint(
            ["timeline_id", "novel_id"],
            ["story_timelines.id", "story_timelines.novel_id"],
            ondelete="CASCADE",
            name="fk_story_timeline_events_timeline_novel",
        ),
        ForeignKeyConstraint(
            ["event_id", "novel_id"],
            ["story_events.id", "story_events.novel_id"],
            ondelete="CASCADE",
            name="fk_story_timeline_events_event_novel",
        ),
        UniqueConstraint("timeline_id", "position", name="ux_story_timeline_events_position"),
        CheckConstraint("typeof(position) = 'integer' AND position >= 0", name="ck_story_timeline_events_position"),
    )

    timeline_id: Mapped[str] = mapped_column(Text, primary_key=True)
    novel_id: Mapped[str] = mapped_column(Text, nullable=False)
    event_id: Mapped[str] = mapped_column(Text, primary_key=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
