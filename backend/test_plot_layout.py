import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import main
from backend.app.repositories.writing import AuditRepository


class PlotGraphLayoutTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        for target, value in [
            ("backend.main.DATABASE", Path(directory.name) / "plot-layout.sqlite3"),
            ("backend.app.core.secrets.LOCAL_ENV_FILE", Path(directory.name) / ".env.local"),
        ]:
            change = patch(target, value)
            change.start()
            self.addCleanup(change.stop)
        environment = patch.dict(os.environ, {
            "OPENAI_API_KEY": "", "OPENAI_BASE_URL": "",
            "OPENAI_MODEL": "", "OPENAI_API_FORMAT": "",
        })
        environment.start()
        self.addCleanup(environment.stop)
        self.client = TestClient(main.app, raise_server_exceptions=False)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        response = self.client.post("/api/novels", json={"title": "剧情布局测试作品"})
        self.assertEqual(response.status_code, 201, response.text)
        self.novel_id = response.json()["id"]

    def create_node(self, title, position=None):
        return self.client.post(f"/api/novels/{self.novel_id}/plot-nodes", json={
            "title": title, "position": position or {"x": 10, "y": 10},
        }).json()

    def create_edge(self, source, target):
        response = self.client.post(f"/api/novels/{self.novel_id}/plot-edges", json={
            "source": source, "target": target,
        })
        self.assertEqual(response.status_code, 201, response.text)

    def layout(self, nodes, expected=200):
        response = self.client.put(f"/api/novels/{self.novel_id}/plot-graph/layout", json={
            "algorithm": "layered",
            "node_revisions": {node["id"]: node["revision"] for node in nodes},
        })
        self.assertEqual(response.status_code, expected, response.text)
        return response

    def test_layout_handles_cycles_and_disconnected_components(self):
        first = self.create_node("环路甲")
        second = self.create_node("环路乙")
        downstream = self.create_node("后续")
        isolated = self.create_node("独立支线")
        self.create_edge(first["id"], second["id"])
        self.create_edge(second["id"], first["id"])
        self.create_edge(second["id"], downstream["id"])

        response = self.layout([first, second, downstream, isolated])
        graph = response.json()
        nodes = {node["title"]: node for node in graph["nodes"]}
        self.assertEqual(response.status_code, 200)
        self.assertEqual(nodes["环路甲"]["position"]["x"], nodes["环路乙"]["position"]["x"])
        self.assertGreater(nodes["后续"]["position"]["x"], nodes["环路乙"]["position"]["x"])
        self.assertEqual(nodes["独立支线"]["position"]["x"], 12)
        self.assertTrue(all(node["revision"] == 2 for node in graph["nodes"]))

    def test_layout_rejects_missing_extra_and_stale_revisions_without_partial_write(self):
        first = self.create_node("节点甲")
        second = self.create_node("节点乙", {"x": 80, "y": 80})
        stale_manifest = {first["id"]: first["revision"], second["id"]: second["revision"]}

        missing = self.client.put(f"/api/novels/{self.novel_id}/plot-graph/layout", json={"node_revisions": {first["id"]: first["revision"]}})
        extra = self.client.put(f"/api/novels/{self.novel_id}/plot-graph/layout", json={"node_revisions": stale_manifest | {"foreign-node": 1}})
        self.assertEqual((missing.status_code, extra.status_code), (409, 409))

        changed = self.client.put(f"/api/plot-nodes/{first['id']}", json={
            "title": first["title"], "summary": first["summary"],
            "kind": first["kind"], "level": first["level"],
            "status": first["status"], "position": {"x": 35, "y": 40},
            "references": [], "revision": first["revision"],
        }).json()
        stale_manifest[first["id"]] = first["revision"]
        stale = self.client.put(f"/api/novels/{self.novel_id}/plot-graph/layout", json={"node_revisions": stale_manifest})
        self.assertEqual(stale.status_code, 409, stale.text)
        current = self.client.get(f"/api/novels/{self.novel_id}/plot-graph").json()
        current_by_id = {node["id"]: node for node in current["nodes"]}
        self.assertEqual(current_by_id[first["id"]]["position"], changed["position"])
        self.assertEqual(current_by_id[second["id"]]["position"], second["position"])
        self.assertEqual(current_by_id[second["id"]]["revision"], second["revision"])

    def test_layout_rolls_back_all_nodes_when_audit_fails(self):
        nodes = [self.create_node("节点甲"), self.create_node("节点乙", {"x": 80, "y": 80})]
        original = AuditRepository.record

        def fail_layout_audit(repository, action, *arguments, **keywords):
            if action == "story_plot_graph.layout":
                raise RuntimeError("audit write failed")
            return original(repository, action, *arguments, **keywords)

        with patch.object(AuditRepository, "record", fail_layout_audit):
            response = self.layout(nodes, expected=500)
        self.assertEqual(response.status_code, 500)
        current = self.client.get(f"/api/novels/{self.novel_id}/plot-graph").json()
        current_by_id = {node["id"]: node for node in current["nodes"]}
        for node in nodes:
            self.assertEqual(current_by_id[node["id"]]["position"], node["position"])
            self.assertEqual(current_by_id[node["id"]]["revision"], node["revision"])

    def test_empty_graph_layout_is_valid(self):
        response = self.layout([])
        self.assertEqual(response.json()["nodes"], [])
        self.assertEqual(response.json()["edges"], [])

    def test_position_updates_restore_all_positions_and_increment_changed_revisions(self):
        first = self.create_node("节点甲", {"x": 10, "y": 20})
        second = self.create_node("节点乙", {"x": 30, "y": 40})
        response = self.client.put(f"/api/novels/{self.novel_id}/plot-graph/positions", json={
            "node_revisions": {first["id"]: first["revision"], second["id"]: second["revision"]},
            "positions": {first["id"]: {"x": 100, "y": 200}, second["id"]: second["position"]},
        })
        self.assertEqual(response.status_code, 200, response.text)
        current = {node["id"]: node for node in response.json()["nodes"]}
        self.assertEqual(current[first["id"]]["position"], {"x": 100, "y": 200})
        self.assertEqual(current[first["id"]]["revision"], first["revision"] + 1)
        self.assertEqual(current[second["id"]]["revision"], second["revision"])

    def test_position_update_rejects_mismatched_ids_and_stale_revisions(self):
        first = self.create_node("节点甲")
        second = self.create_node("节点乙")
        base = {
            "node_revisions": {first["id"]: first["revision"], second["id"]: second["revision"]},
            "positions": {first["id"]: {"x": 10, "y": 10}, second["id"]: {"x": 20, "y": 20}},
        }
        mismatched = dict(base, positions={first["id"]: {"x": 10, "y": 10}})
        invalid = self.client.put(f"/api/novels/{self.novel_id}/plot-graph/positions", json=mismatched)
        self.assertEqual(invalid.status_code, 422, invalid.text)

        edited = self.client.put(f"/api/plot-nodes/{first['id']}", json={
            "title": first["title"], "summary": first["summary"],
            "kind": first["kind"], "level": first["level"],
            "status": first["status"], "position": {"x": 75, "y": 80},
            "references": [], "revision": first["revision"],
        })
        self.assertEqual(edited.status_code, 200, edited.text)
        stale = self.client.put(f"/api/novels/{self.novel_id}/plot-graph/positions", json=base)
        self.assertEqual(stale.status_code, 409, stale.text)
        current = {node["id"]: node for node in self.client.get(f"/api/novels/{self.novel_id}/plot-graph").json()["nodes"]}
        self.assertEqual(current[first["id"]]["position"], edited.json()["position"])
        self.assertEqual(current[second["id"]]["position"], second["position"])

    def test_position_update_rolls_back_all_nodes_when_audit_fails(self):
        nodes = [self.create_node("节点甲"), self.create_node("节点乙", {"x": 80, "y": 80})]
        payload = {
            "node_revisions": {node["id"]: node["revision"] for node in nodes},
            "positions": {node["id"]: {"x": index * 100, "y": index * 150} for index, node in enumerate(nodes, start=1)},
        }
        original = AuditRepository.record

        def fail_positions_audit(repository, action, *arguments, **keywords):
            if action == "story_plot_graph.positions_restored":
                raise RuntimeError("audit write failed")
            return original(repository, action, *arguments, **keywords)

        with patch.object(AuditRepository, "record", fail_positions_audit):
            response = self.client.put(f"/api/novels/{self.novel_id}/plot-graph/positions", json=payload)
        self.assertEqual(response.status_code, 500)
        current = {node["id"]: node for node in self.client.get(f"/api/novels/{self.novel_id}/plot-graph").json()["nodes"]}
        for node in nodes:
            self.assertEqual(current[node["id"]]["position"], node["position"])
            self.assertEqual(current[node["id"]]["revision"], node["revision"])

    def test_position_restore_round_trip_preserves_content_and_edges(self):
        nodes = [self.create_node("节点甲"), self.create_node("节点乙", {"x": 80, "y": 80})]
        self.create_edge(nodes[0]["id"], nodes[1]["id"])
        before = self.client.get(f"/api/novels/{self.novel_id}/plot-graph").json()
        laid_out = self.layout(nodes).json()
        original_positions = {node["id"]: node["position"] for node in nodes}
        layout_positions = {node["id"]: node["position"] for node in laid_out["nodes"]}
        current = laid_out
        for positions in (original_positions, layout_positions):
            response = self.client.put(f"/api/novels/{self.novel_id}/plot-graph/positions", json={
                "node_revisions": {node["id"]: node["revision"] for node in current["nodes"]},
                "positions": positions,
            })
            self.assertEqual(response.status_code, 200, response.text)
            current = response.json()
            self.assertEqual(current["edges"], before["edges"])
            self.assertEqual({node["id"]: node["position"] for node in current["nodes"]}, positions)
            original_by_id = {node["id"]: node for node in before["nodes"]}
            for node in current["nodes"]:
                for field in ("title", "summary", "kind", "level", "status", "references"):
                    self.assertEqual(node[field], original_by_id[node["id"]][field])

    def test_positions_require_complete_manifest_and_same_novel(self):
        node = self.create_node("节点甲")
        other_novel = self.client.post("/api/novels", json={"title": "另一作品"}).json()["id"]
        payload = {"node_revisions": {node["id"]: node["revision"]}, "positions": {node["id"]: {"x": 80, "y": 80}}}
        for novel_id, body in ((self.novel_id, {"node_revisions": {}, "positions": {}}), (other_novel, payload)):
            response = self.client.put(f"/api/novels/{novel_id}/plot-graph/positions", json=body)
            self.assertEqual(response.status_code, 409, response.text)
        missing = self.client.put("/api/novels/missing/plot-graph/positions", json=payload)
        self.assertEqual(missing.status_code, 404, missing.text)
        current = self.client.get(f"/api/plot-nodes/{node['id']}").json()
        self.assertEqual(current["position"], node["position"])
        self.assertEqual(current["revision"], node["revision"])

    def test_positions_accept_empty_and_noop_without_revision_change(self):
        empty = self.client.put(f"/api/novels/{self.novel_id}/plot-graph/positions", json={"node_revisions": {}, "positions": {}})
        self.assertEqual(empty.status_code, 200, empty.text)
        self.assertEqual(empty.json()["nodes"], [])
        node = self.create_node("不移动")
        response = self.client.put(f"/api/novels/{self.novel_id}/plot-graph/positions", json={
            "node_revisions": {node["id"]: node["revision"]}, "positions": {node["id"]: node["position"]},
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["nodes"][0], node)
