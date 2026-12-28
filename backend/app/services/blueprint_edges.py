import hmac
import json
import re
from collections import Counter
from secrets import token_bytes

from sqlalchemy import case, func, select, tuple_

from backend.app.core.unit_of_work import UnitOfWork
from backend.app.models import StoryPlotEdge, StoryPlotEdgeVersion, StoryPlotNode
from backend.app.schemas.blueprints import BlueprintAdoptionItem, BlueprintAdoptionPreview
from backend.app.schemas.plot import PlotEdgeCreate
from backend.app.services.blueprint_entries import EDGE_KIND

EDGE_KEY = re.compile(r"edge-[0-9a-f]{64}")
_PREVIEW_SECRET = token_bytes(32)
Endpoint = tuple[str, int]
EdgeIdentity = tuple[str, str, str]


def _published_identity(item: BlueprintAdoptionItem) -> EdgeIdentity:
    return item.fields["起点"].casefold(), item.fields["终点"].casefold(), item.name


def _preview_key(
    preview: BlueprintAdoptionPreview, item: BlueprintAdoptionItem,
    source: Endpoint | None, target: Endpoint | None, versions: int,
) -> str:
    binding = json.dumps([
        preview.novel_id, preview.blueprint_id, preview.revision, preview.published_revision,
        item.key, item.name, item.fields, source, target, versions, item.blocked is not None,
    ], sort_keys=True).encode()
    return "edge-" + hmac.digest(_PREVIEW_SECRET, binding, "sha256").hex()


def _nodes(work: UnitOfWork, novel_id: str, titles: set[str]) -> dict[str, Endpoint | None]:
    matches: dict[str, Endpoint | None] = {}
    node = StoryPlotNode
    rows = work.session.execute(select(node.title, node.id, node.revision).where(node.novel_id == novel_id))
    for title, identifier, revision in rows:
        normalized = title.strip().casefold()
        if normalized in titles:
            matches[normalized] = None if normalized in matches else (identifier, revision)
    return matches


def _edge_state(work: UnitOfWork, novel_id: str, identities: set[EdgeIdentity]) -> tuple[
    set[EdgeIdentity], dict[EdgeIdentity, int],
]:
    if not identities:
        return set(), {}
    edge = StoryPlotEdge
    rows = work.session.execute(select(edge.source, edge.target, edge.kind).where(
        edge.novel_id == novel_id, tuple_(edge.source, edge.target, edge.kind).in_(identities),
    ))
    existing = {(source, target, kind) for source, target, kind in rows}
    version = StoryPlotEdgeVersion
    snapshot = case((func.json_valid(version.snapshot_json), version.snapshot_json), else_="{}")
    start = func.json_extract(snapshot, "$.source")
    end = func.json_extract(snapshot, "$.target")
    edge_kind = func.json_extract(snapshot, "$.kind")
    history = work.session.execute(select(start, end, edge_kind, func.count()).where(
        version.novel_id == novel_id, tuple_(start, end, edge_kind).in_(identities),
    ).group_by(start, end, edge_kind))
    return existing, {(source, target, kind): count for source, target, kind, count in history}


def plan_edges(work: UnitOfWork, preview: BlueprintAdoptionPreview) -> dict[str, PlotEdgeCreate]:
    items = [item for item in preview.items if item.kind == EDGE_KIND]
    if not items:
        return {}
    counts = Counter(_published_identity(item) for item in items)
    titles = {title for start, end, _ in counts for title in (start, end)}
    nodes = _nodes(work, preview.novel_id, titles)
    identities = {
        (source[0], target[0], kind) for start, end, kind in counts
        if (source := nodes.get(start)) and (target := nodes.get(end))
    }
    existing, versions = _edge_state(work, preview.novel_id, identities)
    records = {}
    for item in items:
        start, end, kind = _published_identity(item)
        source, target = nodes.get(start), nodes.get(end)
        prior = 0
        record = None
        if source is None or target is None:
            reasons = []
            for label, title in (("起点", start), ("终点", end)):
                if title not in nodes:
                    reasons.append(f"本书缺少{label}节点，请先建档")
                elif nodes[title] is None:
                    reasons.append(f"本书{label}有同名节点，请先区分重名节点")
            item.blocked = "；".join(reasons) + "，再刷新预览。"
        else:
            identity = source[0], target[0], kind
            prior = versions.get(identity, 0)
            if identity in existing:
                item.blocked = "本书中已有相同起点、终点和类型的剧情连线。"
            elif counts[start, end, kind] > 1:
                item.blocked = "正式蓝图中相同起点、终点和类型的剧情连线重复，请去重后重新发布。"
            else:
                try:
                    record = PlotEdgeCreate.model_validate({
                        "source": source[0], "target": target[0], "kind": kind,
                        "condition": item.fields.get("条件说明", ""),
                    })
                except ValueError:
                    item.blocked = "剧情连线不符合建档要求，请检查节点和连线字段。"
        item.key = _preview_key(preview, item, source, target, prior)
        if record is not None:
            records[item.key] = record
    return records
