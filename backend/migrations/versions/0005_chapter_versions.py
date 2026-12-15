"""Add complete chapter version history and project structure revision."""
from datetime import datetime, timezone
import uuid

from alembic import op
import sqlalchemy as sa


revision = "0005_chapter_versions"
down_revision = "0004_ocean_character_profile"
branch_labels = None
depends_on = None


def upgrade():
    connection = op.get_bind()
    novel_columns = {item["name"] for item in sa.inspect(connection).get_columns("novels")}
    if "structure_revision" not in novel_columns:
        op.add_column("novels", sa.Column("structure_revision", sa.Integer(), nullable=False, server_default="1"))
    run_columns = {item["name"] for item in sa.inspect(connection).get_columns("runs")}
    if "context_json" not in run_columns:
        op.add_column("runs", sa.Column("context_json", sa.Text(), nullable=False, server_default="{}"))
    op.create_table(
        "chapter_versions",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("chapter_id", sa.Text(), sa.ForeignKey("chapters.id", ondelete="CASCADE"), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="草稿"),
        sa.Column("source", sa.Text(), nullable=False, server_default="legacy"),
        sa.Column("summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("label", sa.Text()),
        sa.Column("created_at", sa.Text(), nullable=False),
    )
    op.create_index(
        "ix_chapter_versions_chapter_revision",
        "chapter_versions",
        ["chapter_id", "revision"],
    )
    chapters = connection.execute(sa.text(
        "SELECT id, revision, title, content, status, created_at, updated_at FROM chapters ORDER BY id"
    )).mappings().all()
    for chapter in chapters:
        old_versions = connection.execute(sa.text(
            "SELECT id, title, content, created_at FROM snapshots WHERE chapter_id=:chapter_id ORDER BY created_at, id"
        ), {"chapter_id": chapter["id"]}).mappings().all()
        version_start = max(1, int(chapter["revision"] or 1) - len(old_versions))
        for offset, snapshot in enumerate(old_versions):
            connection.execute(sa.text(
                "INSERT INTO chapter_versions (id,chapter_id,revision,title,content,status,source,summary,label,created_at) "
                "VALUES (:id,:chapter_id,:revision,:title,:content,:status,'legacy','',NULL,:created_at)"
            ), {
                "id": f"chapter-version-{uuid.uuid4().hex}",
                "chapter_id": chapter["id"],
                "revision": version_start + offset,
                "title": snapshot["title"],
                "content": snapshot["content"],
                "status": "草稿",
                "created_at": snapshot["created_at"],
            })
        current_revision = max(
            int(chapter["revision"] or 1), version_start + len(old_versions)
        )
        if current_revision != chapter["revision"]:
            connection.execute(sa.text(
                "UPDATE chapters SET revision=:revision WHERE id=:chapter_id"
            ), {"revision": current_revision, "chapter_id": chapter["id"]})
        connection.execute(sa.text(
            "INSERT INTO chapter_versions (id,chapter_id,revision,title,content,status,source,summary,label,created_at) "
            "VALUES (:id,:chapter_id,:revision,:title,:content,:status,'migration','既有章节当前内容',NULL,:created_at)"
        ), {
            "id": f"chapter-version-{uuid.uuid4().hex}",
            "chapter_id": chapter["id"],
            "revision": current_revision,
            "title": chapter["title"],
            "content": chapter["content"],
            "status": chapter["status"],
            "created_at": chapter["updated_at"] or chapter["created_at"] or datetime.now(timezone.utc).isoformat(),
        })


def downgrade():
    raise RuntimeError("Chapter version downgrade is disabled to prevent data loss.")
