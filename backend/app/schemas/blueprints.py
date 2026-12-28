from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator

Stage = Literal["concept", "world", "characters", "plot", "chapters", "review"]
STAGES = ("concept", "world", "characters", "plot", "chapters", "review")
MODULE_LIMIT = 32000


def _validate_profiles(profiles: dict[Stage, str]) -> dict[Stage, str]:
    if set(profiles) != set(STAGES) or any(not value.strip() for value in profiles.values()):
        raise ValueError("六个蓝图阶段都必须指定 Agent 档案。")
    if len(set(profiles.values())) < 2:
        raise ValueError("六个阶段至少需要两位不同的 Agent。")
    return profiles


Assignments = Annotated[dict[Stage, str], AfterValidator(_validate_profiles)]


class BlueprintCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str = Field(min_length=1, max_length=100)
    idea: str = Field(max_length=3000)
    synopsis: str = Field(default="", max_length=3000)
    world: str = Field(default="", max_length=3000)
    characters: str = Field(default="", max_length=3000)
    requirements: str = Field(default="", max_length=3000)
    profiles: Assignments

    @field_validator("name", "idea", "synopsis", "world", "characters", "requirements")
    @classmethod
    def valid_text(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("蓝图输入含无效字符。")
        return value

    @field_validator("name", "idea")
    @classmethod
    def nonempty(cls, value):
        if not value.strip():
            raise ValueError("请填写蓝图名称和核心创意。")
        return value.strip()


class BlueprintRevision(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    revision: int = Field(ge=1, le=2**53 - 1)


class BlueprintProfilesUpdate(BlueprintRevision):
    profiles: Assignments
    confirm_update: bool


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
        if not value.strip() or "\x00" in value:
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


class BlueprintAdoptionRequest(BlueprintRevision):
    revision: int = Field(ge=1, le=2**53 - 1)
    published_revision: int = Field(ge=1, le=2**53 - 1)
    keys: list[str] = Field(min_length=1, max_length=50)
    confirm_create: Literal[True]
    confirm_assignments: bool = False

    @field_validator("confirm_create", mode="before")
    @classmethod
    def require_confirmation(cls, value: object) -> object:
        if value is not True:
            raise ValueError("请确认按勾选项新增档案。")
        return value

    @field_validator("keys")
    @classmethod
    def distinct_keys(cls, keys: list[str]) -> list[str]:
        if any(not key.strip() or "\x00" in key or len(key) > 80 for key in keys) or len(keys) != len(set(keys)):
            raise ValueError("建档条目标识不能为空、超长或重复。")
        return keys


class BlueprintAdoptionItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    key: str = Field(min_length=1)
    stage: Literal["world", "characters", "plot", "chapters"]
    kind: str
    name: str
    content: str
    fields: dict[str, str]
    blocked: str | None = None


class BlueprintAdoptionPreview(BaseModel):
    novel_id: str
    blueprint_id: str
    revision: int
    published_revision: int | None
    items: list[BlueprintAdoptionItem]
    warnings: list[str]


class BlueprintCreatedItem(BaseModel):
    key: str
    id: str
    kind: str
    name: str


class BlueprintAdoptionResult(BaseModel):
    novel_id: str
    blueprint_id: str
    revision: int
    published_revision: int
    created: list[BlueprintCreatedItem]
