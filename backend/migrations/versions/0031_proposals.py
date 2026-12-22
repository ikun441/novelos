"""Persist chapter proposals with source and optimistic revision."""
from alembic import op
import sqlalchemy as sa


revision = "0031_proposals"
down_revision = "0030_agent_teams"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "proposals",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("novel_id", sa.Text(), sa.ForeignKey("novels.id", ondelete="CASCADE"), nullable=False),
        sa.Column("chapter_id", sa.Text(), sa.ForeignKey("chapters.id", ondelete="CASCADE"), nullable=False),
        sa.Column("task_id", sa.Text(), sa.ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False),
        sa.Column("agent_profile_id", sa.Text(), sa.ForeignKey("agent_profiles.id", ondelete="SET NULL")),
        sa.Column("agent_name", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("change_type", sa.Text(), nullable=False, server_default="chapter_body"),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("original_content", sa.Text(), nullable=False),
        sa.Column("suggested_content", sa.Text(), nullable=False),
        sa.Column("evidence_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("base_revision", sa.Integer(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="pending"),
        sa.Column("decision_type", sa.Text()),
        sa.Column("decision_reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("accepted_content", sa.Text()),
        sa.Column("reanalysis_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("reanalysis_requested_at", sa.Text()),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.Column("decided_at", sa.Text()),
        sa.CheckConstraint("length(title) BETWEEN 1 AND 160 AND length(trim(title)) >= 1", name="ck_proposals_title"),
        sa.CheckConstraint("length(reason) <= 4000", name="ck_proposals_reason"),
        sa.CheckConstraint("length(original_content) <= 200000 AND length(suggested_content) <= 200000", name="ck_proposals_content"),
        sa.CheckConstraint("json_valid(evidence_json) AND json_type(evidence_json) = 'array'", name="ck_proposals_evidence"),
        sa.CheckConstraint("status IN ('pending', 'approved', 'rejected', 'revised', 'superseded', 'cancelled')", name="ck_proposals_status"),
        sa.CheckConstraint("typeof(base_revision) = 'integer' AND base_revision >= 1", name="ck_proposals_base_revision"),
        sa.CheckConstraint("typeof(reanalysis_count) = 'integer' AND reanalysis_count >= 0", name="ck_proposals_reanalysis_count"),
    )
    op.create_index("ix_proposals_novel_status_created", "proposals", ["novel_id", "status", "created_at"])
    op.create_index("ix_proposals_chapter_status", "proposals", ["chapter_id", "status"])


def downgrade():
    raise RuntimeError("Proposal history downgrade is disabled to preserve author review records.")
