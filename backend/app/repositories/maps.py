"""World map persistence with atomic revisions, scoped bindings, and audit events."""
import json

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from backend.app.models import Chapter, Entity, Novel, WorldMap, WorldMapVersion
from backend.app.repositories.mutations import affected_rows
from backend.app.repositories.writing import AuditRepository, record_values
from backend.app.schemas.writing import WorldMapCreate, WorldMapDocument, WorldMapUpdate


class WorldMapRepository:
    def __init__(self, session: Session, identifier, now, audit: AuditRepository):
        self.session = session
        self.identifier = identifier
        self.now = now
        self.audit = audit

    def _require_novel(self, novel_id: str) -> None:
        if self.session.get(Novel, novel_id) is None:
            raise HTTPException(404, "作品不存在，或已被删除。")

    def get(self, map_id: str) -> WorldMap:
        record = self.session.get(WorldMap, map_id)
        if record is None:
            raise HTTPException(404, "地图不存在，或已被删除。")
        self._require_novel(record.novel_id)
        return record

    @staticmethod
    def document(record: WorldMap | WorldMapVersion) -> WorldMapDocument:
        try:
            return WorldMapDocument.model_validate_json(record.document_json)
        except ValidationError as error:
            raise HTTPException(422, "已保存的地图文档不符合要求，请检查导入的地图数据。") from error

    def view(self, record: WorldMap) -> dict:
        result = record_values(record)
        result.pop("document_json")
        result["document"] = self.document(record).model_dump(mode="json")
        return result

    def list_for_novel(self, novel_id: str) -> list[dict]:
        self._require_novel(novel_id)
        rows = self.session.execute(select(
            WorldMap.id, WorldMap.novel_id, WorldMap.name, WorldMap.revision,
            WorldMap.created_at, WorldMap.updated_at,
            func.json_array_length(WorldMap.document_json, "$.objects").label("object_count"),
            func.json_array_length(WorldMap.document_json, "$.layers").label("layer_count"),
        ).where(WorldMap.novel_id == novel_id).order_by(WorldMap.updated_at.desc(), WorldMap.id.desc()))
        return [dict(row) for row in rows.mappings()]

    def _validate_bindings(self, novel_id: str, document: WorldMapDocument) -> None:
        for target_type, model in (("entity", Entity), ("chapter", Chapter)):
            target_ids = {
                binding.target_id for item in document.objects for binding in item.bindings
                if binding.target_type == target_type
            }
            ordered_ids = sorted(target_ids)
            for start in range(0, len(ordered_ids), 500):
                batch = ordered_ids[start:start + 500]
                found = set(self.session.scalars(select(model.id).where(
                    model.novel_id == novel_id, model.id.in_(batch),
                )))
                if found != set(batch):
                    raise HTTPException(422, "地图绑定的设定或章节不存在，或不属于当前作品。")

    @staticmethod
    def _encode(document: WorldMapDocument) -> str:
        return json.dumps(document.model_dump(mode="json"), allow_nan=False, separators=(",", ":"))

    def create(self, novel_id: str, payload: WorldMapCreate) -> WorldMap:
        self._require_novel(novel_id)
        stamp = self.now()
        record = WorldMap(
            id=self.identifier("map"), novel_id=novel_id, name=payload.name,
            document_json=self._encode(payload.document), revision=1,
            created_at=stamp, updated_at=stamp,
        )
        self.session.add(record)
        self.session.flush()
        self._validate_bindings(novel_id, payload.document)
        self.audit.record("world_map.created", "world_map", record.id, {
            "novel_id": novel_id, "revision": record.revision,
            "object_count": len(payload.document.objects), "layer_count": len(payload.document.layers),
        })
        return record

    def update(self, map_id: str, payload: WorldMapUpdate) -> WorldMap:
        record = self.get(map_id)
        return self._replace(record, payload, "update")

    def _replace(
        self, record: WorldMap, payload: WorldMapUpdate, source: str,
        restored_from_revision: int | None = None,
    ) -> WorldMap:
        if record.revision != payload.revision:
            raise HTTPException(409, "地图已在其他窗口更新，请重新加载后再保存。")
        map_id = record.id
        changed = self.session.execute(update(WorldMap).where(
            WorldMap.id == map_id, WorldMap.novel_id == record.novel_id,
            WorldMap.revision == payload.revision,
        ).values(
            name=payload.name, document_json=self._encode(payload.document),
            revision=WorldMap.revision + 1, updated_at=self.now(),
        ).execution_options(synchronize_session=False))
        if affected_rows(changed) != 1:
            raise HTTPException(409, "地图已在其他窗口更新，请重新加载后再保存。")
        self._validate_bindings(record.novel_id, payload.document)
        self.session.add(WorldMapVersion(
            id=self.identifier("map-version"), map_id=record.id, novel_id=record.novel_id,
            name=record.name, document_json=record.document_json, revision=record.revision,
            source=source, restored_from_revision=restored_from_revision, created_at=self.now(),
        ))
        self.session.flush()
        self.audit.record("world_map.restored" if source == "restore" else "world_map.updated", "world_map", map_id, {
            "novel_id": record.novel_id, "revision": payload.revision + 1,
            "restored_from_revision": restored_from_revision,
            "object_count": len(payload.document.objects), "layer_count": len(payload.document.layers),
        })
        self.session.refresh(record)
        return record

    def list_versions(self, map_id: str, limit: int = 20, before_revision: int | None = None) -> list[dict]:
        record = self.get(map_id)
        query = select(
            WorldMapVersion.id, WorldMapVersion.map_id, WorldMapVersion.novel_id,
            WorldMapVersion.name, WorldMapVersion.revision, WorldMapVersion.source,
            WorldMapVersion.restored_from_revision, WorldMapVersion.created_at,
            func.json_array_length(WorldMapVersion.document_json, "$.objects").label("object_count"),
            func.json_array_length(WorldMapVersion.document_json, "$.layers").label("layer_count"),
        ).where(
            WorldMapVersion.map_id == map_id, WorldMapVersion.novel_id == record.novel_id,
            WorldMapVersion.revision < record.revision,
        )
        if before_revision is not None:
            query = query.where(WorldMapVersion.revision < before_revision)
        rows = self.session.execute(query.order_by(WorldMapVersion.revision.desc()).limit(limit))
        return [dict(row) for row in rows.mappings()]

    def get_version(self, map_id: str, version_id: str) -> WorldMapVersion:
        record = self.get(map_id)
        version = self.session.scalar(select(WorldMapVersion).where(
            WorldMapVersion.id == version_id, WorldMapVersion.map_id == map_id,
            WorldMapVersion.novel_id == record.novel_id, WorldMapVersion.revision < record.revision,
        ))
        if version is None:
            raise HTTPException(404, "地图历史版本不存在，或不属于当前地图。")
        return version

    def version_view(self, version: WorldMapVersion) -> dict:
        result = record_values(version)
        result.pop("document_json")
        document = self.document(version)
        result.update(
            document=document.model_dump(mode="json"),
            object_count=len(document.objects), layer_count=len(document.layers),
        )
        return result

    def restore(self, map_id: str, version_id: str, revision: int) -> WorldMap:
        version = self.get_version(map_id, version_id)
        record = self.get(map_id)
        payload = WorldMapUpdate(name=version.name, document=self.document(version), revision=revision)
        return self._replace(record, payload, "restore", version.revision)

    def delete(self, map_id: str, revision: int) -> None:
        record = self.get(map_id)
        changed = self.session.execute(delete(WorldMap).where(
            WorldMap.id == map_id, WorldMap.novel_id == record.novel_id, WorldMap.revision == revision,
        ).execution_options(synchronize_session=False))
        if affected_rows(changed) != 1:
            raise HTTPException(409, "地图已在其他窗口更新，请重新加载后再删除。")
        self.audit.record("world_map.deleted", "world_map", map_id, {
            "novel_id": record.novel_id, "revision": revision,
        })

    def delete_for_novel(self, novel_id: str) -> None:
        records = list(self.session.scalars(select(WorldMap).where(WorldMap.novel_id == novel_id)))
        for record in records:
            self.delete(record.id, record.revision)
