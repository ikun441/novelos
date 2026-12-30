"""Request contracts for the original writing workflows."""
from typing import Annotated, Literal
from datetime import date
import base64
import binascii
from io import BytesIO
import math
import re
import warnings
from PIL import Image, UnidentifiedImageError
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, HttpUrl, field_validator, model_validator

from backend.app.schemas.agent_tools import EntityToolRequest, ProposalToolRequest
from backend.app.schemas.research import ResearchDocumentSelection
from backend.app.schemas.story_context import StoryContextSelection

class NovelCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=2000)
    genre: str = Field(default="玄幻", min_length=1, max_length=20)
    cover: Literal["moon", "sea", "mountain", "rose"] = "moon"
    target: int = Field(default=80000, ge=100, le=10000000)

    @field_validator("genre")
    @classmethod
    def normalize_genre(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("创作类型不能为空。")
        return value


class NovelPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=2000)
    genre: str | None = Field(default=None, min_length=1, max_length=20)
    target: int | None = Field(default=None, ge=100, le=10000000)
    status: Literal["写作中", "已完结"] | None = None
    archived: bool | None = None

    @field_validator("genre")
    @classmethod
    def normalize_genre(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("创作类型不能为空。")
        return value


class ChapterCreate(BaseModel):
    title: str = Field(default="未命名章节", min_length=1, max_length=120)
    content: str = Field(default="", max_length=200000)
    source: Literal["editor", "agent", "restore", "import", "manual"] = "editor"
    summary: str = Field(default="", max_length=500)


class ChapterPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=120)
    content: str = Field(max_length=200000)
    status: Literal["草稿", "写作中", "已完成"] = "写作中"
    revision: int = Field(ge=1)
    utc_offset: int = Field(default=480, ge=-720, le=840)
    source: Literal["editor", "agent", "restore", "import", "manual"] = "editor"
    summary: str = Field(default="", max_length=500)


class ChapterRestoreRequest(BaseModel):
    revision: int = Field(ge=1)


