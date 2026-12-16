"""Retain displaced world map revisions without duplicating the current map."""
from alembic import op
import sqlalchemy as sa


revision = "0012_world_map_versions"
down_revision = "0011_world_maps"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "world_map_versions",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("map_id", sa.Text(), sa.ForeignKey("world_maps.id", ondelete="CASCADE"), nullable=False),
        sa.Column("novel_id", sa.Text(), sa.ForeignKey("novels.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("document_json", sa.Text(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("restored_from_revision", sa.Integer()),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.UniqueConstraint("map_id", "revision", name="ux_world_map_versions_revision"),
        sa.CheckConstraint("typeof(revision) = 'integer' AND revision >= 1", name="ck_world_map_versions_revision"),
        sa.CheckConstraint("source IN ('migration', 'update', 'restore', 'import')", name="ck_world_map_versions_source"),
        sa.CheckConstraint(
            "restored_from_revision IS NULL OR (typeof(restored_from_revision) = 'integer' "
            "AND restored_from_revision BETWEEN 1 AND revision)",
            name="ck_world_map_versions_restored_from",
        ),
        sa.CheckConstraint("json_valid(document_json)", name="ck_world_map_versions_document_json"),
    )


def downgrade():
    raise RuntimeError("World map version downgrade is disabled to preserve authored history.")
