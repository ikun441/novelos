"""Portable book blueprints without local agent bindings or execution state."""
import json
import sqlite3
from typing import Annotated, Any, Literal, Self

from fastapi import HTTPException
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from backend.app.schemas.blueprints import MODULE_LIMIT, STAGES, Stage


_MAX_BYTES = 10 * 1024 * 1024
_COLUMNS = "id,novel_id,revision,name,idea,synopsis,world,characters,requirements,created_at,updated_at"


def _text(value: str) -> str:
    if "\x00" in value:
        raise ValueError("invalid blueprint text")
    value.encode("utf-8")
    return value


_Text = Annotated[str, AfterValidator(_text)]
_Identifier = Annotated[_Text, Field(min_length=1, max_length=120, pattern=r"^\S+$")]
_Timestamp = Annotated[_Text, Field(min_length=1, max_length=64, pattern=r"\S")]
_Revision = Annotated[int, Field(ge=1, le=2**53 - 1)]
_Input = Annotated[_Text, Field(max_length=3000)]
_PublishedText = Annotated[_Text, Field(min_length=1, max_length=MODULE_LIMIT, pattern=r"\S")]


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate blueprint JSON key")
    return result


def _decode(raw: str | bytes | bytearray) -> dict[str, object]:
    try:
        data = json.loads(raw, object_pairs_hook=_unique_object)
    except RecursionError as error:
        raise ValueError("blueprint JSON is too deeply nested") from error
    if not isinstance(data, dict):
        raise ValueError("expected blueprint JSON object")
    return data


class _Portable(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", revalidate_instances="always")


class _Module(_Portable):
    content: _Text = Field(max_length=MODULE_LIMIT)
    decision: Literal["pending", "accepted", "rejected"]
    stale: bool

    @model_validator(mode="after")
    def validate_state(self) -> Self:
        if not self.content.strip() and (self.content or self.decision != "pending" or self.stale):
            raise ValueError("invalid empty blueprint module")
        if self.stale and self.decision != "pending":
            raise ValueError("stale blueprint module must be pending")
        return self


class _Publication(_Portable):
    revision: _Revision
    created_at: _Timestamp
    modules: dict[Stage, _PublishedText] = Field(min_length=1, max_length=len(STAGES))


class BackupBlueprint(_Portable):
    id: _Identifier
    novel_id: _Identifier
    revision: _Revision
    name: _Text = Field(min_length=1, max_length=100, pattern=r"\S")
    idea: _Input = Field(min_length=1, pattern=r"\S")
    synopsis: _Input
    world: _Input
    characters: _Input
    requirements: _Input
    modules: dict[Stage, _Module] = Field(min_length=len(STAGES), max_length=len(STAGES))
    published: _Publication | None
    created_at: _Timestamp
    updated_at: _Timestamp

    @classmethod
    def model_validate_json(cls, json_data: str | bytes | bytearray, **kwargs: Any) -> Self:
        return cls.model_validate(_decode(json_data), **kwargs)

    @model_validator(mode="after")
    def validate_snapshot(self) -> Self:
        if self.id == self.novel_id:
            raise ValueError("blueprint id collides with novel id")
        if self.modules["concept"].stale:
            raise ValueError("first blueprint stage cannot be stale")
        if self.published is not None:
            if self.published.revision > self.revision:
                raise ValueError("blueprint publication exceeds current revision")
            if self.published.revision == self.revision:
                if self.published.created_at != self.updated_at:
                    raise ValueError("current blueprint publication timestamp mismatch")
                for stage, content in self.published.modules.items():
                    draft = self.modules[stage]
                    if draft.decision != "accepted" or draft.content != content:
                        raise ValueError("current blueprint publication does not match accepted draft")
        return self


def read_blueprints(connection: sqlite3.Connection, novel_id: str) -> list[dict]:
    rows = connection.execute(
        f"SELECT {_COLUMNS},modules_json,published_json FROM book_blueprints WHERE novel_id=? ORDER BY created_at,id",
        (novel_id,),
    )
    result = []
    remaining = _MAX_BYTES
    for row in rows:
        record = dict(row)
        try:
            for field in ("modules", "published"):
                raw = record.pop(field + "_json")
                if field == "published" and raw is None:
                    record[field] = None
                    continue
                if not isinstance(raw, str):
                    raise ValueError("invalid blueprint JSON column")
                if len(raw) > _MAX_BYTES:
                    raise HTTPException(413, "备份超过 10 MB 限制。")
                record[field] = _decode(raw)
            blueprint = BackupBlueprint.model_validate(record)
            remaining -= len(blueprint.model_dump_json().encode("utf-8"))
        except (ValueError, TypeError) as error:
            raise HTTPException(409, "整书蓝图数据或正式快照损坏，无法备份。") from error
        if remaining < 0:
            raise HTTPException(413, "备份超过 10 MB 限制。")
        result.append(blueprint.model_dump())
    return result


def validate_blueprints(blueprints: list[BackupBlueprint], novel_id: str) -> None:
    seen: set[str] = set()
    for blueprint in blueprints:
        item = BackupBlueprint.model_validate(blueprint)
        if item.novel_id != novel_id or item.id in seen:
            raise ValueError("blueprint ownership mismatch or duplicate id")
        seen.add(item.id)


def restore_blueprints(
    connection: sqlite3.Connection, blueprints: list[BackupBlueprint], novel_id: str, id_map: dict[str, str],
) -> None:
    if not blueprints:
        return
    source_id = blueprints[0].novel_id
    validate_blueprints(blueprints, source_id)
    if id_map.get(source_id, novel_id) != novel_id:
        raise ValueError("blueprint destination mismatch")
    unassigned = json.dumps(dict.fromkeys(STAGES, ""), separators=(",", ":"))
    for item in blueprints:
        connection.execute(
            f"INSERT INTO book_blueprints ({_COLUMNS},profiles_json,modules_json,published_json) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (id_map[item.id], novel_id, item.revision, item.name, item.idea, item.synopsis, item.world,
             item.characters, item.requirements, item.created_at, item.updated_at, unassigned,
             json.dumps(item.model_dump()["modules"], ensure_ascii=False, separators=(",", ":")),
             item.published.model_dump_json() if item.published is not None else None),
        )
