import re

from backend.app.schemas.foreshadowing import ForeshadowingTarget

FORESHADOWING_KIND = "伏笔"
_TEXT_LIMITS = {"描述": 12000, "表层含义": 4000, "真实含义": 4000, "重要程度": 1}
LINK_TYPES: dict[str, ForeshadowingTarget] = {
    "关联人物": "entity", "关联事件": "story_event", "关联时间线": "timeline", "关联剧情节点": "plot_node", "关联剧情线": "plot_line",
}
TARGET_LIMITS = {"关联人物": 80, "关联事件": 160, "关联时间线": 120, "关联剧情节点": 160, "关联剧情线": 120, "埋设章节": 120, "计划回收章节": 120}
_LABELS = "|".join((*_TEXT_LIMITS, *TARGET_LIMITS))
_FIELD = re.compile(r" {0,3}(" + _LABELS + r")[ \t]*[：:](.*)")
_EMBEDDED_FIELD = re.compile(
    r"(?:" + _LABELS + r"|实际回收章节|回收状态|作者备注|埋设段落|"
    r"(?<!\w)(?:状态|备注|status|notes|actual_resolution_chapter_id|setup_paragraph))[ \t]*[：:]"
)


def foreshadowing_fields(lines: list[str]) -> dict[str, str]:
    fields: dict[str, str] = {}
    link_count = 0
    for line in lines:
        if not line.strip():
            continue
        match = _FIELD.fullmatch(line)
        if not match:
            raise ValueError("伏笔正文只支持每行一个指定字段，不能指定回收状态、实际回收章节或备注")
        label, value = match[1], match[2].strip()
        if label in fields:
            hint = "请将多个关联目标用顿号分隔" if label in LINK_TYPES else "每个字段只能填写一次"
            raise ValueError(f"「{label}」重复，{hint}")
        if not value or "\x00" in value or _EMBEDDED_FIELD.search(value):
            raise ValueError(f"「{label}」为空、无效或含有其他字段")
        if label in _TEXT_LIMITS:
            if len(value) > _TEXT_LIMITS[label]:
                raise ValueError(f"「{label}」超过 {_TEXT_LIMITS[label]} 字")
        else:
            if label in LINK_TYPES and re.search(r"[,，]", value):
                raise ValueError(f"「{label}」多个关联目标请用顿号分隔")
            names = [name.strip() for name in value.split("、")] if label in LINK_TYPES else [value]
            if any(not name or len(name) > TARGET_LIMITS[label] for name in names):
                raise ValueError(f"「{label}」名称为空或超过 {TARGET_LIMITS[label]} 字")
            if len({name.casefold() for name in names}) != len(names):
                raise ValueError(f"「{label}」含有重复目标")
            if label in LINK_TYPES:
                link_count += len(names)
                if link_count > 100:
                    raise ValueError("每条伏笔最多支持 100 个关联目标")
            value = "、".join(names)
        fields[label] = value
    if "描述" not in fields:
        raise ValueError("伏笔必须填写描述")
    if fields.setdefault("重要程度", "3") not in ("1", "2", "3", "4", "5"):
        raise ValueError("重要程度必须是 1 到 5 的整数")
    return fields
