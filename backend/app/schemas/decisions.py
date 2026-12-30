"""Author-supplied fields for an append-only decision log."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

DecisionOutcome = Literal["accepted", "rejected", "revised"]
DecisionStatus = Literal[DecisionOutcome, "superseded"]
TargetType = Literal["character", "world", "chapter", "plot_node", "proposal"]


class DecisionInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    @field_validator("*")
    @classmethod
    def no_null_characters(cls, value):
        if isinstance(value, str) and "\x00" in value:
            raise ValueError("不能包含空字符。")
        return value


class DecisionTarget(DecisionInput):
    target_type: TargetType
    target_id: str = Field(min_length=1, max_length=120)

    @field_validator("target_id")
    @classmethod
    def normalize_id(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("请选择关联对象。")
        return value.strip()


class DecisionCreate(DecisionInput):
    title: str = Field(min_length=1, max_length=160)
    original_content: str = Field(default="", max_length=200000)
    suggested_content: str = Field(default="", max_length=200000)
    reason: str = Field(min_length=1, max_length=4000)
    author_decision: str = Field(min_length=1, max_length=4000)
    status: DecisionOutcome
    links: list[DecisionTarget] = Field(default_factory=list, max_length=50)

    @field_validator("title", "reason", "author_decision")
    @classmethod
    def required_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("请填写标题、原因和作者决定。")
        return value.strip()

    @field_validator("links")
    @classmethod
    def distinct_targets(cls, links: list[DecisionTarget]) -> list[DecisionTarget]:
        if len({(link.target_type, link.target_id) for link in links}) != len(links):
            raise ValueError("不能重复关联同一对象。")
        return links

    @model_validator(mode="after")
    def require_content(self):
        if not self.original_content.strip() and not self.suggested_content.strip():
            raise ValueError("原始设定与建议设定至少填写一项。")
        return self


class DecisionSupersede(DecisionCreate):
    revision: int = Field(ge=1, le=2**53 - 1)
