from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
import re

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import aliased

from backend.app.models import (
    Chapter, ChapterVersion, CharacterAppearance, Entity, StoryPlotNode, StoryPlotNodeReference,
)
from backend.app.repositories.insight_domains import character_insights, plot_insights

QUOTE_PAIRS = {"“": "”", "「": "」", "『": "』", '"': '"'}
SCENE_MARK = re.compile(r"(?:\*\s*){3,}|(?:-\s*){3,}|(?:—\s*){2,}|(?:#\s*){3,}|(?:⁂\s*)+")
VIEWPOINT = re.compile(r"(?:视角(?:人物|角色)?|pov)(?:[：:、，,;；\s/|].*)?", re.IGNORECASE)
METHODS = {
    "writing": "总字数与编辑器一致。按当前章节相邻修订的正字数差，归入所选时区的保存日；首版、缺少前版和已删除章节不计，删减不扣减。活跃日指有新增的日期，上期取等长相邻区间。",
    "characters": "出场按实际记录，计划另列。覆盖字数为有关联的实际出场章节去重后的整章字数，不等于人物独占篇幅。关系与状态变化按修订记录统计，弧光来自作者档案。",
    "plot": "进度按已完成节点占比，多线共用的节点在全书只算一次。分支点指有两个及以上不同后继的节点。仍有未完成节点且连续 30 天未更新的剧情线提示停滞，不是质量判断。",
    "narrative": "按非空行计段落，以成对的中英文双引号和直角引号内字数估算对话，引用也可能计入。独立分隔符行计场景切换；冲突只计关联的冲突节点，视角只取实际出场中角色栏以「视角」或 POV 标注的人物。",
}


def narrative_counts(content, words):
    paragraphs = dialogue = breaks = 0
    for line in content.splitlines():
        line = line.strip()
        if not line:
            continue
        if SCENE_MARK.fullmatch(line):
            breaks += 1
            continue
        paragraphs += 1
        closing = None
        start = 0
        for index, char in enumerate(line):
            if char == closing:
                dialogue += words(line[start:index])
                closing = None
            elif closing is None and char in QUOTE_PAIRS:
                closing = QUOTE_PAIRS[char]
                start = index + 1
    return {"paragraphs": paragraphs, "dialogue_words": dialogue, "scene_breaks": breaks}


def chapter_annotations(session, novel_id):
    viewpoints: defaultdict[str, dict[str, str]] = defaultdict(dict)
    for chapter_id, character_id, name, role in session.execute(
        select(CharacterAppearance.chapter_id, Entity.id, Entity.name, CharacterAppearance.role_in_scene)
        .join(Entity, CharacterAppearance.character_id == Entity.id)
        .join(Chapter, CharacterAppearance.chapter_id == Chapter.id)
        .where(Entity.novel_id == novel_id, Entity.kind == "角色", Chapter.novel_id == novel_id,
               CharacterAppearance.appearance_type == "actual")
        .order_by(Entity.name, Entity.id)
    ):
        if VIEWPOINT.fullmatch(role.strip()):
            viewpoints[chapter_id][character_id] = name
    conflicts = dict(session.execute(
        select(StoryPlotNodeReference.target_id, func.count(StoryPlotNode.id.distinct()))
        .join(StoryPlotNode, StoryPlotNodeReference.node_id == StoryPlotNode.id)
        .where(StoryPlotNodeReference.novel_id == novel_id, StoryPlotNode.novel_id == novel_id,
               StoryPlotNode.kind == "冲突", StoryPlotNodeReference.target_type == "chapter")
        .group_by(StoryPlotNodeReference.target_id)
    ).all())
    return viewpoints, conflicts


def writing_history(session, novel_id, as_of, days, words):
    today = as_of.date()
    first = today - timedelta(days=days - 1)
    previous_first = first - timedelta(days=days)
    totals: Counter[date] = Counter()
    gaps = 0
    previous = aliased(ChapterVersion)
    timestamp = func.julianday(ChapterVersion.created_at)
    rows = session.execute(
        select(ChapterVersion.created_at, ChapterVersion.content, previous.content)
        .join(Chapter, Chapter.id == ChapterVersion.chapter_id)
        .outerjoin(previous, and_(previous.chapter_id == ChapterVersion.chapter_id,
                                  previous.revision == ChapterVersion.revision - 1))
        .where(Chapter.novel_id == novel_id, ChapterVersion.revision > 1,
               ChapterVersion.revision <= Chapter.revision,
               or_(timestamp.is_(None), timestamp >= func.julianday((previous_first - timedelta(days=1)).isoformat())))
        .execution_options(yield_per=16)
    )
    for created_at, content, prior in rows:
        try:
            instant = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
            if instant.tzinfo is None:
                instant = instant.replace(tzinfo=timezone.utc)
            local = instant.astimezone(as_of.tzinfo)
        except (ValueError, OverflowError):
            gaps += 1
            continue
        if local > as_of or local.date() < previous_first:
            continue
        if prior is None:
            gaps += 1
            continue
        totals[local.date()] += max(0, words(content) - words(prior))
    daily = [{"day": day.isoformat(), "words": totals[day]}
             for day in (first + timedelta(days=index) for index in range(days))]
    return {
        "daily": daily, "history_gaps": gaps,
        "added_words": sum(entry["words"] for entry in daily),
        "active_days": sum(entry["words"] > 0 for entry in daily),
        "previous_words": sum(value for day, value in totals.items() if day < first),
    }


def novel_insights(work, novel_id, days, utc_offset, now):
    session = work.session
    novel = work.novels.get(novel_id)
    words = work.chapters.words
    as_of = now.astimezone(timezone(timedelta(minutes=utc_offset)))
    viewpoints, conflicts = chapter_annotations(session, novel_id)
    chapters = []
    for chapter in session.scalars(select(Chapter).where(Chapter.novel_id == novel_id)
                                   .order_by(Chapter.position, Chapter.id).execution_options(yield_per=16)):
        chapters.append({
            "id": chapter.id, "title": chapter.title, "position": chapter.position, "revision": chapter.revision,
            "status": chapter.status, "words": words(chapter.content),
            "viewpoints": list(viewpoints[chapter.id].values()), "conflict_nodes": conflicts.get(chapter.id, 0),
            **narrative_counts(chapter.content, words),
        })
    chapter_words = {chapter["id"]: chapter["words"] for chapter in chapters}
    return {
        "novel_id": novel_id, "days": days, "utc_offset": utc_offset, "as_of": as_of.isoformat(),
        "writing": {
            "total_words": sum(chapter_words.values()), "target_words": novel.target,
            "completed_chapters": sum(chapter["status"] == "已完成" for chapter in chapters),
            "chapter_count": len(chapters), "updated_at": novel.updated_at,
            **writing_history(session, novel_id, as_of, days, words),
        },
        "chapters": chapters, "methods": METHODS,
        "characters": character_insights(session, novel_id, chapter_words),
        "plot": plot_insights(session, novel_id, as_of.date(), utc_offset),
    }
