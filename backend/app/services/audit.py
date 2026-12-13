"""Append-only application audit events without document content or credentials."""
import json
import uuid
from datetime import datetime, timezone


def record_event(connection, action, target_type, target_id, details=None):
    connection.execute(
        "INSERT INTO audit_events(id,action,target_type,target_id,details,created_at) VALUES (?,?,?,?,?,?)",
        ("event-" + uuid.uuid4().hex[:16], action, target_type, target_id, json.dumps(details or {}, ensure_ascii=False), datetime.now(timezone.utc).isoformat()),
    )
