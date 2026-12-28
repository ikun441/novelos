"""Store author-managed notes alongside each story plot node."""
from alembic import op
import sqlalchemy as sa


revision = "0045_plot_node_notes"
down_revision = "0044_plot_levels"
branch_labels = None
depends_on = None


def upgrade() -> None:
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("story_plot_nodes")}
    for name in ("author_notes", "agent_notes", "plot_logic", "creative_intent"):
        if name not in columns:
            op.add_column("story_plot_nodes", sa.Column(name, sa.Text(), nullable=False, server_default=""))


def downgrade() -> None:
    raise RuntimeError("Automated downgrade is disabled to preserve plot node notes.")
