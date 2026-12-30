from collections import Counter

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select

from backend.app.core.unit_of_work import UnitOfWork
from backend.app.models import BookBlueprint, Entity, StoryPlotLine
from backend.app.schemas.blueprints import (
    BlueprintAdoptionItem, BlueprintAdoptionPreview, BlueprintAdoptionRequest,
    BlueprintAdoptionResult, BlueprintCreatedItem, Stage,
)
from backend.app.schemas.foreshadowing import ForeshadowingCreate
from backend.app.schemas.plot import PlotEdgeCreate, PlotLineCreate
from backend.app.schemas.writing import (
    CharacterProfile, CharacterRelationshipCreate, EntityCreate, JungProfile, OceanProfile, WorldMapCreate,
)
from backend.app.services.blueprint_assignments import ASSIGNMENT_KEY, ChapterAssignment, create_assignments, plan_assignments
from backend.app.services.blueprint_chapters import CHAPTER_KEY, ChapterAdoption, create_chapters, plan_chapters
from backend.app.services.blueprint_clue_fields import FORESHADOWING_KIND
from backend.app.services.blueprint_edges import EDGE_KEY, plan_edges
from backend.app.services.blueprint_entries import (
    ALLOWED_KINDS, EDGE_KIND, MAP_KIND, NODE_KIND, RELATIONSHIP_KIND, parse_adoption_entries,
)
from backend.app.services.blueprint_foreshadowing import FORESHADOWING_KEY, plan_foreshadowing
from backend.app.services.blueprint_maps import MAP_KEY, plan_maps
from backend.app.services.blueprint_nodes import NODE_KEY, NodeAdoption, plan_nodes
from backend.app.services.blueprint_relationships import RELATIONSHIP_KEY, plan_relationships
from backend.app.services.blueprint_time_fields import TIMELINE_KINDS
from backend.app.services.blueprint_timelines import TIMELINE_KEY, TimelineAdoption, plan_timelines

AdoptionRecord = (
    EntityCreate | PlotLineCreate | CharacterRelationshipCreate | WorldMapCreate
    | NodeAdoption | PlotEdgeCreate | TimelineAdoption | ForeshadowingCreate | ChapterAdoption | ChapterAssignment
)


class _Publication(BaseModel):
    model_config = ConfigDict(strict=True)
    revision: int = Field(ge=1, le=2**53 - 1)
    modules: dict[Stage, str] = Field(min_length=1)


_PROFILE_FIELDS = {
    "身份": "role", "职业": "occupation", "核心目标": "external_goal", "恐惧": "fear", "人物弧光": "arc",
}


def _identity(item: BlueprintAdoptionItem) -> tuple[str | None, str]:
    return (None if item.stage == "plot" else item.kind, item.name.strip().casefold())


def _existing_names(work: UnitOfWork, novel_id: str, items: list[BlueprintAdoptionItem]) -> set[tuple[str | None, str]]:
    names: set[tuple[str | None, str]] = set()
    kinds = {item.kind for item in items if item.stage != "plot"}
    if kinds:
        records = work.session.execute(select(Entity.kind, Entity.name).where(
            Entity.novel_id == novel_id, Entity.kind.in_(kinds),
        ))
        names.update((kind, name.strip().casefold()) for kind, name in records)
    if any(item.stage == "plot" for item in items):
        lines = work.session.scalars(select(StoryPlotLine.name).where(StoryPlotLine.novel_id == novel_id))
        names.update((None, name.strip().casefold()) for name in lines)
    return names


