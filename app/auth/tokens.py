"""Fake identity tokens.

The challenge does not require a real identity provider. A token is an opaque,
HMAC-signed payload containing the identity subject and the role the identity
service believes the caller has. The database remains the source of truth for
the user's current role and active status.
"""

import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Any

from pydantic import BaseModel

from app.domain.enums import UserRole


class TokenError(Exception):
    """Raised when a token is malformed, tampered with, or expired."""


class TokenPayload(BaseModel):
    sub: str
    role: UserRole
    iat: int
    exp: int
    jti: str


def _b64encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _b64decode(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value + padding)


def _sign(payload: bytes, secret: str) -> str:
    digest = hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).digest()
    return _b64encode(digest)


def create_token(
    *,
    subject: str,
    role: UserRole,
    secret: str,
    ttl_seconds: int = 86_400,
    now: int | None = None,
) -> str:
    issued_at = int(time.time()) if now is None else now
    payload = TokenPayload(
        sub=subject,
        role=role,
        iat=issued_at,
        exp=issued_at + ttl_seconds,
        jti=secrets.token_hex(8),
    )
    encoded = _b64encode(
        json.dumps(payload.model_dump(mode="json"), separators=(",", ":")).encode("utf-8")
    )
    return f"{encoded}.{_sign(encoded.encode('ascii'), secret)}"


def decode_token(*, token: str, secret: str, now: int | None = None) -> TokenPayload:
    parts = token.split(".")
    if len(parts) != 2:
        raise TokenError("Token is malformed.")

    encoded, signature = parts
    expected = _sign(encoded.encode("ascii"), secret)
    if not hmac.compare_digest(signature, expected):
        raise TokenError("Token signature is invalid.")

    try:
        raw: Any = json.loads(_b64decode(encoded))
        payload = TokenPayload.model_validate(raw)
    except (ValueError, TypeError) as exc:
        raise TokenError("Token payload is invalid.") from exc

    current_time = int(time.time()) if now is None else now
    if payload.exp <= current_time:
        raise TokenError("Token has expired.")
    if payload.iat > current_time + 60:
        raise TokenError("Token was issued in the future.")
    return payload
