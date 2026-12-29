"""Require explicit consent for the effective recipient of an Agent note."""
from datetime import datetime, timezone

from alembic import op
import sqlalchemy as sa


revision = "0052_memory_recipient"
down_revision = "0051_agent_project_memory"
branch_labels = None
depends_on = None


def upgrade() -> None:
    connection = op.get_bind()
    stamp = datetime.now(timezone.utc).isoformat()
    connection.execute(sa.text("""
        INSERT INTO audit_events (id, action, target_type, target_id, details, created_at)
        SELECT 'audit-' || lower(hex(randomblob(16))), 'agent_project_memory.revoked',
               'agent_project_memory', novel_id,
               json_object('novel_id', novel_id, 'profile_id', profile_id, 'revision', revision + 1), :stamp
        FROM agent_project_memories WHERE enabled = 1
    """), {"stamp": stamp})
    connection.execute(sa.text("""
        UPDATE agent_project_memories SET enabled = 0, revision = revision + 1, updated_at = :stamp
        WHERE enabled = 1
    """), {"stamp": stamp})
    op.add_column("agent_project_memories", sa.Column(
        "recipient_digest", sa.Text(), sa.CheckConstraint(
            "(enabled = 0 AND recipient_digest IS NULL) OR (enabled = 1 AND typeof(recipient_digest) = 'text' "
            "AND length(recipient_digest) = 64 AND recipient_digest NOT GLOB '*[^0-9a-f]*' "
            "AND instr(recipient_digest, char(0)) = 0)", name="ck_agent_memory_recipient",
        ), nullable=True,
    ))


def downgrade() -> None:
    raise RuntimeError("Automated downgrade is disabled to preserve recipient-bound Agent consent.")
