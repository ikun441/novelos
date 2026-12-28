"""Plan editable maps from the published world's plain-text features."""
import hmac
import json
import re
from collections import Counter
from secrets import token_bytes
from uuid import uuid4

from sqlalchemy import case, func, select

from backend.app.core.unit_of_work import UnitOfWork
from backend.app.models import AuditEvent, Entity, WorldMap, WorldMapVersion
from backend.app.schemas.blueprints import BlueprintAdoptionItem, BlueprintAdoptionPreview
from backend.app.schemas.writing import (
    WorldMapBinding, WorldMapCreate, WorldMapDocument, WorldMapLayer, WorldMapObject, WorldMapPoint,
)
from backend.app.services.blueprint_entries import MAP_KIND, MapFeature

MAP_KEY = re.compile(r"map-[0-9a-f]{64}")
_PREVIEW_SECRET = token_bytes(32)
_FILLS = ("#D1E7D5", "#F2E1B8", "#D5E6F3", "#EAD7C7")
Endpoint = tuple[str, int]


def _places(work: UnitOfWork, novel_id: str, names: set[str]) -> dict[str, Endpoint | None]:
    matches: dict[str, Endpoint | None] = {}
    if names:
        rows = work.session.execute(select(Entity.name, Entity.id, Entity.revision).where(
            Entity.novel_id == novel_id, Entity.kind == "地点",
        ))
        for name, identifier, revision in rows:
            normalized = name.strip().casefold()
            if normalized in names:
                matches[normalized] = None if normalized in matches else (identifier, revision)
    return matches


def _map_history(work: UnitOfWork, novel_id: str) -> tuple[Counter[str], int]:
    """A rename keeps the old name in history; deletion only leaves a book-scoped audit event."""
    rows = work.session.execute(select(WorldMapVersion.name, func.count()).where(
        WorldMapVersion.novel_id == novel_id,
    ).group_by(WorldMapVersion.name))
    history: Counter[str] = Counter()
    for name, count in rows:
        history[name.strip().casefold()] += count
    details = case((func.json_valid(AuditEvent.details), AuditEvent.details), else_="{}")
    deletions = work.session.scalar(select(func.count()).select_from(AuditEvent).where(
        AuditEvent.action == "world_map.deleted", AuditEvent.target_type == "world_map",
        func.json_extract(details, "$.novel_id") == novel_id,
    ))
    return history, deletions or 0


def _preview_key(
    preview: BlueprintAdoptionPreview, item: BlueprintAdoptionItem, places: dict[str, Endpoint],
    past_versions: int, deletions: int,
) -> str:
    binding = json.dumps([
        preview.novel_id, preview.blueprint_id, preview.revision, preview.published_revision,
        item.key, item.name, item.content, places, past_versions, deletions, item.blocked is not None,
    ], sort_keys=True).encode()
    return "map-" + hmac.digest(_PREVIEW_SECRET, binding, "sha256").hex()


