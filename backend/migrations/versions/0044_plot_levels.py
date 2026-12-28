"""Store each novel's ordered plot level labels and styles separately from node codes."""
from alembic import op
import sqlalchemy as sa


revision = "0044_plot_levels"
down_revision = "0043_story_search"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if not sa.inspect(op.get_bind()).has_table("story_plot_levels"):
        op.create_table(
            "story_plot_levels",
            sa.Column("novel_id", sa.Text(), sa.ForeignKey("novels.id", ondelete="CASCADE"), primary_key=True),
            sa.Column("revision", sa.Integer(), nullable=False),
            sa.Column("levels_json", sa.Text(), nullable=False),
            sa.Column("updated_at", sa.Text(), nullable=False),
            sa.CheckConstraint("typeof(revision) = 'integer' AND revision >= 1", name="ck_story_plot_levels_revision"),
            sa.CheckConstraint(
                "json_valid(levels_json) AND json_type(levels_json) = 'array' AND json_array_length(levels_json) = 5",
                name="ck_story_plot_levels_array",
            ),
        )


def downgrade() -> None:
    raise RuntimeError("Automated downgrade is disabled to preserve custom plot levels.")
