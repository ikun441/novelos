"""Normalize chapter revisions and enforce per-chapter version uniqueness."""
import uuid

from alembic import op
import sqlalchemy as sa


revision = "0006_chapter_version_order"
down_revision = "0005_chapter_versions"
branch_labels = None
depends_on = None


def upgrade():
    connection = op.get_bind()
    chapters = connection.execute(sa.text(
        "SELECT id, revision, title, content, status, updated_at, created_at FROM chapters ORDER BY id"
    )).mappings().all()
    for chapter in chapters:
        versions = connection.execute(sa.text(
            "SELECT id, title, content, status, created_at FROM chapter_versions "
            "WHERE chapter_id=:chapter_id ORDER BY created_at, id"
        ), {"chapter_id": chapter["id"]}).mappings().all()
        current_index = next((
            index for index in range(len(versions) - 1, -1, -1)
            if (versions[index]["title"], versions[index]["content"], versions[index]["status"])
            == (chapter["title"], chapter["content"], chapter["status"])
        ), None)
        if current_index is None:
            current_id = f"chapter-version-{uuid.uuid4().hex}"
            connection.execute(sa.text(
                "INSERT INTO chapter_versions (id,chapter_id,revision,title,content,status,source,summary,created_at) "
                "VALUES (:id,:chapter_id,1,:title,:content,:status,'migration','迁移当前章节内容',:created_at)"
            ), {
                "id": current_id, "chapter_id": chapter["id"],
                "title": chapter["title"], "content": chapter["content"],
                "status": chapter["status"],
                "created_at": chapter["updated_at"] or chapter["created_at"],
            })
            versions = [*versions, {
                "id": current_id, "title": chapter["title"],
                "content": chapter["content"], "status": chapter["status"],
                "created_at": chapter["updated_at"] or chapter["created_at"],
            }]
            current_index = len(versions) - 1
        current = versions[current_index]
        ordered = [version for index, version in enumerate(versions) if index != current_index] + [current]
        latest_revision = max(int(chapter["revision"] or 1), len(ordered))
        first_revision = latest_revision - len(ordered) + 1
        for offset, version in enumerate(ordered):
            connection.execute(sa.text(
                "UPDATE chapter_versions SET revision=:revision WHERE id=:id"
            ), {"revision": first_revision + offset, "id": version["id"]})
        if latest_revision != chapter["revision"]:
            connection.execute(sa.text(
                "UPDATE chapters SET revision=:revision WHERE id=:chapter_id"
            ), {"revision": latest_revision, "chapter_id": chapter["id"]})
    indexes = {item["name"] for item in sa.inspect(connection).get_indexes("chapter_versions")}
    if "ix_chapter_versions_chapter_revision" in indexes:
        op.drop_index("ix_chapter_versions_chapter_revision", table_name="chapter_versions")
    op.create_index(
        "ux_chapter_versions_chapter_revision",
        "chapter_versions", ["chapter_id", "revision"], unique=True,
    )


def downgrade():
    raise RuntimeError("Chapter version downgrade is disabled to prevent data loss.")
