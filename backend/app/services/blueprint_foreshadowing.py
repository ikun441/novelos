import hmac
import json
import re
from collections import Counter, defaultdict
from secrets import token_bytes
from typing import NamedTuple

from sqlalchemy import case, func, select

from backend.app.core.unit_of_work import UnitOfWork
from backend.app.models import AuditEvent, Chapter, Entity, Foreshadowing, StoryEvent, StoryTimeline
from backend.app.schemas.blueprints import BlueprintAdoptionItem, BlueprintAdoptionPreview
from backend.app.schemas.foreshadowing import ForeshadowingCreate, ForeshadowingLinkInput
from backend.app.services.blueprint_clue_fields import FORESHADOWING_KIND, LINK_TYPES, TARGET_LIMITS

FORESHADOWING_KEY = re.compile(r"clue-[0-9a-f]{64}")
_PREVIEW_SECRET = token_bytes(32)


class Endpoint(NamedTuple):
    identifier: str
    revision: int


Bindings = dict[str, list[Endpoint]]


def _references(item: BlueprintAdoptionItem) -> list[tuple[str, str, str]]:
    return [
        (label, LINK_TYPES.get(label, "chapter"), name.casefold())
        for label in TARGET_LIMITS if label in item.fields
        for name in (item.fields[label].split("、") if label in LINK_TYPES else [item.fields[label]])
    ]


def _candidates(
    work: UnitOfWork, novel_id: str, names: dict[str, set[str]],
) -> dict[tuple[str, str], Endpoint | None]:
    queries = {
        "entity": select(Entity.name, Entity.id, Entity.revision).where(Entity.novel_id == novel_id, Entity.kind == "角色"),
        "story_event": select(StoryEvent.title, StoryEvent.id, StoryEvent.revision).where(StoryEvent.novel_id == novel_id),
        "timeline": select(StoryTimeline.name, StoryTimeline.id, StoryTimeline.revision).where(StoryTimeline.novel_id == novel_id),
        "chapter": select(Chapter.title, Chapter.id, Chapter.revision).where(Chapter.novel_id == novel_id),
    }
    matches: dict[tuple[str, str], Endpoint | None] = {}
    for target_type, requested in names.items():
        for name, identifier, revision in work.session.execute(queries[target_type]):
            normalized = name.strip().casefold()
            if normalized in requested:
                key = target_type, normalized
                matches[key] = None if key in matches else Endpoint(identifier, revision)
    return matches


def _change_count(work: UnitOfWork, novel_id: str) -> int:
    """Renames and deletions leave no title history, only book-scoped audit events."""
    details = case((func.json_valid(AuditEvent.details), AuditEvent.details), else_="{}")
    return work.session.scalar(select(func.count()).select_from(AuditEvent).where(
        AuditEvent.target_type == "foreshadowing",
        AuditEvent.action.in_(("foreshadowing.updated", "foreshadowing.deleted")),
        func.json_extract(details, "$.novel_id") == novel_id,
    )) or 0


def _preview_key(
    preview: BlueprintAdoptionPreview, item: BlueprintAdoptionItem, bindings: Bindings, changes: int,
) -> str:
    binding = json.dumps([
        preview.novel_id, preview.blueprint_id, preview.revision, preview.published_revision,
        item.key, item.name, item.content, item.fields, bindings, changes, item.blocked is not None,
    ], sort_keys=True).encode()
    return "clue-" + hmac.digest(_PREVIEW_SECRET, binding, "sha256").hex()


def _record(item: BlueprintAdoptionItem, bindings: Bindings) -> ForeshadowingCreate:
    fields = item.fields
    return ForeshadowingCreate(
        title=item.name, description=fields["描述"], surface_meaning=fields.get("表层含义", ""),
        true_meaning=fields.get("真实含义", ""), importance=int(fields["重要程度"]), status="open",
        setup_chapter_id=bindings["埋设章节"][0].identifier if "埋设章节" in bindings else None,
        planned_resolution_chapter_id=bindings["计划回收章节"][0].identifier if "计划回收章节" in bindings else None,
        links=[
            ForeshadowingLinkInput(target_type=target_type, target_id=target.identifier)
            for label, target_type in LINK_TYPES.items() for target in bindings.get(label, [])
        ],
    )


def plan_foreshadowing(work: UnitOfWork, preview: BlueprintAdoptionPreview) -> dict[str, ForeshadowingCreate]:
    items = [item for item in preview.items if item.stage == "plot" and item.kind == FORESHADOWING_KIND]
    if not items:
        return {}
    counts = Counter(item.name.casefold() for item in items)
    existing = {title.strip().casefold() for title in work.session.scalars(
        select(Foreshadowing.title).where(Foreshadowing.novel_id == preview.novel_id)
    )}
    changes = _change_count(work, preview.novel_id)
    references = {item.key: _references(item) for item in items}
    names: dict[str, set[str]] = defaultdict(set)
    for targets in references.values():
        for _, target_type, name in targets:
            names[target_type].add(name)
    candidates = _candidates(work, preview.novel_id, names)
    records = {}
    for item in items:
        title = item.name.casefold()
        bindings: Bindings = {}
        if title in existing:
            item.blocked = "本书已有同名伏笔，请更换标题。"
        elif counts[title] > 1:
            item.blocked = "正式蓝图中伏笔标题重复，请区分名称后重新发布。"
        else:
            for label, target_type, name in references[item.key]:
                key = target_type, name
                target = candidates.get(key)
                if target is None:
                    reason = "存在同名目标，请先区分重名" if key in candidates else "缺少对应档案，请先建档"
                    item.blocked = f"本书「{label}」{reason}，再刷新预览。"
                    break
                bindings.setdefault(label, []).append(target)
        record = None
        if not item.blocked:
            try:
                record = _record(item, bindings)
            except ValueError:
                item.blocked = "伏笔或关联目标不符合建档要求，请检查后刷新预览。"
        item.key = _preview_key(preview, item, bindings, changes)
        if record is not None:
            records[item.key] = record
    return records
