"""Request contracts for the original writing workflows."""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator

class NovelCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=2000)
    genre: str = Field(default="玄幻", min_length=1, max_length=20)
    cover: Literal["moon", "sea", "mountain", "rose"] = "moon"
    target: int = Field(default=80000, ge=100, le=10000000)

    @field_validator("genre")
    @classmethod
    def normalize_genre(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("创作类型不能为空。")
        return value


class NovelPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=2000)
    genre: str | None = Field(default=None, min_length=1, max_length=20)
    target: int | None = Field(default=None, ge=100, le=10000000)
    status: Literal["写作中", "已完结"] | None = None
    archived: bool | None = None

    @field_validator("genre")
    @classmethod
    def normalize_genre(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("创作类型不能为空。")
        return value


class ChapterCreate(BaseModel):
    title: str = Field(default="未命名章节", min_length=1, max_length=120)
    content: str = Field(default="", max_length=200000)


class ChapterPatch(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    content: str = Field(max_length=200000)
    status: Literal["草稿", "写作中", "已完成"] = "写作中"
    revision: int = Field(ge=1)
    utc_offset: int = Field(default=480, ge=-720, le=840)


class NoteCreate(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    content: str = Field(min_length=1, max_length=20000)
    tag: str = Field(default="随想", max_length=20)
    novel_id: str | None = None
    color: Literal["violet", "sand", "green", "rose"] = "violet"


class EntityCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    kind: Literal["角色", "地点", "设定"] = "角色"
    content: str = Field(min_length=1, max_length=20000)


class SettingsPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    base_url: HttpUrl
    model: str = Field(min_length=1, max_length=100)
    api_key: str | None = Field(default=None, max_length=500)
    api_format: Literal["responses", "chat_completions"] = "responses"
    streaming: bool = True
    daily_goal: int = Field(ge=100, le=100000)

    @field_validator("model")
    @classmethod
    def normalize_model(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("模型名称不能为空。")
        return value


class RunCreate(BaseModel):
    novel_id: str
    prompt: str = Field(min_length=1, max_length=6000)
    roles: list[Literal["planner", "world", "writer", "editor"]] = Field(default=["planner", "world", "writer", "editor"], min_length=1, max_length=4)
