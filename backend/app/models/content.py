"""Writing workspace and compatibility mappings."""
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, ForeignKey, Integer, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.models import Base

if TYPE_CHECKING:
    from backend.app.models.system import Run


class ProjectType(Base):
    __tablename__ = "project_types"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text, default="")
    schema_json: Mapped[str] = mapped_column(Text, default="[]")
    revision: Mapped[int] = mapped_column(Integer, default=1)
    archived: Mapped[int] = mapped_column(Integer, default=0)
    builtin: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[str] = mapped_column(Text)

    novels: Mapped[list["Novel"]] = relationship(back_populates="legacy_project_type")


class Novel(Base):
    __tablename__ = "novels"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    title: Mapped[str] = mapped_column(Text)
    subtitle: Mapped[str] = mapped_column(Text, default="")
    description: Mapped[str] = mapped_column(Text, default="")
    genre: Mapped[str] = mapped_column(Text)
    cover: Mapped[str] = mapped_column(Text)
    target: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(Text, default="写作中")
    archived: Mapped[int] = mapped_column(Integer, default=0)
    structure_revision: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[str] = mapped_column(Text)
    project_type_id: Mapped[str | None] = mapped_column(
        Text, ForeignKey("project_types.id")
    )
    custom_fields: Mapped[str] = mapped_column(Text, default="{}")

    legacy_project_type: Mapped[ProjectType | None] = relationship(
        back_populates="novels"
    )
    chapters: Mapped[list["Chapter"]] = relationship(
        back_populates="novel", cascade="all, delete-orphan", passive_deletes=True
    )
    entities: Mapped[list["Entity"]] = relationship(
        back_populates="novel", cascade="all, delete-orphan", passive_deletes=True
    )
    notes: Mapped[list["Note"]] = relationship(back_populates="novel")
    runs: Mapped[list["Run"]] = relationship(
        back_populates="novel", cascade="all, delete-orphan", passive_deletes=True
    )


class Chapter(Base):
    __tablename__ = "chapters"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    novel_id: Mapped[str] = mapped_column(
        Text, ForeignKey("novels.id", ondelete="CASCADE")
    )
    title: Mapped[str] = mapped_column(Text)
    content: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(Text, default="草稿")
    position: Mapped[int] = mapped_column(Integer)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[str] = mapped_column(Text)

    novel: Mapped[Novel] = relationship(back_populates="chapters")
    snapshots: Mapped[list["Snapshot"]] = relationship(
        back_populates="chapter", cascade="all, delete-orphan", passive_deletes=True
    )
    versions: Mapped[list["ChapterVersion"]] = relationship(
        back_populates="chapter", cascade="all, delete-orphan", passive_deletes=True
    )


class Snapshot(Base):
    __tablename__ = "snapshots"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    chapter_id: Mapped[str] = mapped_column(
        Text, ForeignKey("chapters.id", ondelete="CASCADE")
    )
    title: Mapped[str] = mapped_column(Text)
    content: Mapped[str] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text)

    chapter: Mapped[Chapter] = relationship(back_populates="snapshots")


class ChapterVersion(Base):
    __tablename__ = "chapter_versions"
    __table_args__ = (UniqueConstraint("chapter_id", "revision", name="ux_chapter_versions_chapter_revision"),)

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    chapter_id: Mapped[str] = mapped_column(
        Text, ForeignKey("chapters.id", ondelete="CASCADE")
    )
    revision: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(Text)
    content: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, default="草稿")
    source: Mapped[str] = mapped_column(Text, default="legacy")
    summary: Mapped[str] = mapped_column(Text, default="")
    label: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text)

    chapter: Mapped[Chapter] = relationship(back_populates="versions")


class Entity(Base):
    __tablename__ = "entities"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    novel_id: Mapped[str] = mapped_column(
        Text, ForeignKey("novels.id", ondelete="CASCADE")
    )
    name: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(Text)
    content: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, default="待整理")
    tags_json: Mapped[str] = mapped_column(Text, default="[]")
    scope: Mapped[str] = mapped_column(Text, default="")
    relationships_json: Mapped[str] = mapped_column(Text, default="[]")
    notes: Mapped[str] = mapped_column(Text, default="")
    rule_json: Mapped[str | None] = mapped_column(Text)
    character_profile_json: Mapped[str | None] = mapped_column(Text)
    jung_json: Mapped[str | None] = mapped_column(Text)
    bazi_json: Mapped[str | None] = mapped_column(Text)
    ocean_json: Mapped[str | None] = mapped_column(Text)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    rule_revision: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_at: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[str] = mapped_column(Text, default="")

    novel: Mapped[Novel] = relationship(back_populates="entities")
    versions: Mapped[list["EntityVersion"]] = relationship(
        back_populates="entity", cascade="all, delete-orphan", passive_deletes=True
    )


class EntityVersion(Base):
    __tablename__ = "entity_versions"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    entity_id: Mapped[str] = mapped_column(
        Text, ForeignKey("entities.id", ondelete="CASCADE")
    )
    revision: Mapped[int] = mapped_column(Integer)
    snapshot_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text)

    entity: Mapped[Entity] = relationship(back_populates="versions")


class WorldRuleEvidence(Base):
    __tablename__ = "world_rule_evidence"
    __table_args__ = (
        CheckConstraint("typeof(rule_revision) = 'integer' AND rule_revision >= 1", name="ck_world_rule_evidence_rule_revision"),
        CheckConstraint("typeof(chapter_revision) = 'integer' AND chapter_revision >= 1", name="ck_world_rule_evidence_chapter_revision"),
        CheckConstraint("evidence_type IN ('supports', 'contradicts', 'exception')", name="ck_world_rule_evidence_type"),
        CheckConstraint("quote_start >= 0 AND quote_end > quote_start", name="ck_world_rule_evidence_quote_range"),
        CheckConstraint("quote_end - quote_start = length(excerpt)", name="ck_world_rule_evidence_quote_length"),
        CheckConstraint("json_valid(rule_snapshot_json)", name="ck_world_rule_evidence_rule_snapshot_json"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    entity_id: Mapped[str] = mapped_column(Text, ForeignKey("entities.id", ondelete="CASCADE"), nullable=False)
    chapter_id: Mapped[str] = mapped_column(Text, ForeignKey("chapters.id", ondelete="CASCADE"), nullable=False)
    rule_revision: Mapped[int] = mapped_column(Integer)
    chapter_revision: Mapped[int] = mapped_column(Integer)
    excerpt: Mapped[str] = mapped_column(Text)
    quote_start: Mapped[int] = mapped_column(Integer)
    quote_end: Mapped[int] = mapped_column(Integer)
    evidence_type: Mapped[str] = mapped_column(Text)
    note: Mapped[str] = mapped_column(Text, default="")
    rule_snapshot_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text)


class Note(Base):
    __tablename__ = "notes"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    novel_id: Mapped[str | None] = mapped_column(
        Text, ForeignKey("novels.id", ondelete="SET NULL")
    )
    title: Mapped[str] = mapped_column(Text)
    content: Mapped[str] = mapped_column(Text)
    tag: Mapped[str] = mapped_column(Text)
    color: Mapped[str] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text)

    novel: Mapped[Novel | None] = relationship(back_populates="notes")
