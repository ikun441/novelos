"""Backfill local search for current chapters, plot nodes and plot lines."""
from alembic import op

from backend.app.services.knowledge_index import install_story_index


revision = "0043_story_search"
down_revision = "0042_branch_reports"
branch_labels = None
depends_on = None


def upgrade() -> None:
    install_story_index(op.get_bind())


def downgrade() -> None:
    raise RuntimeError("Automated downgrade is disabled to preserve story search indexes.")
