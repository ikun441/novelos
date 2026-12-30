"""Coordinate credential mutations and replace local credentials atomically."""
import os
import stat
import sys
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator


STORE_LOCK = threading.RLock()


@contextmanager
def changing_secrets(directory: Path) -> Iterator[None]:
    with STORE_LOCK:
        if sys.platform == "win32":
            import msvcrt

            flags = os.O_CREAT | os.O_RDWR | os.O_TEMPORARY
            descriptor = os.open(directory / ".novelos-credentials.lock", flags, 0o600)
            try:
                msvcrt.locking(descriptor, msvcrt.LK_LOCK, 1)
                yield
            finally:
                os.close(descriptor)
        else:
            import fcntl

            descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX)
                yield
            finally:
                os.close(descriptor)


def read_local(path: Path, *, private: bool = True) -> str:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return ""
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise PermissionError("本地密钥配置必须是普通的独立文件。")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as source:
        opened = os.fstat(source.fileno())
        if not os.path.samestat(info, opened) or opened.st_nlink != 1:
            raise PermissionError("本地密钥配置已变化。")
        if private and opened.st_mode & 0o077:
            raise PermissionError("本地密钥配置文件权限过于宽松，请限制为当前用户可读写。")
        return source.read().decode("utf-8")


def replace_local(path: Path, original: str, updated: str, *, private: bool = True) -> None:
    descriptor, temporary = tempfile.mkstemp(prefix=".env.local.", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as output:
            if hasattr(os, "fchmod"):
                os.fchmod(output.fileno(), 0o600)
            output.write(updated.encode("utf-8"))
            output.flush()
            os.fsync(output.fileno())
        if read_local(path, private=private) != original:
            raise RuntimeError("本地密钥配置已变化，请重新检查后再试。")
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
