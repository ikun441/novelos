from sqlalchemy import CheckConstraint, ForeignKey, ForeignKeyConstraint, Index, Integer, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.models import Base


class BookBlueprint(Base):
    __tablename__ = "book_blueprints"
    __table_args__ = (
        UniqueConstraint("id", "novel_id", name="ux_book_blueprint_novel"),
        CheckConstraint("revision >= 1", name="ck_book_blueprint_revision"),
        Index("ix_book_blueprint_novel_updated", "novel_id", "updated_at"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    novel_id: Mapped[str] = mapped_column(Text, ForeignKey("novels.id", ondelete="CASCADE"))
    revision: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(Text)
    idea: Mapped[str] = mapped_column(Text)
    synopsis: Mapped[str] = mapped_column(Text)
    world: Mapped[str] = mapped_column(Text)
    characters: Mapped[str] = mapped_column(Text)
    requirements: Mapped[str] = mapped_column(Text)
    profiles_json: Mapped[str] = mapped_column(Text)
    modules_json: Mapped[str] = mapped_column(Text)
    published_json: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[str] = mapped_column(Text)


class BookBlueprintRun(Base):
    __tablename__ = "book_blueprint_runs"
    __table_args__ = (
        ForeignKeyConstraint(["blueprint_id", "novel_id"], ["book_blueprints.id", "book_blueprints.novel_id"], ondelete="CASCADE"),
        CheckConstraint("status IN ('queued','running','paused','interrupted','completed','failed','cancelled')", name="ck_book_blueprint_run_status"),
        CheckConstraint("requested_stage IS NULL OR requested_stage IN ('concept','world','characters','plot','chapters','review')", name="ck_book_blueprint_requested_stage"),
        CheckConstraint("stage IS NULL OR stage IN ('concept','world','characters','plot','chapters','review')", name="ck_book_blueprint_stage"),
        Index("ix_book_blueprint_runs_created", "blueprint_id", "created_at"),
        Index("ux_book_blueprint_active", "blueprint_id", unique=True, sqlite_where=text("status IN ('queued','running','paused','interrupted')")),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    blueprint_id: Mapped[str] = mapped_column(Text)
    novel_id: Mapped[str] = mapped_column(Text)
    blueprint_revision: Mapped[int] = mapped_column(Integer)
    grants_json: Mapped[str] = mapped_column(Text, server_default="{}")
    requested_stage: Mapped[str | None] = mapped_column(Text)
    stage: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    error: Mapped[str] = mapped_column(Text, default="", server_default="")
    worker_id: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[str] = mapped_column(Text)
