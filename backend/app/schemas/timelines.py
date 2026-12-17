"""Request and response contracts for story events and timelines."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class StoryEventReferenceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_type: Literal["entity", "chapter"]
    target_id: str = Field(min_length=1, max_length=120)
    relation: str = Field(default="关联", min_length=1, max_length=80)
    evidence: str = Field(default="", max_length=2000)

    @field_validator("target_id", "relation")
    @classmethod
    def trim_required_values(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("关联目标和关系说明不能为空。")
        return value


class StoryEventCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=12000)
    world_time: str = Field(default="", max_length=200)
    narrative_time: str = Field(default="", max_length=200)
    references: list[StoryEventReferenceInput] = Field(default_factory=list, max_length=200)

    @field_validator("title")
    @classmethod
    def trim_title(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("事件名称不能为空。")
        return value

    @model_validator(mode="after")
    def unique_references(self):
        keys = [(item.target_type, item.target_id) for item in self.references]
        if len(set(keys)) != len(keys):
            raise ValueError("事件关联中包含重复目标。")
        return self


class StoryEventUpdate(StoryEventCreate):
    revision: int = Field(ge=1, strict=True)


class StoryEventReferenceRecord(StoryEventReferenceInput):
    target_name: str


class StoryEventRecord(BaseModel):
    id: str
    novel_id: str
    title: str
    description: str
    world_time: str
    narrative_time: str
    revision: int
    created_at: str
    updated_at: str
    references: list[StoryEventReferenceRecord]


class StoryTimelineCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    kind: Literal["global", "character", "location", "plotline", "event", "parallel"]
    scope_id: str | None = Field(default=None, min_length=1, max_length=120)
    description: str = Field(default="", max_length=4000)

    @field_validator("name")
    @classmethod
    def trim_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("时间线名称不能为空。")
        return value

    @field_validator("scope_id")
    @classmethod
    def trim_scope_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("时间线范围 ID 不能为空。")
        return value

    @model_validator(mode="after")
    def validate_scope_shape(self):
        requires_scope = self.kind not in ("global", "parallel")
        if requires_scope != (self.scope_id is not None):
            raise ValueError("全局/平行时间线不接受范围 ID，其余类型必须提供范围 ID。")
        return self


class StoryTimelineUpdate(StoryTimelineCreate):
    revision: int = Field(ge=1, strict=True)


class StoryTimelineEventOrder(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision: int = Field(ge=1, strict=True)
    event_ids: list[str] = Field(max_length=10000)

    @field_validator("event_ids")
    @classmethod
    def validate_event_ids(cls, values: list[str]) -> list[str]:
        if any(not value.strip() for value in values) or len(set(values)) != len(values):
            raise ValueError("事件列表包含空项或重复事件。")
        return values


class StoryTimelineRecord(BaseModel):
    id: str
    novel_id: str
    name: str
    kind: str
    scope_id: str | None
    description: str
    revision: int
    created_at: str
    updated_at: str
    events: list[StoryEventRecord]
