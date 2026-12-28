import re
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass
from typing import get_args

from backend.app.schemas.blueprints import MODULE_LIMIT
from backend.app.schemas.plot import PlotEdgeKind, PlotLineKind, PlotNodeKind, PlotNodeLevel
from backend.app.services.blueprint_chapter_fields import (
    ASSIGNMENT_KIND, CHAPTER_KIND, CHAPTER_MARKUP, VOLUME_KIND, parse_chapter_fields,
)
from backend.app.services.blueprint_clue_fields import FORESHADOWING_KIND, foreshadowing_fields
from backend.app.services.blueprint_time_fields import EVENT_KIND, TIMELINE_KINDS, timeline_fields

STAGE_LABELS = {"world": "世界观", "characters": "人物", "plot": "剧情", "chapters": "章节规划"}
DEFAULT_KINDS = {"world": "设定", "characters": "角色", "plot": "支线"}
RELATIONSHIP_KIND = "人物关系"
MAP_KIND = "地图"
NODE_KIND = "剧情节点"
EDGE_KIND = "剧情连线"
ALLOWED_KINDS = {
    "chapters": (VOLUME_KIND, CHAPTER_KIND, ASSIGNMENT_KIND),
    "world": ("世界规则", "地点", "势力", "历史", "设定", "组织", MAP_KIND),
    "characters": ("角色", "人物", RELATIONSHIP_KIND),
    "plot": (*get_args(PlotLineKind), NODE_KIND, EDGE_KIND, FORESHADOWING_KIND, *TIMELINE_KINDS),
}
FIELD_LIMITS = {
    "身份": 80, "职业": 120, "核心目标": 1000, "恐惧": 1000,
    "人物弧光": 2000, "荣格八维": 6000, "大五人格": 6000,
}
RELATIONSHIP_LIMITS = {
    "人物甲": 80, "人物乙": 80, "甲方认知": 1000, "乙方认知": 1000,
    "关系强度": 3, "是否公开": 1, "开始时间": 120, "变化原因": 1500,
}
NODE_LIMITS = {"节点类型": 3, "等级": 1, "说明": 12000, "剧情线": MODULE_LIMIT}
EDGE_LIMITS = {"起点": 160, "终点": 160, "条件说明": 4000}
MAX_MODULE_LINES = 4000
MAX_MODULE_ENTRIES = 50
MAX_MAP_FEATURES = 50
MAX_HEADING_LENGTH = 256
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
HEADING = re.compile(r"^ {0,3}(#{1,2})(?:[ \t]+(.*)|$)")
INTRODUCTION = re.compile(r"(?:世界观?|人物|角色|剧情线?|故事|内容|模块)?(?:简介|前言|引言|概述|概览|总览|梗概|说明)")
CHARACTER_FIELD = re.compile(r"^ {0,3}(?:[-*+][ \t]+)?(" + "|".join(FIELD_LIMITS) + r")[ \t]*[：:](.*)$")
RELATIONSHIP_FIELD = re.compile(r" {0,3}(" + "|".join(RELATIONSHIP_LIMITS) + r")[ \t]*[：:](.*)$")
NODE_FIELD = re.compile(r" {0,3}(" + "|".join(NODE_LIMITS) + r")[ \t]*[：:](.*)$")
EDGE_FIELD = re.compile(r" {0,3}(" + "|".join(EDGE_LIMITS) + r")[ \t]*[：:](.*)$")
_LINE_SEPARATOR = re.compile(r"[、，,]")
MAP_ROW = re.compile(r" {0,3}(区域|地点)[ \t]*[：:](.*)")
MAP_BINDING = re.compile(r"绑定地点[ \t]*[：:](.*)")
MAP_TEXT = re.compile(r"[\w ,.?!;、。《》“”‘’「」『』·—'\"-]+")
MAP_HOST = re.compile(r"\w\.[^\W\d]|[^\W\d]\.\d|\d(?:\.\d{1,3}){3}")


@dataclass(frozen=True)
class MapFeature:
    kind: str
    name: str
    notes: str
    binding: str


def _map_text(value: str, limit: int) -> str:
    normalized = unicodedata.normalize("NFKC", value)
    if not value or len(value) > limit or not value.isprintable() or not MAP_TEXT.fullmatch(normalized):
        raise ValueError(f"地图名称和说明只支持安全纯文本，当前字段须为 1 至 {limit} 字")
    if MAP_HOST.search(normalized):
        raise ValueError("地图不支持外链")
    return value


