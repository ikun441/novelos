"""Validated contracts for named model providers and write-only credentials."""
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator


class AgentProviderCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    base_url: str = Field(min_length=1, max_length=2048)
    model: str = Field(min_length=1, max_length=120)
    api_format: Literal["responses", "chat_completions"] = "responses"
    streaming: bool = True

    @field_validator("name", "model")
    @classmethod
    def trim_required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("该字段不能为空。")
        return value

    @field_validator("base_url")
    @classmethod
    def validate_base_url(cls, value: str) -> str:
        value = value.strip().rstrip("/")
        parsed = urlsplit(value)
        if (parsed.scheme not in ("http", "https") or not parsed.hostname
                or parsed.username or parsed.password or parsed.query or parsed.fragment):
            raise ValueError("Base URL 必须是有效的 HTTP(S) 地址，且不能包含凭据、查询或片段。")
        return value


class AgentProviderUpdate(AgentProviderCreate):
    revision: int = Field(ge=1, strict=True)


class AgentProviderRecord(BaseModel):
    id: str
    name: str
    base_url: str
    model: str
    api_format: str
    streaming: bool
    has_api_key: bool
    revision: int
    created_at: str
    updated_at: str


class AgentProviderSecretWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    api_key: str = Field(min_length=1, max_length=2000)

    @field_validator("api_key")
    @classmethod
    def validate_api_key(cls, value: str) -> str:
        value = value.strip()
        if not value or "\n" in value or "\r" in value:
            raise ValueError("API Key 格式无效。")
        return value
