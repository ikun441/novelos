"""Report request, preview and public history contracts."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


Scope = Literal["book", "volume", "chapter", "character", "plot", "world", "branch"]
TARGET_SCOPES = frozenset({"volume", "chapter", "character", "branch"})
ReportStatus = Literal["queued", "running", "completed", "failed", "cancelled", "interrupted"]
Identifier = Annotated[str, Field(min_length=1, max_length=120)]


class ReportProfileSelection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    profile_id: Identifier

    @field_validator("profile_id")
    @classmethod
    def valid_profile(cls, value: str):
        if not value.strip() or "\x00" in value:
            raise ValueError("请选择分析档案。")
        return value


class ReportDraft(ReportProfileSelection):
    scope: Scope
    target_id: Identifier | None = None
    focus: str = Field(default="", max_length=1000)

    @model_validator(mode="after")
    def valid_subject(self):
        if (self.scope in TARGET_SCOPES) != (self.target_id is not None):
            raise ValueError("分析范围与目标不匹配。")
        if self.target_id is not None and (not self.target_id.strip() or "\x00" in self.target_id):
            raise ValueError("请选择有效的分析目标。")
        if "\x00" in self.focus:
            raise ValueError("分析重点不能包含空字符。")
        return self


class ReportRerun(ReportProfileSelection):
    expected_snapshot: str = Field(pattern="^[0-9a-f]{64}$")


class ReportRequest(ReportDraft, ReportRerun):
    pass


class ReportTarget(BaseModel):
    scope: Scope
    target_id: str | None
    title: str


class ReportOptionTarget(ReportTarget):
    required_capabilities: list[str] = Field(default_factory=list)


class ReportProfile(BaseModel):
    id: str
    name: str
    capabilities: list[str]
    available: bool


class ReportOptions(BaseModel):
    novel_id: str
    targets: list[ReportOptionTarget]
    profiles: list[ReportProfile]


class ReportSource(BaseModel):
    type: str
    id: str
    title: str
    revision: int | None


class ReportPreview(BaseModel):
    novel_id: str
    profile_id: str
    profile_name: str
    capabilities: list[str]
    model: str
    sources: list[ReportSource]
    input_chars: int
    estimated_tokens: int
    parts: int
    snapshot: str


class ReportSummary(ReportTarget):
    model_config = ConfigDict(from_attributes=True)

    id: str
    novel_id: str
    profile_id: str
    profile_name: str
    focus: str
    status: ReportStatus
    previous_id: str | None
    created_at: str
    updated_at: str
    source_count: int
    error: str


class ReportDetail(ReportSummary):
    content: str
    model: str
    sources: list[ReportSource]
    stale: bool


class ReportPage(BaseModel):
    novel_id: str
    total: int
    items: list[ReportSummary]
