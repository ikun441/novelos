from collections.abc import Iterable

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.models import Chapter, ChapterVersion
from backend.app.schemas.writing import ChapterVersionSelection, RunContextSelection
from backend.app.services.agent_configuration import configuration_digest
from backend.app.services.context_access import check_readers, freeze_readers


_REQUIRED = {"read_versions": "章节历史"}


def version_options(session: Session, novel_id: str, chapter_id: str, offset: int, limit: int) -> dict:
    chapter = session.scalar(select(Chapter.id).where(Chapter.id == chapter_id, Chapter.novel_id == novel_id))
    if chapter is None:
        raise HTTPException(404, "当前作品中找不到所选章节。")
    scope = (
        ChapterVersion.chapter_id == chapter_id, Chapter.novel_id == novel_id,
        ChapterVersion.revision < Chapter.revision,
    )
    total = session.scalar(select(func.count(ChapterVersion.id)).join(ChapterVersion.chapter).where(*scope))
    rows = session.execute(select(
        ChapterVersion.id, ChapterVersion.chapter_id, ChapterVersion.revision,
        ChapterVersion.title, ChapterVersion.created_at,
    ).join(ChapterVersion.chapter).where(*scope).order_by(ChapterVersion.revision.desc()).offset(offset).limit(limit))
    return {"chapter_id": chapter_id, "total": total, "offset": offset, "items": [dict(row) for row in rows.mappings()]}


def version_sources(session: Session, novel_id: str, selected: list[ChapterVersionSelection]) -> list[dict]:
    if not selected:
        return []
    rows = session.execute(select(
        ChapterVersion.id, ChapterVersion.chapter_id, ChapterVersion.revision, ChapterVersion.title, ChapterVersion.content,
    ).join(ChapterVersion.chapter).where(
        Chapter.novel_id == novel_id, ChapterVersion.revision < Chapter.revision,
        ChapterVersion.id.in_([item.id for item in selected]),
    ))
    versions = {row.id: row for row in rows}
    sources = []
    for item in selected:
        row = versions.get(item.id)
        if row is None or row.chapter_id != item.chapter_id or row.revision != item.revision:
            raise HTTPException(422, "所选历史版本不存在、不匹配，或不是当前作品的历史修订。")
        sources.append({
            "type": "chapter_version", "id": row.id, "title": row.title,
            "source": f"章节历史 · {row.title} · r{row.revision}",
            "content": {"title": row.title, "revision": row.revision, "content": row.content},
        })
    return sources


def freeze_version_access(snapshots: Iterable[dict], provider_ids: set[str] | frozenset[str],
                          workspace_key: bool, expected: dict[str, int] | None) -> dict[str, int]:
    return freeze_readers(snapshots, provider_ids, workspace_key, expected, flag="version_recipient",
                          label="章节历史", required=_REQUIRED)


def check_version_access(session: Session, run: dict) -> None:
    preview = run.get("context") or {}
    selection = preview.get("selection") or {}
    references = selection.get("chapter_versions")
    sources = run.get("_context_payload") or []
    history = [item for item in sources if item.get("type") == "chapter_version"]
    recipients = run.get("_version_recipients")
    if not references and not history and "version_snapshot" not in preview and recipients is None:
        return
    if (not references or not history or run["mode"] != "model" or run["is_proposal_review"] or run.get("character_id")
            or preview.get("version_snapshot") != configuration_digest([run["novel_id"], selection, sources])):
        raise ValueError("章节历史快照不完整。")
    check_readers(run["tasks"], recipients, flag="version_recipient", required=_REQUIRED)
    try:
        chosen = RunContextSelection.model_validate({"chapter_versions": references}).chapter_versions
        current = version_sources(session, run["novel_id"], chosen)
    except HTTPException as error:
        raise ValueError("章节历史不再可用。") from error
    if history != current:
        raise ValueError("章节历史已变化。")
