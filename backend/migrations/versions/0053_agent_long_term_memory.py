"""Keep reusable author preferences local to one Agent profile."""
from alembic import op
import sqlalchemy as sa


revision = "0053_agent_long_term_memory"
down_revision = "0052_memory_recipient"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "agent_long_term_memories",
        sa.Column("profile_id", sa.Text(), sa.ForeignKey("agent_profiles.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint("typeof(content) = 'text' AND length(content) <= 2000 AND instr(content, char(0)) = 0",
                           name="ck_long_term_content"),
        sa.CheckConstraint("typeof(revision) = 'integer' AND revision >= 1", name="ck_long_term_revision"),
    )


def downgrade() -> None:
    raise RuntimeError("Automated downgrade is disabled to preserve author-managed long-term memory.")