def _record(item: BlueprintAdoptionItem) -> EntityCreate | PlotLineCreate:
    if not item.content.strip() or any("\x00" in value for value in (item.name, item.content, *item.fields.values())):
        raise ValueError("条目文字无效。")
    if item.stage == "plot":
        return PlotLineCreate.model_validate({"name": item.name, "kind": item.kind, "description": item.content})
    if item.stage == "world":
        if item.kind == MAP_KIND or item.kind not in ALLOWED_KINDS["world"]:
            raise ValueError("不支持的世界观分类。")
        return EntityCreate(name=item.name, kind=item.kind, content=item.content, status="待确认")
    if item.kind != "角色":
        raise ValueError("不支持的人物分类。")
    fields = item.fields
    profile = {field: fields[label] for label, field in _PROFILE_FIELDS.items() if label in fields}
    if "role" in profile:
        profile["identity"] = profile["role"]
    if "external_goal" in profile:
        profile["core_goal"] = profile["external_goal"]
    return EntityCreate(
        name=item.name, kind=item.kind, content=item.content, status="待确认",
        character_profile=CharacterProfile.model_validate(profile),
        jung=JungProfile(notes=fields["荣格八维"]) if "荣格八维" in fields else None,
        ocean=OceanProfile(notes=fields["大五人格"]) if "大五人格" in fields else None,
    )


def _plan(work: UnitOfWork, blueprint: BookBlueprint, expected_revision: int | None = None) -> tuple[
    BlueprintAdoptionPreview, dict[str, AdoptionRecord],
]:
    try:
        published = _Publication.model_validate_json(blueprint.published_json) if blueprint.published_json else None
    except ValidationError:
        raise HTTPException(422, "正式蓝图快照无效，请重新发布。") from None
    revision = published.revision if published else None
    if revision is not None and revision > blueprint.revision:
        raise HTTPException(422, "正式蓝图修订号无效，请重新发布。")
    if expected_revision is not None and expected_revision != revision:
        raise HTTPException(409, "正式蓝图已变化或尚未发布，请重新预览。")
    preview = BlueprintAdoptionPreview(
        novel_id=blueprint.novel_id, blueprint_id=blueprint.id, revision=blueprint.revision,
        published_revision=revision, items=[], warnings=[],
    )
    records: dict[str, AdoptionRecord] = {}
    if published is None:
        return preview, records

    entries, preview.warnings, maps = parse_adoption_entries({stage: body for stage, body in published.modules.items()})
    try:
        preview.items = [BlueprintAdoptionItem.model_validate(entry) for entry in entries]
    except ValidationError:
        raise HTTPException(422, "无法识别正式蓝图条目，请重新发布。") from None
    if len({item.key for item in preview.items}) != len(preview.items) or any(
        item.stage not in published.modules for item in preview.items
    ):
        raise HTTPException(422, "正式蓝图条目标识或来源无效，请重新发布。")
    records.update(plan_relationships(work, preview))
    records.update(plan_maps(work, preview, maps))
    records.update(plan_nodes(work, preview))
    records.update(plan_edges(work, preview))
    records.update(plan_timelines(work, preview))
    records.update(plan_foreshadowing(work, preview))
    records.update(plan_chapters(work, preview))
    records.update(plan_assignments(work, preview))
    special = {RELATIONSHIP_KIND, MAP_KIND, NODE_KIND, EDGE_KIND, FORESHADOWING_KIND, *TIMELINE_KINDS}
    ordinary = [item for item in preview.items if item.stage != "chapters" and item.kind not in special]
    existing = _existing_names(work, blueprint.novel_id, ordinary)
    counts = Counter(_identity(item) for item in ordinary)
    for item in ordinary:
        if item.blocked is not None:
            continue
        identity = _identity(item)
        if identity in existing:
            item.blocked = "作品中已有同名剧情线。" if item.stage == "plot" else "作品中已有同类同名档案。"
        elif counts[identity] > 1:
            item.blocked = "正式蓝图中有同类同名条目，请区分名称后重新发布。"
        else:
            try:
                records[item.key] = _record(item)
            except ValueError:
                item.blocked = "条目不符合建档要求，请检查分类、正文和字段长度。"
    return preview, records


def preview_adoption(work: UnitOfWork, blueprint: BookBlueprint) -> BlueprintAdoptionPreview:
    preview, _ = _plan(work, blueprint)
    return preview


