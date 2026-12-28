"""Directed story plot graph CRUD routes."""
from fastapi import APIRouter, Query
from fastapi.responses import Response

from backend.app.schemas.plot import (
    PlotConsistencyReport, PlotEdgeCreate, PlotEdgeRecord, PlotEdgeUpdate, PlotGraphAnalysis, PlotGraphEvaluationReport, PlotGraphRecord,
    PlotGraphLayout, PlotGraphPositions, PlotLevelsRecord, PlotLevelsUpdate, PlotLineCreate, PlotLineRecord, PlotLineUpdate, PlotLineVersionRecord, PlotLineDeletedRecord,
    PlotDeletedRecord, PlotHistoryRestore, PlotLineHistoryRestore, PlotNodeCreate, PlotNodeDuplicate, PlotNodePlotLinesUpdate, PlotNodeRecord, PlotNodeUpdate,
    PlotNodeVersionRecord, PlotEdgeVersionRecord,
)

from backend.app.schemas.plot_operations import PlotEdgeOperationRequest, PlotEdgeOperationResult, PlotLineOperationRequest, PlotLineOperationResult, PlotNodeOperationRequest, PlotNodeOperationResult


def plot_router(unit_of_work_factory):
    router = APIRouter(tags=["Story plot graph"])

    @router.get("/api/novels/{novel_id}/plot-levels", response_model=PlotLevelsRecord)
    def get_plot_levels(novel_id: str):
        with unit_of_work_factory() as work:
            return work.plot.get_plot_levels(novel_id)

    @router.put("/api/novels/{novel_id}/plot-levels", response_model=PlotLevelsRecord)
    def save_plot_levels(novel_id: str, payload: PlotLevelsUpdate):
        with unit_of_work_factory() as work:
            return work.plot.save_plot_levels(novel_id, payload)

    @router.get("/api/novels/{novel_id}/plot-graph", response_model=PlotGraphRecord)
    def get_plot_graph(novel_id: str):
        with unit_of_work_factory() as work:
            return work.plot.graph(novel_id)

    @router.post("/api/novels/{novel_id}/plot-graph/edge-operations", response_model=PlotEdgeOperationResult)
    def apply_plot_edge_operation(novel_id: str, payload: PlotEdgeOperationRequest):
        with unit_of_work_factory() as work:
            work.session.connection().exec_driver_sql("BEGIN IMMEDIATE")
            return work.plot.apply_edge_operation(novel_id, payload)

    @router.post("/api/novels/{novel_id}/plot-graph/node-operations", response_model=PlotNodeOperationResult)
    def apply_plot_node_operation(novel_id: str, payload: PlotNodeOperationRequest):
        with unit_of_work_factory() as work:
            work.session.connection().exec_driver_sql("BEGIN IMMEDIATE")
            return work.plot.apply_node_operation(novel_id, payload)

    @router.post("/api/novels/{novel_id}/plot-graph/line-operations", response_model=PlotLineOperationResult)
    def apply_plot_line_operation(novel_id: str, payload: PlotLineOperationRequest):
        with unit_of_work_factory() as work:
            work.session.connection().exec_driver_sql("BEGIN IMMEDIATE")
            return work.plot.apply_line_operation(novel_id, payload)

    @router.get("/api/novels/{novel_id}/plot-graph/deleted-history", response_model=list[PlotDeletedRecord])
    def list_deleted_plot_history(novel_id: str):
        with unit_of_work_factory() as work:
            return work.plot.list_deleted_history(novel_id)

    @router.get("/api/novels/{novel_id}/plot-lines", response_model=list[PlotLineRecord])
    def list_plot_lines(novel_id: str):
        with unit_of_work_factory() as work:
            return work.plot.list_plot_lines(novel_id)

    @router.get("/api/novels/{novel_id}/plot-lines/deleted-history", response_model=list[PlotLineDeletedRecord])
    def list_deleted_plot_lines(novel_id: str):
        with unit_of_work_factory() as work:
            return work.plot.list_deleted_lines(novel_id)

    @router.get("/api/plot-lines/{plot_line_id}/history", response_model=list[PlotLineVersionRecord])
    def list_plot_line_history(plot_line_id: str):
        with unit_of_work_factory() as work:
            return work.plot.list_line_history(plot_line_id)

    @router.post("/api/plot-lines/{plot_line_id}/history/{version_id}/restore", response_model=PlotLineRecord)
    def restore_plot_line(plot_line_id: str, version_id: str, payload: PlotLineHistoryRestore):
        with unit_of_work_factory() as work:
            work.session.connection().exec_driver_sql("BEGIN IMMEDIATE")
            return work.plot.restore_line(plot_line_id, version_id, payload)

    @router.post("/api/novels/{novel_id}/plot-lines", status_code=201, response_model=PlotLineRecord)
    def create_plot_line(novel_id: str, payload: PlotLineCreate):
        with unit_of_work_factory() as work:
            return work.plot.create_plot_line(novel_id, payload)

    @router.put("/api/plot-lines/{plot_line_id}", response_model=PlotLineRecord)
    def update_plot_line(plot_line_id: str, payload: PlotLineUpdate):
        with unit_of_work_factory() as work:
            work.session.connection().exec_driver_sql("BEGIN IMMEDIATE")
            return work.plot.update_plot_line(plot_line_id, payload)

    @router.delete("/api/plot-lines/{plot_line_id}", status_code=204)
    def delete_plot_line(plot_line_id: str, revision: int = Query(ge=1)):
        with unit_of_work_factory() as work:
            work.session.connection().exec_driver_sql("BEGIN IMMEDIATE")
            work.plot.delete_plot_line(plot_line_id, revision)
        return Response(status_code=204)

    @router.put("/api/novels/{novel_id}/plot-graph/layout", response_model=PlotGraphRecord)
    def layout_plot_graph(novel_id: str, payload: PlotGraphLayout):
        with unit_of_work_factory() as work:
            return work.plot.layout(novel_id, payload)

    @router.put("/api/novels/{novel_id}/plot-graph/positions", response_model=PlotGraphRecord)
    def update_plot_graph_positions(novel_id: str, payload: PlotGraphPositions):
        with unit_of_work_factory() as work:
            return work.plot.update_positions(novel_id, payload)

    @router.get("/api/novels/{novel_id}/plot-graph/analysis", response_model=PlotGraphAnalysis)
    def analyze_plot_graph(novel_id: str):
        with unit_of_work_factory() as work:
            return work.plot.analysis(novel_id)

    @router.get("/api/novels/{novel_id}/plot-graph/consistency", response_model=PlotConsistencyReport)
    def check_plot_consistency(novel_id: str):
        with unit_of_work_factory() as work:
            return work.plot.consistency(novel_id)

    @router.get("/api/novels/{novel_id}/plot-graph/evaluation", response_model=PlotGraphEvaluationReport)
    def evaluate_plot_conditions(novel_id: str):
        with unit_of_work_factory() as work:
            return work.plot.evaluate_conditions(novel_id)

    @router.get("/api/novels/{novel_id}/plot-nodes", response_model=list[PlotNodeRecord])
    def list_plot_nodes(novel_id: str):
        with unit_of_work_factory() as work:
            return work.plot.list_nodes(novel_id)

    @router.post("/api/novels/{novel_id}/plot-nodes", status_code=201, response_model=PlotNodeRecord)
    def create_plot_node(novel_id: str, payload: PlotNodeCreate):
        with unit_of_work_factory() as work:
            return work.plot.create_node(novel_id, payload)

    @router.post("/api/novels/{novel_id}/plot-nodes/{node_id}/duplicate", status_code=201, response_model=PlotNodeRecord)
    def duplicate_plot_node(novel_id: str, node_id: str, payload: PlotNodeDuplicate):
        with unit_of_work_factory() as work:
            work.session.connection().exec_driver_sql("BEGIN IMMEDIATE")
            return work.plot.duplicate_node(novel_id, node_id, payload.revision)

    @router.get("/api/plot-nodes/{node_id}", response_model=PlotNodeRecord)
    def get_plot_node(node_id: str):
        with unit_of_work_factory() as work:
            return work.plot.node_view(work.plot.get_node(node_id))

    @router.get("/api/plot-nodes/{node_id}/history", response_model=list[PlotNodeVersionRecord])
    def list_plot_node_history(node_id: str):
        with unit_of_work_factory() as work:
            return work.plot.list_node_history(node_id)

    @router.post("/api/plot-nodes/{node_id}/history/{version_id}/restore", response_model=PlotNodeRecord)
    def restore_plot_node(node_id: str, version_id: str, payload: PlotHistoryRestore):
        with unit_of_work_factory() as work:
            return work.plot.restore_node(node_id, version_id, payload)

    @router.put("/api/plot-nodes/{node_id}/plot-lines", response_model=PlotNodeRecord)
    def update_plot_node_lines(node_id: str, payload: PlotNodePlotLinesUpdate):
        with unit_of_work_factory() as work:
            return work.plot.update_node_plot_lines(node_id, payload)

    @router.put("/api/plot-nodes/{node_id}", response_model=PlotNodeRecord)
    def update_plot_node(node_id: str, payload: PlotNodeUpdate):
        with unit_of_work_factory() as work:
            return work.plot.update_node(node_id, payload)

    @router.delete("/api/plot-nodes/{node_id}", status_code=204)
    def delete_plot_node(node_id: str, revision: int = Query(ge=1)):
        with unit_of_work_factory() as work:
            work.plot.delete_node(node_id, revision)
        return Response(status_code=204)

    @router.get("/api/novels/{novel_id}/plot-edges", response_model=list[PlotEdgeRecord])
    def list_plot_edges(novel_id: str):
        with unit_of_work_factory() as work:
            return work.plot.list_edges(novel_id)

    @router.post("/api/novels/{novel_id}/plot-edges", status_code=201, response_model=PlotEdgeRecord)
    def create_plot_edge(novel_id: str, payload: PlotEdgeCreate):
        with unit_of_work_factory() as work:
            return work.plot.create_edge(novel_id, payload)

    @router.get("/api/plot-edges/{edge_id}", response_model=PlotEdgeRecord)
    def get_plot_edge(edge_id: str):
        with unit_of_work_factory() as work:
            return work.plot.edge_view(work.plot.get_edge(edge_id))

    @router.get("/api/plot-edges/{edge_id}/history", response_model=list[PlotEdgeVersionRecord])
    def list_plot_edge_history(edge_id: str):
        with unit_of_work_factory() as work:
            return work.plot.list_edge_history(edge_id)

    @router.post("/api/plot-edges/{edge_id}/history/{version_id}/restore", response_model=PlotEdgeRecord)
    def restore_plot_edge(edge_id: str, version_id: str, payload: PlotHistoryRestore):
        with unit_of_work_factory() as work:
            return work.plot.restore_edge(edge_id, version_id, payload)

    @router.put("/api/plot-edges/{edge_id}", response_model=PlotEdgeRecord)
    def update_plot_edge(edge_id: str, payload: PlotEdgeUpdate):
        with unit_of_work_factory() as work:
            return work.plot.update_edge(edge_id, payload)

    @router.delete("/api/plot-edges/{edge_id}", status_code=204)
    def delete_plot_edge(edge_id: str, revision: int = Query(ge=1)):
        with unit_of_work_factory() as work:
            work.plot.delete_edge(edge_id, revision)
        return Response(status_code=204)

    return router
