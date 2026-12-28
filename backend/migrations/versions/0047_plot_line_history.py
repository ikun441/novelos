"""Preserve plot line metadata history independently of active lines."""
from alembic import op
import sqlalchemy as sa


revision = "0047_plot_line_history"
down_revision = "0046_foreshadow_plot_links"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "story_plot_line_versions",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("line_id", sa.Text(), nullable=False),
        sa.Column("novel_id", sa.Text(), sa.ForeignKey("novels.id", ondelete="CASCADE"), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("snapshot_json", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.CheckConstraint("source IN ('update', 'delete', 'restore')", name="ck_story_plot_line_versions_source"),
        sa.CheckConstraint("typeof(revision) = 'integer' AND revision >= 1", name="ck_story_plot_line_versions_revision"),
        sa.CheckConstraint("json_valid(snapshot_json) AND json_type(snapshot_json) = 'object'", name="ck_story_plot_line_versions_snapshot"),
    )
    op.create_index("ix_story_plot_line_versions_line_revision", "story_plot_line_versions", ["line_id", "revision"], unique=True)
    op.create_index("ix_story_plot_line_versions_novel", "story_plot_line_versions", ["novel_id"])


def downgrade() -> None:
    raise RuntimeError("Plot line history downgrade is disabled to preserve authored restore points.")
