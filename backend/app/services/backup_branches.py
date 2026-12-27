"""Portable experimental drafts and their immutable, same-book ancestry."""
from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Iterable
from graphlib import TopologicalSorter
from typing import TYPE_CHECKING, Annotated, Callable

from fastapi import HTTPException
from pydantic import ConfigDict, Field

from backend.app.schemas.branches import (
    Action, BranchEdge, BranchHistory, BranchRef, BranchSnapshot, BranchSummary, DRAFT_LIMITS, Name, Text,
)
from backend.app.schemas.plot import PlotEdgeKind

if TYPE_CHECKING:
    from backend.app.services.backups import BackupPackage


BRANCH_TABLES = ("story_branches", "story_branch_versions")
_Identifier = Annotated[Text, Field(min_length=1, max_length=120, pattern=r"\S")]
_Timestamp = Annotated[Text, Field(min_length=1, max_length=64, pattern=r"\S")]
_TITLE_LIMITS = {"chapter": 120, "character": 80, "plot_node": 160}
_RECORD_TYPES = {"chapter": "chapter", "character": "entity", "plot_node": "node", "plot_edge": "edge"}


class _BackupEdge(BranchEdge):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: _Identifier
    source: _Identifier
    target: _Identifier
    kind: PlotEdgeKind
    condition: Text = Field(max_length=4000)


class BackupBranch(BranchSummary):
    model_config = ConfigDict(extra="forbid", strict=True, from_attributes=False)

    id: _Identifier
    novel_id: _Identifier
    name: Name
    parent_id: _Identifier | None
    item_count: int = Field(ge=1, le=100)
    edges: list[_BackupEdge] = Field(max_length=200_000)
    created_at: _Timestamp
    updated_at: _Timestamp


class BackupBranchVersion(BranchHistory):
    model_config = ConfigDict(extra="forbid", strict=True)

    novel_id: _Identifier
    branch_id: _Identifier
    created_at: _Timestamp
    targets: list[BranchRef] = Field(min_length=1, max_length=100)
    items: list[BranchSnapshot] = Field(min_length=1, max_length=100)


def read_branches(
    connection: sqlite3.Connection, novel_id: str, max_bytes: int,
    unique_object: Callable[[list[tuple[str, object]]], dict[str, object]],
) -> dict[str, list[dict[str, object]]]:
    def records(query: str, *fields: str) -> list[dict[str, object]]:
        nonlocal max_bytes
        result = []
        for row in connection.execute(query, (novel_id,)):
            record = dict(row)
            for field in fields:
                raw = record.pop(field + "_json")
                try:
                    max_bytes -= len(raw)
                    if max_bytes < 0:
                        raise HTTPException(413, "备份超过 10 MB 限制。")
                    record[field] = json.loads(raw, object_pairs_hook=unique_object)
                except (ValueError, TypeError, RecursionError) as error:
                    raise HTTPException(409, "实验分支快照损坏，无法备份。") from error
            result.append(record)
        return result

    return {
        "story_branches": records(
            "SELECT id,novel_id,name,parent_id,parent_revision,revision,item_count,edges_json,created_at,updated_at "
            "FROM story_branches WHERE novel_id=? ORDER BY created_at,id", "edges",
        ),
        "story_branch_versions": records(
            "SELECT novel_id,branch_id,revision,action,created_at,targets_json,items_json "
            "FROM story_branch_versions WHERE novel_id=? ORDER BY branch_id,revision", "targets", "items",
        ),
    }


def branch_references(package: BackupPackage) -> dict[str, str]:
    references = {edge.id: "plot_edge" for branch in package.story_branches for edge in branch.edges}
    for version in package.story_branch_versions:
        for item in version.items:
            if references.setdefault(item.target_id, item.kind) != item.kind:
                raise ValueError("conflicting branch reference types")
    return references


def check_branch_owners(connection: sqlite3.Connection, novel_id: str, references: dict[str, str]) -> None:
    identifiers = json.dumps(list(references))
    for table, field in (
        ("chapters", "id"), ("entities", "id"), ("story_plot_nodes", "id"), ("story_plot_edges", "id"),
        ("chapter_deletion_archives", "original_chapter_id"), ("story_plot_node_versions", "node_id"),
        ("story_plot_edge_versions", "edge_id"), ("story_branches", "id"),
    ):
        if connection.execute(
            f"SELECT 1 FROM {table} WHERE {field} IN (SELECT value FROM json_each(?)) AND novel_id<>? LIMIT 1",
            (identifiers, novel_id),
        ).fetchone():
            raise ValueError("branch target belongs to another novel")


def remap_branch_references(package: BackupPackage, mapping: dict[str, str]) -> None:
    for version in package.story_branch_versions:
        for reference in (*version.items, *version.targets):
            reference.target_id = mapping.get(reference.target_id, reference.target_id)
    for branch in package.story_branches:
        for edge in branch.edges:
            edge.id = mapping.get(edge.id, edge.id)
            edge.source = mapping.get(edge.source, edge.source)
            edge.target = mapping.get(edge.target, edge.target)


