import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import main


class PlotLineApiTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        for target, value in [
            ("backend.main.DATABASE", Path(directory.name) / "plot-lines.sqlite3"),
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
        first = self.client.post("/api/novels", json={"title": "剧情线测试甲"})
        second = self.client.post("/api/novels", json={"title": "剧情线测试乙"})
        self.assertEqual((first.status_code, second.status_code), (201, 201))
        self.novel_id = first.json()["id"]
        self.other_novel_id = second.json()["id"]

    def create_line(self, novel_id, name):
        response = self.client.post(f"/api/novels/{novel_id}/plot-lines", json={"name": name})
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def create_node(self, novel_id, title):
        response = self.client.post(f"/api/novels/{novel_id}/plot-nodes", json={"title": title})
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def assign_lines(self, node, line_ids, expected=200):
        response = self.client.put(f"/api/plot-nodes/{node['id']}/plot-lines", json={
            "revision": node["revision"], "plot_line_ids": line_ids,
        })
        self.assertEqual(response.status_code, expected, response.text)
        return response

    def test_nodes_can_belong_to_multiple_project_scoped_plot_lines(self):
        first_line = self.create_line(self.novel_id, "人物线")
        second_line = self.create_line(self.novel_id, "悬疑线")
        foreign_line = self.create_line(self.other_novel_id, "其他作品线")
        node = self.create_node(self.novel_id, "线索揭示")

        assigned = self.assign_lines(node, [first_line["id"], second_line["id"]]).json()
        self.assertEqual(assigned["revision"], node["revision"] + 1)
        self.assertEqual({line["id"] for line in assigned["plot_lines"]}, {first_line["id"], second_line["id"]})

        graph = self.client.get(f"/api/novels/{self.novel_id}/plot-graph").json()
        self.assertEqual({line["id"] for line in graph["plot_lines"]}, {first_line["id"], second_line["id"]})
        self.assertEqual({line["id"] for line in graph["nodes"][0]["plot_lines"]}, {first_line["id"], second_line["id"]})

        rejected = self.assign_lines(assigned, [foreign_line["id"]], expected=422)
        self.assertEqual(
            self.client.get(f"/api/plot-nodes/{node['id']}").json()["revision"],
            assigned["revision"],
        )
        self.assertIn("当前作品", rejected.json()["detail"])

    def test_membership_updates_check_revision_and_duplicate_lines(self):
        line = self.create_line(self.novel_id, "主线")
        node = self.create_node(self.novel_id, "起点")
        duplicate = self.client.put(f"/api/plot-nodes/{node['id']}/plot-lines", json={
            "revision": node["revision"],
            "plot_line_ids": [line["id"], line["id"]],
        })
        self.assertEqual(duplicate.status_code, 422)
        self.assign_lines(node, [line["id"]])
        stale = self.assign_lines(node, [], expected=409)
        self.assertIn("重新加载", stale.json()["detail"])

    def test_deleting_line_clears_membership_and_advances_node_revision(self):
        line = self.create_line(self.novel_id, "待删除支线")
        node = self.create_node(self.novel_id, "支线节点")
        assigned = self.assign_lines(node, [line["id"]]).json()

        deleted = self.client.delete(f"/api/plot-lines/{line['id']}?revision={line['revision']}")
        current = self.client.get(f"/api/plot-nodes/{node['id']}").json()
        self.assertEqual(deleted.status_code, 204)
        self.assertEqual(current["plot_lines"], [])
        self.assertEqual(current["revision"], assigned["revision"] + 1)

    def test_stale_plot_line_edits_are_rejected(self):
        line = self.create_line(self.novel_id, "初始名称")
        updated = self.client.put(f"/api/plot-lines/{line['id']}", json={
            "name": "更新名称", "kind": line["kind"],
            "description": line["description"], "color": line["color"],
            "position": line["position"], "revision": line["revision"],
        })
        self.assertEqual(updated.status_code, 200, updated.text)
        stale = self.client.put(f"/api/plot-lines/{line['id']}", json={
            "name": "过期写入", "kind": line["kind"],
            "description": line["description"], "color": line["color"],
            "position": line["position"], "revision": line["revision"],
        })
        self.assertEqual(stale.status_code, 409, stale.text)
        self.assertEqual(self.client.get(f"/api/novels/{self.novel_id}/plot-lines").json()[0]["name"], "更新名称")


if __name__ == "__main__":
    unittest.main()
