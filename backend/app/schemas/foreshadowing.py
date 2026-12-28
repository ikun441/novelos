"""Request and response contracts for foreshadowing records."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


ForeshadowingStatus = Literal["open", "partial", "resolved", "abandoned"]
ForeshadowingTarget = Literal["entity", "story_event", "timeline", "plot_node", "plot_line"]


class ForeshadowingLinkInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_type: ForeshadowingTarget
    target_id: str = Field(min_length=1, max_length=120)
    relation: str = Field(default="关联", min_length=1, max_length=80)

    @field_validator("target_id", "relation")
    @classmethod
    def trim_values(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("关联目标和关系说明不能为空。")
        return value


class ForeshadowingCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=12000)
    setup_chapter_id: str | None = Field(default=None, max_length=120)
    setup_paragraph: int | None = Field(default=None, ge=1, le=200000, strict=True)
    surface_meaning: str = Field(default="", max_length=4000)
    true_meaning: str = Field(default="", max_length=4000)
    planned_resolution_chapter_id: str | None = Field(default=None, max_length=120)
    actual_resolution_chapter_id: str | None = Field(default=None, max_length=120)
    status: ForeshadowingStatus = "open"
    importance: int = Field(default=3, ge=1, le=5, strict=True)
    notes: str = Field(default="", max_length=6000)
    links: list[ForeshadowingLinkInput] = Field(default_factory=list, max_length=100)

    @field_validator("title")
    @classmethod
    def trim_title(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("伏笔标题不能为空。")
        return value

    @field_validator("setup_chapter_id", "planned_resolution_chapter_id", "actual_resolution_chapter_id")
    @classmethod
    def trim_optional_ids(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None

    @model_validator(mode="after")
    def unique_links(self):
        keys = [(item.target_type, item.target_id) for item in self.links]
        if len(set(keys)) != len(keys):
            raise ValueError("伏笔关联中包含重复目标。")
        return self


class ForeshadowingUpdate(ForeshadowingCreate):
    revision: int = Field(ge=1, strict=True)


class ForeshadowingLinkRecord(ForeshadowingLinkInput):
    target_name: str


class ForeshadowingRecord(BaseModel):
    id: str
    novel_id: str
    title: str
    description: str
    setup_chapter_id: str | None
    setup_chapter_title: str | None
    setup_paragraph: int | None
    surface_meaning: str
    true_meaning: str
    planned_resolution_chapter_id: str | None
    planned_resolution_chapter_title: str | None
    actual_resolution_chapter_id: str | None
    actual_resolution_chapter_title: str | None
    status: ForeshadowingStatus
    importance: int
    notes: str
    revision: int
    created_at: str
    updated_at: str
    links: list[ForeshadowingLinkRecord]
    is_overdue: bool
    overdue_reason: str | None
