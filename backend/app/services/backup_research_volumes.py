"""Portable volume assignments, research text and anchored quotations."""
import json
import re
from typing import Annotated

from fastapi import HTTPException
from pydantic import Field, field_validator

from backend.app.schemas.research import CitationCreate, ResearchCreate, Revision
from backend.app.schemas.volumes import Identifier, VolumeInput


RESEARCH_VOLUME_TABLES = ("chapter_volumes", "volume_chapters", "research_documents", "research_citations")
Timestamp = Annotated[str, Field(min_length=1, max_length=64)]


class BackupVolume(VolumeInput):
    id: Identifier
    novel_id: Identifier
    chapter_ids: list[Identifier] = Field(max_length=10_000)


class BackupResearchDocument(ResearchCreate):
    id: Identifier
    novel_id: Identifier
    revision: Revision
    created_at: Timestamp
    updated_at: Timestamp

    @field_validator("id")
    @classmethod
    def valid_id(cls, value):
        if not value.strip():
            raise ValueError("empty research document id")
        return value


class BackupResearchCitation(CitationCreate):
    id: Identifier
    novel_id: Identifier
    document_id: Identifier
    revision: Revision = Field(alias="source_revision")
    created_at: Timestamp
    stale: bool

    @field_validator("id", "target_id")
    @classmethod
    def valid_id(cls, value):
        if value is not None and not value.strip():
            raise ValueError("empty research citation id")
        return value


def read_research_volumes(connection, novel_id):
    volumes = {
        row["id"]: dict(row) | {"chapter_ids": []}
        for row in connection.execute(
            "SELECT id,novel_id,title,summary FROM chapter_volumes WHERE novel_id=? ORDER BY position,id",
            (novel_id,),
        )
    }
    for row in connection.execute(
        "SELECT membership.volume_id,membership.chapter_id FROM volume_chapters AS membership "
        "LEFT JOIN chapters AS chapter ON chapter.id=membership.chapter_id AND chapter.novel_id=membership.novel_id "
        "WHERE membership.novel_id=? ORDER BY chapter.position,chapter.id",
        (novel_id,),
    ):
        volume = volumes.get(row["volume_id"])
        if volume is None:
            raise HTTPException(409, "分卷包含不存在或跨作品的关联，无法备份。")
        volume["chapter_ids"].append(row["chapter_id"])

    documents = {}
    for row in connection.execute(
        "SELECT id,novel_id,title,source,category,tags_json,status,format,content,revision,created_at,updated_at "
        "FROM research_documents WHERE novel_id=? ORDER BY created_at,id",
        (novel_id,),
    ):
        document = dict(row)
        try:
            document["tags"] = json.loads(document.pop("tags_json"))
        except (ValueError, TypeError, RecursionError) as error:
            raise HTTPException(409, "研究资料标签损坏，无法备份。") from error
        documents[document["id"]] = document

    citations = []
    for row in connection.execute(
        "SELECT citation.id,citation.novel_id,citation.document_id,citation.source_revision,citation.start,"
        "citation.end,citation.quote,citation.note,citation.target_type,citation.target_id,citation.created_at,"
        "chapter.novel_id AS chapter,entity.novel_id AS entity,node.novel_id AS plot_node "
        "FROM research_citations AS citation "
        "LEFT JOIN chapters AS chapter ON chapter.id=citation.target_id "
        "LEFT JOIN entities AS entity ON entity.id=citation.target_id "
        "LEFT JOIN story_plot_nodes AS node ON node.id=citation.target_id "
        "WHERE citation.novel_id=? ORDER BY citation.document_id,citation.start,citation.created_at,citation.id",
        (novel_id,),
    ):
        item = dict(row)
        owners = {kind: item.pop(kind) for kind in ("chapter", "entity", "plot_node")}
        citation_document = documents.get(item["document_id"])
        kind = item["target_type"]
        if citation_document is None or any(
            owner is not None and (owner != novel_id or actual != kind) for actual, owner in owners.items()
        ):
            raise HTTPException(409, "研究引文关联损坏或跨作品，无法备份。")
        deleted = kind is not None and owners.get(kind) is None
        item["stale"] = deleted or citation_document["content"][item["start"]:item["end"]] != item["quote"]
        citations.append(item)
    return {
        "volumes": list(volumes.values()), "research_documents": list(documents.values()),
        "research_citations": citations,
    }


