"""Author consent and separate, untrusted model replies for Agent tools."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


Revision = Annotated[int, Field(ge=1, le=2**53 - 1)]
Identifier = Annotated[str, Field(min_length=1, max_length=120, pattern=r"^\S+$")]


class QuoteSource(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    chapter_id: Identifier
    revision: Revision


class ToolConsent(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    profile_id: Identifier
    profile_revision: Revision
    team_revision: Revision | None = None
    target_revision: Revision
    quote_chapters: tuple[QuoteSource, ...] = Field(default=(), max_length=8, strict=False)
    confirmed: bool

    @field_validator("quote_chapters")
    @classmethod
    def validate_sources(cls, value: tuple[QuoteSource, ...]) -> tuple[QuoteSource, ...]:
        if len({item.chapter_id for item in value}) != len(value):
            raise ValueError("提案引用章节不可重复。")
        return value

    @field_validator("confirmed")
    @classmethod
    def require_confirmation(cls, value: bool) -> bool:
        if not value:
            raise ValueError("请确认本轮工具的使用范围。")
        return value


class RunToolRequest(ToolConsent):
    name: Literal["create_proposal"]
    chapter_id: Identifier


class EntityToolRequest(ToolConsent):
    name: Literal["create_character_proposal", "create_world_proposal"]
    entity_id: Identifier


ProposalToolRequest = Annotated[RunToolRequest | EntityToolRequest, Field(discriminator="name")]


class ToolReply(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    @field_validator("title", "reason", "suggested_content", "message", "chapter_id", "excerpt", check_fields=False)
    @classmethod
    def check_text(cls, value: str) -> str:
        if not value.strip() or "\x00" in value:
            raise ValueError("工具结果字段无效。")
        value.encode("utf-8")
        return value


class ChapterQuote(ToolReply):
    chapter_id: Identifier
    excerpt: str = Field(min_length=1, max_length=500, repr=False)


class ProposalReply(ToolReply):
    tool: Literal["create_proposal", "create_character_proposal", "create_world_proposal"]
    title: str = Field(min_length=1, max_length=160)
    reason: str = Field(min_length=1, max_length=4000)
    suggested_content: str = Field(min_length=1, max_length=200000, repr=False)
    chapter_quotes: tuple[ChapterQuote, ...] = Field(default=(), min_length=1, max_length=8, strict=False, repr=False)

    @field_validator("chapter_quotes")
    @classmethod
    def unique_quotes(cls, value: tuple[ChapterQuote, ...]) -> tuple[ChapterQuote, ...]:
        if len(set(value)) != len(value):
            raise ValueError("不可重复引用同一段原文。")
        return value


class DeclinedReply(ToolReply):
    tool: Literal["none"]
    message: str = Field(min_length=1, max_length=4000)
