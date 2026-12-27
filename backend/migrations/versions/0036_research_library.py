"""Keep external research and anchored quotations separate from story canon."""
from alembic import op
import sqlalchemy as sa

from backend.app.services.research_search import install_research_index

revision = "0036_research_library"
down_revision = "0035_blueprint_grants"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "research_documents",
        sa.Column("rowid", sa.Integer(), primary_key=True),
        sa.Column("id", sa.Text(), nullable=False, unique=True),
        sa.Column("novel_id", sa.Text(), sa.ForeignKey("novels.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("category", sa.Text(), nullable=False),
        sa.Column("tags_json", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("format", sa.Text(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.UniqueConstraint("id", "novel_id", name="ux_research_document_owner"),
        sa.CheckConstraint("revision >= 1", name="ck_research_document_revision"),
        sa.CheckConstraint("status IN ('external','pending')", name="ck_research_document_status"),
        sa.CheckConstraint("format IN ('note','md','txt','pdf','docx')", name="ck_research_document_format"),
    )
    op.create_index("ix_research_documents_novel_updated", "research_documents", ["novel_id", "updated_at", "id"])
    op.create_table(
        "research_citations",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("document_id", sa.Text(), nullable=False),
        sa.Column("novel_id", sa.Text(), nullable=False),
        sa.Column("source_revision", sa.Integer(), nullable=False),
        sa.Column("start", sa.Integer(), nullable=False),
        sa.Column("end", sa.Integer(), nullable=False),
        sa.Column("quote", sa.Text(), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("target_type", sa.Text()),
        sa.Column("target_id", sa.Text()),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["document_id", "novel_id"], ["research_documents.id", "research_documents.novel_id"], ondelete="CASCADE"),
        sa.CheckConstraint("source_revision >= 1 AND start >= 0 AND end > start AND end - start = length(quote)", name="ck_research_range"),
        sa.CheckConstraint("(target_type IS NULL AND target_id IS NULL) OR (target_type IS NOT NULL AND target_type IN ('chapter','entity','plot_node') AND target_id IS NOT NULL)", name="ck_research_target"),
    )
    op.create_index("ix_research_citations_document", "research_citations", ["novel_id", "document_id", "start"])
    install_research_index(op.get_bind())


def downgrade():
    raise RuntimeError("Research downgrade is disabled to preserve sources and quotations.")
