"""Allow one chapter or one entity per proposal and retain existing reviews."""
from alembic import op
import sqlalchemy as sa


revision = "0054_entity_proposals"
down_revision = "0053_agent_long_term_memory"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # SQLite fires ON DELETE CASCADE / SET NULL when batch mode replaces
    # proposals. Move both references out of the way within the same transaction.
    op.execute("CREATE TEMP TABLE saved_reviews AS SELECT * FROM proposal_reanalyses")
    op.execute("DELETE FROM proposal_reanalyses")
    with op.batch_alter_table("proposals", recreate="always") as batch:
        batch.alter_column("chapter_id", existing_type=sa.Text(), nullable=True)
        batch.add_column(sa.Column("entity_id", sa.Text(), nullable=True))
        batch.create_foreign_key("fk_proposals_entity", "entities", ["entity_id"], ["id"], ondelete="CASCADE")
        batch.create_check_constraint(
            "ck_proposals_target",
            "(change_type = 'chapter_body' AND chapter_id IS NOT NULL AND entity_id IS NULL) OR "
            "(change_type IN ('character_content','world_content') AND entity_id IS NOT NULL "
            "AND chapter_id IS NULL AND length(original_content) <= 20000 AND length(suggested_content) <= 20000 "
            "AND (accepted_content IS NULL OR length(accepted_content) <= 20000))",
        )
        batch.create_index("ix_proposals_entity_status", ["entity_id", "status"])
    op.execute("INSERT INTO proposal_reanalyses SELECT * FROM saved_reviews")
    op.execute("DROP TABLE temp.saved_reviews")
    with op.batch_alter_table("decision_links", recreate="always") as batch:
        batch.drop_constraint("ck_decision_target", type_="check")
        batch.create_check_constraint(
            "ck_decision_target", "target_type IN ('character','world','chapter','plot_node','proposal')",
        )


def downgrade() -> None:
    raise RuntimeError("Automated downgrade is disabled to preserve proposal history.")
