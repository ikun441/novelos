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
