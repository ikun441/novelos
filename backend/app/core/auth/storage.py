"""One owner per business database, with separate credentials, sessions and reader grants."""
import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import stat
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path


SESSION_SECONDS = 7 * 24 * 60 * 60
PASSWORD_ROUNDS = 600_000

SCHEMA = """
CREATE TABLE accounts (
    username TEXT PRIMARY KEY NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('owner', 'reader')),
    salt BLOB NOT NULL,
    password_hash BLOB NOT NULL
);
CREATE UNIQUE INDEX single_owner ON accounts(role) WHERE role = 'owner';
CREATE TABLE sessions (
    token_hash BLOB PRIMARY KEY NOT NULL,
    username TEXT NOT NULL REFERENCES accounts(username) ON DELETE CASCADE,
    expires INTEGER NOT NULL
);
CREATE TABLE grants (
    username TEXT NOT NULL REFERENCES accounts(username) ON DELETE CASCADE,
    novel_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (username, novel_id)
);
PRAGMA user_version = 1;
"""


def workspace_database() -> Path:
    default = Path(__file__).resolve().parents[3] / "data" / "novelos.sqlite3"
    return Path(os.environ.get("NOVELOS_DATABASE", str(default)))


def _derive(password: str, salt: bytes) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PASSWORD_ROUNDS)


def _credentials(username: str, password: str) -> tuple[bytes, bytes]:
    if not re.fullmatch(r"[\w.-]{1,48}", username):
        raise ValueError("账号应为 1 至 48 个字母、汉字、数字、点、横线或下划线。")
    if not 12 <= len(password) <= 256 or not password.strip():
        raise ValueError("请设置 12 至 256 个字符的非空密码。")
    salt = secrets.token_bytes(16)
    return salt, _derive(password, salt)


def _digest(token: str) -> bytes:
    return hashlib.sha256(token.encode("utf-8")).digest()


@dataclass(frozen=True)
class Session:
    username: str
    role: str
    expires: int


