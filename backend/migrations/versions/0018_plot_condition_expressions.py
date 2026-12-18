"""Persist validated declarative conditions on plot edges."""
from alembic import op
import sqlalchemy as sa


revision = "0018_plot_condition_expressions"
down_revision = "0017_plot_node_references"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("story_plot_edges", sa.Column("condition_json", sa.Text(), nullable=True))


def downgrade():
    raise RuntimeError("Plot condition expression downgrade is disabled to preserve authored data.")