def _map_features(name: str, lines: list[str]) -> list[MapFeature]:
    _map_text(name, 80)
    features: list[MapFeature] = []
    seen: set[str] = set()
    for line in lines:
        if not line.strip():
            continue
        match = MAP_ROW.fullmatch(line)
        if not match:
            raise ValueError("地图正文只支持每行一个区域或地点")
        parts = [part.strip() for part in re.split(r"[｜|]", match[2])]
        binding = MAP_BINDING.fullmatch(parts[-1]) if len(parts) > 1 else None
        target = ""
        if binding:
            target = _map_text(binding[1].strip(), 80)
            parts.pop()
        if len(parts) > 2 or (len(parts) == 2 and parts[1].startswith("绑定")):
            raise ValueError("地图条目格式应为「区域/地点：名称｜说明｜绑定地点：档案名」")
        title = _map_text(parts[0], 80)
        notes = _map_text(parts[1], 1000) if len(parts) == 2 else ""
        if title.casefold() in seen:
            raise ValueError("同一地图中的区域和地点不能重名")
        seen.add(title.casefold())
        features.append(MapFeature(match[1], title, notes, target))
        if len(features) > MAX_MAP_FEATURES:
            raise ValueError(f"每张地图最多支持 {MAX_MAP_FEATURES} 个区域和地点")
    if not features:
        raise ValueError("地图至少需要一个区域或地点")
    return features


def _sections(lines: list[str]) -> Iterator[tuple[int, str | None, str, list[str]]]:
    start = 0
    title = None
    fence = ""
    visible: list[str] = []
    for index, raw in enumerate(lines):
        line = raw.rstrip("\r\n")
        marker = FENCE.fullmatch(line)
        if fence:
            if marker and marker[1].startswith(fence) and not marker[2].strip():
                fence = ""
            continue
        if marker and (marker[1].startswith("~") or "`" not in marker[2]):
            fence = marker[1]
            continue
        heading = HEADING.fullmatch(line)
        if heading and (heading[1] == "##" or title is not None):
            yield start, title, "".join(lines[start:index]).strip("\r\n"), visible
            start = index + 1
            title = (heading[2] or "") if heading[1] == "##" else None
            visible = []
        else:
            visible.append(line)
    yield start, title, "".join(lines[start:]).strip("\r\n"), visible


def _parse_title(stage: str, title: str) -> tuple[str, str]:
    if len(title) > MAX_HEADING_LENGTH:
        raise ValueError(f"标题超过 {MAX_HEADING_LENGTH} 字")
    title = re.sub(r"[ \t]+#+$", "", title.rstrip()).strip()
    if INTRODUCTION.fullmatch(title):
        raise ValueError("简介或说明不作为建档条目")
    parts = re.split(r"[｜|]", title)
    if len(parts) == 1:
        if stage == "chapters":
            raise ValueError("章节规划必须使用「## 分卷｜卷名」「## 章节｜章节名」或「## 章节分配｜章节名」标题")
        if stage == "characters" and title.startswith(RELATIONSHIP_KIND):
            raise ValueError("人物关系必须使用「## 人物关系｜关系类型」标题")
        if stage == "world" and re.match(r"地图(?:$|\W)", title):
            raise ValueError("地图必须使用「## 地图｜名称」标题")
        if stage == "plot" and re.match(r"伏笔(?:$|\W)", title):
            raise ValueError("伏笔必须使用「## 伏笔｜标题」标题")
        if stage == "plot" and title.startswith(EDGE_KIND):
            raise ValueError("剧情连线必须使用「## 剧情连线｜连线类型」标题")
        if stage == "plot" and title.startswith(NODE_KIND):
            raise ValueError("剧情节点必须使用「## 剧情节点｜名称」标题")
        if stage == "plot" and title.startswith(TIMELINE_KINDS):
            raise ValueError("故事事件和时间线必须使用「## 分类｜名称」标题")
        kind, name = DEFAULT_KINDS[stage], title
    elif len(parts) == 2:
        kind, name = (part.strip() for part in parts)
        if kind not in ALLOWED_KINDS[stage]:
            raise ValueError("分类未知或不属于本阶段")
    else:
        raise ValueError("标题含多个分类分隔符")
    if stage == "chapters":
        return kind, name
    if kind == RELATIONSHIP_KIND:
        if not name or len(name) > 60 or "\x00" in name:
            raise ValueError("人物关系类型为空、无效或超过 60 字")
        return kind, name
    if kind in (NODE_KIND, FORESHADOWING_KIND, *TIMELINE_KINDS):
        limit = 160 if kind in (NODE_KIND, FORESHADOWING_KIND, EVENT_KIND) else 120
        if not name or len(name) > limit or "\x00" in name:
            raise ValueError(f"{kind}名称为空、无效或超过 {limit} 字")
        return kind, name
    if kind == EDGE_KIND:
        if name not in get_args(PlotEdgeKind):
            raise ValueError("剧情连线类型必须是" + "、".join(get_args(PlotEdgeKind)))
        return kind, name
    name_limit = 120 if stage == "plot" else 80
    if not name or len(name) > name_limit:
        raise ValueError(f"名称为空或超过 {name_limit} 字")
    return ("角色" if stage == "characters" else kind), name


