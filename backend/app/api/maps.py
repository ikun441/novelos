"""Transactional world map routes and allowlisted SVG export."""
from urllib.parse import quote
from xml.etree.ElementTree import Element, SubElement, tostring

from fastapi import APIRouter, Query
from fastapi.responses import Response

from backend.app.schemas.writing import (
    WorldMapCreate, WorldMapDocument, WorldMapObject, WorldMapRecord, WorldMapSummary, WorldMapUpdate,
    WorldMapRestore, WorldMapVersionRecord, WorldMapVersionSummary,
)
from backend.app.services.map_context import map_options


def _svg_text(value: str) -> str:
    return "".join(character for character in value if (
        character in "\t\n\r" or 0x20 <= ord(character) <= 0xD7FF
        or 0xE000 <= ord(character) <= 0xFFFD or 0x10000 <= ord(character) <= 0x10FFFF
    ))


def _world_map_svg(name: str, document: WorldMapDocument) -> str:
    root = Element("svg", {
        "xmlns": "http://www.w3.org/2000/svg",
        "width": str(document.width), "height": str(document.height),
        "viewBox": f"0 0 {document.width} {document.height}", "overflow": "hidden",
    })
    SubElement(root, "title").text = _svg_text(name)
    if document.background:
        background = document.background
        SubElement(root, "image", {
            "href": background.data_url, "x": str(background.x), "y": str(background.y),
            "width": str(background.width), "height": str(background.height),
            "opacity": str(background.opacity), "preserveAspectRatio": "none",
        })
    objects_by_layer: dict[str, list[WorldMapObject]] = {layer.id: [] for layer in document.layers}
    for item in document.objects:
        objects_by_layer[item.layer_id].append(item)
    for layer in document.layers:
        if not layer.visible:
            continue
        group = SubElement(root, "g")
        SubElement(group, "title").text = _svg_text(layer.name)
        for item in objects_by_layer[layer.id]:
            attributes = {
                "fill": item.fill, "stroke": item.stroke, "stroke-width": str(item.stroke_width),
            }
            if item.kind in ("polygon", "path"):
                attributes["transform"] = f"translate({item.x} {item.y})"
            if item.kind == "polygon":
                shape = SubElement(group, "polygon", attributes | {
                    "points": " ".join(f"{point.x},{point.y}" for point in item.points),
                })
            elif item.kind == "path":
                if item.path_data:
                    shape = SubElement(group, "path", attributes | {"d": item.path_data})
                else:
                    shape = SubElement(group, "polyline", attributes | {
                        "points": " ".join(f"{point.x},{point.y}" for point in item.points),
                    })
            elif item.kind == "marker":
                shape = SubElement(group, "circle", attributes | {
                    "cx": str(item.x), "cy": str(item.y), "r": "7",
                })
            else:
                shape = SubElement(group, "text", attributes | {
                    "x": str(item.x), "y": str(item.y), "font-size": "20",
                    "xml:space": "preserve",
                })
                shape.text = _svg_text(item.text or item.name)
            if item.name:
                SubElement(shape, "title").text = _svg_text(item.name)
    return tostring(root, encoding="unicode")


def maps_router(unit_of_work_factory):
    router = APIRouter(tags=["World maps"])

    @router.get("/api/novels/{novel_id}/maps", response_model=list[WorldMapSummary])
    def list_maps(novel_id: str):
        with unit_of_work_factory() as work:
            return work.maps.list_for_novel(novel_id)

    @router.get("/api/novels/{novel_id}/maps/{map_id}/context-objects")
    def list_context_objects(novel_id: str, map_id: str, revision: int = Query(ge=1, le=2**53 - 1),
                             q: str = Query(default="", max_length=120), offset: int = Query(default=0, ge=0, le=100000),
                             limit: int = Query(default=20, ge=1, le=100)):
        with unit_of_work_factory() as work:
            return map_options(work.session, novel_id, map_id, revision, q, offset, limit)

    @router.post("/api/novels/{novel_id}/maps", status_code=201, response_model=WorldMapRecord)
    def create_map(novel_id: str, payload: WorldMapCreate):
        with unit_of_work_factory() as work:
            return work.maps.view(work.maps.create(novel_id, payload))

    @router.get("/api/maps/{map_id}", response_model=WorldMapRecord)
    def get_map(map_id: str):
        with unit_of_work_factory() as work:
            return work.maps.view(work.maps.get(map_id))

    @router.put("/api/maps/{map_id}", response_model=WorldMapRecord)
    def update_map(map_id: str, payload: WorldMapUpdate):
        with unit_of_work_factory() as work:
            return work.maps.view(work.maps.update(map_id, payload))

    @router.delete("/api/maps/{map_id}", status_code=204)
    def delete_map(map_id: str, revision: int = Query(ge=1)):
        with unit_of_work_factory() as work:
            work.maps.delete(map_id, revision)
        return Response(status_code=204)

    @router.get("/api/maps/{map_id}/versions", response_model=list[WorldMapVersionSummary])
    def list_map_versions(map_id: str, limit: int = Query(default=20, ge=1, le=100), before_revision: int | None = Query(default=None, ge=1)):
        with unit_of_work_factory() as work:
            return work.maps.list_versions(map_id, limit, before_revision)

    @router.get("/api/maps/{map_id}/versions/{version_id}", response_model=WorldMapVersionRecord)
    def get_map_version(map_id: str, version_id: str):
        with unit_of_work_factory() as work:
            return work.maps.version_view(work.maps.get_version(map_id, version_id))

    @router.post("/api/maps/{map_id}/versions/{version_id}/restore", response_model=WorldMapRecord)
    def restore_map_version(map_id: str, version_id: str, payload: WorldMapRestore):
        with unit_of_work_factory() as work:
            return work.maps.view(work.maps.restore(map_id, version_id, payload.revision))

    @router.get("/api/maps/{map_id}/svg")
    def export_map_svg(map_id: str):
        with unit_of_work_factory() as work:
            record = work.maps.get(map_id)
            document = work.maps.document(record)
            filename = quote(record.name + ".svg", safe="")
            content = _world_map_svg(record.name, document)
        return Response(content=content, media_type="image/svg+xml", headers={
            "Content-Disposition": f"attachment; filename=\"world-map.svg\"; filename*=UTF-8''{filename}",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; img-src data:; sandbox",
        })

    return router
