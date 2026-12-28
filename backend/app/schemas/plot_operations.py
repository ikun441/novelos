from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from backend.app.schemas.plot import PlotEdgeCreate, PlotGraphRecord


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
