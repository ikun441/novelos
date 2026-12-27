import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from backend import main


SUMMARY = (
    "id", "novel_id", "name", "parent_id", "parent_revision", "revision", "item_count", "created_at", "updated_at",
)
SNAPSHOT = ("kind", "target_id", "title", "base", "base_revision", "draft")


def project(record, fields):
    return {field: record[field] for field in fields}


def ref(kind, record):
    return {"kind": kind, "target_id": record["id"]}


def item(detail, target):
    return next(entry for entry in detail["items"] if project(entry, ("kind", "target_id")) == target)


def review(detail, *targets):
    return {
        "revision": detail["revision"],
        "targets": [target | {"current_revision": item(detail, target)["current_revision"]} for target in targets],
    }


class BranchJourneyTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(main, "DATABASE", root / "journey.sqlite3"))
        stack.enter_context(patch.object(main, "WORKERS", set()))
        stack.enter_context(patch("backend.app.core.secrets.LOCAL_ENV_FILE", root / "unused"))
        for method in ("get_for_reference", "set_for_reference", "has_for_reference", "delete_for_reference"):
            guard = stack.enter_context(patch.object(main.SECRET_STORE, method, side_effect=AssertionError("禁止访问密钥")))
            stack.callback(guard.assert_not_called)
        for transport, method in (
            (httpx.HTTPTransport, "handle_request"), (httpx.AsyncHTTPTransport, "handle_async_request"),
        ):
            guard = stack.enter_context(patch.object(transport, method, side_effect=AssertionError("禁止外部请求")))
            stack.callback(guard.assert_not_called)
        self.client = stack.enter_context(TestClient(main.app))
        self.novel_id = self.request("POST", "/api/novels", 201, json={"title": "海灯"})["id"]
        self.book = f"/api/novels/{self.novel_id}"
        self.url = self.book + "/branches"
        self.chapter = self.write(self.request("GET", self.book)["chapters"][0], "海灯熄灭。\n")
        self.person = self.request("POST", self.book + "/entities", 201, json={
            "name": "林舟", "kind": "角色", "content": "守灯人", "status": "已确认",
            "character_profile": {"ending": "留守灯塔", "occupation": "领航员", "secret": "藏着航图"},
        })
        self.root = self.node("出海")
        self.text = ref("chapter", self.chapter)
        self.ending = ref("character", self.person)
        self.plot = ref("plot_node", self.root)

    def request(self, method, url, expected=200, **options):
        response = self.client.request(method, url, **options)
        if response.status_code != expected:
            self.fail(f"{method} {url}: expected {expected}, got {response.status_code}: {response.text[:400]}")
        if response.is_success and expected != 204:
            return response.json()

    def write(self, chapter, content):
        return self.request("PATCH", f"/api/chapters/{chapter['id']}", json={
            "title": chapter["title"], "content": content, "status": "已完成", "revision": chapter["revision"],
        })

    def node(self, title):
        return self.request("POST", self.book + "/plot-nodes", 201, json={
            "title": title, "summary": title + "的原梗概", "kind": "转折",
        })

    def edge(self, source, target, condition=""):
        result = self.request("POST", self.book + "/plot-edges", 201, json={
            "source": source["id"], "target": target["id"], "kind": "条件" if condition else "普通", "condition": condition,
        })
        return project(result, ("id", "source", "target", "kind", "condition"))

    def official(self):
        book = self.request("GET", self.book)
        return book["chapters"], book["entities"], self.request("GET", self.book + "/plot-graph")

    def path(self, detail):
        return f"{self.url}/{detail['id']}"

    def create(self, *targets, name="另一片海", descendants=False, expected=201):
        return self.request("POST", self.url, expected, json={
            "name": name, "targets": targets, "include_descendants": descendants,
        })

    def save(self, detail, *changes, expected=200):
        payload = {"revision": detail["revision"], "changes": changes}
        return self.request("PUT", self.path(detail), expected, json=payload)

    def fork(self, detail, name, expected=201):
        payload = {"name": name, "revision": detail["revision"]}
        return self.request("POST", self.path(detail) + "/fork", expected, json=payload)

    def apply(self, detail, action, *targets, expected=200):
        payload = review(detail, *targets) | {"confirm_" + action: True}
        return self.request("POST", self.path(detail) + "/" + action, expected, json=payload)

    def assert_confirmation_required(self, detail, action, target):
        url = self.path(detail) + "/" + action
        payload = review(detail, target)
        self.request("POST", url, 422, json=payload)
        self.request("POST", url, 422, json=payload | {"confirm_" + action: False})
        self.assertEqual(self.request("GET", self.path(detail)), detail)

    def assert_version(self, detail):
        version = self.request("GET", f"{self.path(detail)}/versions/{detail['revision']}")
        items = version.pop("items")
        self.assertEqual(version, {
            "novel_id": self.novel_id, "branch_id": detail["id"], "revision": detail["revision"],
        })
        self.assertCountEqual(items, [project(entry, SNAPSHOT) for entry in detail["items"]])

    def assert_history(self, detail, *actions):
        history = sorted(detail["history"], key=lambda entry: entry["revision"])
        self.assertEqual(detail["revision"], len(actions))
        self.assertEqual([entry["revision"] for entry in history], list(range(1, len(actions) + 1)))
        self.assertEqual([entry["action"] for entry in history], list(actions))
        for entry in history:
            self.assertTrue(entry["created_at"])
            self.assertIsInstance(entry["targets"], list)
        return history

    def test_graph_selection_history_and_fork_use_the_parent_snapshot_not_live_sources(self):
        before, middle, end = self.node("起锚"), self.node("风暴"), self.node("归港")
        self.edge(before, self.root)
        edges = [self.edge(self.root, middle, "潮涨"), self.edge(middle, end), self.edge(end, middle)]
        self.request("POST", self.book + "/entities", 201, json={"name": "礁石", "kind": "地点", "content": "浅滩"})
        options = self.request("GET", self.url + "/options")
        self.assertEqual(options["novel_id"], self.novel_id)
        self.assertCountEqual(options["targets"], [
            self.text | {"title": self.chapter["title"]}, self.ending | {"title": self.person["name"]},
            *(ref("plot_node", node) | {"title": node["title"]} for node in (before, self.root, middle, end)),
        ])
        self.assertEqual(self.request("GET", self.url), {"novel_id": self.novel_id, "items": []})
        official = self.official()
        single = self.create(self.plot, name="只看出海")
        self.assertEqual((single["item_count"], single["edges"]), (1, []))
        parent = self.create(self.text, self.ending, self.plot, descendants=True, name="  归途  ")
        self.assertEqual((parent["novel_id"], parent["name"], parent["item_count"]), (self.novel_id, "归途", 5))
        self.assertIsNone(parent["parent_id"])
        self.assertIsNone(parent["parent_revision"])
        self.assertCountEqual(parent["edges"], edges)
        self.assertEqual(len(parent["items"]), 5)
        for target, source, content in (
            (self.text, self.chapter, self.chapter["content"]), (self.ending, self.person, "留守灯塔"),
            *((ref("plot_node", node), node, node["summary"]) for node in (self.root, middle, end)),
        ):
            self.assertEqual(item(parent, target), target | {
                "title": source.get("title", source.get("name")), "state": "unchanged",
                "base": content, "draft": content, "current": content,
                "base_revision": source["revision"], "current_revision": source["revision"],
            })
        alternate = "  🌊灯火再亮。\n船没有回来。  \n"
        last = ref("plot_node", end)
        edited = self.save(parent, self.text | {"draft": alternate}, last | {"draft": "改道"})
        self.assertEqual(item(edited, self.text)["draft"], alternate)
        self.assertEqual(item(edited, last)["draft"], "改道")
        self.assertEqual(item(edited, self.ending), item(parent, self.ending))
        history = self.assert_history(edited, "created", "edited")
        self.assertCountEqual(history[-1]["targets"], [self.text, last])
        self.assertEqual(self.official(), official)
        self.assertEqual(self.request("GET", self.path(parent)), edited)
        updated = self.write(self.chapter, "正式稿另改：灯塔拆除。")
        self.edge(end, before)
        self.fork(parent, "旧窗口", expected=409)
        child = self.fork(edited, "孤岛")
        self.assertNotEqual(child["id"], parent["id"])
        self.assertEqual((child["name"], child["item_count"]), ("孤岛", 5))
        self.assertEqual((child["parent_id"], child["parent_revision"]), (parent["id"], edited["revision"]))
        self.assert_history(child, "forked")
        self.assertCountEqual(child["edges"], edges)
        self.assertCountEqual([project(entry, SNAPSHOT) for entry in child["items"]],
                              [project(entry, SNAPSHOT) for entry in edited["items"]])
        self.assertEqual(item(child, self.text), item(edited, self.text) | {
            "current": updated["content"], "current_revision": updated["revision"], "state": "conflict",
        })
        changed_child = self.save(child, last | {"draft": "孤岛独有的结局"})
        self.assertEqual(item(changed_child, last)["draft"], "孤岛独有的结局")
        self.assertEqual(item(self.request("GET", self.path(parent)), last), item(edited, last))
        listing = self.request("GET", self.url)
        self.assertEqual(listing["novel_id"], self.novel_id)
        summaries = [project(detail, SUMMARY) for detail in (single, edited, changed_child)]
        self.assertCountEqual(listing["items"], summaries)
        for detail in (parent, edited, child, changed_child):
            self.assert_version(detail)

    def test_explicit_partial_merge_then_edit_and_merge_again_preserves_other_fields(self):
        original = self.official()
        history_url = f"/api/chapters/{self.chapter['id']}/history"
        versions = self.request("GET", history_url)
        created = self.create(self.text, self.ending, self.plot)
        edited = self.save(created, self.text | {"draft": "结局一"}, self.ending | {"draft": "辞职远航"},
                           self.plot | {"draft": "航线改变"})
        self.assertEqual([entry["state"] for entry in edited["items"]], ["changed"] * 3)
        self.assert_confirmation_required(edited, "merge", self.text)
        self.save(created, self.text | {"draft": "过期改写"}, expected=409)
        self.apply(created, "merge", self.text, expected=409)
        wrong = review(edited, self.text, self.ending)
        wrong["targets"][1]["current_revision"] += 1
        self.request("POST", self.path(edited) + "/merge", 409, json=wrong | {"confirm_merge": True})
        self.assertEqual(self.request("GET", self.path(edited)), edited)
        self.assertEqual(self.official(), original)
        self.assertEqual(self.request("GET", history_url), versions)

        partial = self.apply(edited, "merge", self.text)
        chapters, people, graph = self.official()
        self.assertEqual((people, graph), original[1:])
        self.assertEqual(chapters[0]["content"], "结局一")
        self.assertEqual(chapters[0]["revision"], self.chapter["revision"] + 1)
        self.assertEqual(item(partial, self.text), item(edited, self.text) | {
            "base": "结局一", "current": "结局一", "state": "unchanged",
            "current_revision": chapters[0]["revision"], "base_revision": chapters[0]["revision"],
        })
        for target in (self.ending, self.plot):
            self.assertEqual(item(partial, target), item(edited, target))
        self.apply(partial, "merge", self.text, expected=409)
        revised = self.save(partial, self.text | {"draft": "结局二"})
        self.assertEqual(item(revised, self.text), item(partial, self.text) | {"draft": "结局二", "state": "changed"})
        self.assertEqual(self.official(), (chapters, people, graph))
        merged = self.apply(revised, "merge", self.text, self.ending, self.plot)
        history = self.assert_history(merged, "created", "edited", "merged", "edited", "merged")
        self.assertEqual(history[2]["targets"], [self.text])
        self.assertCountEqual(history[-1]["targets"], [self.text, self.ending, self.plot])
        chapters, people, graph = self.official()
        chapter, person, node = chapters[0], people[0], graph["nodes"][0]
        self.assertEqual(chapter["title"], self.chapter["title"])
        self.assertEqual((chapter["status"], chapter["content"]), ("已完成", "结局二"))
        self.assertEqual(chapter["revision"], self.chapter["revision"] + 2)
        self.assertEqual(len(self.request("GET", history_url)), len(versions) + 2)
        self.assertEqual(person["character_profile"], self.person["character_profile"] | {"ending": "辞职远航"})
        self.assertEqual((person["content"], person["status"]), ("守灯人", "已确认"))
        self.assertEqual((node["title"], node["kind"], node["summary"]), ("出海", "转折", "航线改变"))
        for target, source in ((self.text, chapter), (self.ending, person), (self.plot, node)):
            value = item(merged, target)
            self.assertEqual(value["state"], "unchanged")
            self.assertEqual((value["base"], value["draft"], value["current"]), (item(revised, target)["draft"],) * 3)
            self.assertEqual((value["base_revision"], value["current_revision"]), (source["revision"],) * 2)
        self.assertEqual(self.request("GET", self.path(merged)), merged)
        for detail in (created, edited, partial, revised, merged):
            self.assert_version(detail)

    def test_conflict_review_is_atomic_and_rebase_keeps_only_experimental_changes(self):
        second, third = [self.request("POST", self.book + "/chapters", 201, json={"title": title, "content": "原稿"})
                         for title in ("航程", "靠岸")]
        upstream, same = ref("chapter", second), ref("chapter", third)
        created = self.create(self.text, upstream, same, self.plot)
        edited = self.save(created, self.text | {"draft": "实验结局"}, same | {"draft": "同一终点"},
                           self.plot | {"draft": "新航向"})
        first = self.write(self.chapter, "正式修订一")
        second = self.write(second, "只在正式稿修改")
        third = self.write(third, "同一终点")
        pending = self.request("GET", self.path(edited))
        self.assertEqual(pending["revision"], edited["revision"])
        self.assertEqual([item(pending, target)["state"] for target in (self.text, upstream, same, self.plot)],
                         ["conflict", "upstream", "identical", "changed"])
        official = self.official()
        self.apply(pending, "merge", self.plot, self.text, expected=409)
        self.apply(pending, "merge", upstream, expected=409)
        self.apply(pending, "merge", same, expected=409)
        self.assert_confirmation_required(pending, "rebase", self.text)
        self.assertEqual(self.official(), official)

        latest = self.write(first, "正式修订二")
        official = self.official()
        self.apply(pending, "rebase", upstream, self.text, expected=409)
        refreshed = self.request("GET", self.path(edited))
        self.assertEqual(item(refreshed, upstream), item(pending, upstream))
        self.assertEqual(item(refreshed, self.text), item(pending, self.text) | {
            "current": latest["content"], "current_revision": latest["revision"],
        })
        self.assertEqual(refreshed["history"], edited["history"])
        reviewed = self.apply(refreshed, "rebase", self.text)
        self.assertEqual(item(reviewed, self.text), item(refreshed, self.text) | {
            "state": "changed", "base": latest["content"], "base_revision": latest["revision"], "draft": "实验结局",
        })
        for target in (upstream, same, self.plot):
            self.assertEqual(item(reviewed, target), item(pending, target))
        self.apply(refreshed, "rebase", upstream, expected=409)
        synced = self.apply(reviewed, "rebase", upstream, same)
        for target, source in ((upstream, second), (same, third)):
            self.assertEqual(item(synced, target), item(reviewed, target) | {
                "base": source["content"], "draft": source["content"], "current": source["content"],
                "base_revision": source["revision"], "current_revision": source["revision"], "state": "unchanged",
            })
        self.assertEqual(self.official(), official)
        merged = self.apply(synced, "merge", self.text)
        history = self.assert_history(merged, "created", "edited", "rebased", "rebased", "merged")
        self.assertEqual(history[2]["targets"], [self.text])
        self.assertCountEqual(history[3]["targets"], [upstream, same])
        self.assertEqual([chapter["content"] for chapter in self.official()[0]], ["实验结局", "只在正式稿修改", "同一终点"])
        self.assertEqual(item(merged, self.plot), item(edited, self.plot))
        self.assert_version(edited)
        self.assert_version(reviewed)

    def test_restoring_the_same_formal_text_does_not_restore_merge_permission(self):
        edited = self.save(self.create(self.text), self.text | {"draft": "灯塔获救。"})
        changed = self.write(self.chapter, "暂时改稿。")
        restored = self.write(changed, self.chapter["content"])
        self.apply(edited, "merge", self.text, expected=409)
        conflict = self.request("GET", self.path(edited))
        self.assertEqual(item(conflict, self.text), item(edited, self.text) | {
            "state": "conflict", "current_revision": restored["revision"],
        })
        self.apply(conflict, "merge", self.text, expected=409)
        reviewed = self.apply(conflict, "rebase", self.text)
        self.assertEqual(item(reviewed, self.text), item(conflict, self.text) | {
            "state": "changed", "base_revision": restored["revision"],
        })
        self.assertEqual(self.request("GET", self.book)["chapters"][0]["revision"], restored["revision"])
        self.assert_version(edited)

    def test_deleted_character_is_missing_without_losing_history_or_recreating_it_on_merge(self):
        created = self.create(self.text, self.ending)
        edited = self.save(created, self.text | {"draft": "远航"}, self.ending | {"draft": "随船离开"})
        self.request("DELETE", f"/api/entities/{self.person['id']}", 204)
        missing = self.request("GET", self.path(edited))
        self.assertEqual(item(missing, self.ending), item(edited, self.ending) | {
            "current": None, "current_revision": None, "state": "missing",
        })
        options = self.request("GET", self.url + "/options")
        self.assertNotIn(self.person["id"], [target["target_id"] for target in options["targets"]])
        official = self.official()
        self.apply(edited, "merge", self.text, self.ending, expected=409)
        self.apply(edited, "rebase", self.ending, expected=409)
        self.assertEqual(self.request("GET", self.path(edited)), missing)
        self.assertEqual(self.official(), official)
        merged = self.apply(missing, "merge", self.text)
        self.assertEqual(item(merged, self.ending), item(missing, self.ending))
        chapters, people, graph = self.official()
        self.assertEqual((chapters[0]["content"], people, graph), ("远航", [], official[2]))
        self.assert_version(created)
        self.assert_version(edited)

    def test_names_are_unique_per_book_and_all_branch_routes_are_scoped(self):
        other = self.request("POST", "/api/novels", 201, json={"title": "远山"})
        foreign = f"/api/novels/{other['id']}/branches"
        outside = {"kind": "chapter", "target_id": other["last_chapter_id"]}
        self.create(self.text, outside, expected=422)
        created = self.create(self.text, name="港湾")
        self.create(self.plot, name="  港湾  ", expected=409)
        self.fork(created, "港湾", expected=409)
        edited = self.save(created, self.text | {"draft": "本书独有"})
        other_chapter = self.request("GET", f"/api/novels/{other['id']}")["chapters"][0]
        self.assertEqual(self.request("GET", foreign + "/options"), {
            "novel_id": other["id"], "targets": [outside | {"title": other_chapter["title"]}],
        })
        sibling = self.request("POST", foreign, 201, json={
            "name": "港湾", "targets": [outside], "include_descendants": False,
        })
        wrong = f"{foreign}/{edited['id']}"
        self.request("GET", wrong, 404)
        self.request("GET", f"{wrong}/versions/{edited['revision']}", 404)
        self.request("PUT", wrong, 404, json={"revision": edited["revision"], "changes": [self.text | {"draft": "越界"}]})
        self.request("POST", wrong + "/fork", 404, json={"name": "越界复制", "revision": edited["revision"]})
        for action in ("merge", "rebase"):
            payload = review(edited, self.text) | {"confirm_" + action: True}
            self.request("POST", wrong + "/" + action, 404, json=payload)
        self.assertEqual(self.request("GET", foreign), {"novel_id": other["id"], "items": [project(sibling, SUMMARY)]})
        self.assertEqual(self.request("GET", self.url), {
            "novel_id": self.novel_id, "items": [project(edited, SUMMARY)],
        })
        self.assertEqual(self.request("GET", self.path(edited)), edited)
        self.assertEqual(self.request("GET", self.book)["chapters"][0]["content"], self.chapter["content"])

    def test_text_limits_count_unicode_code_points_and_invalid_batches_leave_no_edits(self):
        for name in (" \t", "名" * 81, "海\x00灯"):
            self.create(self.text, name=name, expected=422)
        self.create(expected=422)
        self.create(self.text, self.text, expected=422)
        self.create(self.text | {"target_id": "坏\x00编号"}, expected=422)
        self.create(ref("character", self.root), expected=422)
        created = self.create(self.text, self.ending, self.plot, name="🌊" * 80)
        self.fork(created, "海\x00岛", expected=422)
        changes = []
        for target, limit in ((self.text, 200_000), (self.ending, 2_000), (self.plot, 12_000)):
            with self.subTest(kind=target["kind"]):
                value = "🌊" * limit
                other = self.text if target != self.text else self.plot
                for invalid in (value + "字", "坏\x00稿"):
                    self.save(created, other | {"draft": "不应保存"}, target | {"draft": invalid}, expected=422)
                changes.append(target | {"draft": value})
        self.assertEqual(self.request("GET", self.path(created)), created)
        edited = self.save(created, *changes)
        for change in changes:
            self.assertEqual(item(edited, project(change, ("kind", "target_id")))["draft"], change["draft"])

    def test_expanded_limit_counts_all_kinds_and_rejects_the_whole_creation(self):
        nodes = [self.node(f"航标 {index}") for index in range(98)]
        self.edge(self.root, nodes[-1])
        targets = [self.text, self.ending, self.plot, *(ref("plot_node", node) for node in nodes[:-1])]
        self.create(*targets, ref("plot_node", nodes[-1]), expected=422)
        self.create(*targets, descendants=True, expected=422)
        self.assertEqual(self.request("GET", self.url)["items"], [])
        exact = self.create(*targets, descendants=False)
        self.assertEqual(exact["item_count"], 100)
        self.assertCountEqual([project(entry, ("kind", "target_id")) for entry in exact["items"]], targets)
        self.assertEqual(exact["edges"], [])


if __name__ == "__main__":
    unittest.main()
