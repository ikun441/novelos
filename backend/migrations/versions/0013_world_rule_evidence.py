"""Store authored evidence against rule and chapter revisions."""
from alembic import op
import sqlalchemy as sa


revision = "0013_world_rule_evidence"
down_revision = "0012_world_map_versions"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "entities",
        sa.Column("rule_revision", sa.Integer(), nullable=False, server_default="0"),
    )
    op.execute(
        "UPDATE entities SET rule_revision = 1 "
        "WHERE kind = '世界规则'"
    )
    op.create_table(
        "world_rule_evidence",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("entity_id", sa.Text(), sa.ForeignKey("entities.id", ondelete="CASCADE"), nullable=False),
        sa.Column("chapter_id", sa.Text(), sa.ForeignKey("chapters.id", ondelete="CASCADE"), nullable=False),
        sa.Column("rule_revision", sa.Integer(), nullable=False),
        sa.Column("chapter_revision", sa.Integer(), nullable=False),
        sa.Column("excerpt", sa.Text(), nullable=False),
        sa.Column("quote_start", sa.Integer(), nullable=False),
        sa.Column("quote_end", sa.Integer(), nullable=False),
        sa.Column("evidence_type", sa.Text(), nullable=False),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("rule_snapshot_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.CheckConstraint("typeof(rule_revision) = 'integer' AND rule_revision >= 1", name="ck_world_rule_evidence_rule_revision"),
        sa.CheckConstraint("typeof(chapter_revision) = 'integer' AND chapter_revision >= 1", name="ck_world_rule_evidence_chapter_revision"),
        sa.CheckConstraint("evidence_type IN ('supports', 'contradicts', 'exception')", name="ck_world_rule_evidence_type"),
        sa.CheckConstraint("quote_start >= 0 AND quote_end > quote_start", name="ck_world_rule_evidence_quote_range"),
        sa.CheckConstraint("quote_end - quote_start = length(excerpt)", name="ck_world_rule_evidence_quote_length"),
        sa.CheckConstraint("json_valid(rule_snapshot_json)", name="ck_world_rule_evidence_rule_snapshot_json"),
    )
    op.create_index(
        "ix_world_rule_evidence_entity_created",
        "world_rule_evidence",
        ["entity_id", "created_at", "id"],
    )


def downgrade():
    raise RuntimeError("World rule evidence downgrade is disabled to preserve authored evidence.")
