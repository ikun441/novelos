"""Create validated, versioned Agent configuration profiles."""
from alembic import op
import sqlalchemy as sa


revision = "0023_agent_profiles"
down_revision = "0022_story_plot_lines"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "agent_profiles",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("system_prompt", sa.Text(), nullable=False),
        sa.Column("model", sa.Text()),
        sa.Column("model_params_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("failure_policy", sa.Text(), nullable=False, server_default="stop"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint("length(name) BETWEEN 1 AND 120 AND length(trim(name)) >= 1", name="ck_agent_profiles_name"),
        sa.CheckConstraint("length(role) BETWEEN 1 AND 80 AND length(trim(role)) >= 1", name="ck_agent_profiles_role"),
        sa.CheckConstraint("length(description) <= 1000", name="ck_agent_profiles_description"),
        sa.CheckConstraint("length(system_prompt) BETWEEN 1 AND 20000 AND length(trim(system_prompt)) >= 1", name="ck_agent_profiles_prompt"),
        sa.CheckConstraint("model IS NULL OR (length(model) BETWEEN 1 AND 120 AND length(trim(model)) >= 1)", name="ck_agent_profiles_model"),
        sa.CheckConstraint("json_valid(model_params_json) AND json_type(model_params_json) = 'object'", name="ck_agent_profiles_model_params"),
        sa.CheckConstraint("failure_policy IN ('stop', 'continue', 'retry')", name="ck_agent_profiles_failure_policy"),
        sa.CheckConstraint("enabled IN (0, 1)", name="ck_agent_profiles_enabled"),
        sa.CheckConstraint("typeof(revision) = 'integer' AND revision >= 1", name="ck_agent_profiles_revision"),
    )
    op.create_index("ix_agent_profiles_enabled_role", "agent_profiles", ["enabled", "role", "name", "id"])


def downgrade():
    raise RuntimeError("Agent profile downgrade is disabled to preserve authored configuration.")
