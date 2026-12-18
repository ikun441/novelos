"""Transactional directed story plot graph persistence."""
import json

from fastapi import HTTPException
from pydantic import TypeAdapter
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from backend.app.models import Chapter, Entity, Foreshadowing, Novel, StoryEvent, StoryPlotEdge, StoryPlotNode, StoryPlotNodeReference, StoryTimeline
from backend.app.repositories.writing import AuditRepository, record_values
from backend.app.schemas.plot import PlotCondition, PlotEdgeCreate, PlotEdgeUpdate, PlotNodeCreate, PlotNodePosition, PlotNodeReferenceInput, PlotNodeUpdate


REFERENCE_MODELS = {
    "entity": Entity,
    "chapter": Chapter,
    "story_event": StoryEvent,
    "timeline": StoryTimeline,
    "foreshadowing": Foreshadowing,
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

    def _validate_references(self, novel_id: str, references: list[PlotNodeReferenceInput]) -> None:
        seen = set()
        for reference in references:
            key = (reference.target_type, reference.target_id)
            if key in seen:
                raise HTTPException(422, "剧情节点不能重复关联同一个目标。")
            seen.add(key)
            model = REFERENCE_MODELS[reference.target_type]
            target = self.session.get(model, reference.target_id)
            if target is None or target.novel_id != novel_id:
                raise HTTPException(422, "剧情节点关联目标不存在，或不属于当前作品。")

    def _replace_references(self, node: StoryPlotNode, references: list[PlotNodeReferenceInput]) -> None:
        self._validate_references(node.novel_id, references)
        self.session.execute(delete(StoryPlotNodeReference).where(
            StoryPlotNodeReference.node_id == node.id,
            StoryPlotNodeReference.novel_id == node.novel_id,
        ))
        stamp = self.now()
        for reference in references:
            self.session.add(StoryPlotNodeReference(
                id=self.identifier("plot-reference"), node_id=node.id, novel_id=node.novel_id,
                target_type=reference.target_type, target_id=reference.target_id,
                relation=reference.relation, evidence=reference.evidence,
                created_at=stamp, updated_at=stamp,
            ))

    def _reference_view(self, reference: StoryPlotNodeReference) -> dict:
        target = self.session.get(REFERENCE_MODELS[reference.target_type], reference.target_id)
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
        return record_values(reference) | {"target_name": target_name, "target_kind": target_kind}

    def node_view(self, node: StoryPlotNode) -> dict:
        result = record_values(node)
        result.pop("position_json")
        result["position"] = self._decode_position(node).model_dump(mode="json")
        references = self.session.scalars(select(StoryPlotNodeReference).where(
            StoryPlotNodeReference.node_id == node.id,
            StoryPlotNodeReference.novel_id == node.novel_id,
        ).order_by(StoryPlotNodeReference.target_type, StoryPlotNodeReference.target_id))
        result["references"] = [self._reference_view(reference) for reference in references]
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
        result["condition_expression"] = (
            self._decode_condition(edge).model_dump(mode="json")
            if edge.condition_json else None
        )
        return result

    def graph(self, novel_id: str) -> dict:
        self._require_novel(novel_id)
        nodes = self.session.scalars(select(StoryPlotNode).where(
            StoryPlotNode.novel_id == novel_id,
        ).order_by(StoryPlotNode.level, StoryPlotNode.updated_at, StoryPlotNode.id))
        edges = self.session.scalars(select(StoryPlotEdge).where(
            StoryPlotEdge.novel_id == novel_id,
        ).order_by(StoryPlotEdge.updated_at, StoryPlotEdge.id))
        return {
            "novel_id": novel_id,
            "nodes": [self.node_view(node) for node in nodes],
            "edges": [self.edge_view(edge) for edge in edges],
        }

    def list_nodes(self, novel_id: str) -> list[dict]:
        return self.graph(novel_id)["nodes"]

    def create_node(self, novel_id: str, payload: PlotNodeCreate) -> dict:
        self._require_novel(novel_id)
        self._validate_references(novel_id, payload.references)
        stamp = self.now()
        node = StoryPlotNode(
            id=self.identifier("plot-node"), novel_id=novel_id,
            title=payload.title, summary=payload.summary, kind=payload.kind,
            level=payload.level, position_json=self._encode_position(payload.position),
            status=payload.status, revision=1, created_at=stamp, updated_at=stamp,
        )
        self.session.add(node)
        self.session.flush()
        self._replace_references(node, payload.references)
        self.audit.record("story_plot_node.created", "story_plot_node", node.id, {
            "novel_id": novel_id, "revision": node.revision,
        })
        return self.node_view(node)

    def update_node(self, node_id: str, payload: PlotNodeUpdate) -> dict:
        node = self.get_node(node_id)
        changed = self.session.execute(update(StoryPlotNode).where(
            StoryPlotNode.id == node.id, StoryPlotNode.novel_id == node.novel_id,
            StoryPlotNode.revision == payload.revision,
        ).values(
            title=payload.title, summary=payload.summary, kind=payload.kind,
            level=payload.level, position_json=self._encode_position(payload.position),
            status=payload.status, revision=StoryPlotNode.revision + 1,
            updated_at=self.now(),
        ).execution_options(synchronize_session=False))
        if changed.rowcount != 1:
            raise HTTPException(409, "剧情节点已在其他窗口更新，请重新加载后再保存。")
        self.session.flush()
        self.session.refresh(node)
        self._replace_references(node, payload.references)
        self.session.flush()
        self.audit.record("story_plot_node.updated", "story_plot_node", node.id, {
            "novel_id": node.novel_id, "revision": node.revision,
        })
        return self.node_view(node)

    def delete_node(self, node_id: str, revision: int) -> None:
        node = self.get_node(node_id)
        incident_edges = list(self.session.scalars(select(StoryPlotEdge).where(
            StoryPlotEdge.novel_id == node.novel_id,
            (StoryPlotEdge.source == node.id) | (StoryPlotEdge.target == node.id),
        )))
        changed = self.session.execute(delete(StoryPlotNode).where(
            StoryPlotNode.id == node.id, StoryPlotNode.novel_id == node.novel_id,
            StoryPlotNode.revision == revision,
        ).execution_options(synchronize_session=False))
        if changed.rowcount != 1:
            raise HTTPException(409, "剧情节点已在其他窗口更新，请重新加载后再删除。")
        for edge in incident_edges:
            self.audit.record("story_plot_edge.deleted_with_node", "story_plot_edge", edge.id, {
                "novel_id": node.novel_id, "node_id": node.id,
            })
        self.audit.record("story_plot_node.deleted", "story_plot_node", node.id, {
            "novel_id": node.novel_id, "revision": revision,
            "deleted_edge_count": len(incident_edges),
        })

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
        outgoing = {node_id: [] for node_id in node_ids}
        incoming = {node_id: [] for node_id in node_ids}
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
        changed = self.session.execute(update(StoryPlotEdge).where(
            StoryPlotEdge.id == edge.id, StoryPlotEdge.novel_id == edge.novel_id,
            StoryPlotEdge.revision == payload.revision,
        ).values(
            source=payload.source, target=payload.target, kind=payload.kind,
            condition=payload.condition, condition_json=self._encode_condition(payload.condition_expression),
            revision=StoryPlotEdge.revision + 1,
            updated_at=self.now(),
        ).execution_options(synchronize_session=False))
        if changed.rowcount != 1:
            raise HTTPException(409, "剧情连线已在其他窗口更新，请重新加载后再保存。")
        self.session.flush()
        self.session.refresh(edge)
        self.audit.record("story_plot_edge.updated", "story_plot_edge", edge.id, {
            "novel_id": edge.novel_id, "source": edge.source,
            "target": edge.target, "revision": edge.revision,
        })
        return self.edge_view(edge)

    def delete_edge(self, edge_id: str, revision: int) -> None:
        edge = self.get_edge(edge_id)
        changed = self.session.execute(delete(StoryPlotEdge).where(
            StoryPlotEdge.id == edge.id, StoryPlotEdge.novel_id == edge.novel_id,
            StoryPlotEdge.revision == revision,
        ).execution_options(synchronize_session=False))
        if changed.rowcount != 1:
            raise HTTPException(409, "剧情连线已在其他窗口更新，请重新加载后再删除。")
        self.audit.record("story_plot_edge.deleted", "story_plot_edge", edge.id, {
            "novel_id": edge.novel_id, "revision": revision,
        })
