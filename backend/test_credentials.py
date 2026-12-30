import io
import os
import sys
import tempfile
import traceback
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from backend import credentials
from backend.app.core import keyring_store, secrets
from backend.app.core.keyring_store import KeyringStoreError
from backend.app.core.secrets import SECRET_NAME, LocalSecretStore


REFERENCE = "agent-provider-fixture"
PROVIDER = LocalSecretStore._environment_name(REFERENCE)
VALUE = "dummy-key-fixture"
MODE = "NOVELOS_SECRET_BACKEND"


class MemoryKeyring:
    def __init__(self) -> None:
        self.data: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, username: str) -> str | None:
        return self.data.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        self.data[service, username] = password

    def delete_password(self, service: str, username: str) -> None:
        del self.data[service, username]


class IsolatedCredentials(unittest.TestCase):
    def setUp(self) -> None:
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(folder) / ".env.local"
        self.enterContext(patch.object(secrets, "LOCAL_ENV_FILE", self.path))
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.enterContext(patch.dict(sys.modules, {"keyring": None}))
        self.importer = self.enterContext(patch.object(keyring_store, "import_module"))

    def source(self, content: str) -> bytes:
        data = content.encode("utf-8")
        self.path.write_bytes(data)
        self.path.chmod(0o600)
        return data


class BackendSelectionTests(IsolatedCredentials):
    def test_file_default_is_lazy_and_unknown_mode_fails_closed(self) -> None:
        store = LocalSecretStore()
        store.set(VALUE)
        self.assertEqual(store.get(), VALUE)
        self.assertNotIn(SECRET_NAME, os.environ)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        os.environ[MODE] = VALUE
        with self.assertRaises(ValueError) as error:
            LocalSecretStore()
        self.assertNotIn(VALUE, str(error.exception))
        self.importer.assert_not_called()

    def test_supported_platforms_load_only_native_backends_lazily(self) -> None:
        os.environ[MODE] = "keyring"
        for platform, module, name in (
            ("darwin", "keyring.backends.macOS", "Keyring"),
            ("win32", "keyring.backends.Windows", "WinVaultKeyring"),
            ("linux", "keyring.backends.SecretService", "Keyring"),
        ):
            with self.subTest(platform=platform), patch.object(sys, "platform", platform):
                backend = type(name, (MemoryKeyring,), {"__module__": module, "priority": 5})
                self.importer.return_value = SimpleNamespace(**{name: backend})
                store = LocalSecretStore()
                self.importer.assert_not_called()
                self.assertEqual(store.get(), "")
                self.assertFalse(store.has_for_reference(REFERENCE))
                self.importer.assert_called_once_with(module)
                self.importer.reset_mock()

    def test_keyring_missing_or_unsafe_never_falls_back_to_file(self) -> None:
        original = self.source(f"{SECRET_NAME}={VALUE}\n")
        os.environ[MODE] = "keyring"
        with patch.object(sys, "platform", "darwin"):
            for module, priority in (("keyrings.alt.file", 5), ("keyring.backends.macOS", 0)):
                backend = type("Keyring", (MemoryKeyring,), {"__module__": module, "priority": priority})
                self.importer.return_value = SimpleNamespace(Keyring=backend)
                with self.assertRaises(KeyringStoreError):
                    LocalSecretStore().get()
            self.importer.side_effect = ImportError(VALUE)
            store = LocalSecretStore()
            with self.assertRaises(KeyringStoreError):
                store.get()
            with self.assertRaises(KeyringStoreError):
                store.set("new-dummy")
            with self.assertRaises(KeyringStoreError):
                store.delete_for_reference(SECRET_NAME)
            self.assertEqual(self.path.read_bytes(), original)
            self.assertNotIn(SECRET_NAME, os.environ)
            self.importer.reset_mock()
            os.environ[SECRET_NAME] = "override"
            self.assertEqual(store.get(), "override")
            del os.environ[SECRET_NAME]
            for key in ("PYTHON_KEYRING_BACKEND", "KEYRING_PROPERTY_PRIORITY"):
                with patch.dict(os.environ, {key: "keyrings.alt.file.PlaintextKeyring"}):
                    with self.assertRaises(KeyringStoreError):
                        store.get()
            self.importer.assert_not_called()