def _character_fields(lines: list[str]) -> dict[str, str]:
    fields: dict[str, str] = {}
    for line in lines:
        if RELATIONSHIP_FIELD.match(re.sub(r"^[-*+]\s+", "", line.lstrip())):
            raise ValueError("关系字段只能写在「## 人物关系｜关系类型」下")
        match = CHARACTER_FIELD.fullmatch(line)
        if not match:
            continue
        label, value = match[1], match[2].strip()
        if label in fields:
            raise ValueError(f"「{label}」重复，无法确定字段值")
        if not value or len(value) > FIELD_LIMITS[label]:
            raise ValueError(f"「{label}」为空或超过 {FIELD_LIMITS[label]} 字")
        fields[label] = value
    return fields


def _structured_fields(
    lines: list[str], kind: str, pattern: re.Pattern[str], limits: dict[str, int],
) -> dict[str, str]:
    fields: dict[str, str] = {}
    for line in lines:
        if not line.strip():
            continue
        match = pattern.fullmatch(line)
        if not match:
            raise ValueError(f"{kind}正文只支持每行一个字段")
        label, value = match[1], match[2].strip()
        if label in fields:
            raise ValueError(f"「{label}」重复，无法确定字段值")
        if not value or len(value) > limits[label] or "\x00" in value:
            raise ValueError(f"「{label}」为空、无效或超过 {limits[label]} 字")
        if pattern.search(value):
            raise ValueError(f"{kind}每行只能填写一个字段")
        fields[label] = value
    return fields


def _relationship_fields(lines: list[str]) -> dict[str, str]:
    fields = _structured_fields(lines, RELATIONSHIP_KIND, RELATIONSHIP_FIELD, RELATIONSHIP_LIMITS)
    if "人物甲" not in fields or "人物乙" not in fields:
        raise ValueError("人物关系必须填写人物甲和人物乙")
    if fields["人物甲"].casefold() == fields["人物乙"].casefold():
        raise ValueError("人物甲和人物乙不能是同一人物")
    strength = fields.get("关系强度", "50")
    if not re.fullmatch(r"[0-9]{1,3}", strength) or int(strength) > 100:
        raise ValueError("关系强度必须是 0 到 100 的整数")
    fields["关系强度"] = str(int(strength))
    fields.setdefault("是否公开", "否")
    if fields["是否公开"] not in ("是", "否"):
        raise ValueError("是否公开只能填写是或否")
    return fields


def parse_plot_fields(kind: str, lines: list[str]) -> dict[str, str]:
    if kind == FORESHADOWING_KIND:
        return foreshadowing_fields(lines)
    if kind in TIMELINE_KINDS:
        return timeline_fields(kind, lines)
    if kind == EDGE_KIND:
        fields = _structured_fields(lines, EDGE_KIND, EDGE_FIELD, EDGE_LIMITS)
        if "起点" not in fields or "终点" not in fields:
            raise ValueError("剧情连线必须填写起点和终点")
        if fields["起点"].casefold() == fields["终点"].casefold():
            raise ValueError("起点和终点不能是同一剧情节点")
        return fields
    if kind != NODE_KIND:
        for line in lines:
            label = re.sub(r"^[-*+]\s+", "", line.lstrip())
            if re.match(r"(?:世界时间(?:顺序)?|世界顺序|叙事时间|叙事顺序|叙事模式|作者时间|事件顺序|事件|范围|顺序)[ \t]*[：:]", label):
                raise ValueError("事件和时间线字段必须使用「## 故事事件｜名称」或「## 时间线｜名称」标题")
            if re.match(r"(?:表层含义|真实含义|埋设章节|计划回收章节|实际回收章节|回收状态)[ \t]*[：:]", label):
                raise ValueError("伏笔字段必须使用「## 伏笔｜标题」标题")
            if EDGE_FIELD.match(label):
                raise ValueError("连线字段只能写在「## 剧情连线｜连线类型」下")
            if re.match(r"节点类型[ \t]*[：:]", label):
                raise ValueError("节点类型只能写在「## 剧情节点｜名称」下")
        return {}
    fields = _structured_fields(lines, NODE_KIND, NODE_FIELD, NODE_LIMITS)
    if not {"节点类型", "等级", "说明"} <= fields.keys():
        raise ValueError("剧情节点必须填写节点类型、等级和说明")
    if fields["节点类型"] not in get_args(PlotNodeKind):
        raise ValueError("剧情节点类型无效")
    if fields["等级"] not in get_args(PlotNodeLevel):
        raise ValueError("剧情节点等级只能填写 S、A、B、C 或 D")
    if "剧情线" in fields:
        names = [part.strip() for part in _LINE_SEPARATOR.split(fields["剧情线"])]
        if len(names) > 100 or any(not name or len(name) > 120 for name in names):
            raise ValueError("剧情线最多填写 100 条，每个线名须为 1 至 120 字")
        if len({name.casefold() for name in names}) != len(names):
            raise ValueError("同一节点不能重复填写同名剧情线")
        fields["剧情线"] = "、".join(names)
    return fields


