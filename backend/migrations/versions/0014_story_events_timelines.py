"""Persist story events, scoped timelines, and ordered event membership."""
from alembic import op
import sqlalchemy as sa


revision = "0014_story_events_timelines"
down_revision = "0013_world_rule_evidence"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "story_events",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("novel_id", sa.Text(), sa.ForeignKey("novels.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("world_time", sa.Text(), nullable=False, server_default=""),
        sa.Column("narrative_time", sa.Text(), nullable=False, server_default=""),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.UniqueConstraint("id", "novel_id", name="ux_story_events_id_novel"),
        sa.CheckConstraint("length(title) BETWEEN 1 AND 160 AND length(trim(title)) >= 1", name="ck_story_events_title"),
        sa.CheckConstraint("typeof(revision) = 'integer' AND revision >= 1", name="ck_story_events_revision"),
    )
    op.create_index("ix_story_events_novel_updated", "story_events", ["novel_id", "updated_at", "id"])

    op.create_table(
        "story_timelines",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("novel_id", sa.Text(), sa.ForeignKey("novels.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("scope_id", sa.Text()),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.UniqueConstraint("id", "novel_id", name="ux_story_timelines_id_novel"),
        sa.CheckConstraint("kind IN ('global', 'character', 'location', 'plotline', 'event', 'parallel')", name="ck_story_timelines_kind"),
        sa.CheckConstraint("(kind IN ('global', 'parallel') AND scope_id IS NULL) OR (kind NOT IN ('global', 'parallel') AND scope_id IS NOT NULL)", name="ck_story_timelines_scope"),
        sa.CheckConstraint("length(name) BETWEEN 1 AND 120 AND length(trim(name)) >= 1", name="ck_story_timelines_name"),
        sa.CheckConstraint("typeof(revision) = 'integer' AND revision >= 1", name="ck_story_timelines_revision"),
    )
    op.create_index("ix_story_timelines_novel_updated", "story_timelines", ["novel_id", "updated_at", "id"])

    op.create_table(
        "story_event_references",
        sa.Column("event_id", sa.Text(), primary_key=True),
        sa.Column("target_type", sa.Text(), primary_key=True),
        sa.Column("target_id", sa.Text(), primary_key=True),
        sa.Column("novel_id", sa.Text(), nullable=False),
        sa.Column("relation", sa.Text(), nullable=False),
        sa.Column("evidence", sa.Text(), nullable=False, server_default=""),
        sa.ForeignKeyConstraint(["event_id", "novel_id"], ["story_events.id", "story_events.novel_id"], ondelete="CASCADE", name="fk_story_event_references_event_novel"),
        sa.CheckConstraint("target_type IN ('entity', 'chapter')", name="ck_story_event_references_target_type"),
        sa.CheckConstraint("length(relation) BETWEEN 1 AND 80 AND length(trim(relation)) >= 1", name="ck_story_event_references_relation"),
    )
    op.create_index("ix_story_event_references_novel_target", "story_event_references", ["novel_id", "target_type", "target_id"])

    op.create_table(
        "story_timeline_events",
        sa.Column("timeline_id", sa.Text(), primary_key=True),
        sa.Column("novel_id", sa.Text(), nullable=False),
        sa.Column("event_id", sa.Text(), primary_key=True),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["timeline_id", "novel_id"], ["story_timelines.id", "story_timelines.novel_id"], ondelete="CASCADE", name="fk_story_timeline_events_timeline_novel"),
        sa.ForeignKeyConstraint(["event_id", "novel_id"], ["story_events.id", "story_events.novel_id"], ondelete="CASCADE", name="fk_story_timeline_events_event_novel"),
        sa.UniqueConstraint("timeline_id", "position", name="ux_story_timeline_events_position"),
        sa.CheckConstraint("typeof(position) = 'integer' AND position >= 0", name="ck_story_timeline_events_position"),
    )
    op.create_index("ix_story_timeline_events_novel_event", "story_timeline_events", ["novel_id", "event_id"])


def downgrade():
    raise RuntimeError("Story events and timelines downgrade is disabled to preserve authored data.")
