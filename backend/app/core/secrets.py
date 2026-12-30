"""Store local model credentials outside database backups and Git."""
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Iterator

from .keyring_store import KeyringStore
from .secret_file import STORE_LOCK, changing_secrets, read_local, replace_local


PROJECT_ROOT = Path(__file__).resolve().parents[3]
LOCAL_ENV_FILE = PROJECT_ROOT / ".env.local"
SECRET_NAME = "OPENAI_API_KEY"
MANAGED_ASSIGNMENT = re.compile(r"^\s*(OPENAI_API_KEY|NOVELOS_PROVIDER_KEY_[A-F0-9]{32})\s*=(.*)")


def managed_lines(content: str) -> Iterator[tuple[str, str, str]]:
    if content.startswith("\ufeff"):
        yield "\ufeff", "", ""
    for line in content.removeprefix("\ufeff").splitlines(keepends=True):
        match = MANAGED_ASSIGNMENT.match(line)
        if match:
            yield line, match[1], match[2].strip()
        else:
            yield line, "", ""


def decode_local(raw: str, *, strict: bool = False) -> str:
    try:
        decoded = json.loads(raw)
    except json.JSONDecodeError:
        if strict and raw.startswith(('"', "'")):
            raise ValueError("本地密钥格式无效。") from None
        decoded = raw
    return decoded if isinstance(decoded, str) else ""


def validate_secret(secret: str) -> str:
    secret = secret.strip()
    if not secret or any(c in secret for c in "\r\n\0"):
        raise ValueError("API Key 格式无效。")
    return secret


def _update_local(path: Path, name: str, secret: str | None) -> None:
    original = read_local(path, private=False)
    kept: list[str] = []
    assignment = f"{name}={json.dumps(secret)}\n" if secret is not None else ""
    for line, key, _ in managed_lines(original):
        if key != name:
            kept.append(line)
        elif assignment:
            kept.append(assignment)
            assignment = ""
    updated = "".join(kept)
    if assignment:
        if updated not in ("", "\ufeff") and not updated.endswith(("\n", "\r")):
            updated += "\n"
        updated += assignment
    if updated != original or secret is not None:
        replace_local(path, original, updated, private=False)


class LocalSecretStore:
    def __init__(self) -> None:
        self._mode = os.environ.get("NOVELOS_SECRET_BACKEND", "file").strip().lower()
        if self._mode not in ("file", "keyring"):
            raise ValueError("NOVELOS_SECRET_BACKEND 仅支持 file 或 keyring。")
        self._keyring: KeyringStore | None = None

    def _vault(self) -> KeyringStore:
        if self._keyring is None:
            self._keyring = KeyringStore(LOCAL_ENV_FILE.parent)
        return self._keyring

    def get(self) -> str:
        return self.get_for_reference(SECRET_NAME)

    @staticmethod
    def _environment_name(reference: str) -> str:
        if reference == SECRET_NAME:
            return SECRET_NAME
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,120}", reference):
            raise ValueError("密钥引用无效。")
        digest = hashlib.sha256(reference.encode("utf-8")).hexdigest()[:32].upper()
        return f"NOVELOS_PROVIDER_KEY_{digest}"

    def get_for_reference(self, reference: str) -> str:
        name = self._environment_name(reference)
        environment_secret = os.environ.get(name, "").strip()
        if environment_secret:
            return environment_secret
        with STORE_LOCK:
            if self._mode == "keyring":
                return self._vault().read(name) or ""
            for _, key, raw in managed_lines(read_local(LOCAL_ENV_FILE)):
                if key == name:
                    return decode_local(raw)
        return ""

    def has_for_reference(self, reference: str) -> bool:
        return bool(self.get_for_reference(reference))

    def set(self, secret: str) -> None:
        self.set_for_reference(SECRET_NAME, secret)

    def set_for_reference(self, reference: str, secret: str) -> None:
        name = self._environment_name(reference)
        secret = validate_secret(secret)
        if self._mode == "file":
            LOCAL_ENV_FILE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with changing_secrets(LOCAL_ENV_FILE.parent):
            if self._mode == "keyring":
                self._vault().write(name, secret)
            else:
                _update_local(LOCAL_ENV_FILE, name, secret)

    def delete_for_reference(self, reference: str) -> None:
        name = self._environment_name(reference)
        if self._mode == "file" and not LOCAL_ENV_FILE.parent.is_dir():
            return
        with changing_secrets(LOCAL_ENV_FILE.parent):
            if self._mode == "keyring":
                self._vault().delete(name)
            else:
                _update_local(LOCAL_ENV_FILE, name, None)
