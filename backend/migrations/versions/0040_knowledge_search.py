"""Index existing entities and decisions and track their updates locally."""
from alembic import op

from backend.app.services.knowledge_index import install_knowledge_index

revision = "0040_knowledge_search"
down_revision = "0039_analysis_reports"
branch_labels = None
depends_on = None


def upgrade():
    install_knowledge_index(op.get_bind())


def downgrade():
    raise RuntimeError("Automated downgrade is disabled to preserve knowledge indexes.")
