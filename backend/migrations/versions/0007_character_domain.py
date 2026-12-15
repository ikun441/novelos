"""Add structured dynamic character state and relationship history."""
from alembic import op
import sqlalchemy as sa


revision = "0007_character_domain"
down_revision = "0006_chapter_version_order"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "character_states",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("character_id", sa.Text(), sa.ForeignKey("entities.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("location_entity_id", sa.Text(), sa.ForeignKey("entities.id", ondelete="SET NULL")),
        sa.Column("story_time", sa.Text(), nullable=False, server_default=""),
        sa.Column("faction_entity_id", sa.Text(), sa.ForeignKey("entities.id", ondelete="SET NULL")),
        sa.Column("action", sa.Text(), nullable=False, server_default=""),
        sa.Column("goal", sa.Text(), nullable=False, server_default=""),
        sa.Column("mental_state", sa.Text(), nullable=False, server_default=""),
        sa.Column("recent_event_entity_id", sa.Text(), sa.ForeignKey("entities.id", ondelete="SET NULL")),
        sa.Column("next_appearance_chapter_id", sa.Text(), sa.ForeignKey("chapters.id", ondelete="SET NULL")),
        sa.Column("variables_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("updated_at", sa.Text(), nullable=False),
    )
    op.create_index("ix_character_states_character_id", "character_states", ["character_id"], unique=True)
    op.create_table(
        "character_knowledge",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("character_id", sa.Text(), sa.ForeignKey("entities.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("awareness", sa.Text(), nullable=False),
        sa.Column("certainty", sa.Integer(), nullable=False, server_default="100"),
        sa.Column("target_type", sa.Text()),
        sa.Column("target_id", sa.Text()),
        sa.Column("source_chapter_id", sa.Text(), sa.ForeignKey("chapters.id", ondelete="SET NULL")),
        sa.Column("story_time", sa.Text(), nullable=False, server_default=""),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
    )
    op.create_index("ix_character_knowledge_character_id", "character_knowledge", ["character_id"])
    op.create_table(
        "character_appearances",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("character_id", sa.Text(), sa.ForeignKey("entities.id", ondelete="CASCADE"), nullable=False),
        sa.Column("chapter_id", sa.Text(), sa.ForeignKey("chapters.id", ondelete="SET NULL")),
        sa.Column("event_entity_id", sa.Text(), sa.ForeignKey("entities.id", ondelete="SET NULL")),
        sa.Column("story_time", sa.Text(), nullable=False, server_default=""),
        sa.Column("appearance_type", sa.Text(), nullable=False, server_default="actual"),
        sa.Column("role_in_scene", sa.Text(), nullable=False, server_default=""),
        sa.Column("summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
    )
    op.create_index("ix_character_appearances_character_id", "character_appearances", ["character_id"])
    op.create_table(
        "character_relationships",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("novel_id", sa.Text(), sa.ForeignKey("novels.id", ondelete="CASCADE"), nullable=False),
        sa.Column("left_character_id", sa.Text(), sa.ForeignKey("entities.id", ondelete="CASCADE"), nullable=False),
        sa.Column("right_character_id", sa.Text(), sa.ForeignKey("entities.id", ondelete="CASCADE"), nullable=False),
        sa.Column("relation_type", sa.Text(), nullable=False),
        sa.Column("strength", sa.Integer(), nullable=False, server_default="50"),
        sa.Column("is_public", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("left_perception", sa.Text(), nullable=False, server_default=""),
        sa.Column("right_perception", sa.Text(), nullable=False, server_default=""),
        sa.Column("start_story_time", sa.Text(), nullable=False, server_default=""),
        sa.Column("end_story_time", sa.Text(), nullable=False, server_default=""),
        sa.Column("change_reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("event_entity_id", sa.Text(), sa.ForeignKey("entities.id", ondelete="SET NULL")),
        sa.Column("status", sa.Text(), nullable=False, server_default="active"),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
    )
    op.create_index("ix_character_relationships_novel_id", "character_relationships", ["novel_id"])
    op.create_table(
        "character_domain_versions",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("character_id", sa.Text(), sa.ForeignKey("entities.id", ondelete="CASCADE"), nullable=False),
        sa.Column("record_type", sa.Text(), nullable=False),
        sa.Column("record_id", sa.Text(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("snapshot_json", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.UniqueConstraint("record_type", "record_id", "revision", name="ux_character_domain_version"),
    )
    op.create_index("ix_character_domain_versions_character_id", "character_domain_versions", ["character_id"])


def downgrade():
    raise RuntimeError("Character domain downgrade is disabled to preserve authored history.")
