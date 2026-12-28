"""Directed story plot graph nodes and edges."""
from sqlalchemy import CheckConstraint, ForeignKey, ForeignKeyConstraint, Index, Integer, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.models import Base


class StoryPlotLevels(Base):
    __tablename__ = "story_plot_levels"
    __table_args__ = (
        CheckConstraint("typeof(revision) = 'integer' AND revision >= 1", name="ck_story_plot_levels_revision"),
        CheckConstraint(
            "json_valid(levels_json) AND json_type(levels_json) = 'array' AND json_array_length(levels_json) = 5",
            name="ck_story_plot_levels_array",
        ),
    )

    novel_id: Mapped[str] = mapped_column(Text, ForeignKey("novels.id", ondelete="CASCADE"), primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    levels_json: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)


class StoryPlotNode(Base):
    __tablename__ = "story_plot_nodes"
    __table_args__ = (
        UniqueConstraint("id", "novel_id", name="ux_story_plot_nodes_id_novel"),
        CheckConstraint("length(title) BETWEEN 1 AND 160 AND length(trim(title)) >= 1", name="ck_story_plot_nodes_title"),
        CheckConstraint("kind IN ('开端', '转折', '冲突', '揭示', '高潮', '伏笔', '回收', '结局', '线索', '自定义')", name="ck_story_plot_nodes_kind"),
        CheckConstraint("level IN ('S', 'A', 'B', 'C', 'D')", name="ck_story_plot_nodes_level"),
        CheckConstraint("status IN ('草稿', '计划中', '进行中', '已完成', '搁置')", name="ck_story_plot_nodes_status"),
        CheckConstraint("json_valid(position_json) AND json_type(position_json) = 'object' AND json_type(position_json, '$.x') IN ('integer', 'real') AND json_type(position_json, '$.y') IN ('integer', 'real')", name="ck_story_plot_nodes_position"),
        CheckConstraint("typeof(revision) = 'integer' AND revision >= 1", name="ck_story_plot_nodes_revision"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    novel_id: Mapped[str] = mapped_column(Text, ForeignKey("novels.id", ondelete="CASCADE"), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    author_notes: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    agent_notes: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    plot_logic: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    creative_intent: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    kind: Mapped[str] = mapped_column(Text, nullable=False, default="自定义", server_default="自定义")
    level: Mapped[str] = mapped_column(Text, nullable=False, default="C", server_default="C")
    position_json: Mapped[str] = mapped_column(Text, nullable=False, default="{\"x\":0,\"y\":0}", server_default="{\"x\":0,\"y\":0}")
    status: Mapped[str] = mapped_column(Text, nullable=False, default="草稿", server_default="草稿")
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)


class StoryPlotLine(Base):
    __tablename__ = "story_plot_lines"
    __table_args__ = (
        UniqueConstraint("id", "novel_id", name="ux_story_plot_lines_id_novel"),
        UniqueConstraint("novel_id", "name", name="ux_story_plot_lines_novel_name"),
        CheckConstraint("kind IN ('主线', '人物线', '感情线', '阵营线', '悬疑线', '支线', '隐藏线', '自定义')", name="ck_story_plot_lines_kind"),
        CheckConstraint("length(name) BETWEEN 1 AND 120 AND length(trim(name)) >= 1", name="ck_story_plot_lines_name"),
        CheckConstraint("length(color) = 7 AND color GLOB '#[0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f]'", name="ck_story_plot_lines_color"),
        CheckConstraint("position >= 0", name="ck_story_plot_lines_position"),
        CheckConstraint("typeof(revision) = 'integer' AND revision >= 1", name="ck_story_plot_lines_revision"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    novel_id: Mapped[str] = mapped_column(Text, ForeignKey("novels.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False, default="主线", server_default="主线")
    description: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    color: Mapped[str] = mapped_column(Text, nullable=False, default="#6B9B83", server_default="#6B9B83")
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)


class StoryPlotLineVersion(Base):
    __tablename__ = "story_plot_line_versions"
    __table_args__ = (
        ForeignKeyConstraint(["novel_id"], ["novels.id"], ondelete="CASCADE", name="fk_story_plot_line_versions_novel"),
        CheckConstraint("source IN ('update', 'delete', 'restore')", name="ck_story_plot_line_versions_source"),
        CheckConstraint("typeof(revision) = 'integer' AND revision >= 1", name="ck_story_plot_line_versions_revision"),
        CheckConstraint("json_valid(snapshot_json) AND json_type(snapshot_json) = 'object'", name="ck_story_plot_line_versions_snapshot"),
        Index("ix_story_plot_line_versions_line_revision", "line_id", "revision", unique=True),
        Index("ix_story_plot_line_versions_novel", "novel_id"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    line_id: Mapped[str] = mapped_column(Text, nullable=False)
    novel_id: Mapped[str] = mapped_column(Text, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    snapshot_json: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)


class StoryPlotNodePlotLine(Base):
    __tablename__ = "story_plot_node_lines"
    __table_args__ = (
        ForeignKeyConstraint(
            ["node_id", "novel_id"],
            ["story_plot_nodes.id", "story_plot_nodes.novel_id"],
            ondelete="CASCADE",
            name="fk_story_plot_node_lines_node_novel",
        ),
        ForeignKeyConstraint(
            ["plot_line_id", "novel_id"],
            ["story_plot_lines.id", "story_plot_lines.novel_id"],
            ondelete="CASCADE",
            name="fk_story_plot_node_lines_line_novel",
        ),
        Index("ix_story_plot_node_lines_novel_line", "novel_id", "plot_line_id"),
    )

    node_id: Mapped[str] = mapped_column(Text, primary_key=True)
    plot_line_id: Mapped[str] = mapped_column(Text, primary_key=True)
    novel_id: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)


class StoryPlotEdge(Base):
    __tablename__ = "story_plot_edges"
    __table_args__ = (
        ForeignKeyConstraint(
            ["source", "novel_id"],
            ["story_plot_nodes.id", "story_plot_nodes.novel_id"],
            ondelete="CASCADE",
            name="fk_story_plot_edges_source_novel",
        ),
        ForeignKeyConstraint(
            ["target", "novel_id"],
            ["story_plot_nodes.id", "story_plot_nodes.novel_id"],
            ondelete="CASCADE",
            name="fk_story_plot_edges_target_novel",
        ),
        CheckConstraint("source <> target", name="ck_story_plot_edges_distinct_nodes"),
        CheckConstraint("kind IN ('普通', '条件', '互斥', '平行', '自定义')", name="ck_story_plot_edges_kind"),
        CheckConstraint("condition_json IS NULL OR (json_valid(condition_json) AND json_type(condition_json) = 'object')", name="ck_story_plot_edges_condition_json"),
        CheckConstraint("typeof(revision) = 'integer' AND revision >= 1", name="ck_story_plot_edges_revision"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    novel_id: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    target: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False, default="普通", server_default="普通")
    condition: Mapped[str] = mapped_column(Text, nullable=False, default="")
    condition_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)


class StoryPlotNodeReference(Base):
    __tablename__ = "story_plot_node_references"
    __table_args__ = (
        ForeignKeyConstraint(
            ["node_id", "novel_id"],
            ["story_plot_nodes.id", "story_plot_nodes.novel_id"],
            ondelete="CASCADE",
            name="fk_story_plot_node_references_node_novel",
        ),
        UniqueConstraint(
            "node_id", "novel_id", "target_type", "target_id",
            name="ux_story_plot_node_references_target",
        ),
        CheckConstraint(
            "target_type IN ('entity', 'chapter', 'story_event', 'timeline', 'foreshadowing')",
            name="ck_story_plot_node_references_target_type",
        ),
        CheckConstraint(
            "length(relation) BETWEEN 1 AND 80 AND length(trim(relation)) >= 1",
            name="ck_story_plot_node_references_relation",
        ),
        Index(
            "ix_story_plot_node_references_novel_target",
            "novel_id", "target_type", "target_id",
        ),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    node_id: Mapped[str] = mapped_column(Text, nullable=False)
    novel_id: Mapped[str] = mapped_column(Text, nullable=False)
    target_type: Mapped[str] = mapped_column(Text, nullable=False)
    target_id: Mapped[str] = mapped_column(Text, nullable=False)
    relation: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)


class StoryPlotNodeVersion(Base):
    __tablename__ = "story_plot_node_versions"
    __table_args__ = (
        ForeignKeyConstraint(["novel_id"], ["novels.id"], ondelete="CASCADE", name="fk_story_plot_node_versions_novel"),
        CheckConstraint("source IN ('update', 'delete', 'restore')", name="ck_story_plot_node_versions_source"),
        CheckConstraint("typeof(revision) = 'integer' AND revision >= 1", name="ck_story_plot_node_versions_revision"),
        CheckConstraint("json_valid(snapshot_json) AND json_type(snapshot_json) = 'object'", name="ck_story_plot_node_versions_snapshot"),
        Index("ix_story_plot_node_versions_node_revision", "node_id", "revision", unique=True),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    node_id: Mapped[str] = mapped_column(Text, nullable=False)
    novel_id: Mapped[str] = mapped_column(Text, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    snapshot_json: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)


class StoryPlotEdgeVersion(Base):
    __tablename__ = "story_plot_edge_versions"
    __table_args__ = (
        ForeignKeyConstraint(["novel_id"], ["novels.id"], ondelete="CASCADE", name="fk_story_plot_edge_versions_novel"),
        CheckConstraint("source IN ('update', 'delete', 'restore')", name="ck_story_plot_edge_versions_source"),
        CheckConstraint("typeof(revision) = 'integer' AND revision >= 1", name="ck_story_plot_edge_versions_revision"),
        CheckConstraint("json_valid(snapshot_json) AND json_type(snapshot_json) = 'object'", name="ck_story_plot_edge_versions_snapshot"),
        Index("ix_story_plot_edge_versions_edge_revision", "edge_id", "revision", unique=True),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    edge_id: Mapped[str] = mapped_column(Text, nullable=False)
    novel_id: Mapped[str] = mapped_column(Text, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    snapshot_json: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
