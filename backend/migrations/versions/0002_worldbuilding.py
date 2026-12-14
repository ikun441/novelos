"""Add structured worldbuilding metadata and revision history."""
from alembic import op
import sqlalchemy as sa


revision = "0002_worldbuilding"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "entities",
        sa.Column("status", sa.Text(), nullable=False, server_default="待整理"),
    )
    op.add_column(
        "entities",
        sa.Column("tags_json", sa.Text(), nullable=False, server_default=sa.text("'[]'")),
    )
    op.add_column(
        "entities",
        sa.Column("scope", sa.Text(), nullable=False, server_default=""),
    )
    op.add_column(
        "entities",
        sa.Column("relationships_json", sa.Text(), nullable=False, server_default=sa.text("'[]'")),
    )
    op.add_column(
        "entities",
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
    )
    op.add_column("entities", sa.Column("rule_json", sa.Text(), nullable=True))
    op.add_column(
        "entities",
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
    )
    op.add_column(
        "entities",
        sa.Column("updated_at", sa.Text(), nullable=False, server_default=""),
    )
    op.execute("UPDATE entities SET updated_at=created_at WHERE updated_at=''")
    op.create_table(
        "entity_versions",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column(
            "entity_id",
            sa.Text(),
            sa.ForeignKey("entities.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("snapshot_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
    )
    op.create_index(
        "ix_entity_versions_entity_revision",
        "entity_versions",
        ["entity_id", "revision"],
    )


def downgrade():
    raise RuntimeError("Worldbuilding downgrade is disabled to prevent loss of structured settings and history.")
