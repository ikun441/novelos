"""Versioned, novel-scoped chapter volume assignments."""
from fastapi import HTTPException
from sqlalchemy import delete, insert, select, update
from sqlalchemy.orm import Session

from backend.app.models import Chapter, Novel
from backend.app.models.volumes import ChapterVolume, VolumeChapter
from backend.app.repositories.mutations import affected_rows
from backend.app.schemas.volumes import VolumeInput, VolumeStructureUpdate

MAX_VOLUMES = 500


class VolumeRepository:
    def __init__(self, session: Session, identifier, now, audit):
        self.session = session
        self.identifier = identifier
        self.now = now
        self.audit = audit

    def directory(self, novel_id: str) -> dict[str, str]:
        return dict(self.session.execute(select(VolumeChapter.chapter_id, ChapterVolume.title)
                    .join(ChapterVolume).where(VolumeChapter.novel_id == novel_id)).all())

    def get(self, novel_id: str) -> dict:
        revision = self.session.scalar(select(Novel.structure_revision).where(Novel.id == novel_id))
        if revision is None:
            raise HTTPException(404, "作品不存在，或已被删除。")
        volumes = self.session.execute(select(
            ChapterVolume.id, ChapterVolume.novel_id, ChapterVolume.title, ChapterVolume.summary,
        ).where(ChapterVolume.novel_id == novel_id).order_by(ChapterVolume.position)).mappings()
        by_id = {row["id"]: dict(row) | {"chapter_ids": []} for row in volumes}
        rows = self.session.execute(select(
            Chapter.id, Chapter.title, Chapter.position, Chapter.revision, Chapter.status, VolumeChapter.volume_id,
        ).select_from(Chapter).outerjoin(VolumeChapter).where(
            Chapter.novel_id == novel_id,
        ).order_by(Chapter.position, Chapter.id)).mappings()
        chapters = []
        for row in rows:
            chapter = dict(row)
            volume_id = chapter.pop("volume_id")
            if volume_id is not None:
                by_id[volume_id]["chapter_ids"].append(chapter["id"])
            chapters.append(chapter)
        return {
            "novel_id": novel_id, "structure_revision": revision,
            "volumes": list(by_id.values()), "chapters": chapters,
        }

    def _advance_revision(self, novel_id: str, revision: int) -> None:
        changed = self.session.execute(update(Novel).where(
            Novel.id == novel_id, Novel.structure_revision == revision,
        ).values(structure_revision=Novel.structure_revision + 1, updated_at=self.now()))
        if affected_rows(changed) != 1:
            if self.session.scalar(select(Novel.id).where(Novel.id == novel_id)) is None:
                raise HTTPException(404, "作品不存在，或已被删除。")
            raise HTTPException(409, "作品目录已在其他窗口变更，请重新加载后再保存卷结构。")

    def _record_update(self, novel_id: str, revision: int, count: int, chapters: int) -> None:
        self.audit.record("volumes.updated", "chapter_volumes", novel_id, {
            "novel_id": novel_id, "structure_revision": revision, "count": count, "chapters": chapters,
        })
        self.session.flush()

    def append(
        self, novel_id: str, revision: int, volumes: list[VolumeInput], assignments: dict[str, str],
    ) -> list[str]:
        self._advance_revision(novel_id, revision)
        directory = self.get(novel_id)
        existing = directory["volumes"]
        if len(existing) + len(volumes) > MAX_VOLUMES:
            raise HTTPException(409, f"每部作品最多 {MAX_VOLUMES} 卷，请减少勾选后再试。")
        volume_ids = {volume["id"] for volume in existing}
        assigned = {chapter for volume in existing for chapter in volume["chapter_ids"]}
        available = {chapter["id"] for chapter in directory["chapters"]} - assigned
        if not volume_ids.issuperset(assignments.values()) or not available.issuperset(assignments):
            raise HTTPException(409, "分卷或章节归属已变化，请重新预览。")
        identifiers = []
        for position, volume in enumerate(volumes, start=len(existing)):
            if volume.id is not None or volume.chapter_ids:
                raise HTTPException(422, "仅可追加空白新卷。")
            identifier = self.identifier("volume")
            self.session.add(ChapterVolume(
                id=identifier, novel_id=novel_id, position=position, title=volume.title, summary=volume.summary,
            ))
            identifiers.append(identifier)
        for chapter_id, volume_id in assignments.items():
            self.session.add(VolumeChapter(novel_id=novel_id, chapter_id=chapter_id, volume_id=volume_id))
        self._record_update(novel_id, revision + 1, len(existing) + len(volumes), len(assigned) + len(assignments))
        return identifiers

    def save(self, novel_id: str, payload: VolumeStructureUpdate) -> dict:
        self._advance_revision(novel_id, payload.structure_revision)
        scope = ChapterVolume.novel_id == novel_id
        volume_ids = set(self.session.scalars(select(ChapterVolume.id).where(scope)))
        chapter_ids = set(self.session.scalars(select(Chapter.id).where(Chapter.novel_id == novel_id)))
        volumes = []
        assignments: list[dict[str, str]] = []
        for position, volume in enumerate(payload.volumes):
            if volume.id is not None and volume.id not in volume_ids:
                raise HTTPException(422, "卷不存在或不属于当前作品。")
            if not chapter_ids.issuperset(volume.chapter_ids):
                raise HTTPException(422, "章节不存在或不属于当前作品。")
            volume_id = volume.id or self.identifier("volume")
            volumes.append({
                "id": volume_id, "novel_id": novel_id, "position": position,
                "title": volume.title, "summary": volume.summary,
            })
            assignments.extend(
                {"chapter_id": chapter_id, "volume_id": volume_id, "novel_id": novel_id}
                for chapter_id in volume.chapter_ids
            )

        self.session.execute(delete(ChapterVolume).where(scope))
        if volumes:
            self.session.execute(insert(ChapterVolume), volumes)
        if assignments:
            self.session.execute(insert(VolumeChapter), assignments)
        self._record_update(novel_id, payload.structure_revision + 1, len(volumes), len(assignments))
        return self.get(novel_id)
