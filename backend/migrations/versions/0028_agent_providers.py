"""Add named model providers and bind Agent profiles to them."""
from alembic import op
import sqlalchemy as sa


revision = "0028_agent_providers"
down_revision = "0027_agent_context_capabilities"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "agent_providers",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("base_url", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("api_format", sa.Text(), nullable=False, server_default="responses"),
        sa.Column("streaming", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint("length(name) BETWEEN 1 AND 120 AND length(trim(name)) >= 1", name="ck_agent_providers_name"),
        sa.CheckConstraint("length(base_url) BETWEEN 1 AND 2048", name="ck_agent_providers_base_url"),
        sa.CheckConstraint("length(model) BETWEEN 1 AND 120 AND length(trim(model)) >= 1", name="ck_agent_providers_model"),
        sa.CheckConstraint("api_format IN ('responses', 'chat_completions')", name="ck_agent_providers_api_format"),
        sa.CheckConstraint("streaming IN (0, 1)", name="ck_agent_providers_streaming"),
        sa.CheckConstraint("typeof(revision) = 'integer' AND revision >= 1", name="ck_agent_providers_revision"),
    )
    with op.batch_alter_table("agent_profiles", recreate="always") as batch_op:
        batch_op.add_column(sa.Column("provider_id", sa.Text(), nullable=True))
        batch_op.create_foreign_key(
            "fk_agent_profiles_provider_id_agent_providers", "agent_providers",
            ["provider_id"], ["id"], ondelete="RESTRICT",
        )
    op.create_index("ix_agent_profiles_provider_id", "agent_profiles", ["provider_id"])


def downgrade():
    raise RuntimeError("Agent provider downgrade is disabled to preserve authored configuration.")
