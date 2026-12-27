from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from fastapi import HTTPException
from pydantic import BaseModel, ValidationError
from sqlalchemy import ColumnElement, select
from sqlalchemy.orm import InstrumentedAttribute, Session

from backend.app.models import Chapter, Entity, Novel, StoryPlotEdge, StoryPlotNode
from backend.app.schemas.branches import DRAFT_LIMITS
from backend.app.schemas.writing import ChapterPatch, CharacterProfile

if TYPE_CHECKING:
    from backend.app.core.unit_of_work import UnitOfWork


_Record = dict[str, Any]
_Key = tuple[str, str]
_MAX_ITEMS = 100
_CONFLICT = "正式内容已更改或不存在，请刷新分支后再合并。"


@dataclass(frozen=True)
class _Source:
    model: type[Chapter | Entity | StoryPlotNode]
    title: InstrumentedAttribute[str]
    content: InstrumentedAttribute[str] | InstrumentedAttribute[str | None]
    order: InstrumentedAttribute[str] | InstrumentedAttribute[int]
    limit: int

    def scope(self, novel_id: str) -> ColumnElement[bool]:
        scope = self.model.novel_id == novel_id
        return scope & (Entity.kind == "角色") if self.model is Entity else scope


_SOURCES = {
    "chapter": _Source(Chapter, Chapter.title, Chapter.content, Chapter.position, DRAFT_LIMITS["chapter"]),
    "character": _Source(Entity, Entity.name, Entity.character_profile_json, Entity.name, DRAFT_LIMITS["character"]),
    "plot_node": _Source(StoryPlotNode, StoryPlotNode.title, StoryPlotNode.summary, StoryPlotNode.created_at,
                         DRAFT_LIMITS["plot_node"]),
}


class _EndingPatch(BaseModel):
    revision: int
    character_profile: _Record


def _text(value: object, limit: int | None = None) -> str:
    if not isinstance(value, str) or "\x00" in value:
        raise HTTPException(422, "分支字段必须为不含空字符的文本。")
    if limit is not None and len(value) > limit:
        raise HTTPException(422, f"分支内容不能超过 {limit} 个字符。")
    return value


def _key(target: _Record) -> _Key:
    kind = _text(target.get("kind"))
    target_id = _text(target.get("target_id"))
    if kind not in _SOURCES or not target_id.strip():
        raise HTTPException(422, "分支目标类型或编号无效。")
    return kind, target_id


def _profile(raw: str | None) -> _Record:
    if not raw:
        return {}
    try:
        profile = json.loads(raw)
    except (ValueError, RecursionError):
        raise HTTPException(409, "人物档案数据损坏，请检查后重试。") from None
    if profile is None:
        return {}
    if not isinstance(profile, dict) or not isinstance(profile.get("ending", ""), str):
        raise HTTPException(409, "人物档案数据损坏，请检查后重试。")
    return profile


def branch_targets(session: Session, novel_id: str) -> list[_Record]:
    if session.scalar(select(Novel.id).where(Novel.id == _text(novel_id))) is None:
        raise HTTPException(404, "作品不存在，或已被删除。")
    targets: list[_Record] = []
    for kind, source in _SOURCES.items():
        statement = select(source.model.id, source.title).where(source.scope(novel_id)).order_by(
            source.order, source.model.id,
        )
        targets.extend({"kind": kind, "target_id": _text(target_id), "title": _text(title)}
                       for target_id, title in session.execute(statement))
    return targets


def current_sources(session: Session, novel_id: str, targets: list[_Record]) -> dict[_Key, _Record]:
    return _read_sources(session, _text(novel_id), {_key(target) for target in targets})


def _read_sources(session: Session, novel_id: str, keys: set[_Key]) -> dict[_Key, _Record]:
    result = {}
    for kind, source in _SOURCES.items():
        identifiers = [target_id for category, target_id in keys if category == kind]
        if not identifiers:
            continue
        model = source.model
        statement = select(model.id, source.title, model.revision, source.content).where(
            source.scope(novel_id), model.id.in_(identifiers),
        )
        for target_id, title, revision, raw in session.execute(statement):
            content = _profile(raw).get("ending", "") if kind == "character" else raw
            result[kind, _text(target_id)] = {
                "title": _text(title), "revision": revision, "content": _text(content, source.limit),
            }
    return result


