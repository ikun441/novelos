"""Bind Agent profiles to a novel while preserving global profiles."""
from alembic import op
import sqlalchemy as sa


revision = "0026_agent_profile_novel_scope"
down_revision = "0025_plot_graph_history"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("agent_profiles", recreate="always") as batch_op:
        batch_op.add_column(
            sa.Column(
                "novel_id", sa.Text(),
                sa.ForeignKey(
                    "novels.id", ondelete="CASCADE",
                    name="fk_agent_profiles_novel_id_novels",
                ),
                nullable=True,
            )
        )
    op.create_index(
        "ix_agent_profiles_novel_enabled_role",
        "agent_profiles",
        ["novel_id", "enabled", "role", "name", "id"],
    )


def downgrade():
    raise RuntimeError("Agent profile scope downgrade is disabled to preserve authored configuration.")
