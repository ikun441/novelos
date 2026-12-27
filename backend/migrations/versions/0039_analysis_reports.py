"""Persist scoped analysis history, ordered evidence and worker ownership."""
from alembic import op
import sqlalchemy as sa

revision = "0039_analysis_reports"
down_revision = "0038_chapter_volumes"
branch_labels = None
depends_on = None


def upgrade():
    if not sa.inspect(op.get_bind()).has_table("analysis_reports"):
        op.create_table(
            "analysis_reports",
            sa.Column("id", sa.Text(), primary_key=True),
            sa.Column("novel_id", sa.Text(), sa.ForeignKey("novels.id", ondelete="CASCADE"), nullable=False),
            sa.Column("previous_id", sa.Text()), sa.Column("target_id", sa.Text()), sa.Column("worker_id", sa.Text()),
            sa.Column("source_count", sa.Integer(), nullable=False),
            *(sa.Column(field, sa.Text(), nullable=False) for field in (
                "scope", "title", "profile_id", "profile_name", "model", "focus", "grants_json",
                "source_digest", "sources_json", "status", "content", "error", "created_at", "updated_at",
            )),
            sa.UniqueConstraint("id", "novel_id", name="ux_analysis_report_novel"),
            sa.ForeignKeyConstraint(["previous_id", "novel_id"], ["analysis_reports.id", "analysis_reports.novel_id"],
                                    name="fk_analysis_report_previous", ondelete="CASCADE"),
            sa.CheckConstraint("previous_id IS NULL OR previous_id <> id",
                               name="ck_analysis_report_parent"),
            sa.CheckConstraint("(scope IN ('book','plot','world') AND target_id IS NULL) OR (scope IN ('volume','chapter','character') AND target_id IS NOT NULL)",
                               name="ck_analysis_report_target"),
            sa.CheckConstraint("status IN ('queued','running','completed','failed','cancelled','interrupted')",
                               name="ck_analysis_report_status"),
            sa.CheckConstraint("(status = 'running') = (worker_id IS NOT NULL)",
                               name="ck_analysis_report_worker"),
        )
    op.create_index("ux_analysis_report_active", "analysis_reports", ["novel_id"], unique=True,
                    sqlite_where=sa.text("status IN ('queued','running')"), if_not_exists=True)
    op.create_index("ix_analysis_report_history", "analysis_reports", ["novel_id", "created_at", "id"], if_not_exists=True)
    op.create_index("ix_analysis_report_target", "analysis_reports",
                    ["novel_id", "scope", "target_id", "created_at", "id"], if_not_exists=True)


def downgrade():
    raise RuntimeError("Automated downgrade is disabled to preserve analysis reports.")
