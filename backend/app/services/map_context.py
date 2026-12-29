from collections.abc import Iterable

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.models import WorldMap
from backend.app.schemas.writing import WorldMapDocument, WorldMapObject, WorldMapSelection
from backend.app.services.agent_configuration import configuration_digest
from backend.app.services.context_access import check_readers, freeze_readers


_REQUIRED = {"read_world_map": "世界地图"}


def _load(session: Session, novel_id: str, map_id: str, revision: int) -> tuple[str, WorldMapDocument]:
    row = session.execute(select(
        WorldMap.name, WorldMap.revision, func.json_remove(WorldMap.document_json, "$.background"),
    ).where(WorldMap.novel_id == novel_id, WorldMap.id == map_id)).one_or_none()
    if row is None:
        raise HTTPException(404, "当前作品中找不到所选地图，请刷新地图列表。")
    if row[1] != revision:
        raise HTTPException(409, "地图已在其他窗口更新，请清空选择并重新核对地图。")
    try:
        return row[0], WorldMapDocument.model_validate_json(row[2])
    except ValidationError:
        raise HTTPException(409, "地图结构无效，请检查地图后重试。") from None


def _visible(document: WorldMapDocument) -> Iterable[WorldMapObject]:
    visible = {layer.id for layer in document.layers if layer.visible}
    return (item for item in document.objects if item.layer_id in visible and item.kind in ("marker", "polygon")
            and item.name.strip() and "\x00" not in item.id)


def _location(item: WorldMapObject) -> dict:
    location = {"kind": item.kind, "name": item.name.strip()}
    if item.kind == "marker":
        return {**location, "x": round(item.x, 2), "y": round(item.y, 2)}
    horizontal = [point.x + item.x for point in item.points]
    vertical = [point.y + item.y for point in item.points]
    return {**location, "bounds": {
        "left": round(min(horizontal), 2), "top": round(min(vertical), 2),
        "right": round(max(horizontal), 2), "bottom": round(max(vertical), 2),
    }}


def map_options(session: Session, novel_id: str, map_id: str, revision: int, query: str, offset: int, limit: int) -> dict:
    name, document = _load(session, novel_id, map_id, revision)
    needle = query.strip().casefold()
    matches = [item for item in _visible(document) if needle in item.name.casefold()]
    return {
        "novel_id": novel_id, "map_id": map_id, "name": name, "revision": revision,
        "width": document.width, "height": document.height, "total": len(matches), "offset": offset,
        "items": [{"id": item.id, **_location(item)} for item in matches[offset:offset + limit]],
    }


def map_source(session: Session, novel_id: str, selection: WorldMapSelection) -> dict:
    name, document = _load(session, novel_id, selection.map_id, selection.revision)
    selected = set(selection.object_ids)
    available = {item.id: item for item in _visible(document) if item.id in selected}
    if selected != available.keys():
        raise HTTPException(422, "地图对象不存在，或不是可见图层中已命名的区域和地点。")
    return {
        "type": "world_map", "id": selection.map_id, "title": name,
        "source": f"世界地图 · {name} · r{selection.revision} · {len(selected)} 个对象",
        "content": {
            "name": name, "revision": selection.revision, "width": document.width, "height": document.height,
            "objects": [_location(available[identifier]) for identifier in selection.object_ids],
        },
    }


def freeze_map_access(snapshots: Iterable[dict], provider_ids: set[str] | frozenset[str],
                      workspace_key: bool, expected: dict[str, int] | None) -> dict[str, int]:
    return freeze_readers(snapshots, provider_ids, workspace_key, expected, flag="map_recipient",
                          label="地图资料", required=_REQUIRED)


def check_map_access(session: Session, run: dict, *, reload_source: bool = False) -> None:
    preview = run.get("context") or {}
    selection = preview.get("selection") or {}
    reference = selection.get("world_map")
    sources = run.get("_context_payload") or []
    maps = [item for item in sources if item.get("type") == "world_map"]
    recipients = run.get("_map_recipients")
    if reference is None and not maps and "map_snapshot" not in preview and recipients is None:
        return
    if (not reference or len(maps) != 1 or run["mode"] != "model" or run["is_proposal_review"] or run.get("character_id")
            or preview.get("map_snapshot") != configuration_digest([run["novel_id"], selection, sources])):
        raise ValueError("地图资料快照不完整。")
    check_readers(run["tasks"], recipients, flag="map_recipient", required=_REQUIRED)
    chosen = WorldMapSelection.model_validate(reference)
    content = maps[0]["content"]
    if (maps[0]["id"] != chosen.map_id or content["revision"] != chosen.revision
            or len(content["objects"]) != len(chosen.object_ids)):
        raise ValueError("地图资料与选择不符。")
    if reload_source:
        try:
            current = map_source(session, run["novel_id"], chosen)
        except HTTPException as error:
            raise ValueError("地图资料不再可用。") from error
        if maps != [current]:
            raise ValueError("地图取材范围已变化。")
    else:
        revision = session.scalar(select(WorldMap.revision).where(
            WorldMap.novel_id == run["novel_id"], WorldMap.id == chosen.map_id,
        ))
        if revision != chosen.revision:
            raise ValueError("地图版本已变化。")