def _outline(left: int, top: int, width: int, height: int) -> list[WorldMapPoint]:
    return [WorldMapPoint(x=left + offset_x, y=top + offset_y) for offset_x, offset_y in (
        (22, 52), (width // 3, 16), (width - 70, 30), (width - 18, height // 2),
        (width - 40, height - 34), (width // 2, height - 16), (42, height - 24), (16, height // 2),
    )]


def _document(features: list[MapFeature], places: dict[str, Endpoint]) -> WorldMapDocument:
    """Lay out successive regions in a grid, with following places inside their region."""
    groups: list[list[MapFeature]] = []
    for feature in features:
        if feature.kind == "区域" or not groups or groups[-1][0].kind != "区域":
            groups.append([])
        groups[-1].append(feature)

    regions = WorldMapLayer(id=uuid4().hex, name="区域", kind="geography")
    markers = WorldMapLayer(id=uuid4().hex, name="地点", kind="custom")
    labels = WorldMapLayer(id=uuid4().hex, name="标注", kind="custom")
    objects: list[WorldMapObject] = []
    columns = min(3, len(groups))
    rows = (len(groups) + columns - 1) // columns
    width = max(1200 // columns, 180 + 22 * max(len(feature.name) for feature in features))
    top = 0
    for start in range(0, len(groups), columns):
        row = groups[start:start + columns]
        height = max(800 // rows, 116 + 64 * max(len(group) for group in row))
        for column, group in enumerate(row):
            left = column * width
            for index, feature in enumerate(group):
                bindings = []
                if feature.binding:
                    target_id, _ = places[feature.binding.casefold()]
                    bindings.append(WorldMapBinding(target_type="entity", target_id=target_id, relation="对应地点"))
                if feature.kind == "区域":
                    label_x, label_y = left + 58, top + 68
                    shape = WorldMapObject(
                        id=uuid4().hex, layer_id=regions.id, kind="polygon", name=feature.name,
                        points=_outline(left, top, width, height), fill=_FILLS[(start + column) % len(_FILLS)],
                        stroke="#57786A", stroke_width=2, notes=feature.notes, bindings=bindings,
                    )
                else:
                    space = width - 150 - 22 * len(feature.name)
                    marker_x = left + 68 + (space * (1 if index % 2 else 3) // 4 if index else space // 2)
                    marker_y = top + (76 + (height - 110) * index // len(group) if index else height // 2)
                    label_x, label_y = marker_x + 16, marker_y + 6
                    shape = WorldMapObject(
                        id=uuid4().hex, layer_id=markers.id, kind="marker", name=feature.name,
                        x=marker_x, y=marker_y, fill="#B94D2C", stroke="#FFFFFF", stroke_width=2,
                        notes=feature.notes, bindings=bindings,
                    )
                objects.append(shape)
                objects.append(WorldMapObject(
                    id=uuid4().hex, layer_id=labels.id, kind="label", name=feature.name + "（标注）",
                    text=feature.name, x=label_x, y=label_y, fill="#263D49", stroke="none", stroke_width=0,
                ))
        top += height
    used = {item.layer_id for item in objects}
    return WorldMapDocument(
        width=width * columns, height=top, objects=objects,
        layers=[layer for layer in (regions, markers, labels) if layer.id in used],
    )


def plan_maps(
    work: UnitOfWork, preview: BlueprintAdoptionPreview, maps: dict[str, list[MapFeature]],
) -> dict[str, WorldMapCreate]:
    items = [item for item in preview.items if item.kind == MAP_KIND]
    if not items:
        return {}
    counts = Counter(item.name.casefold() for item in items)
    existing = {name.strip().casefold() for name in work.session.scalars(
        select(WorldMap.name).where(WorldMap.novel_id == preview.novel_id)
    )}
    history, deletions = _map_history(work, preview.novel_id)
    candidates = _places(work, preview.novel_id, {
        feature.binding.casefold() for features in maps.values() for feature in features if feature.binding
    })
    records = {}
    for item in items:
        name = item.name.casefold()
        features = maps[item.key]
        places: dict[str, Endpoint] = {}
        if name in existing:
            item.blocked = "本书已有同名地图，请更换地图名称。"
        elif counts[name] > 1:
            item.blocked = "正式蓝图中地图重名，请区分名称后重新发布。"
        for feature in features:
            if not feature.binding or item.blocked:
                continue
            target = feature.binding.casefold()
            match = candidates.get(target)
            if match is None:
                reason = "本书有同名地点，请先区分重名地点" if target in candidates else "本书缺少绑定地点，请先建档"
                item.blocked = reason + "，再刷新预览。"
            else:
                places[target] = match
        record = None
        if not item.blocked:
            try:
                record = WorldMapCreate(name=item.name, document=_document(features, places))
            except ValueError:
                item.blocked = "地图或绑定地点不符合建档要求，请检查后刷新预览。"
        item.key = _preview_key(preview, item, places, history[name], deletions)
        if record is not None:
            records[item.key] = record
    return records
