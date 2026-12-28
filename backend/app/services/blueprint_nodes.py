import hmac
import json
import re
from collections import Counter
from dataclasses import dataclass
from secrets import token_bytes

from sqlalchemy import case, func, select

from backend.app.core.unit_of_work import UnitOfWork
from backend.app.models import StoryPlotLine, StoryPlotNode, StoryPlotNodeVersion
from backend.app.schemas.blueprints import BlueprintAdoptionItem, BlueprintAdoptionPreview
from backend.app.schemas.plot import PlotNodeCreate
from backend.app.services.blueprint_entries import NODE_KIND

NODE_KEY = re.compile(r"node-[0-9a-f]{64}")
_PREVIEW_SECRET = token_bytes(32)
LineTarget = tuple[str, int]


@dataclass
class NodeAdoption:
    payload: PlotNodeCreate
    plot_line_ids: list[str]

def _line_targets(work: UnitOfWork, novel_id: str) -> dict[str, LineTarget | None]:
    matches: dict[str, LineTarget | None] = {}
    rows = work.session.execute(select(StoryPlotLine.name, StoryPlotLine.id, StoryPlotLine.revision).where(
        StoryPlotLine.novel_id == novel_id,
    ))
    for name, identifier, revision in rows:
        normalized = name.strip().casefold()
        matches[normalized] = None if normalized in matches else (identifier, revision)
    return matches


def _preview_key(
    preview: BlueprintAdoptionPreview, item: BlueprintAdoptionItem, targets: list[LineTarget | None], prior: int,
) -> str:
    binding = json.dumps([
        preview.novel_id, preview.blueprint_id, preview.revision, preview.published_revision,
        item.key, item.name, item.fields, targets, prior, item.blocked is not None,
    ], sort_keys=True).encode()
    return "node-" + hmac.digest(_PREVIEW_SECRET, binding, "sha256").hex()


def plan_nodes(work: UnitOfWork, preview: BlueprintAdoptionPreview) -> dict[str, NodeAdoption]:
    items = [item for item in preview.items if item.stage == "plot" and item.kind == NODE_KIND]
    if not items:
        return {}
    counts = Counter(item.name.casefold() for item in items)
    existing = {title.strip().casefold() for title in work.session.scalars(select(StoryPlotNode.title).where(
        StoryPlotNode.novel_id == preview.novel_id,
    ))}
    version = StoryPlotNodeVersion
    snapshot = case((func.json_valid(version.snapshot_json), version.snapshot_json), else_="{}")
    titles = work.session.scalars(select(func.json_extract(snapshot, "$.title")).where(
        version.novel_id == preview.novel_id,
    ))
    prior = Counter(title.strip().casefold() for title in titles if isinstance(title, str))
    lines = _line_targets(work, preview.novel_id) if any("剧情线" in item.fields for item in items) else {}
    records = {}
    for item in items:
        title = item.name.casefold()
        fields = item.fields
        names = fields["剧情线"].split("、") if "剧情线" in fields else []
        targets = [lines.get(name.casefold()) for name in names]
        if title in existing:
            item.blocked = "本书中已有同名剧情节点。"
        elif counts[title] > 1:
            item.blocked = "正式蓝图中有同名剧情节点，请区分名称后重新发布。"
        elif None in targets:
            name = names[targets.index(None)]
            if name.casefold() in lines:
                item.blocked = f"本书中有同名剧情线「{name}」，请先区分线名，再刷新预览。"
            else:
                item.blocked = f"本书缺少剧情线「{name}」，请先建档，再刷新预览。"
        item.key = _preview_key(preview, item, targets, prior[title])
        if not item.blocked:
            try:
                payload = PlotNodeCreate.model_validate({
                    "title": item.name, "kind": fields["节点类型"], "level": fields["等级"], "summary": fields["说明"],
                })
                records[item.key] = NodeAdoption(payload, [target[0] for target in targets if target is not None])
            except ValueError:
                item.blocked = "剧情节点不符合建档要求，请检查类型、等级和说明。"
    return records
