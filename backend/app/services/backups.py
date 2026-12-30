"""Project-scoped backups, including retired template metadata for legacy files."""
import hashlib
import hmac
import io
import json
import math
import re
import sqlite3
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import PurePosixPath
from typing import Any, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr, TypeAdapter, ValidationError, field_validator, model_validator

from backend.app.services.audit import record_event
from backend.app.schemas.legacy_project_types import LegacyProjectType
from backend.app.schemas.writing import (
    BaziProfile, CharacterProfile, CharacterStateSuggestionChanges, JungProfile, OceanProfile, WorldMapDocument,
)
from backend.app.schemas.plot import PlotCondition, PlotLevelsRecord, PlotLineSnapshot, PlotNodeNotes
from backend.app.services.backup_agents import (
    AGENT_FIELDS, AGENT_TABLES, BackupAgentPlaceholder, BackupAgentProfile, BackupAgentTeam, BackupWorkflow,
    agent_counts, read_agents, restore_agents, validate_agents,
)
from backend.app.services.backup_blueprints import (
    BackupBlueprint, read_blueprints, restore_blueprints, validate_blueprints,
)
from backend.app.services.backup_branches import (
    BRANCH_TABLES, BackupBranch, BackupBranchVersion, alias_archived_characters, branch_references, check_branch_owners,
    read_branches, remap_branch_references, restore_branches, validate_branches,
)
from backend.app.services.backup_decisions import (
    DECISION_TABLES, BackupDecision, BackupDecisionLink, read_decisions, restore_decisions, validate_decisions,
)
from backend.app.services.backup_research_volumes import (
    RESEARCH_VOLUME_TABLES, BackupResearchCitation, BackupResearchDocument, BackupVolume,
    read_research_volumes, restore_research_volumes, validate_research_volumes,
)
from backend.app.services.legacy_project_types import validate_legacy_custom_fields

BACKUP_FORMAT = "novelos-project-backup"
BACKUP_VERSION = 31
MAX_BACKUP_BYTES = 10 * 1024 * 1024
MAX_ARCHIVE_UNPACKED_BYTES = 50 * 1024 * 1024
MAX_ARCHIVE_FILES = 20_002
MAX_ARCHIVE_COMPRESSION_RATIO = 200
LEGACY_PROJECT_TYPE_SUFFIX = "（恢复副本）"


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class BackupTypeField(StrictModel):
    key: StrictStr = Field(min_length=1, max_length=40, pattern=r"^[a-z][a-z0-9_]*$")
    label: StrictStr = Field(min_length=1, max_length=60)
    type: StrictStr
    required: StrictBool = False
    options: list[StrictStr] = Field(default_factory=list, max_length=30)


class BackupProjectType(StrictModel):
    name: StrictStr = Field(min_length=1, max_length=60)
    description: StrictStr = Field(max_length=500)
    schema_: list[BackupTypeField] = Field(alias="schema", serialization_alias="schema", max_length=40)


class BackupNovel(StrictModel):
    id: StrictStr = Field(min_length=1, max_length=120)
    title: StrictStr = Field(min_length=1, max_length=80)
    subtitle: StrictStr = Field(max_length=200)
    description: StrictStr = Field(max_length=2000)
    genre: StrictStr = Field(min_length=1, max_length=20)
    cover: Literal["moon", "sea", "mountain", "rose"]
    target: StrictInt = Field(ge=100, le=10_000_000)
    status: Literal["写作中", "已完结"]
    archived: StrictBool
    created_at: StrictStr = Field(min_length=1, max_length=64)
    updated_at: StrictStr = Field(min_length=1, max_length=64)
    custom_fields: dict[str, Any] = Field(default_factory=dict, max_length=40)

    @field_validator("title")
    @classmethod
    def validate_title(cls, value):
        if not value.strip():
            raise ValueError("作品名不能为空。")
        return value


class BackupChapter(StrictModel):
    id: StrictStr = Field(min_length=1, max_length=120)
    novel_id: StrictStr = Field(min_length=1, max_length=120)
    title: StrictStr = Field(min_length=1, max_length=120)
    content: StrictStr = Field(max_length=200_000)
    status: Literal["草稿", "写作中", "已完成"]
    position: StrictInt = Field(ge=0, le=100_000)
    revision: StrictInt = Field(ge=1, le=10_000_000)
    created_at: StrictStr = Field(min_length=1, max_length=64)
    updated_at: StrictStr = Field(min_length=1, max_length=64)


class BackupSnapshot(StrictModel):
    id: StrictStr = Field(min_length=1, max_length=120)
    chapter_id: StrictStr = Field(min_length=1, max_length=120)
    title: StrictStr = Field(max_length=120)
    content: StrictStr = Field(max_length=200_000)
    created_at: StrictStr = Field(min_length=1, max_length=64)


class BackupChapterVersion(StrictModel):
    id: StrictStr = Field(min_length=1, max_length=120)
    chapter_id: StrictStr = Field(min_length=1, max_length=120)
    revision: StrictInt = Field(ge=1, le=10_000_000)
    title: StrictStr = Field(min_length=1, max_length=120)
    content: StrictStr = Field(max_length=200_000)
    status: Literal["草稿", "写作中", "已完成"]
    source: StrictStr = Field(min_length=1, max_length=40)
    summary: StrictStr = Field(max_length=500)
    label: StrictStr | None = Field(default=None, max_length=80)
    created_at: StrictStr = Field(min_length=1, max_length=64)


class BackupChapterDeletionArchive(StrictModel):
    id: StrictStr = Field(min_length=1, max_length=120)
    novel_id: StrictStr = Field(min_length=1, max_length=120)
    original_chapter_id: StrictStr = Field(min_length=1, max_length=120)
    chapter_title: StrictStr = Field(min_length=1, max_length=120)
    deleted_at: StrictStr = Field(min_length=1, max_length=64)
    archive: dict[str, Any]


class BackupEntityRelationship(StrictModel):
    target_type: Literal["entity", "chapter"]
    target_id: StrictStr = Field(min_length=1, max_length=120)
    relation: StrictStr = Field(min_length=1, max_length=40)
    evidence: StrictStr = Field(max_length=1000)


class BackupWorldRule(StrictModel):
    conditions: list[StrictStr] = Field(default_factory=list, max_length=50)
    applicability: StrictStr = Field(default="", max_length=2000)
    exceptions: list[StrictStr] = Field(default_factory=list, max_length=50)
    related_rule_ids: list[StrictStr] = Field(default_factory=list, max_length=50)
    first_chapter_id: StrictStr | None = Field(default=None, max_length=120)


class BackupEntity(StrictModel):
    id: StrictStr = Field(min_length=1, max_length=120)
    novel_id: StrictStr = Field(min_length=1, max_length=120)
    name: StrictStr = Field(min_length=1, max_length=80)
    kind: StrictStr = Field(min_length=1, max_length=40)
    content: StrictStr = Field(min_length=1, max_length=20_000)
    created_at: StrictStr = Field(min_length=1, max_length=64)
    status: StrictStr = Field(default="待整理", max_length=20)
    tags: list[StrictStr] = Field(default_factory=list, max_length=50)
    scope: StrictStr = Field(default="", max_length=2000)
    relationships: list[BackupEntityRelationship] = Field(default_factory=list, max_length=100)
    notes: StrictStr = Field(default="", max_length=6000)
    rule: BackupWorldRule | None = None
    character_profile: CharacterProfile | None = None
    jung: JungProfile | None = None
    bazi: BaziProfile | None = None
    ocean: OceanProfile | None = None
    revision: StrictInt = Field(default=1, ge=1, le=10_000_000)
    rule_revision: StrictInt | None = Field(default=None, ge=0, le=10_000_000)
    updated_at: StrictStr | None = Field(default=None, max_length=64)

    @model_validator(mode="after")
    def normalize_rule_revision(self):
        if self.rule_revision is None:
            self.rule_revision = 1 if self.kind == "世界规则" else 0
        return self


class BackupEntityVersion(StrictModel):
    id: StrictStr = Field(min_length=1, max_length=120)
    entity_id: StrictStr = Field(min_length=1, max_length=120)
    revision: StrictInt = Field(ge=1, le=10_000_000)
    snapshot: BackupEntity
    created_at: StrictStr = Field(min_length=1, max_length=64)


class BackupNote(StrictModel):
    id: StrictStr = Field(min_length=1, max_length=120)
    novel_id: StrictStr = Field(min_length=1, max_length=120)
    title: StrictStr = Field(min_length=1, max_length=120)
    content: StrictStr = Field(min_length=1, max_length=20_000)
    tag: StrictStr = Field(max_length=20)
    color: Literal["violet", "sand", "green", "rose"]
    created_at: StrictStr = Field(min_length=1, max_length=64)


class BackupCharacterStateVariable(StrictModel):
    key: StrictStr = Field(min_length=1, max_length=40, pattern=r"^[a-zA-Z][a-zA-Z0-9_-]*$")
    label: StrictStr = Field(min_length=1, max_length=60)
    value_type: Literal["text", "number", "boolean"]
    value: StrictStr = Field(max_length=500)


class BackupCharacterState(StrictModel):
    id: StrictStr = Field(min_length=1, max_length=120)
    character_id: StrictStr = Field(min_length=1, max_length=120)
    location_entity_id: StrictStr | None = Field(default=None, max_length=120)
    story_time: StrictStr = Field(max_length=120)
    trigger_chapter_id: StrictStr | None = Field(default=None, max_length=120)
    faction_entity_id: StrictStr | None = Field(default=None, max_length=120)
    action: StrictStr = Field(max_length=1000)
    goal: StrictStr = Field(max_length=1000)
    mental_state: StrictStr = Field(max_length=2000)
    recent_event_entity_id: StrictStr | None = Field(default=None, max_length=120)
    next_appearance_chapter_id: StrictStr | None = Field(default=None, max_length=120)
    variables: list[BackupCharacterStateVariable] = Field(max_length=100)
    revision: StrictInt = Field(ge=1, le=10_000_000)
    updated_at: StrictStr = Field(min_length=1, max_length=64)


class BackupCharacterKnowledge(StrictModel):
    id: StrictStr = Field(min_length=1, max_length=120)
    character_id: StrictStr = Field(min_length=1, max_length=120)
    title: StrictStr = Field(min_length=1, max_length=160)
    description: StrictStr = Field(max_length=3000)
    awareness: Literal["known", "unknown", "suspected"]
    certainty: StrictInt = Field(ge=0, le=100)
    target_type: Literal["entity", "chapter"] | None = None
    target_id: StrictStr | None = Field(default=None, max_length=120)
    source_chapter_id: StrictStr | None = Field(default=None, max_length=120)
    story_time: StrictStr = Field(max_length=120)
    reason: StrictStr = Field(max_length=1000)
    revision: StrictInt = Field(ge=1, le=10_000_000)
    created_at: StrictStr = Field(min_length=1, max_length=64)
    updated_at: StrictStr = Field(min_length=1, max_length=64)


class BackupCharacterAppearance(StrictModel):
    id: StrictStr = Field(min_length=1, max_length=120)
    character_id: StrictStr = Field(min_length=1, max_length=120)
    chapter_id: StrictStr | None = Field(default=None, max_length=120)
    event_entity_id: StrictStr | None = Field(default=None, max_length=120)
    story_time: StrictStr = Field(max_length=120)
    appearance_type: Literal["actual", "planned"]
    role_in_scene: StrictStr = Field(max_length=300)
    summary: StrictStr = Field(max_length=3000)
    revision: StrictInt = Field(ge=1, le=10_000_000)
    created_at: StrictStr = Field(min_length=1, max_length=64)
    updated_at: StrictStr = Field(min_length=1, max_length=64)


class BackupCharacterRelationship(StrictModel):
    id: StrictStr = Field(min_length=1, max_length=120)
    novel_id: StrictStr = Field(min_length=1, max_length=120)
    left_character_id: StrictStr = Field(min_length=1, max_length=120)
    right_character_id: StrictStr = Field(min_length=1, max_length=120)
    relation_type: StrictStr = Field(min_length=1, max_length=60)
    strength: StrictInt = Field(ge=0, le=100)
    is_public: StrictBool
    left_perception: StrictStr = Field(max_length=1000)
    right_perception: StrictStr = Field(max_length=1000)
    start_story_time: StrictStr = Field(max_length=120)
    end_story_time: StrictStr = Field(max_length=120)
    change_reason: StrictStr = Field(max_length=1500)
    event_entity_id: StrictStr | None = Field(default=None, max_length=120)
    status: Literal["active", "historical"]
    revision: StrictInt = Field(ge=1, le=10_000_000)
    created_at: StrictStr = Field(min_length=1, max_length=64)
    updated_at: StrictStr = Field(min_length=1, max_length=64)


class BackupCharacterDomainVersion(StrictModel):
    id: StrictStr = Field(min_length=1, max_length=120)
    character_id: StrictStr = Field(min_length=1, max_length=120)
    record_type: Literal["state", "knowledge", "appearance", "relationship"]
    record_id: StrictStr = Field(min_length=1, max_length=120)
    revision: StrictInt = Field(ge=1, le=10_000_000)
    snapshot: dict[str, Any]
    reason: StrictStr = Field(max_length=1500)
    created_at: StrictStr = Field(min_length=1, max_length=64)


class BackupCharacterStateSuggestion(StrictModel):
    id: StrictStr = Field(min_length=1, max_length=120)
    character_id: StrictStr = Field(min_length=1, max_length=120)
    base_revision: StrictInt = Field(ge=0, le=10_000_000)
    changes: dict[str, Any]
    reason: StrictStr = Field(min_length=1, max_length=1000)
    evidence: StrictStr = Field(min_length=1, max_length=3000)
    status: Literal["pending", "accepted", "dismissed"]
    applied_revision: StrictInt | None = Field(default=None, ge=1, le=10_000_000)
    created_at: StrictStr = Field(min_length=1, max_length=64)
    updated_at: StrictStr = Field(min_length=1, max_length=64)

    @field_validator("changes")
    @classmethod
    def validate_changes(cls, value):
        return CharacterStateSuggestionChanges.model_validate(value).model_dump(
            mode="json", exclude_unset=True
        )


class BackupWorldMap(StrictModel):
    id: StrictStr = Field(min_length=1, max_length=120)
    novel_id: StrictStr = Field(min_length=1, max_length=120)
    name: StrictStr = Field(min_length=1, max_length=80)
    document: WorldMapDocument
    revision: StrictInt = Field(ge=1, le=10_000_000)
    created_at: StrictStr = Field(min_length=1, max_length=64)
    updated_at: StrictStr = Field(min_length=1, max_length=64)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value):
        if not value.strip() or any(not character.isprintable() for character in value):
            raise ValueError("地图名称不能为空或包含控制字符。")
        return value.strip()


class BackupWorldMapVersion(StrictModel):
    id: StrictStr = Field(min_length=1, max_length=120)
    map_id: StrictStr = Field(min_length=1, max_length=120)
    novel_id: StrictStr = Field(min_length=1, max_length=120)
    name: StrictStr = Field(min_length=1, max_length=80)
    document: WorldMapDocument
    revision: StrictInt = Field(ge=1, le=10_000_000)
    source: Literal["migration", "update", "restore", "import"]
    restored_from_revision: StrictInt | None = Field(default=None, ge=1, le=10_000_000)
    created_at: StrictStr = Field(min_length=1, max_length=64)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value):
        if not value.strip() or any(not character.isprintable() for character in value):
            raise ValueError("地图历史名称不能为空或包含控制字符。")
        return value.strip()


class BackupStoryEvent(StrictModel):
    id: StrictStr = Field(min_length=1, max_length=120)
    novel_id: StrictStr = Field(min_length=1, max_length=120)
    title: StrictStr = Field(min_length=1, max_length=160)
    description: StrictStr = Field(max_length=12000)
    world_time: StrictStr = Field(default="", max_length=200)
    narrative_time: StrictStr = Field(default="", max_length=200)
    author_time: StrictStr = Field(default="", max_length=200)
    narrative_mode: Literal["linear", "flashback", "foreshadow", "jump", "parallel"] = "linear"
    world_time_order: StrictInt | None = Field(default=None, ge=-10_000_000, le=10_000_000)
    narrative_order: StrictInt | None = Field(default=None, ge=0, le=10_000_000)
    revision: StrictInt = Field(ge=1, le=10_000_000)
    created_at: StrictStr = Field(min_length=1, max_length=64)
    updated_at: StrictStr = Field(min_length=1, max_length=64)


class BackupStoryEventReference(StrictModel):
    event_id: StrictStr = Field(min_length=1, max_length=120)
    novel_id: StrictStr = Field(min_length=1, max_length=120)
    target_type: Literal["entity", "chapter"]
    target_id: StrictStr = Field(min_length=1, max_length=120)
    relation: StrictStr = Field(min_length=1, max_length=80)
    evidence: StrictStr = Field(max_length=2000)


class BackupStoryTimeline(StrictModel):
    id: StrictStr = Field(min_length=1, max_length=120)
    novel_id: StrictStr = Field(min_length=1, max_length=120)
    name: StrictStr = Field(min_length=1, max_length=120)
    kind: Literal["global", "character", "location", "plotline", "event", "parallel"]
    scope_id: StrictStr | None = Field(default=None, max_length=120)
    description: StrictStr = Field(max_length=4000)
    revision: StrictInt = Field(ge=1, le=10_000_000)
    created_at: StrictStr = Field(min_length=1, max_length=64)
    updated_at: StrictStr = Field(min_length=1, max_length=64)


class BackupStoryTimelineEvent(StrictModel):
    timeline_id: StrictStr = Field(min_length=1, max_length=120)
    novel_id: StrictStr = Field(min_length=1, max_length=120)
    event_id: StrictStr = Field(min_length=1, max_length=120)
    position: StrictInt = Field(ge=0, le=9_999)


class BackupPlotNode(PlotNodeNotes, StrictModel):
    id: StrictStr = Field(min_length=1, max_length=120)
    novel_id: StrictStr = Field(min_length=1, max_length=120)
    title: StrictStr = Field(min_length=1, max_length=160)
    summary: StrictStr = Field(max_length=12000)
    kind: Literal["开端", "转折", "冲突", "揭示", "高潮", "伏笔", "回收", "结局", "线索", "自定义"]
    level: Literal["S", "A", "B", "C", "D"]
    position_json: StrictStr = Field(min_length=1, max_length=200)
    status: Literal["草稿", "计划中", "进行中", "已完成", "搁置"]
    revision: StrictInt = Field(ge=1, le=10_000_000)
    created_at: StrictStr = Field(min_length=1, max_length=64)
    updated_at: StrictStr = Field(min_length=1, max_length=64)


class BackupPlotLine(StrictModel):
    id: StrictStr = Field(min_length=1, max_length=120)
    novel_id: StrictStr = Field(min_length=1, max_length=120)
    name: StrictStr = Field(min_length=1, max_length=120)
    kind: Literal["主线", "人物线", "感情线", "阵营线", "悬疑线", "支线", "隐藏线", "自定义"]
    description: StrictStr = Field(max_length=4000)
    color: StrictStr = Field(pattern=r"^#[0-9A-Fa-f]{6}$")
    position: StrictInt = Field(ge=0, le=100000)
    revision: StrictInt = Field(ge=1, le=10_000_000)
    created_at: StrictStr = Field(min_length=1, max_length=64)
    updated_at: StrictStr = Field(min_length=1, max_length=64)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value):
        if not value.strip():
            raise ValueError("plot line name cannot be empty")
        return value


