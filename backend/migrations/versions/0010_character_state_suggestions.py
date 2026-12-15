"""Persist Agent state proposals for author review and adoption."""
from alembic import op
import sqlalchemy as sa


revision = "0010_character_state_suggestions"
down_revision = "0009_character_analysis_runs"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "character_state_suggestions",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("character_id", sa.Text(), sa.ForeignKey("entities.id", ondelete="CASCADE"), nullable=False),
        sa.Column("run_id", sa.Text(), sa.ForeignKey("runs.id", ondelete="SET NULL"), nullable=True),
        sa.Column("base_revision", sa.Integer(), nullable=False),
        sa.Column("changes_json", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("evidence", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="pending"),
        sa.Column("applied_revision", sa.Integer()),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.UniqueConstraint("run_id", name="ux_character_state_suggestion_run"),
    )
    op.create_index(
        "ix_character_state_suggestions_character_status",
        "character_state_suggestions",
        ["character_id", "status", "created_at"],
    )


def downgrade():
    raise RuntimeError("Character state suggestion history is retained without downgrade.")
