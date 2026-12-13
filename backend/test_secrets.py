import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.app.core.secrets import LocalSecretStore


class LocalSecretStoreTests(unittest.TestCase):
    def test_secret_is_written_atomically_to_private_file(self):
        with tempfile.TemporaryDirectory() as directory:
            secret_path = Path(directory) / ".env.local"
            with patch("backend.app.core.secrets.LOCAL_ENV_FILE", secret_path):
                store = LocalSecretStore()
                with patch.dict(os.environ, {}, clear=False):
                    os.environ.pop("OPENAI_API_KEY", None)
                    store.set("local-key")
                    self.assertEqual(store.get(), "local-key")
                    self.assertEqual(secret_path.stat().st_mode & 0o777, 0o600)
                    self.assertEqual(secret_path.read_text(encoding="utf-8"), 'OPENAI_API_KEY="local-key"\n')

    def test_update_replaces_only_the_secret_entry(self):
        with tempfile.TemporaryDirectory() as directory:
            secret_path = Path(directory) / ".env.local"
            secret_path.write_text('OTHER_SETTING="keep"\nOPENAI_API_KEY="old-key"\n', encoding="utf-8")
            with patch("backend.app.core.secrets.LOCAL_ENV_FILE", secret_path):
                with patch.dict(os.environ, {}, clear=False):
                    os.environ.pop("OPENAI_API_KEY", None)
                    LocalSecretStore().set("new-key")
                    self.assertEqual(secret_path.read_text(encoding="utf-8"), 'OTHER_SETTING="keep"\nOPENAI_API_KEY="new-key"\n')


if __name__ == "__main__":
    unittest.main()
