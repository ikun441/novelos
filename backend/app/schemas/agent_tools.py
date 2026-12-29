"""Author consent and separate, untrusted model replies for Agent tools."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


Revision = Annotated[int, Field(ge=1, le=2**53 - 1)]
Identifier = Annotated[str, Field(min_length=1, max_length=120, pattern=r"^\S+$")]


class RunToolRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    name: Literal["create_proposal"]
    profile_id: Identifier
    profile_revision: Revision
    team_revision: Revision | None = None
    chapter_id: Identifier
    target_revision: Revision
    confirmed: bool

    @field_validator("confirmed")
    @classmethod
    def require_confirmation(cls, value: bool) -> bool:
        if not value:
            raise ValueError("请确认本轮工具的使用范围。")
        return value


class ToolReply(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    @field_validator("*", check_fields=False)
    @classmethod
    def check_text(cls, value: str) -> str:
        if not value.strip() or "\x00" in value:
            raise ValueError("工具结果字段无效。")
        value.encode("utf-8")
        return value


class ProposalReply(ToolReply):
    tool: Literal["create_proposal"]
    title: str = Field(min_length=1, max_length=160)
    reason: str = Field(min_length=1, max_length=4000)
    suggested_content: str = Field(min_length=1, max_length=200000, repr=False)


class DeclinedReply(ToolReply):
    tool: Literal["none"]
    message: str = Field(min_length=1, max_length=4000)
