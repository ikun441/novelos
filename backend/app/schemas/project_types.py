"""Validated author-defined project type contracts."""
from pydantic import BaseModel, ConfigDict, Field, field_validator

FIELD_TYPES = {"string", "number", "boolean", "date", "text", "select", "multi_select", "relation", "json"}

class TypeField(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_default=True)
    key: str = Field(min_length=1, max_length=40, pattern=r"^[a-z][a-z0-9_]*$")
    label: str = Field(min_length=1, max_length=60)
    type: str
    required: bool = False
    options: list[str] = Field(default_factory=list, max_length=30)

    @field_validator("type")
    @classmethod
    def valid_type(cls, value):
        if value not in FIELD_TYPES:
            raise ValueError("字段类型不受支持。")
        return value

    @field_validator("options")
    @classmethod
    def validate_options(cls, value, info):
        if info.data.get("type") in {"select", "multi_select"} and not value:
            raise ValueError("选择字段至少需要一个选项。")
        if info.data.get("type") not in {"select", "multi_select"} and value:
            raise ValueError("只有选择字段可以设置选项。")
        value = [option.strip() for option in value]
        if any(not option or len(option) > 80 for option in value) or len(set(value)) != len(value):
            raise ValueError("选项不能为空、超过 80 字或重复。")
        return [option.strip() for option in value]


class ProjectTypeCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=60)
    description: str = Field(default="", max_length=500)
    fields: list[TypeField] = Field(default_factory=list, max_length=40)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("类型名称不能为空。")
        return value

    @field_validator("fields")
    @classmethod
    def unique_field_keys(cls, value):
        keys = [field.key for field in value]
        if len(set(keys)) != len(keys):
            raise ValueError("字段标识不能重复。")
        return value


class ProjectTypeUpdate(ProjectTypeCreate):
    revision: int = Field(ge=1)


class ProjectTypeState(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=1)
    archived: bool
