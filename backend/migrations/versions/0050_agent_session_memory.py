"""Allow authors to opt an Agent out of upstream session references."""
from alembic import op
import sqlalchemy as sa


revision = "0050_agent_session_memory"
down_revision = "0049_agent_avatars"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("agent_profiles", sa.Column(
        "session_memory_enabled", sa.Boolean(),
        sa.CheckConstraint("session_memory_enabled IN (0, 1)", name="ck_agent_profiles_session_memory"),
        nullable=False, server_default="1",
    ))


def downgrade() -> None:
    raise RuntimeError("Automated downgrade is disabled to preserve authored Agent memory preferences.")
