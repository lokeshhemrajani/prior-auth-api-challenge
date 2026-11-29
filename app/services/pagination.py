"""Opaque cursor pagination helpers for the reviewer queue."""

import base64
import json
import uuid
from datetime import datetime


class CursorError(ValueError):
    pass


def encode_cursor(submitted_at: datetime, request_id: uuid.UUID) -> str:
    payload = {
        "submitted_at": submitted_at.isoformat(),
        "id": str(request_id),
    }
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def decode_cursor(value: str) -> tuple[datetime, uuid.UUID]:
    try:
        padding = "=" * (-len(value) % 4)
        raw = base64.urlsafe_b64decode(value + padding)
        payload = json.loads(raw)
        submitted_at = datetime.fromisoformat(payload["submitted_at"])
        request_id = uuid.UUID(payload["id"])
    except (ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise CursorError("Cursor is invalid.") from exc
    return submitted_at, request_id