class BackupPlotNodeLine(StrictModel):
    node_id: StrictStr = Field(min_length=1, max_length=120)
    plot_line_id: StrictStr = Field(min_length=1, max_length=120)
    novel_id: StrictStr = Field(min_length=1, max_length=120)
    created_at: StrictStr = Field(min_length=1, max_length=64)


class BackupPlotNodeReference(StrictModel):
    id: StrictStr = Field(min_length=1, max_length=120)
    node_id: StrictStr = Field(min_length=1, max_length=120)
    novel_id: StrictStr = Field(min_length=1, max_length=120)
    target_type: Literal["entity", "chapter", "story_event", "timeline", "foreshadowing"]
    target_id: StrictStr = Field(min_length=1, max_length=120)
    relation: StrictStr = Field(min_length=1, max_length=80)
    evidence: StrictStr = Field(max_length=2000)
    created_at: StrictStr = Field(min_length=1, max_length=64)
    updated_at: StrictStr = Field(min_length=1, max_length=64)


class BackupPlotNodeHistoryReference(StrictModel):
    target_type: Literal["entity", "chapter", "story_event", "timeline", "foreshadowing"]
    target_id: StrictStr = Field(min_length=1, max_length=120)
    relation: StrictStr = Field(min_length=1, max_length=80)
    evidence: StrictStr = Field(max_length=2000)


class BackupPlotNodeSnapshot(PlotNodeNotes, StrictModel):
    id: StrictStr = Field(min_length=1, max_length=120)
    novel_id: StrictStr = Field(min_length=1, max_length=120)
    title: StrictStr = Field(min_length=1, max_length=160)
    summary: StrictStr = Field(max_length=12000)
    kind: Literal["开端", "转折", "冲突", "揭示", "高潮", "伏笔", "回收", "结局", "线索", "自定义"]
    level: Literal["S", "A", "B", "C", "D"]
    position: dict[StrictStr, StrictInt | float]
    status: Literal["草稿", "计划中", "进行中", "已完成", "搁置"]
    revision: StrictInt = Field(ge=1, le=10_000_000)
    created_at: StrictStr = Field(min_length=1, max_length=64)
    references: list[BackupPlotNodeHistoryReference] = Field(default_factory=list, max_length=500)
    plot_line_ids: list[StrictStr] = Field(default_factory=list, max_length=100)

    @field_validator("position", mode="before")
    @classmethod
    def validate_position(cls, position):
        if not isinstance(position, dict) or set(position) != {"x", "y"} or any(
            isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(value) or not -1_000_000 <= value <= 1_000_000
            for value in position.values()
        ):
            raise ValueError("plot node history position is invalid")
        return position


class BackupPlotNodeVersion(StrictModel):
    id: StrictStr = Field(min_length=1, max_length=120)
    node_id: StrictStr = Field(min_length=1, max_length=120)
    novel_id: StrictStr = Field(min_length=1, max_length=120)
    revision: StrictInt = Field(ge=1, le=10_000_000)
    snapshot_json: StrictStr = Field(min_length=2, max_length=200_000)
    source: Literal["update", "delete", "restore"]
    created_at: StrictStr = Field(min_length=1, max_length=64)


class BackupPlotLineVersion(StrictModel):
    id: StrictStr = Field(min_length=1, max_length=120)
    line_id: StrictStr = Field(min_length=1, max_length=120)
    novel_id: StrictStr = Field(min_length=1, max_length=120)
    revision: StrictInt = Field(ge=1, le=2**53 - 1)
    snapshot_json: StrictStr = Field(min_length=2, max_length=100_000)
    source: Literal["update", "delete", "restore"]
    created_at: StrictStr = Field(min_length=1, max_length=64)


class BackupPlotEdgeSnapshot(StrictModel):
    id: StrictStr = Field(min_length=1, max_length=120)
    novel_id: StrictStr = Field(min_length=1, max_length=120)
    source: StrictStr = Field(min_length=1, max_length=120)
    target: StrictStr = Field(min_length=1, max_length=120)
    kind: Literal["普通", "条件", "互斥", "平行", "自定义"]
    condition: StrictStr = Field(max_length=4000)
    condition_expression: PlotCondition | None = None
    revision: StrictInt = Field(ge=1, le=10_000_000)
    created_at: StrictStr = Field(min_length=1, max_length=64)


class BackupPlotEdgeVersion(StrictModel):
    id: StrictStr = Field(min_length=1, max_length=120)
    edge_id: StrictStr = Field(min_length=1, max_length=120)
    novel_id: StrictStr = Field(min_length=1, max_length=120)
    revision: StrictInt = Field(ge=1, le=10_000_000)
    snapshot_json: StrictStr = Field(min_length=2, max_length=100_000)
    source: Literal["update", "delete", "restore"]
    created_at: StrictStr = Field(min_length=1, max_length=64)


class BackupPlotEdge(StrictModel):
    id: StrictStr = Field(min_length=1, max_length=120)
    novel_id: StrictStr = Field(min_length=1, max_length=120)
    source: StrictStr = Field(min_length=1, max_length=120)
    target: StrictStr = Field(min_length=1, max_length=120)
    kind: Literal["普通", "条件", "互斥", "平行", "自定义"]
    condition: StrictStr = Field(max_length=4000)
    condition_json: StrictStr | None = Field(default=None, max_length=12000)
    revision: StrictInt = Field(ge=1, le=10_000_000)
    created_at: StrictStr = Field(min_length=1, max_length=64)
    updated_at: StrictStr = Field(min_length=1, max_length=64)


class BackupForeshadowing(StrictModel):
    id: StrictStr = Field(min_length=1, max_length=120)
    novel_id: StrictStr = Field(min_length=1, max_length=120)
    title: StrictStr = Field(min_length=1, max_length=160)
    description: StrictStr = Field(max_length=12000)
    setup_chapter_id: StrictStr | None = Field(default=None, max_length=120)
    setup_paragraph: StrictInt | None = Field(default=None, ge=1, le=200000)
    surface_meaning: StrictStr = Field(max_length=4000)
    true_meaning: StrictStr = Field(max_length=4000)
    planned_resolution_chapter_id: StrictStr | None = Field(default=None, max_length=120)
    actual_resolution_chapter_id: StrictStr | None = Field(default=None, max_length=120)
    status: Literal["open", "partial", "resolved", "abandoned"]
    importance: StrictInt = Field(ge=1, le=5)
    notes: StrictStr = Field(max_length=6000)
    revision: StrictInt = Field(ge=1, le=10_000_000)
    created_at: StrictStr = Field(min_length=1, max_length=64)
    updated_at: StrictStr = Field(min_length=1, max_length=64)


class BackupForeshadowingLink(StrictModel):
    foreshadowing_id: StrictStr = Field(min_length=1, max_length=120)
    novel_id: StrictStr = Field(min_length=1, max_length=120)
    target_type: Literal["entity", "story_event", "timeline", "plot_node", "plot_line"]
    target_id: StrictStr = Field(min_length=1, max_length=120)
    relation: StrictStr = Field(min_length=1, max_length=80)


class BackupWorldRuleSnapshot(StrictModel):
    kind: Literal["世界规则"] = "世界规则"
    name: StrictStr = Field(min_length=1, max_length=80)
    content: StrictStr = Field(min_length=1, max_length=20_000)
    scope: StrictStr = Field(default="", max_length=2000)
    rule: BackupWorldRule


class BackupWorldRuleEvidence(StrictModel):
    id: StrictStr = Field(min_length=1, max_length=120)
    entity_id: StrictStr = Field(min_length=1, max_length=120)
    chapter_id: StrictStr = Field(min_length=1, max_length=120)
    rule_revision: StrictInt = Field(ge=1, le=10_000_000)
    chapter_revision: StrictInt = Field(ge=1, le=10_000_000)
    excerpt: StrictStr = Field(min_length=1, max_length=3000)
    quote_start: StrictInt = Field(ge=0, le=200_000)
    quote_end: StrictInt = Field(ge=1, le=200_000)
    evidence_type: Literal["supports", "contradicts", "exception"]
    note: StrictStr = Field(max_length=1000)
    rule_snapshot: BackupWorldRuleSnapshot
    created_at: StrictStr = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def validate_quote_range(self):
        if not self.excerpt.strip() or self.quote_end - self.quote_start != len(self.excerpt):
            raise ValueError("invalid world rule evidence quote range")
        return self


class BackupPlotLevels(PlotLevelsRecord):
    revision: int = Field(ge=1, le=2**53 - 1)
    updated_at: str = Field(min_length=1, max_length=64, pattern=r"\S")

    @field_validator("updated_at")
    @classmethod
    def validate_stamp(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("invalid plot level timestamp")
        return value


class BackupPackage(StrictModel):
    format: Literal["novelos-project-backup"]
    version: StrictInt = Field(ge=1, le=BACKUP_VERSION)
    exported_at: StrictStr = Field(min_length=1, max_length=64)
    project_type: BackupProjectType | None = None
    novel: BackupNovel
    chapters: list[BackupChapter] = Field(max_length=10_000)
    snapshots: list[BackupSnapshot] = Field(max_length=100_000)
    chapter_versions: list[BackupChapterVersion] = Field(default_factory=list, max_length=100_000)
    chapter_archives: list[BackupChapterDeletionArchive] = Field(default_factory=list, max_length=10_000)
    entities: list[BackupEntity] = Field(max_length=10_000)
    entity_versions: list[BackupEntityVersion] = Field(default_factory=list, max_length=100_000)
    notes: list[BackupNote] = Field(max_length=10_000)
    character_states: list[BackupCharacterState] = Field(default_factory=list, max_length=10_000)
    character_knowledge: list[BackupCharacterKnowledge] = Field(default_factory=list, max_length=100_000)
    character_appearances: list[BackupCharacterAppearance] = Field(default_factory=list, max_length=100_000)
    character_relationships: list[BackupCharacterRelationship] = Field(default_factory=list, max_length=100_000)
    character_domain_versions: list[BackupCharacterDomainVersion] = Field(default_factory=list, max_length=500_000)
    character_state_suggestions: list[BackupCharacterStateSuggestion] = Field(default_factory=list, max_length=100_000)
    world_maps: list[BackupWorldMap] = Field(default_factory=list, max_length=1000)
    world_map_versions: list[BackupWorldMapVersion] = Field(default_factory=list, max_length=100_000)
    world_rule_evidence: list[BackupWorldRuleEvidence] = Field(default_factory=list, max_length=100_000)
    story_events: list[BackupStoryEvent] = Field(default_factory=list, max_length=100_000)
    story_event_references: list[BackupStoryEventReference] = Field(default_factory=list, max_length=500_000)
    story_timelines: list[BackupStoryTimeline] = Field(default_factory=list, max_length=10_000)
    story_timeline_events: list[BackupStoryTimelineEvent] = Field(default_factory=list, max_length=500_000)
    plot_nodes: list[BackupPlotNode] = Field(default_factory=list, max_length=100_000)
    plot_lines: list[BackupPlotLine] = Field(default_factory=list, max_length=10_000)
    plot_node_lines: list[BackupPlotNodeLine] = Field(default_factory=list, max_length=500_000)
    plot_node_references: list[BackupPlotNodeReference] = Field(default_factory=list, max_length=500_000)
    plot_edges: list[BackupPlotEdge] = Field(default_factory=list, max_length=200_000)
    plot_node_versions: list[BackupPlotNodeVersion] = Field(default_factory=list, max_length=500_000)
    plot_edge_versions: list[BackupPlotEdgeVersion] = Field(default_factory=list, max_length=500_000)
    plot_line_versions: list[BackupPlotLineVersion] = Field(default_factory=list, max_length=100_000)
    foreshadowings: list[BackupForeshadowing] = Field(default_factory=list, max_length=100_000)
    foreshadowing_links: list[BackupForeshadowingLink] = Field(default_factory=list, max_length=500_000)
    volumes: list[BackupVolume] = Field(default_factory=list, max_length=500)
    research_documents: list[BackupResearchDocument] = Field(default_factory=list, max_length=100_000)
    research_citations: list[BackupResearchCitation] = Field(default_factory=list, max_length=500_000)
    story_branches: list[BackupBranch] = Field(default_factory=list, max_length=10_000)
    story_branch_versions: list[BackupBranchVersion] = Field(default_factory=list, max_length=500_000)
    decision_records: list[BackupDecision] = Field(default_factory=list, max_length=100_000)
    decision_links: list[BackupDecisionLink] = Field(default_factory=list, max_length=500_000)
    plot_levels: BackupPlotLevels | None = None
    blueprints: list[BackupBlueprint] = Field(default_factory=list, max_length=10_000)
    agent_profiles: list[BackupAgentProfile] = Field(default_factory=list, max_length=10_000)
    agent_placeholders: list[BackupAgentPlaceholder] = Field(default_factory=list, max_length=10_000)
    agent_teams: list[BackupAgentTeam] = Field(default_factory=list, max_length=10_000)
    workflows: list[BackupWorkflow] = Field(default_factory=list, max_length=10_000)

    @model_validator(mode="after")
    def validate_version_fields(self):
        fields = {"volumes", "research_documents", "research_citations"}
        if self.version >= 22:
            if not fields.issubset(self.model_fields_set):
                raise ValueError("incomplete volume and research backup")
        elif self.volumes or self.research_documents or self.research_citations:
            raise ValueError("volume or research data exceeds declared version")
        if self.version >= 23:
            if not set(BRANCH_TABLES).issubset(self.model_fields_set):
                raise ValueError("incomplete branch backup")
        elif self.story_branches or self.story_branch_versions:
            raise ValueError("branch data exceeds declared version")
        if self.version >= 24:
            if not set(DECISION_TABLES).issubset(self.model_fields_set):
                raise ValueError("incomplete decision backup")
        elif self.decision_records or self.decision_links:
            raise ValueError("decisions exceed declared version")
        if self.version >= 25 and "plot_levels" not in self.model_fields_set:
            raise ValueError("missing plot level configuration")
        if self.plot_levels and (self.version < 25 or self.plot_levels.novel_id != self.novel.id):
            raise ValueError("invalid plot level version or ownership")
        if self.version >= 27 and "blueprints" not in self.model_fields_set:
            raise ValueError("missing blueprint data")
        if self.version < 27 and self.blueprints:
            raise ValueError("blueprints exceed declared version")
        if self.version >= 29 and "plot_line_versions" not in self.model_fields_set:
            raise ValueError("missing plot line history")
        if self.version < 29 and self.plot_line_versions:
            raise ValueError("plot line history exceeds declared version")
        if self.version >= 31:
            if not AGENT_FIELDS.issubset(self.model_fields_set):
                raise ValueError("incomplete agent backup")
        elif self.agent_profiles or self.agent_placeholders or self.agent_teams or self.workflows:
            raise ValueError("agent data exceeds declared version")
        for node in self.plot_nodes:
            node.validate_stored_notes(required=self.version >= 26, legacy=self.version < 26)
        return self


def _table_exists(connection, table_name):
    return connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table_name,)
    ).fetchone() is not None


def _columns(connection, table_name):
    return {row["name"] for row in connection.execute(f'PRAGMA table_info("{table_name}")')}


def _audit(connection, action, target_id, details):
    if _table_exists(connection, "audit_events"):
        record_event(connection, action, "novel", target_id, details)


def _json_object(value, message):
    try:
        parsed = json.loads(value or "{}") if isinstance(value, str) else value
    except (TypeError, ValueError) as error:
        raise HTTPException(409, message) from error
    if not isinstance(parsed, dict):
        raise HTTPException(409, message)
    return parsed


def _json_array(value, message):
    try:
        parsed = json.loads(value or "[]") if isinstance(value, str) else value
    except (TypeError, ValueError) as error:
        raise HTTPException(409, message) from error
    if not isinstance(parsed, list):
        raise HTTPException(409, message)
    return parsed


