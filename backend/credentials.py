"""Manually migrate NovelOS-managed local credentials to the OS keyring."""
import os
import sys
from collections.abc import Sequence

from .app.core import secrets
from .app.core.keyring_store import KeyringStore, KeyringStoreError
from .app.core.secret_file import changing_secrets, read_local, replace_local


class MigrationError(RuntimeError):
    pass


def _plan(content: str) -> tuple[dict[str, str], str]:
    pending: dict[str, str] = {}
    remaining: list[str] = []
    for line, name, raw in secrets.managed_lines(content):
        if not name:
            remaining.append(line)
            continue
        try:
            value = secrets.decode_local(raw, strict=True)
            if secrets.validate_secret(value) != value:
                raise ValueError
        except ValueError:
            raise MigrationError("存在空白或格式无效的本地密钥。") from None
        if name in pending and pending[name] != value:
            raise MigrationError("本地文件中同一密钥引用存在不同的值。")
        pending[name] = value
    return pending, "".join(remaining)


def _missing(vault: KeyringStore, name: str, value: str) -> bool:
    existing = vault.read(name)
    if existing is not None and existing != value:
        raise MigrationError("系统密钥库中已有不同的值，已拒绝覆盖。")
    return existing is None


def _commit(original: str, pending: dict[str, str], remaining: str) -> None:
    path = secrets.LOCAL_ENV_FILE
    vault = KeyringStore(path.parent)
    missing = [name for name, value in pending.items() if _missing(vault, name, value)]
    created: list[str] = []
    try:
        for name in missing:
            if _missing(vault, name, pending[name]):
                created.append(name)
                vault.write(name, pending[name])
        for name, value in pending.items():
            if vault.read(name) != value:
                raise MigrationError("迁移后的整批密钥校验失败。")
        replace_local(path, original, remaining)
    except Exception:
        incomplete = False
        for name in reversed(created):
            try:
                vault.delete(name, expected=pending[name])
            except KeyringStoreError:
                incomplete = True
        if incomplete:
            raise MigrationError("迁移未完成，部分密钥库条目需手动核对。") from None
        raise


def migrate(*, apply: bool = False) -> int:
    path = secrets.LOCAL_ENV_FILE
    if not apply:
        pending, _ = _plan(read_local(path))
        return len(pending)
    if os.environ.get("NOVELOS_SECRET_BACKEND", "").strip().lower() != "keyring":
        raise MigrationError("正式迁移前请显式设置 NOVELOS_SECRET_BACKEND=keyring。")
    with changing_secrets(path.parent):
        original = read_local(path)
        pending, remaining = _plan(original)
        if pending:
            _commit(original, pending, remaining)
        return len(pending)


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args not in (["migrate"], ["migrate", "--dry-run"], ["migrate", "--apply"]):
        help_requested = args in (["--help"], ["-h"], ["migrate", "--help"])
        print(
            "用法 python -m backend.credentials migrate [--dry-run | --apply]",
            file=sys.stdout if help_requested else sys.stderr,
        )
        return 0 if help_requested else 2
    apply = args[-1] == "--apply"
    try:
        count = migrate(apply=apply)
    except (MigrationError, KeyringStoreError) as error:
        print(f"迁移停止。{error}", file=sys.stderr)
        return 1
    except PermissionError:
        print("迁移停止。请检查本地文件类型、私有权限和目录访问权限。", file=sys.stderr)
        return 1
    except (Exception, KeyboardInterrupt):
        print("迁移未完成。请检查本地文件、并发修改和密钥库状态。", file=sys.stderr)
        return 1
    if apply:
        print(f"已迁移 {count} 个密钥。启动 NovelOS 时请保留 NOVELOS_SECRET_BACKEND=keyring。")
    else:
        print(f"预演发现 {count} 个本地密钥。未访问系统密钥库，未修改文件。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
