"""Persist validated world map documents with revision and novel ownership."""
from alembic import op
import sqlalchemy as sa


revision = "0011_world_maps"
down_revision = "0010_character_state_suggestions"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "world_maps",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("novel_id", sa.Text(), sa.ForeignKey("novels.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("document_json", sa.Text(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.UniqueConstraint("novel_id", "name", name="ux_world_maps_novel_name"),
        sa.CheckConstraint("length(name) BETWEEN 1 AND 80 AND length(trim(name)) >= 1", name="ck_world_maps_name"),
        sa.CheckConstraint("typeof(revision) = 'integer' AND revision >= 1", name="ck_world_maps_revision"),
        sa.CheckConstraint(
            "CASE WHEN json_valid(document_json) THEN coalesce("
            "json_type(document_json) = 'object' "
            "AND json_type(document_json, '$.width') = 'integer' "
            "AND json_extract(document_json, '$.width') BETWEEN 100 AND 10000 "
            "AND json_type(document_json, '$.height') = 'integer' "
            "AND json_extract(document_json, '$.height') BETWEEN 100 AND 10000 "
            "AND json_type(document_json, '$.layers') = 'array' "
            "AND json_type(document_json, '$.objects') = 'array' "
            "AND json_type(document_json, '$.background') IN ('null', 'object'), 0) ELSE 0 END",
            name="ck_world_maps_document_json",
        ),
    )
    op.create_index("ix_world_maps_novel_updated", "world_maps", ["novel_id", "updated_at"])
    for table, target_type in (("entities", "entity"), ("chapters", "chapter")):
        op.execute(sa.text(f"""
            CREATE TRIGGER tr_world_maps_{target_type}_delete
            BEFORE DELETE ON {table}
            WHEN EXISTS (
                SELECT 1 FROM world_maps AS world_map,
                    json_each(world_map.document_json, '$.objects') AS map_object,
                    json_each(map_object.value, '$.bindings') AS binding
                WHERE world_map.novel_id = OLD.novel_id
                    AND json_extract(binding.value, '$.target_type') = '{target_type}'
                    AND json_extract(binding.value, '$.target_id') = OLD.id
            )
            BEGIN
                SELECT RAISE(ABORT, 'world_map_binding_exists');
            END
        """))
    op.execute(sa.text("""
        CREATE TRIGGER tr_world_maps_novel_delete
        BEFORE DELETE ON novels
        BEGIN
            DELETE FROM world_maps WHERE novel_id = OLD.id;
        END
    """))


def downgrade():
    raise RuntimeError("World map downgrade is disabled to preserve authored maps.")
