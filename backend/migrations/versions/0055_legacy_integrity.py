"""Reconcile constraints absent in early installations of already stamped revisions."""
from alembic import op
import sqlalchemy as sa


revision = "0055_legacy_integrity"
down_revision = "0054_entity_proposals"
branch_labels = None
depends_on = None


def ensure_unique_index(inspector, table, name, columns):
    index = next((item for item in inspector.get_indexes(table) if item["name"] == name), None)
    if index is not None:
        if (index["unique"] and index["column_names"] == columns
                and index.get("dialect_options", {}).get("sqlite_where") is None):
            return
        op.drop_index(name, table_name=table)
    op.create_index(name, table, columns, unique=True)


def repair_teams(inspector):
    ensure_unique_index(inspector, "agent_profiles", "ux_agent_profiles_id_novel", ["id", "novel_id"])
    table = "agent_team_members"
    has_profile = any(
        key["constrained_columns"] == ["profile_id"] and key["referred_table"] == "agent_profiles"
        for key in inspector.get_foreign_keys(table)
    )
    checks = {check["name"] for check in inspector.get_check_constraints(table)}
    missing_scope = "ck_agent_team_members_profile_scope" not in checks
    missing_dependencies = "ck_agent_team_members_dependencies" not in checks
    if has_profile and not missing_scope and not missing_dependencies:
        return
    with op.batch_alter_table(table, recreate="always") as batch:
        if not has_profile:
            batch.create_foreign_key("fk_agent_team_members_profile", "agent_profiles", ["profile_id"], ["id"],
                                     ondelete="RESTRICT")
        if missing_scope:
            batch.create_check_constraint("ck_agent_team_members_profile_scope",
                                          "profile_novel_id IS NULL OR profile_novel_id = novel_id")
        if missing_dependencies:
            batch.create_check_constraint("ck_agent_team_members_dependencies",
                                          "json_valid(depends_on_json) AND json_type(depends_on_json) = 'array'")


def repair_suggestions(inspector):
    table = "character_state_suggestions"
    column = next(item for item in inspector.get_columns(table) if item["name"] == "run_id")
    key = next((item for item in inspector.get_foreign_keys(table) if item["constrained_columns"] == ["run_id"]), None)
    if column["nullable"] and key and key["options"].get("ondelete", "").upper() == "SET NULL":
        return
    naming = {"fk": "fk_%(table_name)s_%(column_0_name)s"}
    with op.batch_alter_table(table, recreate="always", naming_convention=naming) as batch:
        if key:
            batch.drop_constraint(key["name"] or "fk_character_state_suggestions_run_id", type_="foreignkey")
        batch.alter_column("run_id", existing_type=sa.Text(), nullable=True)
        batch.create_foreign_key("fk_character_state_suggestions_run_id", "runs", ["run_id"], ["id"],
                                 ondelete="SET NULL")


def repair_maps(inspector):
    checks = {item["name"]: item["sqltext"] for item in inspector.get_check_constraints("world_maps")}
    if "length(name)" not in checks.get("ck_world_maps_name", ""):
        for kind in ("chapter", "entity", "novel"):
            op.execute(f"DROP TRIGGER IF EXISTS tr_world_maps_{kind}_delete")
        op.execute("CREATE TEMP TABLE saved_map_versions AS SELECT * FROM world_map_versions")
        op.execute("DELETE FROM world_map_versions")
        with op.batch_alter_table("world_maps", recreate="always") as batch:
            if "ck_world_maps_name" in checks:
                batch.drop_constraint("ck_world_maps_name", type_="check")
            batch.create_check_constraint("ck_world_maps_name",
                                          "length(name) BETWEEN 1 AND 80 AND length(trim(name)) >= 1")
        op.execute("INSERT INTO world_map_versions SELECT * FROM saved_map_versions")
        op.execute("DROP TABLE temp.saved_map_versions")
    for table, kind in (("entities", "entity"), ("chapters", "chapter")):
        op.execute(f"""
            CREATE TRIGGER IF NOT EXISTS tr_world_maps_{kind}_delete
            BEFORE DELETE ON {table}
            WHEN EXISTS (
                SELECT 1 FROM world_maps AS world_map,
                    json_each(world_map.document_json, '$.objects') AS map_object,
                    json_each(map_object.value, '$.bindings') AS binding
                WHERE world_map.novel_id = OLD.novel_id
                    AND json_extract(binding.value, '$.target_type') = '{kind}'
                    AND json_extract(binding.value, '$.target_id') = OLD.id
            )
            BEGIN
                SELECT RAISE(ABORT, 'world_map_binding_exists');
            END
        """)
    op.execute("""
        CREATE TRIGGER IF NOT EXISTS tr_world_maps_novel_delete
        BEFORE DELETE ON novels
        BEGIN
            DELETE FROM world_maps WHERE novel_id = OLD.id;
        END
    """)


def upgrade():
    connection = op.get_bind()
    inspector = sa.inspect(connection)
    repair_teams(inspector)
    repair_suggestions(inspector)
    repair_maps(inspector)
    for kind in ("node", "edge"):
        table = f"story_plot_{kind}_versions"
        ensure_unique_index(inspector, table, f"ix_{table}_{kind}_revision", [kind + "_id", "revision"])
    if connection.exec_driver_sql("PRAGMA foreign_key_check").first():
        raise RuntimeError("升级中发现无效数据关联。已取消升级，请检查迁移前备份。")


def downgrade():
    raise RuntimeError("Automatic downgrade is disabled to preserve integrity checks.")
