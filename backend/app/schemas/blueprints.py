from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Stage = Literal["concept", "world", "characters", "plot", "chapters", "review"]
STAGES = ("concept", "world", "characters", "plot", "chapters", "review")
MODULE_LIMIT = 32000


class BlueprintCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str = Field(min_length=1, max_length=100)
    idea: str = Field(max_length=3000)
    synopsis: str = Field(default="", max_length=3000)
    world: str = Field(default="", max_length=3000)
    characters: str = Field(default="", max_length=3000)
    requirements: str = Field(default="", max_length=3000)
    profiles: dict[Stage, str]

    @field_validator("name", "idea")
    @classmethod
    def nonempty(cls, value):
        if not value.strip():
            raise ValueError("请填写蓝图名称和核心创意。")
        return value.strip()

    @model_validator(mode="after")
    def validate_profiles(self):
        if set(self.profiles) != set(STAGES) or any(not value.strip() for value in self.profiles.values()):
            raise ValueError("六个蓝图阶段都必须指定 Agent 档案。")
        if len(set(self.profiles.values())) < 2:
            raise ValueError("六个阶段至少需要两位不同的 Agent。")
        return self


class BlueprintRevision(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    revision: int = Field(ge=1)


class BlueprintGenerate(BlueprintRevision):
    confirm_run: bool
    stage: Stage | None = None


class BlueprintAction(BlueprintRevision):
    run_id: str = Field(min_length=1, max_length=100)
    action: Literal["pause", "resume", "cancel", "retry"]
    confirm_retry: bool = False


class BlueprintModuleUpdate(BlueprintRevision):
    content: str = Field(min_length=1, max_length=MODULE_LIMIT)
    decision: Literal["pending", "accepted", "rejected"]

    @field_validator("content")
    @classmethod
    def nonempty(cls, value):
        if not value.strip():
            raise ValueError("模块不能为空。")
        return value


class BlueprintPublish(BlueprintRevision):
    stages: list[Stage] = Field(min_length=1, max_length=6)
    confirm_publish: bool

    @field_validator("stages")
    @classmethod
    def distinct(cls, stages):
        if len(stages) != len(set(stages)):
            raise ValueError("发布模块不能重复。")
        return stages
