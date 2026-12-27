from alembic import op
import sqlalchemy as sa


revision = "0033_workflow_engine"
down_revision = "0032_proposal_reanalysis"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "workflows",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("novel_id", sa.Text(), sa.ForeignKey("novels.id", ondelete="CASCADE"), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("definition_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.UniqueConstraint("id", "novel_id", name="ux_workflow_novel"),
        sa.CheckConstraint("revision >= 1", name="ck_workflow_revision"),
    )
    op.create_index("ix_workflow_novel_updated", "workflows", ["novel_id", "updated_at"])
    op.create_table(
        "workflow_runs",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("workflow_id", sa.Text(), nullable=False),
        sa.Column("novel_id", sa.Text(), nullable=False),
        sa.Column("workflow_revision", sa.Integer(), nullable=False),
        sa.Column("definition_json", sa.Text(), nullable=False),
        sa.Column("grants_json", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("worker_id", sa.Text()),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["workflow_id", "novel_id"], ["workflows.id", "workflows.novel_id"], ondelete="CASCADE"),
        sa.CheckConstraint("status IN ('queued','running','waiting','paused','interrupted','failed','completed','cancelled','rejected')", name="ck_workflow_run_status"),
    )
    op.create_index("ix_workflow_runs_created", "workflow_runs", ["workflow_id", "created_at"])
    op.create_index("ux_workflow_active", "workflow_runs", ["workflow_id"], unique=True,
                    sqlite_where=sa.text("status IN ('queued','running','waiting','paused','interrupted')"))
    op.create_table(
        "workflow_tasks",
        sa.Column("run_id", sa.Text(), sa.ForeignKey("workflow_runs.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("node_id", sa.Text(), primary_key=True),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("output", sa.Text(), nullable=False),
        sa.Column("error", sa.Text(), nullable=False),
        sa.Column("branch", sa.Text()),
        sa.Column("sources_json", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint("status IN ('pending','running','waiting','completed','skipped','failed','cancelled','rejected')", name="ck_workflow_task_status"),
        sa.CheckConstraint("attempts >= 0", name="ck_workflow_task_attempts"),
    )
    op.create_table(
        "workflow_logs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("run_id", sa.Text(), sa.ForeignKey("workflow_runs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("node_id", sa.Text()),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
    )
    op.create_index("ix_workflow_logs_run", "workflow_logs", ["run_id", "id"])


def downgrade():
    raise RuntimeError("Workflow downgrade is disabled to preserve task and approval history.")