def build_backup(connection, novel_id, *, include_agents=True):
    """Export only restorable projects; cross-novel relations return 409.

    Relation fields may target this novel or an entity owned by it. Backups do not
    include other novels, so external targets cannot be preserved or restored.
    """
    if not _table_exists(connection, "novels"):
        raise HTTPException(503, "作品数据库尚未初始化。")
    novel_row = connection.execute("SELECT * FROM novels WHERE id=?", (novel_id,)).fetchone()
    if novel_row is None:
        raise HTTPException(404, "作品不存在，或已被删除。")
    novel = dict(novel_row)
    type_columns = _columns(connection, "novels")
    package_novel = {
        key: novel[key]
        for key in (
            "id", "title", "subtitle", "description", "genre", "cover", "target",
            "status", "archived", "created_at", "updated_at",
        )
        if key in novel
    }
    for key, default in (("subtitle", ""), ("status", "写作中"), ("archived", 0)):
        package_novel.setdefault(key, default)
    package_novel["archived"] = bool(package_novel["archived"])
    project_type = None
    if "custom_fields" in type_columns:
        package_novel["custom_fields"] = _json_object(
            novel.get("custom_fields"), "作品自定义字段数据损坏，无法备份。"
        )
    else:
        package_novel["custom_fields"] = {}
    if novel.get("project_type_id"):
        if not _table_exists(connection, "project_types"):
            raise HTTPException(503, "作品模板迁移尚未完成，暂时无法备份。")
        type_row = connection.execute(
            "SELECT name,description,schema_json FROM project_types WHERE id=?",
            (novel["project_type_id"],),
        ).fetchone()
        if type_row is None:
            raise HTTPException(409, "作品关联的自定义类型不存在，无法备份。")
        try:
            schema = json.loads(type_row["schema_json"])
            project_type = LegacyProjectType.model_validate(
                {"name": type_row["name"], "description": type_row["description"], "fields": schema}
            )
        except (TypeError, ValueError, ValidationError) as error:
            raise HTTPException(409, "作品模板结构损坏，无法备份。") from error
    if not _table_exists(connection, "chapters") or not _table_exists(connection, "snapshots") or not _table_exists(connection, "entities") or not _table_exists(connection, "notes"):
        raise HTTPException(503, "作品数据迁移尚未完成，暂时无法备份。")
    if not _table_exists(connection, "chapter_deletion_archives"):
        raise HTTPException(503, "章节归档迁移尚未完成，暂时无法备份。")
    character_tables = {
        "character_states", "character_knowledge", "character_appearances",
        "character_relationships", "character_domain_versions",
        "character_state_suggestions",
    }
    if any(not _table_exists(connection, table) for table in character_tables):
        raise HTTPException(503, "人物领域迁移尚未完成，暂时无法完整备份。")
    if not _table_exists(connection, "world_maps"):
        raise HTTPException(503, "世界地图迁移尚未完成，暂时无法完整备份。")
    if not _table_exists(connection, "world_map_versions"):
        raise HTTPException(503, "世界地图历史迁移尚未完成，暂时无法完整备份。")
    story_tables = {
        "story_events", "story_event_references", "story_timelines",
        "story_timeline_events",
    }
    if any(not _table_exists(connection, table) for table in story_tables):
        raise HTTPException(503, "故事时间线迁移尚未完成，暂时无法完整备份。")
    plot_tables = {
        "story_plot_nodes", "story_plot_edges", "story_plot_node_references",
        "story_plot_lines", "story_plot_node_lines",
        "story_plot_node_versions", "story_plot_edge_versions", "story_plot_line_versions",
    }
    if any(not _table_exists(connection, table) for table in plot_tables):
        raise HTTPException(503, "剧情图迁移尚未完成，暂时无法完整备份。")
    if not PlotNodeNotes.model_fields.keys() <= _columns(connection, "story_plot_nodes"):
        raise HTTPException(503, "剧情节点备注迁移尚未完成，暂时无法完整备份。")
    if any(not _table_exists(connection, table) for table in RESEARCH_VOLUME_TABLES):
        raise HTTPException(503, "分卷或研究资料迁移尚未完成，暂时无法完整备份。")
    if any(not _table_exists(connection, table) for table in BRANCH_TABLES):
        raise HTTPException(503, "实验分支迁移尚未完成，暂时无法完整备份。")
    if any(not _table_exists(connection, table) for table in DECISION_TABLES):
        raise HTTPException(503, "创作决策迁移尚未完成，暂时无法完整备份。")
    if not _table_exists(connection, "story_plot_levels"):
        raise HTTPException(503, "剧情等级迁移尚未完成，暂时无法完整备份。")
    if not _table_exists(connection, "book_blueprints"):
        raise HTTPException(503, "整书蓝图迁移尚未完成，暂时无法完整备份。")
    if any(not _table_exists(connection, table) for table in AGENT_TABLES):
        raise HTTPException(503, "Agent 或工作流迁移尚未完成，暂时无法完整备份。")
    plot_levels = None
    config = connection.execute(
        "SELECT novel_id,revision,levels_json,updated_at FROM story_plot_levels WHERE novel_id=?", (novel_id,),
    ).fetchone()
    if config is not None:
        plot_levels = dict(config)
        try:
            plot_levels["levels"] = json.loads(plot_levels.pop("levels_json"), object_pairs_hook=_unique_json_object)
        except (ValueError, TypeError, RecursionError) as error:
            raise HTTPException(409, "剧情等级配置损坏，无法创建完整备份。") from error
    chapters = [dict(row) for row in connection.execute(
        "SELECT id,novel_id,title,content,status,position,revision,created_at,updated_at FROM chapters WHERE novel_id=? ORDER BY position,id",
        (novel_id,),
    )]
    snapshots = [dict(row) for row in connection.execute(
        "SELECT s.id,s.chapter_id,s.title,s.content,s.created_at FROM snapshots s JOIN chapters c ON c.id=s.chapter_id WHERE c.novel_id=? ORDER BY s.created_at,s.id",
        (novel_id,),
    )]
    chapter_versions = []
    if _table_exists(connection, "chapter_versions"):
        chapter_versions = [dict(row) for row in connection.execute(
            "SELECT v.id,v.chapter_id,v.revision,v.title,v.content,v.status,v.source,v.summary,v.label,v.created_at "
            "FROM chapter_versions v JOIN chapters c ON c.id=v.chapter_id "
            "WHERE c.novel_id=? ORDER BY v.chapter_id,v.revision",
            (novel_id,),
        )]
    chapter_archives = []
    for row in connection.execute(
        "SELECT id,novel_id,original_chapter_id,chapter_title,deleted_at,archive_json "
        "FROM chapter_deletion_archives WHERE novel_id=? ORDER BY deleted_at,id",
        (novel_id,),
    ):
        try:
            archived_content = json.loads(row["archive_json"])
        except (TypeError, ValueError) as error:
            raise HTTPException(409, "章节归档数据损坏，无法备份。") from error
        if not isinstance(archived_content, dict):
            raise HTTPException(409, "章节归档数据损坏，无法备份。")
        chapter_archives.append({
            "id": row["id"], "novel_id": row["novel_id"],
            "original_chapter_id": row["original_chapter_id"],
            "chapter_title": row["chapter_title"], "deleted_at": row["deleted_at"],
            "archive": archived_content,
        })
    entity_columns = _columns(connection, "entities")
    entity_select = [
        column for column in (
            "id", "novel_id", "name", "kind", "content", "created_at", "status",
            "tags_json", "scope", "relationships_json", "notes", "rule_json", "character_profile_json",
            "jung_json", "bazi_json", "ocean_json", "revision", "rule_revision", "updated_at",
        ) if column in entity_columns
    ]
    entities = []
    for row in connection.execute(
        f"SELECT {','.join(entity_select)} FROM entities WHERE novel_id=? ORDER BY created_at,id",
        (novel_id,),
    ):
        entity = dict(row)
        for source, target, fallback in (
            ("tags_json", "tags", []),
            ("relationships_json", "relationships", []),
            ("rule_json", "rule", None),
            ("character_profile_json", "character_profile", None),
            ("jung_json", "jung", None),
            ("bazi_json", "bazi", None),
            ("ocean_json", "ocean", None),
        ):
            raw = entity.pop(source, None)
            try:
                entity[target] = json.loads(raw) if raw else fallback
            except (TypeError, ValueError) as error:
                raise HTTPException(409, "世界设定结构数据损坏，无法备份。") from error
        entities.append(entity)
    entity_versions = []
    if _table_exists(connection, "entity_versions"):
        for row in connection.execute(
            "SELECT v.id,v.entity_id,v.revision,v.snapshot_json,v.created_at "
            "FROM entity_versions v JOIN entities e ON e.id=v.entity_id "
            "WHERE e.novel_id=? ORDER BY v.entity_id,v.revision",
            (novel_id,),
        ):
            try:
                snapshot = json.loads(row["snapshot_json"])
            except (TypeError, ValueError) as error:
                raise HTTPException(409, "世界设定版本数据损坏，无法备份。") from error
            if not isinstance(snapshot, dict):
                raise HTTPException(409, "世界设定版本数据损坏，无法备份。")
            entity_versions.append({
                "id": row["id"],
                "entity_id": row["entity_id"],
                "revision": row["revision"],
                "snapshot": snapshot,
                "created_at": row["created_at"],
            })
    if project_type is not None:
        entity_ids = {entity["id"] for entity in entities}
        for field in project_type.fields:
            if field.type != "relation":
                continue
            relation = package_novel["custom_fields"].get(field.key)
            if relation is None or relation == "":
                continue
            if not isinstance(relation, str) or (relation != novel_id and relation not in entity_ids):
                raise HTTPException(409, "包含跨作品关联，无法创建可完整恢复的备份。")
    notes = [dict(row) for row in connection.execute(
        "SELECT id,novel_id,title,content,tag,color,created_at FROM notes WHERE novel_id=? ORDER BY created_at,id",
        (novel_id,),
    )]
    character_states = []
    for row in connection.execute(
        "SELECT s.id,s.character_id,s.location_entity_id,s.story_time,s.trigger_chapter_id,s.faction_entity_id,s.action,s.goal,s.mental_state,"
        "s.recent_event_entity_id,s.next_appearance_chapter_id,s.variables_json,s.revision,s.updated_at "
        "FROM character_states s JOIN entities e ON e.id=s.character_id WHERE e.novel_id=? ORDER BY s.character_id",
        (novel_id,),
    ):
        item = dict(row)
        try:
            item["variables"] = json.loads(item.pop("variables_json") or "[]")
        except (TypeError, ValueError) as error:
            raise HTTPException(409, "人物状态变量数据损坏，无法备份。") from error
        character_states.append(item)
    character_knowledge = [dict(row) for row in connection.execute(
        "SELECT k.id,k.character_id,k.title,k.description,k.awareness,k.certainty,k.target_type,k.target_id,"
        "k.source_chapter_id,k.story_time,k.reason,k.revision,k.created_at,k.updated_at "
        "FROM character_knowledge k JOIN entities e ON e.id=k.character_id WHERE e.novel_id=? ORDER BY k.character_id,k.created_at,k.id",
        (novel_id,),
    )]
    character_appearances = [dict(row) for row in connection.execute(
        "SELECT a.id,a.character_id,a.chapter_id,a.event_entity_id,a.story_time,a.appearance_type,a.role_in_scene,"
        "a.summary,a.revision,a.created_at,a.updated_at "
        "FROM character_appearances a JOIN entities e ON e.id=a.character_id WHERE e.novel_id=? ORDER BY a.character_id,a.story_time,a.id",
        (novel_id,),
    )]
    character_relationships = [dict(row) for row in connection.execute(
        "SELECT id,novel_id,left_character_id,right_character_id,relation_type,strength,is_public,left_perception,"
        "right_perception,start_story_time,end_story_time,change_reason,event_entity_id,status,revision,created_at,updated_at "
        "FROM character_relationships WHERE novel_id=? ORDER BY created_at,id",
        (novel_id,),
    )]
    for relationship in character_relationships:
        relationship["is_public"] = bool(relationship["is_public"])
    character_domain_versions = []
    for row in connection.execute(
        "SELECT v.id,v.character_id,v.record_type,v.record_id,v.revision,v.snapshot_json,v.reason,v.created_at "
        "FROM character_domain_versions v JOIN entities e ON e.id=v.character_id WHERE e.novel_id=? ORDER BY v.character_id,v.record_type,v.record_id,v.revision",
        (novel_id,),
    ):
        try:
            snapshot = json.loads(row["snapshot_json"])
        except (TypeError, ValueError) as error:
            raise HTTPException(409, "人物领域历史版本数据损坏，无法备份。") from error
        if not isinstance(snapshot, dict):
            raise HTTPException(409, "人物领域历史版本数据损坏，无法备份。")
        character_domain_versions.append({
            "id": row["id"], "character_id": row["character_id"],
            "record_type": row["record_type"], "record_id": row["record_id"],
            "revision": row["revision"], "snapshot": snapshot,
            "reason": row["reason"], "created_at": row["created_at"],
        })
    character_state_suggestions = []
    for row in connection.execute(
        "SELECT s.id,s.character_id,s.base_revision,s.changes_json,s.reason,s.evidence,s.status,"
        "s.applied_revision,s.created_at,s.updated_at FROM character_state_suggestions s "
        "JOIN entities e ON e.id=s.character_id WHERE e.novel_id=? ORDER BY s.character_id,s.created_at,s.id",
        (novel_id,),
    ):
        try:
            changes = json.loads(row["changes_json"])
        except (TypeError, ValueError) as error:
            raise HTTPException(409, "人物状态建议数据损坏，无法备份。") from error
        character_state_suggestions.append({
            "id": row["id"], "character_id": row["character_id"],
            "base_revision": row["base_revision"], "changes": changes,
            "reason": row["reason"], "evidence": row["evidence"],
            "status": row["status"], "applied_revision": row["applied_revision"],
            "created_at": row["created_at"], "updated_at": row["updated_at"],
        })
    world_maps = []
    for row in connection.execute(
        "SELECT id,novel_id,name,document_json,revision,created_at,updated_at "
        "FROM world_maps WHERE novel_id=? ORDER BY created_at,id",
        (novel_id,),
    ):
        item = dict(row)
        item["document"] = _json_object(
            item.pop("document_json"), "世界地图数据损坏，无法备份。"
        )
        world_maps.append(item)
    world_map_versions = []
    for row in connection.execute(
        "SELECT id,map_id,novel_id,name,document_json,revision,source,restored_from_revision,created_at "
        "FROM world_map_versions WHERE novel_id=? ORDER BY map_id,revision",
        (novel_id,),
    ):
        item = dict(row)
        item["document"] = _json_object(
            item.pop("document_json"), "世界地图历史数据损坏，无法备份。"
        )
        world_map_versions.append(item)
    world_rule_evidence = []
    if _table_exists(connection, "world_rule_evidence"):
        for row in connection.execute(
            "SELECT evidence.id,evidence.entity_id,evidence.chapter_id,evidence.rule_revision,"
            "evidence.chapter_revision,evidence.excerpt,evidence.quote_start,evidence.quote_end,"
            "evidence.evidence_type,evidence.note,evidence.rule_snapshot_json,evidence.created_at,"
            "chapter.novel_id AS chapter_novel_id "
            "FROM world_rule_evidence AS evidence "
            "JOIN entities AS entity ON entity.id=evidence.entity_id "
            "JOIN chapters AS chapter ON chapter.id=evidence.chapter_id "
            "WHERE entity.novel_id=? ORDER BY evidence.entity_id,evidence.created_at,evidence.id",
            (novel_id,),
        ):
            if row["chapter_novel_id"] != novel_id:
                raise HTTPException(409, "世界规则证据引用了其他作品的章节，无法备份。")
            try:
                rule_snapshot = json.loads(row["rule_snapshot_json"])
            except (TypeError, ValueError) as error:
                raise HTTPException(409, "世界规则证据版本数据损坏，无法备份。") from error
            world_rule_evidence.append({
                "id": row["id"],
                "entity_id": row["entity_id"],
                "chapter_id": row["chapter_id"],
                "rule_revision": row["rule_revision"],
                "chapter_revision": row["chapter_revision"],
                "excerpt": row["excerpt"],
                "quote_start": row["quote_start"],
                "quote_end": row["quote_end"],
                "evidence_type": row["evidence_type"],
                "note": row["note"],
                "rule_snapshot": rule_snapshot,
                "created_at": row["created_at"],
            })
    story_event_columns = _columns(connection, "story_events")
    story_event_time_columns = [
        "author_time", "narrative_mode", "world_time_order", "narrative_order",
    ]
    story_event_select = "id,novel_id,title,description,world_time,narrative_time," + ",".join(
        column if column in story_event_columns else ("'linear' AS narrative_mode" if column == "narrative_mode" else "'' AS author_time" if column == "author_time" else "NULL AS " + column)
        for column in story_event_time_columns
    ) + ",revision,created_at,updated_at"
    story_events = [dict(row) for row in connection.execute(
        f"SELECT {story_event_select} "
        "FROM story_events WHERE novel_id=? ORDER BY created_at,id",
        (novel_id,),
    )]
    story_event_references = [dict(row) for row in connection.execute(
        "SELECT event_id,novel_id,target_type,target_id,relation,evidence "
        "FROM story_event_references WHERE novel_id=? ORDER BY event_id,target_type,target_id",
        (novel_id,),
    )]
    story_timelines = [dict(row) for row in connection.execute(
        "SELECT id,novel_id,name,kind,scope_id,description,revision,created_at,updated_at "
        "FROM story_timelines WHERE novel_id=? ORDER BY created_at,id",
        (novel_id,),
    )]
    story_timeline_events = [dict(row) for row in connection.execute(
        "SELECT timeline_id,novel_id,event_id,position "
        "FROM story_timeline_events WHERE novel_id=? ORDER BY timeline_id,position,event_id",
        (novel_id,),
    )]
    plot_nodes = [dict(row) for row in connection.execute(
        "SELECT id,novel_id,title,summary,kind,level,position_json,status,revision,created_at,updated_at,"
        "author_notes,agent_notes,plot_logic,creative_intent "
        "FROM story_plot_nodes WHERE novel_id=? ORDER BY updated_at,id",
        (novel_id,),
    )]
    plot_lines = [dict(row) for row in connection.execute(
        "SELECT id,novel_id,name,kind,description,color,position,revision,created_at,updated_at "
        "FROM story_plot_lines WHERE novel_id=? ORDER BY position,name,id",
        (novel_id,),
    )]
    plot_line_versions = [dict(row) for row in connection.execute(
        "SELECT id,line_id,novel_id,revision,snapshot_json,source,created_at "
        "FROM story_plot_line_versions WHERE novel_id=? ORDER BY line_id,revision,id",
        (novel_id,),
    )]
    for version in plot_line_versions:
        try:
            snapshot = PlotLineSnapshot.parse_snapshot(version["snapshot_json"])
        except (TypeError, ValueError) as error:
            raise HTTPException(409, "剧情线历史数据损坏，无法导出作品备份。") from error
        version["snapshot_json"] = snapshot.model_dump_json()
    plot_node_lines = [dict(row) for row in connection.execute(
        "SELECT node_id,plot_line_id,novel_id,created_at "
        "FROM story_plot_node_lines WHERE novel_id=? ORDER BY node_id,plot_line_id",
        (novel_id,),
    )]
    plot_edges = [dict(row) for row in connection.execute(
        "SELECT id,novel_id,source,target,kind,condition,condition_json,revision,created_at,updated_at "
        "FROM story_plot_edges WHERE novel_id=? ORDER BY updated_at,id",
        (novel_id,),
    )]
    plot_node_references = [dict(row) for row in connection.execute(
        "SELECT id,node_id,novel_id,target_type,target_id,relation,evidence,created_at,updated_at "
        "FROM story_plot_node_references WHERE novel_id=? ORDER BY node_id,target_type,target_id",
        (novel_id,),
    )]
    plot_node_versions = [dict(row) for row in connection.execute(
        "SELECT id,node_id,novel_id,revision,snapshot_json,source,created_at "
        "FROM story_plot_node_versions WHERE novel_id=? ORDER BY node_id,revision,id",
        (novel_id,),
    )] if _table_exists(connection, "story_plot_node_versions") else []
    for node_version in plot_node_versions:
        snapshot = json.loads(node_version["snapshot_json"], object_pairs_hook=_unique_json_object)
        if isinstance(snapshot, dict) and "_deleted_edge_versions" in snapshot:
            snapshot.pop("_deleted_edge_versions")
            node_version["snapshot_json"] = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    plot_edge_versions = [dict(row) for row in connection.execute(
        "SELECT id,edge_id,novel_id,revision,snapshot_json,source,created_at "
        "FROM story_plot_edge_versions WHERE novel_id=? ORDER BY edge_id,revision,id",
        (novel_id,),
    )] if _table_exists(connection, "story_plot_edge_versions") else []
    foreshadowings = [dict(row) for row in connection.execute(
        "SELECT id,novel_id,title,description,setup_chapter_id,setup_paragraph,surface_meaning,true_meaning,"
        "planned_resolution_chapter_id,actual_resolution_chapter_id,status,importance,notes,revision,created_at,updated_at "
        "FROM foreshadowings WHERE novel_id=? ORDER BY created_at,id",
        (novel_id,),
    )]
    foreshadowing_links = [dict(row) for row in connection.execute(
        "SELECT foreshadowing_id,novel_id,target_type,target_id,relation "
        "FROM foreshadowing_links WHERE novel_id=? ORDER BY foreshadowing_id,target_type,target_id",
        (novel_id,),
    )]
    data = {
        "format": BACKUP_FORMAT,
        "version": BACKUP_VERSION,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "project_type": {
            "name": project_type.name,
            "description": project_type.description,
            "schema": [field.model_dump() for field in project_type.fields],
        } if project_type is not None else None,
        "novel": package_novel,
        "chapters": chapters,
        "snapshots": snapshots,
        "chapter_versions": chapter_versions,
        "chapter_archives": chapter_archives,
        "entities": entities,
        "entity_versions": entity_versions,
        "notes": notes,
        "character_states": character_states,
        "character_knowledge": character_knowledge,
        "character_appearances": character_appearances,
        "character_relationships": character_relationships,
        "character_domain_versions": character_domain_versions,
        "character_state_suggestions": character_state_suggestions,
        "world_maps": world_maps,
        "world_map_versions": world_map_versions,
        "world_rule_evidence": world_rule_evidence,
        "story_events": story_events,
        "story_event_references": story_event_references,
        "story_timelines": story_timelines,
        "story_timeline_events": story_timeline_events,
        "plot_nodes": plot_nodes,
        "plot_lines": plot_lines,
        "plot_node_lines": plot_node_lines,
        "plot_node_references": plot_node_references,
        "plot_edges": plot_edges,
        "plot_node_versions": plot_node_versions,
        "plot_edge_versions": plot_edge_versions,
        "plot_line_versions": plot_line_versions,
        "foreshadowings": foreshadowings,
        "foreshadowing_links": foreshadowing_links,
        **read_research_volumes(connection, novel_id),
        **read_branches(connection, novel_id, MAX_BACKUP_BYTES, _unique_json_object),
        **read_decisions(connection, novel_id, MAX_BACKUP_BYTES, _unique_json_object),
        "plot_levels": plot_levels,
        "blueprints": read_blueprints(connection, novel_id),
        **(read_agents(connection, novel_id, MAX_BACKUP_BYTES, _unique_json_object)
           if include_agents else {field: [] for field in sorted(AGENT_FIELDS)}),
    }
    try:
        package, _, _, _ = _validated_package(data, export_connection=connection)
    except HTTPException as error:
        raise HTTPException(409, "作品包含损坏或跨作品关联，无法创建完整备份。") from error
    document = package.model_dump(mode="json", by_alias=True)
    encoded = json.dumps(document, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(encoded) > MAX_BACKUP_BYTES:
        raise HTTPException(413, "备份超过 10 MB 限制。")
    _audit(connection, "backup.exported", novel_id, {
        "chapters": len(chapters), "snapshots": len(snapshots),
        "entities": len(entities), "notes": len(notes),
        "world_maps": len(world_maps),
        "world_map_versions": len(world_map_versions),
        "world_rule_evidence": len(world_rule_evidence),
        "story_events": len(story_events),
        "story_timelines": len(story_timelines),
        "plot_nodes": len(plot_nodes),
        "plot_lines": len(plot_lines),
        "plot_node_lines": len(plot_node_lines),
        "plot_node_references": len(plot_node_references),
        "plot_edges": len(plot_edges),
        "plot_node_versions": len(plot_node_versions),
        "plot_edge_versions": len(plot_edge_versions),
        "plot_line_versions": len(plot_line_versions),
        "volumes": len(package.volumes),
        "research_documents": len(package.research_documents),
        "research_citations": len(package.research_citations),
        "story_branches": len(package.story_branches),
        "story_branch_versions": len(package.story_branch_versions),
        "decision_records": len(package.decision_records),
        "decision_links": len(package.decision_links),
        "blueprints": len(package.blueprints),
        **agent_counts(package),
        "plot_levels": len(package.plot_levels.levels) if package.plot_levels else 0,
        "character_records": len(character_states) + len(character_knowledge) + len(character_appearances) + len(character_relationships),
    })
    return document


def _new_id(prefix):
    return f"{prefix}-{uuid.uuid4().hex}"


def _mapped_backup_reference(id_map, value, prefix):
    if value is None:
        return None
    if value not in id_map:
        id_map[value] = _new_id(prefix)
    return id_map[value]


def _remap_plot_condition(condition, id_map):
    if condition is None:
        return None
    result = dict(condition)
    if result["op"] in {"all", "any"}:
        result["items"] = [_remap_plot_condition(item, id_map) for item in result["items"]]
    elif result["op"] == "not":
        result["item"] = _remap_plot_condition(result["item"], id_map)
    elif result["field"] == "reference.target_id" and result["op"] == "equals" and isinstance(result.get("value"), str):
        result["value"] = _mapped_backup_reference(id_map, result["value"], "archived-plot-target")
    return result


def _remap_plot_snapshot(snapshot_json, record_type, id_map, novel_id):
    if record_type == "line":
        snapshot = PlotLineSnapshot.parse_snapshot(snapshot_json).model_dump(mode="json")
    else:
        model = BackupPlotNodeSnapshot if record_type == "node" else BackupPlotEdgeSnapshot
        snapshot = model.model_validate_json(snapshot_json).model_dump(mode="json")
    snapshot["id"] = id_map[snapshot["id"]]
    snapshot["novel_id"] = novel_id
    if record_type == "node":
        for reference in snapshot["references"]:
            reference["target_id"] = _mapped_backup_reference(
                id_map, reference["target_id"], f"archived-{reference['target_type']}",
            )
        snapshot["plot_line_ids"] = [
            _mapped_backup_reference(id_map, line_id, "archived-plot-line")
            for line_id in snapshot["plot_line_ids"]
        ]
    elif record_type == "edge":
        snapshot["source"] = id_map[snapshot["source"]]
        snapshot["target"] = id_map[snapshot["target"]]
        snapshot["condition_expression"] = _remap_plot_condition(snapshot["condition_expression"], id_map)
    return json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _remap_character_domain_snapshot(record_type, source, id_map, novel_id):
    snapshot = dict(source)
    snapshot["id"] = _mapped_backup_reference(id_map, snapshot.get("id"), "character-record")
    if record_type == "relationship":
        snapshot["novel_id"] = novel_id
        for field in ("left_character_id", "right_character_id"):
            snapshot[field] = _mapped_backup_reference(id_map, snapshot.get(field), "archived-character")
        snapshot["event_entity_id"] = _mapped_backup_reference(id_map, snapshot.get("event_entity_id"), "archived-entity")
    else:
        snapshot["character_id"] = _mapped_backup_reference(id_map, snapshot.get("character_id"), "character")
        if record_type == "state":
            for field in ("location_entity_id", "faction_entity_id", "recent_event_entity_id"):
                snapshot[field] = _mapped_backup_reference(id_map, snapshot.get(field), "archived-entity")
            for field in ("trigger_chapter_id", "next_appearance_chapter_id"):
                snapshot[field] = _mapped_backup_reference(id_map, snapshot.get(field), "archived-chapter")
        elif record_type == "knowledge":
            snapshot["source_chapter_id"] = _mapped_backup_reference(
                id_map, snapshot.get("source_chapter_id"), "archived-chapter"
            )
            target_prefix = "archived-entity" if snapshot.get("target_type") == "entity" else "archived-chapter"
            snapshot["target_id"] = _mapped_backup_reference(id_map, snapshot.get("target_id"), target_prefix)
        elif record_type == "appearance":
            snapshot["chapter_id"] = _mapped_backup_reference(id_map, snapshot.get("chapter_id"), "archived-chapter")
            snapshot["event_entity_id"] = _mapped_backup_reference(id_map, snapshot.get("event_entity_id"), "archived-entity")
    return snapshot


def _restore_title(title):
    suffix = "（恢复副本）"
    return title[: 80 - len(suffix)].rstrip() + suffix


def _unique_legacy_type_name(connection, name):
    if not connection.execute(
        "SELECT 1 FROM project_types WHERE name=? COLLATE NOCASE AND archived=0", (name,)
    ).fetchone():
        return name
    suffix = LEGACY_PROJECT_TYPE_SUFFIX
    candidate = name[: 60 - len(suffix)].rstrip() + suffix
    sequence = 2
    while connection.execute(
        "SELECT 1 FROM project_types WHERE name=? COLLATE NOCASE AND archived=0", (candidate,)
    ).fetchone():
        suffix = f"（恢复副本{sequence}）"
        candidate = name[: 60 - len(suffix)].rstrip() + suffix
        sequence += 1
    return candidate


def _validate_map_bindings(world_maps, novel_id, entity_ids, chapter_ids):
    names = set()
    for world_map in world_maps:
        if world_map.novel_id != novel_id or world_map.name in names:
            raise ValueError("map ownership or name mismatch")
        names.add(world_map.name)
        for item in world_map.document.objects:
            for binding in item.bindings:
                targets = entity_ids if binding.target_type == "entity" else chapter_ids
                if binding.target_id not in targets:
                    raise ValueError("map binding ownership mismatch")


def _validate_map_versions(world_maps, versions, novel_id):
    maps = {item.id: item for item in world_maps}
    revisions = set()
    for version in versions:
        world_map = maps.get(version.map_id)
        key = (version.map_id, version.revision)
        if world_map is None or version.novel_id != novel_id or version.revision >= world_map.revision:
            raise ValueError("map version ownership or revision mismatch")
        if key in revisions:
            raise ValueError("duplicate map version revision")
        if version.restored_from_revision is not None and version.restored_from_revision > version.revision:
            raise ValueError("invalid restored map revision")
        revisions.add(key)


def _validate_plot_graph(nodes, edges, novel_id):
    node_ids = set()
    for node in nodes:
        if node.novel_id != novel_id or node.id in node_ids:
            raise ValueError("plot node ownership or duplicate id")
        try:
            position = json.loads(node.position_json)
        except (TypeError, ValueError) as error:
            raise ValueError("plot node position is not valid JSON") from error
        if not isinstance(position, dict) or set(position) != {"x", "y"}:
            raise ValueError("plot node position must contain numeric x and y")
        for coordinate in position.values():
            if (
                isinstance(coordinate, bool)
                or not isinstance(coordinate, (int, float))
                or not math.isfinite(coordinate)
                or not -1_000_000 <= coordinate <= 1_000_000
            ):
                raise ValueError("plot node position coordinate is out of range")
        node_ids.add(node.id)
    edge_ids = set()
    for edge in edges:
        if (
            edge.novel_id != novel_id
            or edge.id in edge_ids
            or edge.source not in node_ids
            or edge.target not in node_ids
            or edge.source == edge.target
        ):
            raise ValueError("plot edge ownership or endpoint mismatch")
        if edge.condition_json is not None:
            try:
                TypeAdapter(PlotCondition).validate_json(edge.condition_json)
            except (TypeError, ValueError) as error:
                raise ValueError("plot edge condition is not a supported declarative expression") from error
        edge_ids.add(edge.id)


def _validate_plot_history(node_versions, edge_versions, nodes, edges, novel_id, package_version):
    node_ids = {node.id for node in nodes}
    current_nodes = {node.id: node.revision for node in nodes}
    node_version_ids = set()
    node_version_revisions = set()
    for version in node_versions:
        revision_key = (version.node_id, version.revision)
        if version.novel_id != novel_id or version.id in node_version_ids or revision_key in node_version_revisions:
            raise ValueError("plot node history ownership or revision mismatch")
        try:
            node_snapshot = BackupPlotNodeSnapshot.model_validate(
                json.loads(version.snapshot_json, object_pairs_hook=_unique_json_object),
            )
            node_snapshot.validate_stored_notes(legacy=package_version < 26)
        except (TypeError, ValueError, RecursionError, ValidationError) as error:
            raise ValueError("plot node history snapshot is invalid") from error
        if (
            node_snapshot.id != version.node_id
            or node_snapshot.novel_id != novel_id
            or node_snapshot.revision != version.revision
        ):
            raise ValueError("plot node history snapshot identity mismatch")
        if version.node_id in current_nodes and version.revision >= current_nodes[version.node_id]:
            raise ValueError("plot node history revision exceeds the current record")
        if len(set(node_snapshot.plot_line_ids)) != len(node_snapshot.plot_line_ids):
            raise ValueError("plot node history contains duplicate plot lines")
        targets = [(item.target_type, item.target_id) for item in node_snapshot.references]
        if len(set(targets)) != len(targets):
            raise ValueError("plot node history contains duplicate references")
        node_ids.add(version.node_id)
        node_version_ids.add(version.id)
        node_version_revisions.add(revision_key)

    current_edges = {edge.id: edge.revision for edge in edges}
    edge_version_ids = set()
    edge_version_revisions = set()
    for version in edge_versions:
        revision_key = (version.edge_id, version.revision)
        if version.novel_id != novel_id or version.id in edge_version_ids or revision_key in edge_version_revisions:
            raise ValueError("plot edge history ownership or revision mismatch")
        try:
            edge_snapshot = BackupPlotEdgeSnapshot.model_validate_json(version.snapshot_json)
        except (TypeError, ValueError, ValidationError) as error:
            raise ValueError("plot edge history snapshot is invalid") from error
        if (
            edge_snapshot.id != version.edge_id
            or edge_snapshot.novel_id != novel_id
            or edge_snapshot.revision != version.revision
            or edge_snapshot.source not in node_ids
            or edge_snapshot.target not in node_ids
            or edge_snapshot.source == edge_snapshot.target
        ):
            raise ValueError("plot edge history snapshot identity or endpoint mismatch")
        if version.edge_id in current_edges and version.revision >= current_edges[version.edge_id]:
            raise ValueError("plot edge history revision exceeds the current record")
        edge_version_ids.add(version.id)
        edge_version_revisions.add(revision_key)


def _validate_plot_line_history(versions, lines, novel_id):
    current = {line.id: line.revision for line in lines}
    revisions = set()
    latest: dict[str, BackupPlotLineVersion] = {}
    for version in versions:
        key = (version.line_id, version.revision)
        snapshot = PlotLineSnapshot.parse_snapshot(version.snapshot_json)
        if (version.novel_id != novel_id or key in revisions
                or (snapshot.id, snapshot.novel_id, snapshot.revision) != (version.line_id, novel_id, version.revision)):
            raise ValueError("plot line history identity or revision mismatch")
        if version.line_id in current and version.revision >= current[version.line_id]:
            raise ValueError("plot line history revision exceeds the current record")
        revisions.add(key)
        if version.line_id not in latest or latest[version.line_id].revision < version.revision:
            latest[version.line_id] = version
    if any(version.line_id not in current and version.source != "delete" for version in latest.values()):
        raise ValueError("deleted plot line history requires a tombstone")


def _history_target_types(package, record_ids):
    types = {record_id: "other" for record_id in record_ids}
    for kind, records in (
        ("entity", package.entities), ("chapter", package.chapters),
        ("story_event", package.story_events), ("timeline", package.story_timelines),
        ("foreshadowing", package.foreshadowings), ("plot_line", package.plot_lines),
        ("node", package.plot_nodes), ("edge", package.plot_edges), ("volume", package.volumes),
    ):
        types.update({record.id: kind for record in records})
    for archive in package.chapter_archives:
        if types.setdefault(archive.original_chapter_id, "chapter") != "chapter":
            raise ValueError("archived chapter identity collides with another record type")
    for kind, versions, identity in (
        ("node", package.plot_node_versions, "node_id"),
        ("edge", package.plot_edge_versions, "edge_id"),
        ("plot_line", package.plot_line_versions, "line_id"),
    ):
        for version in versions:
            record_id = getattr(version, identity)
            if types.setdefault(record_id, kind) != kind:
                raise ValueError("plot history identity collides with another record type")
    for version in package.plot_node_versions:
        snapshot = BackupPlotNodeSnapshot.model_validate_json(version.snapshot_json)
        for target_id, kind in (
            [(reference.target_id, reference.target_type) for reference in snapshot.references]
            + [(line_id, "plot_line") for line_id in snapshot.plot_line_ids]
        ):
            if types.setdefault(target_id, kind) != kind:
                raise ValueError("plot history target type mismatch")
    return types


def _export_orphan_targets(connection, package, record_types, volume_groups):
    archived_runs: dict[str, str] = {}
    for archive in package.chapter_archives:
        references = archive.archive["references"]
        for item in references.get("runs", []):
            item["id"] = _mapped_backup_reference(archived_runs, item["id"], "archived-run")
            item["context_json"] = "{}"
        for group in references.get("summary", []):
            if group.get("type") == "agent_context":
                group["ids"] = [_mapped_backup_reference(archived_runs, identifier, "archived-run")
                                for identifier in group.get("ids", [])]
    missing_volumes: dict[str, str] = {}
    for group in volume_groups:
        volume_id = group["ids"][0]
        if volume_id not in record_types:
            group["ids"] = [_mapped_backup_reference(missing_volumes, volume_id, "archived-volume")]
    if missing_volumes and connection.execute(
        "SELECT 1 FROM chapter_volumes WHERE id IN (SELECT value FROM json_each(?)) LIMIT 1",
        (json.dumps(list(missing_volumes)),),
    ).fetchone():
        raise ValueError("archived volume belongs to another novel")
    missing_targets: dict[str, str] = {}
    for citation in package.research_citations:
        if citation.target_id is not None and citation.target_id not in record_types:
            citation.target_id = _mapped_backup_reference(
                missing_targets, citation.target_id, f"archived-research-{citation.target_type}",
            )
    if package.story_branches:
        references = branch_references(package)
        check_branch_owners(connection, package.novel.id, references)
        for identifier, kind in references.items():
            if identifier not in record_types:
                _mapped_backup_reference(missing_targets, identifier, f"archived-branch-{kind}")
        alias_archived_characters(package, {
            identifier: alias for identifier, alias in missing_targets.items() if references.get(identifier) == "character"
        })
        remap_branch_references(package, missing_targets)


def _validate_plot_lines(lines, assignments, nodes, novel_id):
    node_ids = {node.id for node in nodes}
    line_ids = set()
    names = set()
    for line in lines:
        if line.novel_id != novel_id or line.id in line_ids or line.name.strip() in names:
            raise ValueError("plot line ownership, duplicate id, or duplicate name")
        line_ids.add(line.id)
        names.add(line.name.strip())
    memberships = set()
    for membership in assignments:
        key = (membership.node_id, membership.plot_line_id)
        if (
            membership.novel_id != novel_id
            or membership.node_id not in node_ids
            or membership.plot_line_id not in line_ids
            or key in memberships
        ):
            raise ValueError("plot node line ownership or endpoint mismatch")
        memberships.add(key)


def _validate_plot_node_references(references, nodes, entities, chapters, story_events, timelines, foreshadowings, novel_id):
    node_ids = {node.id for node in nodes}
    target_ids = {
        "entity": {item.id for item in entities},
        "chapter": {item.id for item in chapters},
        "story_event": {item.id for item in story_events},
        "timeline": {item.id for item in timelines},
        "foreshadowing": {item.id for item in foreshadowings},
    }
    seen_ids = set()
    seen_targets = set()
    for reference in references:
        key = (reference.node_id, reference.target_type, reference.target_id)
        if (
            reference.novel_id != novel_id
            or reference.id in seen_ids
            or reference.node_id not in node_ids
            or reference.target_id not in target_ids[reference.target_type]
            or key in seen_targets
        ):
            raise ValueError("plot node reference ownership or duplicate target")
        seen_ids.add(reference.id)
        seen_targets.add(key)


def _remap_map_document(document, id_map, layer_ids, object_ids, entity_ids, chapter_ids, archived_ids):
    result = document.model_dump(mode="json")
    for layer in result["layers"]:
        layer["id"] = _mapped_backup_reference(layer_ids, layer["id"], "map-layer")
    for item in result["objects"]:
        item["id"] = _mapped_backup_reference(object_ids, item["id"], "map-object")
        item["layer_id"] = layer_ids[item["layer_id"]]
        for binding in item["bindings"]:
            target_type = binding["target_type"]
            targets = entity_ids if target_type == "entity" else chapter_ids
            target_id = binding["target_id"]
            if target_id in targets:
                binding["target_id"] = id_map[target_id]
            else:
                binding["target_id"] = _mapped_backup_reference(
                    archived_ids, (target_type, target_id), f"archived-map-{target_type}"
                )
    return result


def _remap_chapter_archive(archive, novel_id, id_map, map_layer_ids, map_object_ids, archived_map_ids, entity_ids, chapter_ids):
    result = json.loads(json.dumps(archive, ensure_ascii=False))
    chapter_id = result["chapter"]["id"]
    result["chapter"]["id"] = id_map[chapter_id]
    result["chapter"]["novel_id"] = novel_id
    for version in result.get("versions", []):
        version["id"] = _mapped_backup_reference(id_map, version["id"], "chapter-version")
        version["chapter_id"] = id_map[chapter_id]
    for snapshot in result.get("snapshots", []):
        snapshot["id"] = _mapped_backup_reference(id_map, snapshot["id"], "snapshot")
        snapshot["chapter_id"] = id_map[chapter_id]
    references = result.get("references", {})
    references["summary"] = [{
        **item,
        "ids": [
            _mapped_backup_reference(id_map, record_id, {
                "chapter_volume": "archived-volume",
                "story_event": "archived-story-event",
                "plot_node": "archived-plot-node",
                "world_rule_evidence": "rule-evidence",
                "character_knowledge": "character-knowledge",
                "character_appearance": "character-appearance",
                "character_state": "character-state",
                "foreshadowing": "foreshadowing",
                "entity": "archived-entity",
                "world_rule": "archived-entity",
                "ocean_evidence": "archived-entity",
                "character_state_suggestion": "character-state-suggestion",
                "world_map": "archived-map",
                "agent_context": "archived-run",
            }.get(item["type"], "archived-reference"))
            for record_id in item.get("ids", [])
        ],
    } for item in references.get("summary", [])]
    for item in references.get("story_event_references", []):
        item["event_id"] = _mapped_backup_reference(id_map, item["event_id"], "archived-story-event")
        item["target_id"] = id_map[chapter_id]
        item["novel_id"] = novel_id
    for item in references.get("plot_node_references", []):
        item["id"] = _mapped_backup_reference(id_map, item["id"], "plot-reference")
        item["node_id"] = _mapped_backup_reference(id_map, item["node_id"], "archived-plot-node")
        item["target_id"] = id_map[chapter_id]
        item["novel_id"] = novel_id
    for item in references.get("world_rule_evidence", []):
        item["id"] = _mapped_backup_reference(id_map, item["id"], "rule-evidence")
        item["entity_id"] = _mapped_backup_reference(id_map, item["entity_id"], "archived-entity")
        item["chapter_id"] = id_map[chapter_id]
        rule_snapshot = json.loads(item.get("rule_snapshot_json") or "{}")
        if not isinstance(rule_snapshot, dict) or not isinstance(rule_snapshot.get("rule"), dict):
            raise ValueError("invalid archived world rule evidence snapshot")
        first_chapter = rule_snapshot["rule"].get("first_chapter_id")
        if first_chapter:
            rule_snapshot["rule"]["first_chapter_id"] = _mapped_backup_reference(id_map, first_chapter, "archived-chapter")
        rule_snapshot["rule"]["related_rule_ids"] = [
            _mapped_backup_reference(id_map, rule_id, "archived-rule")
            for rule_id in rule_snapshot["rule"].get("related_rule_ids", [])
        ]
        item["rule_snapshot_json"] = json.dumps(rule_snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    for item in references.get("character_knowledge", []):
        item["id"] = _mapped_backup_reference(id_map, item["id"], "character-knowledge")
        item["character_id"] = _mapped_backup_reference(id_map, item["character_id"], "archived-character")
        if item.get("target_id"):
            prefix = "archived-entity" if item.get("target_type") == "entity" else "archived-chapter"
            item["target_id"] = _mapped_backup_reference(id_map, item["target_id"], prefix)
        if item.get("target_type") == "chapter":
            item["target_id"] = id_map[chapter_id]
        if item.get("source_chapter_id"):
            item["source_chapter_id"] = _mapped_backup_reference(id_map, item["source_chapter_id"], "archived-chapter")
    for item in references.get("character_appearances", []):
        item["id"] = _mapped_backup_reference(id_map, item["id"], "character-appearance")
        item["character_id"] = _mapped_backup_reference(id_map, item["character_id"], "archived-character")
        item["chapter_id"] = id_map[chapter_id]
        item["event_entity_id"] = _mapped_backup_reference(id_map, item.get("event_entity_id"), "archived-entity")
    for item in references.get("character_states", []):
        item["id"] = _mapped_backup_reference(id_map, item["id"], "character-state")
        item["character_id"] = _mapped_backup_reference(id_map, item["character_id"], "archived-character")
        item["trigger_chapter_id"] = _mapped_backup_reference(id_map, item.get("trigger_chapter_id"), "archived-chapter")
        item["next_appearance_chapter_id"] = _mapped_backup_reference(id_map, item.get("next_appearance_chapter_id"), "archived-chapter")
        for field in ("trigger_chapter_id", "next_appearance_chapter_id"):
            if item.get(field) == id_map[chapter_id]:
                item[field] = id_map[chapter_id]
    for item in references.get("foreshadowings", []):
        item["id"] = _mapped_backup_reference(id_map, item["id"], "foreshadowing")
        item["novel_id"] = novel_id
        for field in ("setup_chapter_id", "planned_resolution_chapter_id", "actual_resolution_chapter_id"):
            item[field] = id_map[chapter_id] if item.get(field) == chapter_id else _mapped_backup_reference(id_map, item.get(field), "archived-chapter")
    for item in references.get("entities", []):
        item["id"] = _mapped_backup_reference(id_map, item["id"], "archived-entity")
        relationships = json.loads(item.get("relationships_json") or "[]")
        for relation in relationships:
            if relation.get("target_type") == "chapter":
                relation["target_id"] = id_map[chapter_id]
            else:
                relation["target_id"] = _mapped_backup_reference(id_map, relation["target_id"], "archived-entity")
        item["relationships_json"] = json.dumps(relationships, ensure_ascii=False, separators=(",", ":"))
        rule = json.loads(item.get("rule_json") or "{}")
        if rule.get("first_chapter_id") == chapter_id:
            rule["first_chapter_id"] = id_map[chapter_id]
        rule["related_rule_ids"] = [_mapped_backup_reference(id_map, rule_id, "archived-rule") for rule_id in rule.get("related_rule_ids", [])]
        item["rule_json"] = json.dumps(rule, ensure_ascii=False, separators=(",", ":")) if item.get("rule_json") else None
        ocean = json.loads(item.get("ocean_json") or "{}")
        for trait in ocean.values():
            if isinstance(trait, dict) and trait.get("chapter_id") == chapter_id:
                trait["chapter_id"] = id_map[chapter_id]
        item["ocean_json"] = json.dumps(ocean, ensure_ascii=False, separators=(",", ":")) if item.get("ocean_json") else None
    for item in references.get("maps", []):
        source_map_id = item["id"]
        item["id"] = _mapped_backup_reference(id_map, source_map_id, "archived-map")
        document = WorldMapDocument.model_validate_json(item["document_json"])
        layer_ids = map_layer_ids.setdefault(source_map_id, {})
        object_ids = map_object_ids.setdefault(source_map_id, {})
        item["document_json"] = json.dumps(_remap_map_document(
            document, id_map, layer_ids, object_ids, entity_ids, chapter_ids, archived_map_ids,
        ), ensure_ascii=False, separators=(",", ":"))
    for item in references.get("suggestions", []):
        item["id"] = _mapped_backup_reference(id_map, item["id"], "character-state-suggestion")
        item["character_id"] = _mapped_backup_reference(id_map, item["character_id"], "archived-character")
        changes = json.loads(item["changes_json"])
        for field in ("trigger_chapter_id", "next_appearance_chapter_id"):
            if changes.get(field) == chapter_id:
                changes[field] = id_map[chapter_id]
        item["changes_json"] = json.dumps(changes, ensure_ascii=False, separators=(",", ":"))
    for item in references.get("runs", []):
        item["id"] = _mapped_backup_reference(id_map, item["id"], "archived-run")
        context = json.loads(item.get("context_json") or "{}")
        for entry in context.get("included", []):
            if isinstance(entry, dict) and entry.get("type") == "chapter" and entry.get("id") == chapter_id:
                entry["id"] = id_map[chapter_id]
        preview = context.get("preview")
        if isinstance(preview, dict):
            for key in ("selected", "excluded"):
                for entry in preview.get(key, []):
                    if isinstance(entry, dict) and entry.get("type") == "chapter" and entry.get("id") == chapter_id:
                        entry["id"] = id_map[chapter_id]
            selection = preview.get("selection")
            if isinstance(selection, dict):
                if selection.get("anchor_chapter_id") == chapter_id:
                    selection["anchor_chapter_id"] = id_map[chapter_id]
                selection["chapter_ids"] = [id_map[chapter_id] if value == chapter_id else _mapped_backup_reference(id_map, value, "archived-chapter") for value in selection.get("chapter_ids", [])]
        item["context_json"] = json.dumps(context, ensure_ascii=False, separators=(",", ":"))
    return result


def _validated_package(document, *, export_connection=None):
    try:
        package = BackupPackage.model_validate(document)
        type_data = None
        if package.project_type is not None:
            type_data = LegacyProjectType.model_validate({
                "name": package.project_type.name,
                "description": package.project_type.description,
                "fields": [field.model_dump() for field in package.project_type.schema_],
            })
        source_id = package.novel.id
        for chapter in package.chapters:
            if chapter.novel_id != source_id:
                raise ValueError("chapter ownership mismatch")
        for entity in package.entities:
            if entity.novel_id != source_id:
                raise ValueError("entity ownership mismatch")
        for note in package.notes:
            if note.novel_id != source_id:
                raise ValueError("note ownership mismatch")
        for story_event in package.story_events:
            if story_event.novel_id != source_id:
                raise ValueError("story event ownership mismatch")
        for event_reference in package.story_event_references:
            if event_reference.novel_id != source_id:
                raise ValueError("story event reference ownership mismatch")
        for timeline in package.story_timelines:
            if timeline.novel_id != source_id:
                raise ValueError("story timeline ownership mismatch")
        for timeline_event in package.story_timeline_events:
            if timeline_event.novel_id != source_id:
                raise ValueError("story timeline event ownership mismatch")
        for foreshadowing in package.foreshadowings:
            if foreshadowing.novel_id != source_id:
                raise ValueError("foreshadowing ownership mismatch")
        for foreshadowing_link in package.foreshadowing_links:
            if foreshadowing_link.novel_id != source_id:
                raise ValueError("foreshadowing link ownership mismatch")
        volume_groups = []
        for chapter_archive in package.chapter_archives:
            if chapter_archive.novel_id != source_id:
                raise ValueError("chapter archive ownership mismatch")
            archived = chapter_archive.archive
            if archived.get("schema_version") != 1:
                raise ValueError("unsupported chapter archive schema")
            chapter = BackupChapter.model_validate(archived.get("chapter"))
            if (
                chapter.id != chapter_archive.original_chapter_id
                or chapter.novel_id != source_id
                or chapter.title != chapter_archive.chapter_title
            ):
                raise ValueError("chapter archive identity mismatch")
            for version in archived.get("versions", []):
                checked = BackupChapterVersion.model_validate(version)
                if checked.chapter_id != chapter.id or checked.revision > chapter.revision:
                    raise ValueError("chapter archive version ownership mismatch")
            for snapshot in archived.get("snapshots", []):
                if BackupSnapshot.model_validate(snapshot).chapter_id != chapter.id:
                    raise ValueError("chapter archive snapshot ownership mismatch")
            references = archived.get("references")
            if not isinstance(references, dict):
                raise ValueError("chapter archive references are invalid")
            reference_limits = {
                "summary": 40, "story_event_references": 100_000,
                "plot_node_references": 100_000, "world_rule_evidence": 100_000,
                "character_knowledge": 100_000, "character_appearances": 100_000,
                "character_states": 10_000, "foreshadowings": 100_000,
                "entities": 10_000, "maps": 1000, "suggestions": 100_000,
                "runs": 100_000,
            }
            for key, limit in reference_limits.items():
                values = references.get(key, [])
                if not isinstance(values, list) or len(values) > limit:
                    raise ValueError("chapter archive reference list is invalid")
                if any(not isinstance(value, dict) for value in values):
                    raise ValueError("chapter archive reference entry is invalid")
            groups = [group for group in references.get("summary", []) if group.get("type") == "chapter_volume"]
            if groups:
                if package.version < 22 or len(groups) != 1:
                    raise ValueError("unexpected or duplicate archived volume")
                group = groups[0]
                ids = group.get("ids")
                if (type(group.get("count")) is not int or group["count"] != 1
                        or not isinstance(ids, list) or len(ids) != 1 or not isinstance(ids[0], str)
                        or not ids[0].strip() or len(ids[0]) > 120 or "\x00" in ids[0]
                        or group.keys() - {"type", "label", "count", "ids"}):
                    raise ValueError("invalid archived volume assignment")
                volume_groups.append(group)
            for reference in references.get("story_event_references", []):
                BackupStoryEventReference.model_validate(reference)
            for reference in references.get("plot_node_references", []):
                BackupPlotNodeReference.model_validate(reference)
            for reference in references.get("world_rule_evidence", []):
                evidence = dict(reference)
                evidence["rule_snapshot"] = _json_object(
                    evidence.pop("rule_snapshot_json", None),
                    "章节归档中的世界规则证据版本数据损坏。",
                )
                BackupWorldRuleEvidence.model_validate(evidence)
            for reference in references.get("character_knowledge", []):
                BackupCharacterKnowledge.model_validate(reference)
            for reference in references.get("character_appearances", []):
                BackupCharacterAppearance.model_validate(reference)
            for reference in references.get("character_states", []):
                try:
                    if export_connection is not None and "variables_json" not in reference and "variables" in reference:
                        reference["variables_json"] = json.dumps(reference.pop("variables"), ensure_ascii=False)
                    archived_state = dict(reference)
                    archived_state["variables"] = json.loads(archived_state.pop("variables_json") or "[]")
                except (KeyError, TypeError, ValueError) as error:
                    raise ValueError("chapter archive character state is invalid") from error
                BackupCharacterState.model_validate(archived_state)
            for reference in references.get("foreshadowings", []):
                BackupForeshadowing.model_validate(reference)
            for reference in references.get("entities", []):
                if (not isinstance(reference.get("id"), str) or type(reference.get("revision")) is not int
                        or reference["revision"] < 1):
                    raise ValueError("chapter archive entity reference is invalid")
                for field in ("relationships_json", "rule_json", "ocean_json"):
                    if reference.get(field) is not None:
                        validator = _json_array if field == "relationships_json" else _json_object
                        validator(reference[field], "章节归档中的设定关联数据损坏。")
            for reference in references.get("maps", []):
                try:
                    document = WorldMapDocument.model_validate_json(reference["document_json"])
                except (KeyError, TypeError, ValueError, ValidationError) as error:
                    raise ValueError("chapter archive map reference is invalid") from error
                if not isinstance(reference.get("id"), str) or type(reference.get("revision")) is not int:
                    raise ValueError("chapter archive map identity is invalid")
            for reference in references.get("suggestions", []):
                try:
                    suggestion_changes = json.loads(reference["changes_json"])
                except (KeyError, TypeError, ValueError) as error:
                    raise ValueError("chapter archive state suggestion is invalid") from error
                if not isinstance(suggestion_changes, dict):
                    raise ValueError("chapter archive state suggestion is invalid")
            for reference in references.get("runs", []):
                try:
                    context = json.loads(reference["context_json"] or "{}")
                except (KeyError, TypeError, ValueError) as error:
                    raise ValueError("chapter archive Agent context is invalid") from error
                if not isinstance(context, dict):
                    raise ValueError("chapter archive Agent context is invalid")
                if package.version >= 23 and (
                    set(reference) != {"id", "context_json"} or not isinstance(reference["id"], str)
                    or not reference["id"].strip() or (export_connection is None and reference["context_json"] != "{}")
                ):
                    raise ValueError("invalid archived run placeholder")
        chapter_ids = {chapter.id for chapter in package.chapters}
        archived_chapter_ids = {item.original_chapter_id for item in package.chapter_archives}
        historical_chapter_ids = chapter_ids | archived_chapter_ids
        entity_by_id = {entity.id: entity for entity in package.entities}
        entity_ids = set(entity_by_id)
        plot_line_ids = {line.id for line in package.plot_lines}
        story_event_by_id = {item.id: item for item in package.story_events}
        story_timeline_by_id = {item.id: item for item in package.story_timelines}
        story_event_ids = set(story_event_by_id)
        story_timeline_ids = set(story_timeline_by_id)
        if len(story_event_ids) != len(package.story_events):
            raise ValueError("duplicate story event id")
        if len(story_timeline_ids) != len(package.story_timelines):
            raise ValueError("duplicate story timeline id")
        if len(chapter_ids) != len(package.chapters):
            raise ValueError("duplicate chapter id")
        if len(entity_ids) != len(package.entities):
            raise ValueError("duplicate entity id")
        if any(snapshot.chapter_id not in chapter_ids for snapshot in package.snapshots):
            raise ValueError("snapshot ownership mismatch")
        chapter_version_revisions = set()
        chapter_by_id = {chapter.id: chapter for chapter in package.chapters}
        chapter_content_by_revision = {
            (chapter.id, chapter.revision): chapter.content for chapter in package.chapters
        }
        for version in package.chapter_versions:
            if version.chapter_id not in chapter_ids:
                raise ValueError("chapter version ownership mismatch")
            if version.revision > chapter_by_id[version.chapter_id].revision:
                raise ValueError("chapter version exceeds current revision")
            revision_key = (version.chapter_id, version.revision)
            if revision_key in chapter_version_revisions:
                raise ValueError("duplicate chapter version revision")
            chapter_version_revisions.add(revision_key)
            chapter_content_by_revision[revision_key] = version.content
        entity_by_id = {entity.id: entity for entity in package.entities}
        for entity in package.entities:
            if entity.kind != "角色" and any((entity.character_profile, entity.jung, entity.bazi, entity.ocean)):
                raise ValueError("character data on non-character entity")
            if entity.ocean:
                for trait in entity.ocean.model_dump().values():
                    if isinstance(trait, dict) and trait.get("chapter_id") and trait["chapter_id"] not in chapter_ids:
                        raise ValueError("OCEAN evidence chapter ownership mismatch")
            for relationship in entity.relationships:
                targets = entity_ids if relationship.target_type == "entity" else chapter_ids
                if relationship.target_id not in targets:
                    raise ValueError("worldbuilding relation ownership mismatch")
            if entity.rule:
                if entity.kind != "世界规则":
                    raise ValueError("rule data on non-rule entity")
                if any(rule_id not in entity_ids or entity_by_id[rule_id].kind != "世界规则" for rule_id in entity.rule.related_rule_ids):
                    raise ValueError("world rule relation ownership mismatch")
                if entity.rule.first_chapter_id and entity.rule.first_chapter_id not in chapter_ids:
                    raise ValueError("world rule chapter ownership mismatch")
        seen_versions = set()
        for version in package.entity_versions:
            if version.entity_id not in entity_ids:
                raise ValueError("entity version ownership mismatch")
            if version.snapshot.id != version.entity_id or version.snapshot.novel_id != source_id:
                raise ValueError("entity version snapshot ownership mismatch")
            if version.snapshot.revision != version.revision:
                raise ValueError("entity version revision mismatch")
            if version.snapshot.kind != "角色" and version.snapshot.ocean is not None:
                raise ValueError("OCEAN data on non-character entity version")
            if version.snapshot.ocean:
                for trait in version.snapshot.ocean.model_dump().values():
                    if isinstance(trait, dict) and trait.get("chapter_id") and trait["chapter_id"] not in historical_chapter_ids:
                        raise ValueError("OCEAN evidence chapter ownership mismatch")
            version_key = (version.entity_id, version.revision)
            if version_key in seen_versions:
                raise ValueError("duplicate entity version revision")
            seen_versions.add(version_key)
        rule_evidence_ids = set()
        for rule_evidence in package.world_rule_evidence:
            evidence_entity = entity_by_id.get(rule_evidence.entity_id)
            evidence_chapter = chapter_by_id.get(rule_evidence.chapter_id)
            if evidence_entity is None or evidence_chapter is None or rule_evidence.id in rule_evidence_ids:
                raise ValueError("world rule evidence ownership mismatch")
            if rule_evidence.rule_revision > (evidence_entity.rule_revision or 0):
                raise ValueError("world rule evidence revision mismatch")
            if rule_evidence.chapter_revision > evidence_chapter.revision:
                raise ValueError("world rule evidence chapter revision mismatch")
            quoted_content = chapter_content_by_revision.get((rule_evidence.chapter_id, rule_evidence.chapter_revision))
            if (
                quoted_content is None
                or quoted_content[rule_evidence.quote_start:rule_evidence.quote_end] != rule_evidence.excerpt
            ):
                raise ValueError("world rule evidence quote mismatch")
            rule_evidence_ids.add(rule_evidence.id)
        event_reference_keys = set()
        for event_reference in package.story_event_references:
            event_reference_key = (event_reference.event_id, event_reference.target_type, event_reference.target_id)
            target_ids = entity_ids if event_reference.target_type == "entity" else chapter_ids
            if (
                event_reference.event_id not in story_event_ids
                or event_reference.target_id not in target_ids
                or event_reference_key in event_reference_keys
            ):
                raise ValueError("story event reference mismatch")
            event_reference_keys.add(event_reference_key)
        for timeline in package.story_timelines:
            if timeline.kind in ("global", "parallel"):
                if timeline.scope_id is not None:
                    raise ValueError("unexpected story timeline scope")
            elif timeline.scope_id is None:
                raise ValueError("missing story timeline scope")
            elif timeline.kind == "event":
                if timeline.scope_id not in story_event_ids:
                    raise ValueError("story event timeline scope mismatch")
            elif timeline.kind == "plotline":
                if timeline.scope_id not in plot_line_ids and timeline.scope_id not in entity_ids:
                    raise ValueError("story plotline timeline scope mismatch")
            elif timeline.scope_id not in entity_ids:
                raise ValueError("story timeline scope ownership mismatch")
            elif timeline.kind == "character" and entity_by_id[timeline.scope_id].kind != "角色":
                raise ValueError("story character timeline scope kind mismatch")
            elif timeline.kind == "location" and entity_by_id[timeline.scope_id].kind not in (
                "地理", "地点", "区域", "国家", "城市"
            ):
                raise ValueError("story location timeline scope kind mismatch")
        timeline_event_keys = set()
        timeline_positions = set()
        for timeline_event in package.story_timeline_events:
            timeline_event_key = (timeline_event.timeline_id, timeline_event.event_id)
            position_key = (timeline_event.timeline_id, timeline_event.position)
            if timeline_event.timeline_id not in story_timeline_ids or timeline_event.event_id not in story_event_ids:
                raise ValueError("story timeline event ownership mismatch")
            if timeline_event_key in timeline_event_keys or position_key in timeline_positions:
                raise ValueError("duplicate story timeline event position")
            timeline_event_keys.add(timeline_event_key)
            timeline_positions.add(position_key)
        foreshadowing_by_id = {item.id: item for item in package.foreshadowings}
        foreshadowing_ids = set(foreshadowing_by_id)
        if len(foreshadowing_ids) != len(package.foreshadowings):
            raise ValueError("duplicate foreshadowing id")
        for foreshadowing in package.foreshadowings:
            for chapter_id in (
                foreshadowing.setup_chapter_id, foreshadowing.planned_resolution_chapter_id,
                foreshadowing.actual_resolution_chapter_id,
            ):
                if chapter_id is not None and chapter_id not in chapter_ids:
                    raise ValueError("foreshadowing chapter reference mismatch")
        plot_node_ids = {node.id for node in package.plot_nodes}
        foreshadowing_link_keys = set()
        for foreshadowing_link in package.foreshadowing_links:
            foreshadowing_link_key = (
                foreshadowing_link.foreshadowing_id, foreshadowing_link.target_type, foreshadowing_link.target_id,
            )
            target_ids = {
                "entity": entity_ids, "story_event": story_event_ids, "timeline": story_timeline_ids,
                "plot_node": plot_node_ids, "plot_line": plot_line_ids,
            }[foreshadowing_link.target_type]
            if package.version < 28 and foreshadowing_link.target_type in ("plot_node", "plot_line"):
                raise ValueError("plot foreshadowing links require backup v28")
            if (
                foreshadowing_link.foreshadowing_id not in foreshadowing_ids
                or foreshadowing_link.target_id not in target_ids
                or foreshadowing_link_key in foreshadowing_link_keys
            ):
                raise ValueError("foreshadowing link ownership mismatch")
            foreshadowing_link_keys.add(foreshadowing_link_key)
        character_ids = {entity.id for entity in package.entities if entity.kind == "角色"}
        character_state_ids = set()
        for state in package.character_states:
            if state.character_id not in character_ids or state.character_id in character_state_ids:
                raise ValueError("character state ownership mismatch")
            character_state_ids.add(state.character_id)
            for entity_id in (state.location_entity_id, state.faction_entity_id, state.recent_event_entity_id):
                if entity_id is not None and entity_id not in entity_ids:
                    raise ValueError("character state entity reference mismatch")
            for chapter_id in (state.trigger_chapter_id, state.next_appearance_chapter_id):
                if chapter_id is not None and chapter_id not in chapter_ids:
                    raise ValueError("character state chapter reference mismatch")
            variable_keys = [variable.key for variable in state.variables]
            if len(variable_keys) != len(set(variable_keys)):
                raise ValueError("duplicate character state variable")
        knowledge_ids = set()
        for knowledge in package.character_knowledge:
            if knowledge.character_id not in character_ids or knowledge.id in knowledge_ids:
                raise ValueError("character knowledge ownership mismatch")
            knowledge_ids.add(knowledge.id)
            if bool(knowledge.target_type) != bool(knowledge.target_id):
                raise ValueError("character knowledge target mismatch")
            if knowledge.target_type == "entity" and knowledge.target_id not in entity_ids:
                raise ValueError("character knowledge entity reference mismatch")
            if knowledge.target_type == "chapter" and knowledge.target_id not in chapter_ids:
                raise ValueError("character knowledge chapter reference mismatch")
            if knowledge.source_chapter_id is not None and knowledge.source_chapter_id not in chapter_ids:
                raise ValueError("character knowledge source chapter mismatch")
        appearance_ids = set()
        for appearance in package.character_appearances:
            if appearance.character_id not in character_ids or appearance.id in appearance_ids:
                raise ValueError("character appearance ownership mismatch")
            appearance_ids.add(appearance.id)
            if appearance.chapter_id is not None and appearance.chapter_id not in chapter_ids:
                raise ValueError("character appearance chapter reference mismatch")
            if appearance.event_entity_id is not None and appearance.event_entity_id not in entity_ids:
                raise ValueError("character appearance event reference mismatch")
            if not appearance.chapter_id and not appearance.story_time:
                raise ValueError("character appearance has no anchor")
        relationship_ids = set()
        for character_relationship in package.character_relationships:
            if character_relationship.novel_id != source_id or character_relationship.id in relationship_ids:
                raise ValueError("character relationship ownership mismatch")
            relationship_ids.add(character_relationship.id)
            if (
                character_relationship.left_character_id not in character_ids
                or character_relationship.right_character_id not in character_ids
            ):
                raise ValueError("character relationship endpoint mismatch")
            if character_relationship.left_character_id == character_relationship.right_character_id:
                raise ValueError("character relationship self reference")
            if character_relationship.event_entity_id is not None and character_relationship.event_entity_id not in entity_ids:
                raise ValueError("character relationship event reference mismatch")
            if character_relationship.status == "historical" and not character_relationship.end_story_time.strip():
                raise ValueError("historical relationship has no end time")
            if character_relationship.status == "active" and character_relationship.end_story_time:
                raise ValueError("active relationship has an end time")
        domain_models: dict[str, type[
            BackupCharacterState | BackupCharacterKnowledge | BackupCharacterAppearance | BackupCharacterRelationship
        ]] = {
            "state": BackupCharacterState,
            "knowledge": BackupCharacterKnowledge,
            "appearance": BackupCharacterAppearance,
            "relationship": BackupCharacterRelationship,
        }
        domain_version_keys = set()
        for domain_version in package.character_domain_versions:
            if domain_version.character_id not in character_ids:
                raise ValueError("character domain version ownership mismatch")
            domain_version_key = (
                domain_version.character_id, domain_version.record_type, domain_version.record_id, domain_version.revision,
            )
            if domain_version_key in domain_version_keys:
                raise ValueError("duplicate character domain version")
            domain_version_keys.add(domain_version_key)
            domain_snapshot = domain_models[domain_version.record_type].model_validate(domain_version.snapshot)
            if domain_snapshot.id != domain_version.record_id or domain_snapshot.revision != domain_version.revision:
                raise ValueError("character domain version snapshot mismatch")
            if isinstance(domain_snapshot, BackupCharacterRelationship):
                if domain_snapshot.novel_id != source_id or domain_version.character_id not in (
                    domain_snapshot.left_character_id, domain_snapshot.right_character_id,
                ):
                    raise ValueError("character relationship version ownership mismatch")
                if (
                    domain_snapshot.left_character_id not in character_ids
                    or domain_snapshot.right_character_id not in character_ids
                ):
                    raise ValueError("character relationship version endpoint mismatch")
            elif domain_snapshot.character_id != domain_version.character_id:
                raise ValueError("character domain snapshot ownership mismatch")
        suggestion_ids = set()
        for suggestion in package.character_state_suggestions:
            if suggestion.character_id not in character_ids or suggestion.id in suggestion_ids:
                raise ValueError("character state suggestion ownership mismatch")
            suggestion_ids.add(suggestion.id)
            for field in ("location_entity_id", "faction_entity_id", "recent_event_entity_id"):
                if suggestion.changes.get(field) is not None and suggestion.changes[field] not in entity_ids:
                    raise ValueError("character state suggestion entity reference mismatch")
            for field in ("trigger_chapter_id", "next_appearance_chapter_id"):
                if suggestion.changes.get(field) is not None and suggestion.changes[field] not in historical_chapter_ids:
                    raise ValueError("character state suggestion chapter reference mismatch")
        _validate_map_bindings(package.world_maps, source_id, entity_ids, chapter_ids)
        _validate_map_versions(package.world_maps, package.world_map_versions, source_id)
        _validate_plot_graph(package.plot_nodes, package.plot_edges, source_id)
        _validate_plot_history(
            package.plot_node_versions, package.plot_edge_versions, package.plot_nodes, package.plot_edges,
            source_id, package.version,
        )
        _validate_plot_lines(package.plot_lines, package.plot_node_lines, package.plot_nodes, source_id)
        _validate_plot_line_history(package.plot_line_versions, package.plot_lines, source_id)
        _validate_plot_node_references(
            package.plot_node_references, package.plot_nodes, package.entities,
            package.chapters, package.story_events, package.story_timelines,
            package.foreshadowings, source_id,
        )
        ids = [source_id]
        ids.extend(chapter.id for chapter in package.chapters)
        ids.extend(snapshot.id for snapshot in package.snapshots)
        ids.extend(version.id for version in package.chapter_versions)
        ids.extend(entity.id for entity in package.entities)
        ids.extend(version.id for version in package.entity_versions)
        ids.extend(note.id for note in package.notes)
        ids.extend(state.id for state in package.character_states)
        ids.extend(item.id for item in package.character_knowledge)
        ids.extend(item.id for item in package.character_appearances)
        ids.extend(item.id for item in package.character_relationships)
        ids.extend(version.id for version in package.character_domain_versions)
        ids.extend(item.id for item in package.character_state_suggestions)
        ids.extend(item.id for item in package.world_maps)
        ids.extend(item.id for item in package.world_map_versions)
        ids.extend(item.id for item in package.world_rule_evidence)
        ids.extend(item.id for item in package.story_events)
        ids.extend(item.id for item in package.story_timelines)
        ids.extend(item.id for item in package.plot_nodes)
        ids.extend(item.id for item in package.plot_lines)
        ids.extend(item.id for item in package.plot_node_references)
        ids.extend(item.id for item in package.plot_edges)
        ids.extend(version.id for version in package.plot_node_versions)
        ids.extend(version.id for version in package.plot_edge_versions)
        ids.extend(version.id for version in package.plot_line_versions)
        ids.extend(item.id for item in package.foreshadowings)
        ids.extend(item.id for item in package.chapter_archives)
        ids.extend(item.id for item in package.volumes)
        ids.extend(item.id for item in package.research_documents)
        ids.extend(item.id for item in package.research_citations)
        ids.extend(item.id for item in package.story_branches)
        ids.extend(item.id for item in package.decision_records)
        ids.extend(item.id for item in package.blueprints)
        ids.extend(item.id for item in package.agent_profiles)
        ids.extend(item.id for item in package.agent_placeholders)
        ids.extend(item.id for item in package.agent_teams)
        ids.extend(item.id for item in package.workflows)
        if len(set(ids)) != len(ids):
            raise ValueError("duplicate record id")
        record_types = _history_target_types(package, ids)
        if package.version >= 22:
            if export_connection is not None:
                _export_orphan_targets(export_connection, package, record_types, volume_groups)
            validate_research_volumes(package, record_types, volume_groups)
        if package.story_branches or package.story_branch_versions:
            validate_branches(package, record_types)
        if package.decision_records or package.decision_links:
            validate_decisions(package, record_types, export_connection)
        validate_blueprints(package.blueprints, source_id)
        validate_agents(package)
        if package.novel.custom_fields and type_data is None:
            raise ValueError("missing project type schema")
        clean_custom_fields = {}
        relation_fields = set()
        if type_data is not None:
            schema = [field.model_dump() for field in type_data.fields]
            clean_custom_fields = validate_legacy_custom_fields(schema, package.novel.custom_fields)
            relation_fields = {field.key for field in type_data.fields if field.type == "relation"}
            valid_relations = {source_id, *(entity.id for entity in package.entities)}
            for field_name in relation_fields:
                value = clean_custom_fields.get(field_name)
                if value is not None and value not in valid_relations:
                    raise ValueError("relation points outside this project")
        return package, type_data, clean_custom_fields, relation_fields
    except HTTPException as error:
        raise HTTPException(422, "备份包中的自定义字段无效或关联目标不属于本作品。") from error
    except (TypeError, ValueError, ValidationError) as error:
        raise HTTPException(422, "备份包格式无效，或包含跨作品关联。") from error


def restore_backup(connection, document):
    package, type_data, custom_fields, relation_fields = _validated_package(document)
    required_tables = {"novels", "chapters", "snapshots", "entities", "notes"}
    if not required_tables.issubset({
        row["name"] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }):
        raise HTTPException(503, "作品数据迁移尚未完成，暂时无法恢复。")
    if (package.version >= 19 or package.chapter_archives) and not _table_exists(connection, "chapter_deletion_archives"):
        raise HTTPException(503, "章节归档迁移尚未完成，暂时无法恢复此备份。")
    character_tables = {
        "character_states", "character_knowledge", "character_appearances",
        "character_relationships", "character_domain_versions",
        "character_state_suggestions",
    }
    has_character_data = any((
        package.character_states, package.character_knowledge, package.character_appearances,
        package.character_relationships, package.character_domain_versions,
        package.character_state_suggestions,
    ))
    if (package.version >= 6 or has_character_data) and any(
        not _table_exists(connection, table) for table in character_tables
    ):
        raise HTTPException(503, "人物领域迁移尚未完成，暂时无法恢复此备份。")
    if package.chapter_versions and not _table_exists(connection, "chapter_versions"):
        raise HTTPException(503, "章节版本迁移尚未完成，暂时无法恢复此备份。")
    if (package.version >= 9 or package.world_maps) and not _table_exists(connection, "world_maps"):
        raise HTTPException(503, "世界地图迁移尚未完成，暂时无法恢复此备份。")
    if (package.version >= 10 or package.world_map_versions) and not _table_exists(connection, "world_map_versions"):
        raise HTTPException(503, "世界地图历史迁移尚未完成，暂时无法恢复此备份。")
    if (package.version >= 11 or package.world_rule_evidence) and not _table_exists(connection, "world_rule_evidence"):
        raise HTTPException(503, "世界规则证据迁移尚未完成，暂时无法恢复此备份。")
    story_tables = {
        "story_events", "story_event_references", "story_timelines",
        "story_timeline_events",
    }
    has_story_data = any((
        package.story_events, package.story_event_references, package.story_timelines,
        package.story_timeline_events,
    ))
    if (package.version >= 12 or has_story_data) and any(
        not _table_exists(connection, table) for table in story_tables
    ):
        raise HTTPException(503, "故事时间线迁移尚未完成，暂时无法恢复此备份。")
    if (package.version >= 13 or package.foreshadowings or package.foreshadowing_links) and any(
        not _table_exists(connection, table) for table in ("foreshadowings", "foreshadowing_links")
    ):
        raise HTTPException(503, "伏笔管理迁移尚未完成，暂时无法恢复此备份。")
    if (package.version >= 14 or package.plot_nodes or package.plot_edges) and any(
        not _table_exists(connection, table) for table in ("story_plot_nodes", "story_plot_edges")
    ):
        raise HTTPException(503, "剧情图迁移尚未完成，暂时无法恢复此备份。")
    if (package.version >= 15 or package.plot_node_references) and not _table_exists(connection, "story_plot_node_references"):
        raise HTTPException(503, "剧情图关联迁移尚未完成，暂时无法恢复此备份。")
    if (package.version >= 16 or any(item.condition_json is not None for item in package.plot_edges)) and "condition_json" not in _columns(connection, "story_plot_edges"):
        raise HTTPException(503, "剧情图条件迁移尚未完成，暂时无法恢复此备份。")
    if (package.version >= 20 or package.plot_lines or package.plot_node_lines) and any(
        not _table_exists(connection, table) for table in ("story_plot_lines", "story_plot_node_lines")
    ):
        raise HTTPException(503, "剧情线迁移尚未完成，暂时无法恢复此备份。")
    if (package.version >= 21 or package.plot_node_versions or package.plot_edge_versions) and any(
        not _table_exists(connection, table) for table in ("story_plot_node_versions", "story_plot_edge_versions")
    ):
        raise HTTPException(503, "剧情图历史迁移尚未完成，暂时无法恢复此备份。")
    if (package.version >= 29 or package.plot_line_versions) and not _table_exists(connection, "story_plot_line_versions"):
        raise HTTPException(503, "剧情线历史迁移尚未完成，暂时无法恢复此备份。")
    if package.version >= 22 and any(not _table_exists(connection, table) for table in RESEARCH_VOLUME_TABLES):
        raise HTTPException(503, "分卷或研究资料迁移尚未完成，暂时无法恢复此备份。")
    if package.version >= 23 and any(not _table_exists(connection, table) for table in BRANCH_TABLES):
        raise HTTPException(503, "实验分支迁移尚未完成，暂时无法恢复此备份。")
    if package.version >= 24 and any(not _table_exists(connection, table) for table in DECISION_TABLES):
        raise HTTPException(503, "创作决策迁移尚未完成，暂时无法恢复此备份。")
    if package.version >= 25 and not _table_exists(connection, "story_plot_levels"):
        raise HTTPException(503, "剧情等级迁移尚未完成，暂时无法恢复此备份。")
    if package.version >= 27 and not _table_exists(connection, "book_blueprints"):
        raise HTTPException(503, "整书蓝图迁移尚未完成，暂时无法恢复此备份。")
    if package.version >= 31 and any(not _table_exists(connection, table) for table in AGENT_TABLES):
        raise HTTPException(503, "Agent 或工作流迁移尚未完成，暂时无法恢复此备份。")
    if (package.version >= 26 or package.plot_nodes or package.plot_node_versions) and not (
        PlotNodeNotes.model_fields.keys() <= _columns(connection, "story_plot_nodes")
    ):
        raise HTTPException(503, "剧情节点备注迁移尚未完成，暂时无法恢复此备份。")
    novel_columns = _columns(connection, "novels")
    if type_data is not None and (
        not {"project_type_id", "custom_fields"}.issubset(novel_columns)
        or not _table_exists(connection, "project_types")
    ):
        raise HTTPException(503, "自定义作品模板迁移尚未完成，暂时无法恢复。")
    novel_id = _new_id("novel")
    id_map = {package.novel.id: novel_id}
    id_map.update({item.id: _new_id("chapter") for item in package.chapters})
    id_map.update({item.id: _new_id("snapshot") for item in package.snapshots})
    id_map.update({item.id: _new_id("chapter-version") for item in package.chapter_versions})
    id_map.update({item.id: _new_id("entity") for item in package.entities})
    id_map.update({item.id: _new_id("entity-version") for item in package.entity_versions})
    id_map.update({item.id: _new_id("note") for item in package.notes})
    id_map.update({item.id: _new_id("character-state") for item in package.character_states})
    id_map.update({item.id: _new_id("character-knowledge") for item in package.character_knowledge})
    id_map.update({item.id: _new_id("character-appearance") for item in package.character_appearances})
    id_map.update({item.id: _new_id("character-relationship") for item in package.character_relationships})
    id_map.update({item.id: _new_id("character-version") for item in package.character_domain_versions})
    id_map.update({item.id: _new_id("character-state-suggestion") for item in package.character_state_suggestions})
    id_map.update({item.id: _new_id("map") for item in package.world_maps})
    id_map.update({item.id: _new_id("map-version") for item in package.world_map_versions})
    id_map.update({item.id: _new_id("rule-evidence") for item in package.world_rule_evidence})
    id_map.update({item.id: _new_id("story-event") for item in package.story_events})
    id_map.update({item.id: _new_id("story-timeline") for item in package.story_timelines})
    id_map.update({item.id: _new_id("plot-node") for item in package.plot_nodes})
    id_map.update({item.id: _new_id("plot-line") for item in package.plot_lines})
    id_map.update({item.id: _new_id("plot-reference") for item in package.plot_node_references})
    id_map.update({item.id: _new_id("plot-edge") for item in package.plot_edges})
    id_map.update({item.id: _new_id("foreshadowing") for item in package.foreshadowings})
    id_map.update({item.id: _new_id("volume") for item in package.volumes})
    id_map.update({item.id: _new_id("research") for item in package.research_documents})
    id_map.update({item.id: _new_id("citation") for item in package.research_citations})
    id_map.update({item.id: _new_id("branch") for item in package.story_branches})
    id_map.update({item.id: _new_id("decision") for item in package.decision_records})
    id_map.update({item.id: _new_id("blueprint") for item in package.blueprints})
    for version in package.plot_node_versions:
        id_map.setdefault(version.node_id, _new_id("plot-node"))
        id_map[version.id] = _new_id("plot-node-version")
    for version in package.plot_edge_versions:
        id_map.setdefault(version.edge_id, _new_id("plot-edge"))
        id_map[version.id] = _new_id("plot-edge-version")
    for version in package.plot_line_versions:
        id_map.setdefault(version.line_id, _new_id("plot-line"))
        id_map[version.id] = _new_id("plot-line-version")
    for archive in package.chapter_archives:
        id_map.setdefault(archive.id, _new_id("chapter-archive"))
        id_map.setdefault(archive.original_chapter_id, _new_id("chapter"))
        for version in archive.archive.get("versions", []):
            id_map.setdefault(version["id"], _new_id("chapter-version"))
        for snapshot in archive.archive.get("snapshots", []):
            id_map.setdefault(snapshot["id"], _new_id("snapshot"))
        references = archive.archive.get("references", {})
        for evidence in references.get("world_rule_evidence", []):
            id_map.setdefault(evidence["id"], _new_id("rule-evidence"))
        for reference in references.get("plot_node_references", []):
            id_map.setdefault(reference["id"], _new_id("plot-reference"))
    for version in package.character_domain_versions:
        if version.record_id not in id_map:
            prefix = {
                "state": "character-state",
                "knowledge": "character-knowledge",
                "appearance": "character-appearance",
                "relationship": "character-relationship",
            }[version.record_type]
            id_map[version.record_id] = _new_id(prefix)
    branch_targets = branch_references(package)
    for identifier, kind in branch_targets.items():
        _mapped_backup_reference(id_map, identifier, f"archived-branch-{kind}")
    for field_name in relation_fields:
        if field_name in custom_fields:
            custom_fields[field_name] = id_map[custom_fields[field_name]]
    stamp = datetime.now(timezone.utc).isoformat()
    type_id = None
    connection.execute("SAVEPOINT restore_project_backup")
    try:
        if type_data is not None:
            type_id = _new_id("type")
            type_name = _unique_legacy_type_name(connection, type_data.name)
            connection.execute(
                "INSERT INTO project_types (id,name,description,schema_json,revision,archived,builtin,created_at,updated_at) VALUES (?,?,?,?,1,0,0,?,?)",
                (type_id, type_name, type_data.description,
                 json.dumps([field.model_dump() for field in type_data.fields], ensure_ascii=False), stamp, stamp),
            )
        novel_values = {
            "id": novel_id,
            "title": _restore_title(package.novel.title),
            "subtitle": package.novel.subtitle,
            "description": package.novel.description,
            "genre": package.novel.genre,
            "cover": package.novel.cover,
            "target": package.novel.target,
            "status": package.novel.status,
            "archived": 0,
            "created_at": stamp,
            "updated_at": stamp,
        }
        if "project_type_id" in novel_columns:
            novel_values["project_type_id"] = type_id
        if "custom_fields" in novel_columns:
            novel_values["custom_fields"] = json.dumps(custom_fields, ensure_ascii=False, allow_nan=False)
        insert_columns = [key for key in novel_values if key in novel_columns]
        connection.execute(
            f"INSERT INTO novels ({','.join(insert_columns)}) VALUES ({','.join('?' for _ in insert_columns)})",
            tuple(novel_values[key] for key in insert_columns),
        )
        for chapter in package.chapters:
            connection.execute(
                "INSERT INTO chapters (id,novel_id,title,content,status,position,revision,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                (id_map[chapter.id], novel_id, chapter.title, chapter.content, chapter.status,
                 chapter.position, chapter.revision, chapter.created_at, chapter.updated_at),
            )
        for version in package.chapter_versions:
            connection.execute(
                "INSERT INTO chapter_versions (id,chapter_id,revision,title,content,status,source,summary,label,created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (id_map[version.id], id_map[version.chapter_id], version.revision, version.title,
                 version.content, version.status, version.source, version.summary, version.label, version.created_at),
            )
        for snapshot in package.snapshots:
            connection.execute(
                "INSERT INTO snapshots (id,chapter_id,title,content,created_at) VALUES (?,?,?,?,?)",
                (id_map[snapshot.id], id_map[snapshot.chapter_id], snapshot.title,
                 snapshot.content, snapshot.created_at),
            )
        entity_columns = _columns(connection, "entities")
        for entity in package.entities:
            relationships = [
                relationship.model_dump() | {"target_id": id_map[relationship.target_id]}
                for relationship in entity.relationships
            ]
            rule = entity.rule.model_dump() if entity.rule else None
            if rule:
                rule["related_rule_ids"] = [id_map[rule_id] for rule_id in rule["related_rule_ids"]]
                if rule["first_chapter_id"]:
                    rule["first_chapter_id"] = id_map[rule["first_chapter_id"]]
            ocean = entity.ocean.model_dump(mode="json") if entity.ocean else None
            if ocean:
                for trait in ocean.values():
                    if isinstance(trait, dict) and trait.get("chapter_id"):
                        trait["chapter_id"] = id_map[trait["chapter_id"]]
            entity_values = {
                "id": id_map[entity.id],
                "novel_id": novel_id,
                "name": entity.name,
                "kind": entity.kind,
                "content": entity.content,
                "created_at": entity.created_at,
                "status": entity.status,
                "tags_json": json.dumps(entity.tags, ensure_ascii=False),
                "scope": entity.scope,
                "relationships_json": json.dumps(relationships, ensure_ascii=False),
                "notes": entity.notes,
                "rule_json": json.dumps(rule, ensure_ascii=False) if rule else None,
                "character_profile_json": json.dumps(entity.character_profile.model_dump(mode="json"), ensure_ascii=False) if entity.character_profile else None,
                "jung_json": json.dumps(entity.jung.model_dump(mode="json"), ensure_ascii=False) if entity.jung else None,
                "bazi_json": json.dumps(entity.bazi.model_dump(mode="json"), ensure_ascii=False) if entity.bazi else None,
                "ocean_json": json.dumps(ocean, ensure_ascii=False) if ocean else None,
                "revision": entity.revision,
                "rule_revision": entity.rule_revision,
                "updated_at": entity.updated_at or entity.created_at,
            }
            columns = [key for key in entity_values if key in entity_columns]
            connection.execute(
                f"INSERT INTO entities ({','.join(columns)}) VALUES ({','.join('?' for _ in columns)})",
                tuple(entity_values[key] for key in columns),
            )
        if package.entity_versions and _table_exists(connection, "entity_versions"):
            for version in package.entity_versions:
                snapshot = version.snapshot.model_dump(mode="json")
                snapshot["id"] = id_map[snapshot["id"]]
                snapshot["novel_id"] = novel_id
                if isinstance(snapshot.get("relationships"), list):
                    snapshot["relationships"] = [
                        relationship | {"target_id": id_map.get(relationship["target_id"], relationship["target_id"])}
                        for relationship in snapshot["relationships"]
                    ]
                if isinstance(snapshot.get("rule"), dict):
                    snapshot["rule"]["related_rule_ids"] = [
                        id_map.get(rule_id, rule_id)
                        for rule_id in snapshot["rule"].get("related_rule_ids", [])
                    ]
                    first_chapter_id = snapshot["rule"].get("first_chapter_id")
                    if first_chapter_id:
                        snapshot["rule"]["first_chapter_id"] = id_map.get(first_chapter_id, first_chapter_id)
                if isinstance(snapshot.get("ocean"), dict):
                    for trait in snapshot["ocean"].values():
                        if isinstance(trait, dict) and trait.get("chapter_id"):
                            trait["chapter_id"] = id_map.get(trait["chapter_id"], trait["chapter_id"])
                connection.execute(
                    "INSERT INTO entity_versions (id,entity_id,revision,snapshot_json,created_at) VALUES (?,?,?,?,?)",
                    (id_map[version.id], id_map[version.entity_id], version.revision,
                     json.dumps(snapshot, ensure_ascii=False), version.created_at),
                )
        for item in package.world_rule_evidence:
            rule_snapshot = item.rule_snapshot.model_dump()
            rule_snapshot["rule"]["related_rule_ids"] = [
                _mapped_backup_reference(id_map, rule_id, "archived-rule")
                for rule_id in rule_snapshot["rule"]["related_rule_ids"]
            ]
            if rule_snapshot["rule"]["first_chapter_id"]:
                rule_snapshot["rule"]["first_chapter_id"] = _mapped_backup_reference(
                    id_map, rule_snapshot["rule"]["first_chapter_id"], "archived-chapter"
                )
            connection.execute(
                "INSERT INTO world_rule_evidence (id,entity_id,chapter_id,rule_revision,chapter_revision,excerpt,quote_start,quote_end,evidence_type,note,rule_snapshot_json,created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    id_map[item.id], id_map[item.entity_id], id_map[item.chapter_id],
                    item.rule_revision, item.chapter_revision, item.excerpt, item.quote_start,
                    item.quote_end, item.evidence_type, item.note,
                    json.dumps(rule_snapshot, ensure_ascii=False, sort_keys=True), item.created_at,
                ),
            )
        for state in package.character_states:
            connection.execute(
                "INSERT INTO character_states (id,character_id,location_entity_id,story_time,trigger_chapter_id,faction_entity_id,action,goal,mental_state,recent_event_entity_id,next_appearance_chapter_id,variables_json,revision,updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    id_map[state.id], id_map[state.character_id],
                    _mapped_backup_reference(id_map, state.location_entity_id, "entity"),
                    state.story_time,
                    _mapped_backup_reference(id_map, state.trigger_chapter_id, "chapter"),
                    _mapped_backup_reference(id_map, state.faction_entity_id, "entity"),
                    state.action, state.goal, state.mental_state,
                    _mapped_backup_reference(id_map, state.recent_event_entity_id, "entity"),
                    _mapped_backup_reference(id_map, state.next_appearance_chapter_id, "chapter"),
                    json.dumps([item.model_dump() for item in state.variables], ensure_ascii=False),
                    state.revision, state.updated_at,
                ),
            )
        for item in package.character_knowledge:
            target_prefix = "entity" if item.target_type == "entity" else "chapter"
            connection.execute(
                "INSERT INTO character_knowledge (id,character_id,title,description,awareness,certainty,target_type,target_id,source_chapter_id,story_time,reason,revision,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    id_map[item.id], id_map[item.character_id], item.title, item.description,
                    item.awareness, item.certainty, item.target_type,
                    _mapped_backup_reference(id_map, item.target_id, target_prefix),
                    _mapped_backup_reference(id_map, item.source_chapter_id, "chapter"),
                    item.story_time, item.reason, item.revision, item.created_at, item.updated_at,
                ),
            )
        for item in package.character_appearances:
            connection.execute(
                "INSERT INTO character_appearances (id,character_id,chapter_id,event_entity_id,story_time,appearance_type,role_in_scene,summary,revision,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (
                    id_map[item.id], id_map[item.character_id],
                    _mapped_backup_reference(id_map, item.chapter_id, "chapter"),
                    _mapped_backup_reference(id_map, item.event_entity_id, "entity"),
                    item.story_time, item.appearance_type, item.role_in_scene, item.summary,
                    item.revision, item.created_at, item.updated_at,
                ),
            )
        for item in package.character_relationships:
            connection.execute(
                "INSERT INTO character_relationships (id,novel_id,left_character_id,right_character_id,relation_type,strength,is_public,left_perception,right_perception,start_story_time,end_story_time,change_reason,event_entity_id,status,revision,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    id_map[item.id], novel_id, id_map[item.left_character_id], id_map[item.right_character_id],
                    item.relation_type, item.strength, int(item.is_public), item.left_perception,
                    item.right_perception, item.start_story_time, item.end_story_time, item.change_reason,
                    _mapped_backup_reference(id_map, item.event_entity_id, "entity"), item.status,
                    item.revision, item.created_at, item.updated_at,
                ),
            )
        for version in package.character_domain_versions:
            snapshot = _remap_character_domain_snapshot(
                version.record_type, version.snapshot, id_map, novel_id
            )
            connection.execute(
                "INSERT INTO character_domain_versions (id,character_id,record_type,record_id,revision,snapshot_json,reason,created_at) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (
                    id_map[version.id], id_map[version.character_id], version.record_type,
                    id_map[version.record_id], version.revision,
                    json.dumps(snapshot, ensure_ascii=False, allow_nan=False), version.reason,
                    version.created_at,
                ),
            )
        for item in package.character_state_suggestions:
            changes = dict(item.changes)
            for field in ("location_entity_id", "faction_entity_id", "recent_event_entity_id"):
                if changes.get(field):
                    changes[field] = _mapped_backup_reference(id_map, changes[field], "entity")
            for field in ("trigger_chapter_id", "next_appearance_chapter_id"):
                if changes.get(field):
                    changes[field] = _mapped_backup_reference(id_map, changes[field], "chapter")
            connection.execute(
                "INSERT INTO character_state_suggestions (id,character_id,run_id,base_revision,changes_json,reason,evidence,status,applied_revision,created_at,updated_at) "
                "VALUES (?,?,NULL,?,?,?,?,?,?,?,?)",
                (
                    id_map[item.id], id_map[item.character_id], item.base_revision,
                    json.dumps(changes, ensure_ascii=False, allow_nan=False), item.reason,
                    item.evidence, item.status, item.applied_revision, item.created_at, item.updated_at,
                ),
            )
        map_layer_ids: dict[str, dict[str, str]] = {}
        map_object_ids: dict[str, dict[str, str]] = {}
        archived_map_ids = {
            ("entity" if kind == "character" else "chapter", identifier): id_map[identifier]
            for identifier, kind in branch_targets.items() if kind in ("chapter", "character")
        }
        map_entity_ids = {item.id for item in package.entities}
        map_chapter_ids = {item.id for item in package.chapters} | {
            item.original_chapter_id for item in package.chapter_archives
        }
        for world_map in package.world_maps:
            map_layer_ids[world_map.id] = {}
            map_object_ids[world_map.id] = {}
            map_document = _remap_map_document(
                world_map.document, id_map, map_layer_ids[world_map.id], map_object_ids[world_map.id],
                map_entity_ids, map_chapter_ids, archived_map_ids,
            )
            connection.execute(
                "INSERT INTO world_maps (id,novel_id,name,document_json,revision,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (id_map[world_map.id], novel_id, world_map.name,
                 json.dumps(map_document, ensure_ascii=False, allow_nan=False),
                 world_map.revision, world_map.created_at, world_map.updated_at),
            )
        for version in package.world_map_versions:
            map_document = _remap_map_document(
                version.document, id_map, map_layer_ids[version.map_id], map_object_ids[version.map_id],
                map_entity_ids, map_chapter_ids, archived_map_ids,
            )
            connection.execute(
                "INSERT INTO world_map_versions (id,map_id,novel_id,name,document_json,revision,source,restored_from_revision,created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (id_map[version.id], id_map[version.map_id], novel_id, version.name,
                 json.dumps(map_document, ensure_ascii=False, allow_nan=False), version.revision,
                 version.source, version.restored_from_revision, version.created_at),
            )
        for item in package.story_events:
            connection.execute(
                "INSERT INTO story_events (id,novel_id,title,description,world_time,narrative_time,author_time,narrative_mode,world_time_order,narrative_order,revision,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    id_map[item.id], novel_id, item.title, item.description, item.world_time,
                    item.narrative_time, item.author_time, item.narrative_mode, item.world_time_order,
                    item.narrative_order, item.revision, item.created_at, item.updated_at,
                ),
            )
        for item in package.story_timelines:
            connection.execute(
                "INSERT INTO story_timelines (id,novel_id,name,kind,scope_id,description,revision,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    id_map[item.id], novel_id, item.name, item.kind,
                    id_map[item.scope_id] if item.scope_id is not None else None,
                    item.description, item.revision, item.created_at, item.updated_at,
                ),
            )
        for item in package.story_event_references:
            connection.execute(
                "INSERT INTO story_event_references (event_id,novel_id,target_type,target_id,relation,evidence) "
                "VALUES (?,?,?,?,?,?)",
                (
                    id_map[item.event_id], novel_id, item.target_type, id_map[item.target_id],
                    item.relation, item.evidence,
                ),
            )
        for item in package.story_timeline_events:
            connection.execute(
                "INSERT INTO story_timeline_events (timeline_id,novel_id,event_id,position) "
                "VALUES (?,?,?,?)",
                (id_map[item.timeline_id], novel_id, id_map[item.event_id], item.position),
            )
        for item in package.plot_nodes:
            connection.execute(
                "INSERT INTO story_plot_nodes (id,novel_id,title,summary,kind,level,position_json,status,revision,created_at,updated_at,"
                "author_notes,agent_notes,plot_logic,creative_intent) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    id_map[item.id], novel_id, item.title, item.summary, item.kind, item.level,
                    item.position_json, item.status, item.revision, item.created_at, item.updated_at,
                    item.author_notes, item.agent_notes, item.plot_logic, item.creative_intent,
                ),
            )
        for item in package.plot_lines:
            connection.execute(
                "INSERT INTO story_plot_lines (id,novel_id,name,kind,description,color,position,revision,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    id_map[item.id], novel_id, item.name, item.kind, item.description,
                    item.color, item.position, item.revision, item.created_at, item.updated_at,
                ),
            )
        for item in package.plot_node_lines:
            connection.execute(
                "INSERT INTO story_plot_node_lines (node_id,plot_line_id,novel_id,created_at) "
                "VALUES (?,?,?,?)",
                (
                    id_map[item.node_id], id_map[item.plot_line_id], novel_id, item.created_at,
                ),
            )
        for item in package.plot_node_references:
            connection.execute(
                "INSERT INTO story_plot_node_references (id,node_id,novel_id,target_type,target_id,relation,evidence,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    id_map[item.id], id_map[item.node_id], novel_id, item.target_type,
                    id_map[item.target_id], item.relation, item.evidence,
                    item.created_at, item.updated_at,
                ),
            )
        for item in package.plot_edges:
            connection.execute(
                "INSERT INTO story_plot_edges (id,novel_id,source,target,kind,condition,condition_json,revision,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    id_map[item.id], novel_id, id_map[item.source], id_map[item.target], item.kind,
                    item.condition, json.dumps(_remap_plot_condition(json.loads(item.condition_json), id_map), ensure_ascii=False, separators=(",", ":")) if item.condition_json else None,
                    item.revision, item.created_at, item.updated_at,
                ),
            )
        for record_type, versions in (
            ("node", package.plot_node_versions), ("edge", package.plot_edge_versions),
            ("line", package.plot_line_versions),
        ):
            for version in versions:
                connection.execute(
                    f"INSERT INTO story_plot_{record_type}_versions (id,{record_type}_id,novel_id,revision,snapshot_json,source,created_at) "
                    "VALUES (?,?,?,?,?,?,?)",
                    (
                        id_map[version.id], id_map[getattr(version, f"{record_type}_id")], novel_id,
                        version.revision, _remap_plot_snapshot(version.snapshot_json, record_type, id_map, novel_id),
                        version.source, version.created_at,
                    ),
                )
        for item in package.foreshadowings:
            connection.execute(
                "INSERT INTO foreshadowings (id,novel_id,title,description,setup_chapter_id,setup_paragraph,surface_meaning,true_meaning,planned_resolution_chapter_id,actual_resolution_chapter_id,status,importance,notes,revision,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    id_map[item.id], novel_id, item.title, item.description,
                    id_map[item.setup_chapter_id] if item.setup_chapter_id else None,
                    item.setup_paragraph, item.surface_meaning, item.true_meaning,
                    id_map[item.planned_resolution_chapter_id] if item.planned_resolution_chapter_id else None,
                    id_map[item.actual_resolution_chapter_id] if item.actual_resolution_chapter_id else None,
                    item.status, item.importance, item.notes, item.revision, item.created_at, item.updated_at,
                ),
            )
        for item in package.foreshadowing_links:
            connection.execute(
                "INSERT INTO foreshadowing_links (foreshadowing_id,novel_id,target_type,target_id,relation) VALUES (?,?,?,?,?)",
                (id_map[item.foreshadowing_id], novel_id, item.target_type, id_map[item.target_id], item.relation),
            )
        for note in package.notes:
            connection.execute(
                "INSERT INTO notes (id,novel_id,title,content,tag,color,created_at) VALUES (?,?,?,?,?,?,?)",
                (id_map[note.id], novel_id, note.title, note.content, note.tag, note.color, note.created_at),
            )
        for archive in package.chapter_archives:
            archived_content = _remap_chapter_archive(
                archive.archive, novel_id, id_map, map_layer_ids, map_object_ids,
                archived_map_ids, map_entity_ids, map_chapter_ids,
            )
            connection.execute(
                "INSERT INTO chapter_deletion_archives (id,novel_id,original_chapter_id,chapter_title,deleted_at,archive_json) "
                "VALUES (?,?,?,?,?,?)",
                (
                    id_map[archive.id], novel_id, id_map[archive.original_chapter_id],
                    archive.chapter_title, archive.deleted_at,
                    json.dumps(archived_content, ensure_ascii=False, separators=(",", ":")),
                ),
            )
        if package.version >= 22:
            for item in package.research_citations:
                _mapped_backup_reference(id_map, item.target_id, f"archived-research-{item.target_type}")
            restore_research_volumes(connection, package, novel_id, id_map)
        if package.story_branches:
            restore_branches(connection, package, novel_id, id_map)
        if package.decision_records:
            restore_decisions(connection, package, novel_id, id_map)
        restore_blueprints(connection, package.blueprints, novel_id, id_map)
        restore_agents(connection, package, novel_id, stamp, _new_id)
        if package.plot_levels:
            config = package.plot_levels
            connection.execute(
                "INSERT INTO story_plot_levels (novel_id,revision,levels_json,updated_at) VALUES (?,?,?,?)",
                (novel_id, config.revision, json.dumps(config.model_dump()["levels"], ensure_ascii=False,
                                                      separators=(",", ":")), config.updated_at),
            )
        _audit(connection, "backup.restored", novel_id, {
            "source_novel_id": package.novel.id,
            "project_type_id": type_id,
            "chapters": len(package.chapters), "snapshots": len(package.snapshots),
            "entities": len(package.entities), "notes": len(package.notes),
            "chapter_versions": len(package.chapter_versions),
            "chapter_archives": len(package.chapter_archives),
            "world_maps": len(package.world_maps),
            "world_map_versions": len(package.world_map_versions),
            "world_rule_evidence": len(package.world_rule_evidence),
            "story_events": len(package.story_events),
            "story_timelines": len(package.story_timelines),
            "plot_nodes": len(package.plot_nodes),
            "plot_lines": len(package.plot_lines),
            "plot_node_lines": len(package.plot_node_lines),
            "plot_node_references": len(package.plot_node_references),
            "plot_edges": len(package.plot_edges),
            "plot_node_versions": len(package.plot_node_versions),
            "plot_edge_versions": len(package.plot_edge_versions),
            "plot_line_versions": len(package.plot_line_versions),
            "foreshadowings": len(package.foreshadowings),
            "volumes": len(package.volumes),
            "research_documents": len(package.research_documents),
            "research_citations": len(package.research_citations),
            "story_branches": len(package.story_branches),
            "story_branch_versions": len(package.story_branch_versions),
            "decision_records": len(package.decision_records),
            "decision_links": len(package.decision_links),
            "blueprints": len(package.blueprints),
            **agent_counts(package),
            "plot_levels": len(package.plot_levels.levels) if package.plot_levels else 0,
            "character_records": len(package.character_states) + len(package.character_knowledge)
            + len(package.character_appearances) + len(package.character_relationships),
        })
        connection.execute("RELEASE SAVEPOINT restore_project_backup")
    except Exception:
        connection.execute("ROLLBACK TO SAVEPOINT restore_project_backup")
        connection.execute("RELEASE SAVEPOINT restore_project_backup")
        raise
    return {"id": novel_id, "title": _restore_title(package.novel.title)}


