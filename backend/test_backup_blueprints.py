import json
import sqlite3
import tempfile
import unittest
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from unittest.mock import patch

from fastapi import HTTPException
from pydantic import ValidationError

from backend.app.core.database import upgrade_database
from backend.app.core.unit_of_work import UnitOfWork
from backend.app.repositories.blueprints import empty_modules
from backend.app.schemas.blueprints import MODULE_LIMIT, STAGES, BlueprintCreate, BlueprintModuleUpdate
from backend.app.schemas.writing import NovelCreate
from backend.app.services.backup_blueprints import (
    BackupBlueprint, read_blueprints, restore_blueprints, validate_blueprints,
)


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def identifier(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex}"


def snapshot() -> dict[str, Any]:
    modules = empty_modules()
    modules["world"] = {"content": "新版世界观", "decision": "rejected", "stale": False}
    modules["plot"] = {"content": "  未复核的剧情\r\n", "decision": "pending", "stale": True}
    return {
        "id": "blueprint-source", "novel_id": "novel-source", "revision": 7,
        "name": "雾港", "idea": "归航", "synopsis": "", "world": "海岛", "characters": "叶舟", "requirements": "",
        "modules": modules,
        "published": {"revision": 5, "created_at": "2026-12-02T00:00:00Z", "modules": {"world": "正式旧稿"}},
        "created_at": "2026-12-01T00:00:00Z", "updated_at": "2026-12-03T00:00:00Z",
    }