def alias_archived_characters(package: BackupPackage, aliases: dict[str, str]) -> None:
    if not aliases:
        return

    def replace(record: dict[str, object], *fields: str) -> bool:
        changed = False
        for field in fields:
            identifier = record.get(field)
            if isinstance(identifier, str) and identifier in aliases:
                record[field] = aliases[identifier]
                changed = True
        return changed

    def replace_references(records: Iterable[dict[str, object]]) -> bool:
        changed = False
        for record in records:
            if not isinstance(record, dict):
                raise ValueError("invalid archived reference")
            if record.get("target_type") == "entity" and replace(record, "target_id"):
                changed = True
        return changed

    for version in package.entity_versions:
        for relation in version.snapshot.relationships:
            if relation.target_type == "entity" and relation.target_id in aliases:
                relation.target_id = aliases[relation.target_id]
    for history in package.character_domain_versions:
        replace_references([history.snapshot])
        replace(history.snapshot, "location_entity_id", "faction_entity_id", "recent_event_entity_id", "event_entity_id")
    for map_version in package.world_map_versions:
        for shape in map_version.document.objects:
            for binding in shape.bindings:
                if binding.target_type == "entity" and binding.target_id in aliases:
                    binding.target_id = aliases[binding.target_id]
    for archive in package.chapter_archives:
        references = archive.archive["references"]
        for group in references.get("summary", []):
            if group.get("type") in ("entity", "ocean_evidence", "world_rule"):
                group["ids"] = [aliases.get(identity, identity) for identity in group.get("ids", [])]
        for category in ("character_knowledge", "character_appearances", "character_states", "suggestions"):
            for record in references.get(category, []):
                replace(record, "character_id", "event_entity_id")
                replace_references([record])
        for entity in references.get("entities", []):
            replace(entity, "id")
            relations = json.loads(entity.get("relationships_json") or "[]")
            if replace_references(relations):
                entity["relationships_json"] = json.dumps(relations, ensure_ascii=False, separators=(",", ":"))
        for world_map in references.get("maps", []):
            document = json.loads(world_map["document_json"])
            bindings = (binding for shape in document.get("objects", []) for binding in shape.get("bindings", []))
            if replace_references(bindings):
                world_map["document_json"] = json.dumps(document, ensure_ascii=False, separators=(",", ":"))


def _valid_change(action: Action, before: BranchSnapshot, after: BranchSnapshot, archived_revision: int | None) -> bool:
    if action == "edited":
        return after == before.model_copy(update={"draft": after.draft})
    if action == "merged":
        return before.draft != before.base and after == before.model_copy(update={
            "base": before.draft, "base_revision": before.base_revision + 1,
        })
    if action == "rebased":
        moved = after.base_revision != before.base_revision or after.base != before.base
        earliest = min(before.base_revision, archived_revision) if archived_revision is not None else before.base_revision
        return (moved and after.base_revision >= earliest
                and after.draft == (after.base if before.draft == before.base else before.draft))
    return False


def _validate_history(
    branch: BackupBranch, history: dict[int, BackupBranchVersion], earliest_archives: dict[str, int],
) -> None:
    if len(history) != branch.revision:
        raise ValueError("incomplete branch history")
    first = history[1]
    expected = {item.key for item in first.items}
    if len(expected) != branch.item_count or first.action != ("forked" if branch.parent_id else "created"):
        raise ValueError("invalid initial branch revision")
    if first.action == "created" and any(item.base != item.draft for item in first.items):
        raise ValueError("initial draft does not match baseline")
    if first.created_at != branch.created_at or history[branch.revision].created_at != branch.updated_at:
        raise ValueError("branch timestamps do not match history")
    nodes = {item.target_id for item in first.items if item.kind == "plot_node"}
    edge_ids = set()
    for edge in branch.edges:
        if edge.id in edge_ids or edge.source == edge.target or edge.source not in nodes or edge.target not in nodes:
            raise ValueError("invalid branch edge")
        edge_ids.add(edge.id)
    for version in history.values():
        if len(version.items) != branch.item_count or {item.key for item in version.items} != expected:
            raise ValueError("inconsistent branch items")
        targets = {target.key for target in version.targets}
        if len(targets) != len(version.targets) or not targets.issubset(expected):
            raise ValueError("invalid branch revision targets")
        if version.revision == 1:
            if targets != expected:
                raise ValueError("incomplete branch manifest")
            continue
        previous = {item.key: item for item in history[version.revision - 1].items}
        for item in version.items:
            before = previous.get(item.key)
            changed = item.key in targets
            if before is None or changed != (before != item):
                raise ValueError("branch changes do not match revision targets")
            if changed and not _valid_change(version.action, before, item, earliest_archives.get(item.target_id)):
                raise ValueError("invalid branch revision transition")


