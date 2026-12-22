"""Persist safe recovery metadata without retaining transient images."""
from alembic import op
import sqlalchemy as sa


revision = "0029_run_recovery"
down_revision = "0028_agent_providers"
branch_labels = None
depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    columns = {column["name"] for column in inspector.get_columns("runs")}
    if "images_requested" not in columns:
        op.add_column("runs", sa.Column(
            "images_requested", sa.Boolean(), nullable=False, server_default=sa.false()
        ))
    if "recovery_supported" not in columns:
        op.add_column("runs", sa.Column(
            "recovery_supported", sa.Boolean(), nullable=False, server_default=sa.false()
        ))
    if "resumed_from_id" not in columns:
        op.add_column("runs", sa.Column(
            "resumed_from_id", sa.Text(), nullable=True
        ))

    foreign_keys = inspector.get_foreign_keys("runs")
    has_self_reference = any(
        foreign_key.get("referred_table") == "runs"
        and foreign_key.get("constrained_columns") == ["resumed_from_id"]
        for foreign_key in foreign_keys
    )
    if not has_self_reference:
        with op.batch_alter_table("runs", recreate="always") as batch_op:
            batch_op.create_foreign_key(
                "fk_runs_resumed_from_id_runs", "runs",
                ["resumed_from_id"], ["id"], ondelete="SET NULL",
            )

    indexes = {index["name"] for index in sa.inspect(op.get_bind()).get_indexes("runs")}
    if "ux_runs_resumed_from_id" not in indexes:
        op.create_index("ux_runs_resumed_from_id", "runs", ["resumed_from_id"], unique=True)


def downgrade():
    raise RuntimeError("Run recovery downgrade is disabled to preserve execution history.")
