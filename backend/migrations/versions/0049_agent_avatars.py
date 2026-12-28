"""Store locally normalized Agent avatar images."""
from alembic import op
import sqlalchemy as sa


revision = "0049_agent_avatars"
down_revision = "0048_agent_behavior"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("agent_profiles", sa.Column(
        "avatar_url", sa.Text(),
        sa.CheckConstraint("avatar_url IS NULL OR (length(avatar_url) <= 500000 AND substr(avatar_url, 1, 23) = 'data:image/webp;base64,')", name="ck_agent_profiles_avatar"),
        nullable=True,
    ))


def downgrade() -> None:
    raise RuntimeError("Automated downgrade is disabled to preserve Agent avatars.")