def validate_research_volumes(package, record_types, volume_groups):
    novel_id = package.novel.id
    targets = {
        "chapter": {item.id for item in package.chapters},
        "entity": {item.id for item in package.entities},
        "plot_node": {item.id for item in package.plot_nodes},
    }
    titles = set()
    assigned = set()
    for volume in package.volumes:
        if volume.novel_id != novel_id or volume.title in titles:
            raise ValueError("volume ownership or duplicate title")
        titles.add(volume.title)
        for chapter_id in volume.chapter_ids:
            if not chapter_id.strip() or chapter_id not in targets["chapter"] or chapter_id in assigned:
                raise ValueError("invalid chapter membership")
            assigned.add(chapter_id)
    for group in volume_groups:
        volume_id = group["ids"][0]
        if record_types.get(volume_id) != "volume" and (
            volume_id in record_types or not re.fullmatch(r"archived-volume-[0-9a-f]{32}", volume_id)
        ):
            raise ValueError("invalid archived volume target")

    documents = {item.id: item for item in package.research_documents}
    if any(item.novel_id != novel_id for item in documents.values()):
        raise ValueError("research document ownership mismatch")
    for item in package.research_citations:
        document = documents.get(item.document_id)
        if item.novel_id != novel_id or document is None or item.revision >= document.revision:
            raise ValueError("research citation ownership or revision mismatch")
        moved = document.content[item.start:item.end] != item.quote
        if moved and item.revision + 1 == document.revision:
            raise ValueError("new citation does not match its source")
        deleted = item.target_type is not None and item.target_id not in targets[item.target_type]
        target_kind = "node" if item.target_type == "plot_node" else item.target_type
        if deleted and record_types.get(item.target_id) != target_kind:
            if item.target_id in record_types or not re.fullmatch(
                rf"archived-research-{item.target_type}-[0-9a-f]{{32}}", item.target_id,
            ):
                raise ValueError("invalid historical research target")
        if item.stale != (moved or deleted):
            raise ValueError("inconsistent research citation status")


def restore_research_volumes(connection, package, novel_id, id_map):
    connection.executemany(
        "INSERT INTO chapter_volumes (id,novel_id,title,summary,position) VALUES (?,?,?,?,?)",
        ((id_map[item.id], novel_id, item.title, item.summary, position)
         for position, item in enumerate(package.volumes)),
    )
    connection.executemany(
        "INSERT INTO volume_chapters (chapter_id,volume_id,novel_id) VALUES (?,?,?)",
        ((id_map[chapter_id], id_map[item.id], novel_id)
         for item in package.volumes for chapter_id in item.chapter_ids),
    )
    connection.executemany(
        "INSERT INTO research_documents (id,novel_id,title,source,category,tags_json,status,format,content,"
        "revision,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        ((id_map[item.id], novel_id, item.title, item.source, item.category, json.dumps(item.tags, ensure_ascii=False),
          item.status, item.format, item.content, item.revision, item.created_at, item.updated_at)
         for item in package.research_documents),
    )
    connection.executemany(
        "INSERT INTO research_citations (id,novel_id,document_id,source_revision,start,end,quote,note,"
        "target_type,target_id,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        ((id_map[item.id], novel_id, id_map[item.document_id], item.revision, item.start, item.end,
          item.quote, item.note, item.target_type, id_map[item.target_id] if item.target_id is not None else None,
          item.created_at) for item in package.research_citations),
    )
