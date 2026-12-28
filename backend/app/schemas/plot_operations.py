from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.app.schemas.plot import PlotEdgeCreate, PlotGraphRecord, PlotLineCreate, PlotLineDeletionIndex, PlotNodeCreate


PlotIdentifier = Annotated[str, Field(min_length=1, max_length=120)]
PlotRevision = Annotated[int, Field(ge=1, le=2**53 - 1, strict=True)]


class PlotGraphRevisions(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    node_revisions: dict[PlotIdentifier, PlotRevision] = Field(max_length=10000)
    edge_revisions: dict[PlotIdentifier, PlotRevision] = Field(max_length=50000)
    plot_line_revisions: dict[PlotIdentifier, PlotRevision] = Field(max_length=10000)


class PlotEdgeInsert(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    action: Literal["create"]
    value: PlotEdgeCreate


class PlotEdgeRemove(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    action: Literal["delete"]
    edge_id: PlotIdentifier


class PlotEdgeRecover(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    action: Literal["restore"]
    edge_id: PlotIdentifier
    version_id: PlotIdentifier
    deleted_revision: Annotated[int, Field(ge=1, le=2**53 - 2, strict=True)]
    value: PlotEdgeCreate


PlotEdgeOperation = Annotated[PlotEdgeInsert | PlotEdgeRemove | PlotEdgeRecover, Field(discriminator="action")]


class PlotEdgeOperationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    expected: PlotGraphRevisions
    operation: PlotEdgeOperation


class PlotEdgeOperationResult(BaseModel):
    graph: PlotGraphRecord
    inverse: PlotEdgeRemove | PlotEdgeRecover


class PlotLineInsert(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    action: Literal["create"]
    value: PlotLineCreate


class PlotLineRemove(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    action: Literal["delete"]
    line_id: PlotIdentifier


class PlotLineRecover(PlotLineDeletionIndex):
    action: Literal["restore"]
    line_id: PlotIdentifier
    version_id: PlotIdentifier
    deleted_revision: Annotated[int, Field(ge=1, le=2**53 - 2, strict=True)]
    value: PlotLineCreate


PlotLineOperation = Annotated[PlotLineInsert | PlotLineRemove | PlotLineRecover, Field(discriminator="action")]


class PlotLineOperationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    expected: PlotGraphRevisions
    operation: PlotLineOperation


class PlotLineOperationResult(BaseModel):
    graph: PlotGraphRecord
    inverse: PlotLineRemove | PlotLineRecover


class PlotNodeValue(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    value: PlotNodeCreate
    plot_line_ids: list[PlotIdentifier] = Field(default_factory=list, max_length=100)

    @field_validator("plot_line_ids")
    @classmethod
    def unique_lines(cls, values: list[str]) -> list[str]:
        if len(values) != len(set(values)):
            raise ValueError("剧情线不能重复。")
        return values


class PlotNodeInsert(PlotNodeValue):
    action: Literal["create"]


class PlotNodeDuplicate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    action: Literal["duplicate"]
    node_id: PlotIdentifier


class PlotNodeRemove(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    action: Literal["delete"]
    node_id: PlotIdentifier


class PlotNodeRecover(PlotNodeValue):
    action: Literal["restore"]
    node_id: PlotIdentifier
    version_id: PlotIdentifier
    deleted_revision: Annotated[int, Field(ge=1, le=2**53 - 2, strict=True)]
    edges: list[PlotEdgeRecover] = Field(max_length=50000)

    @field_validator("edges")
    @classmethod
    def unique_edges(cls, values: list[PlotEdgeRecover]) -> list[PlotEdgeRecover]:
        if len({edge.edge_id for edge in values}) != len(values):
            raise ValueError("随节点恢复的连线不能重复。")
        return values


PlotNodeOperation = Annotated[PlotNodeInsert | PlotNodeDuplicate | PlotNodeRemove | PlotNodeRecover, Field(discriminator="action")]


class PlotNodeOperationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    expected: PlotGraphRevisions
    operation: PlotNodeOperation


class PlotNodeOperationResult(BaseModel):
    graph: PlotGraphRecord
    inverse: PlotNodeRemove | PlotNodeRecover
