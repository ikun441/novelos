"""Add independent plotline records and many-to-many node memberships."""
from alembic import op
import sqlalchemy as sa


revision = "0022_story_plot_lines"
down_revision = "0021_chapter_deletion_archives"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "story_plot_lines",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("novel_id", sa.Text(), sa.ForeignKey("novels.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False, server_default="主线"),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("color", sa.Text(), nullable=False, server_default="#6B9B83"),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.UniqueConstraint("id", "novel_id", name="ux_story_plot_lines_id_novel"),
        sa.UniqueConstraint("novel_id", "name", name="ux_story_plot_lines_novel_name"),
        sa.CheckConstraint("kind IN ('主线', '人物线', '感情线', '阵营线', '悬疑线', '支线', '隐藏线', '自定义')", name="ck_story_plot_lines_kind"),
        sa.CheckConstraint("length(name) BETWEEN 1 AND 120 AND length(trim(name)) >= 1", name="ck_story_plot_lines_name"),
        sa.CheckConstraint("length(color) = 7 AND color GLOB '#[0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f]'", name="ck_story_plot_lines_color"),
        sa.CheckConstraint("typeof(position) = 'integer' AND position BETWEEN 0 AND 100000", name="ck_story_plot_lines_position"),
        sa.CheckConstraint("typeof(revision) = 'integer' AND revision >= 1", name="ck_story_plot_lines_revision"),
    )
    op.create_index("ix_story_plot_lines_novel_position", "story_plot_lines", ["novel_id", "position", "id"])
    op.create_table(
        "story_plot_node_lines",
        sa.Column("node_id", sa.Text(), nullable=False),
        sa.Column("plot_line_id", sa.Text(), nullable=False),
        sa.Column("novel_id", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("node_id", "plot_line_id", name="pk_story_plot_node_lines"),
        sa.ForeignKeyConstraint(
            ["node_id", "novel_id"],
            ["story_plot_nodes.id", "story_plot_nodes.novel_id"],
            ondelete="CASCADE",
            name="fk_story_plot_node_lines_node_novel",
        ),
        sa.ForeignKeyConstraint(
            ["plot_line_id", "novel_id"],
            ["story_plot_lines.id", "story_plot_lines.novel_id"],
            ondelete="CASCADE",
            name="fk_story_plot_node_lines_line_novel",
        ),
    )
    op.create_index("ix_story_plot_node_lines_novel_line", "story_plot_node_lines", ["novel_id", "plot_line_id"])


def downgrade():
    raise RuntimeError("Story plot line downgrade is disabled to preserve authored data.")
