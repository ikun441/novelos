import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.app.services.research_extract import MAX_TEXT_CHARS

ResearchStatus = Literal["external", "pending"]
ResearchFormat = Literal["note", "md", "txt", "pdf", "docx"]
TargetType = Literal["chapter", "entity", "plot_node"]
Revision = Annotated[int, Field(ge=1, le=2**53 - 1)]
Tag = Annotated[str, Field(min_length=1, max_length=40)]
CONTROLS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")


class ResearchInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    @field_validator("*")
    @classmethod
    def valid_text(cls, value):
        if isinstance(value, str) and CONTROLS.search(value):
            raise ValueError("不支持控制字符。")
        return value


class ResearchDocumentSelection(ResearchInput):
    id: str = Field(min_length=1, max_length=120, pattern=r"\S")
    revision: Revision


class ResearchExtract(ResearchInput):
    filename: str = Field(min_length=1, max_length=500)
    data_base64: str = Field(min_length=1)


class ResearchFields(ResearchInput):
    title: str = Field(min_length=1, max_length=160)
    source: str = Field(default="", max_length=500)
    category: str = Field(default="未分类", min_length=1, max_length=60)
    tags: list[Tag] = Field(default_factory=list, max_length=16)
    status: ResearchStatus = "external"
    content: str = Field(min_length=1, max_length=MAX_TEXT_CHARS)

    @field_validator("title", "category", "source")
    @classmethod
    def trim_metadata(cls, value, info):
        if info.field_name != "source" and not value.strip():
            raise ValueError("请填写标题与分类。")
        return value.strip()

    @field_validator("content")
    @classmethod
    def nonempty(cls, value):
        if not value.strip():
            raise ValueError("资料正文不能为空。")
        return value

    @field_validator("tags")
    @classmethod
    def normalize_tags(cls, values):
        tags = [tag.strip() for tag in values]
        if any(not tag or CONTROLS.search(tag) for tag in tags):
            raise ValueError("标签不可为空或包含控制字符。")
        return list(dict.fromkeys(tags))


class ResearchCreate(ResearchFields):
    format: ResearchFormat = "note"


class ResearchUpdate(ResearchFields):
    revision: Revision


class CitationCreate(ResearchInput):
    revision: Revision
    start: int = Field(ge=0, lt=MAX_TEXT_CHARS)
    end: int = Field(ge=1, le=MAX_TEXT_CHARS)
    quote: str = Field(min_length=1, max_length=2000)
    note: str = Field(default="", max_length=500)
    target_type: TargetType | None = None
    target_id: str | None = Field(default=None, min_length=1, max_length=120)

    @model_validator(mode="after")
    def validate_selection(self):
        if self.end - self.start != len(self.quote):
            raise ValueError("引文长度与选区不一致。")
        if (self.target_type is None) != (self.target_id is None):
            raise ValueError("请同时选择关联类型和对象。")
        return self