def adopt_entries(work: UnitOfWork, blueprint: BookBlueprint, payload: BlueprintAdoptionRequest) -> BlueprintAdoptionResult:
    preview, records = _plan(work, blueprint, payload.published_revision)
    items = {item.key: item for item in preview.items}
    unknown = set(payload.keys).difference(items)
    if any(RELATIONSHIP_KEY.fullmatch(key) for key in unknown):
        raise HTTPException(409, "人物关系预览已过期，请刷新后重新勾选。")
    if any(MAP_KEY.fullmatch(key) for key in unknown):
        raise HTTPException(409, "地图预览已过期，请刷新后重新勾选。")
    if any(NODE_KEY.fullmatch(key) for key in unknown):
        raise HTTPException(409, "剧情节点预览已过期，请刷新后核对剧情线并重新勾选。")
    if any(EDGE_KEY.fullmatch(key) for key in unknown):
        raise HTTPException(409, "剧情连线预览已过期，请刷新后重新勾选。")
    if any(TIMELINE_KEY.fullmatch(key) for key in unknown):
        raise HTTPException(409, "故事事件或时间线预览已过期，请刷新后重新勾选。")
    if any(FORESHADOWING_KEY.fullmatch(key) for key in unknown):
        raise HTTPException(409, "伏笔预览已过期，请刷新后重新勾选。")
    if any(CHAPTER_KEY.fullmatch(key) for key in unknown):
        raise HTTPException(409, "卷章预览已过期，请刷新后核对目录和所属卷并重新勾选。")
    if any(ASSIGNMENT_KEY.fullmatch(key) for key in unknown):
        raise HTTPException(409, "章节分配已变化，请重新核对章节、人物、剧情节点及事件。")
    if unknown:
        raise HTTPException(422, "勾选项不属于本次发布的蓝图，请重新预览。")
    if any(key not in records for key in payload.keys):
        raise HTTPException(409, "勾选项存在重名或无法建档的条目，请重新预览。")

    assignments = [record for key, record in records.items() if isinstance(record, ChapterAssignment) and key in payload.keys]
    if bool(assignments) != payload.confirm_assignments:
        raise HTTPException(422, "请仅在选中章节分配时，明确确认追加关联和计划出场。")
    create_assignments(work, blueprint.novel_id, assignments)
    chapter_ids = create_chapters(work, blueprint.novel_id, {
        key: record for key, record in records.items() if isinstance(record, ChapterAdoption) and key in payload.keys
    })
    created = []
    positions = work.plot.new_node_positions(blueprint.novel_id)
    for key in payload.keys:
        record = records[key]
        if isinstance(record, ChapterAssignment):
            identifier = record.chapter.identifier
        elif isinstance(record, ChapterAdoption):
            identifier = chapter_ids[key]
        elif isinstance(record, CharacterRelationshipCreate):
            identifier = work.characters.create_relationship(blueprint.novel_id, record.model_dump())["id"]
        elif isinstance(record, WorldMapCreate):
            identifier = work.maps.create(blueprint.novel_id, record).id
        elif isinstance(record, NodeAdoption):
            record.payload.position = next(positions)
            identifier = work.plot.create_node(blueprint.novel_id, record.payload, plot_line_ids=record.plot_line_ids)["id"]
        elif isinstance(record, PlotEdgeCreate):
            identifier = work.plot.create_edge(blueprint.novel_id, record)["id"]
        elif isinstance(record, TimelineAdoption):
            identifier = record.create(work, blueprint.novel_id)
        elif isinstance(record, ForeshadowingCreate):
            identifier = work.foreshadowing.create(blueprint.novel_id, record)["id"]
        elif isinstance(record, PlotLineCreate):
            identifier = work.plot.create_plot_line(blueprint.novel_id, record)["id"]
        else:
            identifier = work.entities.create(blueprint.novel_id, record).id
        item = items[key]
        created.append(BlueprintCreatedItem(key=key, id=identifier, kind=item.kind, name=item.name))
    work.audit.record("blueprint.adopted", "book_blueprint", blueprint.id, {
        "novel_id": blueprint.novel_id, "revision": blueprint.revision,
        "published_revision": payload.published_revision, "count": len(created),
    })
    return BlueprintAdoptionResult(
        novel_id=blueprint.novel_id, blueprint_id=blueprint.id, revision=blueprint.revision,
        published_revision=payload.published_revision, created=created,
    )
