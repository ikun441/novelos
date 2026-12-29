"""Collect only explicitly selected plot lines and ordered story events for a run."""
from collections import defaultdict
from collections.abc import Iterable
from typing import Any

from fastapi import HTTPException
from pydantic import BaseModel, ValidationError
from sqlalchemy import RowMapping, func, select
from sqlalchemy.orm import Session

from backend.app.models import StoryEvent, StoryPlotEdge, StoryPlotLine, StoryPlotNode, StoryPlotNodePlotLine
from backend.app.schemas.plot import PlotEdgeUpdate, PlotLineUpdate, PlotNodeUpdate
from backend.app.schemas.story_context import StoryContextSelection, StoryTimeRange, StoryTimeValue
from backend.app.schemas.timelines import StoryEventUpdate
from backend.app.services.agent_capabilities import STORY_CONTEXT_TYPES, profile_capabilities, story_capabilities
from backend.app.services.agent_configuration import configuration_digest


class _EventContent(StoryEventUpdate):
    world_time_order: StoryTimeValue | None = None
    narrative_order: StoryTimeValue | None = None


_Record = dict[str, Any]
_SOURCES: dict[str, tuple[str, type[BaseModel]]] = {
    "plot_line": ("剧情线", PlotLineUpdate),
    "plot_node": ("剧情节点", PlotNodeUpdate),
    "plot_edge": ("剧情连线", PlotEdgeUpdate),
    "story_event": ("故事事件", _EventContent),
}


def _required_access(selection: dict) -> dict[str, str]:
    required = {}
    if selection.get("plot_line_ids"):
        required["read_plotlines"] = "剧情线概览"
        if selection["include_plot_graph"]:
            required["read_story_graph"] = "剧情节点与连线"
    if selection.get("time_range") is not None:
        required["read_timeline"] = "时间段事件"
    return required


def freeze_story_access(preview: dict, snapshots: Iterable[dict], provider_ids: set[str] | frozenset[str],
                        workspace_key: bool, expected: dict[str, int] | None) -> dict[str, int]:
    required = _required_access(preview["selection"])
    recipients = {}
    covered: set[str] = set()
    for profile in snapshots:
        provider = profile["provider"]
        has_model = provider["id"] in provider_ids if provider else workspace_key
        access = story_capabilities(profile_capabilities(profile)).intersection(required)
        profile["story_recipient"] = has_model and bool(access)
        if profile["story_recipient"]:
            recipients[profile["id"]] = profile["revision"]
            covered.update(access)
    missing = [label for grant, label in required.items() if grant not in covered]
    if missing:
        raise HTTPException(403, f"未发送剧情资料：没有同时配置可用模型密钥且获准读取{'、'.join(missing)}的参与档案。")
    if expected is not None and expected != recipients:
        raise HTTPException(409, "剧情资料接收档案或版本已变化，请刷新并核对接收范围。")
    return recipients


def check_story_access(run: dict) -> None:
    preview = run.get("context") or {}
    selection = preview.get("selection") or {}
    sources = run["_context_payload"]
    story = [item for item in sources if item.get("type") in STORY_CONTEXT_TYPES]
    recipients = run.get("_story_recipients")
    required = _required_access(selection)
    if not required and not story and "story_snapshot" not in preview and recipients is None:
        return
    if (not required or not story or run["mode"] != "model" or run["is_proposal_review"]
            or type(selection.get("include_plot_graph")) is not bool
            or not isinstance(recipients, dict) or not recipients
            or any(type(revision) is not int or revision < 1 for revision in recipients.values())
            or preview.get("story_snapshot") != configuration_digest([run["novel_id"], selection, sources])):
        raise ValueError("剧情资料快照不完整。")
    lines = [item["id"] for item in story if item["type"] == "plot_line"]
    has_events = any(item["type"] == "story_event" for item in story)
    if (lines != selection["plot_line_ids"] or has_events != (selection["time_range"] is not None)
            or (selection["include_plot_graph"] and not lines)
            or (not selection["include_plot_graph"] and any(item["type"] in ("plot_node", "plot_edge") for item in story))):
        raise ValueError("剧情资料与选择范围不一致。")
    covered: set[str] = set()
    actual = {}
    for task in run["tasks"]:
        profile = task.get("_agent_profile_config")
        if profile is None:
            continue
        if profile.get("story_recipient") is not (profile["id"] in recipients):
            raise ValueError("剧情接收范围未冻结。")
        if profile["story_recipient"]:
            access = story_capabilities(profile_capabilities(profile)).intersection(required)
            if not access or type(profile["revision"]) is not int:
                raise ValueError("剧情接收范围已变化。")
            actual[profile["id"]] = profile["revision"]
            covered.update(access)
    if actual != recipients or set(required) != covered:
        raise ValueError("剧情资料缺少有效的接收档案。")


