from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


StoryTimeValue = Annotated[int, Field(strict=True, ge=-1_000_000_000, le=1_000_000_000)]
PlotLineId = Annotated[str, Field(strict=True, min_length=1, max_length=120)]


class StoryTimeRange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    axis: Literal["world", "narrative"]
    start: StoryTimeValue
    end: StoryTimeValue

    @model_validator(mode="after")
    def ordered_range(self) -> "StoryTimeRange":
        if self.start > self.end:
            raise ValueError("时间段起点不能晚于终点。")
        return self


class StoryContextSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plot_line_ids: list[PlotLineId] = Field(default_factory=list, max_length=30, strict=True)
    include_plot_graph: bool = Field(default=True, strict=True)
    time_range: StoryTimeRange | None = None

    @property
    def has_story_selection(self) -> bool:
        return bool(self.plot_line_ids) or self.time_range is not None

    @field_validator("plot_line_ids")
    @classmethod
    def unique_plot_line_ids(cls, values: list[str]) -> list[str]:
        if any(not value.strip() or "\x00" in value for value in values):
            raise ValueError("剧情线标识不能为空或包含空字符。")
        return list(dict.fromkeys(values))
