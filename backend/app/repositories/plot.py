"""Transactional directed story plot graph persistence."""
import json
from collections.abc import Iterator
from heapq import heappop, heappush
from typing import TypeVar

from fastapi import HTTPException
from pydantic import TypeAdapter
from sqlalchemy import Insert, Update, delete, func, literal, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session, load_only

from backend.app.models import (
    Chapter, Entity, Foreshadowing, ForeshadowingLink, Novel, StoryEvent, StoryEventReference,
    StoryPlotEdge, StoryPlotEdgeVersion, StoryPlotLevels, StoryPlotLine, StoryPlotLineVersion, StoryPlotNode, StoryPlotNodePlotLine, StoryPlotNodeReference, StoryPlotNodeVersion, StoryTimeline, StoryTimelineEvent,
)
from backend.app.repositories.mutations import affected_rows
from backend.app.repositories.foreshadowing import TARGET_MODELS as _LINK_MODELS
from backend.app.repositories.writing import AuditRepository, record_values
from backend.app.schemas.plot import (
    DEFAULT_PLOT_LEVELS, PlotCondition, PlotEdgeCreate, PlotEdgeUpdate, PlotGraphLayout, PlotGraphPositions,
    PlotHistoryRestore, PlotLineHistoryRestore, PlotLevelDefinition, PlotLevelsRecord, PlotLevelsUpdate, PlotLineCreate, PlotLineDeletionIndex, PlotLineSnapshot, PlotLineUpdate,
    PlotNodeCreate, PlotNodeNotes, PlotNodePlotLinesUpdate, PlotNodePosition, PlotNodeReferenceInput, PlotNodeUpdate,
)

from backend.app.schemas.plot_operations import PlotEdgeOperationRequest, PlotEdgeRecover, PlotGraphRevisions, PlotLineOperationRequest, PlotNodeOperationRequest


_NODE_NOTE_FIELDS = set(PlotNodeNotes.model_fields)
_ReferenceTarget = Entity | Chapter | StoryEvent | StoryTimeline | Foreshadowing | StoryPlotNode | StoryPlotLine
_Target = TypeVar("_Target", bound=_ReferenceTarget)
REFERENCE_MODELS: dict[str, type[_ReferenceTarget]] = {
    "entity": Entity,
    "chapter": Chapter,
    "story_event": StoryEvent,
    "timeline": StoryTimeline,
    "foreshadowing": Foreshadowing,
}


def _copy_position(source: PlotNodePosition, positions: list[PlotNodePosition]) -> PlotNodePosition:
    def visible(value: float) -> float:
        return min(88.0, max(12.0, value))

    origin = visible(source.x), visible(source.y)
    occupied = {(round(visible(point.x) * 2), round(visible(point.y) * 2)) for point in positions}
    for step in (22, 11, 5, 2, 1, 0.5):
        distance = int(76 / step)
        offsets = range(-distance, distance + 1)
        candidates = (
            (origin[0] + horizontal * step, origin[1] + vertical * step)
            for horizontal in offsets for vertical in offsets if horizontal or vertical
        )
        available = (
            point for point in candidates if all(12 <= axis <= 88 for axis in point)
            and (round(point[0] * 2), round(point[1] * 2)) not in occupied
        )
        nearest = min(available, key=lambda point: (
            (point[0] - origin[0]) ** 2 + (point[1] - origin[1]) ** 2, -point[0], -point[1],
        ), default=None)
        if nearest:
            return PlotNodePosition(x=nearest[0], y=nearest[1])
    raise HTTPException(409, "剧情图过于密集，请先调整布局。")


def _layered_plot_positions(node_ids: list[str], edges: list[tuple[str, str]]) -> dict[str, PlotNodePosition]:
    outgoing: dict[str, set[str]] = {node_id: set() for node_id in sorted(node_ids)}
    incoming: dict[str, set[str]] = {node_id: set() for node_id in sorted(node_ids)}
    for source, target in edges:
        if source in outgoing and target in incoming:
            outgoing[source].add(target)
            incoming[target].add(source)
    visited: set[str] = set()
    finished: list[str] = []
    for start in outgoing:
        if start in visited:
            continue
        pending = [(start, False)]
        while pending:
            current, expanded = pending.pop()
            if expanded:
                finished.append(current)
            elif current not in visited:
                visited.add(current)
                pending.append((current, True))
                pending.extend((target, False) for target in sorted(outgoing[current], reverse=True) if target not in visited)
    component_by_node: dict[str, int] = {}
    components: list[list[str]] = []
    for start in reversed(finished):
        if start in component_by_node:
            continue
        component_id = len(components)
        members: list[str] = []
        pending_nodes = [start]
        component_by_node[start] = component_id
        while pending_nodes:
            current = pending_nodes.pop()
            members.append(current)
            for source in sorted(incoming[current], reverse=True):
                if source not in component_by_node:
                    component_by_node[source] = component_id
                    pending_nodes.append(source)
        components.append(sorted(members))
    successors: dict[int, set[int]] = {component_id: set() for component_id in range(len(components))}
    indegrees = {component_id: 0 for component_id in successors}
    for source, targets in outgoing.items():
        source_component = component_by_node[source]
        for target in targets:
            target_component = component_by_node[target]
            if source_component != target_component and target_component not in successors[source_component]:
                successors[source_component].add(target_component)
                indegrees[target_component] += 1
    ready: list[tuple[str, int]] = []
    ranks = {component_id: 0 for component_id in successors}
    for component_id, indegree in indegrees.items():
        if not indegree:
            heappush(ready, (components[component_id][0], component_id))
    while ready:
        _, source_component = heappop(ready)
        for target_component in sorted(successors[source_component]):
            ranks[target_component] = max(ranks[target_component], ranks[source_component] + 1)
            indegrees[target_component] -= 1
            if not indegrees[target_component]:
                heappush(ready, (components[target_component][0], target_component))
    layers: dict[int, list[str]] = {}
    for component_id in sorted(successors, key=lambda component_id: components[component_id][0]):
        layers.setdefault(ranks[component_id], []).extend(components[component_id])
    maximum_rank = max(layers, default=0)
    return {
        node_id: PlotNodePosition(
            x=12 + 76 * rank / maximum_rank if maximum_rank else 50,
            y=12 + 76 * index / (len(members) - 1) if len(members) > 1 else 50,
        )
        for rank, members in layers.items()
        for index, node_id in enumerate(members)
    }


