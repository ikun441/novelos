"""Portable author decisions, including rejected suggestions and supersession chains."""
from __future__ import annotations

import json
import re
import sqlite3
import uuid
from collections import defaultdict
from typing import TYPE_CHECKING, Annotated, Callable, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from backend.app.schemas.decisions import DecisionOutcome, DecisionStatus, TargetType
from backend.app.schemas.proposals import ProposalEvidence

if TYPE_CHECKING:
    from backend.app.services.backups import BackupPackage


DECISION_TABLES = ("decision_records", "decision_links")
_Identifier = Annotated[str, StringConstraints(min_length=1, max_length=120, pattern=r"^\S+$")]
_Stamp = Annotated[str, StringConstraints(min_length=1, max_length=64, pattern=r"\S")]
_Description = Annotated[str, StringConstraints(min_length=1, max_length=4000, pattern=r"\S")]
_RECORD_FIELDS = (
    "id,novel_id,title,original_content,suggested_content,reason,author_decision,status,original_status,"
    "origin,supersedes_id,superseded_by_id,proposal_id,revision,created_at,updated_at"
)


class _Portable(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    @field_validator("*")
    @classmethod
    def reject_nulls(cls, value):
        if isinstance(value, str) and "\x00" in value:
            raise ValueError("invalid decision text")
        return value


class _Evidence(ProposalEvidence):
    model_config = ConfigDict(strict=True, extra="forbid")
    source_id: _Identifier

    @field_validator("label", "excerpt")
    @classmethod
    def reject_nulls(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("invalid evidence text")
        return value


class BackupDecision(_Portable):
    id: _Identifier
    novel_id: _Identifier
    title: str = Field(min_length=1, max_length=160, pattern=r"\S")
    original_content: str = Field(max_length=200_000)
    suggested_content: str = Field(max_length=200_000)
    reason: _Description
    author_decision: _Description
    status: DecisionStatus
    original_status: DecisionOutcome
    origin: Literal["author", "proposal"]
    supersedes_id: _Identifier | None
    superseded_by_id: _Identifier | None
    proposal_id: _Identifier | None
    evidence: list[_Evidence] = Field(max_length=100)
    revision: int = Field(ge=1, le=2)
    created_at: _Stamp
    updated_at: _Stamp


class BackupDecisionLink(_Portable):
    novel_id: _Identifier
    decision_id: _Identifier
    target_type: TargetType
    target_id: _Identifier


def read_decisions(
    connection: sqlite3.Connection, novel_id: str, max_bytes: int,
    unique_object: Callable[[list[tuple[str, object]]], dict[str, object]],
) -> dict[str, list[dict]]:
    def rows(query: str) -> list[dict]:
        nonlocal max_bytes
        records = []
        for row in connection.execute(query, (novel_id,)):
            max_bytes -= sum(len(value) for value in row if isinstance(value, str))
            if max_bytes < 0:
                raise HTTPException(413, "备份超过 10 MB 限制。")
            records.append(dict(row))
        return records

    decisions = rows(f"SELECT {_RECORD_FIELDS},evidence_json FROM decision_records WHERE novel_id=? ORDER BY created_at,id")
    for record in decisions:
        try:
            record["evidence"] = json.loads(record.pop("evidence_json"), object_pairs_hook=unique_object)
        except (ValueError, TypeError, RecursionError) as error:
            raise HTTPException(409, "决策证据损坏，无法备份。") from error
    links = rows("SELECT novel_id,decision_id,target_type,target_id FROM decision_links "
                 "WHERE novel_id=? ORDER BY decision_id,target_type,target_id")
    return {"decision_records": decisions, "decision_links": links}


def _check_owners(connection: sqlite3.Connection, novel_id: str, references: dict[str, str]) -> None:
    if not references:
        return
    queries = [
        f"SELECT id,novel_id,'{kind}' FROM {source} WHERE id IN (SELECT value FROM requested)"
        for kind, source in (("chapter", "chapters"), ("entity", "entities"), ("note", "notes"),
                             ("plot_node", "story_plot_nodes"), ("proposal", "proposals"))
    ]
    queries.append("SELECT tasks.id,runs.novel_id,'task' FROM tasks LEFT JOIN runs ON runs.id=tasks.run_id "
                   "WHERE tasks.id IN (SELECT value FROM requested)")
    query = "WITH requested AS (SELECT value FROM json_each(?)) " + " UNION ALL ".join(queries)
    for identifier, owner, kind in connection.execute(query, (json.dumps(list(references)),)):
        if owner != novel_id or kind != references[identifier]:
            raise ValueError("decision source belongs to another book or type")


def _validate_chains(package: BackupPackage, targets: dict[str, set[tuple[str, str]]]) -> None:
    decisions = {record.id: record for record in package.decision_records}
    allowed_targets = {"chapter", "character", "world"} if package.version >= 30 else {"chapter"}
    proposals = set()
    for record in decisions.values():
        if record.novel_id != package.novel.id or not (record.original_content.strip() or record.suggested_content.strip()):
            raise ValueError("invalid decision source")
        if record.origin == "author":
            if record.proposal_id is not None or record.evidence:
                raise ValueError("unexpected author provenance")
        else:
            links = targets.get(record.id, set())
            if (record.supersedes_id is not None or record.proposal_id is None or record.proposal_id in proposals
                    or ("proposal", record.proposal_id) not in links or len(links) > 2
                    or any(kind not in allowed_targets and identifier != record.proposal_id for kind, identifier in links)):
                raise ValueError("invalid proposal provenance")
            for kind, identifier in links:
                if kind in ("character", "world") and (
                    not record.evidence or record.evidence[0].source_type != "entity"
                    or record.evidence[0].source_id != identifier or record.evidence[0].excerpt
                ):
                    raise ValueError("proposal target does not match entity evidence")
            proposals.add(record.proposal_id)
        if record.supersedes_id is not None:
            previous = decisions.get(record.supersedes_id)
            if previous is None or previous.superseded_by_id != record.id:
                raise ValueError("broken decision predecessor")
        if record.superseded_by_id is not None:
            successor = decisions.get(record.superseded_by_id)
            if (successor is None or successor.supersedes_id != record.id
                    or record.status != "superseded" or record.revision != 2):
                raise ValueError("broken decision successor")
        elif record.revision != 1 or (record.status != record.original_status and not (
            record.origin == "proposal" and record.status == "superseded" and record.original_status == "revised"
        )):
            raise ValueError("inconsistent decision outcome")
    visited = 0
    for first in decisions.values():
        if first.supersedes_id is not None:
            continue
        current = first
        visited += 1
        while current.superseded_by_id is not None:
            current = decisions[current.superseded_by_id]
            visited += 1
    if visited != len(decisions):
        raise ValueError("cyclic decision history")


def validate_decisions(
    package: BackupPackage, record_types: dict[str, str], connection: sqlite3.Connection | None,
) -> None:
    references: dict[str, str] = {}
    decision_ids = {record.id for record in package.decision_records}
    targets: dict[str, set[tuple[str, str]]] = defaultdict(set)
    entities = {entity.id: entity.kind for entity in package.entities}
    kept = {
        "chapter": {chapter.id for chapter in package.chapters} | {item.original_chapter_id for item in package.chapter_archives},
        "plot_node": {node.id for node in package.plot_nodes} | {item.node_id for item in package.plot_node_versions},
        "entity": set(entities), "note": {note.id for note in package.notes}, "proposal": set(), "task": set(),
    }

    def track(kind: str, identifier: str) -> None:
        if kind == "world":
            if package.version < 30 or entities.get(identifier) == "角色":
                raise ValueError("invalid world decision target")
            kind = "entity"
        if kind == "character":
            if identifier in entities and entities[identifier] != "角色":
                raise ValueError("decision target is not a character")
            kind = "entity"
        if references.setdefault(identifier, kind) != kind:
            raise ValueError("ambiguous decision target")

    for link in package.decision_links:
        if link.novel_id != package.novel.id or link.decision_id not in decision_ids:
            raise ValueError("decision link owner mismatch")
        target = (link.target_type, link.target_id)
        linked = targets[link.decision_id]
        if target in linked or len(linked) >= 50:
            raise ValueError("duplicate or excessive decision links")
        linked.add(target)
        track(*target)
    _validate_chains(package, targets)
    for record in package.decision_records:
        for evidence in record.evidence:
            track(evidence.source_type, evidence.source_id)
    if connection is not None:
        _check_owners(connection, package.novel.id, references)
    aliases = {}
    for identifier, kind in references.items():
        if identifier in kept[kind]:
            continue
        if identifier in record_types and (connection is None or record_types[identifier] != kind):
            raise ValueError("decision reference collides with another record")
        prefix = f"archived-decision-{kind}-"
        if connection is not None:
            aliases[identifier] = prefix + uuid.uuid4().hex
        elif not re.fullmatch(prefix + r"[0-9a-f]{32}", identifier):
            raise ValueError("unknown decision reference")
    if aliases:
        decision_aliases = {
            record.id: "decision-" + uuid.uuid4().hex
            for record in package.decision_records if record.origin == "proposal"
        }
        for link in package.decision_links:
            link.decision_id = decision_aliases.get(link.decision_id, link.decision_id)
            link.target_id = aliases.get(link.target_id, link.target_id)
        for record in package.decision_records:
            record.id = decision_aliases.get(record.id, record.id)
            if record.supersedes_id is not None:
                record.supersedes_id = decision_aliases.get(record.supersedes_id, record.supersedes_id)
            if record.superseded_by_id is not None:
                record.superseded_by_id = decision_aliases.get(record.superseded_by_id, record.superseded_by_id)
            if record.proposal_id is not None:
                record.proposal_id = aliases[record.proposal_id]
            for evidence in record.evidence:
                evidence.source_id = aliases.get(evidence.source_id, evidence.source_id)


def restore_decisions(connection: sqlite3.Connection, package: BackupPackage, novel_id: str, id_map: dict[str, str]) -> None:
    def mapped(identifier: str | None) -> str | None:
        if identifier is None:
            return None
        if identifier not in id_map:
            id_map[identifier] = identifier.rsplit("-", 1)[0] + "-" + uuid.uuid4().hex
        return id_map[identifier]

    for record in package.decision_records:
        evidence = [item.model_dump() | {"source_id": mapped(item.source_id)} for item in record.evidence]
        connection.execute(
            f"INSERT INTO decision_records ({_RECORD_FIELDS},evidence_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (id_map[record.id], novel_id, record.title, record.original_content, record.suggested_content, record.reason,
             record.author_decision, record.status, record.original_status, record.origin, mapped(record.supersedes_id),
             mapped(record.superseded_by_id), mapped(record.proposal_id), record.revision, record.created_at,
             record.updated_at, json.dumps(evidence, ensure_ascii=False, separators=(",", ":"))),
        )
    connection.executemany(
        "INSERT INTO decision_links (novel_id,decision_id,target_type,target_id) VALUES (?,?,?,?)",
        ((novel_id, id_map[link.decision_id], link.target_type, mapped(link.target_id)) for link in package.decision_links),
    )
