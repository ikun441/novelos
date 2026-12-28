import re
from collections.abc import Iterator
from typing import get_args

from backend.app.schemas.blueprints import MODULE_LIMIT
from backend.app.schemas.plot import PlotLineKind

STAGE_LABELS = {"world": "世界观", "characters": "人物", "plot": "剧情线"}
DEFAULT_KINDS = {"world": "设定", "characters": "角色", "plot": "支线"}
ALLOWED_KINDS = {
    "world": ("世界规则", "地点", "势力", "历史", "设定", "组织"),
    "characters": ("角色", "人物"),
    "plot": get_args(PlotLineKind),
}
FIELD_LIMITS = {
    "身份": 80, "职业": 120, "核心目标": 1000, "恐惧": 1000,
    "人物弧光": 2000, "荣格八维": 6000, "大五人格": 6000,
}
MAX_MODULE_LINES = 4000
MAX_MODULE_ENTRIES = 50
MAX_HEADING_LENGTH = 256
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
HEADING = re.compile(r"^ {0,3}(#{1,2})(?:[ \t]+(.*)|$)")
INTRODUCTION = re.compile(r"(?:世界观?|人物|角色|剧情线?|故事|内容|模块)?(?:简介|前言|引言|概述|概览|总览|梗概|说明)")
CHARACTER_FIELD = re.compile(r"^ {0,3}(?:[-*+][ \t]+)?(" + "|".join(FIELD_LIMITS) + r")[ \t]*[：:](.*)$")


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
        kind, name = DEFAULT_KINDS[stage], title
    elif len(parts) == 2:
        kind, name = (part.strip() for part in parts)
        if kind not in ALLOWED_KINDS[stage]:
            raise ValueError("分类未知或不属于本阶段")
    else:
        raise ValueError("标题含多个分类分隔符")
    name_limit = 120 if stage == "plot" else 80
    if not name or len(name) > name_limit:
        raise ValueError(f"名称为空或超过 {name_limit} 字")
    return ("角色" if stage == "characters" else kind), name


def _character_fields(lines: list[str]) -> dict[str, str]:
    fields: dict[str, str] = {}
    for line in lines:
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


def parse_entries(modules: dict[str, str]) -> tuple[list[dict], list[str]]:
    items: list[dict] = []
    warnings: list[str] = []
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
                content_limit = 4000 if stage == "plot" else 20000
                if not content.strip() or len(content) > content_limit:
                    raise ValueError(f"正文为空或超过 {content_limit} 字")
                fields = _character_fields(visible) if stage == "characters" else {}
            except ValueError as error:
                warnings.append(f"{label}模块第 {line_number} 行：{error}，已跳过该条目。")
                continue
            items.append({
                "key": f"{stage}-{ordinal}", "stage": stage, "kind": kind, "name": name,
                "content": content, "fields": fields, "blocked": None,
            })
    return items, warnings