class StoryPlotRepository:
    _condition_adapter = TypeAdapter(PlotCondition)

    def __init__(self, session: Session, identifier, now, audit: AuditRepository):
        self.session = session
        self.identifier = identifier
        self.now = now
        self.audit = audit

    def _require_novel(self, novel_id: str) -> None:
        if self.session.get(Novel, novel_id) is None:
            raise HTTPException(404, "作品不存在，或已被删除。")

    def get_plot_levels(self, novel_id: str) -> PlotLevelsRecord:
        row = self.session.execute(select(
            StoryPlotLevels.revision, StoryPlotLevels.levels_json,
        ).select_from(Novel).outerjoin(StoryPlotLevels).where(Novel.id == novel_id)).one_or_none()
        if row is None:
            raise HTTPException(404, "作品不存在，或已被删除。")
        if row.revision is None:
            return PlotLevelsRecord(novel_id=novel_id, revision=0, levels=[
                PlotLevelDefinition(code=code, name=name, style="plain") for code, name in DEFAULT_PLOT_LEVELS.items()
            ])
        try:
            return PlotLevelsRecord(novel_id=novel_id, revision=row.revision, levels=json.loads(row.levels_json))
        except (ValueError, TypeError, RecursionError) as error:
            raise HTTPException(422, "剧情等级配置损坏，无法读取。") from error

    def save_plot_levels(self, novel_id: str, payload: PlotLevelsUpdate) -> PlotLevelsRecord:
        if payload.revision == 2**53 - 1:
            current = self.get_plot_levels(novel_id)
            if current.revision == payload.revision and current.levels == payload.levels:
                return current
            raise HTTPException(409, "等级配置已变化或修订号达到上限，无法保存。")
        levels_json = json.dumps(payload.model_dump(mode="json")["levels"], ensure_ascii=False, separators=(",", ":"))
        revision = payload.revision + 1
        statement: Insert | Update
        if payload.revision == 0:
            statement = insert(StoryPlotLevels).from_select(
                ["novel_id", "revision", "levels_json", "updated_at"],
                select(Novel.id, literal(revision), literal(levels_json), literal(self.now())).where(Novel.id == novel_id),
            ).on_conflict_do_nothing(index_elements=[StoryPlotLevels.novel_id])
        else:
            statement = update(StoryPlotLevels).where(
                StoryPlotLevels.novel_id == novel_id, StoryPlotLevels.revision == payload.revision,
                StoryPlotLevels.levels_json != levels_json,
            ).values(revision=revision, levels_json=levels_json, updated_at=self.now())
        if affected_rows(self.session.execute(statement)) != 1:
            current = self.get_plot_levels(novel_id)
            if current.revision == payload.revision and current.levels == payload.levels:
                return current
            raise HTTPException(409, "剧情等级已在其他窗口变更，请刷新后重试。")
        self.audit.record("story_plot_levels.updated", "story_plot_levels", novel_id, {
            "novel_id": novel_id, "revision": revision,
        })
        return PlotLevelsRecord(novel_id=novel_id, revision=revision, levels=payload.levels)

    def _node_snapshot(self, node: StoryPlotNode) -> dict:
        references = self.session.scalars(select(StoryPlotNodeReference).where(
            StoryPlotNodeReference.node_id == node.id,
            StoryPlotNodeReference.novel_id == node.novel_id,
        ).order_by(StoryPlotNodeReference.target_type, StoryPlotNodeReference.target_id))
        plot_line_ids = self.session.scalars(select(StoryPlotNodePlotLine.plot_line_id).where(
            StoryPlotNodePlotLine.node_id == node.id,
            StoryPlotNodePlotLine.novel_id == node.novel_id,
        ).order_by(StoryPlotNodePlotLine.plot_line_id))
        return {
            "id": node.id, "novel_id": node.novel_id, "title": node.title,
            "summary": node.summary, "kind": node.kind, "level": node.level,
            **{name: getattr(node, name) for name in PlotNodeNotes.model_fields},
            "position": self._decode_position(node).model_dump(mode="json"),
            "status": node.status, "revision": node.revision,
            "created_at": node.created_at, "references": [
                {"target_type": item.target_type, "target_id": item.target_id,
                 "relation": item.relation, "evidence": item.evidence}
                for item in references
            ],
            "plot_line_ids": list(plot_line_ids),
        }

    def _edge_snapshot(self, edge: StoryPlotEdge) -> dict:
        expression = self._decode_condition(edge)
        return {
            "id": edge.id, "novel_id": edge.novel_id, "source": edge.source,
            "target": edge.target, "kind": edge.kind, "condition": edge.condition,
            "condition_expression": expression.model_dump(mode="json") if expression is not None else None,
            "revision": edge.revision, "created_at": edge.created_at,
        }

    def _record_node_version(self, node: StoryPlotNode, source: str) -> StoryPlotNodeVersion:
        version = StoryPlotNodeVersion(
            id=self.identifier("plot-node-version"), node_id=node.id, novel_id=node.novel_id,
            revision=node.revision, snapshot_json=json.dumps(self._node_snapshot(node), ensure_ascii=False, separators=(",", ":")),
            source=source, created_at=self.now(),
        )
        self.session.add(version)
        return version

    def _record_edge_version(self, edge: StoryPlotEdge, source: str) -> StoryPlotEdgeVersion:
        version = StoryPlotEdgeVersion(
            id=self.identifier("plot-edge-version"), edge_id=edge.id, novel_id=edge.novel_id,
            revision=edge.revision, snapshot_json=json.dumps(self._edge_snapshot(edge), ensure_ascii=False, separators=(",", ":")),
            source=source, created_at=self.now(),
        )
        self.session.add(version)
        return version

    @staticmethod
    def _snapshot_json(value: str, message: str) -> dict:
        try:
            snapshot = json.loads(value)
        except (TypeError, ValueError) as error:
            raise HTTPException(422, message) from error
        if not isinstance(snapshot, dict):
            raise HTTPException(422, message)
        return snapshot

    def _node_version_view(self, version: StoryPlotNodeVersion) -> dict:
        snapshot = self._snapshot_json(version.snapshot_json, "剧情节点历史数据损坏，无法读取。")
        return {
            "id": version.id, "node_id": version.node_id, "novel_id": version.novel_id,
            "revision": version.revision, "source": version.source,
            "title": snapshot.get("title", ""), "summary": snapshot.get("summary", ""),
            "kind": snapshot.get("kind", "自定义"), "level": snapshot.get("level", "C"),
            "status": snapshot.get("status", "草稿"), "created_at": version.created_at,
        }

    def _edge_version_view(self, version: StoryPlotEdgeVersion) -> dict:
        snapshot = self._snapshot_json(version.snapshot_json, "剧情连线历史数据损坏，无法读取。")
        return {
            "id": version.id, "edge_id": version.edge_id, "novel_id": version.novel_id,
            "revision": version.revision, "source": version.source,
            "source_node": snapshot.get("source", ""), "target_node": snapshot.get("target", ""),
            "kind": snapshot.get("kind", "普通"), "condition": snapshot.get("condition", ""),
            "created_at": version.created_at,
        }

    def list_node_history(self, node_id: str) -> list[dict]:
        versions = self.session.scalars(select(StoryPlotNodeVersion).where(
            StoryPlotNodeVersion.node_id == node_id,
        ).order_by(StoryPlotNodeVersion.revision.desc(), StoryPlotNodeVersion.created_at.desc(), StoryPlotNodeVersion.id.desc()))
        return [self._node_version_view(version) for version in versions]

    def list_edge_history(self, edge_id: str) -> list[dict]:
        versions = self.session.scalars(select(StoryPlotEdgeVersion).where(
            StoryPlotEdgeVersion.edge_id == edge_id,
        ).order_by(StoryPlotEdgeVersion.revision.desc(), StoryPlotEdgeVersion.created_at.desc(), StoryPlotEdgeVersion.id.desc()))
        return [self._edge_version_view(version) for version in versions]

    def list_deleted_history(self, novel_id: str) -> list[dict]:
        self._require_novel(novel_id)
        node_versions = list(self.session.scalars(select(StoryPlotNodeVersion).where(
            StoryPlotNodeVersion.novel_id == novel_id,
        ).order_by(StoryPlotNodeVersion.revision.desc(), StoryPlotNodeVersion.created_at.desc(), StoryPlotNodeVersion.id.desc())))
        edge_versions = list(self.session.scalars(select(StoryPlotEdgeVersion).where(
            StoryPlotEdgeVersion.novel_id == novel_id,
        ).order_by(StoryPlotEdgeVersion.revision.desc(), StoryPlotEdgeVersion.created_at.desc(), StoryPlotEdgeVersion.id.desc())))
        latest_nodes: dict[str, StoryPlotNodeVersion] = {}
        latest_edges: dict[str, StoryPlotEdgeVersion] = {}
        for version in node_versions:
            latest_nodes.setdefault(version.node_id, version)
        for edge_version in edge_versions:
            latest_edges.setdefault(edge_version.edge_id, edge_version)
        active_node_ids = set(self.session.scalars(select(StoryPlotNode.id).where(StoryPlotNode.novel_id == novel_id)))
        active_edge_ids = set(self.session.scalars(select(StoryPlotEdge.id).where(StoryPlotEdge.novel_id == novel_id)))
        deleted = [
            {**self._node_version_view(version), "kind": "node", "id": version.node_id,
             "novel_id": novel_id, "version_id": version.id}
            for version in latest_nodes.values() if version.source == "delete" and version.node_id not in active_node_ids
        ]
        deleted.extend(
            {**self._edge_version_view(version), "kind": "edge", "id": version.edge_id,
             "novel_id": novel_id, "version_id": version.id}
            for version in latest_edges.values() if version.source == "delete" and version.edge_id not in active_edge_ids
        )
        return sorted(deleted, key=lambda item: (item["created_at"], item["version_id"]), reverse=True)

    def _get_node_version(self, node_id: str, version_id: str) -> StoryPlotNodeVersion:
        version = self.session.scalar(select(StoryPlotNodeVersion).where(
            StoryPlotNodeVersion.id == version_id,
            StoryPlotNodeVersion.node_id == node_id,
        ))
        if version is None:
            raise HTTPException(404, "剧情节点历史记录不存在，或已被删除。")
        self._require_novel(version.novel_id)
        return version

    def _get_edge_version(self, edge_id: str, version_id: str) -> StoryPlotEdgeVersion:
        version = self.session.scalar(select(StoryPlotEdgeVersion).where(
            StoryPlotEdgeVersion.id == version_id,
            StoryPlotEdgeVersion.edge_id == edge_id,
        ))
        if version is None:
            raise HTTPException(404, "剧情连线历史记录不存在，或已被删除。")
        self._require_novel(version.novel_id)
        return version

    def _snapshot_references(self, snapshot: dict) -> list[PlotNodeReferenceInput]:
        try:
            return [PlotNodeReferenceInput.model_validate(item) for item in snapshot.get("references", [])]
        except (TypeError, ValueError) as error:
            raise HTTPException(422, "剧情节点历史关联数据损坏，无法恢复。") from error

    def _replace_plot_lines(self, node: StoryPlotNode, plot_line_ids: list[str]) -> None:
        lines = list(self.session.scalars(select(StoryPlotLine).where(
            StoryPlotLine.novel_id == node.novel_id,
            StoryPlotLine.id.in_(plot_line_ids),
        ).order_by(StoryPlotLine.position, StoryPlotLine.name, StoryPlotLine.id))) if plot_line_ids else []
        if len(lines) != len(plot_line_ids):
            raise HTTPException(409, "关联的剧情线已不存在或不属于当前作品，请检查节点归属。")
        self.session.execute(delete(StoryPlotNodePlotLine).where(
            StoryPlotNodePlotLine.node_id == node.id,
            StoryPlotNodePlotLine.novel_id == node.novel_id,
        ))
        stamp = self.now()
        for plot_line in lines:
            self.session.add(StoryPlotNodePlotLine(
                node_id=node.id, plot_line_id=plot_line.id, novel_id=node.novel_id,
                created_at=stamp,
            ))

    def restore_node(self, node_id: str, version_id: str, payload: PlotHistoryRestore) -> dict:
        version = self._get_node_version(node_id, version_id)
        snapshot = self._snapshot_json(version.snapshot_json, "剧情节点历史数据损坏，无法恢复。")
        try:
            saved_notes = PlotNodeNotes.model_validate(snapshot)
            saved_notes.validate_stored_notes()
            notes = saved_notes.model_dump()
        except ValueError:
            raise HTTPException(422, "剧情节点历史备注数据损坏，无法恢复。") from None
        references = self._snapshot_references(snapshot)
        plot_line_ids = snapshot.get("plot_line_ids", [])
        if not isinstance(plot_line_ids, list) or any(not isinstance(item, str) for item in plot_line_ids):
            raise HTTPException(422, "剧情节点历史剧情线数据损坏，无法恢复。")
        try:
            position = PlotNodePosition.model_validate(snapshot.get("position", {}))
        except (TypeError, ValueError) as error:
            raise HTTPException(422, "剧情节点历史位置数据损坏，无法恢复。") from error
        node = self.session.get(StoryPlotNode, node_id)
        if node is not None:
            if node.novel_id != version.novel_id:
                raise HTTPException(409, "剧情节点所属作品已变化，无法恢复历史记录。")
            if payload.expected_revision is None:
                raise HTTPException(422, "恢复现有剧情节点时必须提供 expected_revision。")
            self._record_node_version(node, "restore")
            changed = self.session.execute(update(StoryPlotNode).where(
                StoryPlotNode.id == node.id, StoryPlotNode.novel_id == version.novel_id,
                StoryPlotNode.revision == payload.expected_revision,
            ).values(
                title=snapshot.get("title", node.title), summary=snapshot.get("summary", node.summary),
                **notes,
                kind=snapshot.get("kind", node.kind), level=snapshot.get("level", node.level),
                status=snapshot.get("status", node.status), position_json=self._encode_position(position),
                revision=StoryPlotNode.revision + 1, updated_at=self.now(),
            ).execution_options(synchronize_session=False))
            if affected_rows(changed) != 1:
                raise HTTPException(409, "剧情节点已在其他窗口更新，请重新加载后再恢复历史记录。")
            self.session.flush()
            self.session.refresh(node)
        else:
            if payload.expected_revision is not None:
                raise HTTPException(409, "剧情节点已被删除，请不带当前版本号恢复历史记录。")
            self._validate_references(version.novel_id, references)
            stamp = self.now()
            latest_revision = self.session.scalar(select(func.max(StoryPlotNodeVersion.revision)).where(
                StoryPlotNodeVersion.node_id == node_id, StoryPlotNodeVersion.novel_id == version.novel_id,
            )) or version.revision
            node = StoryPlotNode(
                id=node_id, novel_id=version.novel_id,
                title=snapshot.get("title", "已恢复剧情节点"), summary=snapshot.get("summary", ""),
                **notes,
                kind=snapshot.get("kind", "自定义"), level=snapshot.get("level", "C"),
                position_json=self._encode_position(position), status=snapshot.get("status", "草稿"),
                revision=latest_revision + 1, created_at=snapshot.get("created_at", stamp), updated_at=stamp,
            )
            self.session.add(node)
            self.session.flush()
        self._replace_references(node, references)
        self._replace_plot_lines(node, plot_line_ids)
        self.session.flush()
        self.session.refresh(node)
        self.audit.record("story_plot_node.restored", "story_plot_node", node.id, {
            "novel_id": node.novel_id, "revision": node.revision, "version_id": version.id,
        })
        return self.node_view(node)

    def restore_edge(self, edge_id: str, version_id: str, payload: PlotHistoryRestore) -> dict:
        version = self._get_edge_version(edge_id, version_id)
        snapshot = self._snapshot_json(version.snapshot_json, "剧情连线历史数据损坏，无法恢复。")
        source, target = snapshot.get("source"), snapshot.get("target")
        if not isinstance(source, str) or not isinstance(target, str):
            raise HTTPException(422, "剧情连线历史端点数据损坏，无法恢复。")
        self._validate_edge_nodes(version.novel_id, source, target)
        expression_data = snapshot.get("condition_expression")
        try:
            expression = self._condition_adapter.validate_python(expression_data) if expression_data is not None else None
        except (TypeError, ValueError) as error:
            raise HTTPException(422, "剧情连线历史条件数据损坏，无法恢复。") from error
        edge = self.session.get(StoryPlotEdge, edge_id)
        if edge is not None:
            if edge.novel_id != version.novel_id:
                raise HTTPException(409, "剧情连线所属作品已变化，无法恢复历史记录。")
            if payload.expected_revision is None:
                raise HTTPException(422, "恢复现有剧情连线时必须提供 expected_revision。")
            self._record_edge_version(edge, "restore")
            changed = self.session.execute(update(StoryPlotEdge).where(
                StoryPlotEdge.id == edge.id, StoryPlotEdge.novel_id == version.novel_id,
                StoryPlotEdge.revision == payload.expected_revision,
            ).values(
                source=source, target=target, kind=snapshot.get("kind", edge.kind),
                condition=snapshot.get("condition", edge.condition),
                condition_json=self._encode_condition(expression),
                revision=StoryPlotEdge.revision + 1, updated_at=self.now(),
            ).execution_options(synchronize_session=False))
            if affected_rows(changed) != 1:
                raise HTTPException(409, "剧情连线已在其他窗口更新，请重新加载后再恢复历史记录。")
            self.session.flush()
            self.session.refresh(edge)
        else:
            if payload.expected_revision is not None:
                raise HTTPException(409, "剧情连线已被删除，请不带当前版本号恢复历史记录。")
            stamp = self.now()
            latest_revision = self.session.scalar(select(func.max(StoryPlotEdgeVersion.revision)).where(
                StoryPlotEdgeVersion.edge_id == edge_id, StoryPlotEdgeVersion.novel_id == version.novel_id,
            )) or version.revision
            edge = StoryPlotEdge(
                id=edge_id, novel_id=version.novel_id, source=source, target=target,
                kind=snapshot.get("kind", "普通"), condition=snapshot.get("condition", ""),
                condition_json=self._encode_condition(expression), revision=latest_revision + 1,
                created_at=snapshot.get("created_at", stamp), updated_at=stamp,
            )
            self.session.add(edge)
            self.session.flush()
        self.session.flush()
        self.session.refresh(edge)
        self.audit.record("story_plot_edge.restored", "story_plot_edge", edge.id, {
            "novel_id": edge.novel_id, "revision": edge.revision, "version_id": version.id,
        })
        return self.edge_view(edge)

    def get_node(self, node_id: str) -> StoryPlotNode:
        node = self.session.get(StoryPlotNode, node_id)
        if node is None:
            raise HTTPException(404, "剧情节点不存在，或已被删除。")
        self._require_novel(node.novel_id)
        return node

    def get_edge(self, edge_id: str) -> StoryPlotEdge:
        edge = self.session.get(StoryPlotEdge, edge_id)
        if edge is None:
            raise HTTPException(404, "剧情连线不存在，或已被删除。")
        self._require_novel(edge.novel_id)
        return edge

    def get_plot_line(self, plot_line_id: str) -> StoryPlotLine:
        plot_line = self.session.get(StoryPlotLine, plot_line_id)
        if plot_line is None:
            raise HTTPException(404, "剧情线不存在，或已被删除。")
        self._require_novel(plot_line.novel_id)
        return plot_line

    @staticmethod
    def plot_line_view(plot_line: StoryPlotLine, node_count: int = 0) -> dict:
        return record_values(plot_line) | {"node_count": node_count}

    def list_plot_lines(self, novel_id: str) -> list[dict]:
        self._require_novel(novel_id)
        rows = self.session.execute(
            select(StoryPlotLine, func.count(StoryPlotNodePlotLine.node_id))
            .outerjoin(StoryPlotNodePlotLine, (
                StoryPlotNodePlotLine.plot_line_id == StoryPlotLine.id
            ) & (StoryPlotNodePlotLine.novel_id == StoryPlotLine.novel_id))
            .where(StoryPlotLine.novel_id == novel_id)
            .group_by(StoryPlotLine.id)
            .order_by(StoryPlotLine.position, StoryPlotLine.name, StoryPlotLine.id)
        )
        return [self.plot_line_view(plot_line, count) for plot_line, count in rows]

    def create_plot_line(self, novel_id: str, payload: PlotLineCreate) -> dict:
        self._require_novel(novel_id)
        stamp = self.now()
        plot_line = StoryPlotLine(
            id=self.identifier("plot-line"), novel_id=novel_id,
            name=payload.name, kind=payload.kind, description=payload.description,
            color=payload.color.upper(), position=payload.position, revision=1,
            created_at=stamp, updated_at=stamp,
        )
        self.session.add(plot_line)
        self.session.flush()
        self.audit.record("story_plot_line.created", "story_plot_line", plot_line.id, {
            "novel_id": novel_id, "kind": plot_line.kind, "revision": plot_line.revision,
        })
        return self.plot_line_view(plot_line)

    def update_plot_line(self, plot_line_id: str, payload: PlotLineUpdate) -> dict:
        plot_line = self.get_plot_line(plot_line_id)
        if plot_line.revision != payload.revision or plot_line.revision >= 2**53 - 1:
            raise HTTPException(409, "剧情线已变化或修订号达到上限，请重新加载后再保存。")
        self._record_line_version(plot_line, "update")
        changed = self.session.execute(update(StoryPlotLine).where(
            StoryPlotLine.id == plot_line.id, StoryPlotLine.novel_id == plot_line.novel_id,
            StoryPlotLine.revision == payload.revision,
        ).values(
            name=payload.name, kind=payload.kind, description=payload.description,
            color=payload.color.upper(), position=payload.position,
            revision=StoryPlotLine.revision + 1, updated_at=self.now(),
        ).execution_options(synchronize_session=False))
        if affected_rows(changed) != 1:
            raise HTTPException(409, "剧情线已在其他窗口更新，请重新加载后再保存。")
        self.session.flush()
        self.session.refresh(plot_line)
        self.audit.record("story_plot_line.updated", "story_plot_line", plot_line.id, {
            "novel_id": plot_line.novel_id, "kind": plot_line.kind,
            "revision": plot_line.revision,
        })
        count = self.session.scalar(select(func.count(StoryPlotNodePlotLine.node_id)).where(
            StoryPlotNodePlotLine.plot_line_id == plot_line.id,
            StoryPlotNodePlotLine.novel_id == plot_line.novel_id,
        )) or 0
        return self.plot_line_view(plot_line, count)

    def _protect_foreshadowing_links(self, novel_id: str, target_type: str, target_id: str) -> None:
        linked = self.session.scalar(select(ForeshadowingLink.foreshadowing_id).where(
            ForeshadowingLink.novel_id == novel_id, ForeshadowingLink.target_type == target_type,
            ForeshadowingLink.target_id == target_id,
        ).limit(1))
        if linked is not None:
            raise HTTPException(409, "该剧情目标仍被伏笔引用，请先解除伏笔关联后再删除。")

    def delete_plot_line(self, plot_line_id: str, revision: int) -> StoryPlotLineVersion:
        plot_line = self.get_plot_line(plot_line_id)
        self._protect_foreshadowing_links(plot_line.novel_id, "plot_line", plot_line.id)
        scoped_timeline = self.session.scalar(select(StoryTimeline.id).where(
            StoryTimeline.novel_id == plot_line.novel_id,
            StoryTimeline.kind == "plotline",
            StoryTimeline.scope_id == plot_line.id,
        ).limit(1))
        if scoped_timeline is not None:
            raise HTTPException(409, "该剧情线仍被时间线用作范围目标，请先修改或删除时间线后再删除。")
        assignments = list(self.session.scalars(select(StoryPlotNodePlotLine).where(
            StoryPlotNodePlotLine.plot_line_id == plot_line.id,
            StoryPlotNodePlotLine.novel_id == plot_line.novel_id,
        )))
        if plot_line.revision != revision:
            raise HTTPException(409, "剧情线已在其他窗口更新，请重新加载后再删除。")
        version = self._record_line_version(plot_line, "delete")
        affected_node_ids = {assignment.node_id for assignment in assignments}
        for node in self.session.scalars(select(StoryPlotNode).where(
            StoryPlotNode.id.in_(affected_node_ids),
            StoryPlotNode.novel_id == plot_line.novel_id,
        )):
            self._record_node_version(node, "update")
        changed = self.session.execute(delete(StoryPlotLine).where(
            StoryPlotLine.id == plot_line.id, StoryPlotLine.novel_id == plot_line.novel_id,
            StoryPlotLine.revision == revision,
        ).execution_options(synchronize_session=False))
        if affected_rows(changed) != 1:
            raise HTTPException(409, "剧情线已在其他窗口更新，请重新加载后再删除。")
        if affected_node_ids:
            self.session.execute(update(StoryPlotNode).where(
                StoryPlotNode.id.in_(affected_node_ids),
                StoryPlotNode.novel_id == plot_line.novel_id,
            ).values(
                revision=StoryPlotNode.revision + 1, updated_at=self.now(),
            ).execution_options(synchronize_session=False))
        self.audit.record("story_plot_line.deleted", "story_plot_line", plot_line.id, {
            "novel_id": plot_line.novel_id, "revision": revision,
            "unlinked_node_count": len(assignments),
        })
        return version

    def _record_line_version(self, plot_line: StoryPlotLine, source: str) -> StoryPlotLineVersion:
        snapshot = PlotLineSnapshot.model_validate(record_values(plot_line))
        version = StoryPlotLineVersion(
            id=self.identifier("plot-line-version"), line_id=plot_line.id, novel_id=plot_line.novel_id,
            revision=plot_line.revision, snapshot_json=snapshot.model_dump_json(),
            source=source, created_at=self.now(),
        )
        self.session.add(version)
        return version

    @staticmethod
    def _line_snapshot(version: StoryPlotLineVersion) -> PlotLineSnapshot:
        try:
            snapshot = PlotLineSnapshot.parse_snapshot(version.snapshot_json)
            if (snapshot.id, snapshot.novel_id, snapshot.revision) != (version.line_id, version.novel_id, version.revision):
                raise ValueError("plot line history identity mismatch")
        except (TypeError, ValueError, RecursionError) as error:
            raise HTTPException(422, "剧情线历史数据损坏，无法读取或恢复。") from error
        return snapshot

    def _line_version_view(self, version: StoryPlotLineVersion) -> dict:
        snapshot = self._line_snapshot(version)
        return snapshot.model_dump(exclude={"id", "created_at", "updated_at"}) | {
            "id": version.id, "line_id": version.line_id,
            "source": version.source, "created_at": version.created_at,
        }

    def list_line_history(self, plot_line_id: str) -> list[dict]:
        versions = list(self.session.scalars(select(StoryPlotLineVersion).where(
            StoryPlotLineVersion.line_id == plot_line_id,
        ).order_by(StoryPlotLineVersion.revision.desc())))
        if not versions:
            self.get_plot_line(plot_line_id)
        else:
            self._require_novel(versions[0].novel_id)
            if any(version.novel_id != versions[0].novel_id for version in versions):
                raise HTTPException(409, "剧情线历史所属作品不一致，无法读取。")
            current = self.session.get(StoryPlotLine, plot_line_id)
            if current is not None and current.novel_id != versions[0].novel_id:
                raise HTTPException(409, "剧情线所属作品已变化，无法读取历史记录。")
            if current is not None and any(version.revision >= current.revision for version in versions):
                raise HTTPException(422, "剧情线历史修订号损坏，无法读取。")
        return [self._line_version_view(version) for version in versions]

    def list_deleted_lines(self, novel_id: str) -> list[dict]:
        self._require_novel(novel_id)
        versions = self.session.scalars(select(StoryPlotLineVersion).where(
            StoryPlotLineVersion.novel_id == novel_id,
            ~select(StoryPlotLine.id).where(StoryPlotLine.id == StoryPlotLineVersion.line_id).exists(),
        ).order_by(StoryPlotLineVersion.revision.desc()))
        latest: dict[str, StoryPlotLineVersion] = {}
        for version in versions:
            latest.setdefault(version.line_id, version)
        return sorted([
            self._line_version_view(version) for version in latest.values() if version.source == "delete"
        ], key=lambda item: (item["created_at"], item["id"]), reverse=True)

    def restore_line(self, plot_line_id: str, version_id: str, payload: PlotHistoryRestore | PlotLineHistoryRestore, *, metadata_only: bool = True) -> dict:
        version = self.session.scalar(select(StoryPlotLineVersion).where(
            StoryPlotLineVersion.id == version_id, StoryPlotLineVersion.line_id == plot_line_id,
        ))
        if version is None:
            raise HTTPException(404, "剧情线历史记录不存在，或已被删除。")
        self._require_novel(version.novel_id)
        snapshot = self._line_snapshot(version)
        plot_line = self.session.get(StoryPlotLine, plot_line_id)
        deleted_version_id = payload.expected_deleted_version_id if isinstance(payload, PlotLineHistoryRestore) else None
        if plot_line is not None and deleted_version_id is not None:
            raise HTTPException(409, "剧情线已恢复，请重新载入历史后再操作。")
        values = snapshot.model_dump(exclude={"id", "novel_id", "revision", "created_at", "updated_at"})
        values["color"] = snapshot.color.upper()
        if plot_line is not None:
            if plot_line.novel_id != version.novel_id:
                raise HTTPException(409, "剧情线所属作品已变化，无法恢复历史记录。")
            if version.revision >= plot_line.revision:
                raise HTTPException(422, "剧情线历史修订号损坏，无法恢复。")
            if payload.expected_revision is None:
                raise HTTPException(422, "恢复现有剧情线时必须提供 expected_revision。")
            if plot_line.revision != payload.expected_revision or plot_line.revision >= 2**53 - 1:
                raise HTTPException(409, "剧情线已变化或修订号达到上限，请重新加载后再恢复。")
            self._record_line_version(plot_line, "restore")
            changed = self.session.execute(update(StoryPlotLine).where(
                StoryPlotLine.id == plot_line_id, StoryPlotLine.novel_id == version.novel_id,
                StoryPlotLine.revision == payload.expected_revision,
            ).values(**values, revision=plot_line.revision + 1, updated_at=self.now()).execution_options(synchronize_session=False))
            if affected_rows(changed) != 1:
                raise HTTPException(409, "剧情线已在其他窗口更新，请重新加载后再恢复。")
        else:
            if payload.expected_revision is not None:
                raise HTTPException(409, "剧情线已被删除，请不带当前版本号恢复历史记录。")
            latest = self.session.scalar(select(StoryPlotLineVersion).where(
                StoryPlotLineVersion.line_id == plot_line_id,
                StoryPlotLineVersion.novel_id == version.novel_id,
            ).order_by(StoryPlotLineVersion.revision.desc()).limit(1))
            if latest is None or latest.source != "delete" or latest.revision >= 2**53 - 1:
                raise HTTPException(409, "剧情线没有可用删除记录或修订号达到上限，无法恢复。")
            if deleted_version_id is not None and latest.id != deleted_version_id:
                raise HTTPException(409, "剧情线删除版本已变化，请重新载入已删除列表后再恢复。")
            self._line_snapshot(latest)
            plot_line = StoryPlotLine(
                id=plot_line_id, novel_id=version.novel_id, **values,
                revision=latest.revision + 1, created_at=snapshot.created_at, updated_at=self.now(),
            )
            self.session.add(plot_line)
        self.session.flush()
        self.session.refresh(plot_line)
        self.audit.record("story_plot_line.restored", "story_plot_line", plot_line.id, {
            "novel_id": plot_line.novel_id, "revision": plot_line.revision,
            "version_id": version.id, "metadata_only": metadata_only,
        })
        count = self.session.scalar(select(func.count(StoryPlotNodePlotLine.node_id)).where(
            StoryPlotNodePlotLine.plot_line_id == plot_line_id, StoryPlotNodePlotLine.novel_id == version.novel_id,
        )) or 0
        return self.plot_line_view(plot_line, count)

    def update_node_plot_lines(self, node_id: str, payload: PlotNodePlotLinesUpdate) -> dict:
        node = self.get_node(node_id)
        if node.revision != payload.revision:
            raise HTTPException(409, "剧情节点已在其他窗口更新，请重新加载后再关联剧情线。")
        lines = list(self.session.scalars(select(StoryPlotLine).where(
            StoryPlotLine.novel_id == node.novel_id,
            StoryPlotLine.id.in_(payload.plot_line_ids),
        ).order_by(StoryPlotLine.position, StoryPlotLine.name, StoryPlotLine.id))) if payload.plot_line_ids else []
        if len(lines) != len(payload.plot_line_ids):
            raise HTTPException(422, "剧情线不存在，或不属于当前作品。")
        existing_ids = set(self.session.scalars(select(StoryPlotNodePlotLine.plot_line_id).where(
            StoryPlotNodePlotLine.node_id == node.id,
            StoryPlotNodePlotLine.novel_id == node.novel_id,
        )))
        if existing_ids == {plot_line.id for plot_line in lines}:
            return self.node_view(node)
        self._record_node_version(node, "update")
        changed = self.session.execute(update(StoryPlotNode).where(
            StoryPlotNode.id == node.id, StoryPlotNode.novel_id == node.novel_id,
            StoryPlotNode.revision == payload.revision,
        ).values(
            revision=StoryPlotNode.revision + 1, updated_at=self.now(),
        ).execution_options(synchronize_session=False))
        if affected_rows(changed) != 1:
            raise HTTPException(409, "剧情节点已在其他窗口更新，请重新加载后再关联剧情线。")
        self.session.execute(delete(StoryPlotNodePlotLine).where(
            StoryPlotNodePlotLine.node_id == node.id,
            StoryPlotNodePlotLine.novel_id == node.novel_id,
        ))
        stamp = self.now()
        for plot_line in lines:
            self.session.add(StoryPlotNodePlotLine(
                node_id=node.id, plot_line_id=plot_line.id, novel_id=node.novel_id,
                created_at=stamp,
            ))
        self.session.flush()
        self.session.refresh(node)
        self.audit.record("story_plot_node.plot_lines_updated", "story_plot_node", node.id, {
            "novel_id": node.novel_id, "revision": node.revision,
            "plot_line_ids": [plot_line.id for plot_line in lines],
        })
        return self.node_view(node)

    @staticmethod
    def _encode_position(position: PlotNodePosition) -> str:
        return json.dumps(position.model_dump(mode="json"), ensure_ascii=False, separators=(",", ":"))

    @staticmethod
    def _decode_position(node: StoryPlotNode) -> PlotNodePosition:
        try:
            return PlotNodePosition.model_validate_json(node.position_json)
        except (TypeError, ValueError) as error:
            raise HTTPException(422, "已保存的剧情节点位置数据损坏，无法读取。") from error

    @staticmethod
    def _encode_condition(condition: PlotCondition | None) -> str | None:
        if condition is None:
            return None
        return json.dumps(condition.model_dump(mode="json"), ensure_ascii=False, separators=(",", ":"))

    @staticmethod
    def _decode_condition(edge: StoryPlotEdge) -> PlotCondition | None:
        if not edge.condition_json:
            return None
        try:
            return StoryPlotRepository._condition_adapter.validate_json(edge.condition_json)
        except (TypeError, ValueError) as error:
            raise HTTPException(422, "已保存的剧情连线条件数据损坏，无法读取。") from error

    def _get_reference_target(self, model: type[_Target], target_id: str) -> _Target | None:
        return self.session.get(model, target_id)

    def _validate_references(self, novel_id: str, references: list[PlotNodeReferenceInput]) -> None:
        seen = set()
        for reference in references:
            key = (reference.target_type, reference.target_id)
            if key in seen:
                raise HTTPException(422, "剧情节点不能重复关联同一个目标。")
            seen.add(key)
            model = REFERENCE_MODELS[reference.target_type]
            target = self._get_reference_target(model, reference.target_id)
            if target is None or target.novel_id != novel_id:
                raise HTTPException(422, "剧情节点关联目标不存在，或不属于当前作品。")

    def _replace_references(self, node: StoryPlotNode, references: list[PlotNodeReferenceInput]) -> None:
        self._validate_references(node.novel_id, references)
        self.session.execute(delete(StoryPlotNodeReference).where(
            StoryPlotNodeReference.node_id == node.id,
            StoryPlotNodeReference.novel_id == node.novel_id,
        ))
        self._insert_references(node, references)

    def _insert_references(self, node: StoryPlotNode, references: list[PlotNodeReferenceInput]) -> None:
        stamp = self.now()
        for reference in references:
            self.session.add(StoryPlotNodeReference(
                id=self.identifier("plot-reference"), node_id=node.id, novel_id=node.novel_id,
                target_type=reference.target_type, target_id=reference.target_id,
                relation=reference.relation, evidence=reference.evidence,
                created_at=stamp, updated_at=stamp,
            ))

    def append_chapter_references(self, novel_id: str, node_id: str, revision: int, chapters: list[str]) -> None:
        node = self.get_node(node_id)
        if node.novel_id != novel_id or node.revision != revision:
            raise HTTPException(409, "剧情节点已变化，请重新核对章节分配。")
        existing = self.session.execute(select(
            StoryPlotNodeReference.target_type, StoryPlotNodeReference.target_id,
        ).where(StoryPlotNodeReference.node_id == node.id)).all()
        if len(existing) + len(chapters) > 50 or any(("chapter", chapter) in existing for chapter in chapters):
            raise HTTPException(409, "剧情节点已有该章节或关联将超过 50 项，请重新核对。")
        references = [PlotNodeReferenceInput(target_type="chapter", target_id=chapter, relation="计划章节")
                      for chapter in chapters]
        self._validate_references(novel_id, references)
        self._save_node(node, revision, {})
        self._insert_references(node, references)
        self.session.flush()

    def _reference_view(self, reference: StoryPlotNodeReference) -> dict:
        target = self._get_reference_target(REFERENCE_MODELS[reference.target_type], reference.target_id)
        if target is not None and target.novel_id != reference.novel_id:
            raise HTTPException(409, "剧情节点关联目标不属于当前作品，请检查关联。")
        if isinstance(target, Entity):
            target_name, target_kind = target.name, target.kind
        elif isinstance(target, (Chapter, StoryEvent, Foreshadowing)):
            target_name = target.title
            target_kind = (
                "章节" if isinstance(target, Chapter)
                else "故事事件" if isinstance(target, StoryEvent)
                else "伏笔"
            )
        elif isinstance(target, StoryTimeline):
            target_name, target_kind = target.name, "时间线"
        else:
            target_name, target_kind = reference.target_id, reference.target_type
        return {
            "id": reference.id, "target_type": reference.target_type, "target_id": reference.target_id,
            "relation": reference.relation, "evidence": reference.evidence,
            "target_name": target_name, "target_kind": target_kind,
            "created_at": reference.created_at, "updated_at": reference.updated_at,
        }

    def _line_memberships(self, novel_id: str, lines: list[dict], node_id: str | None = None) -> dict[str, list[dict]]:
        if not lines:
            return {}
        by_id = {line["id"]: line for line in lines}
        membership = StoryPlotNodePlotLine
        statement = select(membership.node_id, membership.plot_line_id).join(
            StoryPlotLine, membership.plot_line_id == StoryPlotLine.id,
        ).where(membership.novel_id == novel_id, StoryPlotLine.novel_id == novel_id).order_by(
            StoryPlotLine.position, StoryPlotLine.name, StoryPlotLine.id,
        )
        if node_id is not None:
            statement = statement.where(membership.node_id == node_id)
        groups: dict[str, list[dict]] = {}
        for owner, line_id in self.session.execute(statement):
            if line_id in by_id:
                groups.setdefault(owner, []).append(by_id[line_id])
        return groups

    def node_view(self, node: StoryPlotNode, memberships: dict[str, list[dict]] | None = None) -> dict:
        result = record_values(node)
        result.pop("position_json")
        result["position"] = self._decode_position(node).model_dump(mode="json")
        references = self.session.scalars(select(StoryPlotNodeReference).where(
            StoryPlotNodeReference.node_id == node.id,
            StoryPlotNodeReference.novel_id == node.novel_id,
        ).order_by(StoryPlotNodeReference.target_type, StoryPlotNodeReference.target_id))
        result["references"] = [self._reference_view(reference) for reference in references]
        if memberships is None:
            memberships = self._line_memberships(node.novel_id, self.list_plot_lines(node.novel_id), node.id)
        result["plot_lines"] = memberships.get(node.id, [])
        return result

    def edge_view(self, edge: StoryPlotEdge) -> dict:
        result = record_values(edge)
        source = self.session.scalar(select(StoryPlotNode).where(
            StoryPlotNode.id == edge.source, StoryPlotNode.novel_id == edge.novel_id,
        ))
        target = self.session.scalar(select(StoryPlotNode).where(
            StoryPlotNode.id == edge.target, StoryPlotNode.novel_id == edge.novel_id,
        ))
        result["source_title"] = source.title if source else edge.source
        result["target_title"] = target.title if target else edge.target
        expression = self._decode_condition(edge)
        result["condition_expression"] = expression.model_dump(mode="json") if expression is not None else None
        return result

    def graph(self, novel_id: str) -> dict:
        self._require_novel(novel_id)
        nodes = self.session.scalars(select(StoryPlotNode).where(
            StoryPlotNode.novel_id == novel_id,
        ).order_by(StoryPlotNode.level, StoryPlotNode.updated_at, StoryPlotNode.id))
        edges = self.session.scalars(select(StoryPlotEdge).where(
            StoryPlotEdge.novel_id == novel_id,
        ).order_by(StoryPlotEdge.updated_at, StoryPlotEdge.id))
        lines = self.list_plot_lines(novel_id)
        memberships = self._line_memberships(novel_id, lines)
        return {
            "novel_id": novel_id,
            "plot_lines": lines,
            "nodes": [self.node_view(node, memberships) for node in nodes],
            "edges": [self.edge_view(edge) for edge in edges],
        }

    def list_nodes(self, novel_id: str) -> list[dict]:
        return self.graph(novel_id)["nodes"]

    def layout(self, novel_id: str, payload: PlotGraphLayout) -> dict:
        locked = self.session.execute(update(Novel).where(Novel.id == novel_id).values(id=Novel.id))
        if affected_rows(locked) != 1:
            raise HTTPException(404, "作品不存在，或已被删除。")
        nodes = list(self.session.scalars(select(StoryPlotNode).where(
            StoryPlotNode.novel_id == novel_id,
        ).order_by(StoryPlotNode.id)))
        revisions = {node.id: node.revision for node in nodes}
        if payload.node_revisions != revisions:
            raise HTTPException(409, "剧情节点清单或版本已变化，请重新加载后再布局。")
        edges = [(source, target) for source, target in self.session.execute(
            select(StoryPlotEdge.source, StoryPlotEdge.target).where(StoryPlotEdge.novel_id == novel_id)
        )]
        positions = _layered_plot_positions(list(revisions), edges)
        stamp = self.now()
        for node in nodes:
            self._record_node_version(node, "update")
            changed = self.session.execute(update(StoryPlotNode).where(
                StoryPlotNode.id == node.id, StoryPlotNode.novel_id == novel_id,
                StoryPlotNode.revision == revisions[node.id],
            ).values(
                position_json=self._encode_position(positions[node.id]),
                revision=StoryPlotNode.revision + 1, updated_at=stamp,
            ).execution_options(synchronize_session=False))
            if affected_rows(changed) != 1:
                raise HTTPException(409, "剧情节点版本已变化，本轮布局未保存，请重新加载。")
        if nodes:
            self.audit.record("story_plot_graph.layout", "novel", novel_id, {
                "novel_id": novel_id, "algorithm": payload.algorithm, "node_count": len(nodes),
            })
        self.session.flush()
        self.session.expire_all()
        return self.graph(novel_id)

    def update_positions(self, novel_id: str, payload: PlotGraphPositions) -> dict:
        locked = self.session.execute(update(Novel).where(Novel.id == novel_id).values(id=Novel.id))
        if affected_rows(locked) != 1:
            raise HTTPException(404, "作品不存在，或已被删除。")
        nodes = list(self.session.scalars(select(StoryPlotNode).where(
            StoryPlotNode.novel_id == novel_id,
        ).order_by(StoryPlotNode.id)))
        revisions = {node.id: node.revision for node in nodes}
        if payload.node_revisions != revisions:
            raise HTTPException(409, "剧情节点清单或版本已变化，请重新加载后再恢复布局。")
        changed_nodes = [
            node for node in nodes
            if self._decode_position(node) != payload.positions[node.id]
        ]
        stamp = self.now()
        for node in changed_nodes:
            self._record_node_version(node, "update")
            changed = self.session.execute(update(StoryPlotNode).where(
                StoryPlotNode.id == node.id, StoryPlotNode.novel_id == novel_id,
                StoryPlotNode.revision == revisions[node.id],
            ).values(
                position_json=self._encode_position(payload.positions[node.id]),
                revision=StoryPlotNode.revision + 1, updated_at=stamp,
            ).execution_options(synchronize_session=False))
            if affected_rows(changed) != 1:
                raise HTTPException(409, "剧情节点版本已变化，本轮位置恢复未保存，请重新加载。")
        if changed_nodes:
            self.audit.record("story_plot_graph.positions_restored", "novel", novel_id, {
                "novel_id": novel_id, "node_count": len(changed_nodes),
            })
        self.session.flush()
        self.session.expire_all()
        return self.graph(novel_id)

    def new_node_positions(self, novel_id: str) -> Iterator[PlotNodePosition]:
        nodes = self.session.scalars(select(StoryPlotNode).where(
            StoryPlotNode.novel_id == novel_id,
        ).options(load_only(StoryPlotNode.position_json)))
        positions = [self._decode_position(node) for node in nodes]
        center = PlotNodePosition(x=50, y=50)
        while True:
            position = _copy_position(center, positions) if positions else center
            positions.append(position)
            yield position

    def create_node(self, novel_id: str, payload: PlotNodeCreate, *, plot_line_ids: list[str] | None = None) -> dict:
        self._require_novel(novel_id)
        node = self._insert_node(novel_id, payload)
        if plot_line_ids:
            self._replace_plot_lines(node, plot_line_ids)
            self.session.flush()
        self.audit.record("story_plot_node.created", "story_plot_node", node.id, {
            "novel_id": novel_id, "revision": node.revision,
        })
        return self.node_view(node)

    def duplicate_node(self, novel_id: str, node_id: str, revision: int) -> dict:
        source = self.session.scalar(select(StoryPlotNode).where(
            StoryPlotNode.id == node_id, StoryPlotNode.novel_id == novel_id,
        ))
        if source is None:
            raise HTTPException(404, "本书中不存在该剧情节点。")
        if source.revision != revision:
            raise HTTPException(409, "源节点已更新，请重新载入并核对后再复制。")
        snapshot = self._node_snapshot(source)
        titles: set[str] = set()
        positions = []
        for title, encoded in self.session.execute(select(StoryPlotNode.title, StoryPlotNode.position_json).where(
            StoryPlotNode.novel_id == novel_id,
        )):
            titles.add(title)
            try:
                positions.append(PlotNodePosition.model_validate_json(encoded))
            except ValueError:
                raise HTTPException(422, "已保存的剧情节点位置数据损坏，无法复制。") from None
        for number in range(1, len(titles) + 2):
            suffix = "（副本）" if number == 1 else f"（副本 {number}）"
            name = source.title[:160 - len(suffix)].rstrip() + suffix
            if name not in titles:
                break
        try:
            payload = PlotNodeCreate.model_validate({field: snapshot[field] for field in PlotNodeCreate.model_fields})
        except ValueError:
            raise HTTPException(422, "源节点内容无效，请检查后再复制。") from None
        payload.title = name
        payload.position = _copy_position(payload.position, positions)
        node = self._insert_node(novel_id, payload)
        self._replace_plot_lines(node, snapshot["plot_line_ids"])
        self.audit.record("story_plot_node.duplicated", "story_plot_node", node.id, {
            "novel_id": novel_id, "node_id": node_id, "source_revision": revision, "revision": node.revision,
        })
        return self.node_view(node)

    def _insert_node(self, novel_id: str, payload: PlotNodeCreate) -> StoryPlotNode:
        stamp = self.now()
        node = StoryPlotNode(
            id=self.identifier("plot-node"), novel_id=novel_id,
            title=payload.title, summary=payload.summary, kind=payload.kind,
            **payload.model_dump(include=_NODE_NOTE_FIELDS),
            level=payload.level, position_json=self._encode_position(payload.position),
            status=payload.status, revision=1, created_at=stamp, updated_at=stamp,
        )
        self.session.add(node)
        self.session.flush()
        self._replace_references(node, payload.references)
        return node

    def update_node(self, node_id: str, payload: PlotNodeUpdate) -> dict:
        node = self.get_node(node_id)
        fields = {
            "title": payload.title, "summary": payload.summary, "kind": payload.kind, "level": payload.level,
            **payload.model_dump(include=_NODE_NOTE_FIELDS, exclude_unset=True),
            "position_json": self._encode_position(payload.position), "status": payload.status,
        }
        self._save_node(node, payload.revision, fields, payload.references)
        return self.node_view(node)

    def update_summary(self, node: StoryPlotNode, revision: int, summary: str) -> int:
        self._save_node(node, revision, {"summary": summary})
        return node.revision

    def _save_node(self, node: StoryPlotNode, revision: int, fields: dict,
                   references: list[PlotNodeReferenceInput] | None = None) -> None:
        self._record_node_version(node, "update")
        changed = self.session.execute(update(StoryPlotNode).where(
            StoryPlotNode.id == node.id, StoryPlotNode.novel_id == node.novel_id,
            StoryPlotNode.revision == revision,
        ).values(
            **fields, revision=StoryPlotNode.revision + 1, updated_at=self.now(),
        ).execution_options(synchronize_session=False))
        if affected_rows(changed) != 1:
            raise HTTPException(409, "剧情节点已在其他窗口更新，请重新加载后再保存。")
        self.session.flush()
        self.session.refresh(node)
        if references is not None:
            self._replace_references(node, references)
            self.session.flush()
        self.audit.record("story_plot_node.updated", "story_plot_node", node.id, {
            "novel_id": node.novel_id, "revision": node.revision,
        })

    def delete_node(self, node_id: str, revision: int) -> tuple[StoryPlotNodeVersion, list[StoryPlotEdgeVersion]]:
        node = self.get_node(node_id)
        self._protect_foreshadowing_links(node.novel_id, "plot_node", node.id)
        incident_edges = list(self.session.scalars(select(StoryPlotEdge).where(
            StoryPlotEdge.novel_id == node.novel_id,
            (StoryPlotEdge.source == node.id) | (StoryPlotEdge.target == node.id),
        )))
        version = self._record_node_version(node, "delete")
        edge_versions = [self._record_edge_version(edge, "delete") for edge in incident_edges]
        changed = self.session.execute(delete(StoryPlotNode).where(
            StoryPlotNode.id == node.id, StoryPlotNode.novel_id == node.novel_id,
            StoryPlotNode.revision == revision,
        ).execution_options(synchronize_session=False))
        if affected_rows(changed) != 1:
            raise HTTPException(409, "剧情节点已在其他窗口更新，请重新加载后再删除。")
        for edge in incident_edges:
            self.audit.record("story_plot_edge.deleted_with_node", "story_plot_edge", edge.id, {
                "novel_id": node.novel_id, "node_id": node.id,
            })
        self.audit.record("story_plot_node.deleted", "story_plot_node", node.id, {
            "novel_id": node.novel_id, "revision": revision,
            "deleted_edge_count": len(incident_edges),
        })
        return version, edge_versions

    def _validate_edge_nodes(self, novel_id: str, source: str, target: str) -> None:
        if source == target:
            raise HTTPException(422, "剧情连线不能连接节点自身。")
        nodes = set(self.session.scalars(select(StoryPlotNode.id).where(
            StoryPlotNode.novel_id == novel_id,
            StoryPlotNode.id.in_((source, target)),
        )))
        if nodes != {source, target}:
            raise HTTPException(422, "剧情连线端点不存在，或不属于当前作品。")

    def list_edges(self, novel_id: str) -> list[dict]:
        return self.graph(novel_id)["edges"]

    def analysis(self, novel_id: str) -> dict:
        graph = self.graph(novel_id)
        node_ids = [node["id"] for node in graph["nodes"]]
        node_id_set = set(node_ids)
        outgoing: dict[str, list[str]] = {node_id: [] for node_id in node_ids}
        incoming: dict[str, list[str]] = {node_id: [] for node_id in node_ids}
        for edge in graph["edges"]:
            if edge["source"] in node_id_set and edge["target"] in node_id_set:
                outgoing[edge["source"]].append(edge["target"])
                incoming[edge["target"]].append(edge["source"])

        roots = [node_id for node_id in node_ids if not incoming[node_id]]
        terminals = [node_id for node_id in node_ids if not outgoing[node_id]]
        reachable = set(roots)
        pending = list(roots)
        while pending:
            current = pending.pop()
            for target in outgoing[current]:
                if target not in reachable:
                    reachable.add(target)
                    pending.append(target)

        visiting: set[str] = set()
        visited: set[str] = set()
        cycle_nodes: set[str] = set()

        def visit(node_id: str, path: list[str]) -> None:
            if node_id in visiting:
                cycle_nodes.update(path[path.index(node_id):])
                return
            if node_id in visited:
                return
            visiting.add(node_id)
            path.append(node_id)
            for target in outgoing[node_id]:
                visit(target, path)
            path.pop()
            visiting.remove(node_id)
            visited.add(node_id)

        for node_id in node_ids:
            visit(node_id, [])

        return {
            "novel_id": novel_id,
            "node_count": len(node_ids),
            "edge_count": len(graph["edges"]),
            "root_node_ids": roots,
            "terminal_node_ids": terminals,
            "unreachable_node_ids": [node_id for node_id in node_ids if node_id not in reachable],
            "cycle_node_ids": [node_id for node_id in node_ids if node_id in cycle_nodes],
            "conditional_edges_without_text": [
                edge["id"] for edge in graph["edges"]
                if edge["kind"] == "条件" and not edge["condition"].strip()
            ],
            "invalid_condition_edge_ids": [],
        }

    @staticmethod
    def _condition_predicates(condition: dict | None) -> list[dict]:
        if not condition:
            return []
        op = condition.get("op")
        if op in {"equals", "contains", "exists"}:
            return [condition]
        if op in {"all", "any"}:
            predicates = []
            for item in condition.get("items", []):
                predicates.extend(StoryPlotRepository._condition_predicates(item))
            return predicates
        if op == "not":
            return StoryPlotRepository._condition_predicates(condition.get("item"))
        return []

    @staticmethod
    def _issue(code: str, severity: str, source_type: str, source_id: str, message: str, related_type: str | None = None, related_id: str | None = None) -> dict:
        return {
            "code": code, "severity": severity, "source_type": source_type,
            "source_id": source_id, "message": message,
            "related_type": related_type, "related_id": related_id,
        }

    def consistency(self, novel_id: str) -> dict:
        self._require_novel(novel_id)
        graph = self.graph(novel_id)
        issues: list[dict] = []
        target_ids = {
            target_type: set(self.session.scalars(select(model.id).where(model.novel_id == novel_id)))
            for target_type, model in REFERENCE_MODELS.items()
        }

        for node in graph["nodes"]:
            for reference in node["references"]:
                model = REFERENCE_MODELS[reference["target_type"]]
                target = self._get_reference_target(model, reference["target_id"])
                if target is None:
                    issues.append(self._issue(
                        "missing_reference_target", "error", "node", node["id"],
                        f"节点“{node['title']}”关联的{reference['target_kind']}已不存在。",
                        reference["target_type"], reference["target_id"],
                    ))
                elif target.novel_id != novel_id:
                    issues.append(self._issue(
                        "cross_novel_reference", "error", "node", node["id"],
                        f"节点“{node['title']}”关联了其他作品的数据。",
                        reference["target_type"], reference["target_id"],
                    ))

        node_by_id = {node["id"]: node for node in graph["nodes"]}
        all_reference_ids = {
            reference["target_id"]
            for node in graph["nodes"]
            for reference in node["references"]
        }
        for edge in graph["edges"]:
            if edge["source"] not in node_by_id or edge["target"] not in node_by_id:
                issues.append(self._issue(
                    "missing_edge_endpoint", "error", "edge", edge["id"],
                    "剧情连线的起点或终点节点已不存在。",
                ))
            has_text = bool(edge["condition"].strip())
            has_expression = edge["condition_expression"] is not None
            if edge["kind"] == "条件" and not has_text and not has_expression:
                issues.append(self._issue(
                    "condition_without_definition", "error", "edge", edge["id"],
                    "条件连线没有文本条件或声明式条件。",
                ))
            if edge["kind"] != "条件" and (has_text or has_expression):
                issues.append(self._issue(
                    "condition_on_plain_edge", "warning", "edge", edge["id"],
                    "普通连线保存了条件内容，建议将连线类型改为“条件”。",
                ))
            for predicate in self._condition_predicates(edge["condition_expression"]):
                field = predicate.get("field")
                value = predicate.get("value")
                if field == "reference.target_type" and predicate.get("op") != "exists" and value not in REFERENCE_MODELS:
                    issues.append(self._issue(
                        "invalid_reference_type_condition", "error", "edge", edge["id"],
                        f"声明式条件引用了未知关联类型“{value}”。",
                    ))
                if field == "reference.target_id" and predicate.get("op") == "equals" and isinstance(value, str) and value not in all_reference_ids:
                    issues.append(self._issue(
                        "unresolved_reference_condition", "warning", "edge", edge["id"],
                        f"声明式条件引用的目标 ID“{value}”没有出现在当前剧情节点关联中。",
                        "reference", value,
                    ))
                if field in {"story_event.world_time", "story_event.narrative_time"} and not any(
                    reference["target_type"] == "story_event"
                    for node_id in (edge["source"], edge["target"])
                    if (node := node_by_id.get(node_id))
                    for reference in node["references"]
                ):
                    issues.append(self._issue(
                        "event_condition_without_event_reference", "info", "edge", edge["id"],
                        "条件读取故事事件时间，但连线两端没有关联故事事件。",
                    ))

        for event in self.session.scalars(select(StoryEvent).where(StoryEvent.novel_id == novel_id)):
            if not event.world_time.strip() and not event.narrative_time.strip():
                issues.append(self._issue(
                    "event_without_time", "info", "event", event.id,
                    f"故事事件“{event.title}”尚未填写世界时间或叙事时间。",
                ))
            for reference in self.session.scalars(select(StoryEventReference).where(
                StoryEventReference.event_id == event.id, StoryEventReference.novel_id == novel_id,
            )):
                model = Entity if reference.target_type == "entity" else Chapter
                target = self._get_reference_target(model, reference.target_id)
                if target is None or target.novel_id != novel_id:
                    issues.append(self._issue(
                        "missing_event_reference_target", "error", "event", event.id,
                        f"故事事件“{event.title}”的关联目标已不存在或不属于当前作品。",
                        reference.target_type, reference.target_id,
                    ))

        for timeline in self.session.scalars(select(StoryTimeline).where(StoryTimeline.novel_id == novel_id)):
            scope_target: StoryEvent | Entity | None
            if timeline.kind in ("global", "parallel"):
                scope_target = None
            elif timeline.kind == "event":
                scope_target = self.session.get(StoryEvent, timeline.scope_id)
            else:
                scope_target = self.session.get(Entity, timeline.scope_id)
            if timeline.kind not in ("global", "parallel") and (scope_target is None or scope_target.novel_id != novel_id):
                issues.append(self._issue(
                    "invalid_timeline_scope", "error", "timeline", timeline.id,
                    f"时间线“{timeline.name}”的范围目标已不存在或不属于当前作品。",
                    "scope", timeline.scope_id,
                ))
            for membership in self.session.scalars(select(StoryTimelineEvent).where(
                StoryTimelineEvent.timeline_id == timeline.id, StoryTimelineEvent.novel_id == novel_id,
            )):
                timeline_event = self.session.get(StoryEvent, membership.event_id)
                if timeline_event is None or timeline_event.novel_id != novel_id:
                    issues.append(self._issue(
                        "missing_timeline_event", "error", "timeline", timeline.id,
                        f"时间线“{timeline.name}”包含不存在的故事事件。",
                        "story_event", membership.event_id,
                    ))

        for foreshadowing in self.session.scalars(select(Foreshadowing).where(Foreshadowing.novel_id == novel_id)):
            for field_name in ("setup_chapter_id", "planned_resolution_chapter_id", "actual_resolution_chapter_id"):
                chapter_id = getattr(foreshadowing, field_name)
                if chapter_id is not None:
                    chapter = self.session.get(Chapter, chapter_id)
                    if chapter is None or chapter.novel_id != novel_id:
                        issues.append(self._issue(
                            "missing_foreshadowing_chapter", "error", "foreshadowing", foreshadowing.id,
                            f"伏笔“{foreshadowing.title}”的{field_name}已不存在或不属于当前作品。",
                            "chapter", chapter_id,
                        ))
            if foreshadowing.status == "resolved" and foreshadowing.actual_resolution_chapter_id is None:
                issues.append(self._issue(
                    "resolved_foreshadowing_without_chapter", "warning", "foreshadowing", foreshadowing.id,
                    f"伏笔“{foreshadowing.title}”已标记为已回收，但没有实际回收章节。",
                ))
            for link in self.session.scalars(select(ForeshadowingLink).where(
                ForeshadowingLink.foreshadowing_id == foreshadowing.id, ForeshadowingLink.novel_id == novel_id,
            )):
                target = self._get_reference_target(_LINK_MODELS[link.target_type], link.target_id)
                if target is None or target.novel_id != novel_id:
                    issues.append(self._issue(
                        "missing_foreshadowing_link_target", "error", "foreshadowing", foreshadowing.id,
                        f"伏笔“{foreshadowing.title}”的关联目标已不存在或不属于当前作品。",
                        link.target_type, link.target_id,
                    ))

        severity_order = {"error": 0, "warning": 1, "info": 2}
        issues.sort(key=lambda issue: (severity_order[issue["severity"]], issue["source_type"], issue["source_id"], issue["code"]))
        return {
            "novel_id": novel_id,
            "issue_count": len(issues),
            "error_count": sum(issue["severity"] == "error" for issue in issues),
            "warning_count": sum(issue["severity"] == "warning" for issue in issues),
            "info_count": sum(issue["severity"] == "info" for issue in issues),
            "issues": issues,
        }

    @staticmethod
    def _condition_values(field: str, node: dict, references: list[dict], events: dict[str, StoryEvent]) -> list[object]:
        if field == "node.status":
            return [node["status"]]
        if field == "node.kind":
            return [node["kind"]]
        if field == "node.level":
            return [node["level"]]
        if field == "reference.exists":
            return [bool(references)]
        if field == "reference.target_type":
            return [reference["target_type"] for reference in references]
        if field == "reference.target_id":
            return [reference["target_id"] for reference in references]
        if field in {"story_event.world_time", "story_event.narrative_time"}:
            attribute = field.rsplit(".", 1)[1]
            return [getattr(events[reference["target_id"]], attribute) for reference in references
                    if reference["target_type"] == "story_event" and reference["target_id"] in events]
        return []

    @classmethod
    def _evaluate_condition(cls, condition: dict, node: dict, references: list[dict], events: dict[str, StoryEvent]) -> tuple[bool, str]:
        op = condition.get("op")
        if op in {"all", "any"}:
            results = [cls._evaluate_condition(item, node, references, events) for item in condition.get("items", [])]
            passed = all(result[0] for result in results) if op == "all" else any(result[0] for result in results)
            label = "全部条件" if op == "all" else "任一条件"
            return passed, f"{label}{'满足' if passed else '未满足'}。"
        if op == "not":
            passed, _ = cls._evaluate_condition(condition.get("item", {}), node, references, events)
            return not passed, f"否定条件{'满足' if not passed else '未满足'}。"
        field = condition.get("field", "")
        values = cls._condition_values(field, node, references, events)
        if op == "exists":
            passed = bool(values[0]) if field == "reference.exists" and values else bool(values)
            return passed, f"{field} {'存在' if passed else '不存在'}。"
        expected = condition.get("value")
        if op == "contains":
            passed = any(isinstance(value, str) and isinstance(expected, str) and expected in value for value in values)
        else:
            passed = any(value == expected for value in values)
        return passed, f"{field}{'匹配' if passed else '不匹配'}条件值。"

    def evaluate_conditions(self, novel_id: str) -> dict:
        self._require_novel(novel_id)
        graph = self.graph(novel_id)
        node_by_id = {node["id"]: node for node in graph["nodes"]}
        events = {event.id: event for event in self.session.scalars(select(StoryEvent).where(StoryEvent.novel_id == novel_id))}
        evaluations = []
        for edge in graph["edges"]:
            expression = edge["condition_expression"]
            if expression is None:
                evaluations.append({
                    "edge_id": edge["id"], "source": edge["source"], "target": edge["target"],
                    "has_condition": bool(edge["condition"].strip()), "satisfied": None,
                    "reason": "当前连线使用文本条件，未执行自动判断。" if edge["condition"].strip() else "当前连线没有声明式条件。",
                })
                continue
            source = node_by_id.get(edge["source"])
            if source is None:
                evaluations.append({
                    "edge_id": edge["id"], "source": edge["source"], "target": edge["target"],
                    "has_condition": True, "satisfied": None, "reason": "起点节点不存在，无法判断条件。",
                })
                continue
            try:
                parsed = self._condition_adapter.validate_python(expression).model_dump(mode="json")
                satisfied, reason = self._evaluate_condition(parsed, source, source["references"], events)
            except (TypeError, ValueError, KeyError) as error:
                satisfied, reason = None, f"声明式条件无法执行：{error}。"
            evaluations.append({
                "edge_id": edge["id"], "source": edge["source"], "target": edge["target"],
                "has_condition": True, "satisfied": satisfied, "reason": reason,
            })
        return {"novel_id": novel_id, "evaluations": evaluations}

    def create_edge(self, novel_id: str, payload: PlotEdgeCreate) -> dict:
        self._require_novel(novel_id)
        self._validate_edge_nodes(novel_id, payload.source, payload.target)
        stamp = self.now()
        edge = StoryPlotEdge(
            id=self.identifier("plot-edge"), novel_id=novel_id,
            source=payload.source, target=payload.target, kind=payload.kind,
            condition=payload.condition, condition_json=self._encode_condition(payload.condition_expression),
            revision=1, created_at=stamp, updated_at=stamp,
        )
        self.session.add(edge)
        self.session.flush()
        self.audit.record("story_plot_edge.created", "story_plot_edge", edge.id, {
            "novel_id": novel_id, "source": edge.source, "target": edge.target,
            "revision": edge.revision,
        })
        return self.edge_view(edge)

    def update_edge(self, edge_id: str, payload: PlotEdgeUpdate) -> dict:
        edge = self.get_edge(edge_id)
        self._validate_edge_nodes(edge.novel_id, payload.source, payload.target)
        self._record_edge_version(edge, "update")
        changed = self.session.execute(update(StoryPlotEdge).where(
            StoryPlotEdge.id == edge.id, StoryPlotEdge.novel_id == edge.novel_id,
            StoryPlotEdge.revision == payload.revision,
        ).values(
            source=payload.source, target=payload.target, kind=payload.kind,
            condition=payload.condition, condition_json=self._encode_condition(payload.condition_expression),
            revision=StoryPlotEdge.revision + 1,
            updated_at=self.now(),
        ).execution_options(synchronize_session=False))
        if affected_rows(changed) != 1:
            raise HTTPException(409, "剧情连线已在其他窗口更新，请重新加载后再保存。")
        self.session.flush()
        self.session.refresh(edge)
        self.audit.record("story_plot_edge.updated", "story_plot_edge", edge.id, {
            "novel_id": edge.novel_id, "source": edge.source,
            "target": edge.target, "revision": edge.revision,
        })
        return self.edge_view(edge)

    def delete_edge(self, edge_id: str, revision: int) -> StoryPlotEdgeVersion:
        edge = self.get_edge(edge_id)
        version = self._record_edge_version(edge, "delete")
        changed = self.session.execute(delete(StoryPlotEdge).where(
            StoryPlotEdge.id == edge.id, StoryPlotEdge.novel_id == edge.novel_id,
            StoryPlotEdge.revision == revision,
        ).execution_options(synchronize_session=False))
        if affected_rows(changed) != 1:
            raise HTTPException(409, "剧情连线已在其他窗口更新，请重新加载后再删除。")
        self.audit.record("story_plot_edge.deleted", "story_plot_edge", edge.id, {
            "novel_id": edge.novel_id, "revision": revision,
        })
        return version

    def _require_graph_revisions(self, novel_id: str, expected: PlotGraphRevisions) -> dict:
        before = self.graph(novel_id)
        actual = {
            field: {record["id"]: record["revision"] for record in before[collection]}
            for field, collection in [("node_revisions", "nodes"), ("edge_revisions", "edges"), ("plot_line_revisions", "plot_lines")]
        }
        if actual != expected.model_dump():
            raise HTTPException(409, "剧情图已在其他窗口变化，请重新载入后再操作。")
        return before

    def apply_line_operation(self, novel_id: str, payload: PlotLineOperationRequest) -> dict:
        before = self._require_graph_revisions(novel_id, payload.expected)
        operation = payload.operation
        version: StoryPlotLineVersion | None
        if operation.action == "create":
            saved = self.create_plot_line(novel_id, operation.value)
            inverse = {"action": "delete", "line_id": saved["id"]}
        elif operation.action == "delete":
            current = next((line for line in before["plot_lines"] if line["id"] == operation.line_id), None)
            if current is None:
                raise HTTPException(404, "本书剧情线不存在，或已被删除。")
            nodes = {node["id"]: node for node in before["nodes"]
                     if any(line["id"] == operation.line_id for line in node["plot_lines"])}
            if any(record["revision"] >= 2**53 - 1 for record in [current, *nodes.values()]):
                raise HTTPException(409, "剧情线或成员节点修订号达到上限，无法创建可撤销删除。")
            assignments = {assignment.node_id: assignment.created_at for assignment in self.session.scalars(
                select(StoryPlotNodePlotLine).where(StoryPlotNodePlotLine.plot_line_id == operation.line_id,
                                                   StoryPlotNodePlotLine.novel_id == novel_id))}
            if assignments.keys() != nodes.keys():
                raise HTTPException(409, "剧情线成员记录损坏，无法安全删除。")
            version = self.delete_plot_line(operation.line_id, current["revision"])
            members = []
            for node_id in sorted(nodes):
                node_version = self.session.scalar(select(StoryPlotNodeVersion).where(
                    StoryPlotNodeVersion.node_id == node_id, StoryPlotNodeVersion.novel_id == novel_id,
                    StoryPlotNodeVersion.revision == nodes[node_id]["revision"],
                    StoryPlotNodeVersion.source == "update",
                ))
                if node_version is None:
                    raise HTTPException(409, "剧情线成员缺少删除前版本，本轮删除已回滚。")
                members.append({"node_id": node_id, "version_id": node_version.id, "created_at": assignments[node_id]})
            snapshot = self._line_snapshot(version)
            version.snapshot_json = json.dumps(snapshot.model_dump() | {"_deleted_node_versions": members},
                                               ensure_ascii=False, separators=(",", ":"))
            inverse = {
                "action": "restore", "line_id": operation.line_id, "version_id": version.id,
                "deleted_revision": current["revision"], "members": members,
                "value": {field: current[field] for field in PlotLineCreate.model_fields},
            }
        else:
            version = self.session.scalar(select(StoryPlotLineVersion).where(
                StoryPlotLineVersion.id == operation.version_id, StoryPlotLineVersion.line_id == operation.line_id,
                StoryPlotLineVersion.novel_id == novel_id,
            ))
            if version is None:
                raise HTTPException(404, "本书剧情线删除记录不存在。")
            latest = self.session.scalar(select(StoryPlotLineVersion).where(
                StoryPlotLineVersion.line_id == operation.line_id, StoryPlotLineVersion.novel_id == novel_id,
            ).order_by(StoryPlotLineVersion.revision.desc()).limit(1))
            if (version.source != "delete" or version.revision != operation.deleted_revision
                    or latest is None or latest.id != version.id or self.session.get(StoryPlotLine, operation.line_id) is not None):
                raise HTTPException(409, "剧情线删除基线已变化，不会覆盖当前剧情线。")
            snapshot = self._line_snapshot(version)
            stored = json.loads(version.snapshot_json)
            if "_deleted_node_versions" not in stored:
                raise HTTPException(409, "该记录没有可用的会话结构凭据，请改用空线恢复。")
            index = PlotLineDeletionIndex.model_validate({"members": stored["_deleted_node_versions"]})
            value = PlotLineCreate.model_validate({field: getattr(snapshot, field) for field in PlotLineCreate.model_fields})
            if (value != operation.value or sorted(index.members, key=lambda member: member.node_id)
                    != sorted(operation.members, key=lambda member: member.node_id)):
                raise HTTPException(409, "剧情线内容或成员与本次删除不一致，无法恢复。")
            current_nodes = {node["id"]: node for node in before["nodes"]}
            recovered_nodes = []
            for member in index.members:
                node = self.session.get(StoryPlotNode, member.node_id)
                node_version = self.session.get(StoryPlotNodeVersion, member.version_id)
                if (node is None or node.novel_id != novel_id or node.revision >= 2**53 - 1
                        or node_version is None or node_version.node_id != member.node_id
                        or node_version.novel_id != novel_id or node_version.source != "update"):
                    raise HTTPException(409, "剧情线成员或其删除前版本已变化，无法恢复。")
                archive = self._snapshot_json(node_version.snapshot_json, "剧情线成员历史损坏。")
                line_ids = archive.get("plot_line_ids")
                if (archive.get("id") != member.node_id or archive.get("novel_id") != novel_id
                        or archive.get("revision") != node_version.revision or not isinstance(line_ids, list)
                        or any(not isinstance(line_id, str) for line_id in line_ids)
                        or len(line_ids) != len(set(line_ids)) or operation.line_id not in line_ids):
                    raise HTTPException(422, "剧情线成员历史身份或归属损坏。")
                if sorted(line["id"] for line in current_nodes[member.node_id]["plot_lines"]) != sorted(
                        line_id for line_id in line_ids if line_id != operation.line_id):
                    raise HTTPException(409, "剧情线成员归属已变化，无法覆盖当前归属。")
                recovered_nodes.append((node, member.created_at))
            self.restore_line(operation.line_id, operation.version_id, PlotHistoryRestore(), metadata_only=False)
            for node, created_at in recovered_nodes:
                self._save_node(node, node.revision, {})
                self.session.add(StoryPlotNodePlotLine(node_id=node.id, plot_line_id=operation.line_id,
                                                      novel_id=novel_id, created_at=created_at))
            self.audit.record("story_plot_line.members_restored", "story_plot_line", operation.line_id, {
                "novel_id": novel_id, "version_id": version.id, "node_count": len(recovered_nodes),
            })
            inverse = {"action": "delete", "line_id": operation.line_id}
        self.session.flush()
        self.session.expire_all()
        return {"graph": self.graph(novel_id), "inverse": inverse}

    def apply_edge_operation(self, novel_id: str, payload: PlotEdgeOperationRequest) -> dict:
        before = self._require_graph_revisions(novel_id, payload.expected)
        operation = payload.operation
        if operation.action == "create":
            saved = self.create_edge(novel_id, operation.value)
            inverse = {"action": "delete", "edge_id": saved["id"]}
        elif operation.action == "delete":
            current = next((edge for edge in before["edges"] if edge["id"] == operation.edge_id), None)
            if current is None:
                raise HTTPException(404, "本书剧情连线不存在，或已被删除。")
            if current["revision"] >= 2**53 - 1:
                raise HTTPException(409, "连线修订号达到上限，无法创建可撤销删除。")
            value = PlotEdgeCreate.model_validate({field: current[field] for field in PlotEdgeCreate.model_fields})
            version = self.delete_edge(operation.edge_id, current["revision"])
            inverse = {
                "action": "restore", "edge_id": operation.edge_id, "version_id": version.id,
                "deleted_revision": current["revision"], "value": value.model_dump(mode="json"),
            }
        else:
            self._check_edge_recovery(novel_id, operation)
            self.restore_edge(operation.edge_id, operation.version_id, PlotHistoryRestore())
            inverse = {"action": "delete", "edge_id": operation.edge_id}
        self.session.flush()
        return {"graph": self.graph(novel_id), "inverse": inverse}

    def _check_edge_recovery(self, novel_id: str, operation: PlotEdgeRecover) -> None:
        version = self._get_edge_version(operation.edge_id, operation.version_id)
        if version.novel_id != novel_id:
            raise HTTPException(404, "本书剧情连线历史不存在。")
        latest = self.session.scalar(select(StoryPlotEdgeVersion).where(
            StoryPlotEdgeVersion.edge_id == operation.edge_id, StoryPlotEdgeVersion.novel_id == novel_id,
        ).order_by(StoryPlotEdgeVersion.revision.desc(), StoryPlotEdgeVersion.created_at.desc(), StoryPlotEdgeVersion.id.desc()).limit(1))
        if (version.source != "delete" or version.revision != operation.deleted_revision
                or latest is None or latest.id != version.id or self.session.get(StoryPlotEdge, operation.edge_id) is not None):
            raise HTTPException(409, "连线删除基线已变化，请重新载入核对，不会覆盖当前连线。")
        snapshot = self._snapshot_json(version.snapshot_json, "剧情连线删除历史损坏。")
        try:
            value = PlotEdgeCreate.model_validate({field: snapshot[field] for field in PlotEdgeCreate.model_fields})
        except (KeyError, TypeError, ValueError) as error:
            raise HTTPException(422, "剧情连线删除历史损坏，无法恢复。") from error
        if value != operation.value:
            raise HTTPException(409, "连线删除内容与本次逆操作不符，请重新载入。")

    def apply_node_operation(self, novel_id: str, payload: PlotNodeOperationRequest) -> dict:
        before = self._require_graph_revisions(novel_id, payload.expected)
        operation = payload.operation
        if operation.action == "create":
            saved = self.create_node(novel_id, operation.value, plot_line_ids=operation.plot_line_ids)
            inverse = {"action": "delete", "node_id": saved["id"]}
        elif operation.action == "duplicate":
            source = next((node for node in before["nodes"] if node["id"] == operation.node_id), None)
            if source is None:
                raise HTTPException(404, "本书中不存在该剧情节点。")
            saved = self.duplicate_node(novel_id, operation.node_id, source["revision"])
            inverse = {"action": "delete", "node_id": saved["id"]}
        elif operation.action == "delete":
            current = next((node for node in before["nodes"] if node["id"] == operation.node_id), None)
            if current is None:
                raise HTTPException(404, "本书剧情节点不存在，或已被删除。")
            incident = [edge for edge in before["edges"] if operation.node_id in (edge["source"], edge["target"])]
            if any(record["revision"] >= 2**53 - 1 for record in [current, *incident]):
                raise HTTPException(409, "节点或连线修订号达到上限，无法创建可撤销删除。")
            snapshot = self._node_snapshot(self.get_node(operation.node_id))
            value = PlotNodeCreate.model_validate({field: snapshot[field] for field in PlotNodeCreate.model_fields})
            version, edge_versions = self.delete_node(operation.node_id, current["revision"])
            edges = []
            for edge_version in sorted(edge_versions, key=lambda item: item.edge_id):
                edge_snapshot = self._snapshot_json(edge_version.snapshot_json, "剧情连线删除历史损坏。")
                edges.append({
                    "action": "restore", "edge_id": edge_version.edge_id, "version_id": edge_version.id,
                    "deleted_revision": edge_version.revision,
                    "value": PlotEdgeCreate.model_validate({field: edge_snapshot[field] for field in PlotEdgeCreate.model_fields}).model_dump(mode="json"),
                })
            snapshot = self._snapshot_json(version.snapshot_json, "剧情节点删除历史损坏。")
            snapshot["_deleted_edge_versions"] = [{"edge_id": edge["edge_id"], "version_id": edge["version_id"]} for edge in edges]
            version.snapshot_json = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"))
            inverse = {
                "action": "restore", "node_id": operation.node_id, "version_id": version.id,
                "deleted_revision": current["revision"], "value": value.model_dump(mode="json"),
                "plot_line_ids": sorted(line["id"] for line in current["plot_lines"]), "edges": edges,
            }
        else:
            version = self._get_node_version(operation.node_id, operation.version_id)
            if version.novel_id != novel_id:
                raise HTTPException(404, "本书剧情节点历史不存在。")
            latest = self.session.scalar(select(StoryPlotNodeVersion).where(
                StoryPlotNodeVersion.node_id == operation.node_id, StoryPlotNodeVersion.novel_id == novel_id,
            ).order_by(StoryPlotNodeVersion.revision.desc(), StoryPlotNodeVersion.created_at.desc(), StoryPlotNodeVersion.id.desc()).limit(1))
            if (version.source != "delete" or version.revision != operation.deleted_revision
                    or latest is None or latest.id != version.id or self.session.get(StoryPlotNode, operation.node_id) is not None):
                raise HTTPException(409, "节点删除基线已变化，请重新载入核对，不会覆盖当前节点。")
            snapshot = self._snapshot_json(version.snapshot_json, "剧情节点删除历史损坏。")
            try:
                value = PlotNodeCreate.model_validate({field: snapshot[field] for field in PlotNodeCreate.model_fields})
            except (KeyError, TypeError, ValueError) as error:
                raise HTTPException(422, "剧情节点删除历史损坏，无法恢复。") from error
            if (value != operation.value or sorted(operation.plot_line_ids) != snapshot.get("plot_line_ids")
                    or [{"edge_id": edge.edge_id, "version_id": edge.version_id} for edge in sorted(operation.edges, key=lambda item: item.edge_id)]
                    != snapshot.get("_deleted_edge_versions")):
                raise HTTPException(409, "节点删除内容或关联连线与本次逆操作不符，请重新载入。")
            for edge in operation.edges:
                self._check_edge_recovery(novel_id, edge)
                if operation.node_id not in (edge.value.source, edge.value.target):
                    raise HTTPException(409, "恢复连线不属于本次节点删除。")
            self.restore_node(operation.node_id, operation.version_id, PlotHistoryRestore())
            for edge in operation.edges:
                self.restore_edge(edge.edge_id, edge.version_id, PlotHistoryRestore())
            inverse = {"action": "delete", "node_id": operation.node_id}
        self.session.flush()
        self.session.expire_all()
        return {"graph": self.graph(novel_id), "inverse": inverse}
