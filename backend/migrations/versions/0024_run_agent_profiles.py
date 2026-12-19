"""Freeze selected Agent profile configuration into run tasks."""
from alembic import op
import sqlalchemy as sa


revision = "0024_run_agent_profiles"
down_revision = "0023_agent_profiles"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("tasks", sa.Column("agent_profile_snapshot_json", sa.Text(), nullable=True))


def downgrade():
    raise RuntimeError("Agent profile snapshot downgrade is disabled to preserve reproducible run history.")
