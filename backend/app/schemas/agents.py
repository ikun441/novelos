"""Validated Agent profile configuration contracts."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.app.services.agent_capabilities import AGENT_CAPABILITY_CODES, validate_capability_values


class AgentModelParameters(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    temperature: float | None = Field(default=None, ge=0, le=2)
    top_p: float | None = Field(default=None, ge=0, le=1)
    max_output_tokens: int | None = Field(default=None, ge=1, le=64000, strict=True)
    reasoning_effort: Literal["none", "minimal", "low", "medium", "high", "xhigh"] | None = None


class AgentProfileCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    novel_id: str | None = Field(default=None, max_length=120)
    name: str = Field(min_length=1, max_length=120)
    role: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=1000)
    system_prompt: str = Field(min_length=1, max_length=20000)
    work_goal: str = Field(default="", max_length=2000)
    behavior_constraints: str = Field(default="", max_length=4000)
    output_format: str = Field(default="", max_length=2000)
    session_memory_enabled: bool = Field(default=True, strict=True)
    model: str | None = Field(default=None, max_length=120)
    provider_id: str | None = Field(default=None, max_length=120)
    model_params: AgentModelParameters = Field(default_factory=AgentModelParameters)
    capabilities: list[str] = Field(default_factory=list, max_length=len(AGENT_CAPABILITY_CODES))
    failure_policy: Literal["stop", "continue", "retry"] = "stop"
    enabled: bool = True

    @field_validator("name", "role", "system_prompt")
    @classmethod
    def trim_required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("该字段不能为空。")
        return value

    @field_validator("work_goal", "behavior_constraints", "output_format")
    @classmethod
    def trim_behavior_text(cls, value: str) -> str:
        return value.strip()

    @field_validator("model")
    @classmethod
    def trim_model(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None

    @field_validator("provider_id")
    @classmethod
    def trim_provider_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None

    @field_validator("novel_id")
    @classmethod
    def trim_novel_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None

    @field_validator("capabilities")
    @classmethod
    def validate_capabilities(cls, values: list[str]) -> list[str]:
        return validate_capability_values(values)


class AgentProfileUpdate(AgentProfileCreate):
    revision: int = Field(ge=1, strict=True)


class AgentLongTermMemoryUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    profile_revision: int = Field(ge=1, le=2**53 - 1, strict=True)
    revision: int = Field(ge=0, le=2**53 - 1, strict=True)
    shared: bool = Field(strict=True)
    content: str = Field(max_length=2000, strict=True, repr=False)

    @field_validator("content")
    @classmethod
    def clean_content(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("长期记忆包含无效字符。")
        return value.strip()


class AgentLongTermMemoryRecord(AgentLongTermMemoryUpdate):
    novel_id: str
    profile_id: str
    updated_at: str | None
    digest: str | None = Field(pattern=r"^[0-9a-f]{64}$")


class AgentProjectMemoryFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    profile_revision: int = Field(ge=1, le=2**53 - 1, strict=True)
    revision: int = Field(ge=0, le=2**53 - 1, strict=True)
    content: str = Field(max_length=4000, strict=True)
    enabled: bool = Field(strict=True)

    @field_validator("content")
    @classmethod
    def clean_content(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("作品记忆包含无效字符。")
        return value.strip()

    @model_validator(mode="after")
    def check_enabled(self):
        if self.enabled and not self.content:
            raise ValueError("启用前请填写作品记忆。")
        return self


class AgentProjectMemoryUpdate(AgentProjectMemoryFields):
    recipient_digest: str | None = Field(default=None, strict=True, pattern=r"^[0-9a-f]{64}$")


class MemoryRecipient(BaseModel):
    origin: str
    model: str
    api_format: Literal["responses", "chat_completions"]
    digest: str = Field(pattern=r"^[0-9a-f]{64}$")


class AgentMemoryDestination(BaseModel):
    novel_id: str
    profile_id: str
    profile_revision: int
    recipient: MemoryRecipient | None


class AgentProjectMemoryRecord(AgentProjectMemoryFields):
    novel_id: str
    profile_id: str
    updated_at: str | None
    recipient: MemoryRecipient | None


class AgentAvatarUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision: int = Field(ge=1, strict=True)
    avatar_data_url: str | None = Field(max_length=2_800_000)


class AgentProfileRecord(BaseModel):
    id: str
    novel_id: str | None
    name: str
    role: str
    description: str
    avatar_url: str | None
    system_prompt: str
    work_goal: str
    behavior_constraints: str
    output_format: str
    session_memory_enabled: bool
    model: str | None
    provider_id: str | None
    model_params: AgentModelParameters
    capabilities: list[str]
    failure_policy: str
    enabled: bool
    revision: int
    created_at: str
    updated_at: str


class AgentTeamMemberInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    profile_id: str = Field(min_length=1, max_length=120)
    responsibility: str = Field(default="", max_length=1000)
    depends_on: list[str] = Field(default_factory=list, max_length=64)

    @field_validator("profile_id")
    @classmethod
    def validate_profile_id(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Agent 标识不能为空。")
        return value

    @field_validator("responsibility")
    @classmethod
    def trim_responsibility(cls, value: str) -> str:
        return value.strip()

    @field_validator("depends_on")
    @classmethod
    def unique_dependencies(cls, values: list[str]) -> list[str]:
        normalized = [value.strip() for value in values]
        if any(not value for value in normalized) or len(normalized) != len(set(normalized)):
            raise ValueError("依赖列表包含空项或重复 Agent。")
        return normalized


class AgentTeamCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    novel_id: str = Field(min_length=1, max_length=120)
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2000)
    leader_profile_id: str | None = Field(default=None, max_length=120)
    members: list[AgentTeamMemberInput] = Field(min_length=1, max_length=64)

    @field_validator("novel_id", "name")
    @classmethod
    def trim_required_values(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("该字段不能为空。")
        return value

    @field_validator("description")
    @classmethod
    def trim_description(cls, value: str) -> str:
        return value.strip()

    @field_validator("leader_profile_id")
    @classmethod
    def trim_leader(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None

    @field_validator("members")
    @classmethod
    def unique_member_profiles(cls, values: list[AgentTeamMemberInput]) -> list[AgentTeamMemberInput]:
        profile_ids = [member.profile_id for member in values]
        if len(profile_ids) != len(set(profile_ids)):
            raise ValueError("团队成员不能重复。")
        return values


class AgentTeamUpdate(AgentTeamCreate):
    revision: int = Field(ge=1, strict=True)


class AgentTeamMemberRecord(AgentTeamMemberInput):
    name: str
    role: str
    position: int


class AgentTeamRecord(BaseModel):
    id: str
    novel_id: str
    name: str
    description: str
    leader_profile_id: str | None
    members: list[AgentTeamMemberRecord]
    revision: int
    created_at: str
    updated_at: str