def parse_backup_document(raw_body):
    if len(raw_body) > MAX_BACKUP_BYTES:
        raise HTTPException(413, "备份包不能超过 10 MB。")
    try:
        document = json.loads(
            raw_body,
            object_pairs_hook=_unique_json_object,
            parse_constant=lambda _: (_ for _ in ()).throw(ValueError("invalid constant")),
        )
    except (UnicodeDecodeError, ValueError, TypeError, RecursionError) as error:
        raise HTTPException(422, "请求必须是有效的 JSON 备份包。") from error
    return document


def _unique_json_object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("duplicate JSON object key")
        value[key] = item
    return value


def _write_archive(files, stored=()):
    output = io.BytesIO()
    with zipfile.ZipFile(output, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for path, content in files.items():
            archive.writestr(path, content, compress_type=zipfile.ZIP_STORED if path in stored else None)
        oversized = {
            entry.filename for entry in archive.infolist()
            if entry.file_size > MAX_ARCHIVE_COMPRESSION_RATIO * entry.compress_size
        }
    return output.getvalue(), oversized


def build_archive(document):
    project_bytes = json.dumps(document, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    files = {"project.json": project_bytes}
    for index, chapter in enumerate(document["chapters"], start=1):
        slug = re.sub(r"[^\w-]+", "-", chapter["title"], flags=re.UNICODE).strip("-")[:40] or "chapter"
        path = f"chapters/{index:04d}-{slug}.md"
        files[path] = f"## {chapter['title']}\n\n{chapter['content']}\n".encode("utf-8")
    manifest = {
        "format": "novelos-project-archive",
        "schema_version": 1,
        "project_format": document["format"],
        "project_version": document["version"],
        "exported_at": document["exported_at"],
        "files": {
            path: {"size": len(content), "sha256": hashlib.sha256(content).hexdigest()}
            for path, content in files.items()
        },
    }
    files["manifest.json"] = json.dumps(manifest, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    content, oversized = _write_archive(files)
    if oversized:
        content, _ = _write_archive(files, oversized)
    if len(content) > MAX_BACKUP_BYTES:
        raise HTTPException(413, "ZIP 备份超过 10 MB 限制。")
    return content


def _safe_archive_path(name):
    if not isinstance(name, str) or not name or "\\" in name:
        return False
    path = PurePosixPath(name)
    return not path.is_absolute() and all(part not in ("", ".", "..") for part in name.split("/"))


def parse_archive_document(raw_body):
    if len(raw_body) > MAX_BACKUP_BYTES:
        raise HTTPException(413, "备份包不能超过 10 MB。")
    try:
        with zipfile.ZipFile(io.BytesIO(raw_body), mode="r") as archive:
            entries = archive.infolist()
            if not entries or len(entries) > MAX_ARCHIVE_FILES:
                raise ValueError("archive entry count")
            by_name = {}
            total_unpacked = 0
            for entry in entries:
                if not _safe_archive_path(entry.filename) or entry.is_dir() or entry.flag_bits & 1:
                    raise ValueError("unsafe archive entry")
                file_mode = (entry.external_attr >> 16) & 0o170000
                if file_mode == 0o120000:
                    raise ValueError("archive link entry")
                if entry.filename in by_name:
                    raise ValueError("duplicate archive entry")
                if entry.compress_size == 0 and entry.file_size > 0:
                    raise ValueError("invalid archive compression")
                if entry.compress_size and entry.file_size / entry.compress_size > MAX_ARCHIVE_COMPRESSION_RATIO:
                    raise ValueError("archive compression ratio")
                total_unpacked += entry.file_size
                if total_unpacked > MAX_ARCHIVE_UNPACKED_BYTES:
                    raise ValueError("archive expands beyond limit")
                by_name[entry.filename] = entry
            if "manifest.json" not in by_name:
                raise ValueError("missing archive manifest")
            manifest = json.loads(
                archive.read(by_name["manifest.json"]),
                object_pairs_hook=_unique_json_object,
            )
            if (not isinstance(manifest, dict)
                    or manifest.get("format") != "novelos-project-archive"
                    or manifest.get("schema_version") != 1
                    or not isinstance(manifest.get("files"), dict)):
                raise ValueError("invalid archive manifest")
            listed_paths = set(manifest["files"])
            if listed_paths | {"manifest.json"} != set(by_name) or "project.json" not in listed_paths:
                raise ValueError("archive file list mismatch")
            contents = {}
            for path, metadata in manifest["files"].items():
                if not _safe_archive_path(path) or not isinstance(metadata, dict):
                    raise ValueError("invalid manifest entry")
                content = archive.read(by_name[path])
                if (type(metadata.get("size")) is not int or metadata["size"] != len(content)
                        or not isinstance(metadata.get("sha256"), str)
                        or not hmac.compare_digest(metadata["sha256"], hashlib.sha256(content).hexdigest())):
                    raise ValueError("archive integrity check failed")
                contents[path] = content
            document = parse_backup_document(contents["project.json"])
            if (not isinstance(document, dict) or type(manifest.get("project_version")) is not int
                    or manifest.get("project_format") != document.get("format")
                    or manifest.get("project_version") != document.get("version")
                    or manifest.get("exported_at") != document.get("exported_at")):
                raise ValueError("manifest project metadata mismatch")
            return document
    except HTTPException:
        raise
    except (zipfile.BadZipFile, KeyError, TypeError, ValueError, json.JSONDecodeError, RuntimeError) as error:
        raise HTTPException(422, "ZIP 备份无效，或其 manifest/文件校验未通过。") from error


def _text_import_package(raw_body, format_name):
    try:
        text = raw_body.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise HTTPException(422, "文本导入文件必须使用 UTF-8 编码。") from error
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = text.splitlines()
    if format_name == "markdown":
        title_index = next((index for index, line in enumerate(lines) if re.match(r"^#\s+\S", line)), None)
        if title_index is None:
            title = "导入作品"
            content_start = 0
        else:
            title = re.sub(r"^#\s+", "", lines[title_index]).strip() or "导入作品"
            content_start = title_index + 1
        chapter_heads = [index for index in range(content_start, len(lines)) if re.match(r"^##\s+\S", lines[index])]
        description = "\n".join(lines[content_start:chapter_heads[0] if chapter_heads else len(lines)]).strip()
        description = re.sub(r"^(?:\s*---\s*\n)+|(?:\n\s*---\s*)+$", "", description).strip()
        sections = []
        for index, start in enumerate(chapter_heads):
            end = chapter_heads[index + 1] if index + 1 < len(chapter_heads) else len(lines)
            chapter_title = re.sub(r"^##\s+", "", lines[start]).strip() or f"第{index + 1}章"
            sections.append((chapter_title, "\n".join(lines[start + 1:end]).strip()))
        if not sections and description:
            sections = [("导入正文", description)]
            description = ""
    else:
        title = "导入作品"
        content_start = 0
        if lines and (match := re.fullmatch(r"《(.+?)》", lines[0].strip())):
            title = match.group(1).strip() or title
            content_start = 1
        chapter_heads = [index for index in range(content_start, len(lines)) if re.match(r"^【第\d+章：.+】$", lines[index].strip())]
        description = "\n".join(lines[content_start:chapter_heads[0] if chapter_heads else len(lines)]).strip()
        sections = []
        for index, start in enumerate(chapter_heads):
            end = chapter_heads[index + 1] if index + 1 < len(chapter_heads) else len(lines)
            chapter_title = re.sub(r"^【第\d+章：(.*)】$", r"\1", lines[start].strip()).strip()
            sections.append((chapter_title or f"第{index + 1}章", "\n".join(lines[start + 1:end]).strip()))
        if not sections and description:
            sections = [("导入正文", description)]
            description = ""
    title = title[:80].strip() or "导入作品"
    description = description[:2000]
    stamp = datetime.now(timezone.utc).isoformat()
    novel_id = _new_id("novel")
    chapters = []
    chapter_versions = []
    for index, (chapter_title, content) in enumerate(sections[:10_000]):
        if len(content) > 200_000:
            raise HTTPException(413, "单章文本超过 200,000 字符限制。")
        chapter_id = _new_id("chapter")
        chapter_title = chapter_title[:120].strip() or f"第{index + 1}章"
        chapters.append({
            "id": chapter_id, "novel_id": novel_id, "title": chapter_title,
            "content": content, "status": "写作中", "position": index,
            "revision": 1, "created_at": stamp, "updated_at": stamp,
        })
        chapter_versions.append({
            "id": _new_id("chapter-version"), "chapter_id": chapter_id,
            "revision": 1, "title": chapter_title, "content": content,
            "status": "写作中", "source": "import", "summary": f"从 {format_name.upper()} 导入",
            "label": None, "created_at": stamp,
        })
    return {
        "format": BACKUP_FORMAT, "version": BACKUP_VERSION, "exported_at": stamp,
        "project_type": None,
        "novel": {
            "id": novel_id, "title": title, "subtitle": "", "description": description,
            "genre": "其他", "cover": "moon", "target": 80000,
            "status": "写作中", "archived": False, "created_at": stamp,
            "updated_at": stamp, "custom_fields": {},
        },
        "chapters": chapters, "snapshots": [], "chapter_versions": chapter_versions,
        "entities": [], "entity_versions": [], "notes": [],
        "character_states": [], "character_knowledge": [], "character_appearances": [],
        "character_relationships": [], "character_domain_versions": [],
        "character_state_suggestions": [],
        "volumes": [], "research_documents": [], "research_citations": [],
        "story_branches": [], "story_branch_versions": [],
        "decision_records": [], "decision_links": [],
        "plot_levels": None,
        "blueprints": [],
        "agent_profiles": [], "agent_placeholders": [], "agent_teams": [], "workflows": [],
        "plot_line_versions": [],
    }


def parse_import_document(raw_body, content_type):
    if len(raw_body) > MAX_BACKUP_BYTES:
        raise HTTPException(413, "导入文件不能超过 10 MB。")
    if raw_body.startswith(b"PK\x03\x04") or content_type in ("application/zip", "application/x-zip-compressed"):
        return parse_archive_document(raw_body)
    if content_type == "application/json":
        return parse_backup_document(raw_body)
    if content_type in ("text/markdown", "text/x-markdown"):
        return _text_import_package(raw_body, "markdown")
    if content_type in ("text/plain", "application/octet-stream"):
        return _text_import_package(raw_body, "txt")
    raise HTTPException(415, "请选择 JSON、Markdown、TXT 或 ZIP 作品文件。")