def parse_adoption_entries(modules: dict[str, str]) -> tuple[list[dict], list[str], dict[str, list[MapFeature]]]:
    items: list[dict] = []
    warnings: list[str] = []
    maps: dict[str, list[MapFeature]] = {}
    for stage, label in STAGE_LABELS.items():
        if stage not in modules:
            continue
        source = modules[stage]
        if not isinstance(source, str) or not source.strip():
            warnings.append(f"{label}模块为空或不是已发布文本，已跳过。")
            continue
        if len(source) > MODULE_LIMIT:
            warnings.append(f"{label}模块超过 {MODULE_LIMIT} 字，已跳过整个模块。")
            continue
        if stage == "chapters" and not CHAPTER_MARKUP.search(source):
            continue
        lines = source.splitlines(keepends=True)
        if len(lines) > MAX_MODULE_LINES:
            warnings.append(f"{label}模块超过 {MAX_MODULE_LINES} 行，已跳过整个模块。")
            continue
        ordinal = 0
        for line_number, title, content, visible in _sections(lines):
            if title is None:
                if content.strip():
                    warnings.append(f"{label}模块的简介或未用 Markdown 二级标题（## ）分隔的文字已跳过。")
                continue
            ordinal += 1
            if ordinal > MAX_MODULE_ENTRIES:
                warnings.append(f"{label}模块超过 {MAX_MODULE_ENTRIES} 个二级标题，后续条目已跳过，请分批发布。")
                break
            try:
                kind, name = _parse_title(stage, title)
                content_limit = 4000 if stage == "plot" and kind != EDGE_KIND else 20000
                if kind in (NODE_KIND, FORESHADOWING_KIND, *TIMELINE_KINDS):
                    content_limit = MODULE_LIMIT
                if (not content.strip() and kind != VOLUME_KIND) or len(content) > content_limit:
                    raise ValueError(f"正文为空或超过 {content_limit} 字")
                key = f"{stage}-{ordinal}"
                fields = {}
                if stage == "characters":
                    fields = _relationship_fields(visible) if kind == RELATIONSHIP_KIND else _character_fields(visible)
                elif stage == "chapters":
                    fields = parse_chapter_fields(kind, name, visible)
                    if kind == VOLUME_KIND and not fields:
                        content = lines[line_number - 1].rstrip("\r\n")
                elif stage == "plot":
                    fields = parse_plot_fields(kind, visible)
                elif kind == MAP_KIND:
                    features = _map_features(name, visible)
                    maps[key] = features
                    regions = sum(feature.kind == "区域" for feature in features)
                    fields = {"区域数": str(regions), "地点数": str(len(features) - regions),
                              "绑定数": str(sum(bool(feature.binding) for feature in features))}
                elif stage == "world" and name.startswith(MAP_KIND) and not re.search(r"[｜|]", title):
                    if any(MAP_ROW.fullmatch(line) for line in visible):
                        raise ValueError("地图必须使用「## 地图｜名称」标题")
            except ValueError as error:
                warnings.append(f"{label}模块第 {line_number} 行：{error}，已跳过该条目。")
                continue
            items.append({
                "key": key, "stage": stage, "kind": kind, "name": name,
                "content": content, "fields": fields, "blocked": None,
            })
    return items, warnings, maps


def parse_entries(modules: dict[str, str]) -> tuple[list[dict], list[str]]:
    items, warnings, _ = parse_adoption_entries(modules)
    return items, warnings
