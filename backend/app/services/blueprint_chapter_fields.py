import re

VOLUME_KIND = "分卷"
CHAPTER_KIND = "章节"
CHAPTER_MARKUP = re.compile(r"[｜|：:]|##[ \t]*(?:分卷|章节)")
_FIELD = re.compile(r" {0,3}(摘要|分卷摘要|卷摘要|章节摘要|所属卷)[ \t]*[：:](.*)")
_INLINE_FIELD = re.compile(r"(?:摘要|所属卷|正文|剧情节点|人物出场|人物|角色|事件|状态|顺序)[ \t]*[：:]")


def parse_chapter_fields(kind: str, name: str, lines: list[str]) -> dict[str, str]:
    volume = kind == VOLUME_KIND
    name_limit = 100 if volume else 120
    if not name or len(name) > name_limit or "\x00" in name:
        raise ValueError(f"{kind}名称为空、无效或超过 {name_limit} 字")
    if _INLINE_FIELD.search(name):
        raise ValueError(f"{kind}字段必须另起一行填写")
    allowed = ("摘要", "分卷摘要", "卷摘要") if volume else ("摘要", "章节摘要", "所属卷")
    fields: dict[str, str] = {}
    for line in lines:
        if not line.strip():
            continue
        match = _FIELD.fullmatch(line)
        if not match or match[1] not in allowed:
            labels = "摘要" if volume else "摘要和所属卷"
            raise ValueError(f"{kind}只支持{labels}，每行一个字段；不支持正文、剧情节点、人物或事件分配")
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
