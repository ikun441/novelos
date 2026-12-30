"""Access only the native OS backends of the optional keyring package."""
import hashlib
import os
import sys
from collections.abc import Callable
from importlib import import_module
from pathlib import Path
from typing import Protocol, TypeVar


class KeyringStoreError(RuntimeError):
    pass


class _Keyring(Protocol):
    def get_password(self, service: str, username: str) -> str | None: ...
    def set_password(self, service: str, username: str, password: str) -> None: ...
    def delete_password(self, service: str, username: str) -> None: ...


_NATIVE_BACKENDS = {
    "darwin": ("keyring.backends.macOS", "Keyring"),
    "win32": ("keyring.backends.Windows", "WinVaultKeyring"),
    "linux": ("keyring.backends.SecretService", "Keyring"),
}


_T = TypeVar("_T")


def _protected(action: Callable[[], _T], message: str) -> _T:
    try:
        return action()
    except Exception:
        pass
    raise KeyringStoreError(message)


def _native_backend() -> _Keyring:
    module, name = _NATIVE_BACKENDS[sys.platform]
    requested = os.environ.get("PYTHON_KEYRING_BACKEND")
    if requested and requested != f"{module}.{name}":
        raise ValueError
    if any("KEYRING_PROPERTY_" in key for key in os.environ):
        raise ValueError
    backend_class = getattr(import_module(module), name)
    if (backend_class.__module__, backend_class.__name__) != (module, name):
        raise ValueError
    if not backend_class.priority > 0:
        raise ValueError
    backend: _Keyring = backend_class()
    return backend


class KeyringStore:
    def __init__(self, directory: Path) -> None:
        location = os.fsencode(os.path.normcase(str(directory.resolve())))
        self._scope = hashlib.sha256(location).hexdigest()[:32]
        self._backend = _protected(_native_backend, "系统密钥库不可用，请检查可选依赖 keyring、系统后端及权限。")

    def _service(self, name: str) -> str:
        return f"NovelOS.{self._scope}.{name}"

    def read(self, name: str) -> str | None:
        value = _protected(
            lambda: self._backend.get_password(self._service(name), name),
            "系统密钥库读取失败，请检查解锁状态及权限。",
        )
        if value is not None and (
            not isinstance(value, str) or not value.strip() or any(c in value for c in "\r\n\0")
        ):
            raise KeyringStoreError("系统密钥库返回了无效的密钥。")
        return value

    def write(self, name: str, value: str) -> None:
        _protected(lambda: self._backend.set_password(self._service(name), name, value), "系统密钥库写入失败。")
        if self.read(name) != value:
            raise KeyringStoreError("系统密钥库写入后校验失败。")

    def delete(self, name: str, *, expected: str | None = None) -> None:
        current = self.read(name)
        if current is None:
            return
        if expected is not None and current != expected:
            raise KeyringStoreError("系统密钥库中的条目已变化，已取消删除。")
        _protected(lambda: self._backend.delete_password(self._service(name), name), "系统密钥库删除失败。")
        if self.read(name) is not None:
            raise KeyringStoreError("系统密钥库删除后校验失败。")
