"""Persist work data references attached to story plot nodes."""
from alembic import op
import sqlalchemy as sa


revision = "0017_plot_node_references"
down_revision = "0016_story_plot_graph"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "story_plot_node_references",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("node_id", sa.Text(), nullable=False),
        sa.Column("novel_id", sa.Text(), nullable=False),
        sa.Column("target_type", sa.Text(), nullable=False),
        sa.Column("target_id", sa.Text(), nullable=False),
        sa.Column("relation", sa.Text(), nullable=False),
        sa.Column("evidence", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["node_id", "novel_id"],
            ["story_plot_nodes.id", "story_plot_nodes.novel_id"],
            ondelete="CASCADE",
            name="fk_story_plot_node_references_node_novel",
        ),
        sa.UniqueConstraint(
            "node_id", "novel_id", "target_type", "target_id",
            name="ux_story_plot_node_references_target",
        ),
        sa.CheckConstraint(
            "target_type IN ('entity', 'chapter', 'story_event')",
            name="ck_story_plot_node_references_target_type",
        ),
        sa.CheckConstraint(
            "length(relation) BETWEEN 1 AND 80 AND length(trim(relation)) >= 1",
            name="ck_story_plot_node_references_relation",
        ),
    )
    op.create_index(
        "ix_story_plot_node_references_novel_target",
        "story_plot_node_references", ["novel_id", "target_type", "target_id"],
    )
    for target_table, target_type in (("entities", "entity"), ("chapters", "chapter"), ("story_events", "story_event")):
        op.execute(sa.text(f"""
            CREATE TRIGGER tr_story_plot_node_references_{target_type}_delete
            AFTER DELETE ON {target_table}
            BEGIN
                DELETE FROM story_plot_node_references
                WHERE target_type = '{target_type}' AND target_id = OLD.id;
            END
        """))


def downgrade():
    raise RuntimeError("Story plot node reference downgrade is disabled to preserve authored data.")
