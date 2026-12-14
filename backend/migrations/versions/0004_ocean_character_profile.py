"""Persist independent OCEAN trait observations and chapter evidence."""
from alembic import op
import sqlalchemy as sa


revision = "0004_ocean_character_profile"
down_revision = "0003_character_profiles"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("entities", sa.Column("ocean_json", sa.Text(), nullable=True))


def downgrade():
    raise RuntimeError("OCEAN profile downgrade is disabled to prevent data loss.")
