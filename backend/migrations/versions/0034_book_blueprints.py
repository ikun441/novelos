from alembic import op
import sqlalchemy as sa

revision = "0034_book_blueprints"
down_revision = "0033_workflow_engine"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "book_blueprints",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("novel_id", sa.Text(), sa.ForeignKey("novels.id", ondelete="CASCADE"), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("idea", sa.Text(), nullable=False),
        sa.Column("synopsis", sa.Text(), nullable=False),
        sa.Column("world", sa.Text(), nullable=False),
        sa.Column("characters", sa.Text(), nullable=False),
        sa.Column("requirements", sa.Text(), nullable=False),
        sa.Column("profiles_json", sa.Text(), nullable=False),
        sa.Column("modules_json", sa.Text(), nullable=False),
        sa.Column("published_json", sa.Text()),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.UniqueConstraint("id", "novel_id", name="ux_book_blueprint_novel"),
        sa.CheckConstraint("revision >= 1", name="ck_book_blueprint_revision"),
    )
    op.create_index("ix_book_blueprint_novel_updated", "book_blueprints", ["novel_id", "updated_at"])
    op.create_table(
        "book_blueprint_runs",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("blueprint_id", sa.Text(), nullable=False),
        sa.Column("novel_id", sa.Text(), nullable=False),
        sa.Column("blueprint_revision", sa.Integer(), nullable=False),
        sa.Column("requested_stage", sa.Text()),
        sa.Column("stage", sa.Text()),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("error", sa.Text(), nullable=False),
        sa.Column("worker_id", sa.Text()),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["blueprint_id", "novel_id"], ["book_blueprints.id", "book_blueprints.novel_id"], ondelete="CASCADE"),
        sa.CheckConstraint("status IN ('queued','running','paused','interrupted','completed','failed','cancelled')", name="ck_book_blueprint_run_status"),
        sa.CheckConstraint("requested_stage IS NULL OR requested_stage IN ('concept','world','characters','plot','chapters','review')", name="ck_book_blueprint_requested_stage"),
        sa.CheckConstraint("stage IS NULL OR stage IN ('concept','world','characters','plot','chapters','review')", name="ck_book_blueprint_stage"),
    )
    op.create_index("ix_book_blueprint_runs_created", "book_blueprint_runs", ["blueprint_id", "created_at"])
    op.create_index("ux_book_blueprint_active", "book_blueprint_runs", ["blueprint_id"], unique=True, sqlite_where=sa.text("status IN ('queued','running','paused','interrupted')"))


def downgrade():
    raise RuntimeError("Blueprint downgrade is disabled to preserve author drafts and history.")
