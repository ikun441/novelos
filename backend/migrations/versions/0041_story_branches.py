"""Isolate experimental drafts and bind forks to an exact same-book revision."""
from alembic import op
import sqlalchemy as sa

revision = "0041_story_branches"
down_revision = "0040_knowledge_search"
branch_labels = None
depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table("story_branches"):
        op.create_table(
            "story_branches",
            sa.Column("id", sa.Text(), primary_key=True),
            sa.Column("novel_id", sa.Text(), sa.ForeignKey("novels.id", ondelete="CASCADE"), nullable=False),
            sa.Column("name", sa.Text(), nullable=False),
            sa.Column("parent_id", sa.Text()), sa.Column("parent_revision", sa.Integer()),
            sa.Column("revision", sa.Integer(), nullable=False), sa.Column("item_count", sa.Integer(), nullable=False),
            sa.Column("edges_json", sa.Text(), nullable=False),
            sa.Column("created_at", sa.Text(), nullable=False), sa.Column("updated_at", sa.Text(), nullable=False),
            sa.UniqueConstraint("novel_id", "name", name="ux_branch_name"),
            sa.UniqueConstraint("novel_id", "id", name="ux_branch_owner"),
            sa.CheckConstraint("length(trim(name)) BETWEEN 1 AND 80 AND instr(name, char(0)) = 0", name="ck_branch_name"),
            sa.CheckConstraint("item_count BETWEEN 1 AND 100 AND revision > 0", name="ck_branch_size"),
            sa.CheckConstraint("json_valid(edges_json) AND json_type(edges_json) = 'array'", name="ck_branch_edges"),
            sa.CheckConstraint("(parent_id IS NULL) = (parent_revision IS NULL) AND parent_id IS NOT id",
                               name="ck_branch_parent"),
            sa.ForeignKeyConstraint(["novel_id", "parent_id", "parent_revision"],
                                    ["story_branch_versions.novel_id", "story_branch_versions.branch_id",
                                     "story_branch_versions.revision"], name="fk_branch_origin",
                                    deferrable=True, initially="DEFERRED"),
        )
    if not inspector.has_table("story_branch_versions"):
        op.create_table(
            "story_branch_versions",
            sa.Column("novel_id", sa.Text(), primary_key=True), sa.Column("branch_id", sa.Text(), primary_key=True),
            sa.Column("revision", sa.Integer(), primary_key=True), sa.Column("action", sa.Text(), nullable=False),
            sa.Column("created_at", sa.Text(), nullable=False), sa.Column("targets_json", sa.Text(), nullable=False),
            sa.Column("items_json", sa.Text(), nullable=False),
            sa.ForeignKeyConstraint(["novel_id", "branch_id"], ["story_branches.novel_id", "story_branches.id"],
                                    name="fk_branch_version_owner", ondelete="CASCADE"),
            sa.CheckConstraint("revision > 0", name="ck_branch_version"),
            sa.CheckConstraint("action IN ('created','forked','edited','merged','rebased')", name="ck_branch_action"),
            *(sa.CheckConstraint(f"json_valid({field}) AND json_type({field}) = 'array' AND "
                                 f"json_array_length({field}) BETWEEN 1 AND 100", name=f"ck_branch_{field}")
              for field in ("items_json", "targets_json")),
        )
    op.create_index("ix_branch_history", "story_branches", ["novel_id", "updated_at", "id"], if_not_exists=True)
    op.create_index("ix_branch_parent", "story_branches", ["novel_id", "parent_id", "parent_revision"], if_not_exists=True)
    op.execute("""CREATE TRIGGER IF NOT EXISTS story_branch_versions_immutable
                  BEFORE UPDATE ON story_branch_versions BEGIN
                  SELECT RAISE(ABORT, 'immutable branch revision'); END""")


def downgrade():
    raise RuntimeError("Automated downgrade is disabled to preserve experimental drafts.")