class MemoryCredentials(IsolatedCredentials):
    def setUp(self) -> None:
        super().setUp()
        self.ring = MemoryKeyring()
        self.factory = self.enterContext(patch.object(keyring_store, "_native_backend", return_value=self.ring))
        os.environ[MODE] = "keyring"
        self.store = LocalSecretStore()


class LocalStoreTests(MemoryCredentials):
    def test_provider_default_and_workspaces_are_isolated(self) -> None:
        original = self.source(f"{SECRET_NAME}=file-only\n")
        self.assertEqual(self.store.get(), "")
        self.store.set(VALUE)
        self.store.set_for_reference(REFERENCE, "provider-dummy")
        self.assertEqual(self.store.get(), VALUE)
        self.assertEqual(LocalSecretStore().get_for_reference(REFERENCE), "provider-dummy")
        self.assertNotIn(REFERENCE, repr(self.ring.data.keys()))
        self.assertNotIn(VALUE, repr(self.ring.data.keys()))
        with patch.object(secrets, "LOCAL_ENV_FILE", self.path.parent / "other" / self.path.name):
            self.assertEqual(LocalSecretStore().get(), "")
        self.store.delete_for_reference(REFERENCE)
        self.store.delete_for_reference(REFERENCE)
        self.assertFalse(self.store.has_for_reference(REFERENCE))
        self.assertEqual(self.store.get(), VALUE)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertNotIn(SECRET_NAME, os.environ)
        self.assertNotIn(PROVIDER, os.environ)

    def test_environment_wins_without_being_written_or_removed(self) -> None:
        for mode in ("file", "keyring"):
            with self.subTest(mode=mode), patch.dict(os.environ, {MODE: mode}):
                store = LocalSecretStore()
                with patch.dict(os.environ, {SECRET_NAME: " environment ", PROVIDER: "provider-env"}):
                    store.set(VALUE)
                    store.set_for_reference(REFERENCE, "provider-stored")
                    self.assertEqual(store.get(), "environment")
                    store.delete_for_reference(REFERENCE)
                    self.assertEqual(store.get_for_reference(REFERENCE), "provider-env")
                    self.assertEqual(os.environ[SECRET_NAME], " environment ")
                self.assertEqual(store.get(), VALUE)
                self.assertFalse(store.has_for_reference(REFERENCE))

    def test_references_and_invalid_values_are_rejected_before_access(self) -> None:
        for reference in ("", "a" * 121, "../secret", "provider\n"):
            with self.assertRaises(ValueError):
                self.store.get_for_reference(reference)
            with self.assertRaises(ValueError):
                self.store.set_for_reference(reference, VALUE)
            with self.assertRaises(ValueError):
                self.store.delete_for_reference(reference)
        for value in ("", " \t ", "a\nb", "a\rb", "a\x00b"):
            with self.assertRaises(ValueError):
                self.store.set(value)
        self.factory.assert_not_called()

    def test_keyring_failures_are_redacted_and_silent_writes_or_deletes_fail(self) -> None:
        for method, operation in (
            ("get_password", self.store.get),
            ("set_password", lambda: self.store.set(VALUE)),
            ("delete_password", lambda: self.store.delete_for_reference(SECRET_NAME)),
        ):
            self.store.set(VALUE)
            with patch.object(self.ring, method, side_effect=RuntimeError(VALUE)):
                with self.assertRaises(KeyringStoreError) as caught:
                    operation()
                self.assertNotIn(VALUE, "".join(traceback.format_exception(caught.exception)))
                self.assertIsNone(caught.exception.__context__)
        with patch.object(self.ring, "set_password"):
            with self.assertRaises(KeyringStoreError):
                self.store.set("other-value")
        with patch.object(self.ring, "delete_password"):
            with self.assertRaises(KeyringStoreError):
                self.store.delete_for_reference(SECRET_NAME)
        self.assertFalse(self.path.exists())

    def test_concurrent_independent_store_instances_do_not_lose_updates(self) -> None:
        def write(index: int) -> None:
            store = LocalSecretStore()
            ref = f"agent-provider-{index}"
            store.set_for_reference(ref, f"dummy-{index}")
            if index % 2:
                store.delete_for_reference(ref)

        for mode in ("keyring", "file"):
            with self.subTest(mode=mode), patch.dict(os.environ, {MODE: mode}):
                with ThreadPoolExecutor(max_workers=8) as pool:
                    list(pool.map(write, range(24)))
                store = LocalSecretStore()
                for index in range(24):
                    expected = "" if index % 2 else f"dummy-{index}"
                    self.assertEqual(store.get_for_reference(f"agent-provider-{index}"), expected)


