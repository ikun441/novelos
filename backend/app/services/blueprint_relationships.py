import hmac
import json
import re
from collections import Counter
from secrets import token_bytes

from sqlalchemy import case, func, select

from backend.app.core.unit_of_work import UnitOfWork
from backend.app.models import CharacterDomainVersion, CharacterRelationship, Entity
from backend.app.schemas.blueprints import BlueprintAdoptionItem, BlueprintAdoptionPreview
from backend.app.schemas.writing import CharacterRelationshipCreate
from backend.app.services.blueprint_entries import RELATIONSHIP_KIND

RELATIONSHIP_KEY = re.compile(r"rel-[0-9a-f]{64}")
_PREVIEW_SECRET = token_bytes(32)
Endpoint = tuple[str, int]
RelationshipIdentity = tuple[str, str, str]


def _identity(kind: str, left: str, right: str) -> RelationshipIdentity:
    return kind.strip().casefold(), min(left, right), max(left, right)


def _published_identity(item: BlueprintAdoptionItem) -> RelationshipIdentity:
    return _identity(item.name, item.fields["人物甲"].casefold(), item.fields["人物乙"].casefold())


def _preview_key(
    preview: BlueprintAdoptionPreview, item: BlueprintAdoptionItem,
    left: Endpoint | None, right: Endpoint | None, creations: int,
) -> str:
    binding = json.dumps([
        preview.novel_id, preview.blueprint_id, preview.revision, preview.published_revision,
        item.key, item.name, item.fields, left, right, creations, item.blocked is not None,
    ], sort_keys=True).encode()
    return "rel-" + hmac.digest(_PREVIEW_SECRET, binding, "sha256").hex()


def _characters(work: UnitOfWork, novel_id: str, names: set[str]) -> dict[str, Endpoint | None]:
    matches: dict[str, Endpoint | None] = {}
    rows = work.session.execute(select(Entity.name, Entity.id, Entity.revision).where(
        Entity.novel_id == novel_id, Entity.kind == "角色",
    ))
    for name, identifier, revision in rows:
        normalized = name.strip().casefold()
        if normalized in names:
            matches[normalized] = None if normalized in matches else (identifier, revision)
    return matches


def _active_relationships(work: UnitOfWork, novel_id: str, character_ids: set[str]) -> set[RelationshipIdentity]:
    relation = CharacterRelationship
    rows = work.session.execute(select(
        relation.relation_type, relation.left_character_id, relation.right_character_id,
    ).where(
        relation.novel_id == novel_id, relation.status == "active",
        relation.left_character_id.in_(character_ids), relation.right_character_id.in_(character_ids),
    ))
    return {_identity(kind, left, right) for kind, left, right in rows}


def _creation_counts(work: UnitOfWork, character_ids: set[str]) -> Counter[RelationshipIdentity]:
    version = CharacterDomainVersion
    snapshot = case((func.json_valid(version.snapshot_json), version.snapshot_json), else_="{}")
    right = func.json_extract(snapshot, "$.right_character_id")
    kind = func.json_extract(snapshot, "$.relation_type")
    rows = work.session.execute(select(version.character_id, right, kind).where(
        version.record_type == "relationship", version.revision == 1,
        version.character_id.in_(character_ids), right.in_(character_ids),
        version.character_id == func.json_extract(snapshot, "$.left_character_id"),
    ))
    return Counter(_identity(name, left_id, right_id) for left_id, right_id, name in rows if isinstance(name, str))


def _record(item: BlueprintAdoptionItem, left_id: str, right_id: str) -> CharacterRelationshipCreate:
    fields = item.fields
    return CharacterRelationshipCreate(
        left_character_id=left_id, right_character_id=right_id, relation_type=item.name,
        left_perception=fields.get("甲方认知", ""), right_perception=fields.get("乙方认知", ""),
        strength=int(fields["关系强度"]), is_public=fields["是否公开"] == "是",
        start_story_time=fields.get("开始时间", ""), change_reason=fields.get("变化原因", ""), status="active",
    )


def plan_relationships(work: UnitOfWork, preview: BlueprintAdoptionPreview) -> dict[str, CharacterRelationshipCreate]:
    items = [item for item in preview.items if item.kind == RELATIONSHIP_KIND]
    if not items:
        return {}
    counts = Counter(_published_identity(item) for item in items)
    names = {name for _, first, second in counts for name in (first, second)}
    candidates = _characters(work, preview.novel_id, names)
    character_ids = {match[0] for match in candidates.values() if match is not None}
    active = _active_relationships(work, preview.novel_id, character_ids) if len(character_ids) >= 2 else set()
    creations = _creation_counts(work, character_ids) if len(character_ids) >= 2 else Counter()
    records = {}
    for item in items:
        endpoints = {label: item.fields[label].casefold() for label in ("人物甲", "人物乙")}
        left, right = candidates.get(endpoints["人物甲"]), candidates.get(endpoints["人物乙"])
        prior = 0
        if left is None or right is None:
            reasons = []
            for label, name in endpoints.items():
                if name not in candidates:
                    reasons.append(f"本书缺少{label}，请先建档")
                elif candidates[name] is None:
                    reasons.append(f"本书{label}有同名角色，请先区分重名人物")
            item.blocked = "；".join(reasons) + "，再刷新预览。"
        else:
            identity = _identity(item.name, left[0], right[0])
            prior = creations[identity]
            if identity in active:
                item.blocked = "本书中这两位人物已有同类型的当前关系。"
            elif counts[_published_identity(item)] > 1:
                item.blocked = "正式蓝图中这两位人物的同类型关系重复，请去重后重新发布。"
        item.key = _preview_key(preview, item, left, right, prior)
        if left and right and not item.blocked:
            try:
                records[item.key] = _record(item, left[0], right[0])
            except ValueError:
                item.blocked = "人物关系不符合建档要求，请检查双方档案与关系字段。"
    return records
