"""Archive chapter content and its dependency graph before unlinking and deletion."""
from alembic import op
import sqlalchemy as sa


revision = "0021_chapter_deletion_archives"
down_revision = "0020_story_event_time_semantics"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "chapter_deletion_archives",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("novel_id", sa.Text(), sa.ForeignKey("novels.id", ondelete="CASCADE"), nullable=False),
        sa.Column("original_chapter_id", sa.Text(), nullable=False),
        sa.Column("chapter_title", sa.Text(), nullable=False),
        sa.Column("deleted_at", sa.Text(), nullable=False),
        sa.Column("archive_json", sa.Text(), nullable=False),
        sa.CheckConstraint("length(chapter_title) BETWEEN 1 AND 120", name="ck_chapter_deletion_archives_title"),
        sa.CheckConstraint("json_valid(archive_json) AND json_type(archive_json) = 'object'", name="ck_chapter_deletion_archives_json"),
    )
    op.create_index(
        "ix_chapter_deletion_archives_novel_deleted",
        "chapter_deletion_archives",
        ["novel_id", "deleted_at", "id"],
    )


def downgrade():
    raise RuntimeError("Chapter deletion archive downgrade is disabled to preserve authored data.")
