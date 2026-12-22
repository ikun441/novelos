"""Persist novel-scoped Agent team membership and task dependencies."""
from alembic import op
import sqlalchemy as sa


revision = "0030_agent_teams"
down_revision = "0029_run_recovery"
branch_labels = None
depends_on = None


def upgrade():
    op.create_index(
        "ux_agent_profiles_id_novel", "agent_profiles", ["id", "novel_id"], unique=True,
    )
    op.create_table(
        "agent_teams",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("novel_id", sa.Text(), sa.ForeignKey("novels.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("leader_profile_id", sa.Text(), sa.ForeignKey("agent_profiles.id", ondelete="RESTRICT")),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.UniqueConstraint("id", "novel_id", name="ux_agent_teams_id_novel"),
        sa.CheckConstraint("length(name) BETWEEN 1 AND 120 AND length(trim(name)) >= 1", name="ck_agent_teams_name"),
        sa.CheckConstraint("length(description) <= 2000", name="ck_agent_teams_description"),
        sa.CheckConstraint("typeof(revision) = 'integer' AND revision >= 1", name="ck_agent_teams_revision"),
    )
    op.create_index("ix_agent_teams_novel_updated", "agent_teams", ["novel_id", "updated_at"])
    op.create_table(
        "agent_team_members",
        sa.Column("team_id", sa.Text(), primary_key=True),
        sa.Column("profile_id", sa.Text(), primary_key=True),
        sa.Column("novel_id", sa.Text(), nullable=False),
        sa.Column("profile_novel_id", sa.Text(), nullable=True),
        sa.Column("responsibility", sa.Text(), nullable=False, server_default=""),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("depends_on_json", sa.Text(), nullable=False, server_default="[]"),
        sa.ForeignKeyConstraint(
            ["team_id", "novel_id"], ["agent_teams.id", "agent_teams.novel_id"],
            ondelete="CASCADE", name="fk_agent_team_members_team_novel",
        ),
        sa.ForeignKeyConstraint(
            ["profile_id"], ["agent_profiles.id"],
            ondelete="RESTRICT", name="fk_agent_team_members_profile",
        ),
        sa.ForeignKeyConstraint(
            ["profile_id", "profile_novel_id"],
            ["agent_profiles.id", "agent_profiles.novel_id"],
            ondelete="RESTRICT", name="fk_agent_team_members_profile_novel",
        ),
        sa.CheckConstraint("length(responsibility) <= 1000", name="ck_agent_team_members_responsibility"),
        sa.CheckConstraint("typeof(position) = 'integer' AND position >= 0", name="ck_agent_team_members_position"),
        sa.CheckConstraint("profile_novel_id IS NULL OR profile_novel_id = novel_id", name="ck_agent_team_members_profile_scope"),
        sa.CheckConstraint("json_valid(depends_on_json) AND json_type(depends_on_json) = 'array'", name="ck_agent_team_members_dependencies"),
        sa.UniqueConstraint("team_id", "position", name="ux_agent_team_members_position"),
    )
    op.create_index("ix_agent_team_members_profile", "agent_team_members", ["profile_id"])


def downgrade():
    raise RuntimeError("Agent team downgrade is disabled to preserve authored configuration.")
