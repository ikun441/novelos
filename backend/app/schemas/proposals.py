"""Request contracts for proposal review."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class ProposalInput(BaseModel):
    @field_validator("*", mode="before")
    @classmethod
    def reject_nulls(cls, value):
        if isinstance(value, str) and "\x00" in value:
            raise ValueError("提案内容不能包含空字符。")
        return value


class ProposalEvidence(ProposalInput):
    model_config = ConfigDict(extra="forbid")

    source_type: Literal["chapter", "entity", "note", "task"]
    source_id: str = Field(min_length=1, max_length=120)
    label: str = Field(min_length=1, max_length=160)
    excerpt: str = Field(default="", max_length=2000)

    @field_validator("source_id", "label")
    @classmethod
    def normalize_required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("此字段不能为空。")
        return value


class ProposalCreate(ProposalInput):
    model_config = ConfigDict(extra="forbid")

    task_id: str = Field(min_length=1, max_length=120)
    target_revision: int = Field(ge=1, strict=True)
    title: str = Field(min_length=1, max_length=160)
    reason: str = Field(default="", max_length=4000)
    suggested_content: str = Field(min_length=1, max_length=200000)
    evidence: list[ProposalEvidence] = Field(default_factory=list, max_length=100)

    @field_validator("title", "task_id")
    @classmethod
    def normalize_required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("此字段不能为空。")
        return value

    @field_validator("reason")
    @classmethod
    def normalize_reason(cls, value: str) -> str:
        return value.strip()

    @field_validator("suggested_content")
    @classmethod
    def normalize_suggested_content(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("提案正文不能为空。")
        return value


class EntityProposalCreate(ProposalCreate):
    suggested_content: str = Field(min_length=1, max_length=20000)
    # The server reserves one evidence slot for the target entry.
    evidence: list[ProposalEvidence] = Field(default_factory=list, max_length=99)


class ProposalDecision(ProposalInput):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approve", "revise", "partial"]
    target_revision: int = Field(ge=1, strict=True)
    content: str | None = Field(default=None, max_length=200000)
    reason: str = Field(default="", max_length=4000)

    @field_validator("reason")
    @classmethod
    def normalize_reason(cls, value: str) -> str:
        return value.strip()

    @model_validator(mode="after")
    def validate_action_payload(self):
        if self.decision == "approve" and self.content is not None:
            raise ValueError("直接批准不能携带修改正文；请使用修改后批准。")
        if self.decision in {"revise", "partial"} and (self.content is None or not self.content.strip()):
            raise ValueError("修改后批准或部分接受必须提交最终正文。")
        return self


class ProposalReanalysisTarget(ProposalInput):
    model_config = ConfigDict(extra="forbid")

    novel_id: str = Field(min_length=1, max_length=120)
    target_revision: int = Field(ge=1, strict=True)


class ProposalReanalysisRequest(ProposalReanalysisTarget):
    reason: str = Field(default="", max_length=4000)


class ProposalAction(ProposalInput):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["reject", "reanalyse", "cancel", "supersede"]
    reason: str = Field(default="", max_length=4000)

    @field_validator("reason")
    @classmethod
    def normalize_reason(cls, value: str) -> str:
        return value.strip()

    @model_validator(mode="after")
    def require_reason(self):
        if self.decision in {"reject", "cancel", "supersede"} and not self.reason:
            raise ValueError("拒绝、取消或取代提案时请填写原因。")
        return self
