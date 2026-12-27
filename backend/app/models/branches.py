"""Private working copies with an append-only sequence of revisions."""
from sqlalchemy import CheckConstraint, ForeignKey, ForeignKeyConstraint, Index, Integer, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.models import Base


class StoryBranch(Base):
    __tablename__ = "story_branches"
    __table_args__ = (
        UniqueConstraint("novel_id", "name", name="ux_branch_name"),
        UniqueConstraint("novel_id", "id", name="ux_branch_owner"),
        CheckConstraint("length(trim(name)) BETWEEN 1 AND 80 AND instr(name, char(0)) = 0", name="ck_branch_name"),
        CheckConstraint("item_count BETWEEN 1 AND 100 AND revision > 0", name="ck_branch_size"),
        CheckConstraint("json_valid(edges_json) AND json_type(edges_json) = 'array'", name="ck_branch_edges"),
        CheckConstraint("(parent_id IS NULL) = (parent_revision IS NULL) AND parent_id IS NOT id",
                        name="ck_branch_parent"),
        ForeignKeyConstraint(["novel_id", "parent_id", "parent_revision"],
                             ["story_branch_versions.novel_id", "story_branch_versions.branch_id",
                              "story_branch_versions.revision"], name="fk_branch_origin", use_alter=True,
                             deferrable=True, initially="DEFERRED"),
        Index("ix_branch_history", "novel_id", "updated_at", "id"),
        Index("ix_branch_parent", "novel_id", "parent_id", "parent_revision"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    novel_id: Mapped[str] = mapped_column(Text, ForeignKey("novels.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(Text)
    parent_id: Mapped[str | None] = mapped_column(Text)
    parent_revision: Mapped[int | None] = mapped_column(Integer)
    revision: Mapped[int] = mapped_column(Integer)
    item_count: Mapped[int] = mapped_column(Integer)
    edges_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[str] = mapped_column(Text)


class StoryBranchVersion(Base):
    __tablename__ = "story_branch_versions"
    __table_args__ = (
        ForeignKeyConstraint(["novel_id", "branch_id"], ["story_branches.novel_id", "story_branches.id"],
                             name="fk_branch_version_owner", ondelete="CASCADE"),
        CheckConstraint("revision > 0", name="ck_branch_version"),
        CheckConstraint("action IN ('created','forked','edited','merged','rebased')", name="ck_branch_action"),
        *(CheckConstraint(f"json_valid({field}) AND json_type({field}) = 'array' AND "
                          f"json_array_length({field}) BETWEEN 1 AND 100", name=f"ck_branch_{field}")
          for field in ("items_json", "targets_json")),
    )

    novel_id: Mapped[str] = mapped_column(Text, primary_key=True)
    branch_id: Mapped[str] = mapped_column(Text, primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, primary_key=True)
    action: Mapped[str] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text)
    targets_json: Mapped[str] = mapped_column(Text)
    items_json: Mapped[str] = mapped_column(Text)
