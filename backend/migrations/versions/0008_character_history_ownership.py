"""Link character state snapshots to chapters and both relationship owners."""
import uuid

from alembic import op
import sqlalchemy as sa


revision = "0008_character_history_ownership"
down_revision = "0007_character_domain"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("character_states") as batch:
        batch.add_column(sa.Column("trigger_chapter_id", sa.Text()))
        batch.create_foreign_key(
            "fk_character_state_trigger_chapter", "chapters",
            ["trigger_chapter_id"], ["id"], ondelete="SET NULL",
        )
    with op.batch_alter_table("character_domain_versions", recreate="always") as batch:
        batch.drop_constraint("ux_character_domain_version", type_="unique")
        batch.create_unique_constraint(
            "ux_character_domain_version_owner",
            ["character_id", "record_type", "record_id", "revision"],
        )

    connection = op.get_bind()
    rows = connection.execute(sa.text(
        "SELECT v.character_id,v.record_type,v.record_id,v.revision,v.snapshot_json,v.reason,v.created_at,"
        "r.right_character_id FROM character_domain_versions v "
        "JOIN character_relationships r ON r.id=v.record_id "
        "WHERE v.record_type='relationship' AND v.character_id=r.left_character_id"
    )).mappings().all()
    for row in rows:
        connection.execute(sa.text(
            "INSERT INTO character_domain_versions "
            "(id,character_id,record_type,record_id,revision,snapshot_json,reason,created_at) "
            "VALUES (:id,:character_id,:record_type,:record_id,:revision,:snapshot_json,:reason,:created_at)"
        ), {
            "id": f"character-version-{uuid.uuid4().hex}",
            "character_id": row["right_character_id"],
            "record_type": row["record_type"],
            "record_id": row["record_id"],
            "revision": row["revision"],
            "snapshot_json": row["snapshot_json"],
            "reason": row["reason"],
            "created_at": row["created_at"],
        })


def downgrade():
    raise RuntimeError("Character history downgrade is disabled to preserve authored history.")
