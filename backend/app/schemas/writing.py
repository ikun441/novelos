"""Request contracts for the original writing workflows."""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator, model_validator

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


class EntityRelationship(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_type: Literal["entity", "chapter"]
    target_id: str = Field(min_length=1, max_length=120)
    relation: str = Field(default="关联", min_length=1, max_length=40)
    evidence: str = Field(default="", max_length=1000)


class WorldRuleDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    conditions: list[str] = Field(default_factory=list, max_length=50)
    applicability: str = Field(default="", max_length=2000)
    exceptions: list[str] = Field(default_factory=list, max_length=50)
    related_rule_ids: list[str] = Field(default_factory=list, max_length=50)
    first_chapter_id: str | None = Field(default=None, max_length=120)

    @field_validator("conditions", "exceptions")
    @classmethod
    def normalize_rule_lines(cls, values: list[str]) -> list[str]:
        normalized = [value.strip() for value in values if value.strip()]
        if any(len(value) > 500 for value in normalized):
            raise ValueError("规则条目不能超过 500 个字符。")
        return normalized


class EntityCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=80)
    kind: str = Field(default="角色", min_length=1, max_length=40)
    content: str = Field(min_length=1, max_length=20000)
    status: Literal["草稿", "待整理", "待确认", "已确认", "已归档"] = "草稿"
    tags: list[str] = Field(default_factory=list, max_length=50)
    scope: str = Field(default="", max_length=2000)
    relationships: list[EntityRelationship] = Field(default_factory=list, max_length=100)
    notes: str = Field(default="", max_length=6000)
    rule: WorldRuleDefinition | None = None

    @field_validator("name", "kind")
    @classmethod
    def normalize_entity_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("名称和分类不能为空。")
        return value

    @field_validator("tags")
    @classmethod
    def normalize_entity_tags(cls, values: list[str]) -> list[str]:
        normalized = list(dict.fromkeys(value.strip() for value in values if value.strip()))
        if any(len(value) > 40 for value in normalized):
            raise ValueError("单个标签不能超过 40 个字符。")
        return normalized

    @model_validator(mode="after")
    def validate_rule_payload(self):
        if self.kind == "世界规则" and self.rule is None:
            self.rule = WorldRuleDefinition()
        if self.kind != "世界规则" and self.rule is not None:
            raise ValueError("只有世界规则条目可以包含规则字段。")
        return self


class EntityUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=80)
    kind: str = Field(min_length=1, max_length=40)
    content: str = Field(min_length=1, max_length=20000)
    status: Literal["草稿", "待整理", "待确认", "已确认", "已归档"] | None = None
    tags: list[str] | None = Field(default=None, max_length=50)
    scope: str | None = Field(default=None, max_length=2000)
    relationships: list[EntityRelationship] | None = Field(default=None, max_length=100)
    notes: str | None = Field(default=None, max_length=6000)
    rule: WorldRuleDefinition | None = None
    revision: int | None = Field(default=None, ge=1)

    @field_validator("name", "kind")
    @classmethod
    def normalize_entity_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("名称和分类不能为空。")
        return value

    @model_validator(mode="after")
    def validate_rule_payload(self):
        if self.kind != "世界规则" and self.rule is not None:
            raise ValueError("只有世界规则条目可以包含规则字段。")
        return self


class EntityRestoreRequest(BaseModel):
    revision: int = Field(ge=1)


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
