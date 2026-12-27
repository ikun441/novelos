"""Group chapters into volumes while preserving manuscript content and chapter order."""
from alembic import op
import sqlalchemy as sa

revision = "0038_chapter_volumes"
down_revision = "0037_decision_log"
branch_labels = None
depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    op.create_index("ux_chapters_id_novel", "chapters", ["id", "novel_id"], unique=True, if_not_exists=True)
    if not inspector.has_table("chapter_volumes"):
        op.create_table(
            "chapter_volumes",
            sa.Column("id", sa.Text(), primary_key=True),
            sa.Column("novel_id", sa.Text(), sa.ForeignKey("novels.id", ondelete="CASCADE"), nullable=False),
            sa.Column("title", sa.Text(), nullable=False),
            sa.Column("summary", sa.Text(), nullable=False, server_default=""),
            sa.Column("position", sa.Integer(), nullable=False),
            sa.UniqueConstraint("id", "novel_id", name="ux_chapter_volumes_id_novel"),
            sa.UniqueConstraint("novel_id", "title", name="ux_chapter_volumes_title"),
            sa.UniqueConstraint("novel_id", "position", name="ux_chapter_volumes_position"),
            sa.CheckConstraint("length(title) BETWEEN 1 AND 100 AND title = trim(title)", name="ck_chapter_volumes_title"),
            sa.CheckConstraint("length(summary) <= 4000", name="ck_chapter_volumes_summary"),
            sa.CheckConstraint(
                "typeof(position) = 'integer' AND position BETWEEN 0 AND 499", name="ck_chapter_volumes_position",
            ),
        )
    if not inspector.has_table("volume_chapters"):
        op.create_table(
            "volume_chapters",
            sa.Column("chapter_id", sa.Text(), primary_key=True),
            sa.Column("volume_id", sa.Text(), nullable=False),
            sa.Column("novel_id", sa.Text(), nullable=False),
            sa.ForeignKeyConstraint(
                ["volume_id", "novel_id"], ["chapter_volumes.id", "chapter_volumes.novel_id"],
                ondelete="CASCADE", name="fk_volume_chapters_volume_novel",
            ),
            sa.ForeignKeyConstraint(
                ["chapter_id", "novel_id"], ["chapters.id", "chapters.novel_id"],
                ondelete="CASCADE", name="fk_volume_chapters_chapter_novel",
            ),
        )
    op.create_index("ix_volume_chapters_novel_volume", "volume_chapters", ["novel_id", "volume_id"], if_not_exists=True)


def downgrade():
    raise RuntimeError("Chapter volume downgrade is disabled to preserve the author's volume structure.")
