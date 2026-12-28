import re

EVENT_KIND = "故事事件"
TIMELINE_KIND = "时间线"
TIMELINE_KINDS = (EVENT_KIND, TIMELINE_KIND)
NARRATIVE_MODES = {"线性": "linear", "闪回": "flashback", "预叙": "foreshadow", "时间跳跃": "jump", "平行叙事": "parallel"}
LINE_TYPES = {
    "全局": "global", "人物": "character", "地点": "location",
    "剧情线": "plotline", "事件": "event", "平行": "parallel",
}
_NAME_LIMITS = {"人物": 80, "地点": 80, "剧情节点": 160, "剧情线": 120, "事件": 160}
ENTITY_RELATIONS = {"人物": "参与人物", "地点": "发生地点"}
EVENT_REFS = (*ENTITY_RELATIONS, "剧情节点")
_EVENT_FIELDS = ("世界时间", "顺序", "说明", "叙事时间", "叙事顺序", "作者时间", "叙事模式", *EVENT_REFS)
_LINE_FIELDS = ("类型", "范围", "事件", "说明")
_ALIASES = {"世界顺序": "顺序", "世界时间顺序": "顺序", "事件顺序": "事件"}
_FIELD = re.compile(r" {0,3}(" + "|".join((*_EVENT_FIELDS, *_LINE_FIELDS, *_ALIASES)) + r")[ \t]*[：:]")
_SEPARATOR = re.compile(r"[、，,]")


def _names(label: str, value: str) -> list[str]:
    names = [name.strip() for name in _SEPARATOR.split(value)]
    if any(not name or len(name) > _NAME_LIMITS[label] for name in names):
        raise ValueError(f"「{label}」含空项或名称过长")
    if len({name.casefold() for name in names}) != len(names):
        raise ValueError(f"「{label}」中不能重复列出同一目标")
    return names


def _event_fields(fields: dict[str, str]) -> None:
    if not {"世界时间", "顺序", "说明"}.issubset(fields):
        raise ValueError("故事事件必须填写世界时间、顺序和说明")
    for label in ("世界时间", "叙事时间", "作者时间"):
        if len(fields.get(label, "")) > 200:
            raise ValueError(f"「{label}」超过 200 字")
    for label, minimum in (("顺序", -10_000_000), ("叙事顺序", 0)):
        if label in fields:
            value = fields[label]
            if not re.fullmatch(r"-?[0-9]{1,8}", value) or not minimum <= int(value) <= 10_000_000:
                raise ValueError(f"「{label}」必须是 {minimum} 到 10000000 的整数")
            fields[label] = str(int(value))
    mode = fields.get("叙事模式", "线性")
    fields["叙事模式"] = {"顺叙": "线性", "倒叙": "闪回", "跳叙": "时间跳跃", "平行": "平行叙事"}.get(mode, mode)
    if fields["叙事模式"] not in NARRATIVE_MODES:
        raise ValueError("叙事模式只支持线性、闪回、预叙、时间跳跃或平行叙事")
    count = 0
    for label in EVENT_REFS:
        if label in fields:
            names = _names(label, fields[label])
            count += len(names)
            fields[label] = "、".join(names)
    if count > 200:
        raise ValueError("故事事件最多关联 200 个目标")


def _line_fields(fields: dict[str, str]) -> None:
    if "类型" not in fields or "事件" not in fields:
        raise ValueError("时间线必须填写类型，并按顺序列出事件")
    if fields["类型"] == "平行线":
        fields["类型"] = "平行"
    kind = fields["类型"]
    if kind not in LINE_TYPES:
        raise ValueError("时间线类型只支持全局、平行、人物、地点、剧情线或事件")
    if kind in ("全局", "平行"):
        if "范围" in fields:
            raise ValueError("全局、平行时间线不能指定范围")
    elif "范围" not in fields or len(_names(kind, fields["范围"])) != 1:
        raise ValueError(f"{kind}时间线必须指定一个{kind}作为范围")
    names = _names("事件", fields["事件"])
    if len(names) > 10000:
        raise ValueError("每条时间线最多包含 10000 个事件")
    fields["事件"] = "、".join(names)


def timeline_fields(kind: str, lines: list[str]) -> dict[str, str]:
    allowed = _EVENT_FIELDS if kind == EVENT_KIND else _LINE_FIELDS
    fields: dict[str, str] = {}
    for line in lines:
        if not line.strip():
            continue
        match = _FIELD.match(line)
        if not match:
            raise ValueError(f"{kind}正文只支持每行一个中文字段")
        label = _ALIASES.get(match[1], match[1])
        if label not in allowed or label in fields:
            raise ValueError(f"「{label}」重复或不适用于{kind}")
        value = line[match.end():].strip()
        if not value or "\x00" in value or _FIELD.search(value):
            raise ValueError(f"「{label}」为空、无效或一行填写了多个字段")
        fields[label] = value
    limit = 12000 if kind == EVENT_KIND else 4000
    if len(fields.get("说明", "")) > limit:
        raise ValueError(f"{kind}说明超过 {limit} 字")
    if kind == EVENT_KIND:
        _event_fields(fields)
    else:
        _line_fields(fields)
    return fields
