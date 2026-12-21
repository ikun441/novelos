"""Persist story plot node and edge content history for conflict-safe restore."""
from alembic import op
import sqlalchemy as sa


revision = "0025_plot_graph_history"
down_revision = "0024_run_agent_profiles"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "story_plot_node_versions",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("node_id", sa.Text(), nullable=False),
        sa.Column("novel_id", sa.Text(), sa.ForeignKey("novels.id", ondelete="CASCADE"), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("snapshot_json", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.CheckConstraint("source IN ('update', 'delete', 'restore')", name="ck_story_plot_node_versions_source"),
        sa.CheckConstraint("typeof(revision) = 'integer' AND revision >= 1", name="ck_story_plot_node_versions_revision"),
        sa.CheckConstraint("json_valid(snapshot_json) AND json_type(snapshot_json) = 'object'", name="ck_story_plot_node_versions_snapshot"),
    )
    op.create_index("ix_story_plot_node_versions_node_revision", "story_plot_node_versions", ["node_id", "revision"], unique=True)
    op.create_table(
        "story_plot_edge_versions",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("edge_id", sa.Text(), nullable=False),
        sa.Column("novel_id", sa.Text(), sa.ForeignKey("novels.id", ondelete="CASCADE"), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("snapshot_json", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.CheckConstraint("source IN ('update', 'delete', 'restore')", name="ck_story_plot_edge_versions_source"),
        sa.CheckConstraint("typeof(revision) = 'integer' AND revision >= 1", name="ck_story_plot_edge_versions_revision"),
        sa.CheckConstraint("json_valid(snapshot_json) AND json_type(snapshot_json) = 'object'", name="ck_story_plot_edge_versions_snapshot"),
    )
    op.create_index("ix_story_plot_edge_versions_edge_revision", "story_plot_edge_versions", ["edge_id", "revision"], unique=True)


def downgrade():
    raise RuntimeError("Story plot graph history downgrade is disabled to preserve authored restore points.")
