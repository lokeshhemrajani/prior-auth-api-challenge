import pytest

from app.auth.tokens import TokenError, create_token, decode_token
from app.domain.enums import UserRole

SECRET = "test-secret"


def test_round_trip() -> None:
    token = create_token(subject="dev-admin", role=UserRole.ADMIN, secret=SECRET, now=1_000)

    payload = decode_token(token=token, secret=SECRET, now=1_001)

    assert payload.sub == "dev-admin"
    assert payload.role == UserRole.ADMIN
    assert payload.exp == 1_000 + 86_400
    assert payload.jti


def test_wrong_secret_is_rejected() -> None:
    token = create_token(subject="dev-admin", role=UserRole.ADMIN, secret=SECRET, now=1_000)

    with pytest.raises(TokenError):
        decode_token(token=token, secret="another-secret", now=1_001)


def test_tampered_payload_is_rejected() -> None:
    token = create_token(subject="dev-member", role=UserRole.MEMBER, secret=SECRET, now=1_000)
    encoded, signature = token.split(".")
    first = "A" if encoded[0] != "A" else "B"
    tampered = f"{first}{encoded[1:]}.{signature}"

    with pytest.raises(TokenError):
        decode_token(token=tampered, secret=SECRET, now=1_001)


def test_expired_token_is_rejected() -> None:
    token = create_token(
        subject="dev-admin", role=UserRole.ADMIN, secret=SECRET, ttl_seconds=10, now=1_000
    )

    with pytest.raises(TokenError):
        decode_token(token=token, secret=SECRET, now=1_011)


def test_malformed_token_is_rejected() -> None:
    with pytest.raises(TokenError):
        decode_token(token="not-a-token", secret=SECRET, now=1_000)


def test_token_issued_in_the_future_is_rejected() -> None:
    token = create_token(subject="dev-admin", role=UserRole.ADMIN, secret=SECRET, now=2_000)

    with pytest.raises(TokenError):
        decode_token(token=token, secret=SECRET, now=1_000)
