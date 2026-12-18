"""Add author time and explicit narrative semantics to story events."""
from alembic import op
import sqlalchemy as sa


revision = "0020_story_event_time_semantics"
down_revision = "0019_plot_reference_targets"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "story_events",
        sa.Column("author_time", sa.Text(), nullable=False, server_default=""),
    )
    op.add_column(
        "story_events",
        sa.Column("narrative_mode", sa.Text(), nullable=False, server_default="linear"),
    )
    op.add_column("story_events", sa.Column("world_time_order", sa.Integer(), nullable=True))
    op.add_column("story_events", sa.Column("narrative_order", sa.Integer(), nullable=True))
    op.create_index(
        "ix_story_events_novel_world_order",
        "story_events",
        ["novel_id", "world_time_order", "id"],
    )
    op.create_index(
        "ix_story_events_novel_narrative_order",
        "story_events",
        ["novel_id", "narrative_order", "id"],
    )


def downgrade():
    raise RuntimeError("Story event time semantics downgrade is disabled to preserve authored data.")
