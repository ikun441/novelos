"""Validated author actions and read-only branch projections."""
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StrictBool, StringConstraints, model_validator


Kind = Literal["chapter", "character", "plot_node"]
Action = Literal["created", "forked", "edited", "merged", "rebased"]
State = Literal["unchanged", "changed", "upstream", "conflict", "identical", "missing"]
Revision = Annotated[int, Field(ge=1, le=2**53 - 1)]
DRAFT_LIMITS = {"chapter": 200_000, "character": 2_000, "plot_node": 12_000}


def _text(value: str) -> str:
    if "\x00" in value:
        raise ValueError("文本不能包含空字符。")
    return value


def _confirmed(value: bool) -> bool:
    if not value:
        raise ValueError("请先确认所选条目。")
    return value


def _unique(targets):
    if len({(target.kind, target.target_id) for target in targets}) != len(targets):
        raise ValueError("分支条目不能重复。")
    return targets


Text = Annotated[str, AfterValidator(_text)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80), AfterValidator(_text)]
Confirmed = Annotated[StrictBool, AfterValidator(_confirmed)]


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class BranchRef(_Input):
    kind: Kind
    target_id: Text = Field(min_length=1, max_length=200, pattern=r"\S")

    @property
    def key(self) -> tuple[str, str]:
        return self.kind, self.target_id


class BranchChange(BranchRef):
    draft: Text

    @model_validator(mode="after")
    def check_length(self):
        if len(self.draft) > DRAFT_LIMITS[self.kind]:
            raise ValueError("实验稿超过该类条目的字数限制。")
        return self


class BranchReview(BranchRef):
    current_revision: Revision


class BranchCreate(_Input):
    name: Name
    targets: Annotated[list[BranchRef], Field(min_length=1, max_length=100), AfterValidator(_unique)]
    include_descendants: StrictBool = False


class BranchFork(_Input):
    revision: Revision
    name: Name


class BranchEdit(_Input):
    revision: Revision
    changes: Annotated[list[BranchChange], Field(min_length=1, max_length=100), AfterValidator(_unique)]


class _Review(_Input):
    revision: Revision
    targets: Annotated[list[BranchReview], Field(min_length=1, max_length=100), AfterValidator(_unique)]


class BranchMerge(_Review):
    confirm_merge: Confirmed


class BranchRebase(_Review):
    confirm_rebase: Confirmed


class BranchTarget(BranchRef):
    title: Text


class BranchOptions(BaseModel):
    novel_id: Text
    targets: list[BranchTarget]


class BranchSnapshot(BranchTarget):
    base: Text
    base_revision: Revision
    draft: Text


class BranchItem(BranchSnapshot):
    current: Text | None
    current_revision: Revision | None
    state: State


class BranchVersion(BaseModel):
    novel_id: Text
    branch_id: Text
    revision: Revision
    items: list[BranchSnapshot]


class BranchSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: Text
    novel_id: Text
    name: Text
    parent_id: Text | None
    parent_revision: Revision | None
    revision: Revision
    item_count: int
    created_at: Text
    updated_at: Text


class BranchList(BaseModel):
    novel_id: Text
    items: list[BranchSummary]


class BranchEdge(BaseModel):
    id: Text
    source: Text
    target: Text
    kind: Text
    condition: Text


class BranchHistory(BaseModel):
    revision: Revision
    action: Action
    created_at: Text
    targets: list[BranchRef]


class BranchDetail(BranchSummary):
    items: list[BranchItem]
    edges: list[BranchEdge]
    history: list[BranchHistory]
