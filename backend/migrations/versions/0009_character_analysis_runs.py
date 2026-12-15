"""Associate persistent Agent runs with the character they analyze."""
from alembic import op
import sqlalchemy as sa


revision = "0009_character_analysis_runs"
down_revision = "0008_character_history_ownership"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("runs") as batch:
        batch.add_column(sa.Column("character_id", sa.Text(), nullable=True))
        batch.create_foreign_key(
            "fk_runs_character_id_entities", "entities",
            ["character_id"], ["id"], ondelete="SET NULL",
        )
        batch.create_index("ix_runs_character_id", ["character_id"])


def downgrade():
    raise RuntimeError("Character analysis history downgrade is disabled to preserve authored reports.")