def validate_branches(package: BackupPackage, record_types: dict[str, str]) -> None:
    branches = {branch.id: branch for branch in package.story_branches}
    histories: dict[str, dict[int, BackupBranchVersion]] = {identifier: {} for identifier in branches}
    revisions = {chapter.id: chapter.revision for chapter in package.chapters}
    earliest_archives: dict[str, int] = {}
    for archive in package.chapter_archives:
        chapter_id = archive.original_chapter_id
        revision = archive.archive["chapter"]["revision"]
        revisions[chapter_id] = max(revision, revisions.get(chapter_id, revision))
        earliest_archives[chapter_id] = min(revision, earliest_archives.get(chapter_id, revision))
    revisions.update({entity.id: entity.revision for entity in package.entities})
    revisions.update({node.id: node.revision for node in package.plot_nodes})
    for node_version in package.plot_node_versions:
        if node_version.source == "delete":
            revisions[node_version.node_id] = max(node_version.revision, revisions.get(node_version.node_id, 0))
    if len({branch.name for branch in branches.values()}) != len(branches):
        raise ValueError("duplicate branch name")
    for version in package.story_branch_versions:
        branch = branches.get(version.branch_id)
        if branch is None or version.novel_id != package.novel.id or version.revision > branch.revision:
            raise ValueError("branch history ownership or revision mismatch")
        history = histories[branch.id]
        if version.revision in history:
            raise ValueError("duplicate branch revision")
        history[version.revision] = version
    ancestry: TopologicalSorter[str] = TopologicalSorter()
    for branch in branches.values():
        if branch.novel_id != package.novel.id or (branch.parent_id is None) != (branch.parent_revision is None):
            raise ValueError("branch ownership or origin mismatch")
        history = histories[branch.id]
        _validate_history(branch, history, earliest_archives)
        if branch.parent_id is not None and branch.parent_revision is not None:
            origin = histories.get(branch.parent_id, {}).get(branch.parent_revision)
            if origin is None or history[1].items != origin.items or branch.edges != branches[branch.parent_id].edges:
                raise ValueError("invalid branch origin snapshot")
            ancestry.add(branch.id, branch.parent_id)
    ancestry.prepare()

    citation_types = {item.target_id: "node" if item.target_type == "plot_node" else item.target_type
                      for item in package.research_citations if item.target_id is not None}
    for identifier, kind in branch_references(package).items():
        actual = record_types.get(identifier, citation_types.get(identifier))
        if actual != _RECORD_TYPES[kind] and (
            actual is not None or not re.fullmatch(rf"archived-branch-{kind}-[0-9a-f]{{32}}", identifier)
        ):
            raise ValueError("invalid branch source type or orphan identity")

    entities = {entity.id: entity for entity in package.entities}
    former_roles = {(version.entity_id, version.revision) for version in package.entity_versions
                    if version.snapshot.kind == "角色"}
    for version in package.story_branch_versions:
        for item in version.items:
            if not item.title.strip() or len(item.title) > _TITLE_LIMITS[item.kind]:
                raise ValueError("invalid branch snapshot title")
            if max(len(item.base), len(item.draft)) > DRAFT_LIMITS[item.kind]:
                raise ValueError("branch snapshot text too long")
            if item.base_revision > revisions.get(item.target_id, item.base_revision):
                raise ValueError("branch baseline exceeds current revision")
            entity = entities.get(item.target_id)
            if entity is not None and entity.kind != "角色" and (item.target_id, item.base_revision) not in former_roles:
                raise ValueError("branch target is not a character")


def restore_branches(
    connection: sqlite3.Connection, package: BackupPackage, novel_id: str, id_map: dict[str, str],
) -> None:
    def encode(entries: list[_BackupEdge] | list[BranchRef] | list[BranchSnapshot]) -> str:
        return json.dumps([entry.model_dump() for entry in entries], ensure_ascii=False, separators=(",", ":"))

    remap_branch_references(package, id_map)
    connection.executemany(
        "INSERT INTO story_branches (id,novel_id,name,parent_id,parent_revision,revision,item_count,edges_json,"
        "created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
        ((id_map[branch.id], novel_id, branch.name, id_map[branch.parent_id] if branch.parent_id else None,
          branch.parent_revision, branch.revision, branch.item_count, encode(branch.edges), branch.created_at,
          branch.updated_at) for branch in package.story_branches),
    )
    connection.executemany(
        "INSERT INTO story_branch_versions (novel_id,branch_id,revision,action,created_at,targets_json,items_json) "
        "VALUES (?,?,?,?,?,?,?)",
        ((novel_id, id_map[version.branch_id], version.revision, version.action, version.created_at,
          encode(version.targets), encode(version.items)) for version in package.story_branch_versions),
    )
