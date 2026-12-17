"""Persist directed story plot graph nodes and edges."""
from alembic import op
import sqlalchemy as sa


revision = "0016_story_plot_graph"
down_revision = "0015_foreshadowings"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "story_plot_nodes",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("novel_id", sa.Text(), sa.ForeignKey("novels.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("kind", sa.Text(), nullable=False, server_default="自定义"),
        sa.Column("level", sa.Text(), nullable=False, server_default="C"),
        sa.Column("position_json", sa.Text(), nullable=False, server_default="{\"x\":0,\"y\":0}"),
        sa.Column("status", sa.Text(), nullable=False, server_default="草稿"),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.UniqueConstraint("id", "novel_id", name="ux_story_plot_nodes_id_novel"),
        sa.CheckConstraint("length(title) BETWEEN 1 AND 160 AND length(trim(title)) >= 1", name="ck_story_plot_nodes_title"),
        sa.CheckConstraint("kind IN ('开端', '转折', '冲突', '揭示', '高潮', '伏笔', '回收', '结局', '线索', '自定义')", name="ck_story_plot_nodes_kind"),
        sa.CheckConstraint("level IN ('S', 'A', 'B', 'C', 'D')", name="ck_story_plot_nodes_level"),
        sa.CheckConstraint("status IN ('草稿', '计划中', '进行中', '已完成', '搁置')", name="ck_story_plot_nodes_status"),
        sa.CheckConstraint("json_valid(position_json) AND json_type(position_json) = 'object' AND json_type(position_json, '$.x') IN ('integer', 'real') AND json_type(position_json, '$.y') IN ('integer', 'real')", name="ck_story_plot_nodes_position"),
        sa.CheckConstraint("typeof(revision) = 'integer' AND revision >= 1", name="ck_story_plot_nodes_revision"),
    )
    op.create_index("ix_story_plot_nodes_novel_updated", "story_plot_nodes", ["novel_id", "updated_at", "id"])

    op.create_table(
        "story_plot_edges",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("novel_id", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("target", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False, server_default="普通"),
        sa.Column("condition", sa.Text(), nullable=False, server_default=""),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["source", "novel_id"], ["story_plot_nodes.id", "story_plot_nodes.novel_id"], ondelete="CASCADE", name="fk_story_plot_edges_source_novel"),
        sa.ForeignKeyConstraint(["target", "novel_id"], ["story_plot_nodes.id", "story_plot_nodes.novel_id"], ondelete="CASCADE", name="fk_story_plot_edges_target_novel"),
        sa.CheckConstraint("source <> target", name="ck_story_plot_edges_distinct_nodes"),
        sa.CheckConstraint("kind IN ('普通', '条件', '互斥', '平行', '自定义')", name="ck_story_plot_edges_kind"),
        sa.CheckConstraint("typeof(revision) = 'integer' AND revision >= 1", name="ck_story_plot_edges_revision"),
    )
    op.create_index("ix_story_plot_edges_novel_updated", "story_plot_edges", ["novel_id", "updated_at", "id"])


def downgrade():
    raise RuntimeError("Story plot graph downgrade is disabled to preserve authored data.")