class MigrationTests(MemoryCredentials):
    def cli(self, *args: str, exit_code: int = 0) -> str:
        out = io.StringIO()
        err = io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            result = credentials.main(args)
        self.assertEqual(result, exit_code)
        self.assertEqual(out.getvalue() if exit_code else err.getvalue(), "")
        output = out.getvalue() + err.getvalue()
        for private in (VALUE, PROVIDER, REFERENCE, "dummy-override", str(self.path)):
            self.assertNotIn(private, output)
        return output

    def test_preview_noop_and_invalid_invocations_never_open_keyring(self) -> None:
        self.assertIn("0", self.cli("migrate", "--apply"))
        self.assertFalse(self.path.exists())
        original = self.source(f"{SECRET_NAME}={VALUE}\n")
        self.assertIn("1", self.cli("migrate"))
        self.assertIn("1", self.cli("migrate", "--dry-run"))
        self.cli("--help")
        self.cli("migrate", "--apply", VALUE, exit_code=2)
        self.cli(VALUE, exit_code=2)
        del os.environ[MODE]
        self.cli("migrate", "--apply", exit_code=1)
        self.factory.assert_not_called()
        self.assertEqual(self.path.read_bytes(), original)

    def test_migration_preserves_all_other_bytes_and_ignores_environment_values(self) -> None:
        start = "\ufeff# 测试\r\nOTHER_SETTING=keep\n\n"
        end = f"NOVELOS_PROVIDER_KEY_TEST=untouched\r\n#{SECRET_NAME}=comment\nEND=no-newline"
        self.source(start + f' {SECRET_NAME} = "{VALUE}"\r\n{PROVIDER}=raw-dummy\n{PROVIDER}="raw-dummy"\n' + end)
        with patch.dict(os.environ, {SECRET_NAME: "dummy-override", PROVIDER: "dummy-override"}):
            self.assertIn("2", self.cli("migrate", "--apply"))
            self.assertEqual(self.store.get(), "dummy-override")
            self.assertEqual(self.store.get_for_reference(REFERENCE), "dummy-override")
        self.assertEqual(self.store.get(), VALUE)
        self.assertEqual(self.store.get_for_reference(REFERENCE), "raw-dummy")
        self.assertEqual(self.path.read_bytes(), (start + end).encode())
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.factory.reset_mock()
        self.assertIn("0", self.cli("migrate", "--apply"))
        self.factory.assert_not_called()

    def test_preexisting_identical_destinations_are_verified_without_overwriting(self) -> None:
        self.store.set_for_reference(REFERENCE, VALUE)
        self.source(f"{PROVIDER}={VALUE}\n")
        with patch.object(self.ring, "set_password") as write:
            self.assertIn("1", self.cli("migrate", "--apply"))
            write.assert_not_called()
        self.assertEqual(self.path.read_bytes(), b"")
        self.assertEqual(self.store.get_for_reference(REFERENCE), VALUE)

    def test_duplicate_conflicts_and_invalid_inputs_are_rejected_before_writes(self) -> None:
        for bad in (f"{PROVIDER}=different", f'{SECRET_NAME}="unterminated',
                    f"{SECRET_NAME}=null", f'{SECRET_NAME}="a\\nb"', f"{SECRET_NAME}="):
            with self.subTest(bad=bad):
                original = self.source(f"{PROVIDER}={VALUE}\n{bad}\n")
                self.cli("migrate", "--apply", exit_code=1)
                self.assertEqual(self.path.read_bytes(), original)
        self.factory.assert_not_called()

    def test_destination_conflict_prevents_the_entire_batch(self) -> None:
        self.store.set_for_reference(REFERENCE, "existing-dummy")
        original = self.source(f"{SECRET_NAME}={VALUE}\n{PROVIDER}={VALUE}\n")
        with patch.object(self.ring, "set_password") as write:
            self.cli("migrate", "--apply", exit_code=1)
            write.assert_not_called()
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(self.store.get(), "")
        self.assertEqual(self.store.get_for_reference(REFERENCE), "existing-dummy")

    def test_insecure_permissions_and_links_are_rejected_without_access(self) -> None:
        original = self.source(f"{SECRET_NAME}={VALUE}\n")
        self.path.chmod(0o644)
        self.cli("migrate", "--apply", exit_code=1)
        with patch.dict(os.environ, {MODE: "file"}), self.assertRaises(PermissionError):
            LocalSecretStore().get()
        self.path.chmod(0o600)
        other = self.path.with_name("source")
        self.path.rename(other)
        self.path.symlink_to(other)
        self.cli("migrate", "--apply", exit_code=1)
        self.path.unlink()
        self.path.hardlink_to(other)
        self.cli("migrate", "--apply", exit_code=1)
        self.assertEqual(other.read_bytes(), original)
        self.factory.assert_not_called()

    def test_write_readback_bypasses_environment_and_prevents_false_success(self) -> None:
        original = self.source(f"{PROVIDER}={VALUE}\n")
        with patch.dict(os.environ, {PROVIDER: VALUE}), patch.object(self.ring, "set_password"):
            self.cli("migrate", "--apply", exit_code=1)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(self.ring.data, {})

    def test_partial_write_failure_rolls_back_new_entries_and_redacts_backend_error(self) -> None:
        original = self.source(f"{SECRET_NAME}={VALUE}\n{PROVIDER}={VALUE}\n")
        save = self.ring.set_password

        def interrupted(service: str, name: str, value: str) -> None:
            save(service, name, value)
            if name == PROVIDER:
                raise RuntimeError(f"{VALUE} {PROVIDER}")

        with patch.object(self.ring, "set_password", interrupted):
            self.cli("migrate", "--apply", exit_code=1)
        self.assertEqual(self.ring.data, {})
        self.assertEqual(self.path.read_bytes(), original)

    def test_conflict_after_initial_check_is_not_overwritten(self) -> None:
        original = self.source(f"{PROVIDER}={VALUE}\n")
        with patch.object(self.ring, "get_password", side_effect=[None, "changed-dummy"]):
            with patch.object(self.ring, "set_password") as write:
                self.cli("migrate", "--apply", exit_code=1)
                write.assert_not_called()
        self.assertEqual(self.path.read_bytes(), original)

    def test_final_batch_verification_and_rollback_protect_changed_vault_items(self) -> None:
        original = self.source(f"{SECRET_NAME}={VALUE}\n{PROVIDER}={VALUE}\n")
        save = self.ring.set_password

        def change_previous(service: str, name: str, value: str) -> None:
            if name == PROVIDER:
                first = next(iter(self.ring.data))
                self.ring.data[first] = "concurrent-value"
            save(service, name, value)

        with patch.object(self.ring, "set_password", change_previous):
            self.assertIn("手动核对", self.cli("migrate", "--apply", exit_code=1))
        self.assertEqual(self.store.get(), "concurrent-value")
        self.assertEqual(self.store.get_for_reference(REFERENCE), "")
        self.assertEqual(self.path.read_bytes(), original)

    def test_rollback_denied_is_redacted_and_retry_is_idempotent(self) -> None:
        original = self.source(f"{SECRET_NAME}={VALUE}\n")
        with patch.object(os, "fsync", side_effect=OSError(VALUE)):
            with patch.object(self.ring, "delete_password", side_effect=RuntimeError(VALUE)):
                self.assertIn("手动核对", self.cli("migrate", "--apply", exit_code=1))
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(self.store.get(), VALUE)
        with patch.object(self.ring, "set_password") as write:
            self.cli("migrate", "--apply")
            write.assert_not_called()
        self.assertEqual(self.path.read_bytes(), b"")

    def test_file_replace_failure_retains_preexisting_items_and_cleans_temporary_files(self) -> None:
        original = self.source(f"{SECRET_NAME}={VALUE}\n{PROVIDER}={VALUE}\n")
        self.store.set(VALUE)
        existing = self.ring.data.copy()
        with patch.object(os, "replace", side_effect=OSError(VALUE)):
            self.cli("migrate", "--apply", exit_code=1)
        self.assertEqual(self.ring.data, existing)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_parallel_file_change_is_never_overwritten(self) -> None:
        self.source(f"{SECRET_NAME}={VALUE}\n")
        changed = f"# concurrent edit\n{SECRET_NAME}={VALUE}\n"
        save = self.ring.set_password

        def edit(service: str, name: str, value: str) -> None:
            save(service, name, value)
            self.source(changed)

        with patch.object(self.ring, "set_password", edit):
            self.cli("migrate", "--apply", exit_code=1)
        self.assertEqual(self.path.read_bytes(), changed.encode())
        self.assertEqual(self.ring.data, {})
