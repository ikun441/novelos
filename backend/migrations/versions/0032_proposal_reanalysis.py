"""Connect reanalysis requests to their reviewable model results."""
from alembic import op
import sqlalchemy as sa


revision = "0032_proposal_reanalysis"
down_revision = "0031_proposals"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "proposal_reanalyses",
        sa.Column("run_id", sa.Text(), sa.ForeignKey("runs.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("proposal_id", sa.Text(), sa.ForeignKey("proposals.id", ondelete="CASCADE"), nullable=False),
        sa.Column("target_revision", sa.Integer(), nullable=False),
        sa.Column("replacement_id", sa.Text(), sa.ForeignKey("proposals.id", ondelete="SET NULL"), unique=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.CheckConstraint("typeof(target_revision) = 'integer' AND target_revision >= 1", name="ck_reanalysis_revision"),
    )
    op.create_index("ix_reanalysis_proposal_created", "proposal_reanalyses", ["proposal_id", "created_at"])


def downgrade():
    raise RuntimeError("Proposal reanalysis downgrade is disabled to preserve review history.")
