"""Keep author-managed project notes separate for each Agent and novel."""
from alembic import op
import sqlalchemy as sa


revision = "0051_agent_project_memory"
down_revision = "0050_agent_session_memory"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "agent_project_memories",
        sa.Column("novel_id", sa.Text(), sa.ForeignKey("novels.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("profile_id", sa.Text(), sa.ForeignKey("agent_profiles.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default="0"),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint("typeof(content) = 'text' AND length(content) <= 4000 AND instr(content, char(0)) = 0", name="ck_agent_memory_content"),
        sa.CheckConstraint("enabled IN (0, 1) AND (enabled = 0 OR length(trim(content)) > 0)", name="ck_agent_memory_enabled"),
        sa.CheckConstraint("typeof(revision) = 'integer' AND revision >= 1", name="ck_agent_memory_revision"),
    )
    op.create_index("ix_agent_memory_profile", "agent_project_memories", ["profile_id"])
    for operation in ("INSERT", "UPDATE"):
        op.execute(f"""
            CREATE TRIGGER agent_memory_scope_{operation.lower()}
            BEFORE {operation} ON agent_project_memories
            WHEN NOT EXISTS (
                SELECT 1 FROM agent_profiles WHERE id = NEW.profile_id
                AND (novel_id IS NULL OR novel_id = NEW.novel_id)
            )
            BEGIN SELECT RAISE(ABORT, 'Invalid Agent project scope'); END
        """)


def downgrade() -> None:
    raise RuntimeError("Automated downgrade is disabled to preserve authored Agent project memory.")
