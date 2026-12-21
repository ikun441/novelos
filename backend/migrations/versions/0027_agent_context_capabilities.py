"""Persist default-deny Agent context capabilities."""
from alembic import op
import sqlalchemy as sa


revision = "0027_agent_context_capabilities"
down_revision = "0026_agent_profile_novel_scope"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("agent_profiles", recreate="always") as batch_op:
        batch_op.add_column(
            sa.Column("capabilities_json", sa.Text(), nullable=False, server_default="[]")
        )


def downgrade():
    raise RuntimeError("Agent capability downgrade is disabled to preserve authored configuration.")
