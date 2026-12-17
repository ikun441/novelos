"""Persist authored foreshadowing records and links."""
from alembic import op
import sqlalchemy as sa


revision = "0015_foreshadowings"
down_revision = "0014_story_events_timelines"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "foreshadowings",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("novel_id", sa.Text(), sa.ForeignKey("novels.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("setup_chapter_id", sa.Text(), sa.ForeignKey("chapters.id", ondelete="SET NULL")),
        sa.Column("setup_paragraph", sa.Integer()),
        sa.Column("surface_meaning", sa.Text(), nullable=False, server_default=""),
        sa.Column("true_meaning", sa.Text(), nullable=False, server_default=""),
        sa.Column("planned_resolution_chapter_id", sa.Text(), sa.ForeignKey("chapters.id", ondelete="SET NULL")),
        sa.Column("actual_resolution_chapter_id", sa.Text(), sa.ForeignKey("chapters.id", ondelete="SET NULL")),
        sa.Column("status", sa.Text(), nullable=False, server_default="open"),
        sa.Column("importance", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.UniqueConstraint("id", "novel_id", name="ux_foreshadowings_id_novel"),
        sa.CheckConstraint("status IN ('open', 'partial', 'resolved', 'abandoned')", name="ck_foreshadowings_status"),
        sa.CheckConstraint("importance BETWEEN 1 AND 5", name="ck_foreshadowings_importance"),
        sa.CheckConstraint("typeof(revision) = 'integer' AND revision >= 1", name="ck_foreshadowings_revision"),
        sa.CheckConstraint("setup_paragraph IS NULL OR setup_paragraph >= 1", name="ck_foreshadowings_setup_paragraph"),
    )
    op.create_index("ix_foreshadowings_novel_updated", "foreshadowings", ["novel_id", "updated_at", "id"])
    op.create_table(
        "foreshadowing_links",
        sa.Column("foreshadowing_id", sa.Text(), primary_key=True),
        sa.Column("target_type", sa.Text(), primary_key=True),
        sa.Column("target_id", sa.Text(), primary_key=True),
        sa.Column("novel_id", sa.Text(), nullable=False),
        sa.Column("relation", sa.Text(), nullable=False, server_default="关联"),
        sa.ForeignKeyConstraint(["foreshadowing_id", "novel_id"], ["foreshadowings.id", "foreshadowings.novel_id"], ondelete="CASCADE", name="fk_foreshadowing_links_foreshadowing_novel"),
        sa.CheckConstraint("target_type IN ('entity', 'story_event', 'timeline')", name="ck_foreshadowing_links_target_type"),
        sa.CheckConstraint("length(relation) BETWEEN 1 AND 80 AND length(trim(relation)) >= 1", name="ck_foreshadowing_links_relation"),
    )
    op.create_index("ix_foreshadowing_links_novel_target", "foreshadowing_links", ["novel_id", "target_type", "target_id"])


def downgrade():
    raise RuntimeError("Foreshadowing downgrade is disabled to preserve authored data.")