class BackupBlueprintModelTests(unittest.TestCase):
    def test_online_input_boundaries_and_historical_publication_round_trip_exactly(self):
        data = snapshot()
        text = "  海🌊\r\n".ljust(MODULE_LIMIT, "海")
        inputs = {key: "字" * 3000 for key in ("idea", "synopsis", "world", "characters", "requirements")}
        inputs.update(name="名" * 100, synopsis="   ", requirements="\n  作者要求。\t")
        profiles = {stage: "writer" if stage != "review" else "editor" for stage in STAGES}
        BlueprintCreate.model_validate(inputs | {"profiles": profiles})
        data.update(inputs, revision=2**53 - 1)
        for stage in STAGES:
            update = BlueprintModuleUpdate.model_validate({"content": text, "decision": "accepted", "revision": 2})
            data["modules"][stage] = {"content": update.content, "decision": update.decision, "stale": False}
            data["published"]["modules"][stage] = text[::-1]
        item = BackupBlueprint.model_validate_json(json.dumps(data, ensure_ascii=False))
        self.assertEqual(item.model_dump(mode="json"), data)
        self.assertEqual(BackupBlueprint.model_validate_json(item.model_dump_json()), item)

    def test_required_fields_and_strict_types_at_all_levels(self):
        for target in ((), ("modules", "world"), ("published",)):
            original = snapshot()
            for key in target:
                original = original[key]
            for field in original:
                with self.subTest(target=target, missing=field):
                    data = snapshot()
                    nested = data
                    for key in target:
                        nested = nested[key]
                    del nested[field]
                    with self.assertRaises(ValidationError):
                        BackupBlueprint.model_validate(data)
        invalid_fields: dict[str, list[object]] = {
            "id": ["", " ", "a b", "id\x00", "a" * 121, 12], "novel_id": [None, "\n", "a" * 121],
            "name": [" ", "字" * 101, False], "idea": ["\n", None, "字" * 3001], "synopsis": [None, "\x00"],
            "characters": ["字" * 3001], "world": [1, "\ud800"], "requirements": [[], "\x00"],
            "revision": [0, -1, True, "7", 7.0, 2**53], "created_at": ["", " ", 1], "updated_at": ["x" * 65, "x\x00"],
            "published": [False, [], "null", {}], "modules": [None, [], "{}", {}],
        }
        for field, values in invalid_fields.items():
            for value in values:
                with self.subTest(field=field, value_type=type(value)), self.assertRaises(ValidationError):
                    BackupBlueprint.model_validate(snapshot() | {field: value})

    def test_extra_keys_rejected_including_bindings_and_runtime_data(self):
        for target in ((), ("modules",), ("modules", "plot"), ("published",), ("published", "modules")):
            for field in ("profiles", "profiles_json", "agent_id", "provider_id", "api_key", "grants_json", "run", "other"):
                with self.subTest(target=target, field=field), self.assertRaises(ValidationError):
                    data = snapshot()
                    nested = data
                    for key in target:
                        nested = nested[key]
                    nested[field] = "不应进入作品包"
                    BackupBlueprint.model_validate(data)

    def test_only_exact_six_stages_and_valid_draft_states(self):
        for stage in STAGES:
            data = snapshot()
            module = data["modules"].pop(stage)
            with self.subTest(missing=stage), self.assertRaises(ValidationError):
                BackupBlueprint.model_validate(data)
            data["modules"]["invalid"] = module
            with self.subTest(replaced=stage), self.assertRaises(ValidationError):
                BackupBlueprint.model_validate(data)
        for stage, change in (
            ("world", {"decision": "approved"}), ("world", {"decision": True}), ("world", {"content": ""}),
            ("concept", {"content": "上游", "stale": True}), ("chapters", {"stale": True}),
            ("plot", {"decision": "accepted"}), ("plot", {"decision": "rejected"}), ("review", {"decision": "accepted"}),
            ("plot", {"stale": 1}), ("review", {"stale": "false"}), ("world", {"content": "\t"}),
            ("concept", {"content": "\x00"}), ("world", {"content": 1}), ("world", {"content": "文" * (MODULE_LIMIT + 1)}),
        ):
            data = snapshot()
            data["modules"][stage].update(change)
            with self.subTest(stage=stage, fields=list(change)), self.assertRaises(ValidationError):
                BackupBlueprint.model_validate(data)

    def test_published_content_is_a_nonempty_stage_subset_not_a_draft(self):
        changes: list[dict[str, object]] = [
            {"revision": 0}, {"revision": True}, {"revision": "5"}, {"revision": 8}, {"revision": 2**53},
            {"created_at": "\t"}, {"created_at": "t\x00"}, {"modules": {}}, {"modules": {"unknown": "正文"}},
            {"modules": {"plot": ""}}, {"modules": {"review": "  "}}, {"modules": {"world": "文" * (MODULE_LIMIT + 1)}},
            {"modules": {"world": "正文\x00"}}, {"modules": {"world": None}}, {"modules": snapshot()["modules"]},
        ]
        for change in changes:
            data = snapshot()
            data["published"].update(change)
            with self.subTest(fields=list(change)), self.assertRaises(ValidationError):
                BackupBlueprint.model_validate(data)
        data = snapshot()
        data["published"].update(revision=data["revision"], created_at=data["updated_at"])
        with self.assertRaises(ValidationError):
            BackupBlueprint.model_validate(data)
        data["modules"]["world"]["decision"] = "accepted"
        with self.assertRaises(ValidationError):
            BackupBlueprint.model_validate(data)
        data["modules"]["world"]["content"] = data["published"]["modules"]["world"]
        self.assertEqual(BackupBlueprint.model_validate(data).model_dump(), data)
        data["published"]["created_at"] = data["created_at"]
        with self.assertRaises(ValidationError):
            BackupBlueprint.model_validate(data)

    def test_duplicate_raw_json_keys_are_not_collapsed(self):
        source = json.dumps(snapshot())
        for original, replacement in (
            ('"id":', '"id":"other", "id":'), ('"stale":', '"stale":true,"stale":'),
            ('"revision": 5', '"revision": 4,"revision": 5'), ('"modules":', '"modules":{},"modules":'),
        ):
            with self.subTest(original=original), self.assertRaises(ValueError):
                BackupBlueprint.model_validate_json(source.replace(original, replacement, 1))
        for raw in ("[" * 2000 + "]" * 2000, source.replace('"revision": 5', '"revision": NaN'),
                    source.replace('"stale": false', '"stale": false, "st\\u0061le": false', 1)):
            with self.assertRaises(ValueError):
                BackupBlueprint.model_validate_json(raw)

    def test_ownership_and_identifiers_but_not_names_must_be_unique(self):
        first = BackupBlueprint.model_validate(snapshot())
        second = BackupBlueprint.model_validate(snapshot() | {"id": "another"})
        validate_blueprints([], first.novel_id)
        validate_blueprints([first, second], first.novel_id)
        with self.assertRaises(ValueError):
            validate_blueprints([first, first], first.novel_id)
        with self.assertRaises(ValueError):
            validate_blueprints([first], "different-novel")
        with self.assertRaises(ValueError):
            validate_blueprints([first.model_copy(update={"id": first.novel_id})], first.novel_id)
        second.modules["world"].stale = True
        with self.assertRaises(ValueError):
            validate_blueprints([first, second], first.novel_id)


