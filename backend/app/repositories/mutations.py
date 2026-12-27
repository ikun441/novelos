"""Check affected rows for single-statement ORM updates and deletes."""
from typing import Any

from sqlalchemy.engine import CursorResult, Result


def affected_rows(result: Result[Any]) -> int:
    if not isinstance(result, CursorResult) or result.rowcount < 0:
        raise RuntimeError("无法确认数据库写入结果。")
    return result.rowcount