class ChapterVersionMark(BaseModel):
    revision: int = Field(ge=1)
    label: str = Field(min_length=1, max_length=80)

    @field_validator("label")
    @classmethod
    def normalize_label(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("版本标记不能为空。")
        return value


class ChapterOrderPatch(BaseModel):
    structure_revision: int = Field(ge=1)
    chapter_ids: list[str] = Field(min_length=1, max_length=10000)

    @field_validator("chapter_ids")
    @classmethod
    def require_unique_chapters(cls, values: list[str]) -> list[str]:
        if any(not value.strip() for value in values) or len(set(values)) != len(values):
            raise ValueError("章节列表包含空项或重复章节。")
        return values


RUN_IMAGE_MAX_BYTES = 2 * 1024 * 1024
RUN_IMAGE_MAX_TOTAL_BYTES = 6 * 1024 * 1024
RUN_IMAGE_DATA_URL_MAX_LENGTH = ((RUN_IMAGE_MAX_BYTES + 2) // 3) * 4 + 40
RUN_IMAGE_FORMATS = {"png": "PNG", "jpeg": "JPEG", "webp": "WEBP"}


class RunImage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    data_url: str = Field(min_length=1, max_length=RUN_IMAGE_DATA_URL_MAX_LENGTH)

    @field_validator("data_url")
    @classmethod
    def validate_image(cls, value: str) -> str:
        match = re.fullmatch(r"data:image/(png|jpeg|webp);base64,([A-Za-z0-9+/]*={0,2})", value)
        if match is None:
            raise ValueError("图片只允许 PNG、JPEG 或 WebP 的 base64 data URL。")
        try:
            raw = base64.b64decode(match.group(2), validate=True)
            if len(raw) > RUN_IMAGE_MAX_BYTES:
                raise ValueError("单张图片不能超过 2 MiB。")
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with Image.open(BytesIO(raw)) as image:
                    if image.format != RUN_IMAGE_FORMATS[match.group(1)]:
                        raise ValueError("图片实际格式与 data URL 类型不符。")
                    if image.width * image.height > 20_000_000:
                        raise ValueError("图片像素尺寸超过支持范围。")
                    image.verify()
        except (binascii.Error, OSError, ValueError, UnidentifiedImageError, Image.DecompressionBombError, Image.DecompressionBombWarning) as error:
            raise ValueError("图片无效、过大或格式不符。") from error
        return value


def _validate_image_total(images: list[RunImage], label: str) -> list[RunImage]:
    total_bytes = sum(
        ((len(image.data_url.partition(",")[2]) * 3) // 4)
        - image.data_url.partition(",")[2].count("=")
        for image in images
    )
    if total_bytes > RUN_IMAGE_MAX_TOTAL_BYTES:
        raise ValueError(f"{label}图片总大小不能超过 6 MiB。")
    return images


class ChapterAssistRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal[
        "continue", "expand", "shorten", "rewrite", "style",
        "logic", "character", "world", "emotion", "pacing", "proposal",
    ]
    revision: int = Field(ge=1)
    selected_text: str = Field(min_length=1, max_length=20000)
    entity_ids: list[str] = Field(default_factory=list, max_length=8)
    instruction: str = Field(default="", max_length=1000)
    images: list[RunImage] = Field(default_factory=list, max_length=3)

    @field_validator("entity_ids")
    @classmethod
    def unique_entity_ids(cls, values: list[str]) -> list[str]:
        if any(not value.strip() for value in values) or len(set(values)) != len(values):
            raise ValueError("设定列表包含空项或重复项目。")
        return values

    @model_validator(mode="after")
    def validate_image_total(self):
        _validate_image_total(self.images, "选区辅助")
        return self


class NoteCreate(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    content: str = Field(min_length=1, max_length=20000)
    tag: str = Field(default="随想", max_length=20)
    novel_id: str | None = None
    color: Literal["violet", "sand", "green", "rose"] = "violet"


class EntityRelationship(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_type: Literal["entity", "chapter"]
    target_id: str = Field(min_length=1, max_length=120)
    relation: str = Field(default="关联", min_length=1, max_length=40)
    evidence: str = Field(default="", max_length=1000)


class WorldRuleDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    conditions: list[str] = Field(default_factory=list, max_length=50)
    applicability: str = Field(default="", max_length=2000)
    exceptions: list[str] = Field(default_factory=list, max_length=50)
    related_rule_ids: list[str] = Field(default_factory=list, max_length=50)
    first_chapter_id: str | None = Field(default=None, max_length=120)

    @field_validator("conditions", "exceptions")
    @classmethod
    def normalize_rule_lines(cls, values: list[str]) -> list[str]:
        normalized = [value.strip() for value in values if value.strip()]
        if any(len(value) > 500 for value in normalized):
            raise ValueError("规则条目不能超过 500 个字符。")
        return normalized


class WorldRuleEvidenceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chapter_id: str = Field(min_length=1, max_length=120)
    rule_revision: int = Field(ge=1, strict=True)
    chapter_revision: int = Field(ge=1, strict=True)
    excerpt: str = Field(min_length=1, max_length=3000)
    quote_start: int | None = Field(default=None, ge=0, strict=True)
    evidence_type: Literal["supports", "contradicts", "exception"]
    note: str = Field(default="", max_length=1000)

    @field_validator("excerpt")
    @classmethod
    def require_nonblank_excerpt(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("证据原文不能为空。")
        return value


class CharacterProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: str = Field(default="人物", min_length=1, max_length=80)
    identity: str = Field(default="", max_length=1000, exclude_if=lambda value: not value)
    tone: Literal["violet", "green", "sand", "rose"] = "violet"
    aliases: list[str] = Field(default_factory=list, max_length=50)
    appearance: str = Field(default="", max_length=2000)
    age: str = Field(default="", max_length=50)
    gender: str = Field(default="", max_length=80)
    occupation: str = Field(default="", max_length=120)
    origin: str = Field(default="", max_length=2000)
    family: str = Field(default="", max_length=2000)
    growth: str = Field(default="", max_length=3000)
    personality: str = Field(default="", max_length=2000)
    arc: str = Field(default="", max_length=2000)
    core_goal: str = Field(default="", max_length=1000, exclude_if=lambda value: not value)
    external_goal: str = Field(default="", max_length=1000)
    core_desire: str = Field(default="", max_length=1000)
    fear: str = Field(default="", max_length=1000)
    secret: str = Field(default="", max_length=2000)
    abilities: str = Field(default="", max_length=2000)
    weaknesses: str = Field(default="", max_length=2000)
    inner_conflict: str = Field(default="", max_length=1000)
    core_contradiction: str = Field(default="", max_length=1000)
    representative_voice: str = Field(default="", max_length=1000)
    known: str = Field(default="", max_length=2000)
    unknown: str = Field(default="", max_length=2000)
    ending: str = Field(default="", max_length=2000)
    notes: str = Field(default="", max_length=6000)
    custom_fields: dict[str, str] = Field(default_factory=dict, max_length=100)

    @field_validator("custom_fields")
    @classmethod
    def validate_character_custom_fields(cls, values: dict[str, str]):
        if any(not key.strip() or len(key) > 80 or len(value) > 3000 for key, value in values.items()):
            raise ValueError("扩展字段名称限 80 字，内容限 3000 字，名称不能为空。")
        return values

    @field_validator("role")
    @classmethod
    def normalize_character_role(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("人物身份不能为空。")
        return value


class JungFunction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    strength: int | None = Field(default=None, ge=0, le=100, strict=True)
    description: str = Field(default="", max_length=1000, exclude_if=lambda value: not value)
    preference: str = Field(default="", max_length=1000, exclude_if=lambda value: not value)
    evidence: str = Field(default="", max_length=2000)
    notes: str = Field(default="", max_length=2000, exclude_if=lambda value: not value)


class JungFunctions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    Ni: JungFunction = Field(default_factory=JungFunction)
    Ne: JungFunction = Field(default_factory=JungFunction)
    Si: JungFunction = Field(default_factory=JungFunction)
    Se: JungFunction = Field(default_factory=JungFunction)
    Ti: JungFunction = Field(default_factory=JungFunction)
    Te: JungFunction = Field(default_factory=JungFunction)
    Fi: JungFunction = Field(default_factory=JungFunction)
    Fe: JungFunction = Field(default_factory=JungFunction)


class JungProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    functions: JungFunctions = Field(default_factory=JungFunctions)
    preference: str = Field(default="", max_length=2000)
    notes: str = Field(default="", max_length=6000)


class OceanTrait(BaseModel):
    model_config = ConfigDict(extra="forbid")

    score: int | None = Field(default=None, ge=0, le=100, strict=True)
    description: str = Field(default="", max_length=1000)
    behavior: str = Field(default="", max_length=2000)
    evidence: str = Field(default="", max_length=2000)
    chapter_id: str | None = Field(default=None, min_length=1, max_length=120)

    @model_validator(mode="after")
    def validate_evidence_reference(self):
        if self.chapter_id and not self.evidence.strip():
            raise ValueError("关联证据章节前请先填写对应的行为线索。")
        return self


class OceanProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    openness: OceanTrait = Field(default_factory=OceanTrait)
    conscientiousness: OceanTrait = Field(default_factory=OceanTrait)
    extraversion: OceanTrait = Field(default_factory=OceanTrait)
    agreeableness: OceanTrait = Field(default_factory=OceanTrait)
    neuroticism: OceanTrait = Field(default_factory=OceanTrait)
    notes: str = Field(default="", max_length=6000)


class BaziPillar(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stem: str = Field(default="", max_length=4)
    branch: str = Field(default="", max_length=4)
    tenGod: str = Field(default="", max_length=20)


class BaziPillars(BaseModel):
    model_config = ConfigDict(extra="forbid")

    year: BaziPillar = Field(default_factory=BaziPillar)
    month: BaziPillar = Field(default_factory=BaziPillar)
    day: BaziPillar = Field(default_factory=BaziPillar)
    hour: BaziPillar = Field(default_factory=BaziPillar)


class BaziElements(BaseModel):
    model_config = ConfigDict(extra="forbid")

    木: int | None = Field(default=None, ge=0, le=1000, strict=True)
    火: int | None = Field(default=None, ge=0, le=1000, strict=True)
    土: int | None = Field(default=None, ge=0, le=1000, strict=True)
    金: int | None = Field(default=None, ge=0, le=1000, strict=True)
    水: int | None = Field(default=None, ge=0, le=1000, strict=True)


class BaziProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    birthDate: str = Field(default="", max_length=10)
    birthTime: str = Field(default="", max_length=5)
    calendar: Literal["公历", "农历", "未注明"] = "未注明"
    timeZone: str = Field(default="", max_length=80)
    pillars: BaziPillars = Field(default_factory=BaziPillars)
    elements: BaziElements = Field(default_factory=BaziElements)
    notes: str = Field(default="", max_length=6000)

    @field_validator("birthDate")
    @classmethod
    def validate_birth_date(cls, value: str) -> str:
        if value:
            if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
                raise ValueError("出生日期格式应为 YYYY-MM-DD。")
            if int(value[:4]) < 1 or not 1 <= int(value[5:7]) <= 12 or not 1 <= int(value[8:]) <= 31:
                raise ValueError("出生日期的年月日超出范围。")
        return value

    @field_validator("birthTime")
    @classmethod
    def validate_birth_time(cls, value: str) -> str:
        if value and not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", value):
            raise ValueError("出生时间格式应为 HH:MM。")
        return value

    @model_validator(mode="after")
    def validate_calendar_date(self):
        if self.birthDate and self.calendar == "公历":
            date.fromisoformat(self.birthDate)
        return self


def _check_character_birth_record(record: BaziProfile) -> BaziProfile:
    if record.calendar == "农历" and record.birthDate.endswith("-31"):
        raise ValueError("农历日期不能超过三十日。")
    return record


CharacterBirthInput = Annotated[BaziProfile, AfterValidator(_check_character_birth_record)]


class EntityCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=80)
    kind: str = Field(default="角色", min_length=1, max_length=40)
    content: str = Field(min_length=1, max_length=20000)
    status: Literal["草稿", "待整理", "待确认", "已确认", "已归档"] = "草稿"
    tags: list[str] = Field(default_factory=list, max_length=50)
    scope: str = Field(default="", max_length=2000)
    relationships: list[EntityRelationship] = Field(default_factory=list, max_length=100)
    notes: str = Field(default="", max_length=6000)
    rule: WorldRuleDefinition | None = None
    character_profile: CharacterProfile | None = None
    jung: JungProfile | None = None
    bazi: CharacterBirthInput | None = None
    ocean: OceanProfile | None = None

    @field_validator("name", "kind")
    @classmethod
    def normalize_entity_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("名称和分类不能为空。")
        return value

    @field_validator("tags")
    @classmethod
    def normalize_entity_tags(cls, values: list[str]) -> list[str]:
        normalized = list(dict.fromkeys(value.strip() for value in values if value.strip()))
        if any(len(value) > 40 for value in normalized):
            raise ValueError("单个标签不能超过 40 个字符。")
        return normalized

    @model_validator(mode="after")
    def validate_rule_payload(self):
        if self.kind == "世界规则" and self.rule is None:
            self.rule = WorldRuleDefinition()
        if self.kind != "世界规则" and self.rule is not None:
            raise ValueError("只有世界规则条目可以包含规则字段。")
        if self.kind != "角色" and any((self.character_profile, self.jung, self.bazi, self.ocean)):
            raise ValueError("人物档案、心理模型和生辰八字仅适用于角色。")
        return self


class EntityUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=80)
    kind: str = Field(min_length=1, max_length=40)
    content: str = Field(min_length=1, max_length=20000)
    status: Literal["草稿", "待整理", "待确认", "已确认", "已归档"] | None = None
    tags: list[str] | None = Field(default=None, max_length=50)
    scope: str | None = Field(default=None, max_length=2000)
    relationships: list[EntityRelationship] | None = Field(default=None, max_length=100)
    notes: str | None = Field(default=None, max_length=6000)
    rule: WorldRuleDefinition | None = None
    character_profile: CharacterProfile | None = None
    jung: JungProfile | None = None
    bazi: CharacterBirthInput | None = None
    ocean: OceanProfile | None = None
    revision: int | None = Field(default=None, ge=1)

    @field_validator("name", "kind")
    @classmethod
    def normalize_entity_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("名称和分类不能为空。")
        return value

    @model_validator(mode="after")
    def validate_rule_payload(self):
        if self.kind != "世界规则" and self.rule is not None:
            raise ValueError("只有世界规则条目可以包含规则字段。")
        if self.kind != "角色" and any((self.character_profile, self.jung, self.bazi, self.ocean)):
            raise ValueError("人物档案、心理模型和生辰八字仅适用于角色。")
        return self


class EntityRestoreRequest(BaseModel):
    revision: int = Field(ge=1)


class CharacterStateVariable(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str = Field(min_length=1, max_length=40, pattern=r"^[a-zA-Z][a-zA-Z0-9_-]*$")
    label: str = Field(min_length=1, max_length=60)
    value_type: Literal["text", "number", "boolean"] = "text"
    value: str = Field(default="", max_length=500)

    @model_validator(mode="after")
    def validate_typed_value(self):
        if self.value_type == "number" and self.value:
            try:
                number = float(self.value)
            except ValueError as error:
                raise ValueError("数值状态必须填写有效数字。") from error
            if not __import__("math").isfinite(number):
                raise ValueError("数值状态必须是有限数字。")
        if self.value_type == "boolean" and self.value not in ("", "true", "false"):
            raise ValueError("布尔状态只能填写 true 或 false。")
        return self


class CharacterStateUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision: int = Field(ge=0)
    location_entity_id: str | None = Field(default=None, max_length=120)
    story_time: str = Field(default="", max_length=120)
    trigger_chapter_id: str | None = Field(default=None, max_length=120)
    faction_entity_id: str | None = Field(default=None, max_length=120)
    action: str = Field(default="", max_length=1000)
    goal: str = Field(default="", max_length=1000)
    mental_state: str = Field(default="", max_length=2000)
    recent_event_entity_id: str | None = Field(default=None, max_length=120)
    next_appearance_chapter_id: str | None = Field(default=None, max_length=120)
    variables: list[CharacterStateVariable] = Field(default_factory=list, max_length=100)
    reason: str = Field(default="", max_length=1000)
    chapter_id: str | None = Field(default=None, max_length=120)
    event_entity_id: str | None = Field(default=None, max_length=120)

    @model_validator(mode="after")
    def normalize_state_references(self):
        for primary, alias in (("trigger_chapter_id", "chapter_id"), ("recent_event_entity_id", "event_entity_id")):
            current, alternate = getattr(self, primary), getattr(self, alias)
            if alternate is not None and current is not None and current != alternate:
                raise ValueError("同一次状态变化不能指定两个不同的触发章节或事件。")
            if alternate is not None:
                setattr(self, primary, alternate)
        return self

    @field_validator("variables")
    @classmethod
    def unique_state_variables(cls, values: list[CharacterStateVariable]):
        if any(not item.label.strip() for item in values):
            raise ValueError("状态名称不能为空。")
        keys = [item.key for item in values]
        if len(keys) != len(set(keys)):
            raise ValueError("人物状态变量键不能重复。")
        return values


class CharacterStateSuggestionChanges(BaseModel):
    model_config = ConfigDict(extra="forbid")

    location_entity_id: str | None = Field(default=None, max_length=120)
    story_time: str | None = Field(default=None, max_length=120)
    trigger_chapter_id: str | None = Field(default=None, max_length=120)
    faction_entity_id: str | None = Field(default=None, max_length=120)
    action: str | None = Field(default=None, max_length=1000)
    goal: str | None = Field(default=None, max_length=1000)
    mental_state: str | None = Field(default=None, max_length=2000)
    recent_event_entity_id: str | None = Field(default=None, max_length=120)
    next_appearance_chapter_id: str | None = Field(default=None, max_length=120)
    variables: list[CharacterStateVariable] | None = Field(default=None, max_length=100)

    @model_validator(mode="after")
    def validate_partial_changes(self):
        if not self.model_fields_set:
            raise ValueError("状态建议至少需要包含一项变更。")
        for field in ("story_time", "action", "goal", "mental_state"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"状态建议字段 {field} 不能为 null。")
        if "variables" in self.model_fields_set and self.variables is None:
            raise ValueError("状态变量建议不能为 null。")
        keys = [item.key for item in self.variables or []]
        if len(keys) != len(set(keys)):
            raise ValueError("状态建议包含重复变量。")
        return self


class CharacterStateSuggestionProposal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    base_revision: int = Field(ge=0)
    changes: CharacterStateSuggestionChanges
    reason: str = Field(min_length=1, max_length=1000)
    evidence: str = Field(min_length=1, max_length=3000)

    @field_validator("reason", "evidence")
    @classmethod
    def normalize_suggestion_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("状态建议需要填写变化原因和剧情依据。")
        return value

    @model_validator(mode="after")
    def validate_variable_names(self):
        if any(not item.label.strip() for item in self.changes.variables or []):
            raise ValueError("状态名称不能为空。")
        return self


class CharacterKnowledgeInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=3000)
    awareness: Literal["known", "unknown", "suspected"] = "known"
    certainty: int = Field(default=100, ge=0, le=100, strict=True)
    target_type: Literal["entity", "chapter"] | None = None
    target_id: str | None = Field(default=None, max_length=120)
    source_chapter_id: str | None = Field(default=None, max_length=120)
    story_time: str = Field(default="", max_length=120)
    reason: str = Field(default="", max_length=1000)

    @field_validator("title")
    @classmethod
    def normalize_knowledge_title(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("认知条目名称不能为空。")
        return value

    @model_validator(mode="after")
    def validate_knowledge_target(self):
        if bool(self.target_type) != bool(self.target_id):
            raise ValueError("关联认知目标时，目标类型和目标 ID 必须同时填写。")
        return self


class CharacterKnowledgeCreate(CharacterKnowledgeInput):
    pass


class CharacterKnowledgeUpdate(CharacterKnowledgeInput):
    revision: int = Field(ge=1)


class CharacterAppearanceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chapter_id: str | None = Field(default=None, max_length=120)
    event_entity_id: str | None = Field(default=None, max_length=120)
    story_time: str = Field(default="", max_length=120)
    appearance_type: Literal["actual", "planned"] = "actual"
    role_in_scene: str = Field(default="", max_length=300)
    summary: str = Field(default="", max_length=3000)

    @model_validator(mode="after")
    def require_appearance_anchor(self):
        if not self.chapter_id and not self.story_time.strip():
            raise ValueError("出场记录需要关联章节或填写故事时间。")
        return self


class CharacterAppearanceCreate(CharacterAppearanceInput):
    pass


class CharacterAppearanceUpdate(CharacterAppearanceInput):
    revision: int = Field(ge=1)


class CharacterRelationshipInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    relation_type: str = Field(min_length=1, max_length=60)
    strength: int = Field(default=50, ge=0, le=100, strict=True)
    is_public: bool = True
    left_perception: str = Field(default="", max_length=1000)
    right_perception: str = Field(default="", max_length=1000)
    start_story_time: str = Field(default="", max_length=120)
    end_story_time: str = Field(default="", max_length=120)
    change_reason: str = Field(default="", max_length=1500)
    event_entity_id: str | None = Field(default=None, max_length=120)
    status: Literal["active", "historical"] = "active"

    @field_validator("relation_type")
    @classmethod
    def normalize_relation_type(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("关系类型不能为空。")
        return value

    @model_validator(mode="after")
    def validate_end_time(self):
        if self.status == "historical" and not self.end_story_time.strip():
            raise ValueError("结束关系需要填写结束故事时间。")
        if self.status == "active" and self.end_story_time:
            raise ValueError("当前关系不能填写结束故事时间。")
        return self


class CharacterRelationshipCreate(CharacterRelationshipInput):
    left_character_id: str = Field(min_length=1, max_length=120)
    right_character_id: str = Field(min_length=1, max_length=120)

    @model_validator(mode="after")
    def validate_distinct_characters(self):
        if self.left_character_id == self.right_character_id:
            raise ValueError("人物不能与自己建立关系。")
        return self


class CharacterRelationshipUpdate(CharacterRelationshipInput):
    revision: int = Field(ge=1)


class CharacterDomainRestoreRequest(BaseModel):
    revision: int = Field(ge=0)


class CharacterEventAnchor(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    revision: int = Field(ge=1, strict=True)
    entity_id: str | None = Field(default=None, min_length=1, max_length=120)
    new_name: str | None = Field(default=None, min_length=1, max_length=80)

    @model_validator(mode="after")
    def choose_one_anchor(self):
        if bool(self.entity_id) == bool(self.new_name):
            raise ValueError("请选择一条现有事件设定，或填写新的事件设定名称。")
        return self


class SettingsPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    base_url: HttpUrl
    model: str = Field(min_length=1, max_length=100)
    api_key: str | None = Field(default=None, max_length=500)
    api_format: Literal["responses", "chat_completions"] = "responses"
    streaming: bool = True
    daily_goal: int = Field(ge=100, le=100000)

    @field_validator("model")
    @classmethod
    def normalize_model(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("模型名称不能为空。")
        return value


ContextIdentifier = Annotated[str, Field(strict=True, min_length=1, max_length=120, pattern=r"^[^\x00]*[^\x00\s][^\x00]*$")]
RecipientRevisions = Annotated[dict[
    ContextIdentifier, Annotated[int, Field(strict=True, ge=1, le=2**53 - 1)],
], Field(min_length=1, max_length=64)]


class WorldMapSelection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    map_id: ContextIdentifier
    revision: int = Field(ge=1, le=2**53 - 1)
    object_ids: list[ContextIdentifier] = Field(min_length=1, max_length=32)

    @field_validator("object_ids")
    @classmethod
    def unique_objects(cls, values: list[str]) -> list[str]:
        if len(set(values)) != len(values):
            raise ValueError("不能重复选择地图对象。")
        return values


class ChapterVersionSelection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: ContextIdentifier
    chapter_id: ContextIdentifier
    revision: int = Field(ge=1, le=2**53 - 1)


class RunContextSelection(StoryContextSelection):
    mode: Literal["current", "selected", "adjacent", "full_book"] = "current"
    anchor_chapter_id: str | None = Field(default=None, max_length=120)
    chapter_ids: list[str] = Field(default_factory=list, max_length=10000)
    neighbor_count: int = Field(default=1, ge=1, le=5)
    entity_ids: list[str] = Field(default_factory=list, max_length=10000)
    decision_ids: list[Annotated[str, Field(min_length=1, max_length=120)]] = Field(default_factory=list, max_length=30)
    research_documents: list[ResearchDocumentSelection] = Field(default_factory=list, max_length=8, strict=True)
    world_map: WorldMapSelection | None = None
    chapter_versions: list[ChapterVersionSelection] = Field(default_factory=list, max_length=8, strict=True)

    @model_validator(mode="after")
    def validate_explicit_sources(self) -> "RunContextSelection":
        if len({document.id for document in self.research_documents}) != len(self.research_documents):
            raise ValueError("研究资料不能重复选择。")
        if len({version.id for version in self.chapter_versions}) != len(self.chapter_versions):
            raise ValueError("章节历史版本不能重复选择。")
        if ((self.research_documents or self.world_map or self.chapter_versions)
                and "mode" not in self.model_fields_set and self.anchor_chapter_id is None):
            self.mode = "selected"
        return self

    @field_validator("chapter_ids", "entity_ids", "decision_ids")
    @classmethod
    def unique_context_ids(cls, values: list[str]) -> list[str]:
        if any(not value.strip() for value in values) or len(set(values)) != len(values):
            raise ValueError("上下文列表包含空项或重复项目。")
        return values


class LongTermReference(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    revision: int = Field(ge=1, le=2**53 - 1, strict=True)
    digest: str = Field(strict=True, pattern=r"^[0-9a-f]{64}$")


class RunTaskMemory(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    profile_id: str = Field(min_length=1, max_length=120, strict=True)
    profile_revision: int = Field(ge=1, le=2**53 - 1, strict=True)
    role: Literal["planner", "world", "writer", "editor"] | None = None
    team_revision: int | None = Field(default=None, ge=1, le=2**53 - 1, strict=True)
    recipient_digest: str = Field(strict=True, pattern=r"^[0-9a-f]{64}$")
    content: str | None = Field(default=None, min_length=1, max_length=2000, strict=True, repr=False)
    long_term: LongTermReference | None = None

    @field_validator("content")
    @classmethod
    def clean_content(cls, value: str) -> str:
        if not value or not value.strip() or "\x00" in value:
            raise ValueError("任务记忆不能为空或包含无效字符。")
        return value.strip()

    @model_validator(mode="after")
    def require_reference(self):
        if not self.content and not self.long_term:
            raise ValueError("请填写任务记忆或选择长期记忆。")
        return self


class RunCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    novel_id: str
    team_id: str | None = Field(default=None, max_length=120)
    team_parallel: bool = Field(default=False, strict=True)
    character_id: str | None = Field(default=None, max_length=120)
    prompt: str = Field(min_length=1, max_length=6000)
    roles: list[Literal["planner", "world", "writer", "editor"]] = Field(default=["planner", "world", "writer", "editor"], min_length=1, max_length=4)
    agent_profile_ids: dict[Literal["planner", "world", "writer", "editor"], str] = Field(default_factory=dict, max_length=4)
    context: RunContextSelection = Field(default_factory=RunContextSelection)
    expected_story_snapshot: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    expected_story_recipients: RecipientRevisions | None = None
    expected_map_snapshot: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    expected_map_recipients: RecipientRevisions | None = None
    expected_version_snapshot: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    expected_version_recipients: RecipientRevisions | None = None
    images: list[RunImage] = Field(default_factory=list, max_length=3)
    task_memories: list[RunTaskMemory] = Field(default_factory=list, max_length=64, strict=True, repr=False)
    tool_request: ProposalToolRequest | None = None

    @field_validator("agent_profile_ids")
    @classmethod
    def validate_agent_profile_ids(cls, values: dict[str, str]) -> dict[str, str]:
        if any(not profile_id.strip() or len(profile_id) > 120 for profile_id in values.values()):
            raise ValueError("Agent 档案标识无效。")
        return values

    @field_validator("team_id")
    @classmethod
    def validate_team_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None

    @model_validator(mode="after")
    def validate_run_options(self):
        if self.expected_story_recipients is not None and not self.context.has_story_selection:
            raise ValueError("没有手选剧情资料时不可指定接收档案。")
        if self.context.world_map is not None:
            if self.character_id is not None or not self.expected_map_snapshot or not self.expected_map_recipients:
                raise ValueError("地图仅用于普通协作，须先核对预览与接收档案。")
        elif self.expected_map_snapshot is not None or self.expected_map_recipients is not None:
            raise ValueError("未选择地图时不能指定地图快照或接收档案。")
        if self.context.chapter_versions:
            if self.character_id is not None or not self.expected_version_snapshot or not self.expected_version_recipients:
                raise ValueError("章节历史仅用于普通协作，须先核对预览与接收档案。")
        elif self.expected_version_snapshot is not None or self.expected_version_recipients is not None:
            raise ValueError("未选择章节历史时不能指定其快照或接收档案。")
        if not self.team_id and "team_parallel" in self.model_fields_set:
            raise ValueError("仅使用 Agent 团队时可以指定并行执行选项。")
        if self.tool_request:
            tool = self.tool_request
            if self.character_id is not None or bool(self.team_id) != (tool.team_revision is not None):
                raise ValueError("工具仅适用于普通协作；使用团队须指定团队版本。")
            tool_role = "world" if isinstance(tool, EntityToolRequest) else "writer"
            if not self.team_id and (tool_role not in self.roles or self.agent_profile_ids.get(tool_role) != tool.profile_id):
                raise ValueError(f"请明确选择本轮 {tool_role} 角色的 Agent 档案。")
        if self.task_memories:
            if self.character_id or sum(len(item.content or "") for item in self.task_memories) > 8000:
                raise ValueError("任务记忆仅用于普通协作，每轮总计最多 8000 字。")
            targets = set()
            for item in self.task_memories:
                if not item.profile_id.strip():
                    raise ValueError("任务记忆需要有效档案。")
                if self.team_id:
                    if item.role is not None or item.team_revision is None:
                        raise ValueError("团队任务记忆需要团队版本，不可指定固定角色。")
                elif (not item.role or item.team_revision is not None or item.role not in self.roles
                      or self.agent_profile_ids.get(item.role) != item.profile_id):
                    raise ValueError("任务记忆仅可发送给本次选定的角色档案。")
                target = item.role or item.profile_id
                if target in targets:
                    raise ValueError("同一任务只能附带一份任务记忆。")
                targets.add(target)
        _validate_image_total(self.images, "本次协作")
        return self


class RunResume(BaseModel):
    model_config = ConfigDict(extra="forbid")

    novel_id: str = Field(min_length=1, max_length=120)
    confirm_retry: Literal[True]

    @field_validator("confirm_retry", mode="before")
    @classmethod
    def require_confirmation(cls, value: object) -> bool:
        if value is not True:
            raise ValueError("请明确确认重试尚未完成的步骤。")
        return True


class CharacterAnalysisRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    focus: Literal["all", "profile", "psychology", "continuity", "state_suggestion"] = "all"


WORLD_MAP_DATA_URL_LIMIT = 2 * 1024 * 1024
WorldMapIdentifier = Annotated[str, Field(min_length=1, max_length=120, pattern=r"\S")]
WorldMapColor = Annotated[str, Field(pattern=r"^(?:#[0-9A-Fa-f]{6}|none)$")]
_WORLD_MAP_NUMBER = re.compile(r"[-+]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][-+]?[0-9]+)?")
_WORLD_MAP_COMMANDS = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7}


def _world_map_arc_bounds(start, end, radii, rotation, large_arc, sweep):
    radius_x, radius_y = radii
    if not radius_x or not radius_y or start == end:
        return []
    angle = math.radians(rotation % 360)
    cosine, sine = math.cos(angle), math.sin(angle)
    delta_x, delta_y = (start[0] - end[0]) / 2, (start[1] - end[1]) / 2
    local_x = cosine * delta_x + sine * delta_y
    local_y = -sine * delta_x + cosine * delta_y
    distance = math.hypot(local_x / radius_x, local_y / radius_y)
    if not math.isfinite(distance) or distance == 0:
        raise ValueError("圆弧参数超出支持的数值精度。")
    if distance > 1:
        radius_x *= distance
        radius_y *= distance
        distance = 1
    factor = math.sqrt(max(0, 1 - distance * distance)) / distance
    if large_arc == sweep:
        factor = -factor
    center_local_x = factor * (local_y / radius_y) * radius_x
    center_local_y = -factor * (local_x / radius_x) * radius_y
    center_x = cosine * center_local_x - sine * center_local_y + (start[0] + end[0]) / 2
    center_y = sine * center_local_x + cosine * center_local_y + (start[1] + end[1]) / 2
    values = (radius_x, radius_y, center_x, center_y)
    if not all(math.isfinite(value) for value in values):
        raise ValueError("圆弧参数必须为有限数值。")
    start_vector = ((local_x - center_local_x) / radius_x, (local_y - center_local_y) / radius_y)
    end_vector = ((-local_x - center_local_x) / radius_x, (-local_y - center_local_y) / radius_y)
    start_angle = math.atan2(start_vector[1], start_vector[0])
    span = math.atan2(
        start_vector[0] * end_vector[1] - start_vector[1] * end_vector[0],
        start_vector[0] * end_vector[0] + start_vector[1] * end_vector[1],
    )
    if sweep and span < 0:
        span += math.tau
    elif not sweep and span > 0:
        span -= math.tau
    horizontal = math.atan2(-radius_y * sine, radius_x * cosine)
    vertical = math.atan2(radius_y * cosine, radius_x * sine)
    bounds = []
    for candidate in (horizontal, horizontal + math.pi, vertical, vertical + math.pi):
        progress = (candidate - start_angle) % math.tau if sweep else (start_angle - candidate) % math.tau
        if progress <= abs(span) + 1e-9:
            bounds.append((
                center_x + radius_x * cosine * math.cos(candidate) - radius_y * sine * math.sin(candidate),
                center_y + radius_x * sine * math.cos(candidate) + radius_y * cosine * math.sin(candidate),
            ))
    return bounds


def _validate_world_map_path(
    value: str, width: float, height: float, offset_x: float = 0, offset_y: float = 0,
) -> None:
    position = 0
    command = None
    previous_command = None
    previous_number = False
    current = (0.0, 0.0)
    subpath = current
    control = current
    has_segment = False

    def check_point(point):
        if not all(math.isfinite(coordinate) for coordinate in point):
            raise ValueError("路径坐标必须为有限数值。")
        translated_x, translated_y = point[0] + offset_x, point[1] + offset_y
        if not (-1e-7 <= translated_x <= width + 1e-7 and -1e-7 <= translated_y <= height + 1e-7):
            raise ValueError("路径坐标或圆弧超出地图边界。")

    def read_number(flag=False):
        nonlocal position, previous_number
        while position < len(value) and value[position] in " \t\r\n":
            position += 1
        if position < len(value) and value[position] == ",":
            if not previous_number:
                raise ValueError("路径分隔符无效。")
            position += 1
            while position < len(value) and value[position] in " \t\r\n":
                position += 1
        if flag:
            if position >= len(value) or value[position] not in "01":
                raise ValueError("圆弧标记必须为 0 或 1。")
            number = float(value[position])
            position += 1
        else:
            match = _WORLD_MAP_NUMBER.match(value, position)
            if match is None:
                raise ValueError("路径命令缺少有效参数。")
            number = float(match.group())
            position = match.end()
        if not math.isfinite(number):
            raise ValueError("路径参数必须为有限数值。")
        previous_number = True
        return number

    while position < len(value):
        while position < len(value) and value[position] in " \t\r\n":
            position += 1
        if position == len(value):
            break
        if value[position].isalpha():
            command = value[position]
            position += 1
            previous_number = False
            if previous_command is None and command not in "Mm":
                raise ValueError("路径必须从 M 或 m 命令开始。")
            if command in "Zz":
                current = subpath
                control = current
                previous_command = "Z"
                command = None
                continue
        if command is None or command.upper() not in _WORLD_MAP_COMMANDS:
            raise ValueError("路径包含不支持的命令。")
        kind = command.upper()
        arguments = [read_number(kind == "A" and index in (3, 4)) for index in range(_WORLD_MAP_COMMANDS[kind])]
        origin = current if command.islower() else (0.0, 0.0)

        def point_at(index):
            point = (arguments[index] + origin[0], arguments[index + 1] + origin[1])
            check_point(point)
            return point

        next_control = None
        if kind in ("M", "L", "T"):
            endpoint = point_at(0)
            if kind == "T":
                next_control = (2 * current[0] - control[0], 2 * current[1] - control[1]) if previous_command in ("Q", "T") else current
                check_point(next_control)
        elif kind == "H":
            endpoint = (arguments[0] + origin[0], current[1])
        elif kind == "V":
            endpoint = (current[0], arguments[0] + origin[1])
        elif kind == "C":
            point_at(0)
            next_control = point_at(2)
            endpoint = point_at(4)
        elif kind == "S":
            reflected = (2 * current[0] - control[0], 2 * current[1] - control[1]) if previous_command in ("C", "S") else current
            check_point(reflected)
            next_control = point_at(0)
            endpoint = point_at(2)
        elif kind == "Q":
            next_control = point_at(0)
            endpoint = point_at(2)
        else:
            if arguments[0] < 0 or arguments[1] < 0:
                raise ValueError("圆弧半径不能为负数。")
            endpoint = point_at(5)
            for bound in _world_map_arc_bounds(current, endpoint, arguments[:2], arguments[2], arguments[3], arguments[4]):
                check_point(bound)
        check_point(endpoint)
        current = endpoint
        control = next_control if next_control is not None else current
        previous_command = kind
        if kind == "M":
            subpath = current
            command = "l" if command.islower() else "L"
        else:
            has_segment = True
    if not has_segment:
        raise ValueError("路径必须包含至少一条绘制命令。")


class _WorldMapModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class WorldMapPoint(_WorldMapModel):
    x: float = Field(ge=0, le=10000)
    y: float = Field(ge=0, le=10000)


class WorldMapLayer(_WorldMapModel):
    id: WorldMapIdentifier
    name: str = Field(min_length=1, max_length=80)
    kind: Literal["geography", "administrative", "political", "cultural", "historical", "plot", "custom"]
    visible: bool = True
    locked: bool = False

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("图层名称不能为空。")
        return value.strip()


class WorldMapBinding(_WorldMapModel):
    target_type: Literal["entity", "chapter"]
    target_id: WorldMapIdentifier
    relation: str = Field(default="关联", max_length=80)
    evidence: str = Field(default="", max_length=1000)


class WorldMapObject(_WorldMapModel):
    id: WorldMapIdentifier
    layer_id: WorldMapIdentifier
    kind: Literal["polygon", "path", "marker", "label"]
    name: str = Field(default="", max_length=120)
    points: list[WorldMapPoint] = Field(default_factory=list, max_length=20000)
    path_data: str = Field(default="", max_length=100000)
    x: float = Field(default=0, ge=-10000, le=10000)
    y: float = Field(default=0, ge=-10000, le=10000)
    fill: WorldMapColor = "none"
    stroke: WorldMapColor = "#64748B"
    stroke_width: float = Field(default=1, ge=0, le=100)
    text: str = Field(default="", max_length=2000)
    bindings: list[WorldMapBinding] = Field(default_factory=list, max_length=100)
    notes: str = Field(default="", max_length=6000)

    @model_validator(mode="after")
    def validate_geometry(self):
        if self.kind == "polygon" and len(self.points) < 3:
            raise ValueError("多边形至少需要三个点。")
        if self.kind == "path" and len(self.points) < 2 and not self.path_data:
            raise ValueError("路径至少需要两个点或有效的 path_data。")
        if self.path_data:
            offset_x, offset_y = (self.x, self.y) if self.kind in ("polygon", "path") else (0, 0)
            _validate_world_map_path(self.path_data, 10000, 10000, offset_x, offset_y)
        return self


class WorldMapBackground(_WorldMapModel):
    data_url: str = Field(min_length=1, max_length=WORLD_MAP_DATA_URL_LIMIT)
    x: float = Field(default=0, ge=0, le=10000)
    y: float = Field(default=0, ge=0, le=10000)
    width: float = Field(gt=0, le=10000)
    height: float = Field(gt=0, le=10000)
    opacity: float = Field(default=1, ge=0, le=1)

    @field_validator("data_url")
    @classmethod
    def validate_image(cls, value: str) -> str:
        match = re.fullmatch(r"data:image/(png|jpeg|webp);base64,([A-Za-z0-9+/]*={0,2})", value)
        if match is None:
            raise ValueError("背景只允许 PNG、JPEG 或 WebP 的 base64 data URL。")
        try:
            raw = base64.b64decode(match.group(2), validate=True)
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with Image.open(BytesIO(raw)) as image:
                    if image.format != {"png": "PNG", "jpeg": "JPEG", "webp": "WEBP"}[match.group(1)]:
                        raise ValueError("背景实际格式与 data URL 类型不符。")
                    image.verify()
        except (binascii.Error, OSError, ValueError, UnidentifiedImageError, Image.DecompressionBombError, Image.DecompressionBombWarning) as error:
            raise ValueError("背景图片无效、过大或格式不符。") from error
        return value


class WorldMapDocument(_WorldMapModel):
    width: int = Field(default=1200, ge=100, le=10000)
    height: int = Field(default=800, ge=100, le=10000)
    layers: list[WorldMapLayer] = Field(default_factory=list, max_length=100)
    objects: list[WorldMapObject] = Field(default_factory=list, max_length=100000)
    background: WorldMapBackground | None = None

    @model_validator(mode="after")
    def validate_document(self):
        layer_ids = [layer.id for layer in self.layers]
        object_ids = [item.id for item in self.objects]
        if len(set(layer_ids)) != len(layer_ids) or len(set(object_ids)) != len(object_ids):
            raise ValueError("图层或对象 ID 不能重复。")
        valid_layers = set(layer_ids)
        for item in self.objects:
            if item.layer_id not in valid_layers:
                raise ValueError("地图对象引用的图层不存在。")
            offset_x, offset_y = (item.x, item.y) if item.kind in ("polygon", "path") else (0, 0)
            if item.kind in ("marker", "label") and not (
                0 <= item.x <= self.width and 0 <= item.y <= self.height
            ):
                raise ValueError("地图对象坐标超出画布边界。")
            if any(
                not (0 <= point.x + offset_x <= self.width and 0 <= point.y + offset_y <= self.height)
                for point in item.points
            ):
                raise ValueError("地图对象的点超出画布边界。")
            if item.path_data:
                _validate_world_map_path(item.path_data, self.width, self.height, offset_x, offset_y)
        if self.background and (
            self.background.x + self.background.width > self.width
            or self.background.y + self.background.height > self.height
        ):
            raise ValueError("地图背景超出画布边界。")
        return self


class WorldMapCreate(_WorldMapModel):
    name: str = Field(min_length=1, max_length=80)
    document: WorldMapDocument

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        value = value.strip()
        if not value or any(not character.isprintable() for character in value):
            raise ValueError("地图名称须为 1–80 个可见字符。")
        return value


class WorldMapUpdate(WorldMapCreate):
    revision: int = Field(ge=1)


class WorldMapSummary(_WorldMapModel):
    id: str
    novel_id: str
    name: str
    revision: int
    created_at: str
    updated_at: str
    object_count: int
    layer_count: int


class WorldMapRecord(_WorldMapModel):
    id: str
    novel_id: str
    name: str
    document: WorldMapDocument
    revision: int
    created_at: str
    updated_at: str


class WorldMapVersionSummary(_WorldMapModel):
    id: str
    map_id: str
    novel_id: str
    name: str
    revision: int
    source: Literal["migration", "update", "restore", "import"]
    restored_from_revision: int | None
    created_at: str
    object_count: int
    layer_count: int


class WorldMapVersionRecord(WorldMapVersionSummary):
    document: WorldMapDocument


class WorldMapRestore(_WorldMapModel):
    revision: int = Field(ge=1)