class Accounts:
    def __init__(self, database: Path, *, clock: Callable[[], float] = time.time):
        self.database = database.expanduser().resolve()
        self.directory = self.database.with_name(self.database.name + ".auth")
        self.path = self.directory / "accounts.sqlite3"
        self.clock = clock

    def enabled(self) -> bool:
        # Only absence of the entire directory denotes an uninitialized workspace.
        try:
            self.directory.lstat()
        except FileNotFoundError:
            return False
        return True

    @contextmanager
    def _connect(self, *, write: bool = False, books: bool = False) -> Iterator[sqlite3.Connection]:
        directory = self.directory.lstat().st_mode
        file = self.path.lstat().st_mode
        if (not stat.S_ISDIR(directory) or not stat.S_ISREG(file)
                or (os.name == "posix" and (directory | file) & 0o077)):
            raise PermissionError("认证目录或文件权限不安全。")
        mode = "rw" if write else "ro"
        with closing(sqlite3.connect(f"{self.path.as_uri()}?mode={mode}", uri=True)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys = ON")
            if db.execute("PRAGMA user_version").fetchone()[0] != 1:
                raise sqlite3.DatabaseError("认证存储版本不可用。")
            if books:
                db.execute("ATTACH DATABASE ? AS workspace", (self.database.as_uri() + "?mode=ro",))
            yield db

    def initialize(self, username: str, password: str) -> None:
        salt, hashed = _credentials(username, password)
        # Exclusive creation prevents replacing an existing owner, even during concurrent init.
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=False)
        self.path.touch(mode=0o600, exist_ok=False)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executescript("BEGIN IMMEDIATE;\n" + SCHEMA)
            db.execute("INSERT INTO accounts VALUES (?, 'owner', ?, ?)", (username, salt, hashed))

    def projects(self) -> list[tuple[str, str]]:
        with self._connect(books=True) as db:
            return [(row[0], row[1]) for row in db.execute(
                "SELECT id, title FROM workspace.novels ORDER BY title, id"
            )]

    def set_reader(self, username: str, novels: Sequence[str], *, new_password: str | None = None) -> None:
        credentials = _credentials(username, new_password) if new_password is not None else None
        with self._connect(write=True, books=bool(novels)) as db:
            if credentials is not None:
                db.execute("INSERT INTO accounts VALUES (?, 'reader', ?, ?)", (username, *credentials))
            elif not db.execute(
                "SELECT 1 FROM accounts WHERE username = ? AND role = 'reader'", (username,)
            ).fetchone():
                raise ValueError("找不到该只读账号。")
            db.execute("DELETE FROM grants WHERE username = ?", (username,))
            for novel_id in dict.fromkeys(novels):
                result = db.execute(
                    "INSERT INTO grants SELECT ?, id, created_at FROM workspace.novels WHERE id = ?",
                    (username, novel_id),
                )
                if result.rowcount != 1:
                    raise ValueError("作品不存在，未修改授权。")
            db.execute("DELETE FROM sessions WHERE username = ?", (username,))

    def change_password(self, username: str, password: str) -> None:
        credentials = _credentials(username, password)
        with self._connect(write=True) as db:
            if not db.execute(
                "UPDATE accounts SET salt = ?, password_hash = ? WHERE username = ?",
                (*credentials, username),
            ).rowcount:
                raise ValueError("找不到账号。")
            db.execute("DELETE FROM sessions WHERE username = ?", (username,))

    def remove_reader(self, username: str) -> None:
        with self._connect(write=True) as db:
            if not db.execute(
                "DELETE FROM accounts WHERE username = ? AND role = 'reader'", (username,)
            ).rowcount:
                raise ValueError("找不到该只读账号。")

    def login(self, username: str, password: str) -> tuple[Session, str] | None:
        with self._connect() as db:
            account = db.execute("SELECT * FROM accounts WHERE username = ?", (username,)).fetchone()
        # Spend the same KDF work on unrecognized usernames without holding a SQLite lock.
        candidate = _derive(password, account["salt"] if account else bytes(16))
        if not hmac.compare_digest(candidate, account["password_hash"] if account else bytes(32)) or not account:
            return None
        token = secrets.token_urlsafe(32)
        now = int(self.clock())
        session = Session(username, account["role"], now + SESSION_SECONDS)
        with self._connect(write=True) as db:
            db.execute("DELETE FROM sessions WHERE expires <= ?", (now,))
            # Do not resurrect a session after concurrent password reset or account removal.
            if not db.execute(
                "INSERT INTO sessions SELECT ?, username, ? FROM accounts "
                "WHERE username = ? AND password_hash = ?",
                (_digest(token), session.expires, username, candidate),
            ).rowcount:
                return None
            db.execute(
                "DELETE FROM sessions WHERE rowid IN (SELECT rowid FROM sessions "
                "WHERE username = ? ORDER BY rowid DESC LIMIT -1 OFFSET 8)", (username,)
            )
        return session, token

    def session(self, token: str) -> Session | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT username, role, expires FROM sessions JOIN accounts USING (username) "
                "WHERE token_hash = ? AND expires > ?", (_digest(token), int(self.clock()))
            ).fetchone()
            return Session(*row) if row else None

    def logout(self, token: str) -> None:
        with self._connect(write=True) as db:
            db.execute("DELETE FROM sessions WHERE token_hash = ?", (_digest(token),))

    # Grant, live session, project identity and chapter membership are joined in one read.
    # Never load the full workspace or a backup and then filter the result for a reader.
    _READABLE = """
        FROM sessions s JOIN grants g ON g.username = s.username
        JOIN workspace.novels n ON n.id = g.novel_id AND n.created_at = g.created_at
        LEFT JOIN workspace.chapters c ON c.novel_id = n.id
        WHERE s.token_hash = ? AND s.expires > ?
    """

    def library(self, token: str) -> list[dict]:
        with self._connect(books=True) as db:
            books: dict[str, dict] = {}
            for row in db.execute(
                "SELECT n.id, n.title, c.id, c.title " + self._READABLE
                + " ORDER BY n.title, n.id, c.position, c.id", (_digest(token), int(self.clock()))
            ):
                book = books.setdefault(row[0], {"id": row[0], "title": row[1], "chapters": []})
                if row[2] is not None:
                    book["chapters"].append({"id": row[2], "title": row[3]})
            return list(books.values())

    def chapter(self, token: str, novel_id: str, chapter_id: str) -> dict | None:
        with self._connect(books=True) as db:
            row = db.execute(
                "SELECT c.id, c.title, c.content " + self._READABLE + " AND n.id = ? AND c.id = ?",
                (_digest(token), int(self.clock()), novel_id, chapter_id),
            ).fetchone()
            return dict(row) if row else None
