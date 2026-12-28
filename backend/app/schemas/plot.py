"""Request and response contracts for the directed story plot graph."""
import json
from typing import Annotated, Literal, Union
from unicodedata import category

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


PlotNodeKind = Literal["开端", "转折", "冲突", "揭示", "高潮", "伏笔", "回收", "结局", "线索", "自定义"]
PlotNodeLevel = Literal["S", "A", "B", "C", "D"]
PlotNodeStatus = Literal["草稿", "计划中", "进行中", "已完成", "搁置"]
PlotNodeNote = Annotated[str, Field(strict=True, max_length=4000, pattern=r"^[^\x00]*$")]
PlotEdgeKind = Literal["普通", "条件", "互斥", "平行", "自定义"]
PlotNodeReferenceTarget = Literal["entity", "chapter", "story_event", "timeline", "foreshadowing"]
PlotLineKind = Literal["主线", "人物线", "感情线", "阵营线", "悬疑线", "支线", "隐藏线", "自定义"]
PlotConditionField = Literal[
    "node.status", "node.kind", "node.level",
    "reference.exists", "reference.target_type", "reference.target_id",
    "story_event.world_time", "story_event.narrative_time",
]
PlotConditionValue = str | int | float | bool


DEFAULT_PLOT_LEVELS: dict[PlotNodeLevel, str] = {
    "S": "决定全书走向", "A": "重大转折", "B": "重要剧情", "C": "普通剧情", "D": "补充内容",
}


class PlotLevelDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    code: PlotNodeLevel
    name: str = Field(min_length=1, max_length=16)
    style: Literal["plain", "tinted", "outline"]

    @field_validator("name", mode="before")
    @classmethod
    def normalize_name(cls, value: object) -> str:
        if not isinstance(value, str) or any(category(char) in {"Cc", "Cs"} for char in value):
            raise ValueError("剧情等级名称必须是无控制字符的文本。")
        return value.strip()


class PlotLevelsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    revision: int = Field(ge=0, le=2**53 - 1)
    levels: list[PlotLevelDefinition] = Field(min_length=5, max_length=5)

    @field_validator("levels")
    @classmethod
    def validate_levels(cls, levels: list[PlotLevelDefinition]) -> list[PlotLevelDefinition]:
        if {level.code for level in levels} != DEFAULT_PLOT_LEVELS.keys():
            raise ValueError("必须各配置一次 S、A、B、C、D 级。")
        if len({level.name.casefold() for level in levels}) != len(levels):
            raise ValueError("同一作品内剧情等级名称不能重复。")
        return levels


class PlotLevelsRecord(PlotLevelsUpdate):
    novel_id: str


class PlotNodePosition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    x: float = Field(ge=-1_000_000, le=1_000_000)
    y: float = Field(ge=-1_000_000, le=1_000_000)


class PlotGraphLayout(BaseModel):
    model_config = ConfigDict(extra="forbid")

    algorithm: Literal["layered"] = "layered"
    node_revisions: dict[Annotated[str, Field(min_length=1, max_length=120)], Annotated[int, Field(ge=1, strict=True)]] = Field(max_length=10000)


class PlotGraphPositions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    node_revisions: dict[Annotated[str, Field(min_length=1, max_length=120)], Annotated[int, Field(ge=1, strict=True)]] = Field(max_length=10000)
    positions: dict[Annotated[str, Field(min_length=1, max_length=120)], PlotNodePosition] = Field(max_length=10000)

    @model_validator(mode="after")
    def validate_node_sets(self):
        if self.node_revisions.keys() != self.positions.keys():
            raise ValueError("node_revisions 与 positions 必须包含相同的剧情节点。")
        return self


class PlotLineCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    kind: PlotLineKind = "主线"
    description: str = Field(default="", max_length=4000)
    color: str = Field(default="#6B9B83", pattern=r"^#[0-9A-Fa-f]{6}$")
    position: int = Field(default=0, ge=0, le=100000, strict=True)

    @field_validator("name")
    @classmethod
    def trim_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("剧情线名称不能为空。")
        return value


class PlotLineUpdate(PlotLineCreate):
    revision: int = Field(ge=1, strict=True)


class PlotLineRecord(BaseModel):
    id: str
    novel_id: str
    name: str
    kind: PlotLineKind
    description: str
    color: str
    position: int
    revision: int
    created_at: str
    updated_at: str
    node_count: int = 0


