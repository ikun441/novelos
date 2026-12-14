"""Persist structured character profiles, Jung functions, and birth records."""
from alembic import op
import sqlalchemy as sa


revision = "0003_character_profiles"
down_revision = "0002_worldbuilding"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("entities", sa.Column("character_profile_json", sa.Text(), nullable=True))
    op.add_column("entities", sa.Column("jung_json", sa.Text(), nullable=True))
    op.add_column("entities", sa.Column("bazi_json", sa.Text(), nullable=True))


def downgrade():
    raise RuntimeError("Character profile downgrade is disabled to prevent data loss.")