def _descendants(session: Session, novel_id: str, roots: set[str], remaining: int) -> list[str]:
    node, edge = StoryPlotNode, StoryPlotEdge
    reachable = select(node.id).where(node.novel_id == novel_id, node.id.in_(roots)).cte(recursive=True)
    reachable = reachable.union(
        select(node.id).select_from(reachable).join(edge, edge.source == reachable.c.id)
        .join(node, node.id == edge.target).where(edge.novel_id == novel_id, node.novel_id == novel_id)
    )
    descendants = session.scalars(select(reachable.c.id).where(reachable.c.id.not_in(roots)).limit(remaining + 1)).all()
    if len(descendants) > remaining:
        raise HTTPException(422, "包含下游剧情后，分支目标不能超过 100 项。")
    return sorted(descendants)


def snapshot_sources(
    session: Session, novel_id: str, targets: list[_Record], include_descendants: bool,
) -> tuple[list[_Record], list[_Record]]:
    _text(novel_id)
    if not 1 <= len(targets) <= _MAX_ITEMS:
        raise HTTPException(422, "请选择 1 至 100 个分支目标。")
    keys = [_key(target) for target in targets]
    if len(set(keys)) != len(keys):
        raise HTTPException(422, "分支目标不能重复。")
    node_ids = {target_id for kind, target_id in keys if kind == "plot_node"}
    if include_descendants and node_ids:
        extra = _descendants(session, novel_id, node_ids, _MAX_ITEMS - len(keys))
        keys.extend(("plot_node", target_id) for target_id in extra)
        node_ids.update(extra)
    current = _read_sources(session, novel_id, set(keys))
    if len(current) != len(keys):
        raise HTTPException(422, "分支目标不存在、类型不符或不属于当前作品。")
    items = []
    for kind, target_id in keys:
        source = current[kind, target_id]
        items.append({
            "kind": kind, "target_id": target_id, "title": source["title"],
            "base_revision": source["revision"], "base": source["content"], "draft": source["content"],
        })
    edges = []
    if node_ids:
        edge = StoryPlotEdge
        statement = select(edge.id, edge.source, edge.target, edge.kind, edge.condition).where(
            edge.novel_id == novel_id, edge.source.in_(node_ids), edge.target.in_(node_ids),
        ).order_by(edge.created_at, edge.id)
        edges = [{key: _text(value) for key, value in row.items()} for row in session.execute(statement).mappings()]
    return items, edges


def _update_chapter(work: UnitOfWork, chapter: Chapter, draft: str) -> int:
    title = chapter.title
    payload = ChapterPatch.model_validate({
        "title": title, "content": draft, "status": chapter.status, "revision": chapter.revision,
        "source": "manual", "summary": "合并平行世界分支正文",
    })
    return work.chapters.update(chapter.id, payload, content_only=True).revision


def apply_source(work: UnitOfWork, novel_id: str, item: _Record) -> int:
    kind, target_id = _key(item)
    source = _SOURCES[kind]
    _text(item.get("title", ""))
    base = _text(item.get("base"), source.limit)
    draft = _text(item.get("draft"), source.limit)
    revision = item.get("base_revision")
    if type(revision) is not int or revision < 1:
        raise HTTPException(422, "分支基线版本无效。")
    record = work.session.scalar(select(source.model).where(
        source.scope(_text(novel_id)), source.model.id == target_id,
    ).execution_options(populate_existing=True))
    if not isinstance(record, (Chapter, Entity, StoryPlotNode)) or record.revision != revision:
        raise HTTPException(409, _CONFLICT)
    if base == draft:
        raise HTTPException(409, "分支内容没有变化，无法合并。")
    try:
        if isinstance(record, Chapter) and record.content == base:
            return _update_chapter(work, record, draft)
        if isinstance(record, StoryPlotNode) and record.summary == base:
            return work.plot.update_summary(record, revision, draft)
        if isinstance(record, Entity):
            profile = _profile(record.character_profile_json)
            if profile.get("ending", "") == base:
                profile = profile or CharacterProfile().model_dump()
                payload = _EndingPatch(revision=revision, character_profile={**profile, "ending": draft})
                return work.entities.update(target_id, payload).revision
    except (ValidationError, json.JSONDecodeError):
        raise HTTPException(409, "正式内容格式异常，请检查后再合并。") from None
    raise HTTPException(409, _CONFLICT)
