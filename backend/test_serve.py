import json
import os
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch

from scripts import serve


class ServeTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.enterContext(patch.object(serve, "ROOT", self.root))
        self.enterContext(patch.object(serve, "occupied", return_value=False))
        self.enterContext(patch.object(sys, "argv", ["serve.py"]))
        self.enterContext(patch("builtins.print"))
        self.build = self.enterContext(patch.object(subprocess, "run"))
        self.spawn = self.enterContext(patch.object(subprocess, "Popen"))
        self.stop = self.enterContext(patch.object(serve, "stop_processes"))
        (self.root / "package.json").write_text(json.dumps({"version": "1.8.19"}), encoding="utf-8")
        self.marker = self.root / ".next" / "BUILD_ID"
        self.marker.parent.mkdir()

    def test_current_release_is_reused_and_project_interpreter_is_preferred(self):
        self.marker.write_text("1.8.19-build1", encoding="utf-8")
        self.assertEqual(serve.backend_python(), sys.executable)
        interpreter = self.root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        interpreter.parent.mkdir(parents=True)
        interpreter.touch()
        self.spawn.return_value.poll.side_effect = KeyboardInterrupt
        serve.main()
        self.assertEqual(self.spawn.call_args_list[0].args[0][0], str(interpreter))
        self.assertEqual(self.spawn.call_args_list[1].args[0], [serve.NPM, "run", "start"])
        self.build.assert_not_called()
        self.stop.assert_called_once()

    def test_missing_legacy_and_stale_builds_are_replaced_before_starting(self):
        def rebuild(command, cwd):
            self.assertEqual(command, [serve.NPM, "run", "build"])
            self.assertEqual(cwd, self.root)
            self.spawn.assert_not_called()
            self.marker.write_text("1.8.19-fresh", encoding="utf-8")
            return subprocess.CompletedProcess(command, 0)

        self.build.side_effect = rebuild
        for marker in (None, b"legacy", b"1.8.18-old", b"1.8.190-other", b"1.8.19-", b"\xff"):
            with self.subTest(marker=marker):
                if marker is not None:
                    self.marker.write_bytes(marker)
                serve.ensure_build()
                self.assertTrue(serve.current_build("1.8.19"))
        self.assertEqual(self.build.call_count, 6)

    def test_build_failure_or_stale_output_never_starts_backend(self):
        for code in (0, 1):
            with self.subTest(code=code), self.assertRaisesRegex(SystemExit, "build failed"):
                self.build.return_value.returncode = code
                serve.main()
        self.spawn.assert_not_called()

    def test_occupied_port_prevents_build_and_database_startup(self):
        with patch.object(serve, "occupied", side_effect=[False, True]), self.assertRaisesRegex(SystemExit, "8787"):
            serve.main()
        self.build.assert_not_called()
        self.spawn.assert_not_called()

    def test_dev_does_not_rebuild_and_unexpected_exit_is_not_success(self):
        for service, codes in (("FastAPI", (1, None)), ("Next.js", (None, 0))):
            processes = [Mock(), Mock()]
            for process, code in zip(processes, codes):
                process.poll.return_value = code
            self.spawn.side_effect = processes
            with self.subTest(service=service), patch.object(sys, "argv", ["serve.py", "--dev"]), \
                    self.assertRaisesRegex(SystemExit, service):
                serve.main()
            self.stop.assert_called_with(processes)
            self.assertIn("--reload", self.spawn.call_args_list[-2].args[0])
            self.assertEqual(self.spawn.call_args.args[0][-1], "dev")
        self.build.assert_not_called()

    def test_partial_launch_cleans_up_only_started_process(self):
        self.marker.write_text("1.8.19-ready", encoding="utf-8")
        backend = Mock()
        self.spawn.side_effect = [backend, FileNotFoundError("npm")]
        with self.assertRaises(FileNotFoundError):
            serve.main()
        self.stop.assert_called_once_with([backend])


@unittest.skipUnless(os.name == "posix", "POSIX process groups")
class ShutdownTests(unittest.TestCase):
    def test_terminates_own_groups_and_reaps_after_timeout(self):
        backend, frontend = Mock(pid=101), Mock(pid=102)
        backend.wait.side_effect = [subprocess.TimeoutExpired("uvicorn", 8), 0]
        with patch.object(os, "killpg") as send:
            serve.stop_processes([backend, frontend])
        self.assertEqual(send.call_args_list, [
            call(101, signal.SIGTERM), call(102, signal.SIGTERM), call(101, signal.SIGKILL),
        ])
        self.assertEqual(backend.wait.call_count, 2)
        frontend.wait.assert_called_once_with(timeout=8)
