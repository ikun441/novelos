from sqlalchemy import CheckConstraint, ForeignKey, ForeignKeyConstraint, Index, Integer, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.models import Base


class Workflow(Base):
    __tablename__ = "workflows"
    __table_args__ = (
        UniqueConstraint("id", "novel_id", name="ux_workflow_novel"),
        CheckConstraint("revision >= 1", name="ck_workflow_revision"),
        Index("ix_workflow_novel_updated", "novel_id", "updated_at"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    novel_id: Mapped[str] = mapped_column(Text, ForeignKey("novels.id", ondelete="CASCADE"))
    revision: Mapped[int] = mapped_column(Integer)
    definition_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[str] = mapped_column(Text)


class WorkflowRun(Base):
    __tablename__ = "workflow_runs"
    __table_args__ = (
        ForeignKeyConstraint(["workflow_id", "novel_id"], ["workflows.id", "workflows.novel_id"], ondelete="CASCADE"),
        CheckConstraint("status IN ('queued','running','waiting','paused','interrupted','failed','completed','cancelled','rejected')", name="ck_workflow_run_status"),
        Index("ix_workflow_runs_created", "workflow_id", "created_at"),
        Index("ux_workflow_active", "workflow_id", unique=True, sqlite_where=text(
            "status IN ('queued','running','waiting','paused','interrupted')"
        )),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    workflow_id: Mapped[str] = mapped_column(Text)
    novel_id: Mapped[str] = mapped_column(Text)
    workflow_revision: Mapped[int] = mapped_column(Integer)
    definition_json: Mapped[str] = mapped_column(Text)
    grants_json: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    worker_id: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[str] = mapped_column(Text)


class WorkflowTask(Base):
    __tablename__ = "workflow_tasks"
    __table_args__ = (
        CheckConstraint("status IN ('pending','running','waiting','completed','skipped','failed','cancelled','rejected')", name="ck_workflow_task_status"),
        CheckConstraint("attempts >= 0", name="ck_workflow_task_attempts"),
    )

    run_id: Mapped[str] = mapped_column(Text, ForeignKey("workflow_runs.id", ondelete="CASCADE"), primary_key=True)
    node_id: Mapped[str] = mapped_column(Text, primary_key=True)
    position: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer)
    output: Mapped[str] = mapped_column(Text)
    error: Mapped[str] = mapped_column(Text)
    branch: Mapped[str | None] = mapped_column(Text)
    sources_json: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[str] = mapped_column(Text)


class WorkflowLog(Base):
    __tablename__ = "workflow_logs"
    __table_args__ = (
        Index("ix_workflow_logs_run", "run_id", "id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[str] = mapped_column(Text, ForeignKey("workflow_runs.id", ondelete="CASCADE"))
    node_id: Mapped[str | None] = mapped_column(Text)
    message: Mapped[str] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text)
