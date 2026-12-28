"""Persist optional Agent goals, constraints and output instructions."""
from alembic import op
import sqlalchemy as sa


revision = "0048_agent_behavior"
down_revision = "0047_plot_line_history"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for name, limit in (("work_goal", 2000), ("behavior_constraints", 4000), ("output_format", 2000)):
        op.add_column("agent_profiles", sa.Column(
            name, sa.Text(),
            sa.CheckConstraint(f"length({name}) <= {limit}", name=f"ck_agent_profiles_{name}"),
            nullable=False, server_default="",
        ))


def downgrade() -> None:
    raise RuntimeError("Automated downgrade is disabled to preserve authored Agent behavior.")
