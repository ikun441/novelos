import hmac
import json
import re
from collections import Counter
from dataclasses import dataclass
from secrets import token_bytes

from fastapi import HTTPException
from sqlalchemy import func, select

from backend.app.core.unit_of_work import UnitOfWork
from backend.app.models import Chapter, ChapterVersion
from backend.app.repositories.volumes import MAX_VOLUMES
from backend.app.schemas.blueprints import BlueprintAdoptionItem, BlueprintAdoptionPreview
from backend.app.schemas.volumes import VolumeInput
from backend.app.schemas.writing import ChapterCreate
from backend.app.services.blueprint_chapter_fields import CHAPTER_KIND, VOLUME_KIND

CHAPTER_KEY = re.compile(r"(?:volume|chapter)-[0-9a-f]{64}")
MAX_CHAPTERS = 10_000
_PREVIEW_SECRET = token_bytes(32)


@dataclass(frozen=True)
class ChapterAdoption:
    payload: VolumeInput | ChapterCreate
    volume_id: str | None
    structure_revision: int
    chapter_slots: int


def _preview_key(
    preview: BlueprintAdoptionPreview, item: BlueprintAdoptionItem, revision: int, volume_id: str | None, prior: int,
) -> str:
    binding = json.dumps([
        preview.novel_id, preview.blueprint_id, preview.revision, preview.published_revision,
        item.key, item.kind, item.name, item.content, item.fields, revision, volume_id, prior, item.blocked is not None,
    ], sort_keys=True).encode()
    prefix = "volume-" if item.kind == VOLUME_KIND else "chapter-"
    return prefix + hmac.digest(_PREVIEW_SECRET, binding, "sha256").hex()


def plan_chapters(work: UnitOfWork, preview: BlueprintAdoptionPreview) -> dict[str, ChapterAdoption]:
    items = [item for item in preview.items if item.stage == "chapters" and item.kind in (VOLUME_KIND, CHAPTER_KIND)]
    if not items:
        return {}
    directory = work.volumes.get(preview.novel_id)
    revision = directory["structure_revision"]
    chapter_slots = MAX_CHAPTERS - len(directory["chapters"])
    volumes: dict[str, str | None] = {}
    for volume in directory["volumes"]:
        title = volume["title"].strip().casefold()
        volumes[title] = None if title in volumes else volume["id"]
    chapters = {chapter["title"].strip().casefold() for chapter in directory["chapters"]}
    counts = Counter((item.kind, item.name.casefold()) for item in items)
    prior: Counter[str] = Counter()
    if any(item.kind == CHAPTER_KIND for item in items):
        preview.warnings.append("新章节仅建空白草稿。章节摘要只保存在首个版本的摘要中，不写入正文，关联剧情节点、计划出场或事件须另选章节分配。")
        rows = work.session.execute(select(ChapterVersion.title, func.count()).join(Chapter).where(
            Chapter.novel_id == preview.novel_id,
        ).group_by(ChapterVersion.title))
        for name, count in rows:
            normalized = name.strip().casefold()
            if (CHAPTER_KIND, normalized) in counts:
                prior[normalized] += count

    records = {}
    for item in items:
        title = item.name.casefold()
        is_volume = item.kind == VOLUME_KIND
        available = MAX_VOLUMES - len(directory["volumes"]) if is_volume else chapter_slots
        volume_name = item.fields.get("所属卷", "")
        target = volume_name.casefold()
        volume_id = volumes.get(target) if target else None
        if title in (volumes if is_volume else chapters):
            item.blocked = f"本书中已有同名{item.kind}，不会覆盖。"
        elif counts[item.kind, title] > 1:
            item.blocked = f"正式蓝图中有同名{item.kind}，请区分名称后重新发布。"
        elif available <= 0:
            item.blocked = f"本书{item.kind}数量已达上限。"
        elif target and volume_id is None:
            if target in volumes:
                item.blocked = f"本书中有同名分卷「{volume_name}」，请先区分卷名，再刷新预览。"
            else:
                item.blocked = f"本书缺少分卷「{volume_name}」，请先建档，再刷新预览并确认章节。"
        item.key = _preview_key(preview, item, revision, volume_id, 0 if is_volume else prior[title])
        if item.blocked:
            continue
        payload: VolumeInput | ChapterCreate
        if is_volume:
            payload = VolumeInput(title=item.name, summary=item.fields.get("摘要", ""), chapter_ids=[])
        else:
            payload = ChapterCreate(title=item.name, content="", summary=item.fields["摘要"], source="manual")
        records[item.key] = ChapterAdoption(payload, volume_id, revision, chapter_slots)
    return records


def create_chapters(work: UnitOfWork, novel_id: str, selected: dict[str, ChapterAdoption]) -> dict[str, str]:
    if not selected:
        return {}
    baseline = next(iter(selected.values()))
    if sum(isinstance(record.payload, ChapterCreate) for record in selected.values()) > baseline.chapter_slots:
        raise HTTPException(409, f"每部作品最多 {MAX_CHAPTERS} 章，请减少勾选后再试。")
    created: dict[str, str] = {}
    volumes: dict[str, VolumeInput] = {}
    assignments: dict[str, str] = {}
    for key, record in selected.items():
        if isinstance(record.payload, VolumeInput):
            volumes[key] = record.payload
            continue
        identifier = work.chapters.create(novel_id, record.payload).id
        created[key] = identifier
        if record.volume_id is not None:
            assignments[identifier] = record.volume_id
    if volumes or assignments:
        revision = baseline.structure_revision + len(created)
        identifiers = work.volumes.append(novel_id, revision, list(volumes.values()), assignments)
        created.update(zip(volumes, identifiers, strict=True))
    return created
