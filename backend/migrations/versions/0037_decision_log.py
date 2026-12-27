"""Preserve authors' decisions independently of proposals and their targets."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.sqlite import insert

from backend.app.models.decisions import proposal_decision_values

revision = "0037_decision_log"
down_revision = "0036_research_library"
branch_labels = None
depends_on = None


def _ensure_table(name, *columns):
    connection = op.get_bind()
    if sa.inspect(connection).has_table(name):
        return sa.Table(name, sa.MetaData(), autoload_with=connection, resolve_fks=False)
    return op.create_table(name, *columns)


def upgrade():
    records = _ensure_table(
        "decision_records",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("novel_id", sa.Text(), sa.ForeignKey("novels.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("original_content", sa.Text(), nullable=False),
        sa.Column("suggested_content", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("author_decision", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("original_status", sa.Text(), nullable=False),
        sa.Column("origin", sa.Text(), nullable=False),
        sa.Column("supersedes_id", sa.Text(), unique=True),
        sa.Column("superseded_by_id", sa.Text(), unique=True),
        sa.Column("proposal_id", sa.Text(), unique=True),
        sa.Column("evidence_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.UniqueConstraint("id", "novel_id", name="ux_decision_owner"),
        sa.ForeignKeyConstraint(
            ["supersedes_id", "novel_id"], ["decision_records.id", "decision_records.novel_id"],
            deferrable=True, initially="DEFERRED",
        ),
        sa.ForeignKeyConstraint(
            ["superseded_by_id", "novel_id"], ["decision_records.id", "decision_records.novel_id"],
            deferrable=True, initially="DEFERRED",
        ),
        sa.CheckConstraint("typeof(revision) = 'integer' AND revision >= 1", name="ck_decision_revision"),
        sa.CheckConstraint("origin IN ('author','proposal')", name="ck_decision_origin"),
        sa.CheckConstraint("original_status IN ('accepted','rejected','revised')", name="ck_decision_original_status"),
        sa.CheckConstraint("status = original_status OR status = 'superseded'", name="ck_decision_status"),
        sa.CheckConstraint("supersedes_id IS NOT id AND superseded_by_id IS NOT id", name="ck_decision_no_self"),
        sa.CheckConstraint("json_valid(evidence_json) AND json_type(evidence_json) = 'array'", name="ck_decision_evidence"),
    )
    op.create_index("ix_decision_novel_created", "decision_records", ["novel_id", "created_at", "id"], if_not_exists=True)
    op.create_index(
        "ix_decision_novel_status_created", "decision_records", ["novel_id", "status", "created_at", "id"],
        if_not_exists=True,
    )
    links = _ensure_table(
        "decision_links",
        sa.Column("decision_id", sa.Text(), primary_key=True),
        sa.Column("target_type", sa.Text(), primary_key=True),
        sa.Column("target_id", sa.Text(), primary_key=True),
        sa.Column("novel_id", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["decision_id", "novel_id"], ["decision_records.id", "decision_records.novel_id"], ondelete="CASCADE",
        ),
        sa.CheckConstraint("target_type IN ('character','chapter','plot_node','proposal')", name="ck_decision_target"),
    )
    op.create_index(
        "ix_decision_link_target", "decision_links", ["novel_id", "target_type", "target_id", "decision_id"],
        if_not_exists=True,
    )
    _backfill(op.get_bind(), records, links)


def _backfill(connection, records, links):
    proposals = connection.execute(sa.text("""
        SELECT proposals.*, chapters.novel_id AS chapter_owner
        FROM proposals LEFT JOIN chapters ON chapters.id = proposals.chapter_id
        WHERE proposals.status IN ('approved', 'revised', 'rejected', 'superseded')
    """)).mappings()
    create_record = insert(records).on_conflict_do_nothing()
    for proposal in proposals:
        values = proposal_decision_values(dict(proposal))
        if not connection.execute(create_record, values).rowcount:
            continue
        targets = [("proposal", proposal["id"])]
        if proposal["chapter_owner"] in (None, proposal["novel_id"]):
            targets.append(("chapter", proposal["chapter_id"]))
        connection.execute(links.insert(), [
            {"decision_id": values["id"], "novel_id": values["novel_id"],
             "target_type": target_type, "target_id": target_id}
            for target_type, target_id in targets
        ])


def downgrade():
    raise RuntimeError("Decision log downgrade is disabled to preserve author decisions.")