class PlotLineDeletionMember(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    node_id: str = Field(min_length=1, max_length=120)
    version_id: str = Field(min_length=1, max_length=120)
    created_at: str = Field(min_length=1, max_length=64)


class PlotLineDeletionIndex(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    members: list[PlotLineDeletionMember] = Field(max_length=10000)

    @field_validator("members")
    @classmethod
    def unique_members(cls, members: list[PlotLineDeletionMember]) -> list[PlotLineDeletionMember]:
        if len({member.node_id for member in members}) != len(members):
            raise ValueError("剧情线删除成员不能重复。")
        return members


class PlotLineSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(min_length=1, max_length=120)
    novel_id: str = Field(min_length=1, max_length=120)
    name: str = Field(min_length=1, max_length=120)
    kind: PlotLineKind
    description: str = Field(max_length=4000)
    color: str = Field(pattern=r"^#[0-9A-Fa-f]{6}$")
    position: int = Field(ge=0, le=100000)
    revision: int = Field(ge=1, le=2**53 - 1)
    created_at: str = Field(min_length=1, max_length=64)
    updated_at: str = Field(min_length=1, max_length=64)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("剧情线名称不能为空。")
        return value


    @classmethod
    def parse_snapshot(cls, value: str) -> "PlotLineSnapshot":
        def unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
            fields = dict(pairs)
            if len(fields) != len(pairs):
                raise ValueError("剧情线历史包含重复字段。")
            return fields

        try:
            snapshot = json.loads(value, object_pairs_hook=unique_fields)
            if isinstance(snapshot, dict) and "_deleted_node_versions" in snapshot:
                PlotLineDeletionIndex.model_validate({"members": snapshot.pop("_deleted_node_versions")})
            return cls.model_validate(snapshot)
        except RecursionError as error:
            raise ValueError("剧情线历史嵌套过深。") from error


class PlotLineVersionRecord(BaseModel):
    id: str
    line_id: str
    novel_id: str
    revision: int
    source: Literal["update", "delete", "restore"]
    name: str
    kind: PlotLineKind
    description: str
    color: str
    position: int
    created_at: str


class PlotLineDeletedRecord(PlotLineVersionRecord):
    source: Literal["delete"]


class PlotNodeDuplicate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    revision: int = Field(ge=1, le=2**53 - 1)


class PlotNodePlotLinesUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision: int = Field(ge=1, strict=True)
    plot_line_ids: list[Annotated[str, Field(min_length=1, max_length=120)]] = Field(max_length=100)

    @field_validator("plot_line_ids")
    @classmethod
    def unique_plot_lines(cls, values: list[str]) -> list[str]:
        if len(values) != len(set(values)):
            raise ValueError("同一剧情线不能重复关联到节点。")
        return values


class PlotNodeNotes(BaseModel):
    author_notes: PlotNodeNote = ""
    agent_notes: PlotNodeNote = ""
    plot_logic: PlotNodeNote = ""
    creative_intent: PlotNodeNote = ""

    def validate_stored_notes(self, *, required: bool = False, legacy: bool = False) -> None:
        keys = PlotNodeNotes.model_fields.keys()
        present = self.model_fields_set & keys
        if (present or required) and present != keys:
            raise ValueError("incomplete stored plot node notes")
        if legacy and any(getattr(self, key) for key in present):
            raise ValueError("plot node notes exceed declared version")


class PlotNodeCreate(PlotNodeNotes):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=160)
    summary: str = Field(default="", max_length=12000)
    kind: PlotNodeKind = "自定义"
    level: PlotNodeLevel = "C"
    position: PlotNodePosition = Field(default_factory=lambda: PlotNodePosition(x=0, y=0))
    status: PlotNodeStatus = "草稿"
    references: list["PlotNodeReferenceInput"] = Field(default_factory=list, max_length=50)

    @field_validator("title")
    @classmethod
    def trim_title(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("剧情节点名称不能为空。")
        return value


class PlotNodeUpdate(PlotNodeCreate):
    revision: int = Field(ge=1, strict=True)


class PlotEdgeCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: str = Field(min_length=1, max_length=120)
    target: str = Field(min_length=1, max_length=120)
    kind: PlotEdgeKind = "普通"
    condition: str = Field(default="", max_length=4000)
    condition_expression: "PlotCondition | None" = None

    @field_validator("source", "target")
    @classmethod
    def trim_node_ids(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("剧情连线端点不能为空。")
        return value


class PlotConditionPredicate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    op: Literal["equals", "contains", "exists"]
    field: PlotConditionField
    value: PlotConditionValue | None = None

    @model_validator(mode="after")
    def validate_value(self):
        if self.op == "exists" and self.value is not None:
            raise ValueError("exists 条件不能包含 value。")
        if self.op in {"equals", "contains"} and self.value is None:
            raise ValueError("比较条件必须包含 value。")
        if self.op == "contains" and not isinstance(self.value, str):
            raise ValueError("contains 条件的 value 必须是文本。")
        return self


class PlotConditionGroup(BaseModel):
    model_config = ConfigDict(extra="forbid")

    op: Literal["all", "any"]
    items: list["PlotCondition"] = Field(min_length=1, max_length=20)


class PlotConditionNot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    op: Literal["not"]
    item: "PlotCondition"


PlotCondition = Annotated[
    Union[PlotConditionPredicate, PlotConditionGroup, PlotConditionNot],
    Field(discriminator="op"),
]


class PlotEdgeUpdate(PlotEdgeCreate):
    revision: int = Field(ge=1, strict=True)


class PlotNodeReferenceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_type: PlotNodeReferenceTarget
    target_id: str = Field(min_length=1, max_length=120)
    relation: str = Field(min_length=1, max_length=80)
    evidence: str = Field(default="", max_length=2000)

    @field_validator("target_id", "relation")
    @classmethod
    def trim_reference_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("剧情节点关联目标和关系不能为空。")
        return value


class PlotNodeRecord(PlotNodeNotes):
    id: str
    novel_id: str
    title: str
    summary: str
    kind: PlotNodeKind
    level: PlotNodeLevel
    position: PlotNodePosition
    status: PlotNodeStatus
    revision: int
    created_at: str
    updated_at: str
    references: list["PlotNodeReferenceRecord"] = Field(default_factory=list)
    plot_lines: list[PlotLineRecord] = Field(default_factory=list)


class PlotNodeReferenceRecord(PlotNodeReferenceInput):
    id: str
    target_name: str
    target_kind: str
    created_at: str
    updated_at: str


class PlotHistoryRestore(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: int | None = Field(default=None, ge=1, strict=True)


class PlotLineHistoryRestore(PlotHistoryRestore):
    expected_deleted_version_id: str | None = Field(default=None, min_length=1, max_length=120, strict=True)


class PlotNodeVersionRecord(BaseModel):
    id: str
    node_id: str
    novel_id: str
    revision: int
    source: Literal["update", "delete", "restore"]
    title: str
    summary: str
    kind: PlotNodeKind
    level: PlotNodeLevel
    status: PlotNodeStatus
    created_at: str


class PlotEdgeVersionRecord(BaseModel):
    id: str
    edge_id: str
    novel_id: str
    revision: int
    source: Literal["update", "delete", "restore"]
    source_node: str
    target_node: str
    kind: PlotEdgeKind
    condition: str
    created_at: str


class PlotDeletedRecord(BaseModel):
    kind: Literal["node", "edge"]
    id: str
    novel_id: str
    version_id: str
    revision: int
    source: Literal["delete"]
    title: str | None = None
    source_node: str | None = None
    target_node: str | None = None
    created_at: str


class PlotEdgeRecord(BaseModel):
    id: str
    novel_id: str
    source: str
    target: str
    source_title: str
    target_title: str
    kind: PlotEdgeKind
    condition: str
    condition_expression: PlotCondition | None = None
    revision: int
    created_at: str
    updated_at: str


class PlotGraphRecord(BaseModel):
    novel_id: str
    plot_lines: list[PlotLineRecord] = Field(default_factory=list)
    nodes: list[PlotNodeRecord]
    edges: list[PlotEdgeRecord]


class PlotGraphAnalysis(BaseModel):
    novel_id: str
    node_count: int
    edge_count: int
    root_node_ids: list[str]
    terminal_node_ids: list[str]
    unreachable_node_ids: list[str]
    cycle_node_ids: list[str]
    conditional_edges_without_text: list[str]
    invalid_condition_edge_ids: list[str]


class PlotConsistencyIssue(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=80)
    severity: Literal["error", "warning", "info"]
    source_type: Literal["node", "edge", "event", "timeline", "foreshadowing"]
    source_id: str = Field(min_length=1, max_length=120)
    message: str = Field(min_length=1, max_length=500)
    related_type: str | None = Field(default=None, max_length=80)
    related_id: str | None = Field(default=None, max_length=120)


class PlotConsistencyReport(BaseModel):
    novel_id: str
    issue_count: int
    error_count: int
    warning_count: int
    info_count: int
    issues: list[PlotConsistencyIssue] = Field(max_length=10000)


class PlotEdgeEvaluation(BaseModel):
    edge_id: str
    source: str
    target: str
    has_condition: bool
    satisfied: bool | None
    reason: str


class PlotGraphEvaluationReport(BaseModel):
    novel_id: str
    evaluations: list[PlotEdgeEvaluation] = Field(max_length=10000)
