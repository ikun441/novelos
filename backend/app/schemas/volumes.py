"""Whole-directory volume updates and chapter metadata projections."""
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


Identifier = Annotated[str, Field(min_length=1, max_length=120)]


class VolumeInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: Identifier | None = None
    title: str = Field(min_length=1, max_length=100)
    summary: str = Field(default="", max_length=4000)
    chapter_ids: list[Identifier]

    @field_validator("id")
    @classmethod
    def existing_id(cls, value):
        if value is None or not value.strip():
            raise ValueError("已有卷的 ID 不能为空，新建卷请省略 ID。")
        return value

    @field_validator("title")
    @classmethod
    def normalize_title(cls, title: str) -> str:
        if not title.strip():
            raise ValueError("卷名不能为空。")
        return title.strip()

    @field_validator("title", "summary")
    @classmethod
    def valid_text(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("卷名和摘要不能包含空字符。")
        return value


class VolumeStructureUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    structure_revision: int = Field(ge=1, le=2**53 - 1)
    volumes: list[VolumeInput] = Field(max_length=500)

    @model_validator(mode="after")
    def distinct_volumes_and_chapters(self):
        if len({volume.title for volume in self.volumes}) != len(self.volumes):
            raise ValueError("同一作品内卷名不能重复。")
        volume_ids = [volume.id for volume in self.volumes if volume.id is not None]
        if len(volume_ids) != len(set(volume_ids)):
            raise ValueError("同一卷不能重复提交。")
        assigned = set()
        for volume in self.volumes:
            for chapter_id in volume.chapter_ids:
                if not chapter_id.strip() or chapter_id in assigned:
                    raise ValueError("章节 ID 不能为空，每个章节只能归入一卷且不能重复。")
                assigned.add(chapter_id)
        return self


class VolumeRecord(BaseModel):
    id: str
    novel_id: str
    title: str
    summary: str
    chapter_ids: list[str]


class VolumeChapterSummary(BaseModel):
    id: str
    title: str
    position: int
    revision: int
    status: str


class VolumeStructure(BaseModel):
    novel_id: str
    structure_revision: int
    volumes: list[VolumeRecord]
    chapters: list[VolumeChapterSummary]
