"""Persistent world map documents owned by a single novel."""
from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.models import Base


class WorldMap(Base):
    __tablename__ = "world_maps"
    __table_args__ = (
        UniqueConstraint("novel_id", "name", name="ux_world_maps_novel_name"),
        CheckConstraint("length(name) BETWEEN 1 AND 80 AND length(trim(name)) >= 1", name="ck_world_maps_name"),
        CheckConstraint("typeof(revision) = 'integer' AND revision >= 1", name="ck_world_maps_revision"),
        CheckConstraint(
            "CASE WHEN json_valid(document_json) THEN coalesce("
            "json_type(document_json) = 'object' "
            "AND json_type(document_json, '$.width') = 'integer' "
            "AND json_extract(document_json, '$.width') BETWEEN 100 AND 10000 "
            "AND json_type(document_json, '$.height') = 'integer' "
            "AND json_extract(document_json, '$.height') BETWEEN 100 AND 10000 "
            "AND json_type(document_json, '$.layers') = 'array' "
            "AND json_type(document_json, '$.objects') = 'array' "
            "AND json_type(document_json, '$.background') IN ('null', 'object'), 0) ELSE 0 END",
            name="ck_world_maps_document_json",
        ),
        Index("ix_world_maps_novel_updated", "novel_id", "updated_at"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    novel_id: Mapped[str] = mapped_column(Text, ForeignKey("novels.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(Text)
    document_json: Mapped[str] = mapped_column(Text)
    revision: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    created_at: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[str] = mapped_column(Text)


class WorldMapVersion(Base):
    __tablename__ = "world_map_versions"
    __table_args__ = (
        UniqueConstraint("map_id", "revision", name="ux_world_map_versions_revision"),
        CheckConstraint("typeof(revision) = 'integer' AND revision >= 1", name="ck_world_map_versions_revision"),
        CheckConstraint("source IN ('migration', 'update', 'restore', 'import')", name="ck_world_map_versions_source"),
        CheckConstraint(
            "restored_from_revision IS NULL OR (typeof(restored_from_revision) = 'integer' "
            "AND restored_from_revision BETWEEN 1 AND revision)",
            name="ck_world_map_versions_restored_from",
        ),
        CheckConstraint("json_valid(document_json)", name="ck_world_map_versions_document_json"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    map_id: Mapped[str] = mapped_column(Text, ForeignKey("world_maps.id", ondelete="CASCADE"))
    novel_id: Mapped[str] = mapped_column(Text, ForeignKey("novels.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(Text)
    document_json: Mapped[str] = mapped_column(Text)
    revision: Mapped[int] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(Text)
    restored_from_revision: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[str] = mapped_column(Text)
