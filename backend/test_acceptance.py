import io
import json
import os
import socket
import stat
import tempfile
import unittest
from contextlib import nullcontext, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from backend import acceptance, main
from backend.app.core import secrets


def example_suite(outcome):
    class Example(unittest.TestCase):
        def runTest(self):
            if outcome == "failure":
                self.fail("private fixture payload must never enter report")
            if outcome == "error":
                raise RuntimeError("private fixture path must never enter report")
            if outcome == "skip":
                self.skipTest("private fixture skip reason")
            if outcome == "subtest":
                with self.subTest(content="private fixture subtest"):
                    self.fail("private fixture body")
    return unittest.TestSuite([Example()])


class OfflineAcceptanceTests(unittest.TestCase):
    def check(self, suite):
        with patch.object(unittest.TestLoader, "loadTestsFromNames", return_value=suite):
            return acceptance.run_check("project-roundtrip")

    def report(self, passed=True):
        def result(name):
            return {"name": name, "status": "passed" if passed else "failed"}
        with patch.object(acceptance, "offline_environment", nullcontext), patch.object(acceptance, "run_check", result):
            return acceptance.run_acceptance()

    def test_manifest_targets_exist_and_do_not_silently_discover_unrelated_tests(self):
        with acceptance.offline_environment():
            for check in acceptance.CHECKS.values():
                with self.subTest(targets=check["targets"]):
                    loader = unittest.TestLoader()
                    suite = loader.loadTestsFromNames(check["targets"])
                    self.assertEqual(loader.errors, [])
                    self.assertGreater(suite.countTestCases(), 0)
                    self.assertNotIn("backend.test_acceptance", str(suite))

    def test_success_requires_all_expected_cases_to_actually_run(self):
        result = self.check(example_suite("success"))
        self.assertEqual(result["status"], "passed")
        self.assertEqual((result["expected_tests"], result["tests_run"]), (1, 1))
        self.assertEqual((result["failures"], result["errors"], result["skipped"]), (0, 0, 0))
        self.assertEqual(self.check(unittest.TestSuite())["status"], "failed")

    def test_failures_errors_subtests_and_skips_are_not_marked_verified_or_leaked(self):
        for outcome, field in (("failure", "failures"), ("error", "errors"), ("subtest", "failures"), ("skip", "skipped")):
            with self.subTest(outcome=outcome):
                result = self.check(example_suite(outcome))
                self.assertEqual(result["status"], "failed")
                self.assertEqual(result[field], 1)
                encoded = json.dumps(result)
                self.assertNotIn("private fixture", encoded)
                self.assertNotIn("Traceback", encoded)

    def test_expected_failure_and_unexpected_success_are_not_full_verification(self):
        for should_fail in (True, False):
            class Example(unittest.TestCase):
                @unittest.expectedFailure
                def runTest(self):
                    if should_fail:
                        self.fail("private fixture")
            result = self.check(unittest.TestSuite([Example()]))
            self.assertEqual(result["status"], "failed")
            self.assertEqual(result["expected_failures" if should_fail else "unexpected_successes"], 1)

    def test_loader_and_suite_errors_are_explicit_without_traceback_payload(self):
        def broken_load(loader, names):
            loader.errors.append("private fixture")
            return unittest.TestSuite()
        with patch.object(unittest.TestLoader, "loadTestsFromNames", broken_load):
            result = acceptance.run_check("project-roundtrip")
        self.assertEqual(result["status"], "load_error")
        self.assertEqual(result["tests_run"], 0)
        suite = example_suite("success")
        with patch.object(suite, "run", side_effect=RuntimeError("private fixture")):
            result = self.check(suite)
        self.assertEqual(result["status"], "error")
        self.assertNotIn("private fixture", json.dumps(result))

    def test_partial_selection_and_all_passes_never_claim_complete_phase_or_real_models(self):
        for names in (None, ["project-roundtrip"]):
            with patch.object(acceptance, "offline_environment", nullcontext), patch.object(
                acceptance, "run_check", side_effect=lambda name: {"name": name, "status": "passed"},
            ):
                report = acceptance.run_acceptance(names)
            self.assertTrue(report["selected_checks_passed"])
            self.assertEqual(report["all_catalog_checks_selected"], names is None)
            self.assertEqual(report["model_mode"], "offline_mock")
            self.assertTrue(report["limitations"])
            for field in ("real_model_verified", "browser_verified", "phase_10_complete", "document_acceptance_complete"):
                self.assertIs(report[field], False)
            self.assertNotIn("database", report)
            self.assertNotIn("api_key", report)

    def test_unknown_empty_duplicate_and_failed_selections_cannot_report_success(self):
        with patch.object(acceptance, "offline_environment", side_effect=AssertionError("must not start")):
            for selected in ([], ["missing"], ["project-roundtrip", "project-roundtrip"]):
                with self.subTest(selected=selected), self.assertRaises(ValueError):
                    acceptance.run_acceptance(selected)
        self.assertFalse(self.report(False)["selected_checks_passed"])

    def test_environment_uses_temporary_paths_masks_credentials_and_restores_after_error(self):
        original_database = main.DATABASE
        original_local_env = secrets.LOCAL_ENV_FILE
        original_connect = socket.socket.connect
        values = {"OPENAI_API_KEY": "private fixture", "NOVELOS_PROVIDER_KEY_TEST": "private fixture", "OPENAI_BASE_URL": "https://unused.invalid"}
        captured_store = main.SECRET_STORE
        with patch.dict(os.environ, values):
            with self.assertRaisesRegex(RuntimeError, "sentinel"):
                with acceptance.offline_environment() as root:
                    for key in values:
                        self.assertEqual(os.environ[key], "")
                    self.assertEqual(main.DATABASE.parent, root)
                    self.assertEqual(Path(os.environ["NOVELOS_DATABASE"]).parent, root)
                    self.assertEqual(secrets.LOCAL_ENV_FILE.parent, root)
                    self.assertEqual(secrets.LocalSecretStore().get(), "")
                    self.assertIs(main.SECRET_STORE, captured_store)
                    self.assertEqual(captured_store.get(), "")
                    self.assertEqual(os.environ["NOVELOS_REQUIRE_AUTH"], "0")
                    self.assertEqual(os.environ["NOVELOS_SECRET_BACKEND"], "file")
                    self.assertFalse(main.DATABASE.exists())
                    self.assertEqual(main.WORKERS, set())
                    raise RuntimeError("sentinel")
            self.assertEqual({key: os.environ[key] for key in values}, values)
        self.assertFalse(root.exists())
        self.assertEqual(main.DATABASE, original_database)
        self.assertEqual(secrets.LOCAL_ENV_FILE, original_local_env)
        self.assertIs(socket.socket.connect, original_connect)

    def test_inet_connections_datagrams_dns_and_port_listeners_are_blocked(self):
        with acceptance.offline_environment():
            for family in (socket.AF_INET, socket.AF_INET6):
                with socket.socket(family, socket.SOCK_STREAM) as connection:
                    for operation, args in (("connect", (("127.0.0.1", 1),)), ("connect_ex", (("127.0.0.1", 1),)),
                                            ("bind", (("127.0.0.1", 0),)), ("listen", (1,)),
                                            ("send", (b"fixture",)), ("sendall", (b"fixture",))):
                        with self.subTest(family=family, operation=operation), self.assertRaises(RuntimeError):
                            getattr(connection, operation)(*args)
                with socket.socket(family, socket.SOCK_DGRAM) as connection:
                    with self.assertRaises(RuntimeError):
                        connection.sendto(b"fixture", ("127.0.0.1", 1))
            with self.assertRaises(RuntimeError):
                socket.getaddrinfo("unused.invalid", 443)
            left, right = socket.socketpair()
            with left, right:
                left.sendall(b"local")
                self.assertEqual(right.recv(5), b"local")

    def test_report_is_private_exclusive_and_does_not_replace_files_or_symlinks(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "report.json"
            acceptance.write_report(target, "report")
            self.assertEqual(target.read_text(), "report")
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)
            with self.assertRaises(FileExistsError):
                acceptance.write_report(target, "replacement")
            linked = Path(directory) / "link.json"
            linked.symlink_to(target)
            with self.assertRaises(FileExistsError):
                acceptance.write_report(linked, "replacement")
            self.assertEqual(target.read_text(), "report")
            self.assertTrue(linked.is_symlink())
            with self.assertRaises(FileNotFoundError):
                acceptance.write_report(Path(directory) / "missing" / "report.json", "report")

    def test_list_never_runs_checks_or_writes_a_report(self):
        output = io.StringIO()
        with tempfile.TemporaryDirectory() as directory, redirect_stdout(output), patch.object(acceptance, "run_acceptance") as run:
            path = Path(directory) / "report.json"
            self.assertEqual(acceptance.main(["--list", "--json-output", str(path)]), 0)
            run.assert_not_called()
            self.assertFalse(path.exists())
        for name in acceptance.CHECKS:
            self.assertIn(name, output.getvalue())

    def test_cli_json_and_exit_codes_describe_selected_checks_not_global_completion(self):
        for passed in (True, False):
            output = io.StringIO()
            report = self.report(passed)
            with patch.object(acceptance, "run_acceptance", return_value=report) as run, redirect_stdout(output):
                code = acceptance.main(["--check", "project-roundtrip"])
            self.assertEqual(code, 0 if passed else 1)
            self.assertEqual(json.loads(output.getvalue()), report)
            self.assertFalse(report["phase_10_complete"])
            run.assert_called_once_with(["project-roundtrip"])

    def test_cli_writes_json_and_does_not_leak_path_or_exception_on_output_failure(self):
        report = self.report()
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "report.json"
            with patch.object(acceptance, "run_acceptance", return_value=report), redirect_stdout(io.StringIO()):
                self.assertEqual(acceptance.main(["--json-output", str(target)]), 0)
            self.assertEqual(json.loads(target.read_text()), report)
            errors, output = io.StringIO(), io.StringIO()
            with patch.object(acceptance, "run_acceptance", return_value=report), redirect_stderr(errors), redirect_stdout(output):
                self.assertEqual(acceptance.main(["--json-output", str(target)]), 2)
            self.assertNotIn(directory, errors.getvalue())
            self.assertNotIn("Traceback", errors.getvalue())
            self.assertEqual(output.getvalue(), "")
            self.assertEqual(json.loads(target.read_text()), report)

    def test_cli_rejects_unknown_and_duplicate_checks_before_execution(self):
        with patch.object(acceptance, "run_acceptance") as run:
            for args in (["--check", "missing"], ["--check", "project-roundtrip", "--check", "project-roundtrip"]):
                with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
                    acceptance.main(args)
                self.assertEqual(caught.exception.code, 2)
            run.assert_not_called()
