"""Authorize and collect a saved branch without consulting its live sources."""
import json
from typing import Annotated, Any

from fastapi import HTTPException
from pydantic import ConfigDict, Field, TypeAdapter
from sqlalchemy import case, func, literal, select, tuple_
from sqlalchemy.orm import Session

from backend.app.models import StoryBranch, StoryBranchVersion
from backend.app.schemas.branches import BranchCreate, BranchEdge, BranchSnapshot, DRAFT_LIMITS, Revision, Text
from backend.app.schemas.plot import PlotEdgeKind


_Record = dict[str, Any]
_BranchId = Annotated[Text, Field(min_length=1, max_length=120, pattern=r"\S")]
_REQUIRED = {
    "chapter": {"read_chapters"},
    "character": {"read_characters", "read_character_psychology"},
    "plot_node": {"read_story_graph"},
}
_DENIED = "当前 Agent 没有读取完整分支所需的权限。"
_INVALID = "分支快照不完整或已损坏，请检查后重试。"


class _Manifest(BranchCreate):
    id: _BranchId
    revision: Revision

    @property
    def title(self) -> str:
        return f"{self.name} · r{self.revision}"

    @property
    def required(self) -> set[str]:
        return {"read_branches"}.union(*(_REQUIRED[target.kind] for target in self.targets))


class _Edge(BranchEdge):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: Text = Field(min_length=1, max_length=200, pattern=r"\S")
    kind: PlotEdgeKind
    condition: Text = Field(max_length=4000)


_BRANCH_ID = TypeAdapter(_BranchId)
_ITEMS = TypeAdapter(list[BranchSnapshot])
_EDGES = TypeAdapter(list[_Edge])


def _checked_fields(pairs: list[tuple[str, Any]]) -> _Record:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError
    for value in fields.values():
        if isinstance(value, str):
            value.encode("utf-8")
    return fields


def _manifests(session: Session, novel_id: str, target_id: str | None = None) -> list[_Manifest]:
    branch, version = StoryBranch, StoryBranchVersion
    owner = (version.novel_id == branch.novel_id) & (version.branch_id == branch.id)
    latest = select(func.max(version.revision)).where(owner).correlate(branch).scalar_subquery()
    statement = select(
        branch.id, branch.name, branch.revision, branch.item_count, version.targets_json, latest.label("latest"),
    ).outerjoin(version, owner & (version.revision == 1)).where(branch.novel_id == novel_id)
    if target_id is not None:
        statement = statement.where(branch.id == target_id)
    manifests = []
    for row in session.execute(statement.order_by(branch.updated_at.desc(), branch.id.desc())):
        try:
            manifest = _Manifest.model_validate({
                "id": row.id, "name": row.name, "revision": row.revision,
                "targets": json.loads(row.targets_json, object_pairs_hook=_checked_fields),
            })
        except (TypeError, ValueError, RecursionError):
            raise HTTPException(409, _INVALID) from None
        if row.item_count != len(manifest.targets) or row.latest != manifest.revision:
            raise HTTPException(409, _INVALID)
        manifests.append(manifest)
    return manifests


def branch_report_targets(session: Session, novel_id: str) -> list[_Record]:
    return [{
        "scope": "branch", "target_id": branch.id, "title": branch.title,
        "required_capabilities": sorted(branch.required),
    } for branch in _manifests(session, novel_id)]


def _snapshot(session: Session, novel_id: str, manifest: _Manifest) -> tuple[list[BranchSnapshot], list[_Edge]]:
    branch, version = StoryBranch, StoryBranchVersion
    expected = {target.key for target in manifest.targets}
    entries = func.json_each(version.items_json).table_valued("type", "value")
    entry = case((entries.c.type == "object", entries.c.value), else_="{}")
    key = tuple_(func.coalesce(func.json_extract(entry, "$.kind"), ""),
                 func.coalesce(func.json_extract(entry, "$.target_id"), ""))
    unexpected = select(1).select_from(entries).where(key.not_in(expected)).correlate(version).exists()
    graph = "read_story_graph" in manifest.required
    statement = select(version.items_json, branch.edges_json if graph else literal("[]")).join_from(
        branch, version, (version.novel_id == branch.novel_id) & (version.branch_id == branch.id)
        & (version.revision == branch.revision),
    ).where(
        branch.novel_id == novel_id, branch.id == manifest.id, branch.revision == manifest.revision,
        func.json_valid(version.items_json), func.json_valid(branch.edges_json), ~unexpected,
    )
    if not graph:
        statement = statement.where(func.json_type(branch.edges_json) == "array",
                                    func.json_array_length(branch.edges_json) == 0)
    row = session.execute(statement).one_or_none()
    if row is None:
        raise HTTPException(409, _INVALID)
    try:
        items = _ITEMS.validate_python(json.loads(row[0], object_pairs_hook=_checked_fields), strict=True)
        edges = _EDGES.validate_python(json.loads(row[1], object_pairs_hook=_checked_fields), strict=True)
    except (TypeError, ValueError, RecursionError):
        raise HTTPException(409, _INVALID) from None
    if len(items) != len(expected) or {item.key for item in items} != expected:
        raise HTTPException(409, _INVALID)
    for item in items:
        if not item.title.strip() or max(len(item.draft), len(item.base)) > DRAFT_LIMITS[item.kind]:
            raise HTTPException(409, _INVALID)
    return items, edges


def branch_report_materials(
    session: Session, novel_id: str, target_id: str | None, capabilities: set[str],
) -> _Record:
    if not isinstance(capabilities, (set, frozenset)) or "read_branches" not in capabilities:
        raise HTTPException(403, _DENIED)
    try:
        identifier = _BRANCH_ID.validate_python(target_id, strict=True)
    except ValueError:
        raise HTTPException(422, "请选择有效的分析分支。") from None
    manifests = _manifests(session, novel_id, identifier)
    if not manifests:
        raise HTTPException(404, "本书中找不到该分支。")
    branch = manifests[0]
    if not branch.required.issubset(capabilities):
        raise HTTPException(403, _DENIED)
    items, edges = _snapshot(session, novel_id, branch)
    materials = [{
        "type": "branch", "id": branch.id, "title": branch.title,
        "content": {"id": branch.id, "name": branch.name, "revision": branch.revision, "read_only": True},
    }]
    materials.extend({
        "type": f"branch_{item.kind}", "id": item.target_id, "title": item.title, "content": item.draft,
    } for item in items)
    titles = {item.target_id: item.title for item in items if item.kind == "plot_node"}
    seen = set()
    for edge in edges:
        if edge.id in seen or edge.source == edge.target or edge.source not in titles or edge.target not in titles:
            raise HTTPException(409, _INVALID)
        seen.add(edge.id)
        materials.append({
            "type": "branch_plot_edge", "id": edge.id, "title": f"{titles[edge.source]} → {titles[edge.target]}",
            "content": edge.model_dump(exclude={"id"}),
        })
    if not any(item.draft.strip() for item in items):
        raise HTTPException(422, "所选分支还没有可分析的实验稿。")
    sources = [{"type": item["type"], "id": item["id"], "title": item["title"], "revision": branch.revision}
               for item in materials]
    return {"title": branch.title, "sources": sources, "materials": materials}
