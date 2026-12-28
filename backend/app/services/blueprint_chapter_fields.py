import re

VOLUME_KIND = "分卷"
CHAPTER_KIND = "章节"
ASSIGNMENT_KIND = "章节分配"
ASSIGNMENT_LIMITS = {"剧情节点": 160, "人物出场": 80, "故事事件": 160}
_ASSIGNMENT = re.compile(r" {0,3}(剧情节点|人物出场|故事事件)[ \t]*[：:](.*)")
CHAPTER_MARKUP = re.compile(r"[｜|：:]|##[ \t]*(?:分卷|章节)")
_FIELD = re.compile(r" {0,3}(摘要|分卷摘要|卷摘要|章节摘要|所属卷)[ \t]*[：:](.*)")
_INLINE_FIELD = re.compile(r"(?:摘要|所属卷|正文|剧情节点|人物出场|人物|角色|事件|状态|顺序)[ \t]*[：:]")


def _assignment_fields(lines: list[str]) -> dict[str, str]:
    fields: dict[str, str] = {}
    total = 0
    for line in lines:
        if not line.strip():
            continue
        match = _ASSIGNMENT.fullmatch(line)
        if not match or _INLINE_FIELD.search(match[2]):
            raise ValueError("章节分配仅支持剧情节点、人物出场、故事事件，每行一个字段")
        label, value = match[1], match[2]
        if label in fields or re.search(r"[,，]", value):
            raise ValueError(f"「{label}」只能填写一次，多个名称用顿号分隔")
        names = [part.strip() for part in value.split("、")]
        if any(not part or "\x00" in part or len(part) > ASSIGNMENT_LIMITS[label] for part in names):
            raise ValueError(f"「{label}」名称为空、无效或超过 {ASSIGNMENT_LIMITS[label]} 字")
        if len(set(part.casefold() for part in names)) != len(names):
            raise ValueError(f"「{label}」包含重复名称")
        total += len(names)
        if total > 50:
            raise ValueError("单章最多分配 50 个目标")
        fields[label] = "、".join(names)
    if not fields:
        raise ValueError("章节分配至少需要一类目标")
    return fields


def parse_chapter_fields(kind: str, name: str, lines: list[str]) -> dict[str, str]:
    volume = kind == VOLUME_KIND
    name_limit = 100 if volume else 120
    if not name or len(name) > name_limit or "\x00" in name:
        raise ValueError(f"{kind}名称为空、无效或超过 {name_limit} 字")
    if _INLINE_FIELD.search(name):
        raise ValueError(f"{kind}字段必须另起一行填写")
    if kind == ASSIGNMENT_KIND:
        return _assignment_fields(lines)
    allowed = ("摘要", "分卷摘要", "卷摘要") if volume else ("摘要", "章节摘要", "所属卷")
    fields: dict[str, str] = {}
    for line in lines:
        if not line.strip():
            continue
        match = _FIELD.fullmatch(line)
        if not match or match[1] not in allowed:
            labels = "摘要" if volume else "摘要和所属卷"
            raise ValueError(f"{kind}只支持{labels}，不支持正文；分配请另用「## 章节分配｜章节名」")
        label = "所属卷" if match[1] == "所属卷" else "摘要"
        value = match[2].strip()
        limit = 100 if label == "所属卷" else (4000 if volume else 500)
        if label in fields:
            raise ValueError(f"「{label}」重复，无法确定字段值")
        if not value or len(value) > limit or "\x00" in value:
            raise ValueError(f"「{label}」为空、无效或超过 {limit} 字")
        if _INLINE_FIELD.search(value):
            raise ValueError(f"{kind}每行只能填写一个字段")
        fields[label] = value
    if not volume and "摘要" not in fields:
        raise ValueError("章节必须填写摘要")
    return fields
