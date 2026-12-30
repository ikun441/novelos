"""Author review, scoped Agent actions and portable decisions for character/world text."""
import asyncio
import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import AsyncMock, patch

from alembic import command
from alembic.config import Config
from pydantic import ValidationError

from backend import main, test_agent_task_memory as fixture
from backend.app.core.database import BACKEND_DIRECTORY, upgrade_database
from backend.app.repositories.writing import AuditRepository
from backend.app.schemas.agents import AgentProfileCreate
from backend.app.schemas.writing import RunCreate
from backend.app.services.agent_runtime import execute_run

BOOK = fixture.MOON
ROOT = "/api/novels/" + BOOK
CHARACTER = "create_character_proposal"
WORLD = "create_world_proposal"
CHARACTER_READS = ["read_characters", "read_character_psychology"]
GRANTS = [*CHARACTER_READS, "read_world", CHARACTER, WORLD]
NEW = "灯火引来候鸟。\n潮退后，守塔人敲响铜钟。"
REPLY = {"tool": CHARACTER, "title": "补上守塔职责", "reason": "对齐人物动机", "suggested_content": NEW}


class ProposalMigrationTests(unittest.TestCase):
    def test_upgrade_preserves_both_review_references_and_old_chapter_proposals(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        path = Path(folder) / "before.sqlite3"
        config = Config(str(BACKEND_DIRECTORY / "alembic.ini"))
        config.set_main_option("sqlalchemy.url", f"sqlite:///{path}")
        command.upgrade(config, "0053_agent_long_term_memory")
        with sqlite3.connect(path) as db:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("INSERT INTO novels (id,title,genre,cover,target,created_at,updated_at) "
                       "VALUES ('book','原稿','奇幻','moon',50000,'then','then')")
            db.execute("INSERT INTO chapters (id,novel_id,title,content,position,created_at,updated_at) "
                       "VALUES ('chapter','book','第一章','起点',0,'then','then')")
            db.execute("INSERT INTO runs (id,novel_id,prompt,mode,status,created_at,updated_at) "
                       "VALUES ('run','book','复核','model','completed','then','then')")
            db.execute("INSERT INTO tasks (id,run_id,role,position,status,output) "
                       "VALUES ('task','run','writer',0,'completed','修改')")
            for name in ('old', 'new'):
                db.execute("INSERT INTO proposals (id,novel_id,chapter_id,task_id,agent_name,title,original_content,"
                           "suggested_content,base_revision,created_at,updated_at) "
                           "VALUES (?,'book','chapter','task','写作','提案','起点','结局',1,'then','then')", (name,))
            db.execute("INSERT INTO proposal_reanalyses VALUES ('run','old',1,'new','then')")
        upgrade_database(path)
        upgrade_database(path)
        with sqlite3.connect(path) as db:
            db.execute("PRAGMA foreign_keys=ON")
            self.assertEqual(db.execute("SELECT * FROM proposal_reanalyses").fetchall(),
                             [('run', 'old', 1, 'new', 'then')])
            self.assertEqual(db.execute("SELECT chapter_id,entity_id,change_type FROM proposals").fetchall(),
                             [('chapter', None, 'chapter_body')] * 2)
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("UPDATE proposals SET chapter_id=NULL")
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("UPDATE proposals SET change_type='world_content'")
            db.execute("DELETE FROM proposals WHERE id='new'")
            self.assertEqual(db.execute("SELECT replacement_id FROM proposal_reanalyses").fetchall(), [(None,)])
        backup, = (path.parent / "backups").glob("*.sqlite3")
        with sqlite3.connect(backup) as db:
            self.assertEqual(db.execute("SELECT version_num FROM alembic_version").fetchone()[0],
                             "0053_agent_long_term_memory")


class EntityProposalTests(fixture.TaskMemoryFixture):
    def setUp(self):
        super().setUp()
        self.edit_profile(role="world", capabilities=GRANTS)
        self.person = self.entry("青禾", "角色", character_profile={"secret": "隐藏身份", "personality": "克制"})
        self.world = self.entry("信标", "世界规则", rule={"conditions": ["退潮"]})

    def entry(self, name, kind, novel=BOOK, **changes):
        response = self.client.post("/api/novels/" + novel + "/entities", json={
            "name": name, "kind": kind, "status": "已确认", "content": "每晚守灯。", "notes": "私有备忘",
            "tags": ["港口"], **changes,
        })
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def current(self, entry):
        return next(item for item in self.client.get(ROOT).json()["entities"] if item["id"] == entry["id"])

    def revise(self, entry, **changes):
        payload = {key: entry[key] for key in ("name", "kind", "content", "revision")}
        return self.client.put("/api/entities/" + entry["id"], json=payload | changes).raise_for_status().json()

    def grant(self, entry, **changes):
        return {"name": CHARACTER if entry["kind"] == "角色" else WORLD, "entity_id": entry["id"],
                "target_revision": entry["revision"], "profile_revision": self.profile["revision"],
                "profile_id": self.profile["id"], "confirmed": True} | changes

    def request(self, entry, **changes):
        return {"novel_id": BOOK, "roles": ["world"], "prompt": "核对说明。",
                "agent_profile_ids": {"world": self.profile["id"]}, "tool_request": self.grant(entry),
                "context": {"mode": "selected", "entity_ids": [entry["id"]]}} | changes

    def submit(self, entry, **changes):
        with patch.object(main, "schedule_run") as schedule:
            response = self.client.post("/api/runs", json=self.request(entry, **changes))
        self.assertEqual(response.status_code, 201, response.text)
        schedule.assert_called_once()
        return response.json(), schedule.call_args.kwargs

    def perform(self, run, options, reply=REPLY, expected="completed", model=None):
        async def generate(_client, _settings, system, prompt, *_args):
            self.calls.append((system, json.loads(prompt.split("参考材料：", 1)[1])))
            return json.dumps(reply) if isinstance(reply, dict) else reply

        asyncio.run(execute_run(run["id"], main.unit_of_work, main.settings_data, main.ROLES, main.local_analysis,
                                model or generate, secret_store=main.SECRET_STORE, **options))
        saved = self.client.get("/api/runs/" + run["id"]).json()
        self.assertEqual(saved["status"], expected, saved["tasks"][0].get("error"))
        return saved

    def propose(self, entry=None):
        entry = entry or self.person
        result = self.perform(*self.submit(entry), reply=REPLY | {"tool": self.grant(entry)["name"]})
        return self.detail(result["agent_tool"]["proposal_id"])

    def detail(self, key):
        return self.client.get(ROOT + "/proposals/" + key).raise_for_status().json()

    def decide(self, proposal, **changes):
        return self.client.post("/api/proposals/" + proposal["id"] + "/decision", json={
            "decision": "approve", "target_revision": proposal["base_revision"],
        } | changes)

    def action(self, proposal, action):
        return self.client.post("/api/proposals/" + proposal["id"] + "/actions",
                                json={"decision": action, "reason": "不符合当前设定"})

    def manual(self, entry, task, **changes):
        return self.client.post(ROOT + "/entities/" + entry["id"] + "/proposals", json={
            "task_id": task, "title": "作者整理", "suggested_content": NEW,
            "target_revision": entry["revision"], **changes,
        })

    def review(self, proposal):
        # The router holds the original scheduler. Intercept its worker so the
        # tests can advance each phase explicitly without contacting a provider.
        with patch.object(main, "execute_run", new_callable=AsyncMock) as schedule:
            result = self.client.post("/api/proposals/" + proposal["id"] + "/reanalyses", json={
                "novel_id": BOOK, "target_revision": proposal["current_revision"], "reason": "核对潮汐。",
            })
        return result, schedule

    def test_consent_targets_cannot_be_mixed_or_inferred(self):
        values = self.request(self.person)
        for override in ({"chapter_id": "another"}, {"confirmed": 1}, {"confirmed": False}, {"target_revision": True},
                         {"name": "create_proposal"}, {"entity_id": ""}, {"role": "writer"}, {"team_revision": 1}):
            with self.subTest(override=override), self.assertRaises(ValidationError):
                RunCreate.model_validate(values | {"tool_request": self.grant(self.person, **override)})
        for profile in ([CHARACTER], ["read_characters", CHARACTER], ["read_world", CHARACTER],
                        [WORLD], [*CHARACTER_READS, WORLD], ["read_character_psychology", CHARACTER]):
            with self.subTest(profile=profile), self.assertRaises(ValidationError):
                AgentProfileCreate(name="校对", role="world", system_prompt="校对", capabilities=profile)

    def test_submit_refuses_wrong_scope_role_category_and_archive(self):
        archived = self.entry("旧灯", "物品", status="已归档")
        other = self.entry("别书灯塔", "地点", fixture.SEA)
        for entry, change, expected in (
            (self.person, {"roles": ["writer"]}, 422),
            (self.person, {"tool_request": self.grant(self.person, name=WORLD)}, 403),
            (self.world, {"tool_request": self.grant(self.world, name=CHARACTER)}, 403),
            (self.person, {"tool_request": self.grant(self.world)}, 403),
            (self.person, {"tool_request": self.grant(self.person, target_revision=2)}, 409),
            (self.person, {"tool_request": self.grant(self.person, profile_revision=1)}, 409),
            (archived, {}, 403), (other, {}, 422),
        ):
            with self.subTest(entry=entry["id"], change=change), patch.object(main, "schedule_run") as scheduled:
                result = self.client.post("/api/runs", json=self.request(entry, **change))
                self.assertEqual(result.status_code, expected, result.text)
                scheduled.assert_not_called()
        self.edit_profile(capabilities=[*CHARACTER_READS, "read_world", "create_world_proposal"])
        self.assertEqual(self.client.post("/api/runs", json=self.request(self.person)).status_code, 403)

    def test_character_tool_requires_independent_approval_and_preserves_profile(self):
        run, options = self.submit(self.person)
        self.assertEqual(run["agent_tool"]["entity_id"], self.person["id"])
        self.assertNotIn("chapter_id", run["agent_tool"])
        saved = self.perform(run, options)
        self.assertEqual(self.calls[0][1]["tool_target"], {"entity_id": self.person["id"], "target_revision": 1,
                                                         "name": CHARACTER})
        proposal = self.detail(saved["agent_tool"]["proposal_id"])
        self.assertEqual(proposal["status"], "pending")
        self.assertEqual(proposal["target_type"], "character")
        self.assertEqual(proposal["target_title"], self.person["name"])
        self.assertEqual(proposal["original_content"], self.person["content"])
        self.assertEqual([item["source_type"] for item in proposal["evidence"]], ["entity", "task"])
        self.assertEqual(self.current(self.person), self.person)
        self.assertEqual(self.client.post("/api/runs/" + run["id"] + "/apply").status_code, 409)
        self.assertEqual(self.decide(proposal).json()["status"], "approved")
        self.assertEqual(self.decide(proposal).status_code, 409)
        after = self.current(self.person)
        self.assertEqual(after, self.person | {"content": NEW, "revision": 2, "updated_at": after["updated_at"]})
        link = self.client.get(ROOT + "/decisions", params={"target_type": "character", "target_id": after["id"]})
        self.assertEqual(link.json()["total"], 1)
        path = "/api/entities/" + after["id"] + "/versions"
        history, = self.client.get(path).json()
        self.assertEqual(history["snapshot"]["content"], self.person["content"])
        restored = self.client.post(path + "/" + history["id"] + "/restore", json={"revision": 2}).raise_for_status().json()
        self.assertEqual((restored["revision"], restored["content"]), (3, self.person["content"]))

    def test_rule_partial_approval_only_updates_content_and_rule_revision(self):
        proposal = self.propose(self.world)
        limited = self.decide(proposal, decision="partial", content="甲" * 20001)
        self.assertEqual(limited.status_code, 422)
        result = self.decide(proposal, decision="partial", content="作者仅接受灯火。").raise_for_status().json()
        self.assertEqual(result["decision_type"], "partial")
        after = self.current(self.world)
        self.assertEqual(after, self.world | {"content": result["accepted_content"], "revision": 2,
                                              "rule_revision": 2, "updated_at": after["updated_at"]})
        self.assertEqual(self.client.get(ROOT + "/decisions", params={"target_type": "world"}).json()["total"], 1)

    def test_stale_target_blocks_approval_even_if_latest_revision_is_supplied(self):
        proposal = self.propose()
        latest = self.revise(self.person, content="作者刚写的简介")
        for rev in (1, 2):
            self.assertEqual(self.decide(proposal, target_revision=rev).status_code, 409)
        detail = self.detail(proposal["id"])
        self.assertTrue(detail["is_stale"])
        self.assertEqual(detail["current_content"], latest["content"])
        self.assertEqual(self.action(proposal, "cancel").json()["status"], "cancelled")
        self.assertEqual(self.current(self.person), latest)

    def test_inflight_change_or_permission_revocation_drops_output(self):
        for target, modify in (
            (self.world, lambda: self.revise(self.world, content="作者已更新规则")),
            (self.person, lambda: self.edit_profile(capabilities=CHARACTER_READS)),
        ):
            async def changed(*args):
                modify()
                return json.dumps(REPLY | {"tool": self.grant(target)["name"]})

            saved = self.perform(*self.submit(target), expected="failed", model=changed)
            self.assertFalse(saved["tasks"][0]["output"])
            self.assertEqual(saved["agent_tool"]["status"], "not_executed")
        self.assertEqual(self.client.get(ROOT + "/proposals").json(), [])

    def test_category_archival_and_revision_block_stale_review(self):
        first = self.propose()
        second = self.propose(self.world)
        self.revise(self.person, kind="地点", character_profile=None)
        self.revise(self.world, status="已归档")
        for proposal in (first, second):
            current = self.detail(proposal["id"])
            self.assertEqual(self.decide(current).status_code, 409)
            response, schedule = self.review(current)
            self.assertEqual(response.status_code, 409)
            schedule.assert_not_called()
            self.assertEqual(self.action(current, "reject").status_code, 200)
        self.assertEqual(self.client.get(ROOT + "/backup").status_code, 200)

    def test_no_op_invalid_reply_and_target_override_do_not_create_proposals(self):
        for override in ({"tool": WORLD}, {"entity_id": self.world["id"]}, {"decision": "approve"},
                         {"suggested_content": "文" * 20001}, {"content": "改名"}, {"notes": "写入备注"}):
            with self.subTest(field=list(override)):
                saved = self.perform(*self.submit(self.person), reply=REPLY | override, expected="failed")
                self.assertFalse(saved["tasks"][0]["output"])
        for reply, status in (({"tool": "none", "message": "保留"}, "declined"),
                              (REPLY | {"suggested_content": self.person["content"]}, "unchanged")):
            self.assertEqual(self.perform(*self.submit(self.person), reply=reply)["agent_tool"]["status"], status)
        self.assertEqual(self.client.get(ROOT + "/proposals").json(), [])
        self.assertEqual(self.current(self.person), self.person)

    def test_quote_permission_requires_chapter_read_and_selected_text(self):
        chapter = self.client.get(ROOT).json()["chapters"][0]
        quote = {"chapter_id": chapter["id"], "revision": chapter["revision"]}
        source = {"mode": "selected", "chapter_ids": [chapter["id"]], "entity_ids": [self.person["id"]]}

        def args():
            return {"context": source, "tool_request": self.grant(self.person, quote_chapters=[quote])}

        self.assertEqual(self.client.post("/api/runs", json=self.request(self.person, **args())).status_code, 403)
        self.edit_profile(capabilities=[*GRANTS, "read_chapters"])
        item = {"chapter_id": chapter["id"], "excerpt": chapter["content"][:12]}
        self.perform(*self.submit(self.person, **args()), expected="failed",
                     reply=REPLY | {"chapter_quotes": [item | {"excerpt": "虚构证据"}]})
        saved = self.perform(*self.submit(self.person, **args()), reply=REPLY | {"chapter_quotes": [item]})
        proposal = self.detail(saved["agent_tool"]["proposal_id"])
        self.assertEqual(proposal["evidence"][-1]["excerpt"], item["excerpt"])

    def test_team_role_restricted_downstream_cannot_receive_character_text_or_permit(self):
        team = self.team()
        grant = self.grant(self.person, team_revision=team["revision"])

        async def generate(_client, _settings, system, prompt, *_args):
            references = json.loads(prompt.split("参考材料：", 1)[1])
            self.calls.append(references)
            return json.dumps(REPLY) if "tool_target" in references else "独立结果"

        saved = self.perform(*self.submit(self.person, roles=["writer"], agent_profile_ids={}, team_id=team["id"],
                                          team_parallel=True, tool_request=grant), model=generate)
        self.assertEqual(saved["agent_tool"]["status"], "created")
        self.assertEqual(len(self.calls), 2)
        self.assertIn("tool_target", self.calls[0])
        self.assertNotIn("tool_target", self.calls[1])
        self.assertEqual(self.calls[1]["previous_agents"], [])
        self.assertFalse(any(item["type"] == "entity" for item in self.calls[1]["selected_sources"]))

    def test_manual_creation_checks_scope_type_revision_length_and_evidence(self):
        run, options = self.submit(self.world, tool_request=None)
        saved = self.perform(run, options, reply="世界观任务记录")
        task_id = saved["tasks"][0]["id"]
        self.assertEqual(self.client.get(ROOT + "/proposal-sources").json(), [])
        self.assertEqual(self.client.get(ROOT + "/proposal-sources?role=world").json()[0]["task_id"], task_id)
        foreign = self.entry("异书人物", "角色", fixture.SEA)
        self.assertEqual(self.manual(foreign, task_id).status_code, 404)
        self.assertEqual(self.manual(self.world, task_id, target_revision=2).status_code, 409)
        self.assertEqual(self.manual(self.world, task_id, suggested_content="字" * 20001).status_code, 422)
        self.assertEqual(self.manual(self.world, task_id, suggested_content="无效\x00").status_code, 422)
        evidence = {"source_type": "entity", "source_id": foreign["id"], "label": "他书"}
        self.assertEqual(self.manual(self.world, task_id, evidence=[evidence]).status_code, 422)
        self.assertEqual(self.manual(self.world, task_id).status_code, 201)
        writer = self.perform(*self.submit(self.world, tool_request=None, roles=["writer"],
                                           agent_profile_ids={}), reply="正文任务")
        self.assertEqual(self.manual(self.person, writer["tasks"][0]["id"]).status_code, 409)

    def test_new_evidence_required_after_rejection_only_on_the_same_target(self):
        proposal = self.propose(self.world)
        self.assertEqual(self.action(proposal, "reject").status_code, 200)
        self.assertEqual(self.manual(self.world, proposal["task_id"]).status_code, 409)
        self.assertEqual(self.manual(self.person, proposal["task_id"]).status_code, 409)
        self.assertEqual(self.client.get(ROOT + "/proposal-sources?role=world").json(), [])
        plain = self.perform(*self.submit(self.world, tool_request=None), reply="普通世界观任务")
        task_id = plain["tasks"][0]["id"]
        self.assertEqual(self.manual(self.world, task_id).status_code, 409)
        duplicate = self.perform(*self.submit(self.world), reply=REPLY | {"tool": WORLD})
        self.assertEqual(duplicate["agent_tool"]["status"], "conflict")
        self.assertEqual(self.manual(self.person, task_id).status_code, 201)
        source = {"source_type": "entity", "source_id": self.person["id"], "label": "人物", "excerpt": "每晚守灯"}
        self.assertEqual(self.manual(self.world, task_id, evidence=[source]).status_code, 201)

    def test_reanalysis_only_projects_current_text_and_promotes_separately(self):
        original = self.propose()
        newer = self.revise(self.person, content="作者的新版")
        response, schedule = self.review(self.detail(original["id"]))
        self.assertEqual(response.status_code, 202, response.text)
        schedule.assert_called_once()
        review = self.perform(response.json(), {}, reply="作者的新版。\n整夜守塔。")
        self.assertTrue(review["is_proposal_review"])
        _, references = self.calls[-1]
        entry, = references["selected_sources"]
        self.assertEqual(entry["content"], {"name": newer["name"], "kind": "角色",
                                           "content": newer["content"], "previous_suggestion": NEW})
        self.assertNotIn("tool_target", references)
        self.assertNotIn("隐藏身份", json.dumps(references, ensure_ascii=False))
        url = f"/api/proposals/{original['id']}/reanalyses/{review['id']}/replacement"
        payload = {"novel_id": BOOK, "target_revision": 2}
        replacement = self.client.post(url, json=payload).raise_for_status().json()
        self.assertEqual(self.detail(original["id"])["status"], "superseded")
        self.assertEqual(self.client.post(url, json=payload).status_code, 409)
        self.assertEqual(replacement["status"], "pending")
        self.assertEqual(replacement["entity_id"], self.person["id"])
        self.assertEqual(self.current(self.person), newer)
        self.assertEqual(self.decide(replacement, decision="revise", content="作者最终稿").status_code, 200)
        self.assertEqual(self.current(self.person)["content"], "作者最终稿")

    def test_inflight_review_cannot_survive_target_change(self):
        original = self.propose(self.world)
        response, _ = self.review(original)
        self.assertEqual(response.status_code, 202, response.text)

        async def changed(*args):
            self.revise(self.world, content="变更中的规则")
            return "不应出现"

        saved = self.perform(response.json(), {}, expected="failed", model=changed)
        self.assertNotIn("不应出现", json.dumps(saved, ensure_ascii=False))
        self.assertEqual(self.detail(original["id"])["status"], "pending")

    def test_decision_failure_rolls_back_entity_history_and_approval(self):
        proposal = self.propose()
        record = AuditRepository.record

        def fail_decision(audit, action, *args, **kwargs):
            if action == "decision.proposal_recorded":
                raise RuntimeError("stop")
            return record(audit, action, *args, **kwargs)

        with patch.object(AuditRepository, "record", fail_decision):
            self.assertEqual(self.decide(proposal).status_code, 500)
        self.assertEqual(self.current(self.person), self.person)
        self.assertEqual(self.detail(proposal["id"])["status"], "pending")
        self.assertEqual(self.client.get("/api/entities/" + self.person["id"] + "/versions").json(), [])
        self.assertEqual(self.client.get(ROOT + "/decisions").json()["total"], 0)
        self.assertEqual(self.decide(proposal).status_code, 200)

    def test_both_formats_restore_decisions_and_history_in_fresh_databases(self):
        person = self.propose()
        rule = self.propose(self.world)
        self.assertEqual(self.decide(person).status_code, 200)
        self.assertEqual(self.action(rule, "reject").status_code, 200)
        for kind in ("json", "zip"):
            downloaded = self.client.get(ROOT + "/backup", params={"format": kind}).raise_for_status()
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "restore.sqlite3"
                upgrade_database(path)
                options = {"content": downloaded.content, "headers": {"content-type": "application/" + kind}}
                with patch.object(main, "DATABASE", path):
                    preview = self.client.post("/api/backups/preview", **options).raise_for_status().json()
                    self.assertEqual((preview["version"], preview["decision_records"], preview["decision_links"]), (30, 2, 4))
                    restored = self.client.post("/api/backups/restore", **options).raise_for_status().json()
                    root = "/api/novels/" + restored["id"]
                    copied = self.client.get(root + "/backup").raise_for_status().json()
                    entries = {item["name"]: item for item in self.client.get(root).json()["entities"]}
                    self.assertEqual(entries["青禾"]["content"], NEW)
                    self.assertEqual(entries["信标"]["content"], self.world["content"])
                    self.assertEqual(self.client.get(root + "/proposals").json(), [])
                    for name, category in (("青禾", "character"), ("信标", "world")):
                        key = entries[name]["id"]
                        target, = [item for item in copied["decision_links"] if item["target_type"] == category]
                        self.assertEqual(target["target_id"], key)
                        record, = [item for item in copied["decision_records"] if item["id"] == target["decision_id"]]
                        self.assertEqual(record["evidence"][0]["source_id"], key)
                        self.assertNotIn(key, [self.person["id"], self.world["id"]])
                    history, = self.client.get("/api/entities/" + entries["青禾"]["id"] + "/versions").json()
                    self.assertEqual(history["snapshot"]["content"], self.person["content"])
                    with main.database() as db:
                        self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_v29_chapters_remain_readable_and_new_link_types_need_v30(self):
        old = self.client.get(ROOT + "/backup").raise_for_status().json() | {"version": 29}
        self.assertEqual(self.client.post("/api/backups/restore", json=old).status_code, 201)
        self.decide(self.propose(self.world)).raise_for_status()
        package = self.client.get(ROOT + "/backup").raise_for_status().json()
        self.assertEqual(self.client.post("/api/backups/restore", json=package | {"version": 29}).status_code, 422)
        world, = [item for item in package["decision_links"] if item["target_type"] == "world"]
        world["target_id"] = self.person["id"]
        self.assertEqual(self.client.post("/api/backups/restore", json=package).status_code, 422)
        world["target_type"] = "character"
        self.assertEqual(self.client.post("/api/backups/restore", json=package).status_code, 422)

    def test_manual_world_link_survives_kind_change_and_restore(self):
        entry = self.entry("山灵", "传闻")
        payload = {"title": "一座山有了意识", "original_content": "传闻", "suggested_content": "角色",
                   "reason": "开始登场", "author_decision": "保留设定", "status": "accepted",
                   "links": [{"target_type": "world", "target_id": entry["id"]}]}
        self.client.post(ROOT + "/decisions", json=payload).raise_for_status()
        self.revise(entry, kind="角色")
        self.assertEqual(self.client.get(ROOT + "/decisions?target_type=character").json()["total"], 1)
        path = "/api/entities/" + entry["id"] + "/versions"
        version, = self.client.get(path).json()
        self.client.post(path + "/" + version["id"] + "/restore", json={"revision": 2}).raise_for_status()
        self.assertEqual(self.client.get(ROOT + "/decisions?target_type=world").json()["total"], 1)
        self.client.get(ROOT + "/backup").raise_for_status()

    def test_two_concurrent_approvals_have_one_winner_and_one_conflict(self):
        original = self.propose()
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(self.decide, original) for _ in range(2)]
            self.assertEqual(sorted(future.result().status_code for future in futures), [200, 409])
        self.assertEqual(self.current(self.person)["revision"], 2)
        self.assertEqual(len(self.client.get("/api/entities/" + self.person["id"] + "/versions").json()), 1)
        self.assertEqual(self.client.get(ROOT + "/decisions").json()["total"], 1)
