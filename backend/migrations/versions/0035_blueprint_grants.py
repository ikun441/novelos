"""Backfill the authorization snapshot column on pre-release blueprint databases."""
from alembic import op
import sqlalchemy as sa

revision = "0035_blueprint_grants"
down_revision = "0034_book_blueprints"
branch_labels = None
depends_on = None


def upgrade():
    columns = sa.inspect(op.get_bind()).get_columns("book_blueprint_runs")
    if not any(column["name"] == "grants_json" for column in columns):
        op.add_column("book_blueprint_runs", sa.Column("grants_json", sa.Text(), nullable=False, server_default="{}"))
    op.execute("""
        UPDATE book_blueprint_runs
        SET status = 'cancelled', worker_id = NULL, error = '旧运行缺少授权快照，请检查草稿后重新生成。'
        WHERE status IN ('queued', 'running', 'paused', 'interrupted') AND grants_json = '{}'
    """)


def downgrade():
    raise RuntimeError("Blueprint downgrade is disabled to preserve authorization snapshots.")
