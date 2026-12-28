import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from backend import test_plot_line_history


class PlotLineHistoryGuardTests(unittest.TestCase):
    def setUp(self):
        self.fixture = test_plot_line_history.PlotLineHistoryTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.request = self.fixture.request
        self.url = self.fixture.url

    def prepare_deleted(self):
        self.fixture.delete()
        return self.fixture.deleted()[0]

    def guarded_restore(self, version, expected=200, token=None):
        return self.request("POST", self.url + f"/history/{version['id']}/restore", expected,
                            json={"expected_deleted_version_id": token or version["id"]})

    def test_guarded_deleted_restore_keeps_empty_membership(self):
        node = self.fixture.api.node
        assigned = self.request("PUT", f"/api/plot-nodes/{node['id']}/plot-lines",
                                json={"revision": node["revision"], "plot_line_ids": [self.fixture.line["id"]]})
        version = self.prepare_deleted()
        before = self.request("GET", f"/api/plot-nodes/{node['id']}")
        saved = self.guarded_restore(version)
        self.assertEqual((saved["id"], saved["revision"], saved["node_count"]), (version["line_id"], 2, 0))
        self.assertEqual(saved["created_at"], self.fixture.line["created_at"])
        self.assertEqual(self.request("GET", f"/api/plot-nodes/{node['id']}"), before)
        self.assertEqual(before["revision"], assigned["revision"] + 1)

    def test_old_tombstone_after_restore_and_delete_is_rejected_atomically(self):
        version = self.prepare_deleted()
        restored = self.guarded_restore(version)
        self.fixture.delete(restored)
        before = self.fixture.state()
        self.guarded_restore(version, 409)
        self.assertEqual(self.fixture.state(), before)
        latest = self.fixture.deleted()[0]
        saved = self.guarded_restore(latest)
        self.assertEqual(saved["revision"], latest["revision"] + 1)

    def test_deleted_guard_cannot_restore_active_line(self):
        version = self.prepare_deleted()
        self.guarded_restore(version)
        before = self.fixture.state()
        self.request("POST", self.url + f"/history/{version['id']}/restore", 409,
                     json={"expected_revision": 2, "expected_deleted_version_id": version["id"]})
        self.assertEqual(self.fixture.state(), before)

    def test_foreign_or_unknown_tombstone_is_rejected(self):
        version = self.prepare_deleted()
        other = self.request("POST", self.fixture.book + "/plot-lines", 201, json={"name": "另一条线"})
        self.request("DELETE", f"/api/plot-lines/{other['id']}?revision=1", 204)
        foreign = next(item for item in self.fixture.deleted() if item["line_id"] == other["id"])
        before = self.fixture.state()
        for token in (foreign["id"], "unknown-version"):
            with self.subTest(token=token):
                self.guarded_restore(version, 409, token)
                self.assertEqual(self.fixture.state(), before)

    def test_guard_is_strict_and_other_history_apis_reject_it(self):
        version = self.prepare_deleted()
        before = self.fixture.state()
        for token in (True, 12, "", "x" * 121, [], {}):
            with self.subTest(token=token):
                self.request("POST", self.url + f"/history/{version['id']}/restore", 422,
                             json={"expected_deleted_version_id": token})
                self.assertEqual(self.fixture.state(), before)
        self.request("POST", self.fixture.api.url + "/history/unknown/restore", 422,
                     json={"expected_deleted_version_id": version["id"]})
        self.assertEqual(self.fixture.state(), before)

    def test_concurrent_guarded_restore_has_one_winner(self):
        version = self.prepare_deleted()
        barrier = Barrier(2)

        def restore_once():
            barrier.wait(timeout=5)
            return self.fixture.api.client.post(self.url + f"/history/{version['id']}/restore",
                                               json={"expected_deleted_version_id": version["id"]}).status_code

        with ThreadPoolExecutor(max_workers=2) as executor:
            statuses = sorted(executor.map(lambda _: restore_once(), range(2)))
        self.assertEqual(statuses, [200, 409])
        self.assertEqual(len(self.fixture.deleted()), 0)
