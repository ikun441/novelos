import hmac
import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from secrets import token_bytes

from sqlalchemy import case, func, select

from backend.app.core.unit_of_work import UnitOfWork
from backend.app.models import CharacterAppearance, CharacterDomainVersion, StoryEventReference, StoryPlotNodeReference
from backend.app.schemas.blueprints import BlueprintAdoptionItem, BlueprintAdoptionPreview
from backend.app.schemas.writing import CharacterAppearanceCreate
from backend.app.services.blueprint_chapter_fields import ASSIGNMENT_KIND
from backend.app.services.blueprint_targets import Endpoint, resolve_targets

ASSIGNMENT_KEY = re.compile(r"assignment-[0-9a-f]{64}")
_TARGETS = {"剧情节点": "plot_node", "人物出场": "character", "故事事件": "story_event"}
_PREVIEW_SECRET = token_bytes(32)


@dataclass(frozen=True)
class ChapterAssignment:
    chapter: Endpoint
    nodes: tuple[Endpoint, ...]
    characters: tuple[Endpoint, ...]
    events: tuple[Endpoint, ...]


@dataclass
class _Links:
    occupied: set[tuple[str, str, str]] = field(default_factory=set)
    full: set[tuple[str, str]] = field(default_factory=set)
    appearances: dict[tuple[str, str], int] = field(default_factory=dict)


def _current_links(work: UnitOfWork, novel_id: str, candidates: dict[tuple[str, str], Endpoint | None]) -> _Links:
    ids: dict[str, set[str]] = defaultdict(set)
    for (kind, _), target in candidates.items():
        if target:
            ids[kind].add(target.identifier)
    state = _Links()
    chapters = ids["chapter"]
    if not chapters:
        return state
    for kind, model, owner, maximum in (
        ("plot_node", StoryPlotNodeReference, StoryPlotNodeReference.node_id, 50),
        ("story_event", StoryEventReference, StoryEventReference.event_id, 200),
    ):
        if not ids[kind]:
            continue
        scope = (model.novel_id == novel_id, owner.in_(ids[kind]))
        full = work.session.scalars(select(owner).where(*scope).group_by(owner).having(func.count() >= maximum))
        state.full.update((kind, identifier) for identifier in full)
        rows = work.session.execute(select(owner, model.target_id).where(
            *scope, model.target_type == "chapter", model.target_id.in_(chapters),
        ))
        state.occupied.update((kind, identifier, chapter) for identifier, chapter in rows)
    if ids["character"]:
        appearance = CharacterAppearance
        existing = work.session.execute(select(appearance.character_id, appearance.chapter_id).where(
            appearance.character_id.in_(ids["character"]), appearance.chapter_id.in_(chapters),
        ))
        state.occupied.update(("character", identifier, chapter) for identifier, chapter in existing if chapter)
        version = CharacterDomainVersion
        snapshot = case((func.json_valid(version.snapshot_json), version.snapshot_json), else_="{}")
        chapter_key = func.json_extract(snapshot, "$.chapter_id")
        history = work.session.execute(select(version.character_id, chapter_key, func.count()).where(
            version.record_type == "appearance", version.character_id.in_(ids["character"]), chapter_key.in_(chapters),
        ).group_by(version.character_id, chapter_key))
        state.appearances = {(identifier, chapter): count for identifier, chapter, count in history}
    return state


def _references(item: BlueprintAdoptionItem) -> list[tuple[str, str, str]]:
    return [("章节", "chapter", item.name)] + [
        (label, kind, name) for label, kind in _TARGETS.items() if label in item.fields
        for name in item.fields[label].split("、")
    ]


def plan_assignments(work: UnitOfWork, preview: BlueprintAdoptionPreview) -> dict[str, ChapterAssignment]:
    items = [item for item in preview.items if item.stage == "chapters" and item.kind == ASSIGNMENT_KIND]
    if not items:
        return {}
    counts = Counter(item.name.casefold() for item in items)
    names: dict[str, set[str]] = defaultdict(set)
    requests = {item.key: _references(item) for item in items}
    for targets in requests.values():
        for _, kind, name in targets:
            names[kind].add(name.casefold())
    candidates = resolve_targets(work, preview.novel_id, names)
    links = _current_links(work, preview.novel_id, candidates)
    records: dict[str, ChapterAssignment] = {}
    for item in items:
        bindings: dict[str, list[Endpoint]] = defaultdict(list)
        prior: list[int] = []
        if counts[item.name.casefold()] > 1:
            item.blocked = "正式蓝图中同一章节有多组分配，请合并后重新发布。"
        else:
            for label, kind, name in requests[item.key]:
                identity = kind, name.casefold()
                target = candidates.get(identity)
                if target is None:
                    reason = "有同名目标，请先区分名称" if identity in candidates else "缺少可用目标，请先建档"
                    item.blocked = f"本书「{label}：{name}」{reason}，再刷新预览。"
                    break
                bindings[kind].append(target)
                if kind == "chapter":
                    continue
                chapter_id = bindings["chapter"][0].identifier
                if (kind, target.identifier, chapter_id) in links.occupied:
                    item.blocked = f"本章已有「{label}：{name}」记录，请移除重复分配后重新发布。"
                    break
                if (kind, target.identifier) in links.full:
                    item.blocked = f"「{label}：{name}」的关联已达上限。"
                    break
                if kind == "character":
                    prior.append(links.appearances.get((target.identifier, chapter_id), 0))
        binding = json.dumps([
            preview.novel_id, preview.blueprint_id, preview.revision, preview.published_revision,
            item.key, item.name, item.content, item.fields, bindings, prior, item.blocked is not None,
        ], sort_keys=True).encode()
        item.key = "assignment-" + hmac.digest(_PREVIEW_SECRET, binding, "sha256").hex()
        if not item.blocked:
            records[item.key] = ChapterAssignment(
                bindings["chapter"][0], tuple(bindings["plot_node"]), tuple(bindings["character"]),
                tuple(bindings["story_event"]),
            )
    return records


def create_assignments(work: UnitOfWork, novel_id: str, selected: list[ChapterAssignment]) -> None:
    nodes: dict[Endpoint, list[str]] = defaultdict(list)
    events: dict[Endpoint, list[str]] = defaultdict(list)
    for record in selected:
        chapter_id = record.chapter.identifier
        for node in record.nodes:
            nodes[node].append(chapter_id)
        for event in record.events:
            events[event].append(chapter_id)
        for character in record.characters:
            payload = CharacterAppearanceCreate(chapter_id=chapter_id, appearance_type="planned")
            work.characters.create_appearance(character.identifier, payload.model_dump())
    for node, chapter_ids in nodes.items():
        work.plot.append_chapter_references(novel_id, node.identifier, node.revision, chapter_ids)
    for event, chapter_ids in events.items():
        work.timelines.append_chapter_references(novel_id, event.identifier, event.revision, chapter_ids)
