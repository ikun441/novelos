"""Validated Agent profile configuration contracts."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.app.services.agent_capabilities import validate_capability_values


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
    model: str | None = Field(default=None, max_length=120)
    provider_id: str | None = Field(default=None, max_length=120)
    model_params: AgentModelParameters = Field(default_factory=AgentModelParameters)
    capabilities: list[str] = Field(default_factory=list, max_length=8)
    failure_policy: Literal["stop", "continue", "retry"] = "stop"
    enabled: bool = True

    @field_validator("name", "role", "system_prompt")
    @classmethod
    def trim_required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("该字段不能为空。")
        return value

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


class AgentProfileRecord(BaseModel):
    id: str
    novel_id: str | None
    name: str
    role: str
    description: str
    system_prompt: str
    model: str | None
    provider_id: str | None
    model_params: AgentModelParameters
    capabilities: list[str]
    failure_policy: str
    enabled: bool
    revision: int
    created_at: str
    updated_at: str