def _bounds(low: int | None, high: int | None) -> dict[str, int] | None:
    if low is None or high is None:
        return None
    return {"min": low, "max": high}


def story_options(session: Session, novel_id: str) -> _Record:
    line = StoryPlotLine
    lines = session.execute(select(line.id, line.name, line.kind, line.revision).where(
        line.novel_id == novel_id,
    ).order_by(line.position, line.name, line.id)).mappings()
    world_min, world_max, narrative_min, narrative_max = session.execute(select(
        func.min(StoryEvent.world_time_order), func.max(StoryEvent.world_time_order),
        func.min(StoryEvent.narrative_order), func.max(StoryEvent.narrative_order),
    ).where(StoryEvent.novel_id == novel_id)).one()
    return {
        "plot_lines": [dict(row) for row in lines],
        "ranges": {"world": _bounds(world_min, world_max), "narrative": _bounds(narrative_min, narrative_max)},
    }


def _candidate(kind: str, title: str, row: RowMapping, **extra: Any) -> _Record:
    label, schema = _SOURCES[kind]
    fields = dict(row)
    identifier = fields.pop("id")
    try:
        content = schema.model_validate(fields, strict=True).model_dump(exclude_unset=True)
    except ValidationError:
        raise HTTPException(409, f"{label}资料无效，请检查后重试。") from None
    return {
        "type": kind, "id": identifier, "title": title,
        "source": f"{label} · {title} · r{content['revision']}",
        "content": {"id": identifier, **content, **extra}, "selected": True,
    }


def _plot_candidates(session: Session, novel_id: str, line_ids: list[str], include_graph: bool) -> list[_Record]:
    line, link, node, edge = StoryPlotLine, StoryPlotNodePlotLine, StoryPlotNode, StoryPlotEdge
    rows = session.execute(select(line.id, line.name, line.kind, line.description, line.revision).where(
        line.novel_id == novel_id, line.id.in_(line_ids),
    )).mappings()
    lines = {row["id"]: row for row in rows}
    if len(lines) != len(line_ids):
        raise HTTPException(422, "所选剧情线不存在或不属于当前作品。")
    candidates = [_candidate("plot_line", lines[key]["name"], lines[key]) for key in line_ids]
    if not include_graph:
        return candidates

    members = select(link.node_id, link.plot_line_id).where(
        link.novel_id == novel_id, link.plot_line_id.in_(line_ids),
    )
    memberships: dict[str, list[str]] = defaultdict(list)
    for node_id, line_id in session.execute(members.order_by(link.plot_line_id)):
        memberships[node_id].append(line_id)
    if not memberships:
        return candidates

    nodes = select(node.id, node.title, node.summary, node.kind, node.level, node.status, node.revision).where(
        node.novel_id == novel_id, node.id.in_(members.with_only_columns(link.node_id)),
    )
    titles = {}
    for row in session.execute(nodes.order_by(node.created_at, node.id)).mappings():
        titles[row["id"]] = row["title"]
        candidates.append(_candidate("plot_node", row["title"], row, plot_line_ids=memberships[row["id"]]))

    selected_ids = select(nodes.with_only_columns(node.id).cte().c.id)
    edges = select(edge.id, edge.source, edge.target, edge.kind, edge.revision).where(
        edge.novel_id == novel_id, edge.source.in_(selected_ids), edge.target.in_(selected_ids),
    ).order_by(edge.source, edge.target, edge.id)
    for row in session.execute(edges).mappings():
        if row["source"] in titles and row["target"] in titles:
            title = f"{titles[row['source']]} → {titles[row['target']]}"
            candidates.append(_candidate("plot_edge", title, row))
    return candidates


def _event_candidates(session: Session, novel_id: str, period: StoryTimeRange) -> list[_Record]:
    event = StoryEvent
    order = event.world_time_order if period.axis == "world" else event.narrative_order
    rows = session.execute(select(
        event.id, event.title, event.description, event.world_time, event.narrative_time,
        event.narrative_mode, event.world_time_order, event.narrative_order, event.revision,
    ).where(event.novel_id == novel_id, order.between(period.start, period.end)).order_by(order, event.id)).mappings()
    candidates = [_candidate("story_event", row["title"], row) for row in rows]
    if not candidates:
        raise HTTPException(422, "所选时间段内没有故事事件。")
    return candidates


def story_candidates(session: Session, novel_id: str, selection: StoryContextSelection) -> list[_Record]:
    candidates = []
    if selection.plot_line_ids:
        candidates.extend(_plot_candidates(session, novel_id, selection.plot_line_ids, selection.include_plot_graph))
    if selection.time_range is not None:
        candidates.extend(_event_candidates(session, novel_id, selection.time_range))
    return candidates