class BackupBlueprintDatabaseTests(unittest.TestCase):
    path: Path
    source: str
    target: str
    foreign: str
    draft: str
    published: str
    expected: list[dict[str, Any]]

    @classmethod
    def setUpClass(cls) -> None:
        directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.path = Path(directory.name) / "blueprint-tests.sqlite3"
        upgrade_database(cls.path)
        with UnitOfWork(cls.path, now, identifier, len) as work:
            cls.source = work.novels.create(NovelCreate(title="原作"), "原作").id
            cls.target = work.novels.create(NovelCreate(title="副本"), "副本").id
            cls.foreign = work.novels.create(NovelCreate(title="另一本书"), "另一本书").id
            payload = BlueprintCreate.model_validate({
                "name": "灯塔", "idea": "离港", "world": "  岛屿\r\n", "characters": "叶舟与陈星",
                "synopsis": "港口的故事。", "requirements": "\t", "profiles": {
                    stage: "local-editor" if stage == "review" else "local-writer" for stage in STAGES
                },
            })
            repo = work.blueprints
            first = repo.create(cls.source, payload)
            blueprint = repo.get(cls.source, first["id"])
            repo.update_modules(blueprint, "world", "  正式规则。🌊\r\n", "accepted")
            repo.update_modules(blueprint, "characters", "## 叶舟\n身份：引航员", "accepted")
            repo.update_modules(blueprint, "review", "未采纳", "rejected")
            repo.publish(blueprint, ["characters", "world"])
            repo.update_modules(blueprint, "world", "新规则", "rejected")
            repo.create_run(blueprint, "plot", {"test_only": "local-grant"})
            cls.draft = repo.create(cls.source, payload)["id"]
            repo.create(cls.foreign, payload)
            cls.expected = [{key: value for key, value in item.items() if key not in ("profiles", "run")}
                            for item in repo.list(cls.source)]
            cls.expected.sort(key=lambda item: (item["created_at"], item["id"]))
            cls.published = blueprint.id

    def setUp(self) -> None:
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        with closing(sqlite3.connect(self.path)) as template:
            template.backup(self.db)

    def test_read_queries_only_portable_columns_in_the_requested_book(self):
        self.db.execute("UPDATE book_blueprints SET profiles_json='not json'")
        self.db.execute("UPDATE book_blueprints SET modules_json='broken' WHERE novel_id=?", (self.foreign,))

        def guard(action, table, column, database, trigger):
            if action == sqlite3.SQLITE_READ and (table != "book_blueprints" or column == "profiles_json"):
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        self.db.set_authorizer(guard)
        data = read_blueprints(self.db, self.source)
        self.assertEqual(data, self.expected)
        self.assertEqual(read_blueprints(self.db, self.target), [])
        self.assertEqual(read_blueprints(self.db, "' OR 1=1 --"), [])
        self.assertNotIn("local-", json.dumps(data))
        self.assertTrue(data[0]["modules"]["characters"]["stale"])
        self.assertEqual(data[0]["modules"]["review"]["decision"], "rejected")
        self.assertEqual(data[0]["published"]["modules"]["world"], "  正式规则。🌊\r\n")
        self.assertIsNone(data[1]["published"])

    def test_restore_remaps_only_ids_clears_assignments_and_preserves_independent_snapshots(self):
        items = [BackupBlueprint.model_validate(row) for row in read_blueprints(self.db, self.source)]
        mapping = {item.id: identifier("blueprint") for item in items}
        original = mapping.copy()
        restore_blueprints(self.db, items, self.target, mapping)
        self.assertTrue(self.db.in_transaction)
        self.assertEqual(mapping, original)
        expected = [item | {"id": mapping[item["id"]], "novel_id": self.target} for item in self.expected]
        expected.sort(key=lambda item: (item["created_at"], item["id"]))
        self.assertEqual(read_blueprints(self.db, self.target), expected)
        self.assertEqual(read_blueprints(self.db, self.source), self.expected)
        self.assertEqual([item.model_dump() for item in items], self.expected)
        rows = self.db.execute("SELECT id,profiles_json,published_json FROM book_blueprints WHERE novel_id=?", (self.target,))
        for row in rows:
            self.assertEqual(json.loads(row["profiles_json"]), dict.fromkeys(STAGES, ""))
            self.assertEqual(row["published_json"] is None, row["id"] == mapping[self.draft])
        self.assertEqual(self.db.execute("SELECT novel_id FROM book_blueprint_runs").fetchall()[0][0], self.source)
        self.assertEqual(self.db.execute("SELECT count(*) FROM book_blueprint_runs").fetchone()[0], 1)
        self.assertEqual(self.db.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.db.rollback()
        self.assertEqual(read_blueprints(self.db, self.target), [])

    def test_invalid_database_json_and_payloads_fail_closed_with_409(self):
        row = self.db.execute("SELECT modules_json,published_json FROM book_blueprints WHERE id=?", (self.published,)).fetchone()
        modules, published = row
        invalid_columns: dict[str, list[object]] = {
            "modules_json": ["", "null", "{}", "{", "[]", modules.encode(), "[" * 2000 + "]" * 2000,
                             modules.replace('"world":', '"world":{},"world":', 1),
                             modules.replace('"stale":', '"stale":true,"stale":', 1),
                             modules.replace('"decision":', '"grants":"local-grant","decision":', 1)],
            "published_json": ["", "null", "false", "{}", "[]", "invalid", published.encode(),
                               published.replace('"world":', '"world":"x","world":', 1),
                               published.replace('"revision":', '"revision":1,"revision":', 1),
                               published.replace('"revision":', '"worker_id":"local-grant","revision":', 1),
                               json.dumps(json.loads(published) | {"revision": 999})],
            "idea": ["  ", "损坏\x00正文"], "revision": [1.5, 2**53],
        }
        for column, values in invalid_columns.items():
            for value in values:
                with self.subTest(column=column, value_type=type(value)):
                    self.db.execute(f"UPDATE book_blueprints SET {column}=? WHERE id=?", (value, self.published))
                    with self.assertRaises(HTTPException) as error:
                        read_blueprints(self.db, self.source)
                    self.assertEqual(error.exception.status_code, 409)
                    self.assertNotIn("local-grant", error.exception.detail)
                    self.db.rollback()
        self.assertEqual(read_blueprints(self.db, self.source), self.expected)

    def test_export_checks_cumulative_utf8_size_and_rejects_oversized_raw_json(self):
        sizes = [len(BackupBlueprint.model_validate(item).model_dump_json().encode()) for item in self.expected]
        with patch("backend.app.services.backup_blueprints._MAX_BYTES", sum(sizes) - 1):
            with self.assertRaises(HTTPException) as error:
                read_blueprints(self.db, self.source)
            self.assertEqual(error.exception.status_code, 413)
            self.db.execute("UPDATE book_blueprints SET modules_json=? WHERE id=?", (" " * sum(sizes), self.draft))
            with self.assertRaises(HTTPException) as error:
                read_blueprints(self.db, self.source)
            self.assertEqual(error.exception.status_code, 413)

    def test_caller_savepoint_undoes_partial_writes_and_sql_errors_propagate(self):
        items = [BackupBlueprint.model_validate(row) for row in self.expected]
        mapping = {self.source: self.target, items[0].id: "new-blueprint", items[1].id: self.published}
        self.db.execute("SAVEPOINT restore_project_backup")
        with self.assertRaises(sqlite3.IntegrityError):
            restore_blueprints(self.db, items, self.target, mapping)
        self.db.execute("ROLLBACK TO SAVEPOINT restore_project_backup")
        self.db.execute("RELEASE SAVEPOINT restore_project_backup")
        self.assertEqual(read_blueprints(self.db, self.target), [])
        self.assertEqual(read_blueprints(self.db, self.source), self.expected)

    def test_no_implicit_ids_or_cross_book_input_and_no_side_effects_for_empty_lists(self):
        restore_blueprints(self.db, [], self.target, {})
        self.assertFalse(self.db.in_transaction)
        item = BackupBlueprint.model_validate(self.expected[0])
        with self.assertRaises(KeyError):
            restore_blueprints(self.db, [item], self.target, {})
        with self.assertRaises(ValueError):
            restore_blueprints(self.db, [item], self.target, {self.source: self.foreign, item.id: "new"})
        other = BackupBlueprint.model_validate(read_blueprints(self.db, self.foreign)[0])
        with self.assertRaises(ValueError):
            restore_blueprints(self.db, [item, other], self.target, {item.id: "first", other.id: "second"})
        self.assertEqual(read_blueprints(self.db, self.target), [])
