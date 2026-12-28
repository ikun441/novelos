"""Allow authored foreshadowing links to plot nodes and lines."""
from alembic import op


revision = "0046_foreshadow_plot_links"
down_revision = "0045_plot_node_notes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("foreshadowing_links", recreate="always") as batch:
        batch.drop_constraint("ck_foreshadowing_links_target_type", type_="check")
        batch.create_check_constraint(
            "ck_foreshadowing_links_target_type",
            "target_type IN ('entity', 'story_event', 'timeline', 'plot_node', 'plot_line')",
        )


def downgrade() -> None:
    raise RuntimeError("Automated downgrade is disabled to preserve plot foreshadowing links.")
